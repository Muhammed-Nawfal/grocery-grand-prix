"""Comparison logic (the "fairness layer"): turn each store's raw results into a ranked leaderboard.

What it does, in plain words:
1. Reads each product's pack size ("2.272L, 4 Pints", "800g", "6 Pack") and works out a REAL unit price
   itself (per litre / per kg / per item). We never trust the agent's own unit-price text because every
   store words it differently ("77.0p/lt", "77p/ltr", "£0.77/litre").
2. If a store's pack is a different size from what was requested (e.g. 2 pints instead of 4), it scales
   the price to the requested size so stores compare fairly, and flags it.
3. Adds delivery fee when known, flags a basket below the minimum spend, and computes two totals:
   standard, and "with loyalty card" (Clubcard / Nectar / Asda Rewards).
4. Ranks stores. A store that is missing items ranks BELOW every store with a full basket (otherwise a store
   that quietly skips the expensive item would "win"). Blocked or failed stores are listed but not ranked.

The output is a plain Pydantic model (Leaderboard), so the web UI can read it as JSON later.

Limits: sizes are read with simple patterns. If a size can't be read, the item is NOT adjusted, and a flag says so.
"""

import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

from agents import StoreRun
from schemas import ItemResult
from stores import STORES

PINT_LITRES = 0.568261  # one UK pint
SIZE_TOLERANCE = 0.10  # packs within 10% of the requested size count as "the same size" (4 pints vs 2.27L)
TIE_GBP = 0.005  # totals closer than half a penny are a tie

# ---------------------------------------------------------------- reading pack sizes

# unit text -> (kind, how many base units one of them is). Base units: litre, kg, each.
_UNIT_FACTORS = {
    "l": ("litre", 1.0), "ltr": ("litre", 1.0), "ltrs": ("litre", 1.0), "litre": ("litre", 1.0),
    "litres": ("litre", 1.0), "liter": ("litre", 1.0), "liters": ("litre", 1.0),
    "ml": ("litre", 0.001), "cl": ("litre", 0.01),
    "pint": ("litre", PINT_LITRES), "pints": ("litre", PINT_LITRES), "pt": ("litre", PINT_LITRES),
    "kg": ("kg", 1.0), "g": ("kg", 0.001), "oz": ("kg", 0.0283495), "lb": ("kg", 0.453592), "lbs": ("kg", 0.453592),
}
# Longer unit names first, so "litres" is not read as "l" followed by junk.
_UNITS = "kg|ltrs|ltr|litres|litre|liters|liter|ml|cl|pints|pint|pt|lbs|lb|oz|g|l"
_MULTIPACK_RE = re.compile(rf"(\d+)\s*[x×]\s*(\d+(?:\.\d+)?)\s*({_UNITS})\b", re.I)  # "2 x 2 pints"
_AMOUNT_RE = re.compile(rf"(\d+(?:\.\d+)?)\s*({_UNITS})\b", re.I)  # "800g", "2.272L", "4 pints"
_COUNT_RES = (
    re.compile(r"(\d+)\s*(?:x|pack|pk|pcs|ea|each|count|ct)\b", re.I),  # "6 Pack", "6pk", "6 x Medium"
    re.compile(r"\bx\s*(\d+)\b", re.I),  # "x6"
)


@dataclass(frozen=True)
class Size:
    amount: float  # in base units: litres, kg, or a count of items
    kind: str  # "litre" | "kg" | "each"
    text: str  # the part of the original text we read it from, e.g. "4 pints"


def parse_size(text: str | None, trailing_number_is_count: bool = False) -> Size | None:
    """Read a pack size out of free text. Returns None if no size can be found.

    Args:
        text: e.g. "2.272L, 4 Pints", "800g", "6 Pack", or a requested line like "free range eggs 6".
        trailing_number_is_count: treat a bare number at the end of the text as an item count
            ("free range eggs 6"). Only used for the requested line, never for product names.
    """
    if not text:
        return None
    if m := _MULTIPACK_RE.search(text):
        kind, factor = _UNIT_FACTORS[m.group(3).lower()]
        return Size(float(m.group(1)) * float(m.group(2)) * factor, kind, m.group(0))
    if m := _AMOUNT_RE.search(text):
        kind, factor = _UNIT_FACTORS[m.group(2).lower()]
        return Size(float(m.group(1)) * factor, kind, m.group(0))
    for pattern in _COUNT_RES:
        if m := pattern.search(text):
            return Size(float(m.group(1)), "each", m.group(0))
    if re.fullmatch(r"\s*\d+\s*", text):
        return Size(float(text), "each", text.strip())
    if trailing_number_is_count and (m := re.search(r"(\d+)\s*$", text)):
        return Size(float(m.group(1)), "each", m.group(1))
    return None


