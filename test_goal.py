"""แท็บ 🎯 Payoff — สูตร Payoff ใหม่ & ขาหุ้นใหม่ (รองรับ long put), แกน 0–200% ตรงกัน, กราฟเวลา, audit hardening และ AppTest
· ตัวเลขทั้งหมดเป็นตัวอย่างสมมติ ไม่ใช่ข้อมูลบัญชี
"""
from __future__ import annotations

import ast
import math
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import lego_goal as goal
import lego_positions as positions
from test_positions import (ALL_ROWS, NOW, OPTION_QUOTES, POSITIONS, ROWS, STATE, STOCK, V3_CALL,
                            clear_streamlit_cache, goal_app, snapshot)  # noqa: F401


def leg(kind, qty, *, strike=None, delta=None, multiplier=1.0, cost=None, expiry=date(2027, 5, 21)):
    return SimpleNamespace(kind=kind, qty=qty, strike=strike, delta=delta, multiplier=multiplier,
                           cost=cost, expiry=expiry if kind != "stock" else None)


def book(legs, *, spot=9.0, fix_c=1500.0, p0=9.0, excess=None, chain=True, usable=True, symbol="AAA"):
    chain_obj = SimpleNamespace(fix_c=fix_c, p0=p0, excess=excess) if chain else None
    return SimpleNamespace(symbol=symbol, spot=spot, legs=legs, chain=chain_obj,
                           usable_chain=chain_obj if usable else None)


# ตัวอย่าง 60:40: FIX_C 1500 · P₀ = ราคาตอนนี้ = 9 · หุ้น 600 USD (40%) + LEAPS 1 สัญญา K 6 (60%)
SIXTY_FORTY = book([leg("stock", 600 / 9), leg("call", 1, strike=6.0, delta=1.0, multiplier=100.0)])


def inputs_of(b) -> goal.GoalInputs:
    out, issue = goal.goal_inputs(b)
    assert issue is None
    return out


def aaa_book():
    chains, issues = positions.lego_chains(STATE, ROWS)
    books, _ = positions.build_books(snapshot(), chains, issues, NOW)
    return books[0]


def bbb_book(excess=10.0):
    """ตัวที่สอง (60:40 · P₀ 9 · ราคาตอนนี้ 9) สำหรับรวมพอร์ต"""
    return book(SIXTY_FORTY.legs, excess=excess, symbol="BBB")


def visible(fig) -> dict[str, object]:
    return {t.name: t.visible for t in fig.data if t.showlegend is not False}


# ---------------------------------------------------------------- สูตร Payoff ใหม่ & ขาหุ้นใหม่

def test_new_payoff_and_stock_leg_formulas_single_call():
    # C = 1500, P0 = 10, L = 100 (1xC7), excess = 20
    item = inputs_of(book(
        [leg("stock", 60), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0)],
        spot=9.0, p0=10.0, fix_c=1500.0, excess=20.0,
    ))
    prices = [4.0, 7.0, 9.0, 10.0, 13.0, 20.0]
    df = goal.goal_curves(item, prices)
    for idx, x in enumerate(prices):
        g = 1500.0 * math.log(x / 10.0)
        expected_stock = g - 100.0 * (x - 10.0)
        expected_payoff = g + 100.0 * max(0.0, 7.0 - x)
        expected_gap = 100.0 * max(0.0, 7.0 - x)
        assert df.loc[idx, "goal"] == pytest.approx(g)
        assert df.loc[idx, "stock_leg"] == pytest.approx(expected_stock)
        assert df.loc[idx, "payoff"] == pytest.approx(expected_payoff)
        assert df.loc[idx, "payoff_e"] == pytest.approx(expected_payoff + 20.0)
        assert df.loc[idx, "gap"] == pytest.approx(expected_gap)
        assert df.loc[idx, "gap_e"] == pytest.approx(expected_gap + 20.0)

    # สำหรับ ITM Call LEAPS (P0 >= K): stock_leg + leaps_leg ≡ payoff ทุกจุด
    assert np.allclose(df["payoff"], df["stock_leg"] + df["leaps_leg"])
    # ใต้ Strike (x=4): เบาะ +300 · ที่และเหนือ Strike (x>=7): gap = 0
    assert df.loc[0, "gap"] == pytest.approx(300.0)
    assert np.allclose(df.loc[1:, "gap"], 0.0)


def test_new_formulas_with_multiple_calls_and_no_calls():
    multi = inputs_of(book(
        [leg("stock", 20),
         leg("call", 1, strike=7.0, delta=0.85, multiplier=100.0),
         leg("call", 2, strike=8.0, delta=0.75, multiplier=100.0)],
        spot=9.0, p0=10.0, fix_c=3000.0,
    ))
    prices = [5.0, 7.5, 10.0, 14.0]
    df = goal.goal_curves(multi, prices)
    for idx, x in enumerate(prices):
        g = 3000.0 * math.log(x / 10.0)
        assert df.loc[idx, "stock_leg"] == pytest.approx(g - 300.0 * (x - 10.0))
        cushion = 100.0 * max(0.0, 7.0 - x) + 200.0 * max(0.0, 8.0 - x)
        assert df.loc[idx, "payoff"] == pytest.approx(g + cushion)
        assert df.loc[idx, "gap"] == pytest.approx(cushion)
    assert np.allclose(df["payoff"], df["stock_leg"] + df["leaps_leg"])

    stock_only = inputs_of(book([leg("stock", 150)], spot=10.0, p0=10.0, fix_c=1500.0))
    df_only = goal.goal_curves(stock_only, [5.0, 10.0, 15.0])
    assert np.allclose(df_only["stock_leg"], df_only["goal"])
    assert np.allclose(df_only["payoff"], df_only["goal"])
    assert np.allclose(df_only["gap"], 0.0)


def test_with_itm_leaps_payoff_touches_goal_above_strike_and_cushions_below():
    inputs = inputs_of(SIXTY_FORTY)
    assert inputs.stock_weight == pytest.approx(0.4) and inputs.leaps_weight == pytest.approx(0.6)
    assert inputs.coverage == pytest.approx(1.0)
    df = goal.goal_curves(inputs, goal.goal_grid(inputs))
    assert df["gap"].min() >= -1e-9
    h = 1e-6
    slope = goal.goal_curves(inputs, [9.0, 9.0 + h]).diff().iloc[1] / h
    assert slope["payoff"] == pytest.approx(slope["goal"], rel=1e-4) == pytest.approx(1500 / 9, rel=1e-4)


def test_the_real_shaped_fixture_uses_webull_holdings_and_the_bot_chain():
    inputs = inputs_of(aaa_book())
    assert (inputs.fix_c, inputs.p0, inputs.spot, inputs.shares, inputs.excess) == (1500.0, 10.0, 9.0, 60.0, 20.0)
    assert inputs.stock_weight == pytest.approx(0.36) and inputs.leaps_weight == pytest.approx(0.48)
    assert inputs.coverage == pytest.approx(0.84) and inputs.pct_now == pytest.approx(90.0)
    now = goal.goal_at(inputs)
    expected_goal = 1500.0 * math.log(0.9)
    assert now["goal"] == pytest.approx(expected_goal)
    assert now["stock_leg"] == pytest.approx(expected_goal - 100.0 * (9.0 - 10.0))
    assert now["leaps_leg"] == pytest.approx(100.0 * ((9.0 - 7.0) - (10.0 - 7.0)))
    assert now["payoff"] == pytest.approx(expected_goal)
    assert now["gap"] == pytest.approx(0.0)
    assert now["payoff_e"] == pytest.approx(expected_goal + 20.0)
    assert now["gap_e"] == pytest.approx(20.0)
    assert inputs.needed_leaps_shares == pytest.approx(96.0) and inputs.option_text() == "1×C7"


