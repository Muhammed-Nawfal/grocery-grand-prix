"""incident.io alerts: an OPTIONAL extra. The incident system (incidents.py) works without it.

Each in-app incident can describe itself as an incident.io alert event (title, description, status,
deduplication_key, source_url, metadata). This module posts that payload ONLY if both are set in backend/.env:
    INCIDENT_IO_URL=...     the full URL of an incident.io HTTP alert source
                            (https://api.incident.io/v2/alert_events/http/<source id>)
    INCIDENT_IO_TOKEN=...   that source's bearer token
Otherwise it does nothing and the UI shows "incident.io not connected".

Rules this module keeps:
  * send_alert() NEVER raises. A broken alert pipeline must not break a race. It returns an AlertOutcome.
  * Payloads hold no secrets and no personal data (see incidents.py): no postcode, no shopping list, no keys.
  * Simulated races never alert (their failures are scripted), so fake data can't page anyone.
"""

import asyncio
import logging
import os
import sys
from dataclasses import dataclass

import httpx

TIMEOUT_S = 10.0

# "uvicorn.error" is the logger the server already prints, so these lines show up in the server terminal.
log = logging.getLogger("uvicorn.error")


@dataclass
class AlertOutcome:
    """What happened when we tried to alert. The UI shows `state` on the lane."""

    state: str  # sent | not_configured | simulated | error
    detail: str = ""
    code: int | None = None  # the HTTP status incident.io answered with, if it answered
    body: str = ""  # the start of its reply (for the log and for error messages)

    def describe(self, status: str = "firing") -> str:
        """The one-line result the UI shows: "Sent to incident.io (202)", the error, or "not connected"."""
        if self.state == "sent":
            return f"{'Resolution sent' if status == 'resolved' else 'Sent'} to incident.io ({self.code})"
        if self.state == "not_configured":
            return "incident.io not connected"
        if self.state == "simulated":
            return "Simulated race: nothing sent to incident.io"
        return f"incident.io error: {self.detail}"

    @property
    def label(self) -> str:
        return self.describe()


def _credentials() -> tuple[str, str] | None:
    """Read at call time (not import time) so changing .env and restarting is all it takes."""
    url = os.environ.get("INCIDENT_IO_URL", "").strip()
    token = os.environ.get("INCIDENT_IO_TOKEN", "").strip()
    return (url, token) if url.startswith("https://") and token else None


def is_configured() -> bool:
    return _credentials() is not None


def _short(text: str | None, limit: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_race_error_alert(race_id: str, error: str) -> dict:
    """A bug on our side (not a store): the whole race crashed."""
    return {
        "title": "Red flag: Grocery Grand Prix race crashed",
        "description": _short(error, 1000),
        "status": "firing",
        "deduplication_key": f"{race_id}-server-error",
        "metadata": {"race_id": race_id, "kind": "server_error"},
    }


async def send_alert(payload: dict, *, simulated: bool = False) -> AlertOutcome:
    """POST one alert to incident.io. Never raises."""
    if simulated:
        return AlertOutcome("simulated")
    creds = _credentials()
    if creds is None:
        return AlertOutcome("not_configured")
    url, token = creds

    body = {key: value for key, value in payload.items() if value is not None}
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    last = "no response"
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        for attempt in (1, 2):  # one retry, for network blips and 5xx only
            try:
                response = await client.post(url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                last = f"{type(exc).__name__}"
                log.warning("incident.io %s -> network error %s", body.get("deduplication_key", "?"), last)
            else:
                reply = _short(response.text, 300)
                log.info("incident.io %s -> HTTP %s %s", body.get("deduplication_key", "?"), response.status_code, reply)
                if response.is_success:
                    return AlertOutcome("sent", f"HTTP {response.status_code}", response.status_code, reply)
                last = f"HTTP {response.status_code}"
                if response.status_code < 500:  # 401/403/404/422: retrying won't help
                    return AlertOutcome("error", f"{last} {_short(response.text, 160)}".strip(), response.status_code, reply)
            if attempt == 1:
                await asyncio.sleep(1.0)
    return AlertOutcome("error", last)


async def send_test_alert() -> AlertOutcome:
    """A clearly labelled test alert, to check the wiring (and for the demo screenshot)."""
    return await send_alert(
        {
            "title": "[TEST] Grocery Grand Prix alert pipeline check",
            "description": "Sent on purpose to check that alerts reach incident.io. Nothing is wrong.",
            "status": "firing",
            "deduplication_key": f"test-{int(asyncio.get_running_loop().time())}",
            "metadata": {"kind": "test"},
        }
    )


if __name__ == "__main__":  # python alerts.py   -> sends one test alert
    from dotenv import load_dotenv

    load_dotenv()
    outcome = asyncio.run(send_test_alert())
    print(f"status code: {outcome.code}" if outcome.code else "status code: none (no HTTP answer)")
    print(outcome.label)
    if outcome.body:
        print(f"reply: {outcome.body}")
    sys.exit(0 if outcome.state == "sent" else 1)
