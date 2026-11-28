"""A fake H client for tests: no network, no API key, no credits.

Behaviour per store (picked from the start URL the code asks for):
    tesco      -> blocked by a bot wall (a red flag)
    sainsburys -> returns the real Sainsbury's prices from our first race
    asda       -> returns the real Asda prices from our first race
`delay` is how long each fake agent "works" before answering.
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

from schemas import StoreResult
from test_compare import real_asda, real_sainsburys


class FakeLog:
    def __init__(self):
        self.started: list[str] = []
        self.cancelled: list[str] = []


class FakeHandle:
    def __init__(self, store: str, delay: float, log: FakeLog):
        self.store, self.delay, self.log = store, delay, log
        self.id = f"fake-{store}"
        self._steps = 0

    async def get(self):
        return SimpleNamespace(id=self.id, agent_view_url=f"https://watch.test/{self.id}")

    async def status(self):
        self._steps += 1
        return SimpleNamespace(steps=self._steps)

    async def cancel(self):
        self.log.cancelled.append(self.store)

    async def wait_for_completion(self):
        await asyncio.sleep(self.delay)
        if self.store == "tesco":
            blocked = StoreResult(store="Tesco", items=[], notes="Tesco bot-protection page blocked access")
            return SimpleNamespace(status="completed", outcome="blocked", answer=blocked, error=None, error_code=None)
        answer = (real_sainsburys() if self.store == "sainsburys" else real_asda()).result
        return SimpleNamespace(status="completed", outcome="success", answer=answer, error=None, error_code=None)


class FakeClient:
    def __init__(self, delay: float, log: FakeLog):
        self.delay, self.log = delay, log

    async def start_session(self, **kwargs):
        url = kwargs["overrides"]["agent.environments[kind=web].start_url"]
        store = next(key for key in ("tesco", "sainsburys", "asda") if key in url)
        self.log.started.append(store)
        return FakeHandle(store, self.delay, self.log)