def test_scalar_goal_at_matches_vectorized_goal_curves_exactly():
    with_put = inputs_of(book(
        [leg("stock", 20),
         leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=6.0, p0=10.0, fix_c=1500.0, excess=25.0,
    ))
    prices = [3.5, 6.0, 7.0, 8.0, 10.0, 15.0]
    df = goal.goal_curves(with_put, prices)
    for idx, price in enumerate(prices):
        scalar = goal.goal_at(with_put, price)
        for key in goal.VALUE_KEYS:
            assert scalar[key] == pytest.approx(float(df.loc[idx, key]), rel=1e-12, abs=1e-12)


def test_payoff_plus_e_shifts_the_whole_payoff_by_the_bot_excess():
    inputs = inputs_of(aaa_book())
    df = goal.goal_curves(inputs, goal.goal_grid(inputs))
    assert np.allclose(df["payoff_e"], df["payoff"] + 20.0) and np.allclose(df["gap_e"], df["gap"] + 20.0)


def test_the_leaps_leg_is_flat_below_the_strike_and_zero_at_p0():
    inputs = inputs_of(aaa_book())
    df = goal.goal_curves(inputs, [3.0, 5.0, 7.0, 10.0, 12.0])
    assert df["leaps_leg"].tolist() == [-300.0, -300.0, -300.0, 0.0, 200.0]


# ---------------------------------------------------------------- ขา Long Put

def test_long_put_leg_payoff_is_zero_at_p0_and_supports_otm_and_itm_puts():
    otm = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.12, multiplier=100.0)],
        spot=13.0, p0=11.0, fix_c=1500.0, excess=100.0,
    ))
    assert otm.option_text() == "1×C7 + 1×P8"
    assert otm.put_shares == pytest.approx(100.0) and otm.leaps_shares == pytest.approx(100.0)
    df = goal.goal_curves(otm, [4.0, 8.0, 11.0, 13.0])
    assert df["put_leg"].tolist() == [400.0, 0.0, 0.0, 0.0]
    assert np.allclose(df["payoff"], df["stock_leg"] + df["leaps_leg"] + df["put_leg"])
    assert np.allclose(df["payoff_e"], df["payoff"] + 100.0)

    itm = inputs_of(book([leg("stock", 50), leg("put", 1, strike=12.0, delta=-0.6, multiplier=100.0)],
                         spot=10.0, p0=10.0, fix_c=1500.0))
    df_itm = goal.goal_curves(itm, [8.0, 10.0, 12.0, 15.0])
    assert df_itm["put_leg"].tolist() == [200.0, 0.0, -200.0, -200.0]
    assert np.allclose(df_itm["payoff"], df_itm["goal"] + df_itm["put_leg"])


def test_long_put_weights_and_partial_missing_delta_fail_closed():
    full = inputs_of(book(
        [leg("stock", 60), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=10.0, p0=10.0, fix_c=1500.0,
    ))
    assert full.stock_weight == pytest.approx(600 / 1500)
    assert full.leaps_weight == pytest.approx(800 / 1500)
    assert full.put_weight == pytest.approx(-200 / 1500)
    assert full.coverage == pytest.approx(1200 / 1500)

    no_call_delta = inputs_of(book(
        [leg("stock", 20.0), leg("call", 1, strike=7.0, delta=None, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.15, multiplier=100.0)],
        spot=13.0, p0=11.0, fix_c=1500.0,
    ))
    assert no_call_delta.leaps_weight is None and no_call_delta.coverage is None
    assert no_call_delta.put_weight == pytest.approx(-0.15 * 100 * 13.0 / 1500)

    no_put_delta = inputs_of(book(
        [leg("stock", 60), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=None, multiplier=100.0)],
        spot=10.0, p0=10.0, fix_c=1500.0,
    ))
    assert no_put_delta.leaps_weight == pytest.approx(800 / 1500)
    assert no_put_delta.put_weight is None and no_put_delta.coverage is None
    assert np.isfinite(goal.goal_curves(no_put_delta, [6.0, 10.0])["payoff"]).all()


def test_missing_delta_hides_only_the_weights():
    inputs = inputs_of(book([leg("stock", 60), leg("call", 1, strike=7.0, delta=None, multiplier=100.0)]))
    assert inputs.leaps_weight is None and inputs.coverage is None
    assert np.isfinite(goal.goal_curves(inputs, [8.0, 9.0])["payoff"]).all()
    assert "leaps_weight = Σ delta · leaps_shares · spot / fix_c = (0) · 9 / 1,500 = —" in goal.equation_text(inputs)


# ---------------------------------------------------------------- Fail-closed & Audit Hardening

@pytest.mark.parametrize("b, words", [
    (book([leg("stock", 60)], chain=False), "ไม่มี chain ของ bot"),
    (book([leg("stock", 60)], usable=False), "Webull กับ bot ไม่ตรงกัน"),
    (book([leg("stock", 60)], p0=None), "ไม่มี FIX_C หรือ P₀"),
    (book([leg("stock", 60)], fix_c=0.0), "ไม่มี FIX_C หรือ P₀"),
    (book([leg("stock", 60)], fix_c=True), "ไม่มี FIX_C หรือ P₀"),
    (book([leg("stock", 60)], p0=True), "ไม่มี FIX_C หรือ P₀"),
    (book([leg("stock", 60)], spot=None), "ไม่มีราคาหุ้น"),
    (book([leg("stock", 60)], spot=False), "ไม่มีราคาหุ้น"),
    (book([leg("stock", -5)]), "หุ้น short"),
    (book([leg("stock", float("nan"))]), "หุ้น short"),
    (book([leg("call", -1, strike=7.0, delta=0.8, multiplier=100.0)]), "ไม่ใช่ long call/put"),
    (book([leg("put", -1, strike=8.0, delta=-0.3, multiplier=100.0)]), "ไม่ใช่ long call/put"),
    (book([leg("call", 1, strike=7.0, delta=0.8, multiplier=0.0)]), "ไม่ใช่ long call/put"),
])
def test_inputs_fail_closed_with_a_reason(b, words):
    inputs, issue = goal.goal_inputs(b)
    assert inputs is None and words in issue and issue.startswith("AAA: ")


def test_audit_hardening_non_finite_delta_empty_inputs_and_empty_prices():
    # delta เป็น NaN / inf / bool ต้อง fail closed เป็น None ไม่ใช่แพร่ NaN
    bad_delta = inputs_of(book(
        [leg("stock", 60),
         leg("call", 1, strike=7.0, delta=float("nan"), multiplier=100.0),
         leg("put", 1, strike=8.0, delta=True, multiplier=100.0)],
        spot=10.0, p0=10.0, fix_c=1500.0,
    ))
    assert bad_delta.calls[0].delta is None and bad_delta.puts[0].delta is None
    assert bad_delta.leaps_weight is None and bad_delta.put_weight is None and bad_delta.coverage is None

    # ราคา <= 0 หรือรายการว่างต้องไม่ crash
    empty_df = goal.goal_curves(bad_delta, [])
    assert empty_df.empty and list(empty_df.columns) == [goal.PRICE, *goal.VALUE_KEYS]
    assert goal.goal_at(bad_delta, 0.0)["payoff"] is None
    assert goal.goal_at(bad_delta, -5.0)["goal"] is None
    bad_x_df = goal.goal_curves(bad_delta, [-1.0, 0.0, 10.0])
    assert bad_x_df["payoff"].iloc[:2].isna().all() and bad_x_df["payoff"].iloc[2] == pytest.approx(0.0)

    # items ว่างใน portfolio_pct_now / summary ต้อง raise ValueError ชัดเจน ไม่ใช่ ZeroDivisionError
    with pytest.raises(ValueError, match="empty"):
        goal.portfolio_pct_now([])
    with pytest.raises(ValueError, match="empty"):
        goal.summary([])


def test_the_price_axis_centers_p0_at_100_pct_from_zero_to_two_p0():
    inputs = inputs_of(aaa_book())
    grid = goal.goal_grid(inputs)
    assert grid.min() == pytest.approx(0.1) and grid.max() == pytest.approx(20.0)     # 1% … 200% ของ P₀ 10
    assert {9.0, 10.0, 7.0} <= set(grid.round(9).tolist()) and (np.diff(grid) > 0).all()
    axis = goal.symbol_axis(inputs)
    assert (axis.col, axis.x_max, axis.y_fit_from) == (goal.PRICE, 20.0, 2.5)
    pct = goal.pct_grid([inputs])
    assert pct.min() == pytest.approx(1.0) and pct.max() == pytest.approx(200.0) and 90.0 in pct


