"""แท็บ 🎯 Payoff_v5 — สำเนา UI/UX ของ Payoff_v2 + ชุดสูตร Payoff ใหม่ & ขาหุ้นใหม่ (lego_goal_v5) และ AppTest
· ตัวเลขทั้งหมดเป็นตัวอย่างสมมติ ไม่ใช่ข้อมูลบัญชี
"""
from __future__ import annotations

import ast
import math
from datetime import date
from pathlib import Path

import numpy as np
import pytest

import lego_goal_v2 as goal_v2
import lego_goal_v5 as goal_v5
import lego_positions as positions
from test_goal_v2 import (PUT_SYM_CALL, PUT_SYM_PUT, PUT_SYM_ROW, PUT_SYM_STATE, PUT_SYM_STOCK,
                          book, leg, visible)
from test_positions import (ALL_ROWS, NOW, OPTION_QUOTES, POSITIONS, ROWS, STATE,
                            clear_streamlit_cache, goal_app, snapshot)  # noqa: F401


def inputs_of(b) -> goal_v5.GoalInputs:
    out, issue = goal_v5.goal_inputs(b)
    assert issue is None
    return out


def aaa_book():
    chains, issues = positions.lego_chains(STATE, ROWS)
    books, _ = positions.build_books(snapshot(), chains, issues, NOW)
    return books[0]


# ---------------------------------------------------------------- isolation และสูตรใหม่

def test_the_module_stays_isolated():
    tree = ast.parse(Path(goal_v5.__file__).read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"lego_positions", "lego_goal", "lego_goal_v2", "lego_goal_v4", "lego_payoff",
                           "streamlit", "lego_webull_read"}


def test_new_payoff_and_stock_leg_formulas_single_call():
    # C = 1500, P0 = 10, L = 100 (1xC7), excess = 20
    item = inputs_of(book(
        [leg("stock", 60), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0)],
        spot=9.0, p0=10.0, fix_c=1500.0, excess=20.0,
    ))
    prices = [4.0, 7.0, 9.0, 10.0, 13.0]
    df = goal_v5.goal_curves(item, prices)
    for idx, x in enumerate(prices):
        goal = 1500.0 * math.log(x / 10.0)
        expected_stock = goal - 100.0 * (x - 10.0)
        expected_payoff = goal + 100.0 * max(0.0, 7.0 - x)
        expected_gap = 100.0 * max(0.0, 7.0 - x)
        assert df.loc[idx, "goal"] == pytest.approx(goal)
        assert df.loc[idx, "stock_leg"] == pytest.approx(expected_stock)
        assert df.loc[idx, "payoff"] == pytest.approx(expected_payoff)
        assert df.loc[idx, "payoff_e"] == pytest.approx(expected_payoff + 20.0)
        assert df.loc[idx, "gap"] == pytest.approx(expected_gap)
        assert df.loc[idx, "gap_e"] == pytest.approx(expected_gap + 20.0)

    # สำหรับ ITM LEAPS (P0 >= K): stock_leg + leaps_leg เท่ากับ Payoffใหม่ ทุกจุด
    assert np.allclose(df["payoff"], df["stock_leg"] + df["leaps_leg"])
    # เหนือ Strike (x >= 7): gap = 0 พอดี · ใต้ Strike (x = 4): เบาะ = 100*(7-4) = +300
    assert df.loc[0, "gap"] == pytest.approx(300.0)
    assert df.loc[1, "gap"] == pytest.approx(0.0)
    assert df.loc[2, "gap"] == pytest.approx(0.0)
    assert df.loc[3, "gap"] == pytest.approx(0.0)
    assert df.loc[4, "gap"] == pytest.approx(0.0)


def test_new_formulas_with_multiple_calls_and_no_calls():
    multi = inputs_of(book(
        [leg("stock", 20),
         leg("call", 1, strike=7.0, delta=0.85, multiplier=100.0),
         leg("call", 2, strike=8.0, delta=0.75, multiplier=100.0)],
        spot=9.0, p0=10.0, fix_c=3000.0,
    ))
    prices = [5.0, 7.5, 10.0, 14.0]
    df = goal_v5.goal_curves(multi, prices)
    for idx, x in enumerate(prices):
        goal = 3000.0 * math.log(x / 10.0)
        assert df.loc[idx, "stock_leg"] == pytest.approx(goal - 300.0 * (x - 10.0))
        expected_cushion = 100.0 * max(0.0, 7.0 - x) + 200.0 * max(0.0, 8.0 - x)
        assert df.loc[idx, "payoff"] == pytest.approx(goal + expected_cushion)
        assert df.loc[idx, "gap"] == pytest.approx(expected_cushion)
    assert np.allclose(df["payoff"], df["stock_leg"] + df["leaps_leg"])

    stock_only = inputs_of(book([leg("stock", 150)], spot=10.0, p0=10.0, fix_c=1500.0))
    df_only = goal_v5.goal_curves(stock_only, [5.0, 10.0, 15.0])
    assert np.allclose(df_only["stock_leg"], df_only["goal"])
    assert np.allclose(df_only["payoff"], df_only["goal"])
    assert np.allclose(df_only["gap"], 0.0)


