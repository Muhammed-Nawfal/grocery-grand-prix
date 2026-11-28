"""Tests for the in-app incident system (incidents.py) and how a race uses it. Run from backend/."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import incidents
import main
from agents import StoreRun
from schemas import EgressInfo, StoreResult


def run(status="blocked", **extra) -> StoreRun:
    r = StoreRun(store_key="tesco", store_name="Tesco", status=status, attempts=1, steps=4, seconds=50)
    r.error = "Tesco showed 'your browser has failed some security checks'. Reference ID: 0.23c35068.1795868382.c339ce1e"
    r.watch_url = "https://platform.hcompany.ai/agents/sessions/abc"
    for key, value in extra.items():
        setattr(r, key, value)
    return r


@pytest.fixture
def book():
    changes: list[tuple[incidents.Incident, bool]] = []
    b = incidents.IncidentBook("race1", lambda inc, send: changes.append((inc, send)))
    b.changes = changes
    return b


def test_a_block_opens_an_incident_with_the_facts(book):
    result = StoreResult(store="Tesco", items=[], egress=EgressInfo(ip="1.2.3.4", country="GB", org="AS1 Example"))
    book.on_update(run(result=result), "blocked by Tesco's bot protection, trying again (2/3)")
    inc = book.by_store["tesco"]
    assert inc.status == "firing" and inc.kind == "blocked"
    assert inc.session_url == "https://platform.hcompany.ai/agents/sessions/abc"
    assert inc.exit_ip == "1.2.3.4" and inc.exit_org == "AS1 Example (GB)"
    assert (inc.steps, inc.retries) == (4, 0)
    assert inc.reference_id == "0.23c35068.1795868382.c339ce1e"
    assert [e.text for e in inc.timeline] == ["Blocked by bot protection", "Retry 2/3 after block"]
    assert book.changes[0][1] is True  # opening sends the "firing" alert


def test_no_incident_for_healthy_stores_or_step_chatter(book):
    book.on_update(run("running"), "step 3")
    book.on_update(run("done"), "DONE in 80s")
    book.on_finished(run("done"))
    assert book.by_store == {}


def test_retry_that_works_resolves_the_incident(book):
    book.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
    book.on_update(run("running"), "started")
    book.on_update(run("running"), "step 2")  # step chatter never reaches the timeline
    book.on_finished(run("done", attempts=2))
    inc = book.by_store["tesco"]
    assert inc.status == "resolved" and inc.resolved_at is not None
    assert [e.text for e in inc.timeline] == [
        "Blocked by bot protection", "Retry 2/3 after block", "New browser session started", "Recovered: prices read on attempt 2",
    ]
    assert book.changes[-1][1] is True  # closing sends the "resolved" alert


def test_search_fallback_recovery_is_marked_as_such(book):
    book.on_update(run(), "blocked 3x: trying the search fallback (tesco.com results only)")
    book.on_finished(run("done", fallback=True))
    inc = book.by_store["tesco"]
    assert inc.status == "resolved_via_fallback"
    assert inc.timeline[-1].text == "Recovered with the search fallback: prices are estimates"
    assert inc.to_alert_payload()["status"] == "resolved"


def test_everything_failing_needs_a_human_and_stays_firing_in_the_alert(book):
    book.on_finished(run("blocked", attempts=3))
    inc = book.by_store["tesco"]
    assert inc.status == "needs_human"
    assert inc.timeline[-1].text == "All attempts failed: needs a human"
    assert inc.to_alert_payload()["status"] == "firing"


def test_a_stopped_race_does_not_leave_incidents_firing(book):
    book.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
    book.abandon()
    assert book.by_store["tesco"].status == "needs_human"


def test_the_firing_payload_matches_the_incident_io_spec(book):
    result = StoreResult(store="Tesco", items=[], egress=EgressInfo(ip="1.2.3.4", country="GB", org="AS1 Example"))
    book.on_update(run(result=result, postcode="SW1A 1AA", attempts=2, steps=5), "blocked by Tesco's bot protection, trying again (3/3)")
    payload = book.by_store["tesco"].to_alert_payload()
    assert set(payload) == {"title", "description", "status", "deduplication_key", "source_url", "metadata"}
    assert payload["title"] == "Tesco agent blocked by bot protection"
    assert payload["status"] == "firing"
    assert payload["description"] == book.by_store["tesco"].problem  # the problem text, as is
    assert payload["deduplication_key"] == "race1-tesco"
    assert payload["source_url"] == "https://platform.hcompany.ai/agents/sessions/abc"
    assert payload["metadata"] == {
        "store": "Tesco", "exit_ip": "1.2.3.4", "org": "AS1 Example (GB)",
        "reference_id": "0.23c35068.1795868382.c339ce1e", "step": 5, "retries": 1,
    }
    assert "SW1A" not in json.dumps(payload)


def test_a_failed_store_gets_a_failed_title_and_missing_facts_are_left_out(book):
    book.on_update(run("failed", error="no answer within 540s"), "temporary problem (x), retrying once")
    payload = book.by_store["tesco"].to_alert_payload()
    assert payload["title"] == "Tesco agent failed"
    assert "exit_ip" not in payload["metadata"] and "reference_id" not in payload["metadata"]


def test_resolved_payload_reuses_the_key_and_says_how_it_recovered(book):
    book.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
    firing = book.by_store["tesco"].to_alert_payload()
    book.on_finished(run("done", attempts=2))
    resolved = book.by_store["tesco"].to_alert_payload()
    assert resolved["status"] == "resolved" and resolved["deduplication_key"] == firing["deduplication_key"]
    assert "Recovered on a retry" in resolved["description"]


def test_a_fallback_only_recovery_says_so_in_the_description(book):
    book.on_update(run(), "blocked 3x: trying the search fallback (tesco.com results only)")
    book.on_finished(run("done", fallback=True))
    description = book.by_store["tesco"].to_alert_payload()["description"]
    assert "search fallback" in description and "estimates" in description


def test_a_bug_in_bookkeeping_never_reaches_the_race(book):
    book.on_update(None, "blocked")  # garbage in
    book.on_finished(None)


def test_timeline_lines_stay_short():
    long_error = "x" * 2000
    assert len(incidents._short(long_error)) <= 160


# ---------------------------------------------------------------- inside a race


def test_race_snapshot_carries_incidents_and_alert_state(monkeypatch):
    monkeypatch.delenv("INCIDENT_IO_URL", raising=False)
    monkeypatch.delenv("INCIDENT_IO_TOKEN", raising=False)
    monkeypatch.setattr(main, "SIMULATED", False)

    async def flow():
        race = main.Race(main.StartRace(items=["milk"], stores=["tesco", "asda"]))
        race.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
        race.on_finished(run("done", attempts=2))
        await asyncio.gather(*race.alert_tasks)
        return race.snapshot()

    snap = asyncio.run(flow())
    [inc] = snap["incidents"]
    assert inc["status"] == "resolved" and inc["alert"] == "incident.io not connected"
    assert inc["alert_payload"]["status"] == "resolved"


# ---------------------------------------------------------------- sending to incident.io from a race


@pytest.fixture
def incident_io(monkeypatch):
    """Fake incident.io. .calls lists every body POSTed, in order. .codes is what it answers with."""
    import httpx
    import alerts

    monkeypatch.setenv("INCIDENT_IO_URL", "https://api.incident.io/v2/alert_events/http/src1")
    monkeypatch.setenv("INCIDENT_IO_TOKEN", "tok")
    monkeypatch.setattr(main, "SIMULATED", False)
    state = type("S", (), {"calls": [], "codes": [202], "arrived": 0})()

    async def handler(request):
        state.arrived += 1
        if state.arrived == 1:
            await asyncio.sleep(0.05)  # the FIRST alert is slow: without ordering, "resolved" would overtake it
        state.calls.append(json.loads(request.content))
        return httpx.Response(state.codes.pop(0) if len(state.codes) > 1 else state.codes[0], text='{"status":"ok"}')

    real = httpx.AsyncClient
    monkeypatch.setattr(alerts.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return state


def test_open_then_recover_posts_firing_then_resolved_in_order_with_the_real_result(incident_io):
    async def flow():
        race = main.Race(main.StartRace(items=["milk"], stores=["tesco", "asda"]))
        race.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
        race.on_finished(run("done", attempts=2))  # recovers straight away: both sends are queued back to back
        await asyncio.gather(*race.alert_tasks)
        return race.snapshot()

    snap = asyncio.run(flow())
    assert [c["status"] for c in incident_io.calls] == ["firing", "resolved"]
    assert {c["deduplication_key"] for c in incident_io.calls} == {incident_io.calls[0]["deduplication_key"]}
    [inc] = snap["incidents"]
    assert inc["alert"] == "Resolution sent to incident.io (202)" and inc["alert_state"] == "sent"


def test_the_first_alert_says_sent_with_the_status_code(incident_io):
    async def flow():
        race = main.Race(main.StartRace(items=["milk"], stores=["tesco"]))
        race.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
        await asyncio.gather(*race.alert_tasks)
        return race.snapshot()

    [inc] = asyncio.run(flow())["incidents"]
    assert inc["alert"] == "Sent to incident.io (202)"


def test_an_incident_io_error_is_shown_as_the_error_not_as_not_connected(incident_io):
    incident_io.codes[:] = [401]

    async def flow():
        race = main.Race(main.StartRace(items=["milk"], stores=["tesco"]))
        race.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
        await asyncio.gather(*race.alert_tasks)
        return race.snapshot()

    [inc] = asyncio.run(flow())["incidents"]
    assert inc["alert_state"] == "error" and "401" in inc["alert"] and "not connected" not in inc["alert"]


def test_not_connected_only_when_the_variables_are_missing(monkeypatch):
    monkeypatch.setattr(main, "SIMULATED", False)
    monkeypatch.delenv("INCIDENT_IO_URL", raising=False)
    monkeypatch.delenv("INCIDENT_IO_TOKEN", raising=False)

    async def flow():
        race = main.Race(main.StartRace(items=["milk"], stores=["tesco"]))
        race.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
        await asyncio.gather(*race.alert_tasks)
        return race.snapshot()

    [inc] = asyncio.run(flow())["incidents"]
    assert inc["alert"] == "incident.io not connected" and inc["alert_state"] == "not_connected"


def test_simulated_races_never_post(incident_io, monkeypatch):
    monkeypatch.setattr(main, "SIMULATED", True)

    async def flow():
        race = main.Race(main.StartRace(items=["milk"], stores=["tesco"]))
        race.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
        await asyncio.gather(*race.alert_tasks)

    asyncio.run(flow())
    assert incident_io.calls == []


def test_the_race_never_waits_for_incident_io(incident_io):
    async def flow():
        race = main.Race(main.StartRace(items=["milk"], stores=["tesco"]))
        race.on_update(run(), "blocked by Tesco's bot protection, trying again (2/3)")
        sent_before_yielding = len(incident_io.calls)  # the sending is a background task: nothing has gone out yet
        await asyncio.gather(*race.alert_tasks)
        return sent_before_yielding

    assert asyncio.run(flow()) == 0
    assert len(incident_io.calls) == 1