def test_symbol_axis_and_grid_include_put_strikes_and_collapse_collisions():
    both = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=13.0, p0=11.0,
    ))
    grid = goal.goal_grid(both)
    assert {7.0, 8.0, 11.0, 13.0} <= set(grid.round(9).tolist())
    assert [m[1] for m in goal.symbol_axis(both).marks] == ["K 7 (C)", "K 8 (P)", "P₀ 11", "ตอนนี้ 13"]

    same_strike = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=8.0, delta=0.7, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.3, multiplier=100.0)],
        spot=9.0, p0=10.0,
    ))
    assert [m[1] for m in goal.symbol_axis(same_strike).marks] == ["K 8 (C+P)", "P₀ 10", "ตอนนี้ 9"]

    no_put = inputs_of(aaa_book())
    assert [m[1] for m in goal.symbol_axis(no_put).marks] == ["K 7", "P₀ 10", "ตอนนี้ 9"]


def test_the_equations_use_names_and_real_values():
    text = goal.equation_text(inputs_of(aaa_book()))
    for line in (
        "stock_weight = shares · spot / fix_c = 60.00 · 9 / 1,500 = 0.360",
        "coverage     = stock_weight + leaps_weight = 84.0%",
        "goal      = fix_c · ln(x / p0)  = 1,500 · -0.105361 = -158.04",
        "stock_leg = fix_c · ln(x / p0) − L · (x − p0) = -158.04 − 100 · (9 − 10) = -58.04",
        "leaps_leg = Σ leaps_shares · [max(0, x − K) − max(0, p0 − K)] = 100 · [2 − 3] = -100.00",
        "payoff    = fix_c · ln(x / p0) + Σ L · max(0, K − x) = -158.04 + (100 · max(0, 7 − 9)) = -158.04",
        "gap       = payoff − goal = +0.00",
        "excess    = Eₙ สะสมของ bot (chain) = +20.00",
        "payoff_e  = payoff + excess = -138.04",
        "gap_e     = payoff_e − goal = +20.00",
        "= 96.0 หุ้น · ถืออยู่ 100 หุ้น",
    ):
        assert line in text

    with_put = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0, expiry=date(2027, 5, 21))],
        spot=6.0, p0=10.0, fix_c=1500.0, excess=25.0,
    ))
    eq = goal.equation_text(with_put)
    for expected in (
        "Put        = 100 หุ้น (Put K 8 · หมด 2027-05-21 · delta -0.2000)",
        "put_weight   = Σ delta · put_shares · spot / fix_c = (-0.2000 · 100) · 6 / 1,500 = -0.080",
        "coverage     = stock_weight + leaps_weight + put_weight",
        "put_leg   = Σ put_shares · [max(0, K − x) − max(0, K − p0)] = 100 · [2 − 0] = +200.00",
        "payoff    = fix_c · ln(x / p0) + Σ L · max(0, K − x) + put_leg =",
    ):
        assert expected in eq


def test_collect_keeps_usable_symbols_and_reasons_for_the_rest():
    other = book([leg("stock", 10)], chain=False, symbol="BBB")
    items, issues = goal.collect([aaa_book(), other])
    assert [i.symbol for i in items] == ["AAA"]
    assert issues == ["BBB: ไม่มี chain ของ bot ใน Firebase PROD (ต้องใช้ FIX_C และ P₀) — ไม่แสดงในแท็บนี้"]
    table = goal.overview_table(items)
    assert table["ครอบคลุม %"].round(1).tolist() == [84.0] and table["ตอนนี้ % ของ P₀"].tolist() == [90.0]
    assert table.loc[0, "Eₙ (bot)"] == 20.0 and round(table.loc[0, "Payoff + Eₙ ตอนนี้"], 2) == -138.04


# ---------------------------------------------------------------- รวมพอร์ต

def test_the_portfolio_sums_each_symbol_at_the_same_percent_of_its_own_p0():
    items = [inputs_of(aaa_book()), inputs_of(bbb_book())]
    df = goal.portfolio_curves(items, [50.0, 100.0, 150.0, 200.0])
    parts = [goal.goal_curves(i, [i.p0 * 0.5, i.p0, i.p0 * 1.5, i.p0 * 2.0]) for i in items]
    for key in goal.VALUE_KEYS:
        if key == "put_leg":
            assert df[key].isna().all()
        else:
            assert np.allclose(df[key], parts[0][key].to_numpy() + parts[1][key].to_numpy())
    assert df.loc[1, "goal"] == pytest.approx(0.0) and df.loc[1, "payoff"] == pytest.approx(0.0)
    assert np.allclose(df["payoff_e"], df["payoff"] + 30.0)                     # Eₙ 20 + 10
    assert np.allclose(df["goal"], 3000 * np.log(df[goal.PCT] / 100))


def test_portfolio_combines_put_and_no_put_symbols_without_nan_contamination():
    no_put = inputs_of(aaa_book())
    with_put = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=10.0, p0=10.0, fix_c=1500.0, excess=30.0, symbol="BBB",
    ))
    df = goal.portfolio_curves([no_put, with_put], [50.0, 100.0, 150.0])
    assert df["put_leg"].tolist() == [300.0, 0.0, 0.0]
    assert df["payoff_e"].notna().all()

    tot = goal.summary([no_put, with_put])
    assert tot["put_leg"] == pytest.approx(0.0)
    assert tot["put_weight"] == pytest.approx(-200.0 / 3000.0)
    assert tot["coverage"] == pytest.approx((540 + 200 + 720 + 800 - 200) / 3000.0)

    table = goal.overview_table([no_put, with_put])
    assert "ขา Put %" in table.columns
    assert table["LEAPS"].tolist() == ["1×C7", "1×C7 + 1×P8"]
    assert table["ขา Put %"].tolist() == pytest.approx([0.0, -200.0 / 1500.0 * 100])

    plain_table = goal.overview_table([no_put])
    assert "ขา Put %" not in plain_table.columns
    assert goal.portfolio_curves([no_put], [80.0, 120.0])["put_leg"].isna().all()


def test_at_the_portfolio_now_percent_the_goal_line_equals_the_sum_of_todays_goals():
    items = [inputs_of(aaa_book()), inputs_of(book(SIXTY_FORTY.legs, spot=7.2, excess=10.0, symbol="BBB"))]
    now = goal.portfolio_pct_now(items)                              # 90% กับ 80% (FIX_C เท่ากัน)
    assert now == pytest.approx(100 * math.sqrt(0.9 * 0.8))
    at = goal.portfolio_curves(items, [now]).iloc[0]
    total = goal.summary(items)
    assert at["goal"] == pytest.approx(total["goal"])
    assert now in goal.pct_grid(items)
    text = goal.portfolio_equation_text(items)
    assert f"ตอนนี้ (เทียบเท่า) pct* = 100 · exp(Σ fix_c_i · ln(pct_i / 100) / Σ fix_c_i) = {now:.2f}%" in text


def test_one_symbol_without_excess_removes_payoff_plus_e_from_the_portfolio():
    items = [inputs_of(aaa_book()), inputs_of(bbb_book(excess=None))]
    df = goal.portfolio_curves(items, [80.0, 120.0])
    assert df["payoff_e"].isna().all() and df["payoff"].notna().all()
    assert goal.summary(items)["payoff_e"] is None and goal.summary(items)["excess"] is None


def test_the_portfolio_summary_adds_today_values_and_weights_by_total_fix_c():
    aaa, bbb = inputs_of(aaa_book()), inputs_of(bbb_book())
    total = goal.summary([aaa, bbb])
    assert total["fix_c"] == 3000.0 and total["excess"] == 30.0
    assert total["stock_weight"] == pytest.approx((540 + 600) / 3000)
    assert total["leaps_weight"] == pytest.approx((0.8 * 100 * 9 + 1.0 * 100 * 9) / 3000)
    for key in goal.VALUE_KEYS:
        if key == "put_leg":
            assert total[key] is None
        else:
            assert total[key] == pytest.approx(goal.goal_at(aaa)[key] + goal.goal_at(bbb)[key])
    axis = goal.portfolio_axis([aaa, bbb])
    assert (axis.col, axis.x_max, axis.suffix) == (goal.PCT, 200.0, "%")
    now = goal.portfolio_pct_now([aaa, bbb])
    assert now == pytest.approx(100 * math.sqrt(0.9))
    assert axis.marks == ((100.0, "P₀ (100%)", "dash", False), (now, "ตอนนี้ 94.9%", "solid", True))
    text = goal.portfolio_equation_text([aaa, bbb])
    assert text.startswith("รวมพอร์ต (2 ตัว)") and "goal_รวม(pct)     = Σ fix_c_i · ln(pct / 100) = 3,000" in text
    assert "payoff_รวม(pct)   = Σ [fix_c_i · ln(x_i / p0_i) + Σ L · max(0, K − x_i)]" in text
    assert "payoff_e_รวม(pct) = payoff_รวม(pct) + Σ excess_i = payoff_รวม(pct) +30.00" in text