# ---------------------------------------------------------------- output models


class ItemLine(BaseModel):
    """One requested item as one store priced it."""

    requested: str
    product_name: str | None = None
    size: str | None = None
    product_url: str | None = None
    available: bool  # priced AND in stock, so it can really go in the basket
    price_gbp: float | None = None  # shelf price
    loyalty_price_gbp: float | None = None  # member price, if one was shown
    adjusted_price_gbp: float | None = None  # shelf price scaled to the requested size (same as price if sizes match)
    adjusted_loyalty_price_gbp: float | None = None  # best price with the loyalty card, scaled the same way
    unit_price_gbp: float | None = None  # our own calculation: price per unit_kind
    unit_kind: str | None = None  # "litre" | "kg" | "each"
    is_cheapest: bool = False  # cheapest comparable price for this item across ranked stores
    flags: list[str] = Field(default_factory=list)


class StoreEntry(BaseModel):
    """One store's line on the leaderboard."""

    store_key: str
    store_name: str
    loyalty_scheme: str | None = None
    run_status: str  # done | blocked | failed (from the agent run)
    rank: int | None = None  # None = not ranked (blocked / failed)
    items: list[ItemLine] = Field(default_factory=list)
    items_found: int = 0
    items_requested: int = 0
    complete: bool = False  # every requested item was priced and in stock
    shelf_total_gbp: float | None = None  # what you would actually pay for the items (no size scaling)
    items_total_gbp: float | None = None  # items after scaling to the requested sizes
    delivery_fee_gbp: float | None = None
    delivery_note: str | None = None  # e.g. "£1 to £6 depending on the slot"
    small_basket_charge_gbp: float | None = None  # extra charge on small baskets, if the store has one
    small_basket_threshold_gbp: float | None = None
    small_basket_charge_applied_gbp: float = 0.0  # the part of that charge actually included in the totals
    minimum_spend_gbp: float | None = None
    total_gbp: float | None = None  # items_total + delivery fee (if known): the standard total
    loyalty_total_gbp: float | None = None  # same, using loyalty prices where shown
    has_loyalty_prices: bool = False
    flags: list[str] = Field(default_factory=list)
    watch_url: str | None = None
    seconds: float = 0.0
    estimated: bool = False  # prices came from the search fallback, not the store's own page: they never beat verified ones


class Leaderboard(BaseModel):
    """The whole comparison: what the UI's leaderboard and podium draw from."""

    items_requested: list[str]
    rank_by: str  # "standard" | "loyalty"
    entries: list[StoreEntry]  # ranked stores first (best first), then unranked ones
    winner_key: str | None = None
    winner_margin_gbp: float | None = None  # how much cheaper the winner is than the next comparable store
    headline: str


# ---------------------------------------------------------------- building the leaderboard


def build_leaderboard(runs: list[StoreRun], items: list[str], rank_by: str = "standard") -> Leaderboard:
    """Compare the stores' results. `runs` should be in finish order (used to break exact ties)."""
    entries = [_build_entry(run, items) for run in runs]
    ranked = [e for e in entries if e.run_status == "done" and e.items_found > 0]
    unranked = [e for e in entries if e not in ranked]

    def sort_key(entry: StoreEntry) -> tuple:
        total = entry.loyalty_total_gbp if rank_by == "loyalty" else entry.total_gbp
        # Verified stores first. Estimated ones (search fallback) only rank below them, however cheap.
        return (1 if entry.estimated else 0, 0 if entry.complete else 1, total)

    ranked.sort(key=sort_key)  # sort() is stable: equal totals keep finish order
    for position, entry in enumerate(ranked, 1):
        entry.rank = position

    _mark_cheapest_items(ranked, len(items), rank_by)
    winner, margin, headline = _headline(ranked, rank_by)
    return Leaderboard(
        items_requested=items,
        rank_by=rank_by,
        entries=ranked + unranked,
        winner_key=winner.store_key if winner else None,
        winner_margin_gbp=margin,
        headline=headline,
    )


