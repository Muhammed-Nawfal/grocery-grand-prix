"""Tests for the incident.io alerts (alerts.py). No network: HTTP is faked with httpx's MockTransport."""

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import alerts


@pytest.fixture
def incident_env(monkeypatch):
    monkeypatch.setenv("INCIDENT_IO_TOKEN", "secret-token")
    monkeypatch.setenv("INCIDENT_IO_URL", "https://api.incident.io/v2/alert_events/http/source123")


@pytest.fixture
def fake_incident(monkeypatch, incident_env):
    """Replace the HTTP client alerts.py uses. Returns (requests seen, list of status codes to answer with)."""
    seen: list[httpx.Request] = []
    codes: list[int] = [202]

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(codes.pop(0) if len(codes) > 1 else codes[0], text="{}")

    real = httpx.AsyncClient
    monkeypatch.setattr(alerts.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    async def no_sleep(_):
        return None

    monkeypatch.setattr(alerts.asyncio, "sleep", no_sleep)
    return seen, codes


# ---------------------------------------------------------------- sending


def test_alert_is_posted_to_the_right_url_with_the_token(fake_incident):
    seen, _ = fake_incident
    outcome = asyncio.run(alerts.send_alert({"title": "x", "deduplication_key": "r1-tesco", "status": "firing"}))
    assert outcome.state == "sent"
    request = seen[0]
    assert str(request.url) == "https://api.incident.io/v2/alert_events/http/source123"
    assert request.headers["authorization"] == "Bearer secret-token"
    assert json.loads(request.content)["deduplication_key"] == "r1-tesco"


def test_a_url_that_is_not_https_counts_as_not_connected(monkeypatch):
    monkeypatch.setenv("INCIDENT_IO_URL", "http://insecure.example")
    monkeypatch.setenv("INCIDENT_IO_TOKEN", "t")
    assert not alerts.is_configured()


def test_not_configured_does_nothing_and_says_so(monkeypatch):
    monkeypatch.delenv("INCIDENT_IO_TOKEN", raising=False)
    monkeypatch.delenv("INCIDENT_IO_URL", raising=False)
    outcome = asyncio.run(alerts.send_alert({"title": "x"}))
    assert outcome.state == "not_configured"
    assert outcome.label == "incident.io not connected"


def test_simulated_races_never_send(fake_incident):
    seen, _ = fake_incident
    outcome = asyncio.run(alerts.send_alert({"title": "x"}, simulated=True))
    assert outcome.state == "simulated" and seen == []


def test_the_status_code_and_reply_are_kept_and_logged(fake_incident, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        outcome = asyncio.run(alerts.send_alert({"title": "x", "deduplication_key": "r1-tesco", "status": "firing"}))
    assert outcome.code == 202 and outcome.describe() == "Sent to incident.io (202)"
    assert outcome.describe("resolved") == "Resolution sent to incident.io (202)"
    assert any("r1-tesco" in r.message and "202" in r.message for r in caplog.records)
    assert not any("secret-token" in r.message for r in caplog.records)  # the token is never logged


def test_a_rejected_token_is_reported_and_not_retried(fake_incident):
    seen, codes = fake_incident
    codes[:] = [401]
    outcome = asyncio.run(alerts.send_alert({"title": "x"}))
    assert outcome.state == "error" and "401" in outcome.detail
    assert len(seen) == 1


def test_a_server_error_is_retried_once(fake_incident):
    seen, codes = fake_incident
    codes[:] = [503, 202]
    outcome = asyncio.run(alerts.send_alert({"title": "x"}))
    assert outcome.state == "sent" and len(seen) == 2


def test_a_dead_network_is_an_error_not_a_crash(monkeypatch, incident_env):
    def handler(request):
        raise httpx.ConnectError("no network")

    real = httpx.AsyncClient
    monkeypatch.setattr(alerts.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    async def no_sleep(_):
        return None

    monkeypatch.setattr(alerts.asyncio, "sleep", no_sleep)
    outcome = asyncio.run(alerts.send_alert({"title": "x"}))
    assert outcome.state == "error"
