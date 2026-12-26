"""แท็บ 🎯 Payoff — Payoff ใหม่ & ขาหุ้นใหม่ (รองรับขา long put) เทียบ "เป้า" FIX_C·ln จากสถานะจริง (ยังไม่คิด premium)

โมดูลนี้แยกจากแท็บอื่น (isolation): ไม่ import lego_positions / streamlit / lego_webull_read · รับ "book" ต่อ symbol
แบบ duck typing (symbol, spot, legs, usable_chain, chain) · วาดกราฟเองด้วย token สีของ lego_charts

ชื่อตัวแปร (แทนเลข y ของแอป React 11 สมการ + ขา Long Put):

    goal        (y₆) เป้า            = fix_c · ln(x / p0)                                 ไม่รวมใน payoff
    stock_leg   (y₁) ขาหุ้นใหม่       = fix_c · ln(x / p0) − L · (x − p0)                  L = Σ leaps_shares
    leaps_leg   (y₈) ขา LEAPS         = Σ leaps_shares · [max(0, x − K) − max(0, p0 − K)]
    put_leg          ขา Put           = Σ put_shares · [max(0, K − x) − max(0, K − p0)]
    payoff      (y₃) Payoff ใหม่      = fix_c · ln(x / p0) + Σ leaps_shares · max(0, K − x) (+ put_leg)
    payoff_e         Payoff + Eₙ      = payoff + excess          excess = Eₙ สะสมของ bot ถึงวันนี้ (ค่าคงที่ทั้งเส้น)
    gap              ห่างจากเป้า      = payoff − goal
    gap_e            ห่างจากเป้า + Eₙ = payoff_e − goal

หมายเหตุเอกลักษณ์ทางคณิตศาสตร์: สำหรับ ITM Call LEAPS (P₀ ≥ K) จะได้
    stock_leg(x) + leaps_leg(x) + put_leg(x) ≡ fix_c · ln(x / p0) + Σ Lᵢ · max(0, Kᵢ − x) + put_leg(x) = payoff(x)

น้ำหนักจากสถานะจริง (วัดที่ราคาตอนนี้ spot):

    stock_weight = shares · spot / fix_c
    leaps_weight = Σ delta · leaps_shares · spot / fix_c
    put_weight   = Σ delta · put_shares · spot / fix_c          (delta ของ put ติดลบ)
    coverage     = stock_weight + leaps_weight + put_weight       (net delta)

x = ราคาบนแกน 0 ถึง 2 × p0 (P₀ อยู่ที่กึ่งกลางแกน · กราฟบน-ล่างล็อก margin เท่ากัน) · fix_c, p0, excess = chain ของ bot ·
spot, shares, strike, delta = Webull · leaps_shares / put_shares = 100 × สัญญา · ขา LEAPS และขา Put เริ่มที่ 0 ที่ p0

รวมพอร์ต: แกน = % ของ P₀ (0–200%, P₀ 100% อยู่กึ่งกลาง · สมมติทุกตัวขยับ % ของ P₀ ของตัวเองเท่ากัน) ·
แต่ละเส้น = ผลรวมของทุกตัวที่ราคา p0ᵢ × % / 100 · ค่า "ตอนนี้" = ผลรวมของแต่ละตัวที่ราคาตอนนี้ของตัวเอง ·
% ตอนนี้ (เทียบเท่า) = 100 · exp(Σ fix_cᵢ · ln(pctᵢ / 100) / Σ fix_cᵢ) — ที่ % นี้เส้นเป้ารวม = ผลรวมเป้าตอนนี้พอดี

กราฟเวลา (Eₙ เทียบต้นทุน option และ Cash Burn) · แกน x = เวลา UTC · ตัวเดียวหรือรวมพอร์ต (ผลรวมทุกตัว) · 4 เส้น:

    trend       Eₙ เฉลี่ยต่อวัน     = Σ Ēᵢ · max(0, t − t0ᵢ)   Ēᵢ = Eᵢ(now) / วันตั้งแต่ t0ᵢ (วันปฏิทิน) · ต่อไปอนาคต (ประ)
                                   สีเขียวเข้ม · พื้นเขียวจาง t0 → ตอนนี้ เฉพาะส่วนที่ > 0 (คู่กับพื้นแดงของ Cash Burn)
                                   สวิตช์ to_expiry (หน้าเว็บเปิดเป็นค่าเริ่มต้น) = ต่อเส้นประจน option หมดอายุเร็วสุด
                                   Eᵢ = Eₙ ของ fill ล่าสุด (finalized_runs ของ bot) · ไม่วาดเส้น Eₙ เอง
    ev_cost     ต้นทุน option (ev) = Σ leaps_shares · (cost − max(0, p0 − K)) + Σ put_shares · (cost − max(0, K − p0))
                                   ไม่คิด intrinsic ที่ P₀ · เส้นแนวนอนฝั่งบวก
    cash_burn   Cash Burn สะสม    = min(0, min_{s ≤ t} Σ Aᵢ(s))   ติดลบหรือ 0 เท่านั้น ค้างค่าที่ลึกสุด (เส้นแดง)
    cash_burn_now Cash Burn ตอนนี้ = min(0, Σ Aᵢ(t))              ไม่ค้างค่าลึกสุด · วาดรายวัน (daily_burn): ค่า ณ 00:00 UTC
                                   (= ปิดวันก่อนหน้า) · ขั้นบันไดเทาบางมาก 1 วัน 1 ขั้น + จุดแดงทุกครั้งที่ขั้นเปลี่ยน · ปลาย = ตอนนี้
                                   ค่าเริ่มต้นปิด (คลิก legend เพื่อเปิด) · ไม่มีป้ายปลายกราฟ (ค่าตอนนี้อยู่ใน subtitle)

t0ᵢ = เวลาแถวแรกของ chain (P₀) · ไม่มี → เวลา fill แรก · คืนทุน ev ที่ t* = now + (ev_cost − E(now)) / ΣĒᵢ วัน
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from lego_charts import FONT_FAMILY, LINE, REFERENCE_DASH, theme_tokens

GOAL_SCHEMA = 18                    # 18 = เส้นประ P₀ (100%) สีแดงอ่อนเข้มขึ้น 50% (alpha 0.375)
PRICE, PCT = "price", "pct"
ALL = "รวมพอร์ต"
LINE_KEYS = ("goal", "stock_leg", "leaps_leg", "put_leg", "payoff", "payoff_e")
VALUE_KEYS = (*LINE_KEYS, "gap", "gap_e")
NAMES = {"goal": "เป้า (FIX_C · ln)", "stock_leg": "ขาหุ้น", "leaps_leg": "ขา LEAPS",
         "put_leg": "ขา Put", "payoff": "Payoff = ขาหุ้น + ขา LEAPS + ขา Put", "payoff_e": "Payoff + Eₙ (bot)",
         "gap": "ห่างจากเป้า", "gap_e": "ห่างจากเป้า + Eₙ"}
CHIP = {"payoff": "Payoff", "payoff_e": "Payoff + Eₙ"}
SHORT = {"goal": "เป้า", "stock_leg": "หุ้น", "leaps_leg": "LEAPS", "put_leg": "Put",
         "payoff": "Payoff", "payoff_e": "Payoff+Eₙ"}
SHOWN = ("goal", "payoff_e")        # ค่าเริ่มต้นเปิดเฉพาะเป้า + Payoff + Eₙ (ไม่มี Eₙ → เป้า + Payoff) · ที่เหลือคลิก legend
GAP_SHOWN = "gap_e"                 # กราฟห่างจากเป้า: ค่าเริ่มต้นเปิดเฉพาะ ห่างจากเป้า + Eₙ (ไม่มี Eₙ → ห่างจากเป้า)
RANGE_HI = 2.0                      # แกนราคา 0 ถึง 2.0 × P₀ (รวมพอร์ต: 0 ถึง 200% ของ P₀) → P₀ (100%) อยู่กึ่งกลางแกน
ALIGNED_MARGIN_L = 88               # margin ซ้าย-ขวา-ล่าง คงที่เท่ากันทั้งกราฟบน-ล่าง (autoexpand=False) เพื่อให้แกน x ตรงกันทุกพิกเซล
ALIGNED_MARGIN_R = 136
ALIGNED_MARGIN_B = 56
MIN_FRACTION = 0.01                 # ln(0) = −∞ → ข้อมูลเริ่มที่ 1% ของ P₀ (แกนยังเริ่มที่ 0)
Y_FIT_FROM = 0.25                   # แกน y พอดีกับค่าตั้งแต่ 25% ของ P₀ (ซ้ายกว่านั้น ln ลงลึกจนกราฟแบน)
GRID_POINTS = 301
BAND_ALPHA = 0.12
STATUS = {"good": "#0ca30c", "critical": "#d03b3b"}   # dataviz status palette (คู่กับ ▲/▼ + ข้อความเสมอ)
ZONE_ALPHA = 0.045
P0_LINE_ALPHA = 0.375               # เส้นประ P₀ (100%) สีแดงอ่อนเข้มกว่าเดิม 50% (0.25 × 1.5 = 0.375 · ใช้ได้ทั้ง light/dark)
CHART_CONFIG = {"displaylogo": False, "scrollZoom": False, "doubleClick": "reset",
                "modeBarButtonsToRemove": ["lasso2d", "select2d"],
                "toImageButtonOptions": {"format": "png", "scale": 2, "filename": "goal"}}


@dataclass(frozen=True)
class LeapsCall:
    strike: float
    leaps_shares: float           # 100 × จำนวนสัญญา (multiplier × qty)
    delta: float | None
    expiry: date | None = None
    cost: float | None = None     # ราคาที่จ่ายต่อหุ้น (cost_price ของ Webull) · None = Webull ไม่ส่งมา


@dataclass(frozen=True)
class LongPut:
    strike: float
    put_shares: float             # 100 × จำนวนสัญญา (multiplier × qty)
    delta: float | None
    expiry: date | None = None
    cost: float | None = None     # ราคาที่จ่ายต่อหุ้น (cost_price ของ Webull) · None = Webull ไม่ส่งมา


@dataclass(frozen=True)
class GoalInputs:
    symbol: str
    fix_c: float
    p0: float
    spot: float
    shares: float
    calls: tuple[LeapsCall, ...] = ()
    excess: float | None = None   # Eₙ สะสมของ bot (chain) · None = ไม่มีเส้น Payoff + Eₙ
    fills: tuple[tuple[pd.Timestamp, float, float], ...] = ()   # (เวลา, Aₙ, Eₙ) ของแต่ละ fill เรียงตาม seq
    t0: pd.Timestamp | None = None                              # เวลาเริ่ม chain (P₀)
    t0_source: str | None = None                                # "row" = แถวแรก · "fill" = fill แรก
    puts: tuple[LongPut, ...] = ()                              # ต่อท้ายเพื่อคง positional compatibility

    @property
    def stock_value(self) -> float:
        return self.shares * self.spot

    @property
    def stock_weight(self) -> float:
        return self.stock_value / self.fix_c

    @property
    def leaps_exposure(self) -> float | None:
        """Σ delta · leaps_shares · spot · None เมื่อ LEAPS ขาไหนไม่มี delta (ไม่เดาเป็น 1)"""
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
        """Σ delta · put_shares · spot · 0 เมื่อไม่มี put · None เมื่อ put ขาไหนไม่มี delta (ไม่เดา)"""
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
    def needed_leaps_shares(self) -> float:
        """จำนวนหุ้นเทียบเท่าที่เป้าต้องการจากขา LEAPS ที่ p0 = (fix_c − shares · spot) / p0"""
        return (self.fix_c - self.stock_value) / self.p0

    @property
    def pct_now(self) -> float:
        """ราคาตอนนี้เป็น % ของ P₀"""
        return self.spot / self.p0 * 100.0

    @property
    def option_ev(self) -> float | None:
        """ต้นทุน time value ของ option นับจาก P₀
        = Σ leaps_shares · (cost − max(0, p0 − K)) + Σ put_shares · (cost − max(0, K − p0))
        · ไม่มี option → 0 · ขาไหนไม่มี cost → None (ไม่เดา)"""
        if any(c.cost is None for c in self.calls) or any(p.cost is None for p in self.puts):
            return None
        call_ev = sum(c.leaps_shares * (c.cost - max(0.0, self.p0 - c.strike)) for c in self.calls)
        put_ev = sum(p.put_shares * (p.cost - max(0.0, p.strike - self.p0)) for p in self.puts)
        return float(call_ev + put_ev)

    def option_text(self) -> str:
        parts = [f"{c.leaps_shares / 100:g}×C{c.strike:g}" for c in self.calls]
        parts += [f"{p.put_shares / 100:g}×P{p.strike:g}" for p in self.puts]
        return " + ".join(parts) or "—"


def _finite(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _positive(value) -> float | None:
    out = _finite(value)
    return out if out is not None and out > 0 else None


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
    shares, calls, puts = 0.0, [], []
    for leg in book.legs:
        if leg.kind == "stock":
            qty = _finite(leg.qty)
            if qty is None or qty < 0:
                return None, f"{symbol}: มีหุ้น short — แท็บนี้รองรับเฉพาะฝั่ง buy"
            shares += qty
        elif leg.kind == "call":
            qty, mult, strike = _positive(leg.qty), _positive(leg.multiplier), _positive(leg.strike)
            if qty is None or mult is None or strike is None:
                return None, f"{symbol}: มี option ที่ไม่ใช่ long call/put (ขาย) — แท็บนี้รองรับเฉพาะฝั่ง buy"
            calls.append(LeapsCall(strike, qty * mult, _finite(leg.delta), leg.expiry,
                                   _positive(getattr(leg, "cost", None))))
        elif leg.kind == "put":
            qty, mult, strike = _positive(leg.qty), _positive(leg.multiplier), _positive(leg.strike)
            if qty is None or mult is None or strike is None:
                return None, f"{symbol}: มี option ที่ไม่ใช่ long call/put (ขาย) — แท็บนี้รองรับเฉพาะฝั่ง buy"
            puts.append(LongPut(strike, qty * mult, _finite(leg.delta), leg.expiry,
                                _positive(getattr(leg, "cost", None))))
        else:
            return None, f"{symbol}: มี option ที่ไม่ใช่ long call/put (ขาย) — แท็บนี้รองรับเฉพาะฝั่ง buy"
    excess = _finite(getattr(chain, "excess", None))
    raw_fills = getattr(chain, "fills", ()) or ()
    fills_list = []
    for f in raw_fills:
        actual, exc = _finite(getattr(f, "actual", None)), _finite(getattr(f, "excess", None))
        if actual is not None and exc is not None:
            fills_list.append((pd.Timestamp(f.at), actual, exc))
    t0 = getattr(chain, "t0", None)
    return GoalInputs(symbol, fix_c, p0, spot, shares, tuple(calls), excess, tuple(fills_list),
                      None if t0 is None else pd.Timestamp(t0), getattr(chain, "t0_source", None),
                      tuple(puts)), None


def collect(books: Sequence) -> tuple[list[GoalInputs], list[str]]:
    """ทุก symbol ที่คำนวณได้ + เหตุผลของตัวที่ไม่ได้"""
    items, issues = [], []
    for book in books:
        inputs, issue = goal_inputs(book)
        if inputs is None:
            issues.append(issue)
        else:
            items.append(inputs)
    return items, issues


# ---------------------------------------------------------------- เส้น

def goal_grid(inputs: GoalInputs, n: int = GRID_POINTS) -> np.ndarray:
    """ราคา 1% ถึง 200% ของ P₀ (แกนเริ่มที่ 0, P₀ อยู่กึ่งกลาง) + จุดสำคัญ (spot, p0, strike) ที่อยู่ในช่วง"""
    lo, hi = inputs.p0 * MIN_FRACTION, inputs.p0 * RANGE_HI
    extra = [inputs.spot, inputs.p0, *(c.strike for c in inputs.calls), *(p.strike for p in inputs.puts)]
    return np.unique(np.concatenate([np.linspace(lo, hi, n), [x for x in extra if lo <= x <= hi]]))


def portfolio_pct_now(items: Sequence[GoalInputs]) -> float:
    """% ของ P₀ "ตอนนี้" ของทั้งพอร์ตเป็นค่าเดียว = ค่าเฉลี่ยเรขาคณิตถ่วงด้วย FIX_C
    → Σ fix_cᵢ · ln(pct* / 100) = Σ fix_cᵢ · ln(pctᵢ / 100) คือเส้นเป้ารวมที่ pct* เท่ากับผลรวมเป้าตอนนี้พอดี"""
    if not items:
        raise ValueError("items must not be empty")
    total = sum(i.fix_c for i in items)
    return 100.0 * math.exp(sum(i.fix_c * math.log(i.pct_now / 100.0) for i in items) / total)


def pct_grid(items: Sequence[GoalInputs] = (), n: int = GRID_POINTS) -> np.ndarray:
    """% ของ P₀ จาก 1 ถึง 200 (100% อยู่กึ่งกลาง) + % ตอนนี้ของแต่ละตัวและของทั้งพอร์ต"""
    lo, hi = MIN_FRACTION * 100.0, RANGE_HI * 100.0
    extra = [100.0, *(i.pct_now for i in items), *([portfolio_pct_now(items)] if items else [])]
    return np.unique(np.concatenate([np.linspace(lo, hi, n), [x for x in extra if lo <= x <= hi]]))


def _as_float_array(values: Iterable[float]) -> np.ndarray:
    if isinstance(values, (np.ndarray, list, tuple)):
        return np.asarray(values, dtype=float)
    return np.asarray(list(values), dtype=float)


def _curve_arrays(inputs: GoalInputs, x: np.ndarray) -> tuple[np.ndarray, ...]:
    """คำนวณทุกเส้นใน VALUE_KEYS เป็น NumPy arrays (ไม่สร้าง DataFrame ระหว่างทาง)

    ชุดสูตร Payoff ใหม่ & ขาหุ้นใหม่:
      ขาหุ้นใหม่(x) = C · ln(x / P₀) − L · (x − P₀)
      Payoffใหม่(x) = C · ln(x / P₀) + Σ Lᵢ · max(0, Kᵢ − x)  (+ put_leg เมื่อมี long put)
    """
    n = x.shape[0]
    if n == 0:
        empty = np.empty(0, dtype=float)
        return (empty,) * len(VALUE_KEYS)
    with np.errstate(divide="ignore", invalid="ignore"):
        log = np.where(x > 0.0, np.log(x / inputs.p0), np.nan)
    goal = inputs.fix_c * log
    total_l = inputs.leaps_shares
    stock_leg = goal - total_l * (x - inputs.p0)
    leaps_leg = np.zeros(n, dtype=float)
    cushion = np.zeros(n, dtype=float)
    for c in inputs.calls:
        leaps_leg += c.leaps_shares * (np.maximum(0.0, x - c.strike) - max(0.0, inputs.p0 - c.strike))
        cushion += c.leaps_shares * np.maximum(0.0, c.strike - x)
    put_raw = np.zeros(n, dtype=float)
    for p in inputs.puts:
        put_raw += p.put_shares * (np.maximum(0.0, p.strike - x) - max(0.0, p.strike - inputs.p0))
    put_leg = put_raw if inputs.puts else np.full(n, np.nan, dtype=float)
    payoff = goal + cushion + put_raw
    payoff_e = np.full(n, np.nan, dtype=float) if inputs.excess is None else payoff + inputs.excess
    return goal, stock_leg, leaps_leg, put_leg, payoff, payoff_e, payoff - goal, payoff_e - goal


def goal_curves(inputs: GoalInputs, prices: Iterable[float]) -> pd.DataFrame:
    x = _as_float_array(prices)
    arrays = _curve_arrays(inputs, x)
    data = {PRICE: x}
    data.update(zip(VALUE_KEYS, arrays))
    return pd.DataFrame(data)


def portfolio_curves(items: Sequence[GoalInputs], pcts: Iterable[float]) -> pd.DataFrame:
    """ผลรวมทุกตัวที่ราคา p0ᵢ × % / 100 · ตัวไหนไม่มี Eₙ → payoff_e / gap_e ทั้งพอร์ตเป็น NaN (ไม่รวมแค่บางตัว)
    · ไม่มีตัวไหนมี put เลย → put_leg เป็น NaN · มีอย่างน้อย 1 ตัวถือ put → ตัวที่ไม่มีคิดเป็น 0"""
    pct = _as_float_array(pcts)
    n = pct.shape[0]
    put_idx = VALUE_KEYS.index("put_leg")
    has_puts = any(i.puts for i in items)
    totals = [np.zeros(n, dtype=float) for _ in VALUE_KEYS]
    factor = pct / 100.0
    for inputs in items:
        arrays = _curve_arrays(inputs, inputs.p0 * factor)
        for idx, arr in enumerate(arrays):
            if idx == put_idx and has_puts and not inputs.puts:
                continue
            totals[idx] += arr
    if not has_puts:
        totals[put_idx] = np.full(n, np.nan, dtype=float)
    data = {PCT: pct}
    data.update(zip(VALUE_KEYS, totals))
    return pd.DataFrame(data)


def goal_at(inputs: GoalInputs, price: float | None = None) -> dict[str, float | None]:
    """ค่าทุกเส้นที่ราคาเดียว (คำนวณแบบ scalar ไม่สร้าง DataFrame)
    · payoff_e / gap_e เป็น None เมื่อไม่มี Eₙ · put_leg เป็น None เมื่อไม่มี put"""
    x = inputs.spot if price is None else float(price)
    if not (math.isfinite(x) and x > 0.0):
        return {key: None for key in VALUE_KEYS}
    log = math.log(x / inputs.p0)
    goal = inputs.fix_c * log
    stock_leg = goal - inputs.leaps_shares * (x - inputs.p0)
    leaps_leg = 0.0
    cushion = 0.0
    for c in inputs.calls:
        leaps_leg += c.leaps_shares * (max(0.0, x - c.strike) - max(0.0, inputs.p0 - c.strike))
        cushion += c.leaps_shares * max(0.0, c.strike - x)
    put_raw = 0.0
    for p in inputs.puts:
        put_raw += p.put_shares * (max(0.0, p.strike - x) - max(0.0, p.strike - inputs.p0))
    put_leg = put_raw if inputs.puts else None
    payoff = goal + cushion + put_raw
    gap = payoff - goal
    if inputs.excess is None:
        payoff_e, gap_e = None, None
    else:
        payoff_e = payoff + inputs.excess
        gap_e = payoff_e - goal
    return {
        "goal": _finite(goal),
        "stock_leg": _finite(stock_leg),
        "leaps_leg": _finite(leaps_leg),
        "put_leg": None if put_leg is None else _finite(put_leg),
        "payoff": _finite(payoff),
        "payoff_e": None if payoff_e is None else _finite(payoff_e),
        "gap": _finite(gap),
        "gap_e": None if gap_e is None else _finite(gap_e),
    }


def summary(items: Sequence[GoalInputs]) -> dict[str, float | None]:
    """ค่าตอนนี้ (แต่ละตัวที่ราคาของตัวเอง) รวมกัน + น้ำหนักเทียบ Σ FIX_C · ขาดค่าตัวไหน → None"""
    if not items:
        raise ValueError("items must not be empty")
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
    nows = [goal_at(i) for i in items]
    for key in VALUE_KEYS:
        if key == "put_leg":
            out["put_leg"] = float(sum((now["put_leg"] or 0.0) for now in nows)) if has_puts else None
            continue
        values = [now[key] for now in nows]
        out[key] = None if any(v is None for v in values) else float(sum(values))
    return out


def overview_table(items: Sequence[GoalInputs]) -> pd.DataFrame:
    """ตารางสรุปทุกตัว (ค่าที่ราคาตอนนี้)"""
    has_puts = any(i.puts for i in items)
    rows = []
    for inputs in items:
        now = goal_at(inputs)
        leaps, put_w, cover = inputs.leaps_weight, inputs.put_weight, inputs.coverage
        row = {
            "ตัว": inputs.symbol, "หุ้นจริง": inputs.shares, "LEAPS": inputs.option_text(),
            "ราคาตอนนี้": inputs.spot, "P₀": inputs.p0, "ตอนนี้ % ของ P₀": inputs.pct_now, "FIX_C": inputs.fix_c,
            "ขาหุ้น %": inputs.stock_weight * 100,
            "ขา LEAPS %": None if leaps is None else leaps * 100,
        }
        if has_puts:
            row["ขา Put %"] = None if put_w is None else put_w * 100
        row.update({
            "ครอบคลุม %": None if cover is None else cover * 100,
            "Payoff ตอนนี้": now["payoff"], "เป้าตอนนี้": now["goal"], "ห่างจากเป้า": now["gap"],
            "Eₙ (bot)": inputs.excess, "Payoff + Eₙ ตอนนี้": now["payoff_e"], "ห่างจากเป้า + Eₙ": now["gap_e"],
        })
        rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- สมการ (ข้อความ)

def _fmt(value: float | None) -> str:
    return "—" if value is None else f"{value:+,.2f}"


def equation_text(inputs: GoalInputs, price: float | None = None) -> str:
    """สมการพร้อมค่าจริงแทนลงไป (ที่ราคา x = ราคาตอนนี้ ถ้าไม่ระบุ)"""
    x = inputs.spot if price is None else float(price)
    v = goal_at(inputs, x)
    log = math.log(x / inputs.p0)
    calls = "\n".join(f"  LEAPS      = {c.leaps_shares:g} หุ้น (Call K {c.strike:g}"
                      f"{'' if c.expiry is None else f' · หมด {c.expiry.isoformat()}'}"
                      f" · delta {'—' if c.delta is None else f'{c.delta:.4f}'})" for c in inputs.calls)
    puts = "\n".join(f"  Put        = {p.put_shares:g} หุ้น (Put K {p.strike:g}"
                     f"{'' if p.expiry is None else f' · หมด {p.expiry.isoformat()}'}"
                     f" · delta {'—' if p.delta is None else f'{p.delta:.4f}'})" for p in inputs.puts)
    leaps_terms = " + ".join(f"{c.leaps_shares:g} · [{max(0.0, x - c.strike):,.4g} − {max(0.0, inputs.p0 - c.strike):,.4g}]"
                             for c in inputs.calls) or "0"
    cushion_terms = " + ".join(f"{c.leaps_shares:g} · max(0, {c.strike:g} − {x:,.4g})"
                               for c in inputs.calls) or "0"
    put_terms = " + ".join(f"{p.put_shares:g} · [{max(0.0, p.strike - x):,.4g} − {max(0.0, p.strike - inputs.p0):,.4g}]"
                           for p in inputs.puts) or "0"
    leaps_w, put_w, cover = inputs.leaps_weight, inputs.put_weight, inputs.coverage
    delta_terms = " + ".join(f"{c.delta:.4f} · {c.leaps_shares:g}" for c in inputs.calls
                             if c.delta is not None) or "0"
    put_delta_terms = " + ".join(f"{p.delta:.4f} · {p.put_shares:g}" for p in inputs.puts
                                 if p.delta is not None) or "0"
    lines = [
        f"ตัวแปร ({inputs.symbol} · สถานะจริงล่าสุด)",
        f"  fix_c      = {inputs.fix_c:,.2f}   เป้า FIX_C ของ chain",
        f"  p0         = {inputs.p0:,.4g}   ราคาตั้งต้นของ chain",
        f"  spot       = {inputs.spot:,.4g}   ราคาตอนนี้",
        f"  shares     = {inputs.shares:,.2f}   หุ้นจริง",
        calls or "  LEAPS      = ไม่มี",
    ]
    if puts:
        lines.append(puts)
    lines += [
        "",
        "น้ำหนัก (วัดที่ spot)",
        f"  stock_weight = shares · spot / fix_c = {inputs.shares:,.2f} · {inputs.spot:,.4g} / {inputs.fix_c:,.0f}"
        f" = {inputs.stock_weight:.3f}",
        f"  leaps_weight = Σ delta · leaps_shares · spot / fix_c = ({delta_terms}) · {inputs.spot:,.4g} / "
        f"{inputs.fix_c:,.0f} = {'—' if leaps_w is None else f'{leaps_w:.3f}'}",
    ]
    if inputs.puts:
        lines += [
            f"  put_weight   = Σ delta · put_shares · spot / fix_c = ({put_delta_terms}) · {inputs.spot:,.4g} / "
            f"{inputs.fix_c:,.0f} = {'—' if put_w is None else f'{put_w:.3f}'}",
            f"  coverage     = stock_weight + leaps_weight + put_weight = {'—' if cover is None else f'{cover:.1%}'}",
        ]
    else:
        lines.append(f"  coverage     = stock_weight + leaps_weight = {'—' if cover is None else f'{cover:.1%}'}")
    lines += [
        "",
        f"เส้น (ที่ x = {x:,.4g} · ln(x / p0) = {log:+.6f})",
        f"  goal      = fix_c · ln(x / p0)  = {inputs.fix_c:,.0f} · {log:+.6f} = {v['goal']:+,.2f}",
        f"  stock_leg = fix_c · ln(x / p0) − L · (x − p0) = {v['goal']:+,.2f} − {inputs.leaps_shares:g} · ({x:,.4g} − {inputs.p0:,.4g}) = {v['stock_leg']:+,.2f}",
        f"  leaps_leg = Σ leaps_shares · [max(0, x − K) − max(0, p0 − K)] = {leaps_terms} = {v['leaps_leg']:+,.2f}",
    ]
    if inputs.puts:
        lines += [
            f"  put_leg   = Σ put_shares · [max(0, K − x) − max(0, K − p0)] = {put_terms} = {_fmt(v['put_leg'])}",
            f"  payoff    = fix_c · ln(x / p0) + Σ L · max(0, K − x) + put_leg = {v['goal']:+,.2f} + ({cushion_terms}) + ({_fmt(v['put_leg'])}) = {v['payoff']:+,.2f}",
        ]
    else:
        lines.append(
            f"  payoff    = fix_c · ln(x / p0) + Σ L · max(0, K − x) = {v['goal']:+,.2f} + ({cushion_terms}) = {v['payoff']:+,.2f}"
        )
    lines += [
        f"  gap       = payoff − goal = {v['gap']:+,.2f}",
        f"  excess    = Eₙ สะสมของ bot (chain) = {_fmt(inputs.excess)}",
        f"  payoff_e  = payoff + excess = {_fmt(v['payoff_e'])}",
        f"  gap_e     = payoff_e − goal = {_fmt(v['gap_e'])}",
        "",
        "LEAPS ที่เป้าต้องการ ณ p0 = (fix_c − shares · spot) / p0 = "
        f"({inputs.fix_c:,.0f} − {inputs.stock_value:,.2f}) / {inputs.p0:,.4g} = {inputs.needed_leaps_shares:,.1f} หุ้น"
        f" · ถืออยู่ {inputs.leaps_shares:g} หุ้น",
    ]
    return "\n".join(lines)


def portfolio_equation_text(items: Sequence[GoalInputs]) -> str:
    """สมการรวมพอร์ต + ค่าตอนนี้ของแต่ละตัวและผลรวม"""
    total = summary(items)
    has_puts = any(i.puts for i in items)
    width = max([len(i.symbol) for i in items] + [3])
    rows = [f"  {i.symbol:<{width}}  payoff {v['payoff']:+,.2f} · goal {v['goal']:+,.2f} · gap {v['gap']:+,.2f}"
            f" · excess {_fmt(i.excess)} · payoff_e {_fmt(v['payoff_e'])} · gap_e {_fmt(v['gap_e'])}"
            f"   (ตอนนี้ {i.pct_now:.1f}% ของ P₀)"
            for i, v in ((i, goal_at(i)) for i in items)]
    payoff_formula = ("Σ [fix_c_i · ln(x_i / p0_i) + Σ L · max(0, K − x_i) + put_leg_i]" if has_puts
                      else "Σ [fix_c_i · ln(x_i / p0_i) + Σ L · max(0, K − x_i)]")
    return "\n".join([
        f"รวมพอร์ต ({len(items)} ตัว) — แต่ละตัวใช้ fix_c, p0, หุ้น, LEAPS{', Put' if has_puts else ''} และ excess ของตัวเอง",
        "แกน: x_i = p0_i · pct / 100  (สมมติทุกตัวขยับ % ของ P₀ เท่ากัน)",
        "ตอนนี้ (เทียบเท่า) pct* = 100 · exp(Σ fix_c_i · ln(pct_i / 100) / Σ fix_c_i) = "
        f"{portfolio_pct_now(items):.2f}%  (goal_รวม(pct*) = ผลรวม goal ตอนนี้)",
        f"  goal_รวม(pct)     = Σ fix_c_i · ln(pct / 100) = {total['fix_c']:,.0f} · ln(pct / 100)",
        f"  payoff_รวม(pct)   = {payoff_formula}",
        f"  payoff_e_รวม(pct) = payoff_รวม(pct) + Σ excess_i = payoff_รวม(pct) {_fmt(total['excess'])}",
        "  gap_รวม = payoff_รวม − goal_รวม · gap_e_รวม = payoff_e_รวม − goal_รวม",
        "",
        "ค่าตอนนี้ (แต่ละตัวที่ราคาตอนนี้ของตัวเอง)",
        *rows,
        f"  {'รวม':<{width}}  payoff {total['payoff']:+,.2f} · goal {total['goal']:+,.2f} · gap {total['gap']:+,.2f}"
        f" · excess {_fmt(total['excess'])} · payoff_e {_fmt(total['payoff_e'])} · gap_e {_fmt(total['gap_e'])}",
    ])


# ---------------------------------------------------------------- กราฟ (Plotly)

@dataclass(frozen=True)
class Axis:
    """แกน x ของกราฟ: คอลัมน์, ชื่อ, ปลายขวา, จุดเริ่มพอดีแกน y และเส้นตั้ง"""
    col: str
    title: str
    hover: str
    x_max: float
    y_fit_from: float
    marks: tuple[tuple[float, str, str, bool], ...] = ()       # (x, ป้าย, dash, เข้ม)
    suffix: str = ""


def symbol_axis(inputs: GoalInputs) -> Axis:
    if not inputs.puts:
        marks = tuple((c.strike, f"K {c.strike:g}", "dot", False) for c in inputs.calls)
    else:
        kinds: dict[float, list[str]] = {}
        for c in inputs.calls:
            tags = kinds.setdefault(c.strike, [])
            if "C" not in tags:
                tags.append("C")
        for p in inputs.puts:
            tags = kinds.setdefault(p.strike, [])
            if "P" not in tags:
                tags.append("P")
        marks = tuple((strike, f"K {strike:g} ({'+'.join(tags)})", "dot", False)
                      for strike, tags in kinds.items())
    marks += ((inputs.p0, f"P₀ {inputs.p0:,.4g}", "dash", False),
              (inputs.spot, f"ตอนนี้ {inputs.spot:,.4g}", "solid", True))
    return Axis(PRICE, "ราคาหุ้น x (USD)", "ราคา <b>%{x:,.2f}</b> USD", inputs.p0 * RANGE_HI,
                inputs.p0 * Y_FIT_FROM, marks)


def portfolio_axis(items: Sequence[GoalInputs]) -> Axis:
    now = portfolio_pct_now(items)
    return Axis(PCT, "% ของ P₀ (สมมติทุกตัวขยับ % ของ P₀ เท่ากัน)", "<b>%{x:.1f}%</b> ของ P₀ ทุกตัว",
                RANGE_HI * 100.0, Y_FIT_FROM * 100.0,
                ((100.0, "P₀ (100%)", "dash", False), (now, f"ตอนนี้ {now:.1f}%", "solid", True)), "%")


def _rgba(hex_color: str, alpha: float) -> str:
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha})"


def _y_range(x: np.ndarray, series: Sequence[np.ndarray], x_from: float) -> list[float]:
    """พอดีกับค่าตั้งแต่ x_from (รวม 0 เสมอ) + ขอบ 8% · ซ้ายกว่านั้นเส้นออกนอกกรอบ (ปุ่ม Autoscale ดูทั้งหมด)"""
    mask = x >= x_from
    use_mask = bool(mask.any())
    lo, hi = 0.0, 0.0
    for y in series:
        arr = np.asarray(y, dtype=float)
        if use_mask:
            arr = arr[mask]
        finite = arr[np.isfinite(arr)]
        if finite.size:
            lo = min(lo, float(finite.min()))
            hi = max(hi, float(finite.max()))
    pad = (hi - lo) * 0.08 or 1.0
    return [lo - pad, hi + pad]


def _layout(tok: dict, axis: Axis, *, height: int, title: str | None, subtitle: str | None, y_title: str,
            y_range: list[float]) -> dict:
    text = dict(color=tok["text_secondary"], family=FONT_FAMILY, size=12)
    layout = dict(
        height=height,
        margin=dict(l=ALIGNED_MARGIN_L, r=ALIGNED_MARGIN_R, t=118 if title else 72,
                    b=ALIGNED_MARGIN_B, autoexpand=False),
        paper_bgcolor=tok["surface"], plot_bgcolor=tok["surface"],
        font=dict(family=FONT_FAMILY, size=13, color=tok["text_secondary"]),
        hovermode="x unified", hoverdistance=-1,
        hoverlabel=dict(bgcolor=tok["tooltip"], bordercolor=tok["grid"], namelength=-1, align="left",
                        font=dict(family=FONT_FAMILY, size=13, color=tok["text_primary"])),
        legend=dict(orientation="h", x=0, xanchor="left", y=1.02, yanchor="bottom", traceorder="normal",
                    itemclick="toggle", itemdoubleclick="toggleothers", bgcolor="rgba(0,0,0,0)",
                    font=dict(family=FONT_FAMILY, size=13, color=tok["text_primary"])),
        xaxis=dict(title=dict(text=axis.title, font=text), tickfont=text, automargin=False,
                   range=[0.0, axis.x_max], ticksuffix=axis.suffix, showgrid=False, zeroline=False,
                   showline=True, linecolor=tok["axis"], ticks="outside", tickcolor=tok["axis"], ticklen=4,
                   hoverformat=",.2f", showspikes=True, spikemode="across", spikesnap="cursor",
                   spikethickness=1, spikedash="solid", spikecolor=tok["axis"],
                   unifiedhovertitle=dict(text=axis.hover)),
        yaxis=dict(title=dict(text=y_title, font=text), tickfont=text, automargin=False, range=y_range,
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
    """เส้นตั้ง (strike จุด · P₀ เส้นประสีแดงอ่อนมาก · ตอนนี้ ทึบ) + ป้ายด้านในขอบบน"""
    label = dict(yanchor="top", font=dict(family=FONT_FAMILY, size=12, color=tok["text_secondary"]))
    p0_color = _rgba(STATUS["critical"], P0_LINE_ALPHA)
    for x, text, dash, strong in axis.marks:
        if 0 <= x <= axis.x_max:
            color = p0_color if text.startswith("P₀") else (tok["axis"] if strong else tok["grid"])
            fig.add_vline(x=x, line=dict(color=color, width=1, dash=dash),
                          annotation=dict(text=text, **label), annotation_position="top right")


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


def shown_keys(df: pd.DataFrame) -> tuple[str, ...]:
    """เส้นที่เปิดตอนเริ่ม: เป้า + Payoff + Eₙ · ไม่มี Eₙ → เป้า + Payoff"""
    return SHOWN if df["payoff_e"].notna().any() else ("goal", "payoff")


def goal_figure(df: pd.DataFrame, axis: Axis, *, now: tuple[float, dict] | None = None, theme: str | None = None,
                title: str | None = None, subtitle: str | None = None, height: int = 560) -> go.Figure:
    """เป้า (ประ) · ขาหุ้น · ขา LEAPS · ขา Put (เมื่อมี put) · Payoff (หนา) · Payoff + Eₙ
    · ตอนเริ่มเปิดเฉพาะเป้ากับ Payoff + Eₙ (ที่เหลือคลิก legend)
    · แถบจางระหว่าง Payoff กับ Payoff + Eₙ = Eₙ (ซ่อน/โชว์พร้อมเส้น Payoff)
    · now = (x, ค่าจาก goal_at) → จุดและป้ายค่าตอนนี้ (ตัวเดียว)"""
    tok = theme_tokens(theme)
    blue = tok["series"][0]
    styles = {"goal": dict(color=tok["text_secondary"], width=LINE["reference"] + 0.5, dash=REFERENCE_DASH),
              "stock_leg": dict(color=tok["series"][2], width=LINE["excess"] + 0.5),
              "leaps_leg": dict(color=tok["series"][1], width=LINE["excess"] + 0.5),
              "put_leg": dict(color=tok["series"][6], width=LINE["excess"] + 0.5),
              "payoff": dict(color=tok["text_primary"], width=LINE["total"] + 2.0),
              "payoff_e": dict(color=blue, width=LINE["total"] + 1.0)}
    has_e = bool(df["payoff_e"].notna().any())
    has_put = bool("put_leg" in df and df["put_leg"].notna().any())
    keys = [k for k in LINE_KEYS if (k != "payoff_e" or has_e) and (k != "put_leg" or has_put)]
    shown = shown_keys(df)
    x = df[axis.col].to_numpy(dtype=float)
    fig = go.Figure()
    for rank, key in enumerate(keys):
        fig.add_trace(go.Scatter(x=x, y=df[key], name=NAMES[key], mode="lines", line=styles[key],
                                 visible=True if key in shown else "legendonly", legendrank=1000 + rank,
                                 legendgroup="payoff" if key == "payoff" else key,
                                 hovertemplate=f"<b>%{{y:,.2f}}</b> USD  {NAMES[key]}<extra></extra>"))
    if has_e and len(x):                       # แถบ Eₙ อยู่กลุ่มเดียวกับเส้น Payoff (คลิก legend แล้วซ่อน/โชว์พร้อมกัน)
        fig.add_trace(go.Scatter(x=np.concatenate([x, x[::-1]]),
                                 y=np.concatenate([df["payoff_e"].to_numpy(dtype=float),
                                                   df["payoff"].to_numpy(dtype=float)[::-1]]),
                                 name="แถบ Eₙ", mode="lines", fill="toself", fillcolor=_rgba(blue, BAND_ALPHA),
                                 line=dict(width=0), hoverinfo="skip", showlegend=False, legendgroup="payoff",
                                 visible=True if "payoff" in shown else "legendonly"))
    y_range = _y_range(x, [df[k].to_numpy(dtype=float) for k in keys], axis.y_fit_from)
    _marks(fig, tok, axis)
    if now is not None:
        at, values = now
        key = "payoff_e" if has_e and values.get("payoff_e") is not None else "payoff"
        y_val = values.get(key)
        gap_val = values.get("gap_e" if key == "payoff_e" else "gap")
        goal_val = values.get("goal")
        if y_val is not None and gap_val is not None and goal_val is not None:
            fig.add_trace(go.Scatter(x=[at], y=[y_val], mode="markers", showlegend=False, hoverinfo="skip",
                                     marker=dict(size=10, color=tok["surface"],
                                                 line=dict(color=styles[key]["color"], width=2))))
            fig.add_annotation(x=at, y=y_val, text=(f"ตอนนี้: {CHIP[key]} <b>{y_val:+,.0f}</b> · "
                                                    f"เป้า {goal_val:+,.0f} · ห่าง {gap_val:+,.0f}"),
                               showarrow=True, arrowhead=0, arrowwidth=1, arrowcolor=tok["axis"], ax=120, ay=84,
                               bgcolor=tok["tooltip"], bordercolor=tok["grid"], borderwidth=1, borderpad=3,
                               font=dict(family=FONT_FAMILY, size=12, color=tok["text_primary"]))
    fig.update_layout(**_layout(tok, axis, height=height, title=title, subtitle=subtitle, y_title="USD (model)",
                                y_range=y_range))
    if not df.empty:
        ends = [(SHORT[k], float(df[k].iloc[-1])) for k in shown if math.isfinite(float(df[k].iloc[-1]))]
        spacing = (y_range[1] - y_range[0]) * 0.06
        for (label, value), y in zip(ends, _spread([v for _, v in ends], spacing)):
            fig.add_annotation(x=axis.x_max, y=y, text=f"{label} <b>{value:+,.0f}</b>", showarrow=False,
                               xanchor="left", xshift=8,
                               font=dict(family=FONT_FAMILY, size=12, color=tok["text_primary"]))
    return fig


def gap_figure(df: pd.DataFrame, axis: Axis, *, theme: str | None = None, height: int = 340) -> go.Figure:
    """ห่างจากเป้า = Payoff − เป้า และ Payoff + Eₙ − เป้า · เส้น 0 = เป้า · โซนจาง ▲ เหนือเป้า / ▼ ใต้เป้า
    · ตอนเริ่มเปิดเฉพาะ ห่างจากเป้า + Eₙ (ไม่มี Eₙ → ห่างจากเป้า) · อีกเส้นคลิก legend"""
    tok = theme_tokens(theme)
    x = df[axis.col].to_numpy(dtype=float)
    keys = ["gap"] + (["gap_e"] if df["gap_e"].notna().any() else [])
    shown = GAP_SHOWN if len(keys) > 1 else "gap"
    styles = {"gap": dict(color=tok["text_primary"], width=LINE["total"] + 0.5),
              "gap_e": dict(color=tok["series"][0], width=LINE["excess"] + 1.0)}
    fig = go.Figure()
    for key in keys:
        fig.add_trace(go.Scatter(x=x, y=df[key], name=NAMES[key], mode="lines", showlegend=len(keys) > 1,
                                 line=styles[key], visible=True if key == shown else "legendonly",
                                 hovertemplate=f"<b>%{{y:,.2f}}</b> USD  {NAMES[key]}<extra></extra>"))
    y_range = _y_range(x, [df[k].to_numpy(dtype=float) for k in keys], axis.y_fit_from)
    _marks(fig, tok, axis)
    for y0, y1, color, text, anchor, shift in ((0, y_range[1], STATUS["good"], "▲ เหนือเป้า", "bottom", 2),
                                               (y_range[0], 0, STATUS["critical"], "▼ ใต้เป้า", "top", -2)):
        if y1 > y0:
            fig.add_hrect(y0=y0, y1=y1, fillcolor=_rgba(color, ZONE_ALPHA), line_width=0, layer="below")
            fig.add_annotation(xref="paper", x=0.005, y=0, yanchor=anchor, xanchor="left", yshift=shift,
                               text=text, showarrow=False,
                               font=dict(family=FONT_FAMILY, size=11, color=tok["text_secondary"]))
    layout = _layout(tok, axis, height=height, title=None, subtitle=None, y_title="ห่างจากเป้า (USD)",
                     y_range=y_range)
    layout["margin"] = dict(l=ALIGNED_MARGIN_L, r=ALIGNED_MARGIN_R, t=56 if len(keys) > 1 else 24,
                            b=ALIGNED_MARGIN_B, autoexpand=False)
    fig.update_layout(**layout)
    return fig


# ---------------------------------------------------------------- กราฟเวลา: Eₙ เทียบต้นทุน option (ev) และ Cash Burn

TIME = "time"
DAY = pd.Timedelta(days=1)
MIN_SPAN = pd.Timedelta(hours=1)        # chain เพิ่งเริ่มไม่ถึง 1 ชม. → ยังไม่หาค่าเฉลี่ยต่อวัน
HORIZON = pd.Timedelta(days=365)         # ไม่มีวันหมดอายุ option → ต่อเส้นเฉลี่ยไม่เกิน 1 ปี
MAX_PROJECT_DAYS = 36500.0               # วันคืนทุนไกลกว่า 100 ปี = ไม่บอกวันที่
COVERED_LEAD = 0.25                      # ไม่มีจุดให้ชน → ต่อเส้นเฉลี่ยอีก 25% ของช่วงที่ผ่านมา
PROJECT_POINTS = 61
EXPIRY_ZONE, EXPIRY_HOUR = "America/New_York", 16
CASH_KEYS = ("trend", "ev_cost", "cash_burn", "burn_now")
CASH_SHORT = {"trend": "เฉลี่ย", "ev_cost": "ต้นทุน ev", "cash_burn": "Cash Burn"}   # ป้ายปลายกราฟ
BURN_NOW_WIDTH, BURN_NOW_SIZE = 0.75, 5   # Cash Burn ตอนนี้ รายวัน: ขั้นเทาบางมาก (ใต้เส้นแดง) + จุดแดงเมื่อขั้นเปลี่ยน
                                          # ค่าเริ่มต้นปิด (legendonly) · คลิก legend เปิดทั้งเส้นและจุด
MARK_CHAR, MARK_ROW = 0.008, 16      # ป้ายเส้นตั้ง: ความกว้างโดยประมาณต่อตัวอักษร (สัดส่วนแกน x) · ระยะเลื่อนลงต่อแถว (px)
TREND_GREEN = {"light": "#006400", "dark": "#1b7a34"}   # เส้น Eₙ เฉลี่ย = เขียวเข้ม · คอนทราสต์กับพื้น ≥ 3:1 ทั้งสองธีม
CASH_CONFIG = dict(CHART_CONFIG, toImageButtonOptions=dict(CHART_CONFIG["toImageButtonOptions"], filename="goal_cash"))


def _utc(value) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def _expiry_close(expiry: date) -> pd.Timestamp:
    """option หมดอายุ 16:00 เวลา New York ของวันหมดอายุ (เป็น UTC)"""
    return (pd.Timestamp(expiry).tz_localize(EXPIRY_ZONE) + pd.Timedelta(hours=EXPIRY_HOUR)).tz_convert("UTC")


def first_expiry(items: Sequence[GoalInputs]) -> pd.Timestamp | None:
    """เวลาหมดอายุ (UTC) ของ option (call/put) ที่หมดอายุเร็วสุดในทุกตัว · ไม่มีวันหมดอายุเลย → None"""
    expiries = [c.expiry for i in items for c in i.calls if c.expiry is not None]
    expiries += [p.expiry for i in items for p in i.puts if p.expiry is not None]
    return _expiry_close(min(expiries)) if expiries else None


def _chain_step_series(inputs: GoalInputs) -> tuple[list[pd.Timestamp], np.ndarray, np.ndarray]:
    """จุดขั้นบันไดของ chain แบบเบา (ไม่สร้าง DataFrame): เวลา UTC เรียงแล้ว (ซ้ำใช้ค่าหลังสุด) + actual + excess"""
    by_time: dict[pd.Timestamp, tuple[float, float]] = {}
    if inputs.t0 is not None:
        by_time[_utc(inputs.t0)] = (0.0, 0.0)
    for at, actual, excess in inputs.fills:
        by_time[_utc(at)] = (float(actual), float(excess))
    if not by_time:
        empty = np.empty(0, dtype=float)
        return [], empty, empty
    times = sorted(by_time)
    actuals = np.fromiter((by_time[t][0] for t in times), dtype=float, count=len(times))
    excesses = np.fromiter((by_time[t][1] for t in times), dtype=float, count=len(times))
    return times, actuals, excesses


def cash_timeline(items: Sequence[GoalInputs], now) -> pd.DataFrame:
    """เวลารวมของทุกตัว (ค่าล่าสุดของแต่ละตัวที่ ≤ t · 0 ก่อน t0) → excess = Σ Eᵢ · actual = Σ Aᵢ ·
    cash_burn = min(0, ค่าต่ำสุดสะสมของ actual) + จุดสุดท้ายที่ now · ไม่มีข้อมูลเวลาเลย → DataFrame ว่าง"""
    columns = [TIME, "excess", "actual", "cash_burn", "cash_burn_now"]
    per_symbol = [series for series in (_chain_step_series(i) for i in items) if series[0]]
    if not per_symbol:
        return pd.DataFrame(columns=columns)
    all_times = sorted({t for times, _, _ in per_symbol for t in times})
    now_utc = _utc(now)
    if all_times[-1] < now_utc:
        all_times.append(now_utc)
    grid_ns = pd.DatetimeIndex(all_times).asi8
    total_actual = np.zeros(len(all_times), dtype=float)
    total_excess = np.zeros(len(all_times), dtype=float)
    for times, actuals, excesses in per_symbol:
        src_ns = pd.DatetimeIndex(times).asi8
        pos = np.searchsorted(src_ns, grid_ns, side="right") - 1
        valid = pos >= 0
        if valid.any():
            idx = pos[valid]
            total_actual[valid] += actuals[idx]
            total_excess[valid] += excesses[idx]
    cash_burn = np.minimum(0.0, np.minimum.accumulate(total_actual))
    cash_burn_now = np.minimum(0.0, total_actual)
    return pd.DataFrame({
        TIME: pd.DatetimeIndex(all_times),
        "excess": total_excess,
        "actual": total_actual,
        "cash_burn": cash_burn,
        "cash_burn_now": cash_burn_now,
    })


def daily_burn(df: pd.DataFrame) -> pd.DataFrame:
    """Cash Burn ตอนนี้ รายวัน (1 วัน 1 ขั้น): เวลา = จุดเริ่ม (t0) · ทุก 00:00 UTC หลังจุดเริ่ม (= ปิดวันก่อนหน้า)
    · จุดสุดท้าย (ตอนนี้) · ค่า = cash_burn_now ล่าสุดที่ ≤ เวลานั้น (ค่าระหว่างวันที่ไม่ใช่ปิดวันไม่โชว์)"""
    if df.empty:
        return pd.DataFrame(columns=[TIME, "cash_burn_now"])
    times = pd.DatetimeIndex(pd.to_datetime(df[TIME], utc=True))
    start, end = times[0], times[-1]
    grid = pd.DatetimeIndex(sorted({start, *pd.date_range(start.floor("D") + DAY, end, freq="D"), end}))
    pos = np.searchsorted(times.asi8, grid.asi8, side="right") - 1
    src = df["cash_burn_now"].to_numpy(dtype=float)
    values = np.where(pos >= 0, src[np.maximum(pos, 0)], np.nan)
    return pd.DataFrame({TIME: grid, "cash_burn_now": values})


def step_changes(daily: pd.DataFrame) -> pd.DataFrame:
    """จุดที่ขั้นรายวันเปลี่ยนค่า (ต่างจากจุดก่อนหน้า > 0.005 USD) → จุดแดง · จุดแรก (t0) ไม่นับ"""
    if daily.empty:
        return pd.DataFrame(columns=[TIME, "cash_burn_now"])
    values = daily["cash_burn_now"].to_numpy(dtype=float)
    changed = np.zeros(len(values), dtype=bool)
    if len(values) > 1:
        changed[1:] = np.abs(np.diff(values)) > 0.005
    return daily.loc[changed, [TIME, "cash_burn_now"]].reset_index(drop=True)


@dataclass(frozen=True)
class ChainPace:
    """Eₙ เฉลี่ยต่อวันของ chain ตั้งแต่ t0 (P₀) ถึง now"""
    symbol: str
    t0: pd.Timestamp | None
    t0_source: str | None
    excess: float                  # Eₙ ของ fill ล่าสุด (ยังไม่มี fill = 0)
    days: float | None             # วันปฏิทินตั้งแต่ t0
    per_day: float | None          # excess / days · chain เพิ่งเริ่ม < 1 ชม. → None


def chain_pace(inputs: GoalInputs, now) -> ChainPace:
    _, _, excesses = _chain_step_series(inputs)
    excess = float(excesses[-1]) if excesses.size else 0.0
    if inputs.t0 is None:
        return ChainPace(inputs.symbol, None, None, excess, None, None)
    t0 = _utc(inputs.t0)
    span = _utc(now) - t0
    days = span / DAY
    return ChainPace(inputs.symbol, t0, inputs.t0_source, excess, days, excess / days if span >= MIN_SPAN else None)


def cash_summary(items: Sequence[GoalInputs], now, *, to_expiry: bool = False,
                 timeline: pd.DataFrame | None = None) -> dict:
    """ค่าของกราฟเวลา: Eₙ ตอนนี้ · Eₙ เฉลี่ยต่อวัน (Σ ของแต่ละตัว) · ต้นทุน ev · Cash Burn ลึกสุด · วันคืนทุน ev
    · status: covered (Eₙ ≥ ต้นทุนแล้ว) · projected · after_expiry / after_horizon (ไม่ทัน) · never · None (ไม่มีต้นทุน)
    · to_expiry (สวิตช์ในหน้าเว็บ เปิดเป็นค่าเริ่มต้น · False = ต่อถึงวันคืนทุน): ต่อเส้นเฉลี่ยจน option หมดอายุเร็วสุด
      (end = expiry) ไม่เปลี่ยน status / วันคืนทุน · ไม่มีวันหมดอายุ หรือหมดอายุแล้ว หรือไม่มีค่าเฉลี่ย → ต่อเส้นแบบเดิม
    · timeline: ส่งผลจาก cash_timeline ที่คำนวณไว้แล้วเพื่อไม่ต้องสร้างซ้ำ"""
    now = _utc(now)
    paces = [chain_pace(i, now) for i in items]
    df = cash_timeline(items, now) if timeline is None else timeline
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
    timed = [p for p in paces if p.t0 is not None]
    t0 = min((p.t0 for p in timed), default=None)
    per_day = (None if not timed or any(p.per_day is None for p in timed)
               else float(sum(p.per_day for p in timed)))
    excess = None if df.empty else float(df["excess"].iloc[-1])
    cash_burn = None if df.empty else float(df["cash_burn"].iloc[-1])      # ค่าต่ำสุดสะสม → ตัวสุดท้าย = ลึกสุด
    cash_burn_now = None if df.empty else float(df["cash_burn_now"].iloc[-1])      # min(0, Σ Aₙ ล่าสุด)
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
            breakeven = ((now + pd.Timedelta(days=need)).round("s")
                         if math.isfinite(need) and need <= MAX_PROJECT_DAYS else None)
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
            end, extended = expiry, True           # ทั้งก่อนและหลังวันคืนทุน · Ē ≤ 0 ก็ต่อ (เห็นว่าไม่ทัน)
    return {"now": now, "t0": t0, "end": end, "days": None if t0 is None else (now - t0) / DAY,
            "excess": excess, "per_day": per_day, "ev_cost": ev_cost, "cash_burn": cash_burn,
            "cash_burn_now": cash_burn_now, "breakeven": breakeven, "status": status, "expiry": expiry,
            "to_expiry": extended, "paces": paces, "notes": notes}


def trend_value(summary: dict, at) -> float:
    """เส้นเฉลี่ย ณ เวลา at = Σ Ēᵢ · max(0, at − t0ᵢ) (วัน) · ที่ now = Eₙ ตอนนี้"""
    at = _utc(at)
    return float(sum(p.per_day * max(0.0, (at - p.t0) / DAY) for p in summary["paces"]
                     if p.t0 is not None and p.per_day is not None))


def trend_points(summary: dict, times: Iterable) -> tuple[list, list, list, list] | None:
    """(x, y) ของเส้นเฉลี่ยช่วงที่ผ่านมา (t0 → now) และช่วงคาด (now → end) · ไม่มีค่าเฉลี่ย → None"""
    if summary["per_day"] is None or summary["t0"] is None:
        return None
    now, end = summary["now"], summary["end"]
    starts = [p.t0 for p in summary["paces"] if p.t0 is not None]
    past = sorted({_utc(t) for t in times if summary["t0"] <= _utc(t) <= now} | set(starts) | {now})
    future = list(pd.date_range(now, end, periods=PROJECT_POINTS)) if end > now else []
    return (past, [trend_value(summary, t) for t in past], future, [trend_value(summary, t) for t in future])


def _above_zero(xs: Sequence, ys: Sequence[float]) -> tuple[list, list]:
    """ส่วนที่ > 0 ของเส้นตรงเป็นท่อน (ต่ำกว่า 0 → 0) · เติมจุดตัดแกน 0 ระหว่างจุด เพื่อให้พื้นไม่ล้นข้ามเส้น"""
    out_x, out_y = [], []
    for n, (at, value) in enumerate(zip(xs, ys)):
        if n and (ys[n - 1] > 0) != (value > 0) and ys[n - 1] != value and 0 not in (ys[n - 1], value):
            prev = xs[n - 1]
            out_x.append(prev + (at - prev) * (ys[n - 1] / (ys[n - 1] - value)))
            out_y.append(0.0)
        out_x.append(at)
        out_y.append(max(0.0, float(value)))
    return out_x, out_y


def breakeven_text(summary: dict) -> str:
    """วันคืนทุน ev เป็นข้อความ (ใช้ทั้ง subtitle และสมการ)"""
    status, when, expiry = summary["status"], summary["breakeven"], summary["expiry"]
    day = (lambda t: t.strftime("%Y-%m-%d"))
    if status is None:
        return "— (ไม่มีต้นทุน ev)"
    if status == "covered":
        return "Eₙ ครอบคลุมต้นทุน ev แล้ว"
    if status == "never":
        return "ยังคาดไม่ได้ (ไม่มี Eₙ เฉลี่ยต่อวันที่เป็นบวก)"
    left = "" if when is None else f"คาด {day(when)} (อีก {(when - summary['now']) / DAY:,.0f} วัน)"
    if status == "projected":
        return left
    limit = (f"LEAPS หมดอายุ {day(expiry)}" if status == "after_expiry" else "1 ปี")
    return f"{left} — ไม่ทัน{limit}" if left else f"ไม่ทัน{limit}"


def cash_figure(df: pd.DataFrame, summary: dict, *, theme: str | None = None,
                title: str | None = None, subtitle: str | None = None, height: int = 520) -> go.Figure:
    """4 เส้นตามเวลา: Eₙ เฉลี่ยต่อวัน (เขียวเข้ม · ทึบถึงตอนนี้ + พื้นเขียวจางส่วนที่ > 0 แล้วประไปอนาคต)
    · ต้นทุน option ev (แนวนอนฝั่งบวก)
    · Cash Burn สะสม (แดง ขั้นบันได ≤ 0) · Cash Burn ตอนนี้ รายวัน (ขั้นบันไดเทาบางมาก = min(0, Σ Aₙ) ปิดวัน UTC
    + จุดแดงทุกครั้งที่ขั้นเปลี่ยน · ค่าเริ่มต้นปิด คลิก legend เพื่อเปิด)
    · เส้นตั้ง t0 / ตอนนี้ / คืนทุน ev / LEAPS หมดอายุ (เมื่อเปิดสวิตช์ to_expiry)"""
    tok = theme_tokens(theme)
    colors = {"trend": TREND_GREEN["dark" if theme == "dark" else "light"], "ev_cost": tok["text_secondary"],
              "cash_burn": STATUS["critical"], "burn_now": tok["text_secondary"]}
    per_day = summary["per_day"]
    names = {"trend": ("Eₙ เฉลี่ยต่อวัน" if per_day is None else f"Eₙ เฉลี่ย {per_day:,.2f} USD/วัน") + " (ตั้งแต่ t0 P₀)",
             "ev_cost": "ต้นทุน option (ev ไม่คิด intrinsic)", "cash_burn": "Cash Burn สะสม (Aₙ ต่ำสุด, ≤ 0)",
             "burn_now": "Cash Burn ตอนนี้ รายวัน (Aₙ ปิดวัน UTC, ≤ 0)"}
    x = pd.to_datetime(df[TIME], utc=True)
    trend = trend_points(summary, x)
    future = trend[2] if trend else []
    grid = sorted(set(x) | set(future))
    x_end = max([*grid, summary["end"]])
    fig = go.Figure()

    def line(key, xs, ys, rank, mode="lines", **style):
        fig.add_trace(go.Scatter(x=xs, y=ys, name=names[key], mode=mode, legendrank=1000 + rank,
                                 legendgroup=key, hovertemplate=f"<b>%{{y:,.2f}}</b> USD  {names[key]}<extra></extra>",
                                 **style))

    if trend:
        fill_x, fill_y = _above_zero(trend[0], trend[1])          # พื้นเขียว t0 (P₀) → ตอนนี้ เฉพาะส่วนที่ > 0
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
    ev = summary["ev_cost"]
    if ev is not None:
        line("ev_cost", grid, [ev] * len(grid), 2,
             line=dict(color=colors["ev_cost"], width=LINE["reference"] + 1.0, dash=REFERENCE_DASH))
    daily = daily_burn(df) if "cash_burn_now" in df else None      # ขั้นเทา 1 วัน 1 ขั้น
    if daily is not None:                    # เส้นเทาวาดก่อนเส้นแดง → ช่วงที่ทับกัน เส้นแดงอยู่บน · ค่าเริ่มต้นปิด
        line("burn_now", daily[TIME], daily["cash_burn_now"], 4, visible="legendonly",
             line=dict(color=colors["burn_now"], width=BURN_NOW_WIDTH, shape="hv"))
    line("cash_burn", x, df["cash_burn"], 3, fill="tozeroy", fillcolor=_rgba(colors["cash_burn"], ZONE_ALPHA * 2),
         line=dict(color=colors["cash_burn"], width=LINE["total"], shape="hv"))
    changes = step_changes(daily) if daily is not None else None
    if changes is not None and not changes.empty:   # จุดแดงทุกครั้งที่ขั้นเปลี่ยน · วาดบนสุด (ไม่โดนเส้น/พื้นแดงทับ)
        fig.add_trace(go.Scatter(x=changes[TIME], y=changes["cash_burn_now"], mode="markers",
                                 marker=dict(color=STATUS["critical"], size=BURN_NOW_SIZE, line=dict(width=0)),
                                 legendgroup="burn_now", showlegend=False, hoverinfo="skip",
                                 visible="legendonly", name=f"{names['burn_now']} · จุดเปลี่ยน"))   # เปิดพร้อมเส้นเทา

    values = [0.0, *df["cash_burn"], *(trend[1] + trend[3] if trend else []),
              *([ev] if ev is not None else [])]
    finite = [float(v) for v in values if np.isfinite(v)]
    lo, hi = min(finite), max(finite)
    pad = (hi - lo) * 0.08 or 1.0
    y_range = [lo - pad, hi + pad]
    label_font = dict(family=FONT_FAMILY, size=12, color=tok["text_secondary"])
    marks = [(summary["t0"], "t0 · P₀", "dash", False), (summary["now"], "ตอนนี้", "solid", True)]
    if summary["status"] == "projected":
        marks.append((summary["breakeven"], f"คืนทุน ev {summary['breakeven']:%Y-%m-%d}", "dot", True))
    if summary.get("to_expiry"):
        marks.append((summary["expiry"], f"LEAPS หมดอายุ {summary['expiry']:%Y-%m-%d}", "dashdot", True))
    left = summary["t0"] if summary["t0"] is not None else x.iloc[0]
    width = x_end - left
    rows: list[list[tuple[float, float]]] = []          # ป้ายที่ชนกัน (เช่น t0 กับตอนนี้ เมื่อต่อเส้นยาว) → แถวถัดลงไป
    for at, text, dash, strong in marks:
        if at is None:
            continue
        right = at >= x_end                  # เส้นที่ขอบขวา (คืนทุน = ปลายกราฟ) → ป้ายอยู่ซ้ายเส้น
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
    if summary["status"] == "projected":
        fig.add_trace(go.Scatter(x=[summary["breakeven"]], y=[ev], mode="markers", showlegend=False,
                                 hoverinfo="skip", marker=dict(size=10, color=tok["surface"],
                                                               line=dict(color=colors["trend"], width=2))))
    axis = Axis(TIME, "เวลา (UTC)", "<b>%{x|%Y-%m-%d %H:%M}</b> UTC", 0.0, 0.0)
    layout = _layout(tok, axis, height=height, title=title, subtitle=subtitle, y_title="USD (model)",
                     y_range=y_range)
    x_start = summary["t0"] or x.iloc[0]
    span = x_end - x_start
    x_pad = span * 0.01 if span > pd.Timedelta(0) else pd.Timedelta(hours=1)
    layout["xaxis"].update(type="date", range=[x_start - x_pad, x_end + x_pad],
                           ticksuffix="", hoverformat="%Y-%m-%d %H:%M", automargin=True)
    layout["yaxis"]["automargin"] = True
    layout["margin"].update(l=8, r=136, b=8, autoexpand=True)    # ป้ายค่าปลายเส้น เช่น "Cash Burn -1,591"
    fig.update_layout(**layout)
    ends = []
    if trend:
        ends.append(("trend", trend_value(summary, x_end)))
    if ev is not None:
        ends.append(("ev_cost", ev))
    ends.append(("cash_burn", summary["cash_burn"]))     # Cash Burn ตอนนี้ ค่าเริ่มต้นปิด → ไม่มีป้ายปลายกราฟ (ค่าอยู่ใน subtitle)
    ends = [(k, v) for k, v in ends if v is not None]
    for (key, value), y in zip(ends, _spread([v for _, v in ends], (y_range[1] - y_range[0]) * 0.06)):
        fig.add_annotation(x=x_end, y=y, text=f"{CASH_SHORT[key]} <b>{value:+,.0f}</b>", showarrow=False,
                           xanchor="left", xshift=8, font=dict(family=FONT_FAMILY, size=12, color=colors[key]))
    return fig


def cash_equation_text(items: Sequence[GoalInputs], summary: dict) -> str:
    """สมการของกราฟเวลาพร้อมค่าจริง (ต่อท้ายข้อความใน expander สมการ)"""
    width = max([len(i.symbol) for i in items] + [3])
    has_puts = any(i.puts for i in items)
    stamp = (lambda t: "—" if t is None else t.strftime("%Y-%m-%d %H:%M"))
    rows = []
    for inputs, pace in zip(items, summary["paces"]):
        source = {"row": "แถวแรก", "fill": "fill แรก"}.get(pace.t0_source, "—")
        avg = ("—" if pace.per_day is None else
               f"{pace.excess:+,.2f} / {pace.days:,.2f} วัน = {pace.per_day:+,.2f} USD/วัน")
        call_terms = [f"{c.leaps_shares:g} · ({'—' if c.cost is None else f'{c.cost:,.4g}'} − "
                      f"max(0, {inputs.p0:,.4g} − {c.strike:g}))" for c in inputs.calls]
        put_terms = [f"{p.put_shares:g} · ({'—' if p.cost is None else f'{p.cost:,.4g}'} − "
                     f"max(0, {p.strike:g} − {inputs.p0:,.4g}))" for p in inputs.puts]
        terms = " + ".join([*call_terms, *put_terms]) or "0 (ไม่มี LEAPS)"
        rows += [f"  {inputs.symbol:<{width}}  t0 {stamp(pace.t0)} UTC ({source}) · Ē = {avg}",
                 f"  {'':<{width}}  ev = {terms} = {_fmt(inputs.option_ev)}"]
    ev_formula = ("  ev_cost      = Σ leaps_shares · (cost − max(0, p0 − K)) + Σ put_shares · (cost − max(0, K − p0))"
                  "   (ไม่คิด intrinsic ที่ P₀)" if has_puts
                  else "  ev_cost      = Σ leaps_shares · (cost − max(0, p0 − K))   (ไม่คิด intrinsic ที่ P₀)")
    return "\n".join([
        f"กราฟเวลา — Eₙ เทียบต้นทุน option (ev) และ Cash Burn (ณ {stamp(summary['now'])} UTC)",
        "  Eₙ(t)        = Σ Eₙ ของ fill ล่าสุดที่ ≤ t ของแต่ละตัว (finalized_runs ของ bot · 0 ก่อน t0)",
        "  Ē            = Σ Eₙ(now)ᵢ / วันตั้งแต่ t0ᵢ (วันปฏิทิน)     เส้นเฉลี่ย(t) = Σ Ēᵢ · max(0, t − t0ᵢ)",
        ev_formula,
        "  cash_burn(t) = min(0, min_{s ≤ t} Σ Aₙ(s))",
        "  cash_burn_now(t) = min(0, Σ Aₙ(t))   (ไม่ค้างค่าลึกสุด · ค่าตอนนี้ = ที่ now)",
        "                  กราฟ: รายวัน ณ 00:00 UTC (= ปิดวันก่อนหน้า) + ตอนนี้ → ขั้นเทาบาง 1 วัน 1 ขั้น · จุดแดงเมื่อขั้นเปลี่ยน",
        "",
        *rows,
        f"  {'รวม':<{width}}  Eₙ {_fmt(summary['excess'])} · Ē {_fmt(summary['per_day'])} USD/วัน · "
        f"ev_cost {_fmt(summary['ev_cost'])} · cash_burn {_fmt(summary['cash_burn'])} · "
        f"cash_burn_now {_fmt(summary.get('cash_burn_now'))}",
        f"  คืนทุน ev: {breakeven_text(summary)}",
        *([f"  ต่อเส้นเฉลี่ยจน LEAPS หมดอายุ {summary['expiry']:%Y-%m-%d %H:%M} UTC: "
           f"เส้นเฉลี่ย = {_fmt(trend_value(summary, summary['expiry']))}"] if summary.get("to_expiry") else []),
    ])
