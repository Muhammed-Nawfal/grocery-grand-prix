"""Phase 1: build the basket at the winning store, in the USER'S OWN Chrome, then wait for their approval.

Why the user's own Chrome and not an H cloud browser? Adding to a basket needs a signed-in account.
Running on the user's machine means: their password never reaches us or H, the store sees a normal home
browser (far fewer bot blocks than a cloud browser), and the user can see the shop happening.

How it works:
  * The agent is defined inline with ONE environment: a browser with host "user_device". The SDK starts a small
    local bridge for it, and the agent drives your Chrome with the `web` command (it needs Chrome 144+ with
    "Allow remote debugging" ticked at chrome://inspect/#remote-debugging; see README).
  * The agent adds each item, opens the basket, reads it back, then calls our custom tool `request_approval`.
    That tool does NOT return until the user clicks Approve or Reject in our UI (or time runs out).
  * The agent is told to STOP before checkout. It never pays, and it never enters delivery or payment details.

The same rule as agents.py: run_basket() ALWAYS returns a BasketRun, and failures are recorded in it.
"""

import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable
from urllib.parse import urlparse

from hai_agents import AsyncClient
from hai_agents.core import ApiError
from hai_agents.polling import AnswerValidationError, SessionTimeoutError
from pydantic import BaseModel, Field

import agents  # importing it also loads backend/.env
from stores import Store

# ---------------------------------------------------------------- settings (override in .env)

MAX_TIME_S = int(os.environ.get("BASKET_MAX_TIME_S", "900"))  # whole build, EXCLUDING the time spent waiting for the user
MAX_STEPS = int(os.environ.get("BASKET_MAX_STEPS", "150"))
APPROVAL_TIMEOUT_S = int(os.environ.get("APPROVAL_TIMEOUT_S", "180"))  # auto-reject after this long with no answer
STEP_POLL_S = 4

# ---------------------------------------------------------------- data shapes


class BasketItem(BaseModel):
    """One product to add: what the race found at the winning store."""

    requested: str  # the shopping-list line
    product_name: str | None = None
    size: str | None = None
    product_url: str | None = None  # product page found during the race: lets the agent skip searching


class BasketLine(BaseModel):
    """One line of the basket, as the agent read it back from the store's basket page."""

    requested: str = Field(description="The shopping-list line this belongs to")
    product_name: str | None = Field(default=None, description="Product name as shown in the basket")
    quantity: int | None = Field(default=None, description="Quantity shown in the basket")
    price_gbp: float | None = Field(default=None, description="Line price in pounds as a number")
    in_basket: bool = Field(description="True only if you SAW this item in the basket page")
    note: str | None = Field(default=None, description="Why it is missing or was swapped for something else")


class BasketResult(BaseModel):
    """What the agent returns once it has finished (after the user decided)."""

    store: str
    signed_in: bool = Field(description="False if the store asked you to sign in and you stopped")
    lines: list[BasketLine] = Field(default_factory=list)
    items_total_gbp: float | None = Field(default=None, description="Items subtotal shown on the basket page, or null")
    delivery_fee_gbp: float | None = Field(default=None, description="Delivery fee if the basket page shows one, else null")
    extra_charges_gbp: float | None = Field(
        default=None, description="Other charges shown, e.g. a minimum basket charge, else null"
    )
    estimated_total_gbp: float | None = Field(default=None, description="Estimated total shown on the basket page, or null")
    basket_page_url: str | None = Field(default=None, description="URL of the basket page you read")
    notes: str | None = Field(default=None, description="Anything unusual")


@dataclass
class BasketRun:
    """Everything we know about one basket build. The UI reads this."""

    store_key: str
    store_name: str
    # pending -> running -> awaiting_approval -> approved | rejected   (or failed / stopped at any point)
    status: str = "pending"
    message: str = "starting"
    steps: int = 0
    watch_url: str | None = None
    summary: str | None = None  # the basket as the agent described it when asking for approval
    decision: str | None = None  # "approved" | "rejected: <why>"
    result: BasketResult | None = None
    error: str | None = None
    seconds: float = 0.0
    missing: list[str] = field(default_factory=list)  # requested items the agent did NOT see in the basket
    needs_login: bool = False  # True when the store wanted a sign-in: the UI offers "sign in, then try again"


UpdateCallback = Callable[[BasketRun], None]
# Shows the basket to the user and waits. Returns "approved" or "rejected: <reason>".
AskUser = Callable[[str], Awaitable[str]]


def _ignore(run: BasketRun) -> None:
    pass


# ---------------------------------------------------------------- the agent


