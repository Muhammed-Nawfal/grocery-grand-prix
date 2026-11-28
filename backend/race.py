"""The race: start one H agent per supermarket AT THE SAME TIME and print live progress.

Run from the backend/ folder:
    .venv/bin/python race.py                                  # default 3 items, all 3 stores
    .venv/bin/python race.py --stores tesco asda              # only some stores
    .venv/bin/python race.py --items "semi skimmed milk 4 pints" "white sliced bread 800g"

Needs HAI_API_KEY in backend/.env. Read-only: agents never log in, add to basket, or check out.
"""

import argparse
import asyncio
import os
import sys
import time

from hai_agents import AsyncClient

from agents import StoreRun, run_store  # importing agents also loads backend/.env
from compare import Leaderboard, build_leaderboard
from stores import DEFAULT_STORES, STORES

DEFAULT_ITEMS = ["semi skimmed milk 4 pints", "white sliced bread 800g", "free range eggs 6"]


async def run_race(
    items: list[str], store_keys: list[str], on_update, postcode: str | None = None, on_finished=None
) -> list[StoreRun]:
    """Run every store's agent concurrently. Returns the runs in the order they FINISHED (fastest first).

    `on_finished(run)` is called the moment ONE store ends (so an alert can fire while the others still race).
    """
    client = AsyncClient()
    finished: list[StoreRun] = []

    async def one_store(key: str) -> None:
        # run_store never raises, so one store failing cannot cancel the others.
        run = await run_store(client, STORES[key], items, on_update, postcode)
        finished.append(run)
        if on_finished is not None:
            on_finished(run)

    # gather() starts all the coroutines together and waits until every one of them is done.
    await asyncio.gather(*(one_store(key) for key in store_keys))
    return finished


async def report_free_slots(client: AsyncClient, needed: int) -> None:
    """Warn if H can't run all stores at once (extra sessions just queue and start later)."""
    try:
        quota = await client.sessions.get_session_quota()
    except Exception:
        return
    note = "" if quota.available >= needed else "  <-- extra stores will QUEUE and start when a slot frees up"
    print(f"H session slots: {quota.available} free of {quota.limit}, need {needed}.{note}\n")


# ---------------------------------------------------------------- printing


def print_update(run: StoreRun, message: str) -> None:
    """One live line per event, e.g. '[12:03:04] Tesco        step 7'."""
    print(f"[{time.strftime('%H:%M:%S')}] {run.store_name:<12} {message}", flush=True)
    if message == "started" and run.watch_url:
        print(f"{'':<23}watch: {run.watch_url}", flush=True)


def print_leaderboard(board: Leaderboard) -> None:
    """The comparison: who has the cheapest full basket, and the per-item breakdown."""
    how = "with loyalty prices" if board.rank_by == "loyalty" else "standard prices"
    print("\n" + "=" * 70)
    print(f"LEADERBOARD: cheapest basket, {how}")
    print("=" * 70)
    print(board.headline)
    for entry in board.entries:
        if entry.rank is None:
            print(f"   -   {entry.store_name:<12} not ranked ({entry.run_status})")
            continue
        member = f"   with {entry.loyalty_scheme}: £{entry.loyalty_total_gbp:.2f}" if entry.has_loyalty_prices else ""
        print(f"  {entry.rank}.   {entry.store_name:<12} £{entry.total_gbp:.2f}{member}   ({entry.items_found}/{entry.items_requested} items)")

    ranked = [e for e in board.entries if e.rank is not None]
    if ranked:
        print("\nPer item (* = cheapest):")
        for index, requested in enumerate(board.items_requested):
            cells = []
            for entry in ranked:
                line = entry.items[index]
                price = f"£{line.adjusted_price_gbp:.2f}" if line.available else "n/a"
                cells.append(f"{'*' if line.is_cheapest else ' '}{entry.store_name} {price}")
            print(f"  {requested}: " + "  |  ".join(cells))

    notes, saw_delivery_flag = [], False
    for entry in board.entries:
        for flag in entry.flags + [f for line in entry.items for f in line.flags]:
            if flag.startswith("delivery fee not shown"):
                saw_delivery_flag = True
            else:
                notes.append(f"  [{entry.store_name}] {flag}")
    if notes or saw_delivery_flag:
        print("\nFlags:")
        print("\n".join(notes))
        if saw_delivery_flag:
            print("  Delivery fees were not visible without logging in, so totals are items only.")


def print_results(runs: list[StoreRun]) -> None:
    """Finishing order (speed), then the details of each store."""
    print("\n" + "=" * 70)
    print("FINISHING ORDER (speed only)")
    print("=" * 70)
    for place, run in enumerate(runs, 1):
        print(f"{place}. {run.store_name:<12} {run.status.upper():<8} {run.seconds:>4.0f}s  {run.steps:>3} steps")

    for run in runs:
        print(f"\n--- {run.store_name} ({run.status}) ---")
        if run.error:
            print(f"problem: {run.error}")
        if run.result is None:
            continue
        priced = [i.price_gbp for i in run.result.items if i.price_gbp is not None]
        egress = run.result.egress
        if egress and (egress.ip or egress.country or egress.org):
            print(f"exit IP: {egress.ip}   country: {egress.country}   org: {egress.org}")
        else:
            print("exit IP: not reported (ipinfo.io did not load)")
        for item in run.result.items:
            price = f"£{item.price_gbp:.2f}" if item.price_gbp is not None else "no price"
            member = f"£{item.loyalty_price_gbp:.2f}" if item.loyalty_price_gbp is not None else "none"
            stock = "" if item.in_stock else "  OUT OF STOCK"
            print(f"- {item.requested}\n    {item.product_name} | {item.size} | {price} (member: {member}) | {item.unit_price}{stock}")
            if item.substitute_reason:
                print(f"    note: {item.substitute_reason}")
        print(f"items priced: {len(priced)}/{len(run.result.items)}")
        print(f"delivery fee: {run.result.delivery_fee_gbp}   minimum spend: {run.result.minimum_spend_gbp}")
        print(f"agent notes: {run.result.notes}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Race supermarket price agents.")
    parser.add_argument("--items", nargs="+", default=DEFAULT_ITEMS, help="shopping list lines")
    parser.add_argument("--stores", nargs="+", default=DEFAULT_STORES, choices=list(STORES), help="stores to race")
    parser.add_argument("--postcode", default=None, help="your UK postcode: lets agents read the delivery charge there")
    parser.add_argument("--loyalty", action="store_true", help="rank by loyalty-card prices instead of standard")
    args = parser.parse_args()

    if not os.environ.get("HAI_API_KEY"):
        print("HAI_API_KEY is not set. Put it in backend/.env (see .env.example).", file=sys.stderr)
        return 1

    async def go() -> list[StoreRun]:
        await report_free_slots(AsyncClient(), len(args.stores))
        print(f"Racing {', '.join(args.stores)} on {len(args.items)} items...\n", flush=True)
        return await run_race(args.items, args.stores, print_update, args.postcode)

    runs = asyncio.run(go())
    print_leaderboard(build_leaderboard(runs, args.items, "loyalty" if args.loyalty else "standard"))
    print_results(runs)
    return 0 if any(r.status == "done" for r in runs) else 1


if __name__ == "__main__":
    sys.exit(main())
