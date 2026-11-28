"""H session runners: build the prompt for a store, run ONE agent session, and never crash the race.

The key idea: run_store() ALWAYS returns a StoreRun, even when things go wrong (blocked, timed out,
bad answer, API error). The failure is recorded in the StoreRun, so one broken store can never stop
the other stores from finishing.
"""

import asyncio
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from dotenv import load_dotenv
from hai_agents import AsyncClient
from hai_agents.core import ApiError
from hai_agents.polling import AnswerValidationError, SessionTimeoutError

from schemas import StoreResult
from stores import Store

# Load backend/.env (the SDK reads real environment variables, not the file itself).
load_dotenv(Path(__file__).parent / ".env")

# ---------------------------------------------------------------- settings (override in .env)

AGENT = os.environ.get("H_AGENT", "h/web-surfer-flash")  # fallback if flash struggles: h/web-surfer-pro
# Budgets so a stuck agent can't hang the race. At MAX_TIME_S, H asks the agent to answer with what it has.
MAX_TIME_S = int(os.environ.get("MAX_TIME_S", "420"))
MAX_STEPS = int(os.environ.get("MAX_STEPS", "80"))
# Route the browser through a UK residential IP (turn on if a store blocks us).
USE_GB_PROXY = os.environ.get("USE_GB_PROXY", "").lower() in ("1", "true", "yes")
# Only used if a store insists on a postcode before showing prices. Leave empty to let the agent report it instead.
DELIVERY_POSTCODE = os.environ.get("DELIVERY_POSTCODE", "").strip()

# How often (seconds) we ask H how many steps the agent has taken, for the live progress line.
STEP_POLL_S = 4

# H statuses that mean "the agent has answered". "idle" also counts: the agent finished and is just waiting.
FINISHED_OK = ("completed", "idle")
# H error codes worth ONE automatic retry (temporary platform problems, not our fault or the store's).
RETRYABLE_CODES = ("environment_error", "internal")


# ---------------------------------------------------------------- the result of one store's run


@dataclass
class StoreRun:
    """Everything we know about one store's run. The UI and the comparison code both read this."""

    store_key: str
    store_name: str
    # pending -> running -> done | blocked | failed
    status: str = "pending"
    result: StoreResult | None = None  # the structured prices (None if the run failed)
    outcome: str | None = None  # the agent's own verdict: success / partial / infeasible / blocked
    error: str | None = None  # why it failed, in plain words
    session_id: str | None = None
    watch_url: str | None = None  # live-view / replay link for this store's browser
    steps: int = 0
    seconds: float = 0.0
    retryable: bool = False  # internal flag: should run_store try once more?


# Called whenever something worth showing happens (started, step count changed, finished).
# The terminal runner prints it; later the web server will push it to the browser over SSE.
UpdateCallback = Callable[[StoreRun, str], None]


def _ignore_updates(run: StoreRun, message: str) -> None:
    pass


# ---------------------------------------------------------------- prompt


def build_task(store: Store, items: list[str]) -> str:
    """The instruction text one agent receives. What to do NOW goes here, in `messages`."""
    item_lines = "\n".join(f"{i}. {item}  ->  {store.search_url_for(item)}" for i, item in enumerate(items, 1))
    if DELIVERY_POSTCODE:
        postcode_rule = f"If the site insists on a postcode before showing prices, enter {DELIVERY_POSTCODE}."
    else:
        postcode_rule = "If the site insists on a postcode before showing prices, stop and explain that in notes."
    return f"""\
You are comparing grocery prices at {store.name} (UK). This is READ ONLY: never log in, never add
anything to the basket, never go near checkout or payment.

FIRST, before anything else: open https://ipinfo.io/json in the browser and read the "ip", "country"
and "org" values from that page. Put them in the egress field exactly as shown. If the page does not
load, leave egress null and carry on. Do not guess. Then continue with the shopping below.

For EACH item below, in order:
1. Go directly to the search URL given next to the item. If that page does not show search results,
   use the site's own search box instead.
2. If a cookie banner appears, accept it. {postcode_rule}
3. Choose the product that matches the requested size. Pick the cheapest {store.own_brand} own-brand
   option (the {store.value_range} range counts) unless a brand is named in the request.
4. Record: product name, pack size, the standard price, the unit price text, and the product page URL.
5. Also look for a {store.loyalty_scheme} price: a separate member-only price shown next to the normal
   price. Put it in loyalty_price_gbp. If no such price is shown, leave it null. That is normal, so
   never invent one.
6. If the exact size is not sold, choose the closest option and explain in substitute_reason. If you
   must combine packs (for example 2 x 2 pints), say so there and report the price for the full amount.
7. If it is out of stock, choose the closest substitute and explain why in substitute_reason.

Items and search pages:
{item_lines}

Also record the delivery fee and minimum spend ONLY if they are visible without logging in.
Otherwise leave them null. Do not guess any number.
In notes, say in one short sentence whether you saw any {store.loyalty_scheme} prices on these items.
If a captcha or bot-protection page blocks you, stop and explain it in notes.
Return the answer only in the required format.
"""


def build_overrides(store: Store) -> dict:
    """Per-session tweaks to the pre-built agent's browser (keyed by path into the agent config)."""
    overrides = {
        # Visual mode so the agent can click. markdown=True also gives it the page text, which helps price reading.
        "agent.environments[kind=web].mode": {"type": "visual", "width": 1280, "height": 800, "markdown": True},
        "agent.environments[kind=web].start_url": store.home_url,
    }
    if USE_GB_PROXY:
        overrides["agent.environments[kind=web].network"] = {"managed_proxy": {"pool": "residential", "country": "GB"}}
    return overrides