# ---------------------------------------------------------------- กราฟ + การจัดกึ่งกลาง P₀ และล็อกสเกลบน-ล่าง

def test_by_default_only_the_goal_and_payoff_plus_e_are_shown():
    inputs = inputs_of(aaa_book())
    df = goal.goal_curves(inputs, goal.goal_grid(inputs))
    fig = goal.goal_figure(df, goal.symbol_axis(inputs), now=(inputs.spot, goal.goal_at(inputs)), theme="dark")
    assert visible(fig) == {goal.NAMES["goal"]: True, goal.NAMES["stock_leg"]: "legendonly",
                            goal.NAMES["leaps_leg"]: "legendonly", goal.NAMES["payoff"]: "legendonly",
                            goal.NAMES["payoff_e"]: True}
    band = next(t for t in fig.data if t.name == "แถบ Eₙ")
    payoff_line = next(t for t in fig.data if t.name == goal.NAMES["payoff"])
    assert band.legendgroup == payoff_line.legendgroup == "payoff" and band.visible == "legendonly"
    assert band.fill == "toself"
    ends = [a.text.split(" <b>")[0] for a in fig.layout.annotations if a.xanchor == "left" and a.xshift == 8]
    assert ends == ["เป้า", "Payoff+Eₙ"]
    texts = [a.text for a in fig.layout.annotations]
    assert {"K 7", "P₀ 10", "ตอนนี้ 9"} <= set(texts)
    assert "ตอนนี้: Payoff + Eₙ <b>-138</b> · เป้า -158 · ห่าง +20" in texts
    assert list(fig.layout.xaxis.range) == [0.0, 20.0]


def test_goal_figure_shows_put_leg_legendonly_only_when_puts_exist():
    no_put = inputs_of(aaa_book())
    fig_plain = goal.goal_figure(goal.goal_curves(no_put, goal.goal_grid(no_put)),
                                 goal.symbol_axis(no_put), now=(no_put.spot, goal.goal_at(no_put)), theme="light")
    assert goal.NAMES["put_leg"] not in visible(fig_plain)

    with_put = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=11.0, p0=11.0, excess=25.0,
    ))
    fig_put = goal.goal_figure(goal.goal_curves(with_put, goal.goal_grid(with_put)),
                               goal.symbol_axis(with_put), now=(with_put.spot, goal.goal_at(with_put)), theme="dark")
    assert visible(fig_put) == {
        goal.NAMES["goal"]: True,
        goal.NAMES["stock_leg"]: "legendonly",
        goal.NAMES["leaps_leg"]: "legendonly",
        goal.NAMES["put_leg"]: "legendonly",
        goal.NAMES["payoff"]: "legendonly",
        goal.NAMES["payoff_e"]: True,
    }


def test_top_and_bottom_charts_center_p0_and_align_axes():
    assert goal.GOAL_SCHEMA >= 18
    assert goal.RANGE_HI == 2.0
    assert goal.P0_LINE_ALPHA == pytest.approx(0.375)
    expected_p0_color = goal._rgba(goal.STATUS["critical"], goal.P0_LINE_ALPHA)

    def vline_at(fig, x_val):
        return next(s for s in fig.layout.shapes if s.type == "line" and s.x0 == pytest.approx(x_val) and s.x1 == pytest.approx(x_val))

    in_sym = inputs_of(aaa_book())
    sym_axis = goal.symbol_axis(in_sym)
    sym_df = goal.goal_curves(in_sym, goal.goal_grid(in_sym))
    top_sym = goal.goal_figure(sym_df, sym_axis, now=(in_sym.spot, goal.goal_at(in_sym)), theme="light")
    bot_sym = goal.gap_figure(sym_df, sym_axis, theme="light")
    assert list(top_sym.layout.xaxis.range) == [0.0, 2.0 * in_sym.p0]
    assert list(bot_sym.layout.xaxis.range) == [0.0, 2.0 * in_sym.p0]
    assert sum(top_sym.layout.xaxis.range) / 2.0 == pytest.approx(in_sym.p0)
    assert sum(bot_sym.layout.xaxis.range) / 2.0 == pytest.approx(in_sym.p0)
    assert top_sym.layout.xaxis.automargin is False and bot_sym.layout.xaxis.automargin is False
    assert top_sym.layout.yaxis.automargin is False and bot_sym.layout.yaxis.automargin is False
    for side in ("l", "r", "b", "autoexpand"):
        assert getattr(top_sym.layout.margin, side) == getattr(bot_sym.layout.margin, side)
    assert top_sym.layout.margin.autoexpand is False
    for fig in (top_sym, bot_sym):
        p0_line = vline_at(fig, in_sym.p0)
        assert p0_line.line.dash == "dash" and p0_line.line.color == expected_p0_color
        assert vline_at(fig, in_sym.spot).line.color != expected_p0_color

    items = [in_sym, inputs_of(bbb_book())]
    port_axis = goal.portfolio_axis(items)
    port_df = goal.portfolio_curves(items, goal.pct_grid(items))
    top_port = goal.goal_figure(port_df, port_axis, now=(goal.portfolio_pct_now(items), goal.summary(items)),
                                theme="dark")
    bot_port = goal.gap_figure(port_df, port_axis, theme="dark")
    assert list(top_port.layout.xaxis.range) == [0.0, 200.0]
    assert list(bot_port.layout.xaxis.range) == [0.0, 200.0]
    assert sum(top_port.layout.xaxis.range) / 2.0 == pytest.approx(100.0)
    assert sum(bot_port.layout.xaxis.range) / 2.0 == pytest.approx(100.0)
    for side in ("l", "r", "b", "autoexpand"):
        assert getattr(top_port.layout.margin, side) == getattr(bot_port.layout.margin, side)
    assert top_port.layout.margin.autoexpand is False
    for fig in (top_port, bot_port):
        p0_line = vline_at(fig, 100.0)
        assert p0_line.line.dash == "dash" and p0_line.line.color == expected_p0_color


def test_the_y_axis_fits_from_a_quarter_of_p0_so_the_log_tail_does_not_flatten_the_chart():
    inputs = inputs_of(aaa_book())
    df = goal.goal_curves(inputs, goal.goal_grid(inputs))
    fig = goal.goal_figure(df, goal.symbol_axis(inputs))
    low = fig.layout.yaxis.range[0]
    assert df["goal"].min() < low < 1500 * math.log(0.25)
    assert "autoScale2d" not in goal.CHART_CONFIG["modeBarButtonsToRemove"]


def test_the_gap_chart_keeps_both_lines_and_shows_only_gap_plus_e_at_first():
    inputs = inputs_of(aaa_book())
    df = goal.goal_curves(inputs, goal.goal_grid(inputs))
    gap = goal.gap_figure(df, goal.symbol_axis(inputs))
    assert [(t.name, t.visible) for t in gap.data] == [(goal.NAMES["gap"], "legendonly"), (goal.NAMES["gap_e"], True)]
    assert {"▲ เหนือเป้า", "▼ ใต้เป้า"} <= {a.text for a in gap.layout.annotations}
    assert not gap.layout.yaxis.hoverformat.startswith("+")


def test_without_excess_the_payoff_is_shown_instead():
    inputs = inputs_of(book([leg("stock", 60), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0)]))
    df = goal.goal_curves(inputs, goal.goal_grid(inputs))
    assert df["payoff_e"].isna().all() and goal.goal_at(inputs)["payoff_e"] is None
    fig = goal.goal_figure(df, goal.symbol_axis(inputs), now=(inputs.spot, goal.goal_at(inputs)))
    shown = visible(fig)
    assert goal.NAMES["payoff_e"] not in shown and shown[goal.NAMES["payoff"]] is True
    assert not any(t.name == "แถบ Eₙ" for t in fig.data)
    assert any(a.text.startswith("ตอนนี้: Payoff <b>") for a in fig.layout.annotations)
    gap = goal.gap_figure(df, goal.symbol_axis(inputs))
    assert len(gap.data) == 1 and gap.data[0].showlegend is False and gap.data[0].visible is True
    assert "payoff_e  = payoff + excess = —" in goal.equation_text(inputs)


