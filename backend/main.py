"""FastAPI server: start a race, and stream live updates to the browser with Server-Sent Events (SSE).

Run from the backend/ folder:
    .venv/bin/uvicorn main:app --reload --port 8000

Endpoints:
    GET  /api/config              stores, default shopping list and limits (the UI reads this on load)
    POST /api/races               start a race       body: {"items": [...], "stores": [...], "rank_by": "standard"}
    GET  /api/races/{id}          current state of a race (handy for debugging with curl)
    GET  /api/races/{id}/stream   LIVE updates (SSE): one full snapshot each time anything changes
    POST /api/races/{id}/stop     stop a running race (also cancels the H browsers)
    POST /api/races/{id}/basket           build the basket at the winner, in the user's own Chrome (needs a finished race)
    POST /api/races/{id}/basket/decision  the user's Approve / Reject         body: {"approve": true}
    POST /api/races/{id}/basket/stop      stop the basket build

How the live updates work: the race code calls `on_update` whenever something happens (agent started, step 7,
finished...). We record that in a Race object and bump its `version` number. The stream endpoint keeps the browser's
connection open and, whenever the version changes, sends the whole current state. Sending the WHOLE state (not just
the change) means the page can reconnect at any moment and instantly catch up.

Everything is kept in memory for now. Supabase persistence comes later.
"""

import asyncio
import json
import os
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

import alerts
import basket as basket_mod
import incidents
import memory
import voice
from agents import StoreRun
from compare import Leaderboard, build_leaderboard
from race import DEFAULT_ITEMS, run_race
from stores import DEFAULT_STORES, STORES

SIMULATED = os.environ.get("SIMULATE") == "1"  # scripted fake stores, no credits (see simulation.py)
# SIMULATE_BASKET=1 fakes only the basket build (so you can try the approval screen without opening Chrome).
BASKET_SIMULATED = SIMULATED or os.environ.get("SIMULATE_BASKET") == "1"
if SIMULATED:
    import simulation

    simulation.install()
if BASKET_SIMULATED:
    import simulation

    simulation.install_basket()

MAX_ITEMS = 8  # your guardrail says 5 for the demo; this is only a hard cap to protect credits
STREAM_POLL_S = 0.25  # how often the stream checks whether anything changed
PING_EVERY_S = 15  # keep-alive comment so browsers and proxies don't close an idle connection

@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    # Server is stopping (Ctrl+C or restart): tell H to stop every running browser. A killed process cannot do this
    # later, and the sessions would otherwise run on, holding your slots and using credits until their time limit.
    tasks = []
    for race in races.values():
        for task in (race.task, race.basket.task if race.basket else None):
            if task is not None and not task.done():
                task.cancel()
                tasks.append(task)
    if tasks:
        await asyncio.wait(tasks, timeout=10)


app = FastAPI(title="Grocery Grand Prix", lifespan=lifespan)
# The React dev server (Vite) runs on another port, so the browser needs permission to call this API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------- data shapes