RULES = """\
You build a grocery basket for a shopper, using THEIR Chrome, where they are already signed in.
Work only through the `web` command, in your own window (use the user profile). Never touch other tabs.
You stay on the one supermarket site you are given. You NEVER buy anything.

Hard rules:
- Never click checkout, "pay", "continue to checkout" or "book a slot". Never enter payment, card, delivery or
  address details. Never type a password or a verification code.
- If the site asks you to sign in or register, STOP: do not try to log in. Report signed_in = false.
- Add each product at most ONCE, quantity 1. After clicking Add, check the basket before trying again:
  a second click would buy two. If an item is already in the basket, leave it alone.
- Never remove anything from the basket.
- Do not guess any number: read prices from the page.
"""


def build_agent() -> dict:
    """The agent definition: a browser on THIS machine (host user_device), driven with `web`."""
    return {
        "name": "basket-builder",
        "description": "Adds items to a supermarket basket in the shopper's own Chrome, then asks them to approve.",
        "instructions": RULES,
        "environments": [{"id": "my-chrome", "kind": "web", "host": "user_device"}],
    }


def build_task(store: Store, items: list[BasketItem]) -> str:
    """The instruction text for this basket."""
    lines = []
    for i, item in enumerate(items, 1):
        where = item.product_url or store.search_url_for(item.requested)
        what = f"{item.product_name} ({item.size})" if item.product_name else item.requested
        lines.append(f"{i}. {item.requested}: {what}\n   page: {where}")
    item_block = "\n".join(lines)
    return f"""\
Build the basket at {store.name} ({urlparse(store.home_url).netloc}) for these {len(items)} items.

Steps:
1. Open the store and find the BASKET (also called trolley or cart) page. Note what is already in it.
2. For each item below, open its page. If the page is not that product or no longer works, use the store's own
   search and pick the closest {store.own_brand} own-brand match, and say so in that line's note.
   Accept a cookie banner if one shows. If the item is out of stock, do not add it and explain in the note.
3. Click Add once for each item (quantity 1).
4. Open the basket page and read every line, the items total, any delivery fee, any minimum-basket or other charge,
   and the estimated total. Only mark in_basket = true for items you actually SEE there.
5. Call the tool request_approval ONCE, with the store name and a plain summary: one line per item
   ("name x quantity, price") then the total. It waits for the shopper. Do not carry on until it returns.
6. If it returns "approved": stop. Do not open checkout. If it returns "rejected": stop and change nothing.
7. Return the answer in the required format. Stop. The shopper pays themselves.

Items:
{item_block}
"""


# ---------------------------------------------------------------- running it


async def run_basket(
    store: Store, items: list[BasketItem], ask_user: AskUser, on_update: UpdateCallback = _ignore
) -> BasketRun:
    """Build the basket and get the user's decision. Never raises: failures are recorded in the BasketRun."""
    run = BasketRun(store_key=store.key, store_name=store.name)
    started = time.monotonic()
    waited = 0.0  # seconds spent waiting for the user: must not count against the agent's time budget
    answers: dict[str, str] = {}  # the tool runs "at least once", so remember the first answer and reuse it

    async def request_approval(store: str, basket_summary: str) -> str:
        """Show the shopper the basket and wait for them to approve or reject it before they pay.

        Call this once, after you have read the basket page. It does not return until the shopper decides.
        Returns "approved" or "rejected: <reason>".

        Args:
            store: The supermarket name.
            basket_summary: One line per item (name, quantity, price) followed by the total.
        """
        nonlocal waited
        if "decision" not in answers:  # a repeat call (H may retry) must not ask the user a second time
            run.summary = basket_summary
            run.status, run.message = "awaiting_approval", "waiting for your approval"
            on_update(run)
            asked = time.monotonic()
            answers["decision"] = await ask_user(basket_summary)
            waited += time.monotonic() - asked
            run.decision = answers["decision"]
            run.status, run.message = "running", f"you said: {answers['decision']}"
            on_update(run)
        return answers["decision"]

    try:
        await _run(store, items, run, request_approval, on_update)
    except asyncio.CancelledError:
        run.status, run.message = "stopped", "stopped by user"
        on_update(run)
        raise
    except Exception as exc:  # last-resort safety net
        run.status, run.error = "failed", f"unexpected error: {exc!r}"

    run.seconds = time.monotonic() - started - waited
    if run.status == "failed":
        run.message = f"FAILED: {run.error}"
    on_update(run)
    return run


