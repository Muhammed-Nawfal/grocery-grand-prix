"""SIMULATE mode: a scripted stand-in for H, so we can build and test the UI without spending credits.

Start the server with it on:
    SIMULATE=1 .venv/bin/uvicorn main:app --port 8000

What it does: three fake stores "race" at different speeds. Asda finishes first, Sainsbury's later, and Tesco gets
"blocked" (so you can see the red flag). For the default shopping list it returns the REAL prices our agents found in
the first races. For any other item it makes up a stable price. The UI shows a SIMULATED banner while this is on, so
it can never be mistaken for a live race.
"""

import asyncio
import hashlib
import re
import time
from types import SimpleNamespace

import agents
import race
from stores import STORES
from schemas import ItemResult, StoreResult

# store -> (seconds the fake agent "works", total fake steps, does it get blocked?)
SCRIPT = {"asda": (14, 8, False), "sainsburys": (24, 14, False), "morrisons": (19, 11, False), "tesco": (6, 2, True)}
SPEED = 1.0  # tests set this high to run a simulated race in a fraction of a second

# Real results from our first races, for the default list: (requested, product, size, price)
REAL = {
    "asda": [
        ("semi skimmed milk 4 pints", "ASDA British Milk Semi Skimmed 4 Pints", "4 pint", 1.75),
        ("white sliced bread 800g", "The Bakery at ASDA Soft White Medium Sliced 800g", "800g", 0.80),
        ("free range eggs 6", "ASDA 6 Free Range Medium Eggs", "6pk", 1.85),
    ],
    "sainsburys": [
        ("semi skimmed milk 4 pints", "Sainsbury's British Semi Skimmed Milk", "2.27L / 4 pint", 1.75),
        ("white sliced bread 800g", "Sainsbury's Toastie Thick Sliced White Bread", "800g", 0.79),
        ("free range eggs 6", "Sainsbury's British Free Range Eggs Medium x6", "6 x Medium", 1.85),
    ],
}


# Fake delivery details, used only when a postcode is given: (cheapest slot, note)
DELIVERY_FEES = {
    "sainsburys": (1.50, "£1.50 to £6 depending on the slot"),
    "asda": (1.00, "£1 to £5 depending on the slot"),
    "morrisons": (2.00, "from £2"),
}


def install() -> None:
    """Swap the real H client for the simulated one. Called by main.py when SIMULATE=1."""
    race.AsyncClient = SimClient
    agents.STEP_POLL_S = 1.0  # tick the fake step counter about once a second


class SimClient:
    def __init__(self):
        self.sessions = SimpleNamespace(get_session_quota=self._quota)

    async def _quota(self):
        return SimpleNamespace(available=3, limit=3)

    async def start_session(self, **kwargs):
        text = kwargs["messages"].lower()
        # Every prompt names the store's official domain in its URLs (the fallback starts on a search engine, not the store).
        store = next(key for key in SCRIPT if STORES[key].official_domain in text)
        fallback = "search engine" in text  # the search-fallback prompt
        pattern = r"^\d+\. (.+)$" if fallback else r"^\d+\. (.+?)  ->  "
        requested = [line.strip() for line in re.findall(pattern, kwargs["messages"], flags=re.M)]
        handle = SimHandle(store, requested, fallback)
        handle.delivery = "DELIVERY, after the items" in kwargs["messages"]  # the prompt only has this with a postcode
        return handle