class StartRace(BaseModel):
    """The request body for POST /api/races."""

    items: list[str] = Field(default_factory=lambda: list(DEFAULT_ITEMS))
    stores: list[str] = Field(default_factory=lambda: list(DEFAULT_STORES))
    rank_by: Literal["standard", "loyalty"] = "standard"
    # Optional: the shopper's UK postcode. Lets the agents read what delivery costs there (it is never shown to the
    # stores' accounts or stored: it only goes into the agents' instructions for this race).
    postcode: str | None = None

    @field_validator("postcode")
    @classmethod
    def check_postcode(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        compact = re.sub(r"\s+", "", value).upper()
        if not re.fullmatch(r"[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}", compact):
            raise ValueError("that does not look like a UK postcode (for example SW1A 1AA)")
        return f"{compact[:-3]} {compact[-3:]}"

    @field_validator("items")
    @classmethod
    def check_items(cls, items: list[str]) -> list[str]:
        cleaned = [" ".join(item.split()) for item in items if item.strip()]
        if not cleaned:
            raise ValueError("add at least one item to the shopping list")
        if len(cleaned) > MAX_ITEMS:
            raise ValueError(f"at most {MAX_ITEMS} items per race")
        if any(len(item) > 80 for item in cleaned):
            raise ValueError("each item must be under 80 characters")
        return cleaned

    @field_validator("stores")
    @classmethod
    def check_stores(cls, stores: list[str]) -> list[str]:
        unknown = [key for key in stores if key not in STORES]
        if unknown:
            raise ValueError(f"unknown store(s): {', '.join(unknown)}. Choose from: {', '.join(STORES)}")
        unique = list(dict.fromkeys(stores))  # drop duplicates, keep order
        if not unique:
            raise ValueError("choose at least one store")
        return unique


class Lane(BaseModel):
    """One store's lane on the race track: what the UI draws for it."""

    store_key: str
    store_name: str
    status: str = "waiting"  # waiting | running | done | blocked (red flag) | failed | stopped
    message: str = "waiting for a browser"  # latest event, e.g. "step 7"
    steps: int = 0
    started_at: float | None = None  # unix seconds. The UI ticks the clock itself between updates
    finished_at: float | None = None
    watch_url: str | None = None  # live view of this store's browser
    error: str | None = None
    alert: str | None = None  # what happened to this lane's incident.io alert, e.g. "alert sent to incident.io"
    memory_hits: int = 0  # how many items started from a remembered product page (see memory.py)
    baseline_steps: int | None = None  # steps the last race WITHOUT memory took at this store: the UI compares against it


class Basket:
    """The basket build for one race: runs the agent in the user's Chrome and holds the approval question."""

    def __init__(self, race: "Race", store_key: str, items: list[basket_mod.BasketItem]):
        self.race = race
        self.store_key = store_key
        self.items = items
        self.run = basket_mod.BasketRun(store_key=store_key, store_name=STORES[store_key].name)
        self.started_at = time.time()
        self.finished_at: float | None = None
        self.approval_deadline: float | None = None  # unix seconds: the UI shows a countdown to this
        self._decision: asyncio.Future | None = None
        self.task: asyncio.Task | None = None

    @property
    def active(self) -> bool:
        return self.run.status in ("pending", "running", "awaiting_approval")

    def on_update(self, run: basket_mod.BasketRun) -> None:
        self.run = run  # run_basket owns the live BasketRun: always show the latest one
        if not self.active and self.finished_at is None:
            self.finished_at = time.time()
        self.race.touch()

    async def ask_user(self, summary: str) -> str:
        """Called by the agent's request_approval tool. Waits for the user's click, or auto-rejects after a while."""
        self._decision = asyncio.get_running_loop().create_future()
        self.approval_deadline = time.time() + basket_mod.APPROVAL_TIMEOUT_S
        self.race.touch()
        try:
            approved = await asyncio.wait_for(self._decision, timeout=basket_mod.APPROVAL_TIMEOUT_S)
        except asyncio.TimeoutError:
            return f"rejected: no answer within {basket_mod.APPROVAL_TIMEOUT_S // 60} minutes"
        finally:
            self.approval_deadline = None
        return "approved" if approved else "rejected: the shopper said no"

    def decide(self, approve: bool) -> None:
        if self.run.status != "awaiting_approval" or self._decision is None or self._decision.done():
            raise HTTPException(409, "there is nothing waiting for your approval")
        self._decision.set_result(approve)

    def snapshot(self) -> dict:
        run = self.run
        result = run.result
        return {
            "store_key": self.store_key,
            "store_name": run.store_name,
            "status": run.status,  # pending | running | awaiting_approval | approved | rejected | failed | stopped
            "message": run.message,
            "steps": run.steps,
            "watch_url": run.watch_url,
            "summary": run.summary,  # the basket as the agent read it, shown while we wait for approval
            "approval_deadline": self.approval_deadline,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": run.error,
            "needs_login": run.needs_login,  # failed because the store wanted a sign-in
            "login_url": STORES[self.store_key].home_url if run.needs_login else None,  # the store's site: it has the Sign in link
            "basket_url": result.basket_page_url if result else None,  # the store's basket page, as read by the agent
            "missing": run.missing,  # requested items the agent did not see in the basket (empty = all there)
            "result": result.model_dump(mode="json") if result else None,
            "simulated": BASKET_SIMULATED,
        }

    async def execute(self) -> None:
        try:
            await basket_mod.run_basket(STORES[self.store_key], self.items, self.ask_user, self.on_update)
        except asyncio.CancelledError:
            self.run.status, self.run.message = "stopped", "stopped by user"
            raise
        finally:
            self.finished_at = self.finished_at or time.time()
            self.race.touch()


class Race:
    """One race in progress (or finished): its lanes, and the leaderboard once everyone is done."""

    def __init__(self, request: StartRace):
        self.id = uuid.uuid4().hex[:10]
        self.items = request.items
        self.store_keys = request.stores
        self.rank_by = request.rank_by
        self.postcode = request.postcode  # kept in memory only, and never sent back to the browser
        self.phase = "running"  # running | done | stopped | error
        self.error: str | None = None
        self.lanes = {
            key: Lane(
                store_key=key,
                store_name=STORES[key].name,
                memory_hits=memory.count_hits(STORES[key], self.items),
                baseline_steps=memory.baseline_steps(key),
            )
            for key in self.store_keys
        }
        self.leaderboard: Leaderboard | None = None
        self.version = 0  # goes up every time anything changes; the stream watches this number
        self.task: asyncio.Task | None = None
        self.basket: Basket | None = None  # set when the user asks us to build the basket
        self.alert_tasks: set[asyncio.Task] = set()  # keeps alert sends alive until they finish
        self._alert_chain: dict[str, asyncio.Task] = {}  # the latest alert send per incident, so they go out in order
        self.incidents = incidents.IncidentBook(self.id, self._incident_changed)  # red flags worked through on screen

    def touch(self) -> None:
        self.version += 1

    def on_update(self, run: StoreRun, message: str) -> None:
        """Called by the race code whenever a store does something. Copies it into that store's lane."""
        lane = self.lanes[run.store_key]
        lane.message = message
        lane.steps = run.steps
        lane.watch_url = run.watch_url
        lane.status = "waiting" if run.status == "pending" else run.status
        if run.status == "running" and lane.started_at is None:
            lane.started_at = time.time()
        if run.status in ("done", "blocked", "failed"):
            lane.finished_at = time.time()
            lane.error = run.error
        self.incidents.on_update(run, message)
        self.touch()

    def on_finished(self, run: StoreRun) -> None:
        """One store has ended: close or escalate its incident, if it had one."""
        self.incidents.on_finished(run)
        memory.remember_run(STORES[run.store_key], run, self.items, self.lanes[run.store_key].memory_hits)
        self.touch()

    def _incident_changed(self, incident: incidents.Incident, send: bool) -> None:
        """An incident opened, moved on or closed. `send` = tell incident.io too (only if it is connected)."""
        self.touch()
        if send:
            self._send_alert(incident.to_alert_payload(), self.lanes.get(incident.store_key), incident)

    def _send_alert(self, payload: dict, lane: Lane | None, incident: incidents.Incident | None = None) -> None:
        """POST one alert to incident.io in the background (the race never waits for it).

        Alerts for the same incident go out in order, so "resolved" can never overtake "firing".
        """
        key = payload.get("deduplication_key", "")
        previous = self._alert_chain.get(key)

        async def send() -> None:
            if previous is not None:
                await asyncio.gather(previous, return_exceptions=True)
            if incident is not None and alerts.is_configured() and not SIMULATED:
                incident.alert, incident.alert_state = "Sending to incident.io…", "sending"
                self.touch()
            outcome = await alerts.send_alert(payload, simulated=SIMULATED)
            text = outcome.describe(payload.get("status", "firing"))
            if lane is not None:
                lane.alert = text
            if incident is not None:
                incident.alert = text
                incident.alert_state = {"sent": "sent", "error": "error", "not_configured": "not_connected"}.get(outcome.state, outcome.state)
            self.touch()

        task = asyncio.create_task(send())
        self._alert_chain[key] = task
        self.alert_tasks.add(task)
        task.add_done_callback(self.alert_tasks.discard)

    def snapshot(self) -> dict:
        """The complete current state, as plain data the browser can read."""
        return {
            "id": self.id,
            "phase": self.phase,
            "error": self.error,
            "items": self.items,
            "rank_by": self.rank_by,
            "postcode_used": self.postcode is not None,
            "lanes": [self.lanes[key].model_dump() for key in self.store_keys],
            "leaderboard": self.leaderboard.model_dump(mode="json") if self.leaderboard else None,
            "basket": self.basket.snapshot() if self.basket else None,
            "incidents": self.incidents.snapshot(),
            "steps_total": sum(lane.steps for lane in self.lanes.values()),
            "server_time": time.time(),
        }

    async def execute(self) -> None:
        """Run the race to the end (this is what runs in the background after POST /api/races)."""
        try:
            runs = await run_race(self.items, self.store_keys, self.on_update, self.postcode, on_finished=self.on_finished)
            self.leaderboard = build_leaderboard(runs, self.items, self.rank_by)
            self.phase = "done"
        except asyncio.CancelledError:  # the user pressed stop
            self.phase = "stopped"
            self.incidents.abandon()
            for lane in self.lanes.values():
                if lane.status in ("waiting", "running"):
                    lane.status, lane.message = "stopped", "stopped by user"
            raise
        except Exception as exc:  # a bug on our side: show it instead of hanging the page forever
            self.phase, self.error = "error", f"{type(exc).__name__}: {exc}"
            self._send_alert(alerts.build_race_error_alert(self.id, self.error), None)
        finally:
            self.touch()  # wake the stream so it sends the final state


races: dict[str, Race] = {}
latest_race_id: str | None = None  # lets the page re-attach to the current race after a refresh

# ---------------------------------------------------------------- endpoints


app.include_router(voice.router)  # POST /api/transcribe (ElevenLabs speech to text)


@app.get("/api/config")
def get_config() -> dict:
    """What the UI needs to draw itself before any race has started."""
    return {
        "stores": [{"key": s.key, "name": s.name, "loyalty_scheme": s.loyalty_scheme} for s in STORES.values()],
        "default_stores": DEFAULT_STORES,
        "default_items": DEFAULT_ITEMS,
        "max_items": MAX_ITEMS,
        "basket_simulated": BASKET_SIMULATED,
        "postcode_supported": True,  # the UI can show a postcode box: it makes the agents read the delivery charge
        "approval_timeout_s": basket_mod.APPROVAL_TIMEOUT_S,
        "alerts_configured": alerts.is_configured() and not SIMULATED,  # incident.io is connected and live
        "simulated": SIMULATED,  # the UI shows a banner when True, so a fake race is never mistaken for a live one
    }


@app.post("/api/alerts/test")
async def test_alert() -> dict:
    """Send one clearly labelled [TEST] alert to incident.io, to check the wiring before the demo."""
    outcome = await alerts.send_test_alert()
    return {"state": outcome.state, "label": outcome.label, "detail": outcome.detail, "status_code": outcome.code}


@app.post("/api/races", status_code=201)
async def start_race(request: StartRace) -> dict:
    # Only one race at a time: each race uses all of your H session slots, and credits are limited.
    if any(race.phase == "running" for race in races.values()):
        raise HTTPException(409, "a race is already running. Wait for it to finish or stop it")
    if any(race.basket and race.basket.active for race in races.values()):
        raise HTTPException(409, "a basket is being built. Wait for it to finish or stop it")
    global latest_race_id
    race = Race(request)
    races[race.id] = race
    latest_race_id = race.id
    race.task = asyncio.create_task(race.execute())  # runs in the background; we return immediately
    return {"id": race.id}


@app.get("/api/races/latest")  # must come before /api/races/{race_id}, or "latest" would be read as an id
def get_latest_race() -> dict:
    return _find(latest_race_id or "").snapshot()


@app.get("/api/races/{race_id}")
def get_race(race_id: str) -> dict:
    return _find(race_id).snapshot()


@app.get("/api/races/{race_id}/stream")
async def stream_race(race_id: str) -> StreamingResponse:
    race = _find(race_id)
    return StreamingResponse(
        _event_stream(race),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},  # no buffering: updates must arrive live
    )


