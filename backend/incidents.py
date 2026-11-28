"""In-app incident system: a red flag becomes an incident that is worked through, step by step, on screen.

Life of an incident (one per store per race):
    firing                 a store was blocked / failed. Retries and the search fallback are running.
    resolved               a retry got real prices from the store's own site.
    resolved_via_fallback  only the search fallback worked: prices are ESTIMATES, not read on the store's page.
    needs_human            everything failed. The race carried on without this store.

This module only WATCHES the race (it reads the same updates the lanes get), so the retry logic in agents.py
stays the single place that decides what to try. Each incident also knows how to describe itself in incident.io's
alert-event format; alerts.py posts that payload only if INCIDENT_IO_URL and INCIDENT_IO_TOKEN are set.

Nothing here raises into the race: a bug in incident bookkeeping must never break a price comparison.
"""

import re
import time
import uuid
from typing import Callable

from pydantic import BaseModel, Field

from agents import StoreRun

FIRING, RESOLVED, RESOLVED_VIA_FALLBACK, NEEDS_HUMAN = "firing", "resolved", "resolved_via_fallback", "needs_human"

# Tesco's block page shows e.g. "Reference ID: 0.23c35068.1795868382.c339ce1e". We only get it if the agent copied it
# into its notes, so this is best effort and the field stays empty otherwise.
_REFERENCE = re.compile(r"(?:reference|ref)\s*(?:id|number|code)?\s*[:#]?\s*([0-9a-f]+(?:\.[0-9a-f]+){2,})", re.IGNORECASE)


class TimelineEvent(BaseModel):
    at: float  # unix seconds
    text: str  # one short line


class Incident(BaseModel):
    id: str
    race_id: str
    store_key: str
    store: str
    kind: str  # blocked | failed: what first went wrong
    problem: str  # the agent's own explanation, short
    session_url: str | None = None  # live view of the browser that hit the problem
    exit_ip: str | None = None  # the IP the store saw, e.g. "82.35.246.82"
    exit_org: str | None = None  # that IP's network, e.g. "AS5089 Virgin Media Limited (GB)"
    steps: int = 0  # how far the agent had got when this was last updated
    retries: int = 0  # how many extra sessions have been started after the first
    reference_id: str | None = None  # the store's block-page reference, if the agent copied it
    status: str = FIRING
    created_at: float
    resolved_at: float | None = None
    timeline: list[TimelineEvent] = Field(default_factory=list)
    alert: str | None = None  # the real result of the latest incident.io POST, e.g. "Sent to incident.io (202)"
    alert_state: str = "none"  # none | sending | sent | error | not_connected | simulated  (the UI colours by this)

    def note(self, text: str) -> None:
        if not self.timeline or self.timeline[-1].text != text:  # no stuttering repeats
            self.timeline.append(TimelineEvent(at=time.time(), text=text))

    def to_alert_payload(self) -> dict:
        """This incident as an incident.io alert event. Never contains a postcode, shopping list or any key."""
        problem = self.problem.rstrip(". ")
        if self.status == RESOLVED_VIA_FALLBACK:
            description = f"{problem}. Recovered only through the search fallback: prices are estimates, not read on the store's own page."
        elif self.status == RESOLVED:
            description = f"{problem}. Recovered on a retry: prices were read normally from the store's own site."
        elif self.status == NEEDS_HUMAN:
            description = f"{problem}. All attempts failed."
        else:
            description = self.problem
        metadata = {
            "store": self.store,
            "exit_ip": self.exit_ip,
            "org": self.exit_org,
            "reference_id": self.reference_id,
            "step": self.steps,
            "retries": self.retries,
        }
        return {
            "title": f"{self.store} agent blocked by bot protection" if self.kind == "blocked" else f"{self.store} agent failed",
            "description": description,
            "status": "resolved" if self.status in (RESOLVED, RESOLVED_VIA_FALLBACK) else "firing",
            "deduplication_key": f"{self.race_id}-{self.store_key}",
            "source_url": self.session_url,  # the H live view of the session that hit the problem
            "metadata": {key: value for key, value in metadata.items() if value is not None},
        }

    def snapshot(self) -> dict:
        data = self.model_dump()
        data["alert_payload"] = self.to_alert_payload()
        return data


