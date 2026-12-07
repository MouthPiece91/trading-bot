"""Trade management rules (break-even, partial close, trailing), shared by backtest and live.

Checked once per closed lower-timeframe bar. A change decided on a bar applies from
the NEXT bar, so the backtest never assumes it acted inside a bar it could not see.
"""

from __future__ import annotations

from dataclasses import dataclass

from .bars import Bar
from .config import ManagementConfig


@dataclass
class OpenTrade:
    direction: int
    entry: float
    sl: float
    tp: float
    lots: float
    initial_sl: float
    cost_per_unit: float = 0.0   # spread + commission expressed in price, for true break-even
    be_done: bool = False
    partial_done: bool = False


@dataclass
class Action:
    new_sl: float | None = None
    close_fraction: float = 0.0
    note: str = ""


def manage(t: OpenTrade, b: Bar, atr: float | None, m: ManagementConfig) -> Action:
    if m.mode == "none":
        return Action()
    if m.mode == "runner":
        return _runner(t, b, atr, m)
    d = t.direction
    trigger = t.entry + d * m.be_trigger * abs(t.tp - t.entry)
    best = b.high if d > 0 else b.low
    reached = (best >= trigger) if d > 0 else (best <= trigger)
    act = Action()
    if reached and not t.be_done:
        be = t.entry + d * t.cost_per_unit
        if (be - t.sl) * d > 0:
            act.new_sl = be
            act.note = "stop to break-even"
        t.be_done = True
        if m.mode == "breakeven_partial" and not t.partial_done:
            act.close_fraction = m.partial_pct
            t.partial_done = True
            act.note += f", closed {int(m.partial_pct * 100)}%"
    if m.mode == "trail" and t.be_done and atr:
        trail = b.close - d * m.trail_atr * atr
        current = act.new_sl if act.new_sl is not None else t.sl
        if (trail - current) * d > 0:
            act.new_sl = trail
            act.note = "trailing stop"
    return act


def _runner(t: OpenTrade, b: Bar, atr: float | None, m: ManagementConfig) -> Action:
    """Break-even at be_at_r; from trail_from_r on, lock lock_r and trail trail_atr x ATR behind the close."""
    d = t.direction
    risk = abs(t.entry - t.initial_sl)
    if risk <= 0:
        return Action()
    best_r = ((b.high if d > 0 else b.low) - t.entry) * d / risk
    candidates = []
    if best_r >= m.be_at_r:
        candidates.append(t.entry + d * t.cost_per_unit)
        t.be_done = True
    if best_r >= m.trail_from_r:
        candidates.append(t.entry + d * m.lock_r * risk)
        if atr:
            candidates.append(b.close - d * m.trail_atr * atr)
    if not candidates:
        return Action()
    new = max(candidates) if d > 0 else min(candidates)
    if (new - t.sl) * d > 0:
        return Action(new_sl=new, note="runner stop")
    return Action()
