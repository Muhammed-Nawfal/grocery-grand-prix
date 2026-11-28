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
from urllib.parse import quote, urlparse
from typing import Callable

from dotenv import load_dotenv
from hai_agents import AsyncClient
from hai_agents.core import ApiError
from hai_agents.polling import AnswerValidationError, SessionTimeoutError

import memory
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

# Bot protection blocks are often intermittent, so a blocked store gets this many tries with the normal method
# (each a fresh browser session) before we use the search fallback.
BLOCK_ATTEMPTS = int(os.environ.get("BLOCK_ATTEMPTS", "3"))
# After those tries, read prices from search-engine results restricted to the store's official site.
SEARCH_FALLBACK = os.environ.get("SEARCH_FALLBACK", "1").lower() in ("1", "true", "yes")

# Overall limit for ONE store, covering every retry and the fallback together. When it passes, no further session
# is started. (Without it, 3 slow retries plus the fallback could keep the whole race waiting for 20+ minutes.)
STORE_DEADLINE_S = int(os.environ.get("STORE_DEADLINE_S", "480"))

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
    attempts: int = 0  # how many sessions the normal method used
    fallback: bool = False  # True if the prices came from the search fallback: they are ESTIMATES, not read on the store's page
    postcode: str | None = None  # the shopper's postcode, if given: lets the agent read the delivery charge
    retryable: bool = False  # internal flag: should run_store try once more?


# Called whenever something worth showing happens (started, step count changed, finished).
# The terminal runner prints it; later the web server will push it to the browser over SSE.
UpdateCallback = Callable[[StoreRun, str], None]


def _ignore_updates(run: StoreRun, message: str) -> None:
    pass


# ---------------------------------------------------------------- prompt


def build_task(store: Store, items: list[str], postcode: str | None = None) -> str:
    """The instruction text one agent receives. What to do NOW goes here, in `messages`.

    `postcode` is the shopper's own UK postcode. With it, the agent also reads what delivery would cost there.
    """
    # Product memory: if we remember this item's product page at this store, start there (search stays as the fallback).
    remembered = {item: memory.lookup(store, item) for item in items}
    item_lines = "\n".join(
        f"{i}. {item}  ->  remembered page: {remembered[item]['product_url']}   (fallback search: {store.search_url_for(item)})"
        if remembered[item]
        else f"{i}. {item}  ->  {store.search_url_for(item)}"
        for i, item in enumerate(items, 1)
    )
    memory_rule = (
        "\n   Where a remembered page is given, open it first. If it is gone, out of stock, or no longer the right"
        "\n   product, use the fallback search instead and choose the product as described below. Always report the"
        "\n   product page URL of the product you finally chose."
        if any(remembered.values())
        else ""
    )
    price_postcode = postcode or DELIVERY_POSTCODE
    if price_postcode:
        postcode_rule = f"If the site insists on a postcode before showing prices, enter {price_postcode}."
    else:
        postcode_rule = "If the site insists on a postcode before showing prices, stop and explain that in notes."
    if postcode:
        delivery_block = f"""\
DELIVERY, after the items (still read only): find what delivery to the postcode {postcode} costs.
Use the site's delivery or "book a slot" area. If it asks for a postcode, enter exactly {postcode}. Do NOT log in,
do NOT book or reserve a slot, and do not enter a name, address or any other detail: only the postcode.
Record:
- delivery_fee_gbp: the LOWEST delivery charge shown for any available standard slot.
- delivery_note: one short sentence on what you saw, e.g. "£1 to £6 depending on the slot".
- small_basket_charge_gbp and small_basket_threshold_gbp: if the site says baskets under some value pay an
  extra charge (a "minimum basket charge"), the charge and that value.
- minimum_spend_gbp: only if the site states a minimum order.
If the site will not show delivery charges without logging in, leave them null and say so in notes.
Do not guess any number."""
    else:
        delivery_block = """\
Also record the delivery fee and minimum spend ONLY if they are visible without logging in.
Otherwise leave them null. Do not guess any number."""
    return f"""\
You are comparing grocery prices at {store.name} (UK). This is READ ONLY: never log in, never add
anything to the basket, never go near checkout or payment.

FIRST, before anything else: open https://ipinfo.io/json in the browser and read the "ip", "country"
and "org" values from that page. Put them in the egress field exactly as shown. If the page does not
load, leave egress null and carry on. Do not guess. Then continue with the shopping below.

For EACH item below, in order:
1. Go directly to the search URL given next to the item. If that page does not show search results,
   use the site's own search box instead.{memory_rule}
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

{delivery_block}
In notes, say in one short sentence whether you saw any {store.loyalty_scheme} prices on these items.
If a captcha or bot-protection page blocks you, stop and explain it in notes.
Return the answer only in the required format.
"""