def _short(text: str | None, limit: int = 160) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _egress(run: StoreRun) -> tuple[str | None, str | None]:
    """(exit IP, its network) as the agent read them from ipinfo.io, or (None, None)."""
    egress = run.result.egress if run.result and run.result.egress else None
    if egress and egress.ip:
        org = f"{egress.org or 'unknown network'}" + (f" ({egress.country})" if egress.country else "")
        return egress.ip, org
    return None, None


def _reference(run: StoreRun) -> str | None:
    notes = run.result.notes if run.result else None
    found = _REFERENCE.search(f"{run.error or ''} {notes or ''}")
    return found.group(1) if found else None


class IncidentBook:
    """All the incidents of one race. `on_change(incident, send_alert)` is told whenever one changes."""

    def __init__(self, race_id: str, on_change: Callable[[Incident, bool], None]):
        self.race_id = race_id
        self.on_change = on_change
        self.by_store: dict[str, Incident] = {}

    # ---- called by the race, with the same events the lanes get

    def on_update(self, run: StoreRun, message: str) -> None:
        try:
            self._on_update(run, message)
        except Exception:  # bookkeeping must never break a race
            pass

    def on_finished(self, run: StoreRun) -> None:
        try:
            self._on_finished(run)
        except Exception:
            pass

    def abandon(self) -> None:
        """The race was stopped by the user while incidents were still open."""
        for incident in self.by_store.values():
            if incident.status == FIRING:
                incident.note("Race stopped before recovery")
                incident.status = NEEDS_HUMAN
                self.on_change(incident, False)

    def snapshot(self) -> list[dict]:
        return [incident.snapshot() for incident in self.by_store.values()]

    # ---- internals

    def _open(self, run: StoreRun) -> Incident:
        incident = Incident(
            id=uuid.uuid4().hex[:8],
            race_id=self.race_id,
            store_key=run.store_key,
            store=run.store_name,
            kind="blocked" if run.status == "blocked" else "failed",
            problem=_short(run.error) or f"{run.store_name} ended as {run.status}.",
            session_url=run.watch_url,
            exit_ip=_egress(run)[0],
            exit_org=_egress(run)[1],
            steps=run.steps,
            retries=max(0, run.attempts - 1),
            reference_id=_reference(run),
            created_at=time.time(),
        )
        incident.note("Blocked by bot protection" if incident.kind == "blocked" else "Agent failed")
        self.by_store[run.store_key] = incident
        self.on_change(incident, True)  # True: send the "firing" alert
        return incident

    def _on_update(self, run: StoreRun, message: str) -> None:
        incident = self.by_store.get(run.store_key)
        if incident is None:
            if run.status not in ("blocked", "failed"):
                return
            incident = self._open(run)
        if incident.status != FIRING:
            return
        incident.steps, incident.retries = run.steps, max(0, run.attempts - 1)
        text = _timeline_text(message)
        if text:
            incident.note(text)
            self.on_change(incident, False)

    def _on_finished(self, run: StoreRun) -> None:
        incident = self.by_store.get(run.store_key)
        if incident is not None and incident.status == FIRING:
            incident.steps, incident.retries = run.steps, max(0, run.attempts - 1)
        if run.status == "done":
            if incident is None or incident.status != FIRING:
                return
            incident.status = RESOLVED_VIA_FALLBACK if run.fallback else RESOLVED
            incident.resolved_at = time.time()
            incident.note(
                "Recovered with the search fallback: prices are estimates"
                if run.fallback
                else f"Recovered: prices read on attempt {run.attempts}"
            )
            self.on_change(incident, True)  # True: send the "resolved" alert
        elif run.status in ("blocked", "failed"):
            if incident is None:
                incident = self._open(run)
            incident.exit_ip, incident.exit_org = incident.exit_ip or _egress(run)[0], incident.exit_org or _egress(run)[1]
            incident.reference_id = incident.reference_id or _reference(run)
            incident.status = NEEDS_HUMAN
            incident.note("All attempts failed: needs a human")
            self.on_change(incident, False)


def _timeline_text(message: str) -> str | None:
    """Turn a race message into one short timeline line, or None if it is not worth a line."""
    if message == "started":
        return "New browser session started"
    if "trying again" in message:
        found = re.search(r"\((\d+/\d+)\)", message)
        return f"Retry {found.group(1)} after block" if found else "Retrying after block"
    if "retrying once" in message:
        return "Retrying once after a temporary problem"
    if "search fallback" in message:
        return "Trying the search fallback (official site only)"
    return None
