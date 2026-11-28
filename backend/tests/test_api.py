"""Tests for the FastAPI server (main.py), using the fake H client. Run from backend/:  .venv/bin/python -m pytest tests -q"""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import agents
import main
import race
from fakes import FakeClient, FakeLog
from test_compare import ITEMS

ALL_STORES = ["tesco", "sainsburys", "asda"]


@pytest.fixture
def fake_h(monkeypatch):
    """Swap the real H client for the fake one. Returns a function to set how long fake agents 'work'."""
    log = FakeLog()
    settings = {"delay": 0.4}
    monkeypatch.setattr(race, "AsyncClient", lambda: FakeClient(settings["delay"], log))
    monkeypatch.setattr(agents, "STEP_POLL_S", 0.05)
    main.races.clear()

    def configure(delay: float) -> FakeLog:
        settings["delay"] = delay
        return log

    configure.log = log
    return configure


def api():
    """An HTTP client wired straight into the app (no real server or network)."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


def snapshots(sse_text: str) -> list[dict]:
    """Pull the JSON state out of every 'data:' line of an SSE response."""
    found = [json.loads(line[6:]) for line in sse_text.splitlines() if line.startswith("data: ")]
    return [s for s in found if "lanes" in s]


def test_full_race_streams_live_updates_then_leaderboard(fake_h):
    async def flow():
        async with api() as client:
            started = await client.post("/api/races", json={"items": ITEMS, "stores": ALL_STORES})
            race_id = started.json()["id"]
            stream = await client.get(f"/api/races/{race_id}/stream")  # returns once the race has finished
            final = await client.get(f"/api/races/{race_id}")
            return started, stream, final.json()

    started, stream, final = asyncio.run(flow())
    assert started.status_code == 201
    assert stream.headers["content-type"].startswith("text/event-stream")
    assert "event: end" in stream.text

    states = snapshots(stream.text)
    assert len(states) >= 3, "should have streamed several live updates, not just the end"
    assert states[0]["phase"] == "running" and states[-1]["phase"] == "done"
    assert any(lane["steps"] > 0 for s in states for lane in s["lanes"]), "live step counts should stream"
    assert any(lane["watch_url"] for s in states for lane in s["lanes"]), "watch links should stream"

    last = states[-1]
    assert {lane["store_key"]: lane["status"] for lane in last["lanes"]} == {
        "tesco": "blocked", "sainsburys": "done", "asda": "done"}
    assert last["leaderboard"]["winner_key"] == "sainsburys"
    assert last["leaderboard"]["headline"] == "Sainsbury's wins at £4.39, 1p cheaper than Asda."
    assert final["phase"] == "done" and final["leaderboard"]["entries"][-1]["store_key"] == "tesco"


def test_a_second_race_is_rejected_while_one_is_running(fake_h):
    fake_h(delay=30)

    async def flow():
        async with api() as client:
            first = await client.post("/api/races", json={"items": ITEMS})
            second = await client.post("/api/races", json={"items": ITEMS})
            await client.post(f"/api/races/{first.json()['id']}/stop")  # clean up
            return first, second

    first, second = asyncio.run(flow())
    assert first.status_code == 201 and second.status_code == 409


def test_bad_requests_are_rejected_with_a_clear_message(fake_h):
    async def flow():
        async with api() as client:
            cases = {
                "unknown store": {"items": ITEMS, "stores": ["lidl"]},
                "empty list": {"items": ["   "]},
                "too many": {"items": [f"item {i}" for i in range(20)]},
                "no stores": {"items": ITEMS, "stores": []},
                "bad rank": {"items": ITEMS, "rank_by": "vibes"},
            }
            return {name: await client.post("/api/races", json=body) for name, body in cases.items()}

    results = asyncio.run(flow())
    assert {name: r.status_code for name, r in results.items()} == dict.fromkeys(results, 422)
    assert "unknown store" in results["unknown store"].text


def test_stopping_a_race_cancels_every_h_browser(fake_h):
    log = fake_h(delay=30)

    async def flow():
        async with api() as client:
            race_id = (await client.post("/api/races", json={"items": ITEMS, "stores": ALL_STORES})).json()["id"]
            await asyncio.sleep(0.3)  # let all three sessions start
            stopped = await client.post(f"/api/races/{race_id}/stop")
            after = (await client.get(f"/api/races/{race_id}")).json()
            again = await client.post("/api/races", json={"items": ITEMS})  # a new race is allowed after a stop
            await client.post(f"/api/races/{again.json()['id']}/stop")
            return stopped, after, again

    stopped, after, again = asyncio.run(flow())
    assert stopped.json()["phase"] == "stopped" and after["phase"] == "stopped"
    assert all(lane["status"] == "stopped" for lane in after["lanes"])
    assert log.cancelled.count("tesco") >= 1 and {"tesco", "sainsburys", "asda"} <= set(log.cancelled), \
        "H must be told to stop every browser, or they keep running and costing credits"
    assert again.status_code == 201


def test_an_internal_crash_is_reported_not_hung(fake_h, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("something broke")

    monkeypatch.setattr(main, "run_race", boom)

    async def flow():
        async with api() as client:
            race_id = (await client.post("/api/races", json={"items": ITEMS})).json()["id"]
            return (await client.get(f"/api/races/{race_id}/stream")).text

    states = snapshots(asyncio.run(flow()))
    assert states[-1]["phase"] == "error" and "something broke" in states[-1]["error"]


def test_latest_race_lets_a_refreshed_page_reattach(fake_h):
    async def flow():
        async with api() as client:
            before = await client.get("/api/races/latest")
            race_id = (await client.post("/api/races", json={"items": ITEMS})).json()["id"]
            await client.get(f"/api/races/{race_id}/stream")  # wait for it to finish
            return before, race_id, await client.get("/api/races/latest")

    main.latest_race_id = None
    before, race_id, after = asyncio.run(flow())
    assert before.status_code == 404
    assert after.status_code == 200 and after.json()["id"] == race_id and after.json()["phase"] == "done"


def test_simulated_race_runs_end_to_end_with_real_and_made_up_items(monkeypatch):
    import simulation

    main.races.clear()
    monkeypatch.setattr(simulation, "SPEED", 60)  # 24 simulated seconds in 0.4 real seconds
    monkeypatch.setattr(race, "AsyncClient", simulation.SimClient)
    monkeypatch.setattr(agents, "STEP_POLL_S", 0.05)

    async def flow(items):
        async with api() as client:
            race_id = (await client.post("/api/races", json={"items": items})).json()["id"]
            return snapshots((await client.get(f"/api/races/{race_id}/stream")).text)[-1]

    default = asyncio.run(flow(ITEMS))
    assert default["leaderboard"]["headline"] == "Sainsbury's wins at £4.39, 1p cheaper than Asda."
    assert {lane["store_key"]: lane["status"] for lane in default["lanes"]} == {
        "sainsburys": "done", "asda": "done", "morrisons": "done"}  # Tesco is no longer a default store

    main.races.clear()
    custom = asyncio.run(flow(["baked beans 400g", "cola 2l"]))
    ranked = [e for e in custom["leaderboard"]["entries"] if e["rank"]]
    assert len(ranked) == 3 and all(e["complete"] and e["items_found"] == 2 for e in ranked)


def test_config_and_unknown_race(fake_h):
    async def flow():
        async with api() as client:
            return await client.get("/api/config"), await client.get("/api/races/nope"), await client.get("/api/races/nope/stream")

    config, missing, missing_stream = asyncio.run(flow())
    body = config.json()
    assert [s["key"] for s in body["stores"]] == ["tesco", "sainsburys", "asda", "aldi", "morrisons"]
    assert body["default_items"] and body["max_items"] == main.MAX_ITEMS and body["simulated"] is False
    assert missing.status_code == 404 and missing_stream.status_code == 404


def test_block_explained_only_in_free_text_is_still_a_red_flag(monkeypatch):
    """Real case: the agent said 'blocked by bot protection' in its free-text answer, but the structured notes came back empty."""
    from types import SimpleNamespace

    from schemas import StoreResult
    from stores import STORES

    explanation = "A captcha/bot-protection page blocked all access to Tesco; no prices could be viewed."
    event = SimpleNamespace(tool_req=SimpleNamespace(tool_name="answer", args={"content": explanation}))

    class Handle:
        id = "fake"

        async def get(self):
            return SimpleNamespace(agent_view_url=None)

        async def status(self):
            return SimpleNamespace(steps=1)

        async def cancel(self):
            pass

        async def wait_for_completion(self):
            empty = StoreResult(store="Tesco", items=[], notes=None)  # what H really returned
            return SimpleNamespace(status="idle", outcome=None, answer=empty, events=[event], error=None, error_code=None)

    class Client:
        async def start_session(self, **kwargs):
            return Handle()

    run = asyncio.run(agents.run_store(Client(), STORES["tesco"], ["milk"]))
    assert run.status == "blocked", run.status
    assert "bot-protection" in run.error