def _build_entry(run: StoreRun, items: list[str]) -> StoreEntry:
    store = STORES.get(run.store_key)
    entry = StoreEntry(
        store_key=run.store_key,
        store_name=run.store_name,
        loyalty_scheme=store.loyalty_scheme if store else None,
        run_status=run.status,
        items_requested=len(items),
        watch_url=run.watch_url,
        seconds=run.seconds,
    )
    if run.status == "blocked":
        entry.flags.append(f"RED FLAG: blocked. {run.error or ''}".strip())
    elif run.status != "done":
        entry.flags.append(f"FAILED: {run.error or 'no result'}")
    if run.result is None or run.status != "done":
        return entry
    if run.fallback:
        entry.estimated = True
        entry.flags.append(
            f"ESTIMATED: {run.store_name}'s site blocked the browser {run.attempts} times, so these prices come from "
            f"search results for its official site and were not read on the store's page. Check at the basket step."
        )

    entry.items = [_build_item_line(requested, found) for requested, found in _match_items(run.result.items, items)]
    entry.items_found = sum(line.available for line in entry.items)
    entry.complete = entry.items_found == len(items)
    entry.delivery_fee_gbp = run.result.delivery_fee_gbp
    entry.delivery_note = run.result.delivery_note
    entry.small_basket_charge_gbp = run.result.small_basket_charge_gbp
    entry.small_basket_threshold_gbp = run.result.small_basket_threshold_gbp
    entry.minimum_spend_gbp = run.result.minimum_spend_gbp
    entry.has_loyalty_prices = any(line.loyalty_price_gbp is not None for line in entry.items if line.available)

    found = [line for line in entry.items if line.available]
    entry.shelf_total_gbp = round(sum(line.price_gbp for line in found), 2)
    entry.items_total_gbp = round(sum(line.adjusted_price_gbp for line in found), 2)
    # The small-basket charge applies when the basket is under the store's threshold. If the store did not say where
    # the threshold is, we include the charge (a short shopping list is nearly always a "small" basket) and say so.
    charge, threshold = entry.small_basket_charge_gbp, entry.small_basket_threshold_gbp
    if charge is not None and (threshold is None or entry.items_total_gbp < threshold):
        entry.small_basket_charge_applied_gbp = charge
    extras = (entry.delivery_fee_gbp or 0.0) + entry.small_basket_charge_applied_gbp
    entry.total_gbp = round(entry.items_total_gbp + extras, 2)
    entry.loyalty_total_gbp = round(sum(line.adjusted_loyalty_price_gbp for line in found) + extras, 2)

    if entry.items_found == 0:
        entry.flags.append("no requested item could be bought here, so this store is not ranked")
    elif not entry.complete:
        entry.flags.append(f"INCOMPLETE: only {entry.items_found} of {len(items)} items priced, total excludes the rest")
    if entry.delivery_fee_gbp is None:
        entry.flags.append("delivery fee not shown without logging in, so not included")
    elif entry.delivery_note:
        entry.flags.append(f"delivery £{entry.delivery_fee_gbp:.2f} is the cheapest slot shown ({entry.delivery_note})")
    if entry.small_basket_charge_applied_gbp:
        where = f" (baskets under £{threshold:.2f})" if threshold is not None else ""
        entry.flags.append(f"includes a £{entry.small_basket_charge_applied_gbp:.2f} small-basket charge{where}")
    if entry.minimum_spend_gbp is not None and entry.items_total_gbp < entry.minimum_spend_gbp:
        entry.flags.append(f"below the £{entry.minimum_spend_gbp:.2f} minimum spend (basket £{entry.items_total_gbp:.2f})")
    return entry


def _match_items(answer_items: list[ItemResult], requested: list[str]) -> list[tuple[str, ItemResult | None]]:
    """Pair each requested line with the agent's answer for it (by text, else by position)."""
    by_text = {_normalise(item.requested): item for item in answer_items}
    pairs = []
    for index, line in enumerate(requested):
        found = by_text.get(_normalise(line))
        if found is None and len(answer_items) == len(requested):
            found = answer_items[index]  # the agent was told to keep the same order
        pairs.append((line, found))
    return pairs