def search_urls_for(store: Store, item: str) -> tuple[str, str]:
    """Search-engine URLs that only return pages from the store's official domain (the `site:` operator)."""
    query = quote(f"site:{store.official_domain} {item}")
    return f"https://www.bing.com/search?q={query}", f"https://duckduckgo.com/?q={query}"


def build_fallback_task(store: Store, items: list[str]) -> str:
    """The instruction for the search fallback: used only after the store's own site blocked us several times."""
    domain = store.official_domain
    item_lines = []
    for i, item in enumerate(items, 1):
        bing, ddg = search_urls_for(store, item)
        item_lines.append(f"{i}. {item}\n   search: {bing}\n   backup search: {ddg}")
    return f"""\
You are checking grocery prices for {store.name} (UK). {store.name}'s own website blocks automated browsers, so
look the prices up through a web search engine instead. This is READ ONLY: never log in, never add anything to
a basket, never go near checkout or payment.

THE TRUST RULE (the most important rule): only report a price that is shown for the product on the store's
OFFICIAL website, whose domain is {domain} (subdomains such as www.{domain} count). You may read it
  (a) on the official product or search page, if it opens, or
  (b) in a search result whose address is on {domain}, where the price is displayed in that result.
NEVER use a price from any other website: not comparison sites, not Trolley, not forums, news, ads, price
trackers or other supermarkets. Never estimate, convert or calculate a price. If you cannot see an official-domain
price for an item, set price_gbp to null and in_stock to false, and say why in substitute_reason.

For EACH item below, in order:
1. Open the search address given. It already limits results to {domain}.
2. Look only at results whose address is on {domain}. Click one if you need to, but a price shown in the result
   is enough.
3. Choose the product that matches the requested size. Pick the cheapest {store.own_brand} own-brand option
   (the {store.value_range} range counts) unless a brand is named.
4. Record: product name, pack size, the standard price, the unit price text if shown, and the product page
   address (it must be on {domain}). Only record a {store.loyalty_scheme} price if one is shown next to the price.
5. If the search engine shows a captcha or "unusual traffic" page, try the backup search once. If that is also
   blocked, stop and say so in notes.

Items:
{chr(10).join(item_lines)}

Leave delivery_fee_gbp and minimum_spend_gbp null: they are not shown in search results.
In notes, say in one short sentence that the prices were read from search results for {domain}.
Return the answer only in the required format.
"""


def build_overrides(store: Store, start_url: str | None = None) -> dict:
    """Per-session tweaks to the pre-built agent's browser (keyed by path into the agent config)."""
    overrides = {
        # Visual mode so the agent can click. markdown=True also gives it the page text, which helps price reading.
        "agent.environments[kind=web].mode": {"type": "visual", "width": 1280, "height": 800, "markdown": True},
        "agent.environments[kind=web].start_url": start_url or store.home_url,
    }
    if USE_GB_PROXY:
        overrides["agent.environments[kind=web].network"] = {"managed_proxy": {"pool": "residential", "country": "GB"}}
    return overrides


# ---------------------------------------------------------------- running one store


async def run_store(
    client: AsyncClient, store: Store, items: list[str], on_update: UpdateCallback = _ignore_updates,
    postcode: str | None = None,
) -> StoreRun:
    """Run one store's agent to the end. Never raises: failures are recorded in the returned StoreRun.

    The ladder: normal method (retried if the store blocks us, up to BLOCK_ATTEMPTS sessions, or once for a
    temporary H problem) -> if STILL blocked, the search fallback -> if that also finds nothing, a red flag.
    """
    run = StoreRun(store_key=store.key, store_name=store.name, postcode=postcode)
    started = time.monotonic()

    attempt = 0
    while True:
        attempt += 1
        run.attempts = attempt
        run.retryable = False
        await _safely(_run_once, client, store, items, run, on_update, budget_s=_budget(started))
        if run.status == "failed" and run.retryable and attempt < 2:
            on_update(run, f"temporary problem ({run.error}), retrying once")
        elif run.status == "blocked" and attempt < BLOCK_ATTEMPTS and _time_left(started) > 0:
            on_update(run, f"blocked by {store.name}'s bot protection, trying again ({attempt + 1}/{BLOCK_ATTEMPTS})")
        else:
            break

    if run.status == "blocked" and SEARCH_FALLBACK and _time_left(started) > 0:
        await _search_fallback(client, store, items, run, on_update, started)

    run.seconds = time.monotonic() - started
    on_update(run, _finish_message(run))
    return run


def _time_left(started: float) -> float:
    return STORE_DEADLINE_S - (time.monotonic() - started)


def _budget(started: float) -> int:
    """Time limit for the next session: the usual MAX_TIME_S, but never past this store's overall deadline."""
    return max(60, min(MAX_TIME_S, int(_time_left(started))))


