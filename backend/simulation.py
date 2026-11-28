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
from schemas import ItemResult, StoreResult

# store -> (seconds the fake agent "works", total fake steps, does it get blocked?)
SCRIPT = {"asda": (14, 8, False), "sainsburys": (24, 14, False), "tesco": (6, 2, True)}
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
        store = next(key for key in SCRIPT if key in kwargs["overrides"]["agent.environments[kind=web].start_url"])
        requested = re.findall(r"^\d+\. (.+?)  ->  ", kwargs["messages"], flags=re.M)
        return SimHandle(store, requested)


class SimHandle:
    def __init__(self, store: str, requested: list[str]):
        self.id = f"simulated-{store}"
        self.store, self.requested = store, requested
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
        if self.blocked:
            answer = StoreResult(store="Tesco", items=[], notes="SIMULATED: Tesco bot-protection page blocked access")
            return SimpleNamespace(status="completed", outcome="blocked", answer=answer, error=None, error_code=None)
        items = [self._item(i, line) for i, line in enumerate(self.requested)]
        answer = StoreResult(store=self.store, items=items, notes="SIMULATED: no loyalty prices seen")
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
