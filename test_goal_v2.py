"""แท็บ 🎯 Payoff_v2 — สูตร (lego_goal_v2) และหน้าเว็บ (AppTest) รวมการรองรับขา long put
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

import lego_goal_v2 as goal_v2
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


SIXTY_FORTY = book([leg("stock", 600 / 9), leg("call", 1, strike=6.0, delta=1.0, multiplier=100.0)])


def inputs_of(b) -> goal_v2.GoalInputs:
    out, issue = goal_v2.goal_inputs(b)
    assert issue is None
    return out


def aaa_book():
    chains, issues = positions.lego_chains(STATE, ROWS)
    books, _ = positions.build_books(snapshot(), chains, issues, NOW)
    return books[0]


def visible(fig) -> dict[str, object]:
    return {t.name: t.visible for t in fig.data if t.showlegend is not False}


# ---------------------------------------------------------------- สูตร (baseline + long put)

def test_the_module_stays_isolated():
    tree = ast.parse(Path(goal_v2.__file__).read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"lego_positions", "lego_goal", "lego_payoff", "streamlit", "lego_webull_read"}


def test_long_put_leg_payoff_is_zero_at_p0_and_supports_otm_and_itm_puts():
    # OTM put at P₀ (P₀ = 11 > K = 8): 0 for x >= 8, positive (8 - x)*100 for x < 8
    otm = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.12, multiplier=100.0)],
        spot=13.0, p0=11.0, fix_c=1500.0, excess=100.0,
    ))
    assert otm.option_text() == "1×C7 + 1×P8"
    assert otm.put_shares == pytest.approx(100.0) and otm.leaps_shares == pytest.approx(100.0)
    df = goal_v2.goal_curves(otm, [4.0, 8.0, 11.0, 13.0])
    assert df["put_leg"].tolist() == [400.0, 0.0, 0.0, 0.0]
    assert np.allclose(df["payoff"], df["stock_leg"] + df["leaps_leg"] + df["put_leg"])
    assert np.allclose(df["payoff_e"], df["payoff"] + 100.0)

    # ITM put at P₀ (P₀ = 10 < K = 12): intrinsic at P₀ = 200 -> 0 at P₀, +200 at x=8, -200 at x>=12
    itm = inputs_of(book([leg("stock", 50), leg("put", 1, strike=12.0, delta=-0.6, multiplier=100.0)],
                         spot=10.0, p0=10.0, fix_c=1500.0))
    df_itm = goal_v2.goal_curves(itm, [8.0, 10.0, 12.0, 15.0])
    assert df_itm["put_leg"].tolist() == [200.0, 0.0, -200.0, -200.0]


def test_long_put_weights_and_partial_missing_delta_fail_closed():
    # Put has negative delta; coverage = stock + call + put (net delta)
    full = inputs_of(book(
        [leg("stock", 60), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=10.0, p0=10.0, fix_c=1500.0,
    ))
    assert full.stock_weight == pytest.approx(600 / 1500)
    assert full.leaps_weight == pytest.approx(800 / 1500)
    assert full.put_weight == pytest.approx(-200 / 1500)
    assert full.coverage == pytest.approx(1200 / 1500)

    # Call delta missing (e.g. option snapshot unavailable & mark < intrinsic):
    # put_weight is STILL computed, coverage stays None
    no_call_delta = inputs_of(book(
        [leg("stock", 20.0), leg("call", 1, strike=7.0, delta=None, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.15, multiplier=100.0)],
        spot=13.0, p0=11.0, fix_c=1500.0,
    ))
    assert no_call_delta.leaps_weight is None and no_call_delta.coverage is None
    assert no_call_delta.put_weight == pytest.approx(-0.15 * 100 * 13.0 / 1500)

    # Put delta missing: put_weight None and coverage None, payoff still finite
    no_put_delta = inputs_of(book(
        [leg("stock", 60), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=None, multiplier=100.0)],
        spot=10.0, p0=10.0, fix_c=1500.0,
    ))
    assert no_put_delta.leaps_weight == pytest.approx(800 / 1500)
    assert no_put_delta.put_weight is None and no_put_delta.coverage is None
    assert np.isfinite(goal_v2.goal_curves(no_put_delta, [6.0, 10.0])["payoff"]).all()


@pytest.mark.parametrize("b, words", [
    (book([leg("stock", 60)], chain=False), "ไม่มี chain ของ bot"),
    (book([leg("stock", 60)], usable=False), "Webull กับ bot ไม่ตรงกัน"),
    (book([leg("stock", 60)], p0=None), "ไม่มี FIX_C หรือ P₀"),
    (book([leg("stock", 60)], fix_c=0.0), "ไม่มี FIX_C หรือ P₀"),
    (book([leg("stock", 60)], spot=None), "ไม่มีราคาหุ้น"),
    (book([leg("stock", -5)]), "หุ้น short"),
    (book([leg("call", -1, strike=7.0, delta=0.8, multiplier=100.0)]), "ไม่ใช่ long call/put"),
    (book([leg("put", -1, strike=8.0, delta=-0.3, multiplier=100.0)]), "ไม่ใช่ long call/put"),
])
def test_inputs_fail_closed_with_a_reason(b, words):
    inputs, issue = goal_v2.goal_inputs(b)
    assert inputs is None and words in issue and issue.startswith("AAA: ")


def test_symbol_axis_and_grid_include_put_strikes_and_collapse_collisions():
    both = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=13.0, p0=11.0,
    ))
    grid = goal_v2.goal_grid(both)
    assert {7.0, 8.0, 11.0, 13.0} <= set(grid.round(9).tolist())
    axis = goal_v2.symbol_axis(both)
    assert [m[1] for m in axis.marks] == ["K 7 (C)", "K 8 (P)", "P₀ 11", "ตอนนี้ 13"]

    same_strike = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=8.0, delta=0.7, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.3, multiplier=100.0)],
        spot=9.0, p0=10.0,
    ))
    assert [m[1] for m in goal_v2.symbol_axis(same_strike).marks] == ["K 8 (C+P)", "P₀ 10", "ตอนนี้ 9"]

    no_put = inputs_of(aaa_book())
    assert [m[1] for m in goal_v2.symbol_axis(no_put).marks] == ["K 7", "P₀ 10", "ตอนนี้ 9"]


def test_goal_figure_shows_put_leg_legendonly_only_when_puts_exist():
    no_put = inputs_of(aaa_book())
    fig_plain = goal_v2.goal_figure(goal_v2.goal_curves(no_put, goal_v2.goal_grid(no_put)),
                                    goal_v2.symbol_axis(no_put),
                                    now=(no_put.spot, goal_v2.goal_at(no_put)), theme="light")
    assert goal_v2.NAMES["put_leg"] not in visible(fig_plain)
    assert goal_v2.goal_at(no_put)["put_leg"] is None

    with_put = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=11.0, p0=11.0, excess=25.0,
    ))
    fig_put = goal_v2.goal_figure(goal_v2.goal_curves(with_put, goal_v2.goal_grid(with_put)),
                                  goal_v2.symbol_axis(with_put),
                                  now=(with_put.spot, goal_v2.goal_at(with_put)), theme="dark")
    assert visible(fig_put) == {
        goal_v2.NAMES["goal"]: True,
        goal_v2.NAMES["stock_leg"]: "legendonly",
        goal_v2.NAMES["leaps_leg"]: "legendonly",
        goal_v2.NAMES["put_leg"]: "legendonly",
        goal_v2.NAMES["payoff"]: "legendonly",
        goal_v2.NAMES["payoff_e"]: True,
    }


def test_portfolio_combines_put_and_no_put_symbols_without_nan_contamination():
    no_put = inputs_of(aaa_book())
    with_put = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0)],
        spot=10.0, p0=10.0, fix_c=1500.0, excess=30.0, symbol="BBB",
    ))
    df = goal_v2.portfolio_curves([no_put, with_put], [50.0, 100.0, 150.0])
    # At 50%: BBB put K=8, P0=10 -> x=5 -> (8-5)*100 = +300; AAA has no put -> 0
    assert df["put_leg"].tolist() == [300.0, 0.0, 0.0]
    assert df["payoff_e"].notna().all()

    tot = goal_v2.summary([no_put, with_put])
    assert tot["put_leg"] == pytest.approx(0.0)
    assert tot["put_weight"] == pytest.approx(-200.0 / 3000.0)
    assert tot["coverage"] == pytest.approx((540 + 200 + 720 + 800 - 200) / 3000.0)

    table = goal_v2.overview_table([no_put, with_put])
    assert "ขา Put %" in table.columns
    assert table["LEAPS"].tolist() == ["1×C7", "1×C7 + 1×P8"]
    assert table["ขา Put %"].tolist() == pytest.approx([0.0, -200.0 / 1500.0 * 100])

    # Portfolio without any puts: no ขา Put % column and put_leg stays NaN
    plain_table = goal_v2.overview_table([no_put])
    assert "ขา Put %" not in plain_table.columns
    assert goal_v2.portfolio_curves([no_put], [80.0, 120.0])["put_leg"].isna().all()


def test_equations_include_put_details_when_puts_present():
    with_put = inputs_of(book(
        [leg("stock", 20), leg("call", 1, strike=7.0, delta=0.8, multiplier=100.0),
         leg("put", 1, strike=8.0, delta=-0.2, multiplier=100.0, expiry=date(2027, 5, 21))],
        spot=6.0, p0=10.0, fix_c=1500.0, excess=25.0,
    ))
    eq = goal_v2.equation_text(with_put)
    for expected in (
        "Put        = 100 หุ้น (Put K 8 · หมด 2027-05-21 · delta -0.2000)",
        "put_weight   = Σ delta · put_shares · spot / fix_c = (-0.2000 · 100) · 6 / 1,500 = -0.080",
        "coverage     = stock_weight + leaps_weight + put_weight",
        "put_leg   = Σ put_shares · [max(0, K − x) − max(0, K − p0)] = 100 · [2 − 0] = +200.00",
        "payoff    = stock_leg + leaps_leg + put_leg =",
    ):
        assert expected in eq

    peq = goal_v2.portfolio_equation_text([inputs_of(aaa_book()), with_put])
    assert "payoff_รวม(pct)   = Σ [stock_leg_i + leaps_leg_i + put_leg_i](x_i)" in peq


# ---------------------------------------------------------------- กราฟเวลา + ev ของ Put

T_NOW = pd.Timestamp(NOW)
DAY = pd.Timedelta(days=1)


def test_option_ev_expiry_and_cash_equations_include_long_put():
    t0 = T_NOW - 4 * DAY
    fills = ((t0 + DAY, -60.0, 10.0), (t0 + 3 * DAY, -80.0, 20.0))
    call = goal_v2.LeapsCall(7.0, 100.0, 0.8, date(2027, 5, 21), 4.90)   # P0=11 -> ev = 100*(4.9-4) = 90
    put = goal_v2.LongPut(8.0, 100.0, -0.15, date(2027, 3, 19), 0.75)    # P0=11 -> ev = 100*(0.75-0) = 75
    both = goal_v2.GoalInputs("AAA", 1500.0, 11.0, 13.0, 20.0, (call,), 20.0, fills, t0, "row", (put,))
    assert both.option_ev == pytest.approx(165.0)
    # first_expiry picks earlier put expiry (2027-03-19 EDT -> 20:00 UTC)
    assert goal_v2.first_expiry([both]) == pd.Timestamp("2027-03-19 20:00", tz="UTC")

    s = goal_v2.cash_summary([both], T_NOW, to_expiry=True)
    assert s["ev_cost"] == pytest.approx(165.0)
    assert s["to_expiry"] is True and s["expiry"] == pd.Timestamp("2027-03-19 20:00", tz="UTC")
    text = goal_v2.cash_equation_text([both], s)
    assert "ev = 100 · (4.9 − max(0, 11 − 7)) + 100 · (0.75 − max(0, 8 − 11)) = +165.00" in text

    # Put-only item without cost fails closed on option_ev
    put_no_cost = goal_v2.GoalInputs("AAA", 1500.0, 11.0, 13.0, 20.0, (), 20.0, fills, t0, "row",
                                     (goal_v2.LongPut(8.0, 100.0, -0.15, date(2027, 3, 19), None),))
    assert put_no_cost.option_ev is None
    assert goal_v2.cash_summary([put_no_cost], T_NOW)["ev_cost"] is None


# ---------------------------------------------------------------- หน้าเว็บ (AppTest)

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
PUT_SYM_ROW = {positions.VALUE_COL: 1520.0, positions.GAP_COL: 20.0}        # FIX_C = 1500


def test_payoff_v2_renders_long_put_symbol_while_old_payoff_keeps_rejecting_it(monkeypatch):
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

    # Old 🎯 Payoff tab stays untouched: rejects RRR because of long put, shows only AAA
    old_tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    assert list(app.button_group(key="goal_symbol").options) == ["AAA"]
    assert any("RRR: มี option ที่ไม่ใช่ long call" in c.value for c in old_tab.caption)

    # New 🎯 Payoff_v2 tab supports RRR and defaults to portfolio view
    v2_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v2")
    picker = app.button_group(key="goal_v2_symbol")
    assert list(picker.options) == ["AAA", "RRR", goal_v2.ALL] and picker.value == goal_v2.ALL
    metrics = {m.label: m.value for m in v2_tab.metric}
    assert "ขา Put (% FIX_C)" in metrics
    assert metrics["ขา Put (% FIX_C)"] == "-5.2%"              # -0.12 * 100 * 13 / 3000 = -5.2%
    assert metrics["Eₙ สะสม (bot)"] == "+60.00"                # AAA 20 + RRR 40
    assert len(v2_tab.get("plotly_chart")) == 3
    assert any("payoff_รวม(pct)   = Σ [stock_leg_i + leaps_leg_i + put_leg_i](x_i)" in c.value
               for c in v2_tab.code)

    # Switch to RRR single-symbol view inside 🎯 Payoff_v2
    picker.set_value("RRR").run(timeout=30)
    assert not app.exception and not app.error
    v2_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v2")
    metrics = {m.label: m.value for m in v2_tab.metric}
    assert metrics["ขา Put (% FIX_C)"] == "-10.4%"             # -0.12 * 100 * 13 / 1500
    assert metrics["ขาหุ้น (% FIX_C)"] == "17.3%"              # 20 * 13 / 1500
    assert metrics["ขา LEAPS (% FIX_C)"] == "78.0%"            # 0.9 * 100 * 13 / 1500
    assert metrics["ครอบคลุม FIX_C"] == "84.9%"                # 17.33 + 78.00 - 10.40
    assert any("put_leg   = Σ put_shares" in c.value for c in v2_tab.code)


def test_payoff_v2_expiry_toggle_works_independently(monkeypatch):
    app = goal_app(monkeypatch, all_rows=ALL_ROWS)
    app.run(timeout=30)
    assert not app.exception and not app.error
    v2_switch = app.toggle(key="goal_v2_cash_to_expiry")
    assert v2_switch.value is True and not v2_switch.disabled
    v2_switch.set_value(False).run(timeout=30)
    assert not app.exception and not app.error
    v2_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v2")
    old_tab = next(t for t in app.tabs if t.label == "🎯 Payoff")
    assert app.toggle(key="goal_v2_cash_to_expiry").value is False
    assert app.toggle(key="goal_cash_to_expiry").value is True
    assert not any("ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ" in c.value for c in v2_tab.code)
    assert any("ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ" in c.value for c in old_tab.code)