def test_the_portfolio_chart_uses_percent_of_p0_and_a_band_for_today():
    items = [inputs_of(aaa_book()), inputs_of(bbb_book())]
    axis = goal.portfolio_axis(items)
    fig = goal.goal_figure(goal.portfolio_curves(items, goal.pct_grid(items)), axis)
    assert list(fig.layout.xaxis.range) == [0.0, 200.0] and fig.layout.xaxis.ticksuffix == "%"
    texts = {a.text for a in fig.layout.annotations}
    assert {"P₀ (100%)", "ตอนนี้ 94.9%"} <= texts
    assert len(fig.layout.shapes) == 2


def test_the_module_stays_isolated():
    tree = ast.parse(Path(goal.__file__).read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"lego_positions", "lego_payoff", "streamlit", "lego_webull_read"}


# ---------------------------------------------------------------- กราฟเวลา: Eₙ · เฉลี่ยต่อวัน · ต้นทุน option (ev) · Cash Burn

T_NOW = pd.Timestamp(NOW)
DAY = pd.Timedelta(days=1)


def timed(symbol="AAA", *, t0_days=4.0, fills=(), calls=(), puts=(), excess=None, source="row"):
    """GoalInputs ที่มี t0 = NOW − t0_days และ fill (วันหลัง t0, Aₙ, Eₙ)"""
    t0 = None if t0_days is None else T_NOW - t0_days * DAY
    rows = tuple((t0 + d * DAY, a, e) for d, a, e in fills)
    last = rows[-1][2] if rows else 0.0
    return goal.GoalInputs(symbol, 1500.0, 10.0, 9.0, 60.0, tuple(calls), last if excess is None else excess,
                           rows, t0, source if t0 is not None else None, tuple(puts))


CALL_C7 = goal.LeapsCall(7.0, 100.0, 0.8, date(2027, 5, 21), 4.90)


def test_cash_burn_holds_the_deepest_negative_actual():
    actual = [-500, -400, -300, -1200, -500]
    item = timed(fills=[(0.5 * (n + 1), a, 1.0) for n, a in enumerate(actual)])
    df = goal.cash_timeline([item], T_NOW)
    assert df["actual"].tolist() == [0, -500, -400, -300, -1200, -500, -500]
    assert df["cash_burn"].tolist() == [0, -500, -500, -500, -1200, -1200, -1200]
    assert df["cash_burn_now"].tolist() == [0, -500, -400, -300, -1200, -500, -500]
    s = goal.cash_summary([item], T_NOW)
    s_pre = goal.cash_summary([item], T_NOW, timeline=df)
    assert s == s_pre
    assert (s["cash_burn"], s["cash_burn_now"]) == (-1200.0, -500.0)
    up = goal.cash_timeline([timed(fills=[(1, 300.0, 1.0), (2, -50.0, 2.0)])], T_NOW)
    assert up["cash_burn"].tolist() == [0, 0, -50, -50]
    assert up["cash_burn_now"].tolist() == [0, 0, -50, -50]
    daily = goal.daily_burn(df)
    assert daily["cash_burn_now"].tolist() == [0, 0, -400, -1200, -500, -500]
    assert [t.hour for t in daily[goal.TIME]] == [15, 0, 0, 0, 0, 15]
    assert goal.daily_burn(df.iloc[:0]).empty
    changes = goal.step_changes(daily)
    assert changes["cash_burn_now"].tolist() == [-400, -1200, -500]
    assert changes[goal.TIME].tolist() == daily[goal.TIME].iloc[2:5].tolist()
    flat = goal.daily_burn(goal.cash_timeline([timed(fills=[(1, 50.0, 1.0)])], T_NOW))
    assert goal.step_changes(flat).empty
    back = goal.cash_summary([timed(fills=[(1, -50.0, 1.0), (2, 300.0, 2.0)])], T_NOW)
    assert (back["cash_burn"], back["cash_burn_now"]) == (-50.0, 0.0)


def test_portfolio_cash_burn_is_the_running_min_of_the_summed_actual():
    x = timed("X", t0_days=4, fills=[(1, -100.0, 3.0), (2, 0.0, 5.0)])
    y = timed("Y", t0_days=1, fills=[(0.5, -80.0, 2.0)])
    df = goal.cash_timeline([x, y], T_NOW)
    assert df["actual"].tolist() == [0, -100, 0, 0, -80, -80]
    assert df["excess"].tolist() == [0, 3, 5, 5, 7, 7]
    assert df["cash_burn"].min() == -100
    assert df[goal.TIME].iloc[-1] == T_NOW


def test_option_ev_counts_only_time_value_from_p0_including_long_put():
    inputs = inputs_of(aaa_book())
    assert inputs.calls[0].cost == 4.9 and inputs.option_ev == pytest.approx(100 * (4.90 - (10 - 7))) == 190.0
    otm = timed(calls=[goal.LeapsCall(12.0, 200.0, 0.4, None, 1.5)])
    assert otm.option_ev == pytest.approx(300.0)
    missing = timed(calls=[goal.LeapsCall(7.0, 100.0, 0.8, None, None)], fills=[(1, -10.0, 4.0)])
    assert missing.option_ev is None
    summary = goal.cash_summary([missing], T_NOW)
    assert summary["ev_cost"] is None and summary["status"] is None
    assert any("ไม่ส่ง cost_price" in n for n in summary["notes"])
    assert any("ไม่มี LEAPS" in n for n in goal.cash_summary([timed(fills=[(1, 0.0, 1.0)])], T_NOW)["notes"])

    t0 = T_NOW - 4 * DAY
    fills = ((t0 + DAY, -60.0, 10.0), (t0 + 3 * DAY, -80.0, 20.0))
    call = goal.LeapsCall(7.0, 100.0, 0.8, date(2027, 5, 21), 4.90)   # P0=11 -> ev = 90
    put = goal.LongPut(8.0, 100.0, -0.15, date(2027, 3, 19), 0.75)    # P0=11 -> ev = 75
    both = goal.GoalInputs("AAA", 1500.0, 11.0, 13.0, 20.0, (call,), 20.0, fills, t0, "row", (put,))
    assert both.option_ev == pytest.approx(165.0)
    assert goal.first_expiry([both]) == pd.Timestamp("2027-03-19 20:00", tz="UTC")
    s = goal.cash_summary([both], T_NOW, to_expiry=True)
    assert s["ev_cost"] == pytest.approx(165.0)
    assert "ev = 100 · (4.9 − max(0, 11 − 7)) + 100 · (0.75 − max(0, 8 − 11)) = +165.00" in goal.cash_equation_text([both], s)


def test_the_daily_average_line_meets_the_option_cost_at_the_breakeven_day():
    inputs = timed(t0_days=4, fills=[(1, -60.0, 8.0), (3, -100.0, 20.0)], calls=[CALL_C7])
    s = goal.cash_summary([inputs], T_NOW)
    assert s["excess"] == 20.0 and s["per_day"] == pytest.approx(5.0) and s["ev_cost"] == pytest.approx(190.0)
    assert s["cash_burn"] == -100.0 and s["days"] == pytest.approx(4.0)
    assert goal.trend_value(s, T_NOW) == pytest.approx(20.0)
    assert goal.trend_value(s, T_NOW - 4 * DAY) == 0.0
    assert s["status"] == "projected" and s["breakeven"] == T_NOW + 34 * DAY
    assert goal.trend_value(s, s["breakeven"]) == pytest.approx(190.0) and s["end"] == s["breakeven"]
    assert goal.breakeven_text(s) == "คาด 2026-12-21 (อีก 34 วัน)"


