"""Tests for the block ladder: retry the normal method, then the search fallback that trusts only official-site prices."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import agents
from agents import StoreRun
from compare import build_leaderboard
from schemas import ItemResult, StoreResult
from stores import STORES
from test_compare import ITEMS, real_asda

TESCO = STORES["tesco"]


def priced(url: str | None, price: float = 1.0) -> StoreResult:
    items = [ItemResult(requested=r, product_name=r, size="x", price_gbp=price, in_stock=True, product_url=url) for r in ITEMS]
    return StoreResult(store="Tesco", items=items, notes="read")


def blocked() -> StoreResult:
    return StoreResult(store="Tesco", items=[], notes="A captcha/bot-protection page blocked all access.")


class Script:
    """A fake H client. `plan` is a list of answers, one per session started, in order (the last one repeats)."""

    def __init__(self, plan):
        self.plan, self.messages = plan, []

    async def start_session(self, **kwargs):
        self.messages.append(kwargs["messages"])
        answer = self.plan[min(len(self.messages) - 1, len(self.plan) - 1)]
        is_blocked = not answer.items

        class Handle:
            id = "fake"

            async def get(self):
                return SimpleNamespace(agent_view_url=None)

            async def status(self):
                return SimpleNamespace(steps=1)

            async def cancel(self):
                pass

            async def wait_for_completion(self):
                outcome = "blocked" if is_blocked else "success"
                return SimpleNamespace(status="completed", outcome=outcome, answer=answer, events=[], error=None, error_code=None)

        return Handle()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(agents, "STEP_POLL_S", 0.01)
    monkeypatch.setattr(agents, "BLOCK_ATTEMPTS", 3)
    monkeypatch.setattr(agents, "SEARCH_FALLBACK", True)


def go(client) -> StoreRun:
    return asyncio.run(agents.run_store(client, TESCO, ITEMS))


def test_a_block_that_clears_on_retry_never_uses_the_fallback():
    client = Script([blocked(), blocked(), priced("https://www.tesco.com/p/1")])
    run = go(client)
    assert run.status == "done" and run.attempts == 3 and not run.fallback
    assert len(client.messages) == 3 and not any("search engine" in m for m in client.messages)


def test_blocked_three_times_then_the_search_fallback_runs():
    client = Script([blocked(), blocked(), blocked(), priced("https://www.tesco.com/p/1")])
    run = go(client)
    assert run.status == "done" and run.fallback and run.attempts == 3
    assert len(client.messages) == 4, "3 normal tries, then exactly one fallback session"
    assert "search engine" in client.messages[3] and "search engine" not in client.messages[0]


def test_fallback_drops_prices_not_on_the_official_domain():
    """The trust rule is enforced in code: a price from a comparison site is thrown away, and the store stays a red flag."""
    client = Script([blocked(), blocked(), blocked(), priced("https://www.trolley.co.uk/product/milk")])
    run = go(client)
    assert run.status == "blocked" and not run.fallback
    assert "search fallback also found no official prices" in run.error


def test_lookalike_domain_does_not_count_as_official():
    assert agents._on_domain("https://www.tesco.com/x", "tesco.com")
    assert agents._on_domain("https://tesco.com/x", "tesco.com")
    assert not agents._on_domain("https://evil-tesco.com/x", "tesco.com")
    assert not agents._on_domain("https://tesco.com.evil.io/x", "tesco.com")
    assert not agents._on_domain(None, "tesco.com")


def test_price_with_no_link_is_not_trusted():
    client = Script([blocked(), blocked(), blocked(), priced(None)])
    assert go(client).status == "blocked"


def test_fallback_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(agents, "SEARCH_FALLBACK", False)
    client = Script([blocked()])
    run = go(client)
    assert run.status == "blocked" and len(client.messages) == 3


def test_estimated_store_is_flagged_and_never_beats_a_verified_store():
    client = Script([blocked(), blocked(), blocked(), priced("https://www.tesco.com/p/1", price=0.10)])  # absurdly cheap
    tesco = go(client)
    board = build_leaderboard([tesco, real_asda()], ITEMS)
    by_key = {e.store_key: e for e in board.entries}
    assert by_key["tesco"].estimated and any(f.startswith("ESTIMATED") for f in by_key["tesco"].flags)
    assert board.winner_key == "asda", "a verified store wins even when the estimate is far cheaper"
    assert by_key["tesco"].rank == 2
    assert "Tesco" not in board.headline


def test_estimated_store_can_win_only_alone_and_the_headline_says_so():
    client = Script([blocked(), blocked(), blocked(), priced("https://www.tesco.com/p/1")])
    board = build_leaderboard([go(client)], ITEMS)
    assert board.winner_key == "tesco" and "ESTIMATED" in board.headline


def test_fallback_prompt_carries_the_trust_rule_and_the_site_filter():
    text = agents.build_fallback_task(TESCO, ["milk"])
    for needle in ("OFFICIAL", "tesco.com", "site%3Atesco.com", "never log in", "Never estimate"):
        assert needle.lower() in text.lower(), needle


def test_official_domains():
    assert {k: s.official_domain for k, s in STORES.items()} == {
        "tesco": "tesco.com", "sainsburys": "sainsburys.co.uk", "asda": "asda.com",
        "aldi": "aldi.co.uk", "morrisons": "morrisons.com"}


def test_estimated_prices_never_earn_a_cheapest_star():
    client = Script([blocked(), blocked(), blocked(), priced("https://www.tesco.com/p/1", price=0.10)])
    board = build_leaderboard([go(client), real_asda()], ITEMS)
    by_key = {e.store_key: e for e in board.entries}
    assert not any(line.is_cheapest for line in by_key["tesco"].items)
    assert all(line.is_cheapest for line in by_key["asda"].items)


def test_overall_store_deadline_stops_more_retries_and_the_fallback(monkeypatch):
    """Without a deadline, 3 slow retries + the fallback could stall the whole race for 20+ minutes."""
    monkeypatch.setattr(agents, "STORE_DEADLINE_S", 0)
    client = Script([blocked()])
    run = go(client)
    assert run.status == "blocked" and len(client.messages) == 1