# ---------------------------------------------------------------- running one store


async def run_store(
    client: AsyncClient, store: Store, items: list[str], on_update: UpdateCallback = _ignore_updates
) -> StoreRun:
    """Run one store's agent to the end. Never raises: failures are recorded in the returned StoreRun."""
    run = StoreRun(store_key=store.key, store_name=store.name)
    started = time.monotonic()

    for attempt in (1, 2):
        run.retryable = False
        try:
            await _run_once(client, store, items, run, on_update)
        except asyncio.CancelledError:
            raise  # the whole program is being stopped: let that through
        except Exception as exc:  # last-resort safety net: anything unexpected becomes a failed lane
            run.status, run.error = "failed", f"unexpected error: {exc!r}"
        if run.status != "failed" or not run.retryable or attempt == 2:
            break
        on_update(run, f"temporary problem ({run.error}), retrying once")

    run.seconds = time.monotonic() - started
    on_update(run, _finish_message(run))
    return run


async def _run_once(client: AsyncClient, store: Store, items: list[str], run: StoreRun, on_update) -> None:
    """One attempt: start the session, wait for the answer, fill in `run`."""
    run.status, run.error, run.result = "pending", None, None

    try:
        # start_session returns immediately with a handle, so we can show the live link while it works.
        handle = await client.start_session(
            agent=AGENT,
            messages=build_task(store, items),
            answer_schema=StoreResult,  # H forces the final answer to match this Pydantic model
            overrides=build_overrides(store),
            max_time_s=MAX_TIME_S,
            max_steps=MAX_STEPS,
        )
    except ApiError as err:  # e.g. 429 (no free slot) or 5xx (H having a bad moment)
        run.status, run.error = "failed", f"could not start session: HTTP {err.status_code}"
        run.retryable = err.status_code is not None and err.status_code >= 500
        return

    run.session_id = handle.id
    run.status = "running"
    session = await handle.get()
    run.watch_url = session.agent_view_url
    on_update(run, "started")

    # A side task that reports "step N" while the main code waits for the final answer.
    watcher = asyncio.create_task(_watch_steps(handle, run, on_update))
    try:
        # Outer guard slightly longer than H's own budget, in case H itself never reports back.
        result = await asyncio.wait_for(handle.wait_for_completion(), timeout=MAX_TIME_S + 120)
    except asyncio.CancelledError:
        await _cancel_quietly(handle)  # the race was stopped: tell H to stop this browser too, so it stops costing credits
        raise
    except AnswerValidationError as err:
        run.status, run.error = "failed", f"answer did not match the schema: {err}"
        return
    except (asyncio.TimeoutError, SessionTimeoutError):
        await _cancel_quietly(handle)
        run.status, run.error = "failed", f"no answer within {MAX_TIME_S + 120}s"
        return
    except ApiError as err:
        run.status, run.error = "failed", f"H API error while waiting: HTTP {err.status_code}"
        run.retryable = err.status_code is not None and err.status_code >= 500
        return
    finally:
        watcher.cancel()

    run.outcome = result.outcome
    answer = result.answer if isinstance(result.answer, StoreResult) else None
    if result.status == "idle":
        await _cancel_quietly(handle)  # agent is done: free its slot straight away

    # The agent's own `outcome` is only a self-assessment, so we also check what it actually returned.
    # An answer with no prices whose notes mention a bot wall is a block even if outcome says "success".
    has_prices = answer is not None and any(i.price_gbp is not None for i in answer.items)
    if result.outcome == "blocked" or (answer is not None and not has_prices and _looks_blocked(answer.notes)):
        run.status, run.result = "blocked", answer  # a "red flag": captcha / bot wall / login wall
        run.error = (answer.notes if answer else None) or "agent reported it was blocked"
    elif result.status in FINISHED_OK and answer is not None and not has_prices:
        run.status, run.result = "failed", answer  # finished, but found nothing: never report that as DONE
        run.error = answer.notes or "agent finished but found no prices"
    elif result.status in FINISHED_OK and answer is not None:
        run.status, run.result = "done", answer
    else:
        run.status = "failed"
        run.error = result.error or f"session ended {result.status} without a usable answer"
        run.retryable = result.error_code in RETRYABLE_CODES


# Words in the agent's notes that mean "a bot wall stopped me" (used only when it returned no prices).
BLOCK_WORDS = ("captcha", "bot-protection", "bot protection", "verify you are human", "security verification",
               "security check", "cloudflare", "access denied", "blocked")


def _looks_blocked(notes: str | None) -> bool:
    text = (notes or "").lower()
    return any(word in text for word in BLOCK_WORDS)


async def _watch_steps(handle, run: StoreRun, on_update) -> None:
    """Poll the step count every few seconds. Purely cosmetic, so any hiccup is ignored."""
    while True:
        await asyncio.sleep(STEP_POLL_S)
        try:
            status = await handle.status()
        except Exception:
            continue
        if status.steps != run.steps:
            run.steps = status.steps
            on_update(run, f"step {status.steps}")


async def _cancel_quietly(handle) -> None:
    """Cancel a session and ignore errors (it may already be finished)."""
    try:
        await handle.cancel()
    except Exception:
        pass


def _finish_message(run: StoreRun) -> str:
    if run.status == "done":
        return f"DONE in {run.seconds:.0f}s ({run.steps} steps)"
    if run.status == "blocked":
        return f"RED FLAG: blocked ({run.error})"
    return f"FAILED: {run.error}"