def test_breakeven_states_and_zero_span_cash_figure():
    covered = goal.cash_summary([timed(fills=[(1, 0.0, 250.0)], calls=[CALL_C7])], T_NOW)
    assert covered["status"] == "covered" and covered["end"] > T_NOW
    slow = goal.cash_summary([timed(t0_days=400, fills=[(1, 0.0, 1.0)], calls=[CALL_C7])], T_NOW)
    assert slow["status"] == "after_expiry" and slow["end"] == pd.Timestamp("2027-05-21 20:00", tz="UTC")
    assert "ไม่ทันLEAPS หมดอายุ 2027-05-21" in goal.breakeven_text(slow)
    losing = goal.cash_summary([timed(fills=[(1, 0.0, -3.0)], calls=[CALL_C7])], T_NOW)
    assert losing["status"] == "never" and losing["end"] == T_NOW
    fresh = goal.cash_summary([timed(t0_days=0.01, calls=[CALL_C7])], T_NOW)
    assert fresh["per_day"] is None and any("ไม่ถึง 1 ชั่วโมง" in n for n in fresh["notes"])

    # brand-new chain (t0 == now): แกนเวลาไม่ยุบเป็นจุดเดียว
    brand_new = timed(t0_days=0.0, calls=[CALL_C7])
    df_new = goal.cash_timeline([brand_new], T_NOW)
    s_new = goal.cash_summary([brand_new], T_NOW, timeline=df_new)
    fig_new = goal.cash_figure(df_new, s_new, theme="light")
    assert pd.Timestamp(fig_new.layout.xaxis.range[1]) > pd.Timestamp(fig_new.layout.xaxis.range[0])


def test_the_portfolio_average_sums_each_chain_from_its_own_t0():
    x = timed("X", t0_days=10, fills=[(1, 0.0, 50.0)])
    y = timed("Y", t0_days=2, fills=[(1, 0.0, 10.0)])
    s = goal.cash_summary([x, y], T_NOW)
    assert s["per_day"] == pytest.approx(10.0) and s["t0"] == T_NOW - 10 * DAY
    assert goal.trend_value(s, T_NOW) == pytest.approx(60.0) == s["excess"]
    assert goal.trend_value(s, T_NOW - 2 * DAY) == pytest.approx(40.0)


def test_no_t0_and_no_fill_means_no_time_chart():
    lonely = timed(t0_days=None)
    assert goal.cash_timeline([lonely], T_NOW).empty
    assert any("ไม่มีเวลาเริ่ม chain" in n for n in goal.cash_summary([lonely], T_NOW)["notes"])
    stale = timed(fills=[(1, 0.0, 5.0)], excess=7.0, source="fill")
    notes = goal.cash_summary([stale], T_NOW)["notes"]
    assert any("t0 = เวลา fill แรก" in n for n in notes) and any("≠ Eₙ ใน state" in n for n in notes)


def test_the_cash_figure_has_four_lines_without_the_en_line():
    inputs = timed(t0_days=4, fills=[(1, -60.0, 8.0), (2, -150.0, 14.0), (3, -100.0, 20.0)], calls=[CALL_C7])
    s = goal.cash_summary([inputs], T_NOW)
    df = goal.cash_timeline([inputs], T_NOW)
    fig = goal.cash_figure(df, s, theme="light", title="t")
    named = {t.name: t for t in fig.data if t.showlegend is not False}
    assert sorted(named, key=lambda n: named[n].legendrank) == [
        "Eₙ เฉลี่ย 5.00 USD/วัน (ตั้งแต่ t0 P₀)",
        "ต้นทุน option (ev ไม่คิด intrinsic)",
        "Cash Burn สะสม (Aₙ ต่ำสุด, ≤ 0)",
        "Cash Burn ตอนนี้ รายวัน (Aₙ ปิดวัน UTC, ≤ 0)",
    ]
    assert np.allclose(named["ต้นทุน option (ev ไม่คิด intrinsic)"].y, 190.0)
    burn = named["Cash Burn สะสม (Aₙ ต่ำสุด, ≤ 0)"]
    assert max(burn.y) <= 0 and list(burn.y) == [0, -60, -150, -150, -150] and burn.line.shape == "hv"
    now_line = named["Cash Burn ตอนนี้ รายวัน (Aₙ ปิดวัน UTC, ≤ 0)"]
    day = (lambda d: pd.Timestamp(f"2026-11-{d}", tz="UTC"))
    assert [goal._utc(t) for t in now_line.x] == [T_NOW - 4 * DAY, day(14), day(15), day(16), day(17), T_NOW]
    assert list(now_line.y) == [0, 0, -60, -150, -100, -100]
    assert now_line.mode == "lines" and now_line.marker.color is None and now_line.fill is None
    assert now_line.line.shape == "hv" and now_line.line.color == "#52514e"
    assert now_line.line.width <= 1 and now_line.line.dash is None
    assert fig.data.index(now_line) < fig.data.index(burn)
    dots = [t for t in fig.data if t.legendgroup == "burn_now" and t.mode == "markers"]
    assert len(dots) == 1 and dots[0].marker.color == "#d03b3b" and dots[0].hoverinfo == "skip"
    assert now_line.visible == "legendonly" == dots[0].visible
    assert dots[0].legendgroup == now_line.legendgroup == "burn_now"
    assert all(t.visible is not False and t.visible != "legendonly" for t in fig.data
               if t.legendgroup != "burn_now")
    assert [goal._utc(t) for t in dots[0].x] == [day(15), day(16), day(17)]
    assert list(dots[0].y) == [-60, -150, -100]
    assert fig.data.index(dots[0]) > fig.data.index(burn)
    projected = next(t for t in fig.data if t.name.endswith("· คาด"))
    assert projected.line.dash == "dash" and projected.y[-1] == pytest.approx(190.0)
    texts = [a.text for a in fig.layout.annotations]
    assert "คืนทุน ev 2026-12-21" in texts and "ตอนนี้" in texts and "t0 · P₀" in texts
    assert "Cash Burn <b>-150</b>" in texts and "ต้นทุน ev <b>+190</b>" in texts
    assert not any(t.startswith("Burn ตอนนี้") for t in texts)
    assert not any(t.startswith("Eₙ <b>") for t in texts)
    assert fig.layout.xaxis.type == "date"
    assert fig.layout.xaxis.automargin is True and fig.layout.margin.autoexpand is True


def test_the_daily_average_line_is_dark_green_in_both_themes():
    inputs = timed(t0_days=4, fills=[(1, -60.0, 8.0), (3, -100.0, 20.0)], calls=[CALL_C7])
    s, df = goal.cash_summary([inputs], T_NOW), goal.cash_timeline([inputs], T_NOW)
    for theme, color in (("light", "#006400"), ("dark", "#1b7a34"), (None, "#006400")):
        fig = goal.cash_figure(df, s, theme=theme)
        trend = [t for t in fig.data if t.legendgroup == "trend" and t.mode == "lines"]
        assert len(trend) == 2 and {t.line.color for t in trend} == {color}
        assert fig.data[-1].marker.line.color == color
        fill = next(t for t in fig.data if t.legendgroup == "trend" and t.fill == "tozeroy")
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
        assert fill.fillcolor == f"rgba({r},{g},{b},{goal.ZONE_ALPHA * 2})"
        assert fill.mode == "none" and fill.showlegend is False and fill.hoverinfo == "skip"


def test_the_green_fill_runs_from_t0_to_now_and_only_above_zero():
    inputs = timed(t0_days=4, fills=[(1, -60.0, 8.0), (3, -100.0, 20.0)], calls=[CALL_C7])
    s, df = goal.cash_summary([inputs], T_NOW), goal.cash_timeline([inputs], T_NOW)
    fig = goal.cash_figure(df, s, theme="light")
    fill = next(t for t in fig.data if t.fill == "tozeroy" and t.legendgroup == "trend")
    solid = next(t for t in fig.data if t.legendgroup == "trend" and t.showlegend is not False)
    assert pd.Timestamp(fill.x[0]) == T_NOW - 4 * DAY and pd.Timestamp(fill.x[-1]) == T_NOW
    assert list(fill.y) == pytest.approx(list(solid.y)) and fill.y[-1] == pytest.approx(20.0)
    assert fig.data.index(fill) < fig.data.index(solid)
    losing = timed(fills=[(1, 0.0, -3.0)], calls=[CALL_C7])
    lfig = goal.cash_figure(goal.cash_timeline([losing], T_NOW), goal.cash_summary([losing], T_NOW), theme="light")
    assert not any(t.legendgroup == "trend" and t.fill == "tozeroy" for t in lfig.data)


def test_above_zero_clips_below_zero_and_adds_the_crossing():
    t = [T_NOW, T_NOW + DAY, T_NOW + 2 * DAY, T_NOW + 3 * DAY]
    xs, ys = goal._above_zero(t, [0.0, 10.0, -10.0, 5.0])
    assert ys == [0.0, 10.0, 0.0, 0.0, 0.0, 5.0]
    assert xs == [t[0], t[1], T_NOW + 1.5 * DAY, t[2], T_NOW + (2 + 2 / 3) * DAY, t[3]]


