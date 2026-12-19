"""แท็บ 🎯 Payoff_v3 (Sandbox) — สูตร True Path, P_cap, beta, Untracked Wing, Carry Theta และ AppTest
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

import lego_goal_v3 as goal_v3
import lego_positions as positions
from test_positions import (ALL_ROWS, NOW, OPTION_QUOTES, POSITIONS, ROWS, STATE, STOCK, V3_CALL,
                            clear_streamlit_cache, goal_app, snapshot)  # noqa: F401


def leg(kind, qty, *, strike=None, delta=None, multiplier=1.0, cost=None, expiry=date(2027, 5, 21),
        iv=None, occ=None):
    return SimpleNamespace(kind=kind, qty=qty, strike=strike, delta=delta, multiplier=multiplier,
                           cost=cost, expiry=expiry if kind != "stock" else None, iv=iv, occ=occ)


def book(legs, *, spot=9.0, fix_c=1500.0, p0=9.0, excess=None, chain=True, usable=True, symbol="AAA",
         beta=0.0, wing_occs=(), p_acted=None):
    chain_obj = SimpleNamespace(fix_c=fix_c, p0=p0, excess=excess, beta=beta,
                                wing_occs=wing_occs, p_acted=p_acted) if chain else None
    return SimpleNamespace(symbol=symbol, spot=spot, legs=legs, chain=chain_obj,
                           usable_chain=chain_obj if usable else None)


def inputs_of(b) -> goal_v3.GoalInputs:
    out, issue = goal_v3.goal_inputs(b)
    assert issue is None
    return out


def visible(fig) -> dict[str, object]:
    return {t.name: t.visible for t in fig.data if t.showlegend is not False}


# ---------------------------------------------------------------- isolation และสูตร True Path

def test_v3_module_stays_isolated():
    tree = ast.parse(Path(goal_v3.__file__).read_text(encoding="utf-8"))
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"lego_positions", "lego_goal", "lego_goal_v2", "lego_payoff",
                           "streamlit", "lego_webull_read"}


def test_true_path_cancels_convexity_inside_core_band_and_fixes_both_directions():
    # ราคาลงเทียบเท่าเคส USAR (P0=8.84 -> spot=5.12, K_c=5, FIX_C=1500, L=100 -> P_cap=15):
    # อยู่ภายใน [5, 15] -> เส้นจริงต้องห่างเป้า 0.00 ส่วนเส้นเดิม (ล็อก 67% หุ้น) จะหลอกว่าแพ้เป้า
    usar_like = inputs_of(book(
        [leg("stock", 197.03), leg("call", 1, strike=5.0, delta=0.66, multiplier=100.0, cost=4.50)],
        spot=5.12, p0=8.84, fix_c=1500.0, excess=175.0,
    ))
    assert usar_like.p_cap == pytest.approx(15.0)
    at_spot = goal_v3.goal_at(usar_like)
    assert at_spot["true_gap"] == pytest.approx(0.0, abs=1e-9)
    assert at_spot["true_gap_e"] == pytest.approx(175.0, abs=1e-9)
    assert at_spot["gap"] < -100.0                          # ของเดิมหลอกว่าติดลบ > 100

    # ช่วง [K_c, P_cap] = [5, 15] ไม่มี Put/Wing → true_gap_e เท่ากับ Eₙ ทุกจุด
    df = goal_v3.goal_curves(usar_like, [5.0, 6.5, 8.84, 11.0, 14.9, 18.0, 22.0])
    in_band = df[df["price"] <= 15.0]
    assert np.allclose(in_band["true_gap"], 0.0, atol=1e-9)
    assert np.allclose(in_band["true_gap_e"], 175.0, atol=1e-9)

    # ทะลุเพดาน P_cap=15 (> 15) หุ้นจริงหมด → ขา LEAPS เพิ่มความชันเหนือ Goal จริง
    above_cap = df[df["price"] > 15.0]
    assert (above_cap["true_gap"] > 0.0).all()
    assert df["true_gap"].iloc[-1] > df["true_gap"].iloc[-2] > 0.0


def test_pure_stock_zero_core_call_matches_goal_exactly():
    pure = inputs_of(book([leg("stock", 1500 / 10.0)], spot=10.0, p0=10.0, fix_c=1500.0, excess=50.0))
    assert pure.core_leaps_shares == 0.0 and pure.p_cap is None and pure.p_cap_headroom is None
    df = goal_v3.goal_curves(pure, [5.0, 10.0, 15.0, 20.0])
    assert np.allclose(df["true_stock_leg"], df["goal"])
    assert np.allclose(df["true_gap"], 0.0)
    assert np.allclose(df["true_gap_e"], 50.0)


def test_rollover_beta_shifts_goal_and_preserves_true_path_identity():
    # หลัง Rollover 1500 -> 3000 ที่ pivot=12.67 (beta ≈ -193.27):
    beta = (1500.0 - 3000.0) * math.log(12.67 / 11.14)
    rolled = inputs_of(book(
        [leg("stock", 120.0), leg("call", 1, strike=7.0, delta=0.9, multiplier=100.0)],
        spot=12.67, p0=11.14, fix_c=3000.0, excess=120.0, beta=beta,
    ))
    assert rolled.p_cap == pytest.approx(30.0)
    df = goal_v3.goal_curves(rolled, [7.0, 11.14, 15.0, 25.0])
    expected_goal = beta + 3000.0 * np.log(df["price"] / 11.14)
    assert np.allclose(df["goal"], expected_goal)
    assert np.allclose(df["true_gap"], 0.0, atol=1e-9)
    assert np.allclose(df["true_gap_e"], 120.0, atol=1e-9)
    assert f"beta {beta:+,.2f}" in goal_v3.equation_text(rolled)
    assert "Σ beta_i" in goal_v3.portfolio_equation_text([rolled])


def test_wing_call_excluded_from_core_creates_uncapped_convexity_inside_band():
    # Core = 1xC7, Wing = 1xC13 (อยู่นอก Q_real) → P_cap ยังเป็น 1500/100 = 15 (ไม่หล่นเป็น 7.5)
    wing_occ = "AAA270521C00013000"
    with_wing = inputs_of(book(
        [leg("stock", 30.0),
         leg("call", 1, strike=7.0, delta=0.9, multiplier=100.0, cost=4.9, occ="AAA270521C00007000"),
         leg("call", 1, strike=13.0, delta=0.5, multiplier=100.0, cost=2.0, occ=wing_occ)],
        spot=12.0, p0=11.0, fix_c=1500.0, excess=100.0, wing_occs=(wing_occ,),
    ))
    assert with_wing.core_leaps_shares == pytest.approx(100.0)
    assert with_wing.wing_leaps_shares == pytest.approx(100.0)
    assert with_wing.p_cap == pytest.approx(15.0)
    df = goal_v3.goal_curves(with_wing, [11.0, 13.0, 15.0])
    # ที่ 15 (ยัง ≤ P_cap): Core C7 ถูกหุ้นหักล้างหมด แต่ Wing C13 เพิ่มมูลค่า (15-13)*100 = +200 จริง
    assert df["true_gap"].tolist() == pytest.approx([0.0, 0.0, 200.0], abs=1e-9)
    assert "Wing นอกบอท" in goal_v3.equation_text(with_wing)


def test_stale_iv_fallback_computes_theta_and_live_mtm():
    t0 = pd.Timestamp(NOW) - pd.Timedelta(days=10)
    fills = ((t0 + pd.Timedelta(days=5), 50.0, 121.0),)
    # C7 ไม่มี IV (mark ต่ำกว่าขอบ BS), P8 มี IV=0.994 → ต้อง fallback มาคำนวณ Theta และ Live MTM ได้
    rgti_like = goal_v3.GoalInputs(
        "RGTI", 1500.0, 11.14, 13.52, 18.49,
        calls=(goal_v3.LeapsCall(7.0, 100.0, None, date(2027, 5, 21), 4.90, iv=None),),
        excess=121.0, fills=fills, t0=t0, t0_source="row",
        puts=(goal_v3.LongPut(8.0, 100.0, -0.12, date(2027, 5, 21), 0.71, iv=0.994),),
    )
    theta, used_fb = goal_v3.option_theta_per_day(rgti_like, NOW)
    assert theta is not None and theta < 0 and used_fb is True

    df = goal_v3.goal_curves(rgti_like, [11.14, 13.52, 15.0], now=NOW)
    assert df["mtm_payoff_e"].notna().all()
    assert df["mtm_gap_e"].notna().all()

    s = goal_v3.cash_summary([rgti_like], NOW, to_expiry=True)
    assert s["ev_cost"] == pytest.approx(147.0)       # (4.9-4.14)*100 + 0.71*100 = 76+71 = 147
    assert s["theta_per_day"] == pytest.approx(theta) and s["theta_fallback"] is True
    assert s["net_carry_per_day"] == pytest.approx(s["per_day"] + theta)
    # ev=147 > excess=121 และ spot 13.52 ห่าง P_cap 15.00 แค่ +10.9% -> ต้องมีคำเตือนเพดาน
    assert any("P_cap 15.00" in n and "⚠" in n for n in s["notes"])


def test_symbol_and_portfolio_axes_and_figures_expose_p_cap_and_comparison():
    c1 = inputs_of(book(
        [leg("stock", 18.5), leg("call", 1, strike=7.0, delta=0.9, multiplier=100.0)],
        spot=13.5, p0=11.0, fix_c=1500.0, excess=120.0, symbol="RGTI",
    ))
    axis = goal_v3.symbol_axis(c1, range_hi=goal_v3.RANGE_HI_WIDE)
    assert axis.x_max == pytest.approx(22.0)
    assert any(m[1] == "P_cap 15.00" for m in axis.marks)

    grid = goal_v3.goal_grid(c1, range_hi=goal_v3.RANGE_HI_WIDE)
    assert 15.0 in set(grid.round(6).tolist())
    df = goal_v3.goal_curves(c1, grid)
    fig = goal_v3.goal_figure(df, axis, now=(c1.spot, goal_v3.goal_at(c1)), theme="light")
    assert visible(fig)[goal_v3.NAMES["true_payoff_e"]] is True
    assert visible(fig)[goal_v3.NAMES["payoff_e"]] is True
    assert visible(fig)[goal_v3.NAMES["goal"]] is True

    gfig = goal_v3.gap_figure(df, axis, theme="dark")
    assert visible(gfig)[goal_v3.NAMES["true_gap_e"]] is True
    assert visible(gfig)[goal_v3.NAMES["gap_e"]] is True


# ---------------------------------------------------------------- AppTest (แท็บ 🎯 Payoff_v3 Sandbox)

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
PUT_SYM_ROW = {positions.VALUE_COL: 1520.0, positions.GAP_COL: 20.0}


def test_payoff_v3_renders_sandbox_true_path_and_ceiling_alerts_without_touching_v1_v2(monkeypatch):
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

    v3_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v3")
    picker = app.button_group(key="goal_v3_symbol")
    assert list(picker.options) == ["AAA", "RRR", goal_v3.ALL] and picker.value == goal_v3.ALL
    assert len(v3_tab.get("plotly_chart")) == 3
    # RRR มี stock_weight = 20*13/1500 = 17.3% < 20% → ต้องเตือน P_cap 15.00 ในแท็บ v3
    assert any("RRR:" in w.value and "P_cap 15.00" in w.value for w in v3_tab.warning)

    # ทดสอบ wide axis toggle 200%
    app.toggle(key="goal_v3_wide").set_value(True).run(timeout=30)
    assert not app.exception and not app.error and app.toggle(key="goal_v3_wide").value is True

    # สลับเป็นรายตัว RRR
    app.button_group(key="goal_v3_symbol").set_value("RRR").run(timeout=30)
    assert not app.exception and not app.error
    v3_tab = next(t for t in app.tabs if t.label == "🎯 Payoff_v3")
    assert any("เพดาน P_cap" in c.value for c in v3_tab.code)
