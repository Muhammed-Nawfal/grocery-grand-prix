"""Phase 0 test: run ONE H agent on tesco.com for 3 items and print the structured result.

Run (from the backend/ folder):
    .venv/bin/python phase0_tesco.py

Needs HAI_API_KEY, either exported in your shell or in backend/.env (see .env.example).
This is read-only: the agent never logs in, never adds to the basket, never checks out.
"""

import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from hai_agents import Client
from hai_agents.polling import AnswerValidationError

from schemas import StoreResult

# Load backend/.env into the environment (the SDK only reads real environment variables, not the file).
load_dotenv(Path(__file__).parent / ".env")

# ---------------------------------------------------------------- settings

AGENT = os.environ.get("H_AGENT", "h/web-surfer-flash")  # fallback if flash struggles: h/web-surfer-pro
STORE = "Tesco"
ITEMS = ["semi skimmed milk 4 pints", "white sliced bread 800g", "free range eggs 6"]

# Tesco's search page for one query. Opening this URL directly saves the agent several steps
# (no homepage, no typing into the search box).
SEARCH_URL = "https://www.tesco.com/groceries/en-GB/search?query={query}"

# Budgets so a stuck agent can never hang forever. When max_time_s is hit, H asks the agent to
# answer with what it has so far. Raise these if the agent runs out of time on the first try.
MAX_TIME_S = 420
MAX_STEPS = 80

# Optional: route the browser through a UK residential IP (helps if the site blocks datacenter IPs).
# Turn on with USE_GB_PROXY=true in .env.
USE_GB_PROXY = os.environ.get("USE_GB_PROXY", "").lower() in ("1", "true", "yes")


def build_task() -> str:
    """The instruction text the agent receives. What to do NOW goes here, in `messages`."""
    lines = [f"{i}. {item}  ->  {SEARCH_URL.format(query=quote(item))}" for i, item in enumerate(ITEMS, 1)]
    return f"""\
You are comparing grocery prices at {STORE} (tesco.com, UK). This is READ ONLY: never log in,
never add anything to the basket, never go near checkout or payment.

For EACH item below, in order:
1. Go directly to the URL given next to the item (do not use the homepage search box).
2. If a cookie banner appears, accept it.
3. Choose the product that matches the requested size. Pick the cheapest Tesco own-brand option
   unless a brand is named in the request.
4. Record: product name, pack size, the standard price, the Clubcard price (only if one is shown,
   otherwise null), the unit price text, and the product page URL.
5. If it is out of stock, choose the closest substitute and explain why in substitute_reason.

Items and search pages:
{chr(10).join(lines)}

Also record the delivery fee and minimum spend ONLY if they are visible without logging in.
Otherwise leave them null. Do not guess any number.
If a captcha or bot-protection page blocks you, stop and explain it in notes.
Return the answer only in the required format.
"""


def build_overrides() -> dict:
    """Per-session tweaks to the pre-built agent's browser (keyed by path into the agent config)."""
    overrides = {
        # Visual mode so the agent can click; markdown=True also gives it the page text, which helps price reading.
        "agent.environments[kind=web].mode": {"type": "visual", "width": 1280, "height": 800, "markdown": True},
        "agent.environments[kind=web].start_url": "https://www.tesco.com/groceries/en-GB/",
    }
    if USE_GB_PROXY:
        overrides["agent.environments[kind=web].network"] = {
            "managed_proxy": {"pool": "residential", "country": "GB"}
        }
    return overrides


def print_result(result, started: float) -> None:
    """Pretty-print what came back, or explain why nothing did."""
    print(f"\nStatus : {result.status}   outcome: {result.outcome}   took: {time.monotonic() - started:.0f}s")
    if result.error:
        print(f"Error  : {result.error} (code: {result.error_code})")
    answer = result.answer
    if not isinstance(answer, StoreResult):
        print("No structured answer. Raw answer:", answer)
        return
    print(f"\n=== {answer.store} ===")
    for item in answer.items:
        stock = "in stock" if item.in_stock else "OUT OF STOCK"
        print(f"- {item.requested}")
        price = f"£{item.price_gbp:.2f}" if item.price_gbp is not None else "no price"
        club = f"£{item.loyalty_price_gbp:.2f}" if item.loyalty_price_gbp is not None else "none"
        print(f"    {item.product_name} | {item.size} | {price} (Clubcard: {club}) | {item.unit_price} | {stock}")
        if item.substitute_reason:
            print(f"    substitute because: {item.substitute_reason}")
        print(f"    {item.product_url}")
    print(f"\nDelivery fee: {answer.delivery_fee_gbp}   Minimum spend: {answer.minimum_spend_gbp}")
    print(f"Notes: {answer.notes}")


def main() -> int:
    if not os.environ.get("HAI_API_KEY"):
        print("HAI_API_KEY is not set. Put it in backend/.env (see .env.example) or export it.", file=sys.stderr)
        return 1

    client = Client()
    started = time.monotonic()

    # start_session returns IMMEDIATELY with a handle (run_session would block until the end),
    # which lets us print the live-view link while the agent is still working.
    handle = client.start_session(
        agent=AGENT,
        messages=build_task(),
        answer_schema=StoreResult,  # H forces the final answer to match this Pydantic model
        overrides=build_overrides(),
        max_time_s=MAX_TIME_S,
        max_steps=MAX_STEPS,
    )
    session = handle.get()  # one lookup gives us both the id and the live-view link
    print(f"Session started: {session.id}")
    print(f"WATCH LIVE     : {session.agent_view_url}", flush=True)
    print("Working... (expect a few minutes)")

    try:
        result = handle.wait_for_completion()
    except AnswerValidationError as err:
        # The agent finished but its answer didn't fit our schema. Show the raw answer so we can adjust.
        print(f"\nAnswer did not match the schema: {err}")
        print("Raw answer:", err.raw)
        return 1

    print_result(result, started)
    return 0 if result.status == "completed" and isinstance(result.answer, StoreResult) else 1


if __name__ == "__main__":
    sys.exit(main())
