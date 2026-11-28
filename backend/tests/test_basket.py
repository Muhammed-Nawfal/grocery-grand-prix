"""Tests for the basket build (basket.py) and its API endpoints. Run from backend/:  .venv/bin/python -m pytest tests -q"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import basket
import main
import simulation
from basket import BasketItem, BasketLine, BasketResult
from stores import STORES
from test_api import ALL_STORES, api, fake_h  # noqa: F401  (fake_h is a fixture)
from test_compare import ITEMS

# ---------------------------------------------------------------- run_basket with a fake H client


class FakeBasketHandle:
    """Pretends to be the agent: calls the request_approval tool the way H would, then answers."""

    def __init__(self, tool, behaviour: str, signed_in: bool):
        self.tool, self.behaviour, self.signed_in = tool, behaviour, signed_in
        self.id = "fake-basket"

    async def get(self):
        return SimpleNamespace(agent_view_url=None)

    async def status(self):
        return SimpleNamespace(steps=1)

    async def cancel(self):
        pass

    async def wait_for_completion(self):
        if self.behaviour == "asks":
            await self.tool("Tesco", "Milk x 1, £1.75\nTotal £1.75")
            await self.tool("Tesco", "Milk x 1, £1.75\nTotal £1.75")  # H runs tools at least once: a repeat must be harmless
        line = BasketLine(requested="milk", product_name="Milk", quantity=1, price_gbp=1.75, in_basket=True)
        answer = BasketResult(store="Tesco", signed_in=self.signed_in, lines=[line], estimated_total_gbp=1.75)
        return SimpleNamespace(status="completed", outcome="success", answer=answer, error=None, error_code=None)


def fake_client(behaviour="asks", signed_in=True):
    class FakeClient:
        async def start_session(self, **kwargs):
            return FakeBasketHandle(kwargs["tools"][0], behaviour, signed_in)

        async def aclose(self):
            pass

    return FakeClient


def run(answer: str, items=("milk",), **fake):
    asked: list[str] = []

    async def ask(summary: str) -> str:
        asked.append(summary)
        return answer

    basket.AsyncClient = fake_client(**fake)
    final = asyncio.run(basket.run_basket(STORES["tesco"], [BasketItem(requested=i) for i in items], ask))
    return final, asked


def test_approved_basket_asks_the_user_exactly_once():
    final, asked = run("approved")
    assert final.status == "approved"
    assert len(asked) == 1, "a repeated tool call must not ask the user twice"
    assert final.summary and "Total" in final.summary


def test_approved_basket_names_items_that_never_made_it_in():
    final, _ = run("approved", items=("milk", "eggs"))  # the fake agent only ever sees "milk" in the basket
    assert final.status == "approved" and final.missing == ["eggs"]
    assert "NOT in the basket: eggs" in final.message
    complete, _ = run("approved")
    assert complete.missing == []


def test_shutdown_cancels_running_sessions():
    """If the server stops, running agents must be told to stop, or they keep running and using credits."""

    async def flow():
        main.races.clear()
        item = main.StartRace(items=["milk"])
        race = main.Race(item)
        race.task = asyncio.create_task(asyncio.sleep(60))
        main.races[race.id] = race
        async with main.lifespan(main.app):
            assert not race.task.done()
        return race.task

    task = asyncio.run(flow())
    assert task.cancelled()


def test_rejected_basket_is_reported_as_rejected():
    final, _ = run("rejected: the shopper said no")
    assert final.status == "rejected"


def test_agent_that_never_asks_for_approval_is_a_failure():
    """Safety rule: a basket only counts as built if the user was actually asked."""
    final, asked = run("approved", behaviour="skips")
    assert final.status == "failed" and not asked
    assert "approval" in final.error


def test_not_signed_in_is_a_clear_failure():
    final, _ = run("approved", behaviour="skips", signed_in=False)
    assert final.status == "failed" and "not signed in" in final.error


def test_not_signed_in_tells_the_ui_where_to_sign_in():
    final, _ = run("approved", behaviour="skips", signed_in=False)
    assert final.needs_login
    race = main.Race(main.StartRace(items=["milk"]))
    shown = main.Basket(race, "tesco", [BasketItem(requested="milk")])
    shown.run = final
    snap = shown.snapshot()
    assert snap["needs_login"] and snap["login_url"] == STORES["tesco"].home_url and "not signed in" in snap["error"]


def test_start_failure_is_recorded_not_raised():
    class Broken:
        async def start_session(self, **kwargs):
            raise RuntimeError("chrome not found")

        async def aclose(self):
            pass

    basket.AsyncClient = Broken
    final = asyncio.run(basket.run_basket(STORES["tesco"], [BasketItem(requested="milk")], lambda s: None))
    assert final.status == "failed" and "chrome not found" in final.error


def test_task_tells_the_agent_the_hard_rules():
    text = basket.build_task(STORES["tesco"], [BasketItem(requested="milk", product_url="https://x/1")]) + basket.RULES
    for phrase in ("request_approval", "Never click checkout", "https://x/1", "at most ONCE", "Never remove"):
        assert phrase.lower() in text.lower(), phrase


# ---------------------------------------------------------------- the API


@pytest.fixture
def sim_basket(monkeypatch):
    monkeypatch.setattr(basket, "run_basket", simulation.sim_run_basket)
    monkeypatch.setattr(simulation, "BASKET_SPEED", 50.0)


async def finished_race(client) -> str:
    race_id = (await client.post("/api/races", json={"items": ITEMS, "stores": ALL_STORES})).json()["id"]
    await client.get(f"/api/races/{race_id}/stream")  # returns when the race has finished
    return race_id


async def wait_for(client, race_id: str, status: str, timeout: float = 5.0) -> dict:
    for _ in range(int(timeout / 0.05)):
        state = (await client.get(f"/api/races/{race_id}")).json()
        if state["basket"] and state["basket"]["status"] == status:
            return state["basket"]
        await asyncio.sleep(0.05)
    raise AssertionError(f"basket never reached {status}: {state['basket']}")


def test_basket_needs_a_finished_race(fake_h, sim_basket):
    async def flow():
        async with api() as client:
            running = (await client.post("/api/races", json={"items": ITEMS, "stores": ALL_STORES})).json()["id"]
            too_early = await client.post(f"/api/races/{running}/basket", json={})
            missing = await client.post("/api/races/nope/basket", json={})
            return too_early.status_code, missing.status_code

    assert asyncio.run(flow()) == (409, 404)


def test_approve_flow_builds_at_the_winner_and_waits_for_the_user(fake_h, sim_basket):
    async def flow():
        async with api() as client:
            race_id = await finished_race(client)
            winner = (await client.get(f"/api/races/{race_id}")).json()["leaderboard"]["winner_key"]
            started = await client.post(f"/api/races/{race_id}/basket", json={})
            waiting = await wait_for(client, race_id, "awaiting_approval")
            early_race = await client.post("/api/races", json={"items": ITEMS, "stores": ALL_STORES})
            decided = await client.post(f"/api/races/{race_id}/basket/decision", json={"approve": True})
            final = await wait_for(client, race_id, "approved")
            again = await client.post(f"/api/races/{race_id}/basket/decision", json={"approve": True})
            return winner, started, waiting, early_race.status_code, decided.status_code, final, again.status_code

    winner, started, waiting, early_race, decided, final, again = asyncio.run(flow())
    assert started.status_code == 201 and started.json()["store_key"] == winner
    assert waiting["store_key"] == winner and waiting["summary"] and waiting["approval_deadline"]
    assert early_race == 409, "no new race while a basket is open"
    assert decided == 200 and final["status"] == "approved"
    assert again == 409, "a decision can only be given once"


def test_reject_flow(fake_h, sim_basket):
    async def flow():
        async with api() as client:
            race_id = await finished_race(client)
            await client.post(f"/api/races/{race_id}/basket", json={})
            await wait_for(client, race_id, "awaiting_approval")
            await client.post(f"/api/races/{race_id}/basket/decision", json={"approve": False})
            return await wait_for(client, race_id, "rejected")

    assert "no" in asyncio.run(flow())["message"]


def test_no_answer_auto_rejects(fake_h, sim_basket, monkeypatch):
    monkeypatch.setattr(basket, "APPROVAL_TIMEOUT_S", 0.3)

    async def flow():
        async with api() as client:
            race_id = await finished_race(client)
            await client.post(f"/api/races/{race_id}/basket", json={})
            return await wait_for(client, race_id, "rejected")

    assert "no answer" in asyncio.run(flow())["message"]


def test_stop_cancels_a_basket_waiting_for_approval(fake_h, sim_basket):
    async def flow():
        async with api() as client:
            race_id = await finished_race(client)
            await client.post(f"/api/races/{race_id}/basket", json={})
            await wait_for(client, race_id, "awaiting_approval")
            await client.post(f"/api/races/{race_id}/basket/stop")
            return await wait_for(client, race_id, "stopped")

    assert asyncio.run(flow())["status"] == "stopped"