def test_the_projection_reaches_the_leaps_expiry_only_when_switched_on():
    inputs = timed(t0_days=4, fills=[(1, -60.0, 8.0), (3, -100.0, 20.0)], calls=[CALL_C7])
    expiry = pd.Timestamp("2027-05-21 20:00", tz="UTC")
    assert goal.first_expiry([inputs]) == expiry and goal.first_expiry([timed()]) is None
    off = goal.cash_summary([inputs], T_NOW)
    on = goal.cash_summary([inputs], T_NOW, to_expiry=True)
    assert off["to_expiry"] is False and off["end"] == off["breakeven"]
    assert on["to_expiry"] is True and on["end"] == expiry
    assert (on["status"], on["breakeven"]) == (off["status"], off["breakeven"])
    df = goal.cash_timeline([inputs], T_NOW)
    fig = goal.cash_figure(df, on, theme="light")
    projected = next(t for t in fig.data if t.name.endswith("· คาด"))
    assert pd.Timestamp(projected.x[-1]) == expiry
    assert projected.y[-1] == pytest.approx(goal.trend_value(on, expiry)) == pytest.approx(5.0 * (4 + (expiry - T_NOW) / DAY))
    texts = [a.text for a in fig.layout.annotations]
    assert "LEAPS หมดอายุ 2027-05-21" in texts and "คืนทุน ev 2026-12-21" in texts
    shift = {a.text: a.yshift or 0 for a in fig.layout.annotations}
    assert shift["t0 · P₀"] == 0 and shift["ตอนนี้"] < 0
    assert shift["คืนทุน ev 2026-12-21"] == 0 == shift["LEAPS หมดอายุ 2027-05-21"]
    assert "LEAPS หมดอายุ 2027-05-21" not in [a.text for a in goal.cash_figure(df, off, theme="light").layout.annotations]
    assert "ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ 2027-05-21 20:00 UTC: เส้นเฉลี่ย = +" in goal.cash_equation_text([inputs], on)
    assert "ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ" not in goal.cash_equation_text([inputs], off)


def test_the_expiry_switch_extends_every_state_and_falls_back_without_an_expiry():
    losing = timed(fills=[(1, 0.0, -3.0)], calls=[CALL_C7])
    s = goal.cash_summary([losing], T_NOW, to_expiry=True)
    assert s["status"] == "never" and s["end"] == goal.first_expiry([losing]) and s["to_expiry"]
    covered = goal.cash_summary([timed(fills=[(1, 0.0, 250.0)], calls=[CALL_C7])], T_NOW, to_expiry=True)
    assert covered["status"] == "covered" and covered["end"] == goal.first_expiry([losing])
    no_date = timed(fills=[(1, 0.0, 8.0)], calls=[goal.LeapsCall(7.0, 100.0, 0.8, None, 4.9)])
    plain, switched = goal.cash_summary([no_date], T_NOW), goal.cash_summary([no_date], T_NOW, to_expiry=True)
    assert switched["end"] == plain["end"] and not switched["to_expiry"]
    assert "ไม่มีวันหมดอายุ LEAPS — ต่อเส้นเฉลี่ยแบบเดิม" in switched["notes"]
    expired = timed(fills=[(1, 0.0, 8.0)], calls=[goal.LeapsCall(7.0, 100.0, 0.8, date(2026, 11, 1), 4.9)])
    gone = goal.cash_summary([expired], T_NOW, to_expiry=True)
    assert not gone["to_expiry"] and any("LEAPS หมดอายุแล้ว (2026-11-01)" in n for n in gone["notes"])


def test_cash_equations_show_the_real_numbers():
    inputs = inputs_of(aaa_book())
    text = goal.cash_equation_text([inputs], goal.cash_summary([inputs], T_NOW))
    assert "ev = 100 · (4.9 − max(0, 10 − 7)) = +190.00" in text
    assert "t0 2026-11-10 15:00 UTC (fill แรก)" in text
    assert "Ē = +20.00 / 7.00 วัน = +2.86 USD/วัน" in text
    assert "cash_burn -150.00" in text
    assert "cash_burn_now(t) = min(0, Σ Aₙ(t))" in text
    assert any(line.strip().startswith("รวม") and "· cash_burn_now " in line for line in text.splitlines())


# ---------------------------------------------------------------- หน้าเว็บ (AppTest)

BBB_STOCK = dict(STOCK, symbol="BBB", position_id="P-9", quantity="50", last_price="20.00",
                 unrealized_profit_loss="-10.00")
BBB_STATE = {"symbol": "BBB", "updated_at": "2026-11-16T20:45:04Z", "p0": 25.0, "prev_holdings": 50.0,
             "leaps_shares": 0.0, "last_run_id": "run_fake_9",
             "execution_cashflow": {"actual_cumulative": -50.0, "excess": 5.0, "r_basis": -55.0,
                                    "last_action_price": 20.0}}
BBB_ROW = {positions.VALUE_COL: 990.0, positions.GAP_COL: -10.0}             # FIX_C 1000

PUT_SYM_STOCK = dict(STOCK, symbol="RRR", position_id="P-R1", quantity="20.00000",
                     last_price="13.00", unrealized_profit_loss="40.00")
PUT_SYM_CALL = dict(V3_CALL, symbol="RRR", position_id="P-R2", cost_price="4.90", last_price="7.00",
                    unrealized_profit_loss="210.00",
                    legs=[{**V3_CALL["legs"][0], "symbol": "RRR", "option_exercise_price": "7"}])
PUT_SYM_PUT = {"position_id": "P-R3", "currency": "USD", "quantity": "1", "symbol": "RRR",
               "option_strategy": "SINGLE", "instrument_type": "OPTION",
               "cost_price": "0.75", "last_price": "0.80", "unrealized_profit_loss": "5.00",
               "legs": [{"leg_id": "L-P1", "symbol": "RRR", "quantity": "1", "option_type": "PUT",
                         "option_expire_date": "2027-05-21", "option_exercise_price": "8",
                         "option_contract_multiplier": "100"}]}
PUT_SYM_STATE = {"symbol": "RRR", "updated_at": "2026-11-16T20:45:05Z", "p0": 11.0,
                 "prev_holdings": 20.0, "leaps_shares": 100.0, "last_run_id": "run_fake_r",
                 "execution_cashflow": {"actual_cumulative": -50.0, "excess": 40.0, "r_basis": -90.0,
                                        "last_action_price": 13.0,
                                        "finalized_runs": {"run_r1": {"seq": 1, "at": "2026-11-12T15:00:00Z",
                                                                      "actual_cumulative": -50.0, "excess": 40.0}}}}
PUT_SYM_ROW = {positions.VALUE_COL: 1520.0, positions.GAP_COL: 20.0}       # FIX_C 1500


def test_the_goal_tab_shows_weights_charts_and_new_equations(monkeypatch):
    app = goal_app(monkeypatch)
    app.run(timeout=30)
    assert not app.exception and not app.error, [e.value for e in app.error]
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    metrics = {m.label: m.value for m in tab.metric}
    expected_aaa = 1500.0 * math.log(9.0 / 10.0)
    assert metrics["ขาหุ้น (% FIX_C)"] == "36.0%" and metrics["ขา LEAPS (% FIX_C)"] == "48.0%"
    assert metrics["ครอบคลุม FIX_C"] == "84.0%" and metrics["ราคาตอนนี้"] == "9.00"
    assert metrics["Payoff ตอนนี้"] == f"{expected_aaa:+,.2f}" and metrics["ห่างจากเป้าตอนนี้"] == "+0.00"
    assert metrics["Eₙ สะสม (bot)"] == "+20.00" and metrics["Payoff + Eₙ ตอนนี้"] == f"{expected_aaa + 20.0:+,.2f}"
    assert all(s.key != "goal_range" for s in app.slider)
    assert any("stock_leg = fix_c · ln(x / p0) − L · (x − p0)" in c.value for c in tab.code)
    assert any("payoff    = fix_c · ln(x / p0) + Σ L · max(0, K − x)" in c.value for c in tab.code)
    picker = app.button_group(key="goal_symbol")
    assert picker.value == "AAA" and list(picker.options) == ["AAA"]
    assert [t.label for t in app.tabs][:5] == [
        "📊 Live Dashboard", "🎯 Payoff", "🎓 Rebalancing 101", "🌐 Web Apps", "⚡ Cheat Sheet"
    ]
    assert len(tab.get("plotly_chart")) == 3 and len(app.get("plotly_chart")) == 4


