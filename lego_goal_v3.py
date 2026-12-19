"""แท็บ 🎯 Payoff_v3 (Sandbox) — True Rebalancing Path, เพดาน P_cap, Rollover beta และ Carry Theta

โมดูลนี้แยกจากแท็บอื่น (isolation): ไม่ import lego_positions / lego_goal / lego_goal_v2 / streamlit ·
รับ "book" ต่อ symbol แบบ duck typing (symbol, spot, legs, usable_chain, chain) ·
วาดกราฟเองด้วย token สีของ lego_charts

จุดประสงค์หลัก (แก้รอยรั่ว #1 — ภาพลวงตาของ Convexity):
  1) คงกติกา "ยังไม่คิด premium" บนกราฟ Payoff ด้านบนเหมือน Payoff_v2 แต่เพิ่มเส้นทางเดินจริงของบอท:
       Q_real(u) = max(0, fix_c / u − core_leaps_shares)
       true_stock_leg(x) = beta + fix_c · ln(b / a) − core_leaps_shares · (b − a)
       เมื่อ a = min(p0, p_cap), b = min(x, p_cap), p_cap = fix_c / core_leaps_shares (∞ เมื่อไม่มี core call)
     → ในช่วง [K_c, P_cap] เส้น true_gap_e จะแบนสนิทเท่ากับ Eₙ เพื่อเทียบให้เห็นภาพลวงตาจากขาหุ้นคงที่
  2) แยก core_leaps (บอทใช้หัก Q_real) ออกจาก wing_calls (ไม่ถูกบอทขายหุ้นมาหักล้าง)
  3) รองรับ Rollover beta ในสมการ goal = beta + fix_c · ln(x / p0)
  4) เชื่อมคำเตือนเพดาน P_cap เข้ากับกราฟเวลา (cash_summary) และวัด Option Theta เทียบ Eₙ/วัน
  5) เพิ่มเส้น Live BS MTM + Eₙ (หัก cost จริง) แบบ legendonly พร้อม fallback IV จากขาอื่นเมื่อ mark ค้าง
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Iterable, Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from lego_charts import FONT_FAMILY, LINE, REFERENCE_DASH, theme_tokens

GOAL_V3_SCHEMA = 1                  # 1 = Payoff_v3 Sandbox (True Path + P_cap + beta + wing + Carry)
RISK_FREE = 0.04                    # r สำหรับ Live BS MTM / Theta เสริม (ไม่ import lego_positions)
YEAR_SECONDS = 365.0 * 86400.0
EXPIRY_HOUR_NY = 16
PRICE, PCT = "price", "pct"
ALL = "รวมพอร์ต"

LINE_KEYS = (
    "goal",
    "true_stock_leg",
    "stock_leg",
    "leaps_leg",
    "put_leg",
    "true_payoff",
    "payoff",
    "true_payoff_e",
    "payoff_e",
    "mtm_payoff_e",
)
VALUE_KEYS = (*LINE_KEYS, "true_gap", "gap", "true_gap_e", "gap_e", "mtm_gap_e")
NAMES = {
    "goal": "เป้า (FIX_C · ln)",
    "true_stock_leg": "ขาหุ้น (เส้นทางบอทจริง)",
    "stock_leg": "ขาหุ้น (เดิม · คงที่)",
    "leaps_leg": "ขา LEAPS",
    "put_leg": "ขา Put",
    "true_payoff": "Payoff (เส้นทางบอทจริง)",
    "payoff": "Payoff (เดิม · หุ้นคงที่)",
    "true_payoff_e": "Payoff + Eₙ (เส้นทางบอทจริง)",
    "payoff_e": "Payoff + Eₙ (เดิม · หุ้นคงที่)",
    "mtm_payoff_e": "Live BS MTM + Eₙ (หัก cost จริง)",
    "true_gap": "ห่างจากเป้า (เส้นทางบอทจริง)",
    "gap": "ห่างจากเป้า (เดิม · หุ้นคงที่)",
    "true_gap_e": "ห่างจากเป้า + Eₙ (เส้นทางบอทจริง)",
    "gap_e": "ห่างจากเป้า + Eₙ (เดิม · หุ้นคงที่)",
    "mtm_gap_e": "ห่างจากเป้า BS MTM + Eₙ (หัก cost)",
}
CHIP = {
    "true_payoff": "Payoff จริง",
    "true_payoff_e": "Payoff+Eₙ จริง",
    "payoff": "Payoff เดิม",
    "payoff_e": "Payoff+Eₙ เดิม",
}
SHORT = {
    "goal": "เป้า",
    "true_stock_leg": "หุ้น(จริง)",
    "stock_leg": "หุ้น(เดิม)",
    "leaps_leg": "LEAPS",
    "put_leg": "Put",
    "true_payoff": "Payoff(จริง)",
    "payoff": "Payoff(เดิม)",
    "true_payoff_e": "จริง+Eₙ",
    "payoff_e": "เดิม+Eₙ",
    "mtm_payoff_e": "MTM+Eₙ",
}
SHOWN = ("goal", "true_payoff_e", "payoff_e")
GAP_SHOWN = ("true_gap_e", "gap_e")

RANGE_HI = 1.5                      # มุมมองปกติ: 0 ถึง 1.5 × P₀
RANGE_HI_WIDE = 2.0                 # มุมมองขยาย: 0 ถึง 2.0 × P₀ (เห็นโซนทะลุ P_cap ชัดขึ้น)
MIN_FRACTION = 0.01
Y_FIT_FROM = 0.25
GRID_POINTS = 301
BAND_ALPHA = 0.12
STATUS = {"good": "#0ca30c", "critical": "#d03b3b", "warning": "#d97706"}
ZONE_ALPHA = 0.045
LOW_STOCK_WEIGHT = 0.20             # เตือนเมื่อหุ้นจริง < 20% FIX_C
NEAR_CAP_HEADROOM = 0.15            # เตือนเมื่อราคาห่างเพดาน P_cap < 15%
CHART_CONFIG = {"displaylogo": False, "scrollZoom": False, "doubleClick": "reset",
                "modeBarButtonsToRemove": ["lasso2d", "select2d"],
                "toImageButtonOptions": {"format": "png", "scale": 2, "filename": "goal_v3"}}


@dataclass(frozen=True)
class LeapsCall:
    strike: float
    leaps_shares: float             # 100 × จำนวนสัญญา (multiplier × qty)
    delta: float | None
    expiry: date | None = None
    cost: float | None = None
    iv: float | None = None
    is_wing: bool = False           # True = อยู่นอกสมการ Q_real ของบอท (uncapped wing)


@dataclass(frozen=True)
class LongPut:
    strike: float
    put_shares: float
    delta: float | None
    expiry: date | None = None
    cost: float | None = None
    iv: float | None = None


@dataclass(frozen=True)
class GoalInputs:
    symbol: str
    fix_c: float
    p0: float
    spot: float
    shares: float
    calls: tuple[LeapsCall, ...] = ()
    excess: float | None = None
    fills: tuple[tuple[pd.Timestamp, float, float], ...] = ()
    t0: pd.Timestamp | None = None
    t0_source: str | None = None
    puts: tuple[LongPut, ...] = ()
    beta: float = 0.0               # rollover offset: R = beta + fix_c * ln(x / p0)
    p_acted: float | None = None

    @property
    def stock_value(self) -> float:
        return self.shares * self.spot

    @property
    def stock_weight(self) -> float:
        return self.stock_value / self.fix_c

    @property
    def leaps_exposure(self) -> float | None:
        if any(c.delta is None for c in self.calls):
            return None
        return sum(c.delta * c.leaps_shares for c in self.calls) * self.spot

    @property
    def leaps_weight(self) -> float | None:
        exposure = self.leaps_exposure
        return None if exposure is None else exposure / self.fix_c

    @property
    def put_shares(self) -> float:
        return float(sum(p.put_shares for p in self.puts))

    @property
    def put_exposure(self) -> float | None:
        if any(p.delta is None for p in self.puts):
            return None
        return sum(p.delta * p.put_shares for p in self.puts) * self.spot

    @property
    def put_weight(self) -> float | None:
        exposure = self.put_exposure
        return None if exposure is None else exposure / self.fix_c

    @property
    def coverage(self) -> float | None:
        leaps, puts = self.leaps_weight, self.put_weight
        return None if (leaps is None or puts is None) else self.stock_weight + leaps + puts

    @property
    def leaps_shares(self) -> float:
        return float(sum(c.leaps_shares for c in self.calls))

    @property
    def core_leaps_shares(self) -> float:
        """จำนวนหุ้น LEAPS ที่บอทใช้หักลบใน Q_real (ไม่รวม uncapped wing)"""
        return float(sum(c.leaps_shares for c in self.calls if not c.is_wing))

    @property
    def wing_leaps_shares(self) -> float:
        return float(sum(c.leaps_shares for c in self.calls if c.is_wing))

    @property
    def p_cap(self) -> float | None:
        """ราคาเพดานที่ Q_real = 0 = fix_c / core_leaps_shares (ไม่มี core call → None)"""
        core = self.core_leaps_shares
        return None if core <= 0 else self.fix_c / core

    @property
    def p_cap_headroom(self) -> float | None:
        """ระยะห่างเทียบราคาตอนนี้ (เช่น +0.109 = เหลือ +10.9% ก่อนชนเพดาน P_cap)"""
        cap = self.p_cap
        return None if (cap is None or self.spot <= 0) else (cap / self.spot - 1.0)

    @property
    def cap_pct_p0(self) -> float | None:
        cap = self.p_cap
        return None if cap is None else cap / self.p0 * 100.0

    @property
    def q_ideal_now(self) -> float:
        """จำนวนหุ้นจริงตามสูตรต่อเนื่อง ณ ราคาตอนนี้ = max(0, fix_c/spot - core_leaps_shares)"""
        return max(0.0, self.fix_c / self.spot - self.core_leaps_shares)

    @property
    def needed_leaps_shares(self) -> float:
        return (self.fix_c - self.stock_value) / self.p0

    @property
    def pct_now(self) -> float:
        return self.spot / self.p0 * 100.0

    @property
    def option_ev(self) -> float | None:
        if any(c.cost is None for c in self.calls) or any(p.cost is None for p in self.puts):
            return None
        call_ev = sum(c.leaps_shares * (c.cost - max(0.0, self.p0 - c.strike)) for c in self.calls)
        put_ev = sum(p.put_shares * (p.cost - max(0.0, p.strike - self.p0)) for p in self.puts)
        return float(call_ev + put_ev)

    def option_text(self) -> str:
        parts = [f"{c.leaps_shares / 100:g}×C{c.strike:g}" + (" (Wing)" if c.is_wing else "")
                 for c in self.calls]
        parts += [f"{p.put_shares / 100:g}×P{p.strike:g}" for p in self.puts]
        return " + ".join(parts) or "—"


def _finite(value) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _positive(value) -> float | None:
    out = _finite(value)
    return out if out is not None and out > 0 else None


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(S: float, K: float, T: float, r: float, sigma: float | None, kind: str) -> float:
    """Black-Scholes (European, no dividends) · T ≤ 0 หรือ σ ≤ 0 → intrinsic"""
    intrinsic = max(0.0, S - K) if kind == "call" else max(0.0, K - S)
    if T <= 0 or not sigma or sigma <= 0 or S <= 0 or K <= 0:
        return intrinsic
    root = sigma * math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sigma * sigma) * T) / root
    d2 = d1 - root
    discount = K * math.exp(-r * T)
    if kind == "call":
        return S * _norm_cdf(d1) - discount * _norm_cdf(d2)
    return discount * _norm_cdf(-d2) - S * _norm_cdf(-d1)


def _years_to_expiry(expiry: date | None, now) -> float | None:
    if expiry is None or now is None:
        return None
    end = _expiry_close(expiry)
    cur = _utc(now)
    return max(0.0, (end - cur).total_seconds() / YEAR_SECONDS)


def _resolve_option_ivs(inputs: GoalInputs) -> tuple[list[float | None], list[float | None], bool]:
    """คืน (call_ivs, put_ivs, used_fallback) · ขาที่ไม่มี IV ใช้ IV จาก option ขาอื่นในหุ้นเดียวกันเป็นค่าประมาณ"""
    sibling = next((iv for iv in (*(_positive(c.iv) for c in inputs.calls),
                                   *(_positive(p.iv) for p in inputs.puts)) if iv is not None), None)
    call_ivs: list[float | None] = []
    put_ivs: list[float | None] = []
    fallback = False
    for c in inputs.calls:
        iv = _positive(c.iv)
        if iv is None and sibling is not None:
            iv, fallback = sibling, True
        call_ivs.append(iv)
    for p in inputs.puts:
        iv = _positive(p.iv)
        if iv is None and sibling is not None:
            iv, fallback = sibling, True
        put_ivs.append(iv)
    return call_ivs, put_ivs, fallback


def option_theta_per_day(inputs: GoalInputs, now) -> tuple[float | None, bool]:
    """Option Theta รวม (USD/วัน, ติดลบเมื่อถือ long) · ไม่มี option → (0.0, False) · ขาด expiry/IV → (None, False)"""
    if not inputs.calls and not inputs.puts:
        return 0.0, False
    if now is None:
        return None, False
    call_ivs, put_ivs, fallback = _resolve_option_ivs(inputs)
    total = 0.0
    step = 1.0 / 365.0
    for c, iv in zip(inputs.calls, call_ivs):
        T = _years_to_expiry(c.expiry, now)
        if T is None or iv is None:
            return None, False
        if T <= 0:
            continue
        p0 = bs_price(inputs.spot, c.strike, T, RISK_FREE, iv, "call")
        p1 = bs_price(inputs.spot, c.strike, max(0.0, T - step), RISK_FREE, iv, "call")
        total += c.leaps_shares * (p1 - p0)
    for p, iv in zip(inputs.puts, put_ivs):
        T = _years_to_expiry(p.expiry, now)
        if T is None or iv is None:
            return None, False
        if T <= 0:
            continue
        p0 = bs_price(inputs.spot, p.strike, T, RISK_FREE, iv, "put")
        p1 = bs_price(inputs.spot, p.strike, max(0.0, T - step), RISK_FREE, iv, "put")
        total += p.put_shares * (p1 - p0)
    return float(total), fallback


def goal_inputs(book) -> tuple[GoalInputs | None, str | None]:
    """ค่าของ symbol จาก book · ขาดอะไร → (None, เหตุผล) ไม่เดาค่า (fail closed)"""
    symbol = book.symbol
    chain = getattr(book, "usable_chain", None)
    if chain is None:
        why = ("ไม่มี chain ของ bot ใน Firebase PROD" if getattr(book, "chain", None) is None
               else "จำนวนหุ้นหรือ LEAPS ใน Webull กับ bot ไม่ตรงกัน")
        return None, f"{symbol}: {why} (ต้องใช้ FIX_C และ P₀) — ไม่แสดงในแท็บนี้"
    fix_c, p0, spot = _positive(chain.fix_c), _positive(chain.p0), _positive(book.spot)
    if fix_c is None or p0 is None:
        return None, f"{symbol}: state ของ bot ไม่มี FIX_C หรือ P₀ — ไม่แสดงในแท็บนี้"
    if spot is None:
        return None, f"{symbol}: ไม่มีราคาหุ้นตอนนี้ — ไม่แสดงในแท็บนี้"
    wings = {str(w).upper().replace(" ", "") for w in (getattr(chain, "wing_occs", ()) or ())}
    shares, calls, puts = 0.0, [], []
    for leg in book.legs:
        if leg.kind == "stock":
            if leg.qty < 0:
                return None, f"{symbol}: มีหุ้น short — แท็บนี้รองรับเฉพาะฝั่ง buy"
            shares += float(leg.qty)
        elif leg.kind == "call" and leg.qty > 0 and _positive(leg.strike) is not None:
            occ = str(getattr(leg, "occ", None) or "").upper().replace(" ", "")
            calls.append(LeapsCall(
                float(leg.strike), float(leg.qty) * float(leg.multiplier),
                None if leg.delta is None else float(leg.delta), leg.expiry,
                _positive(getattr(leg, "cost", None)), _positive(getattr(leg, "iv", None)),
                is_wing=bool(occ and occ in wings)))
        elif leg.kind == "put" and leg.qty > 0 and _positive(leg.strike) is not None:
            puts.append(LongPut(
                float(leg.strike), float(leg.qty) * float(leg.multiplier),
                None if leg.delta is None else float(leg.delta), leg.expiry,
                _positive(getattr(leg, "cost", None)), _positive(getattr(leg, "iv", None))))
        else:
            return None, f"{symbol}: มี option ที่ไม่ใช่ long call/put (ขาย) — แท็บนี้รองรับเฉพาะฝั่ง buy"
    excess = _finite(getattr(chain, "excess", None))
    fills = tuple((pd.Timestamp(f.at), float(f.actual), float(f.excess))
                  for f in getattr(chain, "fills", ()) or ())
    t0 = getattr(chain, "t0", None)
    beta = _finite(getattr(chain, "beta", 0.0)) or 0.0
    p_acted = _positive(getattr(chain, "p_acted", None))
    return GoalInputs(
        symbol, fix_c, p0, spot, shares, tuple(calls), excess, fills,
        None if t0 is None else pd.Timestamp(t0), getattr(chain, "t0_source", None),
        tuple(puts), beta, p_acted), None


def collect(books: Sequence) -> tuple[list[GoalInputs], list[str]]:
    items, issues = [], []
    for book in books:
        inputs, issue = goal_inputs(book)
        if inputs is None:
            issues.append(issue)
        else:
            items.append(inputs)
    return items, issues


# ---------------------------------------------------------------- เส้น Payoff

def goal_grid(inputs: GoalInputs, n: int = GRID_POINTS, *, range_hi: float = RANGE_HI) -> np.ndarray:
    """ราคา 1% ถึง range_hi × P₀ + จุดสำคัญ (spot, p0, strike, P_cap)"""
    lo, hi = inputs.p0 * MIN_FRACTION, inputs.p0 * range_hi
    extra = [inputs.spot, inputs.p0, *(c.strike for c in inputs.calls), *(p.strike for p in inputs.puts)]
    if inputs.p_cap is not None:
        extra.append(inputs.p_cap)
    return np.unique(np.concatenate([np.linspace(lo, hi, n), [x for x in extra if lo <= x <= hi]]))


def portfolio_pct_now(items: Sequence[GoalInputs]) -> float:
    total = sum(i.fix_c for i in items)
    return 100.0 * math.exp(sum(i.fix_c * math.log(i.pct_now / 100.0) for i in items) / total)


def pct_grid(items: Sequence[GoalInputs] = (), n: int = GRID_POINTS, *, range_hi: float = RANGE_HI) -> np.ndarray:
    """% ของ P₀ จาก 1 ถึง range_hi*100 + % ตอนนี้ของแต่ละตัว/พอร์ต + % จุด P_cap ของแต่ละตัว"""
    lo, hi = MIN_FRACTION * 100.0, range_hi * 100.0
    caps = [i.cap_pct_p0 for i in items if i.cap_pct_p0 is not None]
    extra = [100.0, *(i.pct_now for i in items), *caps, *([portfolio_pct_now(items)] if items else [])]
    return np.unique(np.concatenate([np.linspace(lo, hi, n), [x for x in extra if lo <= x <= hi]]))


def _mtm_option_pnl(inputs: GoalInputs, x: np.ndarray, now) -> np.ndarray:
    """มูลค่าเพิ่มเทียบ cost ของ option ทุกขา ณ วันนี้ (ใช้ BS + sibling IV fallback) · ขาดข้อมูล → NaN"""
    if not inputs.calls and not inputs.puts:
        return np.zeros_like(x)
    if now is None or inputs.option_ev is None:
        return np.full_like(x, np.nan)
    call_ivs, put_ivs, _ = _resolve_option_ivs(inputs)
    out = np.zeros_like(x)
    for c, iv in zip(inputs.calls, call_ivs):
        T = _years_to_expiry(c.expiry, now)
        if T is None or iv is None or c.cost is None:
            return np.full_like(x, np.nan)
        vals = np.array([bs_price(float(s), c.strike, T, RISK_FREE, iv, "call") - c.cost for s in x], dtype=float)
        out = out + c.leaps_shares * vals
    for p, iv in zip(inputs.puts, put_ivs):
        T = _years_to_expiry(p.expiry, now)
        if T is None or iv is None or p.cost is None:
            return np.full_like(x, np.nan)
        vals = np.array([bs_price(float(s), p.strike, T, RISK_FREE, iv, "put") - p.cost for s in x], dtype=float)
        out = out + p.put_shares * vals
    return out


def goal_curves(inputs: GoalInputs, prices: Iterable[float], *, now=None) -> pd.DataFrame:
    x = np.asarray(list(prices), dtype=float)
    log = np.log(x / inputs.p0)
    goal = inputs.beta + inputs.fix_c * log
    stock_leg = inputs.stock_value * log
    cap = inputs.p_cap if inputs.p_cap is not None else math.inf
    a = min(inputs.p0, cap)
    b = np.minimum(x, cap)
    true_stock_leg = inputs.beta + inputs.fix_c * np.log(b / a) - inputs.core_leaps_shares * (b - a)

    leaps_leg = np.zeros_like(x)
    for c in inputs.calls:
        leaps_leg = leaps_leg + c.leaps_shares * (np.maximum(0.0, x - c.strike) - max(0.0, inputs.p0 - c.strike))
    put_raw = np.zeros_like(x)
    for p in inputs.puts:
        put_raw = put_raw + p.put_shares * (np.maximum(0.0, p.strike - x) - max(0.0, p.strike - inputs.p0))
    put_leg = put_raw if inputs.puts else np.full_like(x, np.nan)

    payoff = stock_leg + leaps_leg + put_raw
    true_payoff = true_stock_leg + leaps_leg + put_raw
    e = np.nan if inputs.excess is None else inputs.excess
    payoff_e = payoff + e
    true_payoff_e = true_payoff + e

    mtm_opt = _mtm_option_pnl(inputs, x, now)
    mtm_payoff_e = true_stock_leg + mtm_opt + e

    return pd.DataFrame({
        PRICE: x,
        "goal": goal,
        "true_stock_leg": true_stock_leg,
        "stock_leg": stock_leg,
        "leaps_leg": leaps_leg,
        "put_leg": put_leg,
        "true_payoff": true_payoff,
        "payoff": payoff,
        "true_payoff_e": true_payoff_e,
        "payoff_e": payoff_e,
        "mtm_payoff_e": mtm_payoff_e,
        "true_gap": true_payoff - goal,
        "gap": payoff - goal,
        "true_gap_e": true_payoff_e - goal,
        "gap_e": payoff_e - goal,
        "mtm_gap_e": mtm_payoff_e - goal,
    })


def portfolio_curves(items: Sequence[GoalInputs], pcts: Iterable[float], *, now=None) -> pd.DataFrame:
    pct = np.asarray(list(pcts), dtype=float)
    cols = list(VALUE_KEYS)
    put_idx = cols.index("put_leg")
    has_puts = any(i.puts for i in items)
    total = np.zeros((len(pct), len(cols)))
    for inputs in items:
        part = goal_curves(inputs, inputs.p0 * pct / 100.0, now=now)[cols].to_numpy(dtype=float)
        if has_puts and not inputs.puts:
            part[:, put_idx] = 0.0
        total = total + part
    if not has_puts:
        total[:, put_idx] = np.nan
    out = pd.DataFrame(total, columns=cols)
    out.insert(0, PCT, pct)
    return out


def goal_at(inputs: GoalInputs, price: float | None = None, *, now=None) -> dict[str, float | None]:
    row = goal_curves(inputs, [inputs.spot if price is None else price], now=now).iloc[0]
    return {key: _finite(row[key]) for key in VALUE_KEYS}


def ceiling_warnings(items: Sequence[GoalInputs]) -> list[str]:
    """คำเตือนเพดาน P_cap / หุ้นจริงใกล้หมด (<20% FIX_C หรือห่างเพดาน <15%)"""
    out: list[str] = []
    for i in items:
        cap = i.p_cap
        hr = i.p_cap_headroom
        low_stock = i.stock_weight < LOW_STOCK_WEIGHT
        near_cap = hr is not None and hr < NEAR_CAP_HEADROOM
        if not (low_stock or near_cap):
            continue
        if cap is None:
            continue
        dist = "เลยเพดานแล้ว" if hr <= 0 else f"เหลืออีก +{hr * 100:.1f}%"
        lag = i.shares - i.q_ideal_now
        lag_txt = "" if abs(lag) < 0.05 else f" · สูตรต่อเนื่อง {i.q_ideal_now:,.2f} · หน่วง DIFF {lag:+,.2f} หุ้น"
        out.append(
            f"{i.symbol}: หุ้นจริงเหลือ {i.stock_weight:.1%} ({i.shares:,.2f} หุ้น{lag_txt}) · "
            f"ราคา {i.spot:,.2f} {dist} ก่อนชนเพดาน P_cap {cap:,.2f} USD "
            "(ชนเพดานแล้วบอทจะติด PASS_SELL_EXCEEDS_REAL / หยุดขายและหยุดสร้าง Eₙ)"
        )
    return out


def summary(items: Sequence[GoalInputs], *, now=None) -> dict[str, float | None]:
    fix_c = sum(i.fix_c for i in items)
    exposures = [i.leaps_exposure for i in items]
    leaps = None if any(e is None for e in exposures) else sum(exposures) / fix_c
    has_puts = any(i.puts for i in items)
    put_exposures = [i.put_exposure for i in items]
    put_w = (None if any(e is None for e in put_exposures) else sum(put_exposures) / fix_c) if has_puts else 0.0
    stock = sum(i.stock_value for i in items) / fix_c
    out: dict[str, float | None] = {
        "fix_c": fix_c,
        "stock_weight": stock,
        "leaps_weight": leaps,
        "put_weight": put_w,
        "coverage": None if (leaps is None or put_w is None) else stock + leaps + put_w,
    }
    excess = [i.excess for i in items]
    out["excess"] = None if any(e is None for e in excess) else float(sum(excess))
    nows = [goal_at(i, now=now) for i in items]
    for key in VALUE_KEYS:
        if key == "put_leg":
            out["put_leg"] = float(sum((n["put_leg"] or 0.0) for n in nows)) if has_puts else None
            continue
        values = [n[key] for n in nows]
        out[key] = None if any(v is None for v in values) else float(sum(values))
    return out


def overview_table(items: Sequence[GoalInputs]) -> pd.DataFrame:
    has_puts = any(i.puts for i in items)
    rows = []
    for inputs in items:
        now = goal_at(inputs)
        leaps, put_w, cover = inputs.leaps_weight, inputs.put_weight, inputs.coverage
        row = {
            "ตัว": inputs.symbol, "หุ้นจริง": inputs.shares, "หุ้นสูตรตอนนี้": inputs.q_ideal_now,
            "LEAPS": inputs.option_text(),
            "ราคาตอนนี้": inputs.spot, "P₀": inputs.p0, "P_cap": inputs.p_cap,
            "ห่างเพดาน %": None if inputs.p_cap_headroom is None else inputs.p_cap_headroom * 100.0,
            "ตอนนี้ % ของ P₀": inputs.pct_now, "FIX_C": inputs.fix_c,
            "ขาหุ้น %": inputs.stock_weight * 100,
            "ขา LEAPS %": None if leaps is None else leaps * 100,
        }
        if has_puts:
            row["ขา Put %"] = None if put_w is None else put_w * 100
        row.update({
            "ครอบคลุม %": None if cover is None else cover * 100,
            "Payoff (จริง)": now["true_payoff"],
            "Payoff (เดิม)": now["payoff"],
            "เป้าตอนนี้": now["goal"],
            "ห่างเป้า (จริง)": now["true_gap"],
            "ห่างเป้า (เดิม)": now["gap"],
            "Eₙ (bot)": inputs.excess,
            "Payoff+Eₙ (จริง)": now["true_payoff_e"],
            "ห่าง+Eₙ (จริง)": now["true_gap_e"],
        })
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- สมการ (ข้อความ)

def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:+,.2f}"


def equation_text(inputs: GoalInputs, price: float | None = None, *, now=None) -> str:
    x = inputs.spot if price is None else float(price)
    v = goal_at(inputs, x, now=now)
    log = math.log(x / inputs.p0)
    calls = "\n".join(
        f"  LEAPS      = {c.leaps_shares:g} หุ้น (Call K {c.strike:g}"
        f"{' · Wing นอกบอท' if c.is_wing else ' · Core ในบอท'}"
        f"{'' if c.expiry is None else f' · หมด {c.expiry.isoformat()}'}"
        f" · delta {'—' if c.delta is None else f'{c.delta:.4f}'})"
        for c in inputs.calls)
    puts = "\n".join(
        f"  Put        = {p.put_shares:g} หุ้น (Put K {p.strike:g}"
        f"{'' if p.expiry is None else f' · หมด {p.expiry.isoformat()}'}"
        f" · delta {'—' if p.delta is None else f'{p.delta:.4f}'})"
        for p in inputs.puts)
    leaps_terms = " + ".join(
        f"{c.leaps_shares:g} · [{max(0.0, x - c.strike):,.4g} − {max(0.0, inputs.p0 - c.strike):,.4g}]"
        for c in inputs.calls) or "0"
    put_terms = " + ".join(
        f"{p.put_shares:g} · [{max(0.0, p.strike - x):,.4g} − {max(0.0, p.strike - inputs.p0):,.4g}]"
        for p in inputs.puts) or "0"
    cap_txt = "∞ (ไม่มี Core LEAPS)" if inputs.p_cap is None else f"{inputs.p_cap:,.2f} USD ({inputs.cap_pct_p0:.1f}% P₀)"
    beta_prefix = "" if abs(inputs.beta) < 1e-9 else f"beta {inputs.beta:+,.2f} + "
    goal_line = (f"  goal           = {beta_prefix}{inputs.fix_c:,.0f} · ln({x:,.4g} / {inputs.p0:,.4g}) "
                 f"= {v['goal']:+,.2f}")
    theta, th_est = option_theta_per_day(inputs, now)
    theta_line = ("" if theta is None else
                  f"\n  theta/day      = {theta:+,.2f} USD/วัน" + (" (est. IV)" if th_est else ""))
    lines = [
        f"{inputs.symbol} (Sandbox · True Path vs เดิม · ที่ x = {x:,.4g}, P₀ = {inputs.p0:,.4g}, FIX_C = {inputs.fix_c:,.0f})",
        f"  หุ้นจริง       = {inputs.shares:,.4g} หุ้น (สูตรต่อเนื่องตอนนี้ {inputs.q_ideal_now:,.2f} หุ้น · ต่างจากสูตร {inputs.shares - inputs.q_ideal_now:+,.2f})",
        f"  เพดาน P_cap    = fix_c / core_leaps_shares = {cap_txt}",
        *([] if not calls else [calls]),
        *([] if not puts else [puts]),
        "",
        goal_line,
        f"  true_stock_leg = {beta_prefix}fix_c·ln(min(x,cap)/min(p0,cap)) − core_L·(min(x,cap)−min(p0,cap)) = {v['true_stock_leg']:+,.2f}",
        f"  stock_leg_เดิม = {inputs.stock_value:,.2f} · ln({x:,.4g} / {inputs.p0:,.4g}) = {v['stock_leg']:+,.2f}",
        f"  leaps_leg      = {leaps_terms} = {v['leaps_leg']:+,.2f}",
        *([] if not inputs.puts else [f"  put_leg        = {put_terms} = {v['put_leg']:+,.2f}"]),
        f"  true_payoff    = {v['true_payoff']:+,.2f} · true_gap = {v['true_gap']:+,.2f}   (เดิม: payoff {v['payoff']:+,.2f} · gap {v['gap']:+,.2f})",
        f"  Eₙ (bot)       = {_fmt(inputs.excess)} → true_payoff_e = {_fmt(v['true_payoff_e'])} · true_gap_e = {_fmt(v['true_gap_e'])}",
    ]
    if v.get("mtm_payoff_e") is not None:
        lines.append(f"  BS MTM + Eₙ    = {v['mtm_payoff_e']:+,.2f} · gap_mtm = {_fmt(v['mtm_gap_e'])} (หัก cost จริง)")
    if theta_line:
        lines.append(theta_line.lstrip("\n"))
    return "\n".join(lines)


def portfolio_equation_text(items: Sequence[GoalInputs], *, now=None) -> str:
    total = summary(items, now=now)
    width = max(len(i.symbol) for i in items)
    rows = []
    for i in items:
        v = goal_at(i, now=now)
        cap_s = "∞" if i.p_cap is None else f"{i.p_cap:,.2f}({i.cap_pct_p0:.0f}%)"
        rows.append(
            f"  {i.symbol:<{width}}  x {i.spot:,.4g} ({i.pct_now:.1f}%) · P_cap {cap_s} · "
            f"true_gap {v['true_gap']:+,.2f} vs เดิม {v['gap']:+,.2f} · "
            f"Eₙ {_fmt(i.excess)} · true_gap_e {_fmt(v['true_gap_e'])}"
        )
    has_beta = any(abs(i.beta) >= 1e-9 for i in items)
    sum_beta = sum(i.beta for i in items)
    beta_note = " + Σ beta_i" if has_beta else ""
    beta_rhs = f"{sum_beta:+,.2f} + " if has_beta else ""
    return "\n".join([
        f"รวมพอร์ต ({len(items)} ตัว · Sandbox True Path vs เดิม)",
        f"  goal_รวม(pct)      = Σ fix_c_i · ln(pct / 100){beta_note} = {beta_rhs}{total['fix_c']:,.0f} · ln(pct / 100)",
        "  true_payoff_รวม    = Σ [true_stock_leg_i + leaps_leg_i + put_leg_i](x_i)",
        "  payoff_เดิม_รวม    = Σ [stock_leg_i + leaps_leg_i + put_leg_i](x_i)",
        f"  true_payoff_e_รวม  = true_payoff_รวม + Σ excess_i = true_payoff_รวม {_fmt(total['excess'])}",
        "",
        *rows,
        f"  {'รวม':<{width}}  true_payoff {total['true_payoff']:+,.2f} vs เดิม {total['payoff']:+,.2f} · "
        f"goal {total['goal']:+,.2f} · true_gap {total['true_gap']:+,.2f} vs เดิม {total['gap']:+,.2f} · "
        f"true_gap_e {_fmt(total['true_gap_e'])} vs เดิม {_fmt(total['gap_e'])}",
    ])


# ---------------------------------------------------------------- กราฟ (Plotly)

@dataclass(frozen=True)
class Axis:
    col: str
    title: str
    hover: str
    x_max: float
    y_fit_from: float
    marks: tuple[tuple[float, str, str, bool], ...] = ()
    suffix: str = ""


def symbol_axis(inputs: GoalInputs, *, range_hi: float = RANGE_HI) -> Axis:
    kinds: dict[float, list[str]] = {}
    for c in inputs.calls:
        tags = kinds.setdefault(c.strike, [])
        tag = "Wing" if c.is_wing else ("C" if inputs.puts else "")
        if tag and tag not in tags:
            tags.append(tag)
    for p in inputs.puts:
        tags = kinds.setdefault(p.strike, [])
        if "P" not in tags:
            tags.append("P")
    marks: list[tuple[float, str, str, bool]] = []
    for strike, tags in kinds.items():
        label = f"K {strike:g}" if not tags else f"K {strike:g} ({'+'.join(tags)})"
        marks.append((strike, label, "dot", False))
    if inputs.p_cap is not None:
        marks.append((inputs.p_cap, f"P_cap {inputs.p_cap:,.2f}", "dashdot", True))
    marks.append((inputs.p0, f"P₀ {inputs.p0:,.4g}", "dash", False))
    marks.append((inputs.spot, f"ตอนนี้ {inputs.spot:,.4g}", "solid", True))
    return Axis(PRICE, "ราคาหุ้น x (USD)", "ราคา <b>%{x:,.2f}</b> USD", inputs.p0 * range_hi,
                inputs.p0 * Y_FIT_FROM, tuple(marks))


def portfolio_axis(items: Sequence[GoalInputs], *, range_hi: float = RANGE_HI) -> Axis:
    now = portfolio_pct_now(items)
    marks: list[tuple[float, str, str, bool]] = [
        (100.0, "P₀ (100%)", "dash", False),
        (now, f"ตอนนี้ {now:.1f}%", "solid", True),
    ]
    for i in items:
        if i.cap_pct_p0 is not None:
            marks.append((i.cap_pct_p0, f"P_cap {i.symbol} {i.cap_pct_p0:.0f}%", "dashdot", False))
    return Axis(PCT, "% ของ P₀ (สมมติทุกตัวขยับ % ของ P₀ เท่ากัน)", "<b>%{x:.1f}%</b> ของ P₀ ทุกตัว",
                range_hi * 100.0, Y_FIT_FROM * 100.0, tuple(marks), "%")


def _rgba(hex_color: str, alpha: float) -> str:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _y_range(x: np.ndarray, series: Sequence[np.ndarray], x_from: float) -> list[float]:
    mask = x >= x_from
    values = [0.0]
    for y in series:
        arr = np.asarray(y, dtype=float)[mask]
        values += arr[np.isfinite(arr)].tolist()
    lo, hi = min(values), max(values)
    pad = (hi - lo) * 0.08 or 1.0
    return [lo - pad, hi + pad]


def _spread(values: Sequence[float], gap: float) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    placed, previous = [0.0] * len(values), None
    for i in order:
        y = float(values[i])
        if previous is not None and y < previous + gap:
            y = previous + gap
        placed[i] = previous = y
    if order:
        shift = (placed[order[-1]] - float(values[order[-1]])) / 2
        placed = [y - shift for y in placed]
    return placed


def _layout(tok: dict, axis: Axis, *, height: int, title: str | None, subtitle: str | None, y_title: str,
            y_range: list[float]) -> dict:
    text = dict(color=tok["text_secondary"], family=FONT_FAMILY, size=12)
    layout = dict(
        height=height, margin=dict(l=8, r=108, t=118 if title else 72, b=8),
        paper_bgcolor=tok["surface"], plot_bgcolor=tok["surface"],
        font=dict(family=FONT_FAMILY, size=13, color=tok["text_secondary"]),
        hovermode="x unified", hoverdistance=-1,
        hoverlabel=dict(bgcolor=tok["tooltip"], bordercolor=tok["grid"], namelength=-1, align="left",
                        font=dict(family=FONT_FAMILY, size=13, color=tok["text_primary"])),
        legend=dict(orientation="h", x=0, xanchor="left", y=1.02, yanchor="bottom", traceorder="normal",
                    itemclick="toggle", itemdoubleclick="toggleothers", bgcolor="rgba(0,0,0,0)",
                    font=dict(family=FONT_FAMILY, size=13, color=tok["text_primary"])),
        xaxis=dict(title=dict(text=axis.title, font=text), tickfont=text, automargin=True,
                   range=[0.0, axis.x_max], ticksuffix=axis.suffix, showgrid=False, zeroline=False,
                   showline=True, linecolor=tok["axis"], ticks="outside", tickcolor=tok["axis"], ticklen=4,
                   hoverformat=",.2f", showspikes=True, spikemode="across", spikesnap="cursor",
                   spikethickness=1, spikedash="solid", spikecolor=tok["axis"],
                   unifiedhovertitle=dict(text=axis.hover)),
        yaxis=dict(title=dict(text=y_title, font=text), tickfont=text, automargin=True, range=y_range,
                   tickformat=",.0f", hoverformat=",.2f", showgrid=True, gridcolor=tok["grid"],
                   zeroline=True, zerolinecolor=tok["zero"], zerolinewidth=1, showline=False, ticks=""),
    )
    if title:
        layout["title"] = dict(
            text=f"<b>{title}</b>", x=0, xanchor="left", xref="paper", y=0.985, yanchor="top",
            yref="container", font=dict(family=FONT_FAMILY, size=17, color=tok["text_primary"]),
            subtitle=dict(text=subtitle or "", font=dict(family=FONT_FAMILY, size=12, color=tok["text_secondary"])))
    return layout


def _marks(fig: go.Figure, tok: dict, axis: Axis) -> None:
    label_font = dict(family=FONT_FAMILY, size=11, color=tok["text_secondary"])
    rows: list[list[tuple[float, float]]] = []
    width = axis.x_max or 1.0
    for x, text, dash, strong in axis.marks:
        if not (0 <= x <= axis.x_max):
            continue
        f = x / width
        right = f >= 0.88
        span = 0.008 * len(text)
        box = (f - span, f) if right else (f, f + span)
        row = next((n for n, used in enumerate(rows) if all(box[1] <= a or box[0] >= b for a, b in used)), len(rows))
        if row == len(rows):
            rows.append([])
        rows[row].append(box)
        is_cap = text.startswith("P_cap")
        line_color = STATUS["warning"] if is_cap else (tok["axis"] if strong else tok["grid"])
        fig.add_shape(type="line", x0=x, x1=x, xref="x", y0=0, y1=1, yref="paper",
                      line=dict(color=line_color, width=1.2 if is_cap else 1.0, dash=dash))
        fig.add_annotation(
            x=x, y=1, xref="x", yref="paper", text=text, showarrow=False,
            xanchor="right" if right else "left", yanchor="top", xshift=-3 if right else 3,
            yshift=-15 * row, font=dict(family=FONT_FAMILY, size=11,
                                        color=STATUS["warning"] if is_cap else tok["text_secondary"]))


def shown_keys(df: pd.DataFrame) -> tuple[str, ...]:
    return SHOWN if df["true_payoff_e"].notna().any() else ("goal", "true_payoff", "payoff")


def goal_figure(df: pd.DataFrame, axis: Axis, *, now: tuple[float, dict] | None = None, theme: str | None = None,
                title: str | None = None, subtitle: str | None = None, height: int = 560) -> go.Figure:
    tok = theme_tokens(theme)
    blue = tok["series"][0]
    amber = tok["series"][3] if len(tok["series"]) > 3 else STATUS["warning"]
    teal = tok["series"][4] if len(tok["series"]) > 4 else STATUS["good"]
    styles = {
        "goal": dict(color=tok["text_secondary"], width=LINE["reference"] + 0.5, dash=REFERENCE_DASH),
        "true_stock_leg": dict(color=tok["series"][2], width=LINE["excess"] + 0.5),
        "stock_leg": dict(color=tok["series"][2], width=LINE["reference"], dash="dot"),
        "leaps_leg": dict(color=tok["series"][1], width=LINE["excess"] + 0.5),
        "put_leg": dict(color=tok["series"][6], width=LINE["excess"] + 0.5),
        "true_payoff": dict(color=tok["text_primary"], width=LINE["total"] + 1.5),
        "payoff": dict(color=tok["text_primary"], width=LINE["reference"], dash="dot"),
        "true_payoff_e": dict(color=blue, width=LINE["total"] + 1.5),
        "payoff_e": dict(color=amber, width=LINE["reference"] + 0.5, dash="dash"),
        "mtm_payoff_e": dict(color=teal, width=LINE["excess"] + 0.5, dash="dashdot"),
    }
    has_e = bool(df["true_payoff_e"].notna().any())
    has_put = bool("put_leg" in df and df["put_leg"].notna().any())
    has_mtm = bool("mtm_payoff_e" in df and df["mtm_payoff_e"].notna().any())
    keys = [
        k for k in LINE_KEYS
        if (k not in ("true_payoff_e", "payoff_e") or has_e)
        and (k != "put_leg" or has_put)
        and (k != "mtm_payoff_e" or has_mtm)
    ]
    shown = shown_keys(df)
    x = df[axis.col].to_numpy(dtype=float)
    fig = go.Figure()
    for rank, key in enumerate(keys):
        fig.add_trace(go.Scatter(
            x=x, y=df[key], name=NAMES[key], mode="lines", line=styles[key],
            visible=True if key in shown else "legendonly", legendrank=1000 + rank,
            legendgroup="true_payoff" if key == "true_payoff" else key,
            hovertemplate=f"<b>%{{y:,.2f}}</b> USD  {NAMES[key]}<extra></extra>"))
    if has_e:
        fig.add_trace(go.Scatter(
            x=np.concatenate([x, x[::-1]]),
            y=np.concatenate([df["true_payoff_e"].to_numpy(dtype=float),
                              df["true_payoff"].to_numpy(dtype=float)[::-1]]),
            name="แถบ Eₙ (จริง)", mode="lines", fill="toself", fillcolor=_rgba(blue, BAND_ALPHA),
            line=dict(width=0), hoverinfo="skip", showlegend=False, legendgroup="true_payoff",
            visible=True if "true_payoff" in shown else "legendonly"))
    y_range = _y_range(x, [df[k].to_numpy(dtype=float) for k in keys if k != "mtm_payoff_e"], axis.y_fit_from)
    _marks(fig, tok, axis)
    if now is not None:
        at, values = now
        key = "true_payoff_e" if has_e and values.get("true_payoff_e") is not None else "true_payoff"
        fig.add_trace(go.Scatter(
            x=[at], y=[values[key]], mode="markers", showlegend=False, hoverinfo="skip",
            marker=dict(size=10, color=tok["surface"], line=dict(color=styles[key]["color"], width=2))))
        gap = values["true_gap_e"] if key == "true_payoff_e" else values["true_gap"]
        old_gap = values.get("gap_e" if key == "true_payoff_e" else "gap")
        diff_txt = "" if old_gap is None else f" (เดิม {old_gap:+,.0f})"
        fig.add_annotation(
            x=at, y=values[key],
            text=f"ตอนนี้: {CHIP[key]} <b>{values[key]:+,.0f}</b> · เป้า {values['goal']:+,.0f} · ห่าง {gap:+,.0f}{diff_txt}",
            showarrow=True, arrowhead=0, arrowwidth=1, arrowcolor=tok["axis"], ax=120, ay=84,
            bgcolor=tok["tooltip"], bordercolor=tok["grid"], borderwidth=1, borderpad=3,
            font=dict(family=FONT_FAMILY, size=12, color=tok["text_primary"]))
    fig.update_layout(**_layout(tok, axis, height=height, title=title, subtitle=subtitle, y_title="USD (model)",
                                y_range=y_range))
    ends = [(SHORT[k], float(df[k].iloc[-1])) for k in shown if np.isfinite(df[k].iloc[-1])]
    spacing = (y_range[1] - y_range[0]) * 0.06
    for (label, value), y in zip(ends, _spread([v for _, v in ends], spacing)):
        fig.add_annotation(x=axis.x_max, y=y, text=f"{label} <b>{value:+,.0f}</b>", showarrow=False,
                           xanchor="left", xshift=8, font=dict(family=FONT_FAMILY, size=12, color=tok["text_primary"]))
    return fig


def gap_figure(df: pd.DataFrame, axis: Axis, *, theme: str | None = None, height: int = 360) -> go.Figure:
    tok = theme_tokens(theme)
    blue = tok["series"][0]
    amber = tok["series"][3] if len(tok["series"]) > 3 else STATUS["warning"]
    teal = tok["series"][4] if len(tok["series"]) > 4 else STATUS["good"]
    has_e = bool(df["true_gap_e"].notna().any())
    has_mtm = bool("mtm_gap_e" in df and df["mtm_gap_e"].notna().any())
    keys = ["true_gap", "gap"] + (["true_gap_e", "gap_e"] if has_e else []) + (["mtm_gap_e"] if has_mtm else [])
    shown = GAP_SHOWN if has_e else ("true_gap", "gap")
    styles = {
        "true_gap": dict(color=tok["text_primary"], width=LINE["total"] + 0.5),
        "gap": dict(color=tok["text_secondary"], width=LINE["reference"], dash="dot"),
        "true_gap_e": dict(color=blue, width=LINE["excess"] + 1.5),
        "gap_e": dict(color=amber, width=LINE["reference"] + 0.5, dash="dash"),
        "mtm_gap_e": dict(color=teal, width=LINE["excess"] + 0.5, dash="dashdot"),
    }
    x = df[axis.col].to_numpy(dtype=float)
    fig = go.Figure()
    for key in keys:
        fig.add_trace(go.Scatter(
            x=x, y=df[key], name=NAMES[key], mode="lines",
            line=styles[key], visible=True if key in shown else "legendonly",
            hovertemplate=f"<b>%{{y:,.2f}}</b> USD  {NAMES[key]}<extra></extra>"))
    fit_keys = [k for k in ("true_gap", "gap", "true_gap_e", "gap_e") if k in keys]
    y_range = _y_range(x, [df[k].to_numpy(dtype=float) for k in fit_keys], axis.y_fit_from)
    _marks(fig, tok, axis)
    for y0, y1, color, text, anchor, shift in (
        (0, y_range[1], STATUS["good"], "▲ เหนือเป้า", "bottom", 2),
        (y_range[0], 0, STATUS["critical"], "▼ ใต้เป้า", "top", -2),
    ):
        if y1 > y0:
            fig.add_hrect(y0=y0, y1=y1, fillcolor=_rgba(color, ZONE_ALPHA), line_width=0, layer="below")
            fig.add_annotation(xref="paper", x=0.005, y=0, yanchor=anchor, xanchor="left", yshift=shift,
                               text=text, showarrow=False,
                               font=dict(family=FONT_FAMILY, size=11, color=tok["text_secondary"]))
    layout = _layout(tok, axis, height=height, title=None, subtitle=None, y_title="ห่างจากเป้า (USD)",
                     y_range=y_range)
    layout["margin"] = dict(l=8, r=24, t=58, b=8)
    fig.update_layout(**layout)
    return fig


# ---------------------------------------------------------------- กราฟเวลา: Eₙ เทียบ ev + คำเตือนเพดาน P_cap + Theta Carry

TIME = "time"
DAY = pd.Timedelta(days=1)
MIN_SPAN = pd.Timedelta(hours=1)
HORIZON = pd.Timedelta(days=365)
MAX_PROJECT_DAYS = 36500.0
COVERED_LEAD = 0.25
PROJECT_POINTS = 61
EXPIRY_ZONE = "America/New_York"
CASH_KEYS = ("trend", "ev_cost", "cash_burn", "burn_now")
CASH_SHORT = {"trend": "เฉลี่ย", "ev_cost": "ต้นทุน ev", "cash_burn": "Cash Burn"}
BURN_NOW_WIDTH, BURN_NOW_SIZE = 0.75, 5
MARK_CHAR, MARK_ROW = 0.008, 16
TREND_GREEN = {"light": "#006400", "dark": "#1b7a34"}
CASH_CONFIG = dict(CHART_CONFIG, toImageButtonOptions=dict(CHART_CONFIG["toImageButtonOptions"], filename="goal_v3_cash"))


def _utc(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def _expiry_close(expiry: date) -> pd.Timestamp:
    return (pd.Timestamp(expiry).tz_localize(EXPIRY_ZONE) + pd.Timedelta(hours=EXPIRY_HOUR_NY)).tz_convert("UTC")


def first_expiry(items: Sequence[GoalInputs]) -> pd.Timestamp | None:
    expiries = [c.expiry for i in items for c in i.calls if c.expiry is not None]
    expiries += [p.expiry for i in items for p in i.puts if p.expiry is not None]
    return _expiry_close(min(expiries)) if expiries else None


def _chain_steps(inputs: GoalInputs) -> pd.DataFrame:
    points = [(_utc(inputs.t0), 0.0, 0.0)] if inputs.t0 is not None else []
    points += [(_utc(at), float(actual), float(excess)) for at, actual, excess in inputs.fills]
    if not points:
        return pd.DataFrame(columns=["actual", "excess"], dtype=float)
    df = pd.DataFrame(points, columns=[TIME, "actual", "excess"]).sort_values(TIME, kind="stable")
    return df.groupby(TIME).last()


def cash_timeline(items: Sequence[GoalInputs], now) -> pd.DataFrame:
    steps = {i.symbol: _chain_steps(i) for i in items}
    steps = {symbol: df for symbol, df in steps.items() if not df.empty}
    columns = [TIME, "excess", "actual", "cash_burn", "cash_burn_now"]
    if not steps:
        return pd.DataFrame(columns=columns)
    out = pd.DataFrame({key: pd.concat({s: df[key] for s, df in steps.items()}, axis=1)
                        .sort_index().ffill().fillna(0.0).sum(axis=1) for key in ("excess", "actual")})
    now = _utc(now)
    if out.index[-1] < now:
        out.loc[now] = out.iloc[-1]
    out["cash_burn"] = np.minimum(0.0, out["actual"].cummin())
    out["cash_burn_now"] = np.minimum(0.0, out["actual"])
    out.index.name = TIME
    return out.reset_index()[columns]


def daily_burn(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=[TIME, "cash_burn_now"])
    times = pd.to_datetime(df[TIME], utc=True)
    start, end = times.iloc[0], times.iloc[-1]
    grid = sorted({start, *pd.date_range(start.floor("D") + DAY, end, freq="D"), end})
    values = pd.Series(df["cash_burn_now"].to_numpy(dtype=float), index=times).reindex(grid, method="ffill")
    return pd.DataFrame({TIME: grid, "cash_burn_now": values.to_numpy()})


def step_changes(daily: pd.DataFrame) -> pd.DataFrame:
    values = daily["cash_burn_now"].astype(float)
    changed = (values.diff().abs() > 0.005).to_numpy()
    return daily.loc[changed, [TIME, "cash_burn_now"]].reset_index(drop=True)


@dataclass(frozen=True)
class ChainPace:
    symbol: str
    t0: pd.Timestamp | None
    t0_source: str | None
    excess: float
    days: float | None
    per_day: float | None


def chain_pace(inputs: GoalInputs, now) -> ChainPace:
    steps = _chain_steps(inputs)
    excess = float(steps["excess"].iloc[-1]) if not steps.empty else 0.0
    if inputs.t0 is None:
        return ChainPace(inputs.symbol, None, None, excess, None, None)
    t0 = _utc(inputs.t0)
    span = _utc(now) - t0
    days = span / DAY
    return ChainPace(inputs.symbol, t0, inputs.t0_source, excess, days, excess / days if span >= MIN_SPAN else None)


def _ev_ceiling_alerts(items: Sequence[GoalInputs], paces: Sequence[ChainPace], now: pd.Timestamp) -> list[str]:
    """เชื่อมคำเตือนเพดาน P_cap กับสถานะคืนทุน ev ของแต่ละตัวในกราฟเวลา"""
    alerts: list[str] = []
    for inputs, pace in zip(items, paces):
        ev = inputs.option_ev
        cap = inputs.p_cap
        hr = inputs.p_cap_headroom
        if pace.t0 is None or ev is None or cap is None:
            continue
        shortfall = ev - pace.excess
        risky = (hr is not None and hr < NEAR_CAP_HEADROOM) or inputs.stock_weight < LOW_STOCK_WEIGHT
        if shortfall > 0.005 and risky:
            dist = "เลยเพดานแล้ว" if (hr is not None and hr <= 0) else f"+{hr * 100:.1f}%"
            eta = ""
            if pace.per_day is not None and pace.per_day > 0:
                need = shortfall / pace.per_day
                when = (now + pd.Timedelta(days=need)).strftime("%Y-%m-%d")
                eta = f" (คาดคืนทุน {when} อีก {need:,.0f} วัน @ {pace.per_day:+,.2f}/วัน)"
            alerts.append(
                f"⚠ {inputs.symbol}: ยังขาด Eₙ อีก {shortfall:,.2f} USD เพื่อคืนทุน ev {ev:,.2f}{eta} — "
                f"แต่เหลือระยะถึงเพดาน P_cap {cap:,.2f} แค่ {dist} "
                f"(หุ้นจริง {inputs.stock_weight:.1%}, ชนเพดานแล้วอัตรา Eₙ/วันจะหยุด)"
            )
    return alerts


def cash_summary(items: Sequence[GoalInputs], now, *, to_expiry: bool = False) -> dict:
    now = _utc(now)
    paces = [chain_pace(i, now) for i in items]
    df = cash_timeline(items, now)
    notes: list[str] = []
    for inputs, pace in zip(items, paces):
        if pace.t0 is None:
            notes.append(f"{inputs.symbol}: ไม่มีเวลาเริ่ม chain (t0) และยังไม่มี fill — ไม่อยู่ในกราฟเวลา")
            continue
        if pace.per_day is None:
            notes.append(f"{inputs.symbol}: chain เพิ่งเริ่มไม่ถึง 1 ชั่วโมง — ยังไม่คิด Eₙ เฉลี่ยต่อวัน")
        if pace.t0_source == "fill":
            notes.append(f"{inputs.symbol}: อ่านเวลาแถวแรกของ chain ไม่ได้ — t0 = เวลา fill แรก")
        if inputs.excess is not None and inputs.fills and abs(pace.excess - inputs.excess) > 0.005:
            notes.append(f"{inputs.symbol}: Eₙ ของ fill ล่าสุด {pace.excess:+,.2f} ≠ Eₙ ใน state {inputs.excess:+,.2f}"
                         " — กราฟเวลาใช้ค่าของ fill")
    notes.extend(_ev_ceiling_alerts(items, paces, now))
    timed = [p for p in paces if p.t0 is not None]
    t0 = min((p.t0 for p in timed), default=None)
    per_day = (None if not timed or any(p.per_day is None for p in timed)
               else float(sum(p.per_day for p in timed)))
    excess = None if df.empty else float(df["excess"].iloc[-1])
    cash_burn = None if df.empty else float(df["cash_burn"].iloc[-1])
    cash_burn_now = None if df.empty else float(df["cash_burn_now"].iloc[-1])
    options = [*(c for i in items for c in i.calls), *(p for i in items for p in i.puts)]
    if not options:
        ev_cost = None
        notes.append("ไม่มี LEAPS — ไม่มีเส้นต้นทุน option")
    elif any(i.option_ev is None for i in items):
        ev_cost = None
        missing = ", ".join(i.symbol for i in items if i.option_ev is None)
        notes.append(f"{missing}: Webull ไม่ส่ง cost_price ของ option — ไม่วาดเส้นต้นทุน option")
    else:
        ev_cost = float(sum(i.option_ev for i in items))
    expiry = first_expiry(items)
    status, breakeven, end = None, None, now
    if ev_cost is not None and excess is not None:
        if excess >= ev_cost:
            status = "covered"
        elif per_day is None or per_day <= 0:
            status = "never"
        else:
            need = (ev_cost - excess) / per_day
            breakeven = (now + pd.Timedelta(days=need)).round("s") if need <= MAX_PROJECT_DAYS else None
            cap = expiry if expiry is not None else now + HORIZON
            if breakeven is not None and breakeven <= cap:
                status, end = "projected", breakeven
            else:
                status, end = ("after_expiry" if expiry is not None else "after_horizon"), cap
    if end <= now and per_day is not None and per_day > 0 and t0 is not None:
        end = now + (now - t0) * COVERED_LEAD
    extended = False
    if to_expiry and per_day is not None:
        if expiry is None:
            notes.append("ไม่มีวันหมดอายุ LEAPS — ต่อเส้นเฉลี่ยแบบเดิม")
        elif expiry <= now:
            notes.append(f"LEAPS หมดอายุแล้ว ({expiry:%Y-%m-%d}) — ต่อเส้นเฉลี่ยแบบเดิม")
        else:
            end, extended = expiry, True

    thetas = [option_theta_per_day(i, now) for i in items]
    theta_per_day = (None if any(t[0] is None for t in thetas)
                     else float(sum(t[0] for t in thetas if t[0] is not None)))
    theta_fallback = any(t[1] for t in thetas)
    net_carry_per_day = (None if (per_day is None or theta_per_day is None) else per_day + theta_per_day)

    return {
        "now": now, "t0": t0, "end": end, "days": None if t0 is None else (now - t0) / DAY,
        "excess": excess, "per_day": per_day, "ev_cost": ev_cost,
        "cash_burn": cash_burn, "cash_burn_now": cash_burn_now,
        "breakeven": breakeven, "status": status, "expiry": expiry,
        "to_expiry": extended, "paces": paces, "notes": notes,
        "theta_per_day": theta_per_day, "theta_fallback": theta_fallback,
        "net_carry_per_day": net_carry_per_day,
    }


def trend_value(summary_dict: dict, at) -> float:
    at = _utc(at)
    return float(sum(p.per_day * max(0.0, (at - p.t0) / DAY) for p in summary_dict["paces"]
                     if p.t0 is not None and p.per_day is not None))


def trend_points(summary_dict: dict, times: Iterable) -> tuple[list, list, list, list] | None:
    if summary_dict["per_day"] is None or summary_dict["t0"] is None:
        return None
    now, end = summary_dict["now"], summary_dict["end"]
    starts = [p.t0 for p in summary_dict["paces"] if p.t0 is not None]
    past = sorted({_utc(t) for t in times if summary_dict["t0"] <= _utc(t) <= now} | set(starts) | {now})
    future = list(pd.date_range(now, end, periods=PROJECT_POINTS)) if end > now else []
    return (past, [trend_value(summary_dict, t) for t in past], future, [trend_value(summary_dict, t) for t in future])


def _above_zero(xs: Sequence, ys: Sequence[float]) -> tuple[list, list]:
    out_x, out_y = [], []
    for n, (at, value) in enumerate(zip(xs, ys)):
        if n and (ys[n - 1] > 0) != (value > 0) and ys[n - 1] != value and 0 not in (ys[n - 1], value):
            prev = xs[n - 1]
            out_x.append(prev + (at - prev) * (ys[n - 1] / (ys[n - 1] - value)))
            out_y.append(0.0)
        out_x.append(at)
        out_y.append(max(0.0, float(value)))
    return out_x, out_y


def breakeven_text(summary_dict: dict) -> str:
    status, when, expiry = summary_dict["status"], summary_dict["breakeven"], summary_dict["expiry"]
    day = (lambda t: t.strftime("%Y-%m-%d"))
    if status is None:
        return "— (ไม่มีต้นทุน ev)"
    if status == "covered":
        return "Eₙ ครอบคลุมต้นทุน ev แล้ว"
    if status == "never":
        return "ยังคาดไม่ได้ (ไม่มี Eₙ เฉลี่ยต่อวันที่เป็นบวก)"
    left = "" if when is None else f"คาด {day(when)} (อีก {(when - summary_dict['now']) / DAY:,.0f} วัน)"
    if status == "projected":
        return left
    limit = (f"LEAPS หมดอายุ {day(expiry)}" if status == "after_expiry" else "1 ปี")
    return f"{left} — ไม่ทัน{limit}" if left else f"ไม่ทัน{limit}"


def cash_figure(df: pd.DataFrame, summary_dict: dict, *, theme: str | None = None,
                title: str | None = None, subtitle: str | None = None, height: int = 520) -> go.Figure:
    tok = theme_tokens(theme)
    colors = {"trend": TREND_GREEN["dark" if theme == "dark" else "light"], "ev_cost": tok["text_secondary"],
              "cash_burn": STATUS["critical"], "burn_now": tok["text_secondary"]}
    per_day = summary_dict["per_day"]
    names = {"trend": ("Eₙ เฉลี่ยต่อวัน" if per_day is None else f"Eₙ เฉลี่ย {per_day:,.2f} USD/วัน") + " (ตั้งแต่ t0 P₀)",
             "ev_cost": "ต้นทุน option (ev ไม่คิด intrinsic)", "cash_burn": "Cash Burn สะสม (Aₙ ต่ำสุด, ≤ 0)",
             "burn_now": "Cash Burn ตอนนี้ รายวัน (Aₙ ปิดวัน UTC, ≤ 0)"}
    x = pd.to_datetime(df[TIME], utc=True)
    trend = trend_points(summary_dict, x)
    future = trend[2] if trend else []
    grid = sorted(set(x) | set(future))
    x_end = max([*grid, summary_dict["end"]])
    fig = go.Figure()

    def line(key, xs, ys, rank, mode="lines", **style):
        fig.add_trace(go.Scatter(x=xs, y=ys, name=names[key], mode=mode, legendrank=1000 + rank,
                                 legendgroup=key, hovertemplate=f"<b>%{{y:,.2f}}</b> USD  {names[key]}<extra></extra>",
                                 **style))

    if trend:
        fill_x, fill_y = _above_zero(trend[0], trend[1])
        if any(v > 0 for v in fill_y):
            fig.add_trace(go.Scatter(x=fill_x, y=fill_y, mode="none", fill="tozeroy", legendgroup="trend",
                                     fillcolor=_rgba(colors["trend"], ZONE_ALPHA * 2), showlegend=False,
                                     hoverinfo="skip", name=f"{names['trend']} · พื้น"))
        line("trend", trend[0], trend[1], 1, line=dict(color=colors["trend"], width=LINE["excess"] + 0.5))
        if future:
            fig.add_trace(go.Scatter(x=future, y=trend[3], name=f"{names['trend']} · คาด", mode="lines",
                                     legendgroup="trend", showlegend=False,
                                     line=dict(color=colors["trend"], width=LINE["excess"] + 0.5, dash="dash"),
                                     hovertemplate=f"<b>%{{y:,.2f}}</b> USD  {names['trend']} · คาด<extra></extra>"))
    ev = summary_dict["ev_cost"]
    if ev is not None:
        line("ev_cost", grid, [ev] * len(grid), 2,
             line=dict(color=colors["ev_cost"], width=LINE["reference"] + 1.0, dash=REFERENCE_DASH))
    daily = daily_burn(df) if "cash_burn_now" in df else None
    if daily is not None:
        line("burn_now", daily[TIME], daily["cash_burn_now"], 4, visible="legendonly",
             line=dict(color=colors["burn_now"], width=BURN_NOW_WIDTH, shape="hv"))
    line("cash_burn", x, df["cash_burn"], 3, fill="tozeroy", fillcolor=_rgba(colors["cash_burn"], ZONE_ALPHA * 2),
         line=dict(color=colors["cash_burn"], width=LINE["total"], shape="hv"))
    changes = step_changes(daily) if daily is not None else None
    if changes is not None and not changes.empty:
        fig.add_trace(go.Scatter(x=changes[TIME], y=changes["cash_burn_now"], mode="markers",
                                 marker=dict(color=STATUS["critical"], size=BURN_NOW_SIZE, line=dict(width=0)),
                                 legendgroup="burn_now", showlegend=False, hoverinfo="skip",
                                 visible="legendonly", name=f"{names['burn_now']} · จุดเปลี่ยน"))

    values = [0.0, *df["cash_burn"], *(trend[1] + trend[3] if trend else []),
              *([ev] if ev is not None else [])]
    finite = [float(v) for v in values if np.isfinite(v)]
    lo, hi = min(finite), max(finite)
    pad = (hi - lo) * 0.08 or 1.0
    y_range = [lo - pad, hi + pad]
    label_font = dict(family=FONT_FAMILY, size=12, color=tok["text_secondary"])
    marks = [(summary_dict["t0"], "t0 · P₀", "dash", False), (summary_dict["now"], "ตอนนี้", "solid", True)]
    if summary_dict["status"] == "projected":
        marks.append((summary_dict["breakeven"], f"คืนทุน ev {summary_dict['breakeven']:%Y-%m-%d}", "dot", True))
    if summary_dict.get("to_expiry"):
        marks.append((summary_dict["expiry"], f"LEAPS หมดอายุ {summary_dict['expiry']:%Y-%m-%d}", "dashdot", True))
    left = summary_dict["t0"] if summary_dict["t0"] is not None else x.iloc[0]
    width = x_end - left
    rows: list[list[tuple[float, float]]] = []
    for at, text, dash, strong in marks:
        if at is None:
            continue
        right = at >= x_end
        f = (at - left) / width if width > pd.Timedelta(0) else 0.0
        box = (f - MARK_CHAR * len(text), f) if right else (f, f + MARK_CHAR * len(text))
        row = next((n for n, used in enumerate(rows) if all(box[1] <= a or box[0] >= b for a, b in used)), len(rows))
        if row == len(rows):
            rows.append([])
        rows[row].append(box)
        fig.add_shape(type="line", x0=at, x1=at, xref="x", y0=0, y1=1, yref="paper",
                      line=dict(color=tok["axis"] if strong else tok["grid"], width=1, dash=dash))
        fig.add_annotation(x=at, y=1, xref="x", yref="paper", text=text, showarrow=False,
                           xanchor="right" if right else "left", yanchor="top", xshift=-4 if right else 4,
                           yshift=-MARK_ROW * row, font=label_font)
    if summary_dict["status"] == "projected":
        fig.add_trace(go.Scatter(x=[summary_dict["breakeven"]], y=[ev], mode="markers", showlegend=False,
                                 hoverinfo="skip", marker=dict(size=10, color=tok["surface"],
                                                               line=dict(color=colors["trend"], width=2))))
    axis = Axis(TIME, "เวลา (UTC)", "<b>%{x|%Y-%m-%d %H:%M}</b> UTC", 0.0, 0.0)
    layout = _layout(tok, axis, height=height, title=title, subtitle=subtitle, y_title="USD (model)",
                     y_range=y_range)
    span = x_end - (summary_dict["t0"] or x.iloc[0])
    layout["xaxis"].update(type="date", range=[(summary_dict["t0"] or x.iloc[0]) - span * 0.01, x_end + span * 0.01],
                           ticksuffix="", hoverformat="%Y-%m-%d %H:%M")
    layout["margin"]["r"] = 136
    fig.update_layout(**layout)
    ends = []
    if trend:
        ends.append(("trend", trend_value(summary_dict, x_end)))
    if ev is not None:
        ends.append(("ev_cost", ev))
    ends.append(("cash_burn", summary_dict["cash_burn"]))
    ends = [(k, v) for k, v in ends if v is not None]
    for (key, value), y in zip(ends, _spread([v for _, v in ends], (y_range[1] - y_range[0]) * 0.06)):
        fig.add_annotation(x=x_end, y=y, text=f"{CASH_SHORT[key]} <b>{value:+,.0f}</b>", showarrow=False,
                           xanchor="left", xshift=8, font=dict(family=FONT_FAMILY, size=12, color=colors[key]))
    return fig


def cash_equation_text(items: Sequence[GoalInputs], summary_dict: dict) -> str:
    width = max([len(i.symbol) for i in items] + [3])
    has_puts = any(i.puts for i in items)
    stamp = (lambda t: "—" if t is None else t.strftime("%Y-%m-%d %H:%M"))
    rows = []
    for inputs, pace in zip(items, summary_dict["paces"]):
        source = {"row": "แถวแรก", "fill": "fill แรก"}.get(pace.t0_source, "—")
        avg = ("—" if pace.per_day is None else
               f"{pace.excess:+,.2f} / {pace.days:,.2f} วัน = {pace.per_day:+,.2f} USD/วัน")
        call_terms = [f"{c.leaps_shares:g} · ({'—' if c.cost is None else f'{c.cost:,.4g}'} − "
                      f"max(0, {inputs.p0:,.4g} − {c.strike:g}))" for c in inputs.calls]
        put_terms = [f"{p.put_shares:g} · ({'—' if p.cost is None else f'{p.cost:,.4g}'} − "
                     f"max(0, {p.strike:g} − {inputs.p0:,.4g}))" for p in inputs.puts]
        terms = " + ".join([*call_terms, *put_terms]) or "0 (ไม่มี LEAPS)"
        th, th_fb = option_theta_per_day(inputs, summary_dict["now"])
        th_txt = "" if th is None else f" · Theta {th:+,.2f}/วัน" + (" (est. IV)" if th_fb else "")
        rows += [f"  {inputs.symbol:<{width}}  t0 {stamp(pace.t0)} UTC ({source}) · Ē = {avg}{th_txt}",
                 f"  {'':<{width}}  ev = {terms} = {_fmt(inputs.option_ev)}"]
    ev_formula = ("  ev_cost      = Σ leaps_shares · (cost − max(0, p0 − K)) + Σ put_shares · (cost − max(0, K − p0))"
                  "   (ไม่คิด intrinsic ที่ P₀)" if has_puts
                  else "  ev_cost      = Σ leaps_shares · (cost − max(0, p0 − K))   (ไม่คิด intrinsic ที่ P₀)")
    th_tot = summary_dict.get("theta_per_day")
    carry_tot = summary_dict.get("net_carry_per_day")
    carry_line = ([] if th_tot is None else [
        f"  Carry/วัน    = Ē {_fmt(summary_dict['per_day'])} + Theta {th_tot:+,.2f} = {_fmt(carry_tot)} USD/วัน"
        + (" (บางขาใช้ sibling IV)" if summary_dict.get("theta_fallback") else "")
    ])
    return "\n".join([
        f"กราฟเวลา — Eₙ เทียบต้นทุน option (ev) และ Cash Burn (ณ {stamp(summary_dict['now'])} UTC)",
        "  Eₙ(t)        = Σ Eₙ ของ fill ล่าสุดที่ ≤ t ของแต่ละตัว (finalized_runs ของ bot · 0 ก่อน t0)",
        "  Ē            = Σ Eₙ(now)ᵢ / วันตั้งแต่ t0ᵢ (วันปฏิทิน)     เส้นเฉลี่ย(t) = Σ Ēᵢ · max(0, t − t0ᵢ)",
        ev_formula,
        "  cash_burn(t) = min(0, min_{s ≤ t} Σ Aₙ(s))",
        "  cash_burn_now(t) = min(0, Σ Aₙ(t))   (ไม่ค้างค่าลึกสุด · ค่าตอนนี้ = ที่ now)",
        "",
        *rows,
        f"  {'รวม':<{width}}  Eₙ {_fmt(summary_dict['excess'])} · Ē {_fmt(summary_dict['per_day'])} USD/วัน · "
        f"ev_cost {_fmt(summary_dict['ev_cost'])} · cash_burn {_fmt(summary_dict['cash_burn'])} · "
        f"cash_burn_now {_fmt(summary_dict.get('cash_burn_now'))}",
        *carry_line,
        f"  คืนทุน ev: {breakeven_text(summary_dict)}",
        *([f"  ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ {summary_dict['expiry']:%Y-%m-%d %H:%M} UTC: "
           f"เส้นเฉลี่ย = {_fmt(trend_value(summary_dict, summary_dict['expiry']))}"] if summary_dict.get("to_expiry") else []),
    ])
