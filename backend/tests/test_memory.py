"""Tests for product memory (memory.py) and how it reaches the agent's instructions and the race snapshot."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import agents
import main
import memory
from agents import StoreRun
from schemas import ItemResult, StoreResult
from stores import STORES

TESCO = STORES["tesco"]
ITEMS = ["semi skimmed milk 4 pints", "free range eggs 6"]


def line(requested, url="https://www.tesco.com/groceries/en-GB/products/1", price=1.75, in_stock=True) -> ItemResult:
    return ItemResult(requested=requested, product_name="Tesco Milk", size="2.272L", price_gbp=price, in_stock=in_stock, product_url=url)


def finished_run(lines, **extra) -> StoreRun:
    run = StoreRun(store_key="tesco", store_name="Tesco", status="done", steps=9)
    run.result = StoreResult(store="Tesco", items=lines)
    for key, value in extra.items():
        setattr(run, key, value)
    return run


def test_a_finished_run_is_remembered_without_the_price():
    saved = memory.remember_run(TESCO, finished_run([line(ITEMS[0]), line(ITEMS[1], "https://www.tesco.com/groceries/en-GB/products/2")]), ITEMS, 0)
    assert saved == 2
    entry = memory.lookup(TESCO, "  Semi Skimmed   MILK 4 pints ")  # spacing and case do not matter
    assert entry["product_url"].endswith("/products/1") and entry["product_name"] == "Tesco Milk" and entry["size"] == "2.272L"
    assert "price" not in json.dumps(memory._load()["products"])


def test_urls_off_the_stores_own_site_are_never_saved_or_used():
    memory.remember_run(TESCO, finished_run([line(ITEMS[0], "https://evil.example/tesco.com"), line(ITEMS[1], "http://www.tesco.com/x")]), ITEMS, 0)
    assert memory.lookup(TESCO, ITEMS[0]) is None and memory.lookup(TESCO, ITEMS[1]) is None
    assert not memory.valid_url(TESCO, "https://tesco.com.evil.example/p")


def test_an_out_of_stock_or_missing_product_is_forgotten_and_a_new_one_overwrites():
    memory.remember_run(TESCO, finished_run([line(ITEMS[0]), line(ITEMS[1])]), ITEMS, 0)
    new = "https://www.tesco.com/groceries/en-GB/products/99"
    memory.remember_run(TESCO, finished_run([line(ITEMS[0], new), line(ITEMS[1], in_stock=False)]), ITEMS, 2)
    assert memory.lookup(TESCO, ITEMS[0])["product_url"] == new  # overwritten
    assert memory.lookup(TESCO, ITEMS[1]) is None  # gone


def test_blocked_runs_and_search_fallback_estimates_are_not_remembered():
    memory.remember_run(TESCO, finished_run([line(ITEMS[0])], status="blocked"), ITEMS, 0)
    memory.remember_run(TESCO, finished_run([line(ITEMS[0])], fallback=True), ITEMS, 0)
    assert memory.lookup(TESCO, ITEMS[0]) is None


def test_the_agent_starts_on_the_remembered_page_with_search_as_the_fallback():
    memory.remember_run(TESCO, finished_run([line(ITEMS[0]), line(ITEMS[1])]), ITEMS, 0)
    task = agents.build_task(TESCO, [ITEMS[0], "bananas"])
    assert "remembered page: https://www.tesco.com/groceries/en-GB/products/1" in task
    assert "fallback search: https://www.tesco.com/groceries/en-GB/search?query=semi%20skimmed%20milk%204%20pints" in task
    assert "2. bananas  ->  https://www.tesco.com/groceries/en-GB/search?query=bananas" in task  # no memory: unchanged
    assert "open it first" in task


def test_without_memory_the_instructions_are_unchanged():
    task = agents.build_task(TESCO, ITEMS)
    assert "remembered page" not in task and "open it first" not in task


def test_memory_can_be_switched_off(monkeypatch):
    memory.remember_run(TESCO, finished_run([line(ITEMS[0])]), ITEMS, 0)
    monkeypatch.setenv("PRODUCT_MEMORY", "0")
    assert memory.lookup(TESCO, ITEMS[0]) is None and "remembered page" not in agents.build_task(TESCO, ITEMS)


def test_a_broken_memory_file_just_means_a_normal_race():
    memory.PATH.parent.mkdir(parents=True, exist_ok=True)
    memory.PATH.write_text("{ not json")
    assert memory.lookup(TESCO, ITEMS[0]) is None
    assert memory.remember_run(TESCO, finished_run([line(ITEMS[0])]), ITEMS, 0) == 1  # starts a fresh file


def test_step_counts_give_the_ui_something_to_compare():
    memory.remember_run(TESCO, finished_run([line(ITEMS[0])], steps=12), ITEMS, 0)
    memory.remember_run(TESCO, finished_run([line(ITEMS[0])], steps=7), ITEMS, 1)
    assert memory.baseline_steps("tesco") == 12


def test_the_race_snapshot_shows_memory_hits_baseline_and_total_steps():
    memory.remember_run(TESCO, finished_run([line(ITEMS[0]), line(ITEMS[1])], steps=12), ITEMS, 0)
    race = main.Race(main.StartRace(items=ITEMS, stores=["tesco", "asda"]))
    snap = race.snapshot()
    tesco, asda = snap["lanes"]
    assert (tesco["memory_hits"], tesco["baseline_steps"]) == (2, 12)
    assert (asda["memory_hits"], asda["baseline_steps"]) == (0, None)
    tesco_lane = race.lanes["tesco"]
    tesco_lane.steps = 7
    assert race.snapshot()["steps_total"] == 7