class SimHandle:
    def __init__(self, store: str, requested: list[str], fallback: bool = False):
        self.id = f"simulated-{store}"
        self.store, self.requested, self.fallback = store, requested, fallback
        seconds, self.total_steps, self.blocked = SCRIPT[store]
        self.duration = seconds / SPEED
        self.started = time.monotonic()

    async def get(self):
        return SimpleNamespace(id=self.id, agent_view_url=None)  # nothing to watch: there is no real browser

    async def status(self):
        progress = min(1.0, (time.monotonic() - self.started) / self.duration)
        return SimpleNamespace(steps=int(progress * self.total_steps))

    async def cancel(self):
        pass

    async def wait_for_completion(self):
        await asyncio.sleep(self.duration)
        if self.blocked and not self.fallback:
            answer = StoreResult(store="Tesco", items=[], notes="SIMULATED: Tesco bot-protection page blocked access")
            return SimpleNamespace(status="completed", outcome="blocked", answer=answer, error=None, error_code=None)
        items = [self._item(i, line) for i, line in enumerate(self.requested)]
        if self.fallback:  # the search fallback: prices come with an official-domain link, as the real rule requires
            for item in items:
                item.product_url = f"https://www.{STORES[self.store].official_domain}/simulated"
        answer = StoreResult(store=self.store, items=items, notes="SIMULATED: no loyalty prices seen")
        if getattr(self, "delivery", False) and not self.fallback:
            fee, note = DELIVERY_FEES.get(self.store, (1.50, "£1.50 to £5 depending on the slot"))
            answer.delivery_fee_gbp, answer.delivery_note = fee, note
            answer.small_basket_charge_gbp, answer.small_basket_threshold_gbp = 4.00, 40.00
        return SimpleNamespace(status="completed", outcome="success", answer=answer, error=None, error_code=None)

    def _item(self, index: int, requested: str) -> ItemResult:
        for real_requested, name, size, price in REAL.get(self.store, []):
            if real_requested == requested:
                return ItemResult(requested=requested, product_name=name, size=size, price_gbp=price, in_stock=True)
        # Any other item: a made-up but stable price (same every run), so the UI has something to show.
        digest = int(hashlib.md5(f"{self.store}|{requested}".encode()).hexdigest(), 16)
        price = round(0.60 + (digest % 400) / 100, 2)
        return ItemResult(requested=requested, product_name=f"Simulated {requested}", size="1 pack",
                          price_gbp=price, in_stock=True)


# ---------------------------------------------------------------- simulated basket build (the "pit stop")

BASKET_SPEED = 1.0  # tests set this high


def install_basket() -> None:
    """Swap the real basket builder for a scripted one: no Chrome, no credits. The approval step is real."""
    import basket

    basket.run_basket = sim_run_basket


async def sim_run_basket(store, items, ask_user, on_update=lambda run: None):
    from basket import BasketLine, BasketResult, BasketRun

    run = BasketRun(store_key=store.key, store_name=store.name)
    started = time.monotonic()
    run.status, run.message = "running", "SIMULATED: opening Chrome"
    on_update(run)
    lines = []
    for index, item in enumerate(items, 1):
        await asyncio.sleep(2.0 / BASKET_SPEED)
        run.steps += 3
        run.message = f"SIMULATED: adding {item.requested}"
        on_update(run)
        price = _fake_price(store.key, item)
        lines.append((item, price))
    total = round(sum(price for _, price in lines), 2)
    run.summary = "\n".join(f"{(i.product_name or i.requested)} x 1, £{p:.2f}" for i, p in lines) + f"\nTotal £{total:.2f}"
    run.status, run.message = "awaiting_approval", "waiting for your approval"
    on_update(run)
    run.decision = await ask_user(run.summary)
    run.result = BasketResult(
        store=store.name, signed_in=True, items_total_gbp=total, estimated_total_gbp=total,
        lines=[BasketLine(requested=i.requested, product_name=i.product_name, quantity=1, price_gbp=p, in_basket=True)
               for i, p in lines],
        notes="SIMULATED basket: nothing was added to a real account",
    )
    if run.decision.startswith("approved"):
        run.status, run.message = "approved", "basket approved: nothing bought, you pay yourself"
    else:
        run.status, run.message = "rejected", run.decision
    run.seconds = time.monotonic() - started
    on_update(run)
    return run


def _fake_price(store_key: str, item) -> float:
    for real_requested, _name, _size, price in REAL.get(store_key, []):
        if real_requested == item.requested:
            return price
    digest = int(hashlib.md5(f"{store_key}|{item.requested}".encode()).hexdigest(), 16)
    return round(0.60 + (digest % 400) / 100, 2)
