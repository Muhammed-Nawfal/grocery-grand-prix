"""Fingerprint check: what does a store's bot protection see when our H browser visits?

ONE H agent session (browser routed through the GB residential proxy) visits three public
fingerprinting pages and reports what they show:
  1. https://tls.peet.ws/api/all                    -> user agent, JA4 (TLS), HTTP/2 fingerprint
  2. https://bot.sannysoft.com                      -> any red / failed bot-detection checks
  3. https://abrahamjuliot.github.io/creepjs        -> the CreepJS trust score

Run (from the backend/ folder):
    .venv/bin/python fingerprint_check.py

Needs HAI_API_KEY (exported, or in backend/.env). Read only: it just looks at three web pages.
The proxy is ALWAYS on here (unlike the race, where USE_GB_PROXY is optional), because the point
is to see what the proxied browser looks like.
"""

import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from hai_agents import Client
from hai_agents.polling import AnswerValidationError
from pydantic import BaseModel, Field

# Load backend/.env into the environment (the SDK only reads real environment variables).
load_dotenv(Path(__file__).parent / ".env")

AGENT = os.environ.get("H_AGENT", "h/web-surfer-flash")
MAX_TIME_S = int(os.environ.get("MAX_TIME_S", "300"))
MAX_STEPS = int(os.environ.get("MAX_STEPS", "40"))

TLS_URL = "https://tls.peet.ws/api/all"
SANNYSOFT_URL = "https://bot.sannysoft.com"
CREEPJS_URL = "https://abrahamjuliot.github.io/creepjs"


# ---------------------------------------------------------------- the answer schema


class FailedCheck(BaseModel):
    """One red / failed row from the sannysoft tables."""

    test: str = Field(description="Name of the check, exactly as shown in the table (e.g. 'WebDriver').")
    result: str = Field(description="The value shown in the result column for that check.")


class FingerprintReport(BaseModel):
    """What the three fingerprinting pages said. Use null for anything you could not read."""

    user_agent: str | None = Field(description="'user_agent' from tls.peet.ws (top-level field).")
    ja4: str | None = Field(description="The 'ja4' value from the tls section of tls.peet.ws.")
    http2_fingerprint: str | None = Field(
        description="The 'akamai_fingerprint' string from the http2 section of tls.peet.ws."
    )
    sannysoft_failed_checks: list[FailedCheck] = Field(
        description="Every red/failed row on bot.sannysoft.com. Empty list if none are red."
    )
    sannysoft_checked: bool = Field(
        description="True only if the sannysoft tables actually loaded and you inspected them."
    )
    creepjs_trust_score: str | None = Field(
        description="The 'trust score' CreepJS shows near the top, as text (e.g. '42.5%' or 'F')."
    )
    notes: str | None = Field(description="One or two sentences on anything odd: a page that failed to load, etc.")


# ---------------------------------------------------------------- the task


def build_task() -> str:
    return f"""\
You are running a browser fingerprint check. This is READ ONLY: just look at three public web pages
and report what they show. Never log in, never fill in forms.

Visit these in order:

1. {TLS_URL}
   The page is JSON text. Copy these exactly, character for character:
   - user_agent (top-level field)
   - the "ja4" value inside the "tls" section
   - the "akamai_fingerprint" string inside the "http2" section

2. {SANNYSOFT_URL}
   Wait a few seconds for the tables to finish filling in, then scroll through ALL of them. List every
   row whose result cell is highlighted red or says failed / present (for example WebDriver "present
   (failed)", missing Chrome object, headless user agent, plugin or language problems). Give the test
   name and the text shown. Green rows are fine, skip them. If nothing is red, return an empty list.
   Set sannysoft_checked to true only if the tables actually loaded.

3. {CREEPJS_URL}
   This page is slow: wait ~20 seconds for the analysis to finish ("FP ID" stops saying "Computing...").
   Find the trust score: a percentage and/or letter grade labelled "trust score" in the summary near the
   top (it may sit just below the FP ID / Fuzzy lines). Report it exactly as shown. If you truly cannot
   find one, use null and say so in notes, and also copy the headless / stealth percentages if shown.

Rules: copy values exactly as displayed, never guess or fill in from memory. If a page will not load or
a value is not visible, use null and say so in notes. Return the answer only in the required format. Fill EVERY field of the answer from what you saw.
"""


def build_overrides() -> dict:
    """Browser tweaks for this session: visual mode with page text, UK residential proxy ALWAYS on."""
    return {
        "agent.environments[kind=web].mode": {"type": "visual", "width": 1280, "height": 800, "markdown": True},
        "agent.environments[kind=web].start_url": TLS_URL,
        "agent.environments[kind=web].network": {"managed_proxy": {"pool": "residential", "country": "GB"}},
    }


# ---------------------------------------------------------------- output


def print_report(report: FingerprintReport) -> None:
    print("\n=== Fingerprint report ===")
    print(f"User agent        : {report.user_agent}")
    print(f"JA4               : {report.ja4}")
    print(f"HTTP/2 fingerprint: {report.http2_fingerprint}")
    if not report.sannysoft_checked:
        print("Sannysoft         : NOT CHECKED (tables did not load)")
    elif report.sannysoft_failed_checks:
        print(f"Sannysoft         : {len(report.sannysoft_failed_checks)} red/failed check(s)")
        for check in report.sannysoft_failed_checks:
            print(f"    - {check.test}: {check.result}")
    else:
        print("Sannysoft         : all checks passed (nothing red)")
    print(f"CreepJS trust     : {report.creepjs_trust_score}")
    if report.notes:
        print(f"Notes             : {report.notes}")


def main() -> int:
    if not os.environ.get("HAI_API_KEY"):
        print("HAI_API_KEY is not set. Put it in backend/.env (see .env.example) or export it.", file=sys.stderr)
        return 1

    client = Client()
    started = time.monotonic()

    # start_session returns immediately, so we can print the live-view link while it works.
    handle = client.start_session(
        agent=AGENT,
        messages=build_task(),
        answer_schema=FingerprintReport,  # H forces the final answer to match this model
        overrides=build_overrides(),
        max_time_s=MAX_TIME_S,
        max_steps=MAX_STEPS,
    )
    session = handle.get()
    print(f"Session started: {session.id}")
    print(f"WATCH LIVE     : {session.agent_view_url}", flush=True)
    print("Working... (CreepJS is slow, expect a couple of minutes)")

    try:
        result = handle.wait_for_completion()
    except AnswerValidationError as err:
        print(f"\nAnswer did not match the schema: {err}")
        print("Raw answer:", err.raw)
        return 1

    if result.status == "idle":
        # "idle" = the agent has answered and is just waiting. Cancel it so it frees its concurrency slot.
        try:
            handle.cancel()
        except Exception:
            pass  # may already be finished

    print(f"\nStatus: {result.status}   outcome: {result.outcome}   took: {time.monotonic() - started:.0f}s")
    if result.error:
        print(f"Error : {result.error} (code: {result.error_code})")
    if not isinstance(result.answer, FingerprintReport):
        print("No structured answer. Raw answer:", result.answer)
        return 1
    print_report(result.answer)
    return 0 if result.status in ("completed", "idle") else 1


if __name__ == "__main__":
    sys.exit(main())
