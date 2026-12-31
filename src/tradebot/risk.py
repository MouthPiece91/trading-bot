"""Position sizing and account protection. Shared by backtest and live trading.

The risk engine answers one question before every order: "If this trade and every
other open trade hit their stops right now, would today's loss still be inside the
daily limit?" If not, the trade is refused. Everything else (per-trade risk,
drawdown step-down, cost filter, losing-streak pause, max drawdown halt) sits on
top of that rule.

Limits that cannot be configured away:
- HARD_CAP_PCT: no single trade may risk more than 3% of equity, whatever the config says.
- Lot sizes are always rounded DOWN. If the broker's minimum lot would risk more than
  allowed, the trade is skipped, never rounded up.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .config import HARD_CAP_PCT, RiskConfig, SymbolSpec


def value_per_unit(spec: SymbolSpec, price: float) -> float:
    """Account-currency profit for a 1.0 price move on 1 lot."""
    if spec.conversion == "divide_by_price":
        return spec.contract_size / price
    return spec.contract_size


@dataclass
class Sizing:
    lots: float
    risk_amount: float
    risk_pct: float
    reason: str = ""
    cost_r: float = 0.0   # spread + commission as a fraction of the risk (0.1 = costs are 10% of 1R)


def size_position(equity: float, entry: float, sl: float, spec: SymbolSpec, r: RiskConfig,
                  value_override: float | None = None, risk_pct: float | None = None,
                  spread: float | None = None) -> Sizing:
    """Lots so that hitting the stop loses `risk_pct` of equity (rounded DOWN).

    `risk_pct` overrides r.risk_pct (the Guard passes the stepped-down risk in a drawdown).
    `spread` is the current spread in price units; it feeds the cost filter only, because
    the entry price of a buy is already the ask.
    """
    pct_wanted = r.risk_pct if risk_pct is None else risk_pct
    if pct_wanted > r.max_risk_pct or r.max_risk_pct > HARD_CAP_PCT:
        return Sizing(0, 0, 0, f"risk setting above the cap ({min(r.max_risk_pct, HARD_CAP_PCT)}%)")
    dist = abs(entry - sl)
    if dist <= 0:
        return Sizing(0, 0, 0, "stop equals entry")
    vpu = value_override if value_override is not None else value_per_unit(spec, entry)
    sp = spec.default_spread_points * spec.point if spread is None else spread
    if spec.max_spread_points and sp > spec.max_spread_points * spec.point + 1e-12:
        return Sizing(0, 0, 0, "spread too wide (news or thin market)")
    commission_px = 2 * spec.commission_per_lot_side / vpu if vpu else 0.0
    cost_r = (sp + commission_px) / dist
    if r.max_cost_r and cost_r > r.max_cost_r:
        return Sizing(0, 0, 0, f"costs above {r.max_cost_r:.0%} of the risk (stop too tight)", cost_r)
    per_lot = dist * vpu + 2 * spec.commission_per_lot_side
    budget = equity * pct_wanted / 100
    steps = math.floor(budget / per_lot / spec.volume_step + 1e-9)
    lots = min(round(steps * spec.volume_step, 8), spec.volume_max)
    if lots < spec.volume_min:
        return Sizing(0, 0, 0, f"stop too wide for {pct_wanted}% risk at minimum lot {spec.volume_min}", cost_r)
    if spec.margin_rate:
        afford = equity * r.max_margin_use / (spec.contract_size * entry * spec.margin_rate)
        max_lots = math.floor(afford / spec.volume_step + 1e-9) * spec.volume_step
        if max_lots < spec.volume_min:
            return Sizing(0, 0, 0, "not enough margin for the minimum lot", cost_r)
        lots = min(lots, round(max_lots, 8))
    actual = lots * per_lot
    pct = actual / equity * 100
    if pct > r.max_risk_pct + 1e-9:
        return Sizing(0, 0, 0, "would exceed the per-trade risk cap", cost_r)
    return Sizing(lots, actual, pct, "", cost_r)


class Guard:
    """Account-wide limits. Use ONE Guard per account, shared by every symbol.

    Daily rule: realised loss today + risk still open on other trades + the new
    trade's risk must stay within `daily_loss_pct` of the day's starting equity.
    With 0.5% per trade and a 2% day, that is at most four full losses, and the
    fourth is only allowed if the first three left room.

    With `path` (live trading), the state is written to that file on every change and
    read back on start, so a crash or restart cannot reset today's losses, the equity
    peak or a max drawdown halt.
    """

    SAVED = ("initial", "peak", "day_start", "trades_today", "losses_in_row", "halted", "halt_reason", "open_risk")

    def __init__(self, r: RiskConfig, starting_equity: float, path: Path | None = None):
        self.r = r
        starting_equity = float(starting_equity)  # a whole number in the config must not make saved money whole numbers
        self.initial = starting_equity
        self.peak = starting_equity
        self.day: date | None = None
        self.day_start = starting_equity
        self.trades_today = 0
        self.losses_in_row = 0
        self.paused_day: date | None = None
        self.halted = False
        self.halt_reason = ""
        self.open_risk: dict[str, float] = {}   # trade id -> money lost if its stop is hit now
        self.path = path
        if path and path.exists():
            self._load(path)

    def save(self) -> None:
        if not self.path:
            return
        state = {k: getattr(self, k) for k in self.SAVED}
        for k in ("day", "paused_day"):
            d = getattr(self, k)
            state[k] = d.isoformat() if d else None
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w") as f:
            f.write(json.dumps(state, indent=2))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)  # a crash mid-write leaves the old file intact

    def _load(self, path: Path) -> None:
        """Restore the saved limits. An unreadable file is an error, never a fresh start."""
        try:
            state = json.loads(path.read_text())
            for k in self.SAVED:
                setattr(self, k, type(getattr(self, k))(state[k]))
            for k in ("day", "paused_day"):
                setattr(self, k, date.fromisoformat(state[k]) if state[k] else None)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(f"Cannot read the saved risk limits in {path} ({exc!r}). Not trading without them. "
                               "Check today's losses yourself before deleting the file.") from exc

    # ------------------------------------------------------------------ #

    def new_bar(self, d: date, equity: float) -> None:
        if d != self.day:
            self.day, self.day_start, self.trades_today = d, equity, 0
        self.peak = max(self.peak, equity)
        ref = self.initial if self.r.drawdown_reference == "initial" else self.peak
        if equity <= ref * (1 - self.r.max_drawdown_pct / 100):
            self.halted, self.halt_reason = True, f"max drawdown {self.r.max_drawdown_pct}% reached"
        self.save()

    def current_risk_pct(self, equity: float) -> float:
        """Normal risk, or the reduced risk while equity is in a drawdown from its peak."""
        r = self.r
        if r.reduce_risk_drawdown_pct and equity <= self.peak * (1 - r.reduce_risk_drawdown_pct / 100):
            return min(r.reduced_risk_pct, r.risk_pct)
        return r.risk_pct

    def daily_room(self, equity: float) -> float:
        """Money that can still be put at risk today."""
        cap = self.day_start * self.r.daily_loss_pct / 100
        realised_loss = max(0.0, self.day_start - equity)
        return cap - realised_loss - sum(self.open_risk.values())

    def can_trade(self, equity: float) -> tuple[bool, str]:
        """Checks that do not depend on the size of the next trade."""
        if self.halted:
            return False, self.halt_reason
        if self.daily_room(equity) <= 0:
            return False, "daily loss limit"
        if self.trades_today >= self.r.max_trades_per_day:
            return False, "max trades per day"
        if self.paused_day == self.day:
            return False, "losing streak pause"
        return True, ""

    def can_open(self, equity: float, risk_amount: float) -> tuple[bool, str]:
        ok, why = self.can_trade(equity)
        if not ok:
            return ok, why
        if risk_amount > self.daily_room(equity) + 1e-9:
            return False, "daily risk budget: not enough room left today"
        return True, ""

    # ------------------------------------------------------------------ #

    def on_open(self, trade_id: str = "", risk_amount: float = 0.0) -> None:
        self.trades_today += 1
        if trade_id:
            self.open_risk[trade_id] = risk_amount
        self.save()

    def update_open_risk(self, trade_id: str, risk_amount: float) -> None:
        """Call when a stop moves (break-even/trailing): the risk left may drop to zero."""
        if trade_id in self.open_risk:
            self.open_risk[trade_id] = max(0.0, risk_amount)
            self.save()

    def on_close(self, pnl: float, trade_id: str = "") -> None:
        self.open_risk.pop(trade_id, None)
        if pnl < 0:
            self.losses_in_row += 1
            if self.losses_in_row >= self.r.max_consecutive_losses:
                self.paused_day = self.day
                self.losses_in_row = 0
        elif pnl > 0:
            self.losses_in_row = 0
        self.save()