def test_long_put_is_preserved_in_payoff_and_equations():
    with_put = inputs_of(book(
        [leg("stock", 20),
         leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0, expiry=date(2027, 5, 21))],
        spot=6.0, p0=10.0, fix_c=1500.0, excess=25.0,
    ))
    df = goal_v5.goal_curves(with_put, [6.0, 8.0, 10.0, 12.0])
    # x=6: goal = 1500*ln(0.6), cushion = 100*(7-6) = 100, put = 100*(8-6) = 200
    g6 = 1500.0 * math.log(0.6)
    assert df.loc[0, "stock_leg"] == pytest.approx(g6 - 100.0 * (6.0 - 10.0))
    assert df.loc[0, "put_leg"] == pytest.approx(200.0)
    assert df.loc[0, "payoff"] == pytest.approx(g6 + 100.0 + 200.0)
    assert np.allclose(df["payoff"], df["stock_leg"] + df["leaps_leg"] + df["put_leg"])

    eq = goal_v5.equation_text(with_put)
    assert "stock_leg = fix_c · ln(x / p0) − L · (x − p0) =" in eq
    assert "payoff    = fix_c · ln(x / p0) + Σ L · max(0, K − x) + put_leg =" in eq
    assert "put_leg   = Σ put_shares · [max(0, K − x) − max(0, K − p0)]" in eq

    peq = goal_v5.portfolio_equation_text([inputs_of(aaa_book()), with_put])
    assert "payoff_รวม(pct)   = Σ [fix_c_i · ln(x_i / p0_i) + Σ L · max(0, K − x_i) + put_leg_i]" in peq


def test_top_and_bottom_charts_center_p0_and_align_axes():
    assert goal_v5.GOAL_V5_SCHEMA >= 2
    assert goal_v5.RANGE_HI == 2.0
    assert goal_v2.RANGE_HI == 1.5                      # Payoff_v2 ยังไม่ถูกเปลี่ยน
    assert goal_v5.MIN_FRACTION == goal_v2.MIN_FRACTION
    assert goal_v5.Y_FIT_FROM == goal_v2.Y_FIT_FROM
    assert goal_v5.SHOWN == goal_v2.SHOWN
    assert goal_v5.GAP_SHOWN == goal_v2.GAP_SHOWN
    assert goal_v5.NAMES == goal_v2.NAMES
    assert goal_v5.SHORT == goal_v2.SHORT

    b = aaa_book()
    in_v2, _ = goal_v2.goal_inputs(b)
    in_v5, _ = goal_v5.goal_inputs(b)

    # โหมดรายตัว: แกน x = [0, 2 * P₀] -> P₀ อยู่กึ่งกลางพอดี และกราฟบน-ล่างมีสเกล/margin ตรงกัน
    sym_axis = goal_v5.symbol_axis(in_v5)
    sym_df = goal_v5.goal_curves(in_v5, goal_v5.goal_grid(in_v5))
    fig_v2 = goal_v2.goal_figure(goal_v2.goal_curves(in_v2, goal_v2.goal_grid(in_v2)),
                                 goal_v2.symbol_axis(in_v2), now=(in_v2.spot, goal_v2.goal_at(in_v2)), theme="light")
    top_sym = goal_v5.goal_figure(sym_df, sym_axis, now=(in_v5.spot, goal_v5.goal_at(in_v5)), theme="light")
    bot_sym = goal_v5.gap_figure(sym_df, sym_axis, theme="light")
    assert visible(top_sym) == visible(fig_v2)
    assert list(top_sym.layout.xaxis.range) == [0.0, 2.0 * in_v5.p0]
    assert list(bot_sym.layout.xaxis.range) == [0.0, 2.0 * in_v5.p0]
    assert sum(top_sym.layout.xaxis.range) / 2.0 == pytest.approx(in_v5.p0)
    assert sum(bot_sym.layout.xaxis.range) / 2.0 == pytest.approx(in_v5.p0)
    assert top_sym.layout.xaxis.automargin is False and bot_sym.layout.xaxis.automargin is False
    assert top_sym.layout.yaxis.automargin is False and bot_sym.layout.yaxis.automargin is False
    for side in ("l", "r", "b", "autoexpand"):
        assert getattr(top_sym.layout.margin, side) == getattr(bot_sym.layout.margin, side)
    assert top_sym.layout.margin.autoexpand is False

    # โหมดรวมพอร์ต: แกน x = [0%, 200%] -> P₀ (100%) อยู่กึ่งกลางพอดี และกราฟบน-ล่างตรงกัน
    other = inputs_of(book([leg("stock", 50), leg("call", 1, strike=8.0, delta=0.8, multiplier=100.0)],
                           spot=11.0, p0=10.0, fix_c=1500.0, excess=15.0, symbol="BBB"))
    port_items = [in_v5, other]
    port_axis = goal_v5.portfolio_axis(port_items)
    port_df = goal_v5.portfolio_curves(port_items, goal_v5.pct_grid(port_items))
    top_port = goal_v5.goal_figure(port_df, port_axis,
                                   now=(goal_v5.portfolio_pct_now(port_items), goal_v5.summary(port_items)),
                                   theme="dark")
    bot_port = goal_v5.gap_figure(port_df, port_axis, theme="dark")
    assert list(top_port.layout.xaxis.range) == [0.0, 200.0]
    assert list(bot_port.layout.xaxis.range) == [0.0, 200.0]
    assert sum(top_port.layout.xaxis.range) / 2.0 == pytest.approx(100.0)
    assert sum(bot_port.layout.xaxis.range) / 2.0 == pytest.approx(100.0)
    for side in ("l", "r", "b", "autoexpand"):
        assert getattr(top_port.layout.margin, side) == getattr(bot_port.layout.margin, side)
    assert top_port.layout.margin.autoexpand is False