def test_the_goal_tab_has_a_portfolio_choice(monkeypatch):
    state, rows = dict(STATE, BBB_fake09=BBB_STATE), dict(ROWS, BBB_fake09=BBB_ROW)
    app = goal_app(monkeypatch, snap=snapshot(positions=snapshot()["positions"] + [BBB_STOCK]),
                   state=state, rows=rows)
    app.run(timeout=30)
    assert not app.exception and not app.error, [e.value for e in app.error]
    picker = app.button_group(key="goal_symbol")
    assert list(picker.options) == ["AAA", "BBB", goal.ALL] and picker.value == goal.ALL
    metrics = {m.label: m.value for m in next(t for t in app.tabs if t.label == "🎯 Payoff").metric}
    now = 100 * math.exp((1500 * math.log(0.9) + 1000 * math.log(0.8)) / 2500)
    assert metrics["ตอนนี้ (% ของ P₀)"] == f"{now:.1f}%" == "85.9%" and metrics["ครอบคลุม FIX_C"] == "90.4%"
    expected = 1500.0 * math.log(0.9) + 1000.0 * math.log(0.8)          # AAA (spot 9 > K 7) + BBB (no call)
    assert metrics["Payoff ตอนนี้"] == f"{expected:+,.2f}"
    assert metrics["ห่างจากเป้าตอนนี้"] == "+0.00"
    assert metrics["Eₙ สะสม (bot)"] == "+25.00" and metrics["Payoff + Eₙ ตอนนี้"] == f"{expected + 25.0:+,.2f}"
    assert any(c.value.startswith("รวมพอร์ต (2 ตัว)") for c in app.code)


def test_the_goal_tab_renders_long_put_symbol_and_switches_views(monkeypatch):
    quotes = {
        **OPTION_QUOTES,
        "RRR270521C00007000": {"imp_vol": "0.80", "delta": "0.90", "bid": "6.8", "ask": "7.2"},
        "RRR270521P00008000": {"imp_vol": "0.95", "delta": "-0.12", "bid": "0.70", "ask": "0.74"},
    }
    snap = snapshot(
        positions=[*POSITIONS, PUT_SYM_STOCK, PUT_SYM_CALL, PUT_SYM_PUT],
        options=quotes,
        quotes={**snapshot()["quotes"], "RRR": {"price": "13.00", "trade_status": "TRADING"}},
    )
    state = dict(STATE, RRR_fake01=PUT_SYM_STATE)
    rows = dict(ROWS, RRR_fake01=PUT_SYM_ROW)
    app = goal_app(monkeypatch, snap=snap, state=state, rows=rows, all_rows=ALL_ROWS)
    app.run(timeout=30)
    assert not app.exception and not app.error, [e.value for e in app.error]

    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    picker = app.button_group(key="goal_symbol")
    assert list(picker.options) == ["AAA", "RRR", goal.ALL] and picker.value == goal.ALL
    metrics = {m.label: m.value for m in tab.metric}
    expected_total = 1500.0 * math.log(9.0 / 10.0) + 1500.0 * math.log(13.0 / 11.0)
    assert metrics["ขา Put (% FIX_C)"] == "-5.2%"
    assert metrics["Payoff ตอนนี้"] == f"{expected_total:+,.2f}"
    assert metrics["ห่างจากเป้าตอนนี้"] == "+0.00"
    assert metrics["Eₙ สะสม (bot)"] == "+60.00"
    assert len(tab.get("plotly_chart")) == 3
    assert any("Σ [fix_c_i · ln(x_i / p0_i) + Σ L · max(0, K − x_i) + put_leg_i]" in c.value for c in tab.code)

    picker.set_value("RRR").run(timeout=30)
    assert not app.exception and not app.error
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    rrr_metrics = {m.label: m.value for m in tab.metric}
    assert rrr_metrics["ขา Put (% FIX_C)"] == "-10.4%"
    assert rrr_metrics["ขาหุ้น (% FIX_C)"] == "17.3%"
    assert rrr_metrics["ขา LEAPS (% FIX_C)"] == "78.0%"
    assert rrr_metrics["ครอบคลุม FIX_C"] == "84.9%"
    assert any("put_leg   = Σ put_shares" in c.value for c in tab.code)


def test_without_bot_state_the_goal_tab_explains_why(monkeypatch):
    app = goal_app(monkeypatch, firebase=False)
    app.run(timeout=30)
    assert not app.exception and not app.error
    assert any(i.value.startswith("ยังไม่มีตัวที่คำนวณได้") for i in app.info)
    assert any("AAA: ไม่มี chain ของ bot ใน Firebase PROD (ต้องใช้ FIX_C และ P₀)" in c.value for c in app.caption)


def test_the_goal_tab_draws_the_time_chart_from_the_first_row(monkeypatch):
    app = goal_app(monkeypatch, all_rows=ALL_ROWS)
    app.run(timeout=30)
    assert not app.exception
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    assert any(m.value == "**AAA · Eₙ เทียบต้นทุน option (ev) และ Cash Burn ตามเวลา**" for m in tab.markdown)
    text = next(c.value for c in tab.code if "กราฟเวลา" in c.value)
    assert "t0 2026-11-10 14:30 UTC (แถวแรก)" in text
    assert "ev = 100 · (4.9 − max(0, 10 − 7)) = +190.00" in text and "cash_burn -150.00" in text
    assert not any("t0 = เวลา fill แรก" in c.value for c in tab.caption)


def test_the_goal_tab_expiry_switch_starts_on_and_can_be_turned_off(monkeypatch):
    app = goal_app(monkeypatch, all_rows=ALL_ROWS)
    app.run(timeout=30)
    assert not app.exception and not app.error
    switch = app.toggle(key="goal_cash_to_expiry")
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    assert switch.value is True and not switch.disabled
    assert any("ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ 2027-05-21 20:00 UTC" in c.value for c in tab.code)
    switch.set_value(False).run(timeout=30)
    assert not app.exception and not app.error
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    assert app.toggle(key="goal_cash_to_expiry").value is False
    assert not any("ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ" in c.value for c in tab.code)


def test_without_a_leaps_expiry_the_switch_is_disabled_and_adds_no_note(monkeypatch):
    monkeypatch.setattr(goal, "first_expiry", lambda items: None)
    app = goal_app(monkeypatch, all_rows=ALL_ROWS)
    app.run(timeout=30)
    assert not app.exception and not app.error
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    switch = app.toggle(key="goal_cash_to_expiry")
    assert switch.disabled and switch.value is True
    assert not any("ไม่มีวันหมดอายุ LEAPS" in c.value for c in tab.caption)
    assert not any("ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ" in c.value for c in tab.code)
    assert any("กราฟเวลา" in c.value for c in tab.code)


def test_without_the_first_row_t0_falls_back_to_the_first_fill(monkeypatch):
    app = goal_app(monkeypatch)
    app.run(timeout=30)
    assert not app.exception and not app.error
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    assert any("AAA: อ่านเวลาแถวแรกของ chain ไม่ได้ — t0 = เวลา fill แรก" in c.value for c in tab.caption)
    assert "t0 2026-11-10 15:00 UTC (fill แรก)" in next(c.value for c in tab.code if "กราฟเวลา" in c.value)


def test_the_portfolio_time_chart_sums_every_symbol(monkeypatch):
    state, rows = dict(STATE, BBB_fake09=BBB_STATE), dict(ROWS, BBB_fake09=BBB_ROW)
    app = goal_app(monkeypatch, snap=snapshot(positions=snapshot()["positions"] + [BBB_STOCK]),
                   state=state, rows=rows)
    app.run(timeout=30)
    assert not app.exception and not app.error, [e.value for e in app.error]
    tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    assert any(m.value.startswith("**รวมพอร์ต · Eₙ เทียบต้นทุน option") for m in tab.markdown)
    assert any("BBB: ไม่มีเวลาเริ่ม chain (t0) และยังไม่มี fill" in c.value for c in tab.caption)
    assert len(tab.get("plotly_chart")) == 3 and len(app.get("plotly_chart")) == 4