def _build_item_line(requested: str, item: ItemResult | None) -> ItemLine:
    if item is None:
        return ItemLine(requested=requested, available=False, flags=["not reported by the agent"])

    line = ItemLine(
        requested=requested,
        available=False,  # set to True below once we know it has a price and is in stock
        product_name=item.product_name,
        size=item.size,
        product_url=item.product_url,
        price_gbp=item.price_gbp,
        loyalty_price_gbp=item.loyalty_price_gbp,
    )
    if item.price_gbp is None:
        line.available = False
        line.flags.append("no price found")
        return line
    if not item.in_stock:
        line.available = False
        line.flags.append("out of stock")
        return line

    line.available = True
    if item.substitute_reason:
        line.flags.append(f"substitute: {item.substitute_reason}")

    # The price a shopper with the loyalty card pays (a member price should never be above the shelf price).
    best_price = min(item.price_gbp, item.loyalty_price_gbp) if item.loyalty_price_gbp is not None else item.price_gbp
    factor = 1.0  # multiply prices by this to get "the price for the requested size"

    product_size = parse_size(item.size) or parse_size(item.product_name)
    requested_size = parse_size(requested, trailing_number_is_count=True)
    if product_size and product_size.amount > 0:
        line.unit_kind = product_size.kind
        line.unit_price_gbp = round(item.price_gbp / product_size.amount, 4)
    if requested_size and requested_size.amount > 0:
        if product_size is None or product_size.amount <= 0:
            line.flags.append(f"could not read the pack size '{item.size}', so not size-checked")
        elif product_size.kind == requested_size.kind:
            ratio = product_size.amount / requested_size.amount
            if abs(ratio - 1) > SIZE_TOLERANCE:
                factor = 1 / ratio
                direction = "smaller" if ratio < 1 else "larger"
                line.flags.append(
                    f"size differs: wanted '{requested_size.text}', got '{product_size.text}' "
                    f"({abs(ratio - 1):.0%} {direction}); price scaled to the requested size"
                )

    line.adjusted_price_gbp = round(item.price_gbp * factor, 2)
    line.adjusted_loyalty_price_gbp = round(best_price * factor, 2)
    return line


def _mark_cheapest_items(ranked: list[StoreEntry], item_count: int, rank_by: str) -> None:
    """For each requested item, mark the store line(s) with the lowest comparable price."""
    for index in range(item_count):
        # Estimated stores (search fallback) are left out: an unverified price must not earn a "cheapest" star.
        lines = [e.items[index] for e in ranked if not e.estimated and len(e.items) > index and e.items[index].available]
        if not lines:
            continue
        cheapest = min(_price_for(line, rank_by) for line in lines)
        for line in lines:
            line.is_cheapest = _price_for(line, rank_by) - cheapest < TIE_GBP


def _price_for(line: ItemLine, rank_by: str) -> float:
    return line.adjusted_loyalty_price_gbp if rank_by == "loyalty" else line.adjusted_price_gbp


def _headline(ranked: list[StoreEntry], rank_by: str) -> tuple[StoreEntry | None, float | None, str]:
    """One sentence saying who wins and by how much."""
    if not ranked:
        return None, None, "No store returned a usable basket."
    winner = ranked[0]
    total_of = (lambda e: e.loyalty_total_gbp) if rank_by == "loyalty" else (lambda e: e.total_gbp)
    suffix = f" with {winner.loyalty_scheme}" if rank_by == "loyalty" and winner.loyalty_scheme else ""
    price = f"£{total_of(winner):.2f}{suffix}"

    if winner.estimated:
        caveat = " ESTIMATED from search results, not read on the store's own page."
        return winner, None, f"{winner.store_name} looks cheapest at {price}.{caveat}"
    if not winner.complete:
        return winner, None, f"No store found every item. {winner.store_name} is closest ({winner.items_found} of {winner.items_requested} items, {price})."
    rivals = [e for e in ranked[1:] if e.complete and not e.estimated]  # only compare with prices read on the store's page
    if not rivals:
        return winner, None, f"{winner.store_name} wins at {price}: the only store with a full basket."
    runner_up = rivals[0]
    margin = round(total_of(runner_up) - total_of(winner), 2)
    if margin < TIE_GBP:
        return winner, 0.0, f"{winner.store_name} and {runner_up.store_name} tie at {price}."
    return winner, margin, f"{winner.store_name} wins at {price}, {_money(margin)} cheaper than {runner_up.store_name}."


def _money(amount: float) -> str:
    return f"{round(amount * 100)}p" if amount < 1 else f"£{amount:.2f}"


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())