async def _safely(step, client, store, items, run: StoreRun, on_update, **kwargs) -> None:
    """Run one session step. Anything unexpected becomes a failed lane instead of crashing the race."""
    try:
        await step(client, store, items, run, on_update, **kwargs)
    except asyncio.CancelledError:
        raise  # the whole program is being stopped: let that through
    except Exception as exc:  # last-resort safety net
        run.status, run.error = "failed", f"unexpected error: {exc!r}"


async def _search_fallback(client: AsyncClient, store: Store, items: list[str], run: StoreRun, on_update, started: float) -> None:
    """The store blocked us every time: read prices from search results restricted to its official domain.

    These prices are ESTIMATES (run.fallback = True): they were not read on the store's own page. The leaderboard
    marks them and never lets them beat a store whose prices were read on its own site.
    """
    blocked_reason = run.error
    on_update(run, f"blocked {run.attempts}x: trying the search fallback ({store.official_domain} results only)")
    await _safely(_run_once, client, store, items, run, on_update, fallback=True, budget_s=_budget(started))
    if run.status == "done":
        run.fallback = True
    else:
        # Fallback found nothing usable either: it stays a red flag, now saying both methods failed.
        run.status = "blocked"
        run.error = f"{blocked_reason} (search fallback also found no official prices)"
        run.result = None


async def _run_once(
    client: AsyncClient, store: Store, items: list[str], run: StoreRun, on_update, fallback: bool = False,
    budget_s: int | None = None,
) -> None:
    """One attempt: start the session, wait for the answer, fill in `run`. fallback=True uses the search method."""
    run.status, run.error, run.result, run.steps = "pending", None, None, 0

    try:
        # start_session returns immediately with a handle, so we can show the live link while it works.
        handle = await client.start_session(
            agent=AGENT,
            messages=build_fallback_task(store, items) if fallback else build_task(store, items, run.postcode),
            answer_schema=StoreResult,  # H forces the final answer to match this Pydantic model
            overrides=build_overrides(store, start_url="https://www.bing.com/" if fallback else None),
            max_time_s=budget_s or MAX_TIME_S,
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
        result = await asyncio.wait_for(handle.wait_for_completion(), timeout=(budget_s or MAX_TIME_S) + 120)
    except asyncio.CancelledError:
        await _cancel_quietly(handle)  # the race was stopped: tell H to stop this browser too, so it stops costing credits
        raise
    except AnswerValidationError as err:
        run.status, run.error = "failed", f"answer did not match the schema: {err}"
        return
    except (asyncio.TimeoutError, SessionTimeoutError):
        await _cancel_quietly(handle)
        run.status, run.error = "failed", f"no answer within {(budget_s or MAX_TIME_S) + 120}s"
        return
    except ApiError as err:
        run.status, run.error = "failed", f"H API error while waiting: HTTP {err.status_code}"
        run.retryable = err.status_code is not None and err.status_code >= 500
        return
    finally:
        watcher.cancel()

    run.outcome = result.outcome
    answer = result.answer if isinstance(result.answer, StoreResult) else None
    # Sometimes the agent explains a problem in plain words (e.g. "blocked by bot protection") but the structured
    # answer comes back with empty notes. Recover that text so a block is labelled as a block, not a vague failure.
    if answer is not None and not answer.notes:
        answer.notes = _final_text(result)
    if fallback and answer is not None:
        _keep_official_prices_only(answer, store)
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


def _on_domain(url: str | None, domain: str) -> bool:
    """True if the URL's host is the domain or one of its subdomains (so 'evil-tesco.com' does not count)."""
    host = (urlparse(url or "").hostname or "").lower()
    return host == domain or host.endswith("." + domain)


def _keep_official_prices_only(answer: StoreResult, store: Store) -> None:
    """The trust rule, enforced in code and not just asked for in the prompt (fallback only).

    A price counts only if the product link the agent gives is on the store's own domain. Anything else, or a price
    with no link to check, is thrown away and the item is reported as not found.
    """
    domain = store.official_domain
    for item in answer.items:
        if item.price_gbp is not None and not _on_domain(item.product_url, domain):
            item.price_gbp = item.loyalty_price_gbp = None
            item.in_stock = False
            item.substitute_reason = f"price ignored: no product link on {domain} to confirm it"


def _final_text(result) -> str | None:
    """The free-text answer the agent wrote with its final `answer` tool call (its explanation), if there was one."""
    for event in reversed(getattr(result, "events", None) or []):
        request = getattr(event, "tool_req", None)
        if request is not None and getattr(request, "tool_name", None) == "answer":
            text = (getattr(request, "args", None) or {}).get("content")
            if isinstance(text, str) and text.strip():
                return text.strip()
    return None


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
    if run.status == "done" and run.fallback:
        return f"DONE (ESTIMATED from search results, {run.seconds:.0f}s)"
    if run.status == "done":
        return f"DONE in {run.seconds:.0f}s ({run.steps} steps)"
    if run.status == "blocked":
        return f"RED FLAG: blocked ({run.error})"
    return f"FAILED: {run.error}"