@app.post("/api/races/{race_id}/stop")
async def stop_race(race_id: str) -> dict:
    race = _find(race_id)
    if race.phase == "running" and race.task is not None:
        race.task.cancel()
        await asyncio.gather(race.task, return_exceptions=True)  # wait until the H browsers have been told to stop
    return {"id": race.id, "phase": race.phase}


class StartBasket(BaseModel):
    store_key: str | None = None  # defaults to the race winner


class Decision(BaseModel):
    approve: bool


@app.post("/api/races/{race_id}/basket", status_code=201)
async def start_basket(race_id: str, request: StartBasket) -> dict:
    """Phase 1: add the race's items to the basket at the winning store, then wait for the user to approve."""
    race = _find(race_id)
    if race.phase != "done" or race.leaderboard is None:
        raise HTTPException(409, "finish a race first: the basket is built at the winner")
    if any(r.basket and r.basket.active for r in races.values()):
        raise HTTPException(409, "a basket is already being built")
    store_key = request.store_key or race.leaderboard.winner_key
    entry = next((e for e in race.leaderboard.entries if e.store_key == store_key), None)
    if entry is None or entry.rank is None:
        raise HTTPException(422, "there is no ranked store to build a basket at")
    items = [
        basket_mod.BasketItem(requested=line.requested, product_name=line.product_name, size=line.size,
                              product_url=line.product_url)
        for line in entry.items
        if line.available
    ]
    if not items:
        raise HTTPException(422, f"{entry.store_name} has no available items to add")
    race.basket = Basket(race, entry.store_key, items)
    race.basket.task = asyncio.create_task(race.basket.execute())
    race.touch()
    return {"id": race.id, "store_key": entry.store_key}