# ---------------------------------------------------------------- หน้าเว็บ (AppTest)

def test_payoff_v5_tab_uses_new_formulas_while_payoff_v2_stays_unchanged(monkeypatch):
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

    v2_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v2")
    v5_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v5")
    assert len(v5_tab.get("plotly_chart")) == 3

    picker = app.button_group(key="goal_v5_symbol")
    assert list(picker.options) == ["AAA", "RRR", goal_v5.ALL] and picker.value == goal_v5.ALL

    # AAA (spot=9 > K=7, P0=10, C=1500) และ RRR (spot=13 > K=7, K_put=8, P0=11, C=1500)
    # ทั้งคู่ spot > K -> Payoff ใหม่ = goal พอดี -> ห่างจากเป้าตอนนี้ = +0.00!
    v5_metrics = {m.label: m.value for m in v5_tab.metric}
    expected_total_payoff = 1500.0 * math.log(9.0 / 10.0) + 1500.0 * math.log(13.0 / 11.0)
    assert v5_metrics["Payoff ตอนนี้"] == f"{expected_total_payoff:+,.2f}"
    assert v5_metrics["ห่างจากเป้าตอนนี้"] == "+0.00"
    assert v5_metrics["Eₙ สะสม (bot)"] == "+60.00"
    assert v5_metrics["Payoff + Eₙ ตอนนี้"] == f"{expected_total_payoff + 60.0:+,.2f}"
    assert v5_metrics["ขา Put (% FIX_C)"] == "-5.2%"
    assert any("Σ [fix_c_i · ln(x_i / p0_i) + Σ L · max(0, K − x_i) + put_leg_i]" in c.value
               for c in v5_tab.code)

    # Payoff_v2 ยังใช้สูตรเดิมไม่ถูกกระทบ
    v2_metrics = {m.label: m.value for m in v2_tab.metric}
    assert v2_metrics["ห่างจากเป้าตอนนี้"] != "+0.00"

    # สลับไปดู AAA เดี่ยวใน 🎯 Payoff_v5
    picker.set_value("AAA").run(timeout=30)
    assert not app.exception and not app.error
    v5_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v5")
    aaa_metrics = {m.label: m.value for m in v5_tab.metric}
    expected_aaa = 1500.0 * math.log(9.0 / 10.0)
    assert aaa_metrics["Payoff ตอนนี้"] == f"{expected_aaa:+,.2f}"
    assert aaa_metrics["ห่างจากเป้าตอนนี้"] == "+0.00"
    assert aaa_metrics["Payoff + Eₙ ตอนนี้"] == f"{expected_aaa + 20.0:+,.2f}"
    assert any("stock_leg = fix_c · ln(x / p0) − L · (x − p0)" in c.value for c in v5_tab.code)
    assert any("payoff    = fix_c · ln(x / p0) + Σ L · max(0, K − x)" in c.value for c in v5_tab.code)


def test_payoff_v5_expiry_toggle_works_independently(monkeypatch):
    app = goal_app(monkeypatch, all_rows=ALL_ROWS)
    app.run(timeout=30)
    assert not app.exception and not app.error
    v5_switch = app.toggle(key="goal_v5_cash_to_expiry")
    assert v5_switch.value is True and not v5_switch.disabled
    v5_switch.set_value(False).run(timeout=30)
    assert not app.exception and not app.error
    v5_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v5")
    v2_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v2")
    assert app.toggle(key="goal_v5_cash_to_expiry").value is False
    assert app.toggle(key="goal_v2_cash_to_expiry").value is True
    assert not any("ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ" in c.value for c in v5_tab.code)
    assert any("ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ" in c.value for c in v2_tab.code)