async def _run(store: Store, items: list[BasketItem], run: BasketRun, tool, on_update: UpdateCallback) -> None:
    client = AsyncClient()
    watcher = None
    handle = None
    try:
        try:
            handle = await client.start_session(
                agent=build_agent(),
                messages=build_task(store, items),
                answer_schema=BasketResult,
                tools=[tool],
                max_time_s=MAX_TIME_S + APPROVAL_TIMEOUT_S,  # the user's thinking time is allowed on top
                max_steps=MAX_STEPS,
            )
        except ApiError as err:
            run.status, run.error = "failed", f"could not start session: HTTP {err.status_code}"
            return
        except Exception as exc:  # e.g. Chrome is not set up: the local bridge could not start
            run.status, run.error = "failed", f"could not start the agent on your computer: {exc}"
            return

        run.status, run.message = "running", "agent is opening your Chrome"
        session = await handle.get()
        run.watch_url = session.agent_view_url
        on_update(run)
        watcher = asyncio.create_task(_watch_steps(handle, run, on_update))

        try:
            result = await asyncio.wait_for(handle.wait_for_completion(), timeout=MAX_TIME_S + APPROVAL_TIMEOUT_S + 120)
        except asyncio.CancelledError:
            await _cancel_quietly(handle)  # stop the agent so it stops driving your Chrome
            raise
        except AnswerValidationError as err:
            run.status, run.error = "failed", f"answer did not match the schema: {err}"
            return
        except (asyncio.TimeoutError, SessionTimeoutError):
            await _cancel_quietly(handle)
            run.status, run.error = "failed", "the basket build ran out of time"
            return
        except ApiError as err:
            run.status, run.error = "failed", f"H API error while waiting: HTTP {err.status_code}"
            return

        if result.status == "idle":
            await _cancel_quietly(handle)
        answer = result.answer if isinstance(result.answer, BasketResult) else None
        run.result = answer
        _classify(run, result, answer, items)
    finally:
        if watcher:
            watcher.cancel()
        try:
            await client.aclose()  # stops the local bridge, so the agent no longer has hands on your Chrome
        except Exception:
            pass


def _classify(run: BasketRun, result, answer: BasketResult | None, items: list[BasketItem]) -> None:
    """Decide the final status. The safety rule: it only counts as built if the user was actually asked."""
    if answer is None or result.status not in agents.FINISHED_OK:
        run.status = "failed"
        run.error = result.error or f"session ended {result.status} without a usable answer"
    elif not answer.signed_in:
        run.status, run.needs_login = "failed", True
        run.error = f"you are not signed in to {run.store_name} in Chrome. Sign in there, then try again"
    elif run.decision is None:
        run.status = "failed"
        run.error = answer.notes or "the agent finished without asking for your approval"
    elif run.decision.startswith("approved"):
        in_basket = {line.requested.strip().lower() for line in answer.lines if line.in_basket}
        run.missing = [item.requested for item in items if item.requested.strip().lower() not in in_basket]
        run.status, run.message = "approved", "basket approved: nothing bought, you pay yourself"
        if run.missing:
            run.message += f" (NOT in the basket: {', '.join(run.missing)})"
    else:
        run.status, run.message = "rejected", run.decision


async def _watch_steps(handle, run: BasketRun, on_update: UpdateCallback) -> None:
    """Poll the step count every few seconds. Cosmetic, so any hiccup is ignored."""
    while True:
        await asyncio.sleep(STEP_POLL_S)
        try:
            status = await handle.status()
        except Exception:
            continue
        if status.steps != run.steps:
            run.steps = status.steps
            if run.status == "running":
                run.message = f"step {status.steps}"
            on_update(run)


async def _cancel_quietly(handle) -> None:
    try:
        await handle.cancel()
    except Exception:
        pass


# ---------------------------------------------------------------- run it from the terminal (to test without the UI)
#   .venv/bin/python basket.py                      -> one item at Tesco (milk)
#   .venv/bin/python basket.py --store tesco "semi skimmed milk 4 pints" "free range eggs 6"

if __name__ == "__main__":
    import argparse

    from stores import STORES

    parser = argparse.ArgumentParser(description="Build a basket in your own Chrome, then ask for approval here.")
    parser.add_argument("--store", default="tesco", choices=list(STORES))
    parser.add_argument("items", nargs="*", default=["semi skimmed milk 4 pints"])
    args = parser.parse_args()

    async def ask_in_terminal(summary: str) -> str:
        print("\n" + "=" * 60 + "\nPIT STOP: approve this basket?\n" + "=" * 60 + f"\n{summary}\n")
        answer = await asyncio.to_thread(input, "Approve? [y/N] ")
        return "approved" if answer.strip().lower() == "y" else "rejected: you said no"

    def show(run: BasketRun) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {run.status:18} {run.message}")

    final = asyncio.run(
        run_basket(STORES[args.store], [BasketItem(requested=i) for i in args.items], ask_in_terminal, show)
    )
    print(f"\nFINAL: {final.status} in {final.seconds:.0f}s, {final.steps} steps")
    if final.error:
        print("error:", final.error)
    if final.result:
        print(final.result.model_dump_json(indent=2))
