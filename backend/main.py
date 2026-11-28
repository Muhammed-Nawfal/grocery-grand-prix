"""FastAPI server: start a race, and stream live updates to the browser with Server-Sent Events (SSE).

Run from the backend/ folder:
    .venv/bin/uvicorn main:app --reload --port 8000

Endpoints:
    GET  /api/config              stores, default shopping list and limits (the UI reads this on load)
    POST /api/races               start a race       body: {"items": [...], "stores": [...], "rank_by": "standard"}
    GET  /api/races/{id}          current state of a race (handy for debugging with curl)
    GET  /api/races/{id}/stream   LIVE updates (SSE): one full snapshot each time anything changes
    POST /api/races/{id}/stop     stop a running race (also cancels the H browsers)

How the live updates work: the race code calls `on_update` whenever something happens (agent started, step 7,
finished...). We record that in a Race object and bump its `version` number. The stream endpoint keeps the browser's
connection open and, whenever the version changes, sends the whole current state. Sending the WHOLE state (not just
the change) means the page can reconnect at any moment and instantly catch up.

Everything is kept in memory for now. Supabase persistence comes later.
"""

import asyncio
import json
import os
import time
import uuid
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from agents import StoreRun
from compare import Leaderboard, build_leaderboard
from race import DEFAULT_ITEMS, run_race
from stores import DEFAULT_STORES, STORES

SIMULATED = os.environ.get("SIMULATE") == "1"  # scripted fake stores, no credits (see simulation.py)
if SIMULATED:
    import simulation

    simulation.install()

MAX_ITEMS = 8  # your guardrail says 5 for the demo; this is only a hard cap to protect credits
STREAM_POLL_S = 0.25  # how often the stream checks whether anything changed
PING_EVERY_S = 15  # keep-alive comment so browsers and proxies don't close an idle connection

app = FastAPI(title="Grocery Grand Prix")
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


class Race:
    """One race in progress (or finished): its lanes, and the leaderboard once everyone is done."""

    def __init__(self, request: StartRace):
        self.id = uuid.uuid4().hex[:10]
        self.items = request.items
        self.store_keys = request.stores
        self.rank_by = request.rank_by
        self.phase = "running"  # running | done | stopped | error
        self.error: str | None = None
        self.lanes = {key: Lane(store_key=key, store_name=STORES[key].name) for key in self.store_keys}
        self.leaderboard: Leaderboard | None = None
        self.version = 0  # goes up every time anything changes; the stream watches this number
        self.task: asyncio.Task | None = None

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
        self.touch()

    def snapshot(self) -> dict:
        """The complete current state, as plain data the browser can read."""
        return {
            "id": self.id,
            "phase": self.phase,
            "error": self.error,
            "items": self.items,
            "rank_by": self.rank_by,
            "lanes": [self.lanes[key].model_dump() for key in self.store_keys],
            "leaderboard": self.leaderboard.model_dump(mode="json") if self.leaderboard else None,
            "server_time": time.time(),
        }

    async def execute(self) -> None:
        """Run the race to the end (this is what runs in the background after POST /api/races)."""
        try:
            runs = await run_race(self.items, self.store_keys, self.on_update)
            self.leaderboard = build_leaderboard(runs, self.items, self.rank_by)
            self.phase = "done"
        except asyncio.CancelledError:  # the user pressed stop
            self.phase = "stopped"
            for lane in self.lanes.values():
                if lane.status in ("waiting", "running"):
                    lane.status, lane.message = "stopped", "stopped by user"
            raise
        except Exception as exc:  # a bug on our side: show it instead of hanging the page forever
            self.phase, self.error = "error", f"{type(exc).__name__}: {exc}"
        finally:
            self.touch()  # wake the stream so it sends the final state


races: dict[str, Race] = {}
latest_race_id: str | None = None  # lets the page re-attach to the current race after a refresh

# ---------------------------------------------------------------- endpoints


@app.get("/api/config")
def get_config() -> dict:
    """What the UI needs to draw itself before any race has started."""
    return {
        "stores": [{"key": s.key, "name": s.name, "loyalty_scheme": s.loyalty_scheme} for s in STORES.values()],
        "default_stores": DEFAULT_STORES,
        "default_items": DEFAULT_ITEMS,
        "max_items": MAX_ITEMS,
        "simulated": SIMULATED,  # the UI shows a banner when True, so a fake race is never mistaken for a live one
    }


@app.post("/api/races", status_code=201)
async def start_race(request: StartRace) -> dict:
    # Only one race at a time: each race uses all of your H session slots, and credits are limited.
    if any(race.phase == "running" for race in races.values()):
        raise HTTPException(409, "a race is already running. Wait for it to finish or stop it")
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
        if race.phase != "running":
            yield "event: end\ndata: {}\n\n"  # tells the page the race is over
            return
        if time.monotonic() - last_sent > PING_EVERY_S:
            yield ": ping\n\n"  # a comment line: ignored by the browser, keeps the connection alive
            last_sent = time.monotonic()
        await asyncio.sleep(STREAM_POLL_S)
