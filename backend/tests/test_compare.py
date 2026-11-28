"""Tests for compare.py. Run from backend/:  .venv/bin/python -m pytest tests -q

The "real" fixtures below are the actual results the H agents returned during our first races.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from agents import StoreRun
from compare import build_leaderboard, parse_size
from schemas import ItemResult, StoreResult

ITEMS = ["semi skimmed milk 4 pints", "white sliced bread 800g", "free range eggs 6"]


def item(requested, name, size, price, loyalty=None, in_stock=True, substitute=None):
    return ItemResult(requested=requested, product_name=name, size=size, price_gbp=price,
                      loyalty_price_gbp=loyalty, in_stock=in_stock, substitute_reason=substitute)


def run(key, name, items, status="done", delivery=None, minimum=None, error=None):
    result = StoreResult(store=name, items=items, delivery_fee_gbp=delivery, minimum_spend_gbp=minimum)
    return StoreRun(store_key=key, store_name=name, status=status, result=result, error=error)


# --- real results from our first races -------------------------------------------------------------

def real_sainsburys():
    return run("sainsburys", "Sainsbury's", [
        item(ITEMS[0], "Sainsbury's British Semi Skimmed Milk", "2.27L / 4 pint", 1.75),
        item(ITEMS[1], "Sainsbury's Toastie Thick Sliced White Bread", "800g", 0.79),
        item(ITEMS[2], "Sainsbury's British Free Range Eggs Medium x6", "6 x Medium", 1.85),
    ])


def real_asda():
    return run("asda", "Asda", [
        item(ITEMS[0], "ASDA British Milk Semi Skimmed 4 Pints", "4 pint", 1.75),
        item(ITEMS[1], "The Bakery at ASDA Soft White Medium Sliced 800g", "800g", 0.80),
        item(ITEMS[2], "ASDA 6 Free Range Medium Eggs", "6pk", 1.85),
    ])


def real_tesco():  # the one successful Tesco run (Phase 0)
    return run("tesco", "Tesco", [
        item(ITEMS[0], "Tesco British Semi Skimmed Milk 2.272L, 4 Pints", "2.272L, 4 Pints", 1.75),
        item(ITEMS[1], "Tesco Medium Sliced White Bread 800g", "800g", 0.80),
        item(ITEMS[2], "Tesco Free Range Eggs Medium 6 Pack", "6 Pack", 1.85),
    ])


def blocked_tesco():
    return StoreRun(store_key="tesco", store_name="Tesco", status="blocked", result=None,
                    error="Tesco's website is blocking access with a bot-protection page")


# --- reading sizes ----------------------------------------------------------------------------------

@pytest.mark.parametrize("text, kind, amount", [
    ("2.272L, 4 Pints", "litre", 2.272),
    ("4 pint", "litre", 4 * 0.568261),
    ("2.27L / 4 pint", "litre", 2.27),
    ("500ml", "litre", 0.5),
    ("800g", "kg", 0.8),
    ("1.5kg", "kg", 1.5),
    ("6 Pack", "each", 6),
    ("6pk", "each", 6),
    ("6", "each", 6),
    ("6 x Medium", "each", 6),
    ("x6", "each", 6),
    ("2 x 2 pints", "litre", 4 * 0.568261),
])
def test_parse_size(text, kind, amount):
    size = parse_size(text)
    assert size is not None and size.kind == kind and size.amount == pytest.approx(amount, rel=1e-3)


def test_parse_size_unreadable_and_requested_lines():
    assert parse_size("large") is None and parse_size("") is None and parse_size(None) is None
    assert parse_size("free range eggs 6", trailing_number_is_count=True).amount == 6
    assert parse_size("bananas", trailing_number_is_count=True) is None


# --- ranking with the real results ------------------------------------------------------------------

def test_real_results_sainsburys_wins_by_one_penny():
    board = build_leaderboard([real_asda(), real_sainsburys(), real_tesco()], ITEMS)
    assert [e.store_key for e in board.entries] == ["sainsburys", "asda", "tesco"]  # asda/tesco tie: finish order
    assert board.entries[0].total_gbp == 4.39 and board.entries[1].total_gbp == 4.40
    assert board.winner_key == "sainsburys" and board.winner_margin_gbp == 0.01
    assert board.headline == "Sainsbury's wins at £4.39, 1p cheaper than Asda."


def test_real_sizes_count_as_matching_so_nothing_is_adjusted():
    board = build_leaderboard([real_sainsburys(), real_asda(), real_tesco()], ITEMS)
    for entry in board.entries:
        assert all(not any("size differs" in f for f in line.flags) for line in entry.items), entry.store_name
        assert entry.shelf_total_gbp == entry.items_total_gbp


def test_unit_prices_are_calculated_by_us_not_trusted_from_the_agent():
    board = build_leaderboard([real_sainsburys(), real_asda()], ITEMS)
    sainsburys = next(e for e in board.entries if e.store_key == "sainsburys")
    milk, bread, eggs = sainsburys.items
    assert milk.unit_kind == "litre" and milk.unit_price_gbp == pytest.approx(1.75 / 2.27, rel=1e-3)
    assert bread.unit_kind == "kg" and bread.unit_price_gbp == pytest.approx(0.79 / 0.8, rel=1e-3)
    assert eggs.unit_kind == "each" and eggs.unit_price_gbp == pytest.approx(1.85 / 6, rel=1e-3)


def test_blocked_store_is_listed_but_not_ranked():
    board = build_leaderboard([blocked_tesco(), real_sainsburys(), real_asda()], ITEMS)
    assert [e.store_key for e in board.entries] == ["sainsburys", "asda", "tesco"]
    tesco = board.entries[-1]
    assert tesco.rank is None and tesco.total_gbp is None and "RED FLAG" in tesco.flags[0]
    assert [e.rank for e in board.entries] == [1, 2, None]


def test_cheapest_item_markers_with_a_penny_difference_on_bread():
    board = build_leaderboard([real_sainsburys(), real_asda()], ITEMS)
    by_key = {e.store_key: e for e in board.entries}
    assert by_key["sainsburys"].items[1].is_cheapest and not by_key["asda"].items[1].is_cheapest  # 0.79 vs 0.80
    assert by_key["sainsburys"].items[0].is_cheapest and by_key["asda"].items[0].is_cheapest  # milk tie


# --- fairness rules ---------------------------------------------------------------------------------

def test_smaller_pack_is_scaled_to_requested_size_and_flagged():
    two_pints = run("asda", "Asda", [
        item(ITEMS[0], "Asda Semi Skimmed 2 Pints", "2 pints", 1.00),
        real_asda().result.items[1], real_asda().result.items[2],
    ])
    board = build_leaderboard([two_pints, real_sainsburys()], ITEMS)
    asda = next(e for e in board.entries if e.store_key == "asda")
    milk = asda.items[0]
    assert milk.price_gbp == 1.00 and milk.adjusted_price_gbp == pytest.approx(2.00, abs=0.01)
    assert any("size differs" in f for f in milk.flags)
    assert asda.shelf_total_gbp == 3.65 and asda.items_total_gbp == pytest.approx(4.65, abs=0.01)
    assert board.winner_key == "sainsburys"  # cheap shelf price must not win by being half the milk


def test_store_missing_an_item_ranks_below_a_full_basket_even_if_cheaper():
    partial = run("tesco", "Tesco", [
        item(ITEMS[0], "Milk", "4 pints", 1.00),
        item(ITEMS[1], "Bread", "800g", None, in_stock=True),  # no price found
        item(ITEMS[2], "Eggs", "6", 1.00, in_stock=False),  # out of stock
    ])
    board = build_leaderboard([partial, real_asda()], ITEMS)
    assert board.entries[0].store_key == "asda" and board.entries[1].store_key == "tesco"
    tesco = board.entries[1]
    assert not tesco.complete and tesco.items_found == 1 and tesco.total_gbp == 1.00
    assert any("INCOMPLETE" in f for f in tesco.flags)
    assert [flag for line in tesco.items for flag in line.flags] == ["no price found", "out of stock"]


def test_items_in_the_wrong_order_are_matched_by_text():
    shuffled = real_sainsburys()
    shuffled.result.items.reverse()
    board = build_leaderboard([shuffled], ITEMS)
    assert [line.requested for line in board.entries[0].items] == ITEMS and board.entries[0].complete


def test_delivery_fee_is_added_and_minimum_spend_flagged():
    paid = run("asda", "Asda", real_asda().result.items, delivery=4.00, minimum=40.00)
    board = build_leaderboard([paid, real_sainsburys()], ITEMS)
    asda = next(e for e in board.entries if e.store_key == "asda")
    assert asda.total_gbp == 8.40 and asda.items_total_gbp == 4.40
    assert any("minimum spend" in f for f in asda.flags)
    assert board.winner_key == "sainsburys"


def test_loyalty_totals_and_ranking_by_loyalty():
    with_card = run("tesco", "Tesco", [
        item(ITEMS[0], "Milk", "2.272L, 4 Pints", 1.75, loyalty=1.20),
        item(ITEMS[1], "Bread", "800g", 0.80),
        item(ITEMS[2], "Eggs", "6 Pack", 1.85),
    ])
    standard = build_leaderboard([with_card, real_sainsburys()], ITEMS)
    assert standard.winner_key == "sainsburys"
    tesco = next(e for e in standard.entries if e.store_key == "tesco")
    assert tesco.has_loyalty_prices and tesco.total_gbp == 4.40 and tesco.loyalty_total_gbp == 3.85

    by_card = build_leaderboard([with_card, real_sainsburys()], ITEMS, rank_by="loyalty")
    assert by_card.winner_key == "tesco" and "with Clubcard" in by_card.headline


def test_headlines_for_ties_single_stores_and_no_stores():
    tie = build_leaderboard([real_asda(), real_tesco()], ITEMS)
    assert tie.headline == "Asda and Tesco tie at £4.40." and tie.winner_margin_gbp == 0.0
    solo = build_leaderboard([blocked_tesco(), real_asda()], ITEMS)
    assert solo.headline == "Asda wins at £4.40: the only store with a full basket."
    nobody = build_leaderboard([blocked_tesco()], ITEMS)
    assert nobody.winner_key is None and nobody.headline == "No store returned a usable basket."


def test_failed_run_without_a_result_does_not_crash():
    failed = StoreRun(store_key="asda", store_name="Asda", status="failed", result=None, error="timed out")
    board = build_leaderboard([failed], ITEMS)
    assert board.entries[0].rank is None and board.entries[0].flags == ["FAILED: timed out"]