@app.post("/api/races/{race_id}/basket/decision")
async def decide_basket(race_id: str, decision: Decision) -> dict:
    race = _find(race_id)
    if race.basket is None:
        raise HTTPException(404, "no basket in progress")
    race.basket.decide(decision.approve)
    return {"ok": True}


@app.post("/api/races/{race_id}/basket/stop")
async def stop_basket(race_id: str) -> dict:
    race = _find(race_id)
    if race.basket and race.basket.active and race.basket.task is not None:
        race.basket.task.cancel()
        await asyncio.gather(race.basket.task, return_exceptions=True)
    return {"status": race.basket.run.status if race.basket else None}


# ---------------------------------------------------------------- helpers


def _find(race_id: str) -> Race:
    race = races.get(race_id)
    if race is None:
        raise HTTPException(404, "no such race")
    return race


async def _event_stream(race: Race):
    """Yield SSE messages. Each message is the text 'data: <json>' followed by a blank line."""
    last_version = -1
    last_sent = time.monotonic()
    while True:
        if race.version != last_version:  # something changed since we last sent: send the full state
            last_version = race.version
            yield f"data: {json.dumps(race.snapshot())}\n\n"
            last_sent = time.monotonic()
        if race.phase != "running" and not (race.basket and race.basket.active):
            yield "event: end\ndata: {}\n\n"  # tells the page the race is over
            return
        if time.monotonic() - last_sent > PING_EVERY_S:
            yield ": ping\n\n"  # a comment line: ignored by the browser, keeps the connection alive
            last_sent = time.monotonic()
        await asyncio.sleep(STREAM_POLL_S)
