"""Alternative strategies for the strategy tournament.

Each class behaves like strategy.Engine: feed it CLOSED lower-timeframe bars with
`on_bar`, it returns a Signal or None, and it exposes `ltf_atr` for trade management.
They all obey Felix's minimum reward to risk (`min_rr`, default 3) and use the same
backtester, costs and risk engine as his own strategy, so results are comparable.

Bar times are broker server time = UTC + `server_utc_offset` (fixed, no DST).
Session times are converted to London / New York local time with zoneinfo, so
"London open" follows daylight saving the way the real market does.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .bars import TIMEFRAMES, Aggregator, Bar
from .config import StrategyConfig
from .market import ATR, EMA
from .strategy import Engine, Signal

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


def _utc(t: datetime, offset: int) -> datetime:
    return (t - timedelta(hours=offset)).replace(tzinfo=timezone.utc)


def _signal(b: Bar, direction: int, sl: float, rr: float, name: str, hold: int = 0, **why) -> Signal:
    """rr = target in R. Strategies pass max(min_rr, params['tp_r']) so 3R stays the floor."""
    entry = b.close
    risk = abs(entry - sl)
    return Signal(b.time, direction, "market", entry, sl, entry + direction * rr * risk, 1, 0,
                  {"pattern": name, "zone": "", **why}, max_hold_bars=hold)


class SessionRangeBreakout:
    """Asian-range or opening-range breakout, one trade per day.

    params:
      session: "asia" (range 00:00-07:00 London time, trade 07:00-12:00 London)
               "london_orb" (range = first `orb_minutes` after 08:00 London, trade until 12:00)
               "ny_orb" (range = first `orb_minutes` after 09:30 New York, trade until 12:00 NY)
      orb_minutes: 30
      min_range_pct / max_range_pct: skip days whose range is too small or too large (% of price)
      stop: "opposite" (other side of the range) | "mid" (middle of the range)
      max_stop_pct: cap the stop distance (% of price)
      exit_hour: flat by this local hour (time stop)
    """

    def __init__(self, cfg: StrategyConfig, htf: str, ltf: str, params: dict | None = None):
        p = {"session": "asia", "orb_minutes": 30, "min_range_pct": 0.3, "max_range_pct": 1.6,
             "stop": "opposite", "max_stop_pct": 0.6, "exit_hour": 16, **(params or {})}
        self.p, self.cfg, self.ltf_name = p, cfg, ltf
        self.ltf_atr = ATR(14)
        self.minutes = TIMEFRAMES[ltf]
        self.day = None
        self.hi = self.lo = None
        self.done = False

    def _clock(self, t: datetime):
        zone = NEW_YORK if self.p["session"] == "ny_orb" else LONDON
        return _utc(t, self.cfg.server_utc_offset).astimezone(zone)

    def _phase(self, local: datetime) -> str:
        m = local.hour * 60 + local.minute
        s = self.p["session"]
        if s == "asia":
            start, end, stop_trading = 0, 7 * 60, 12 * 60
        elif s == "london_orb":
            start, end, stop_trading = 8 * 60, 8 * 60 + self.p["orb_minutes"], 12 * 60
        else:
            start, end, stop_trading = 9 * 60 + 30, 9 * 60 + 30 + self.p["orb_minutes"], 12 * 60
        if start <= m < end:
            return "range"
        if end <= m < stop_trading:
            return "trade"
        return "off"

    def on_bar(self, b: Bar) -> Signal | None:
        self.ltf_atr.update(b)
        local = self._clock(b.time)
        if local.date() != self.day:
            self.day, self.hi, self.lo, self.done = local.date(), None, None, False
        phase = self._phase(local)
        if phase == "range":
            self.hi = b.high if self.hi is None else max(self.hi, b.high)
            self.lo = b.low if self.lo is None else min(self.lo, b.low)
            return None
        if phase != "trade" or self.done or self.hi is None:
            return None
        width_pct = (self.hi - self.lo) / b.close * 100
        if not self.p["min_range_pct"] <= width_pct <= self.p["max_range_pct"]:
            self.done = True
            return None
        direction = 1 if b.close > self.hi else -1 if b.close < self.lo else 0
        if not direction:
            return None
        self.done = True
        if self.p["stop"] == "mid":
            sl = (self.hi + self.lo) / 2
        else:
            sl = self.lo if direction > 0 else self.hi
        cap = b.close * self.p["max_stop_pct"] / 100
        if abs(b.close - sl) > cap:
            sl = b.close - direction * cap
        hold = self._bars_until_exit(local)
        return _signal(b, direction, sl, self.cfg.min_rr, f"{self.p['session']}_breakout", hold)

    def _bars_until_exit(self, local: datetime) -> int:
        exit_t = local.replace(hour=self.p["exit_hour"], minute=0, second=0, microsecond=0)
        mins = (exit_t - local).total_seconds() / 60
        return max(1, int(mins // self.minutes))


class DonchianBreakout:
    """Close beyond the highest high / lowest low of the last `n` HTF bars, in the
    direction of the slow EMA trend (optional). Stop = `atr_mult` x HTF ATR."""

    def __init__(self, cfg: StrategyConfig, htf: str, ltf: str, params: dict | None = None):
        p = {"n": 20, "atr_mult": 2.0, "trend_ema": 200, "use_trend": True, **(params or {})}
        self.p, self.cfg = p, cfg
        self.agg = Aggregator(TIMEFRAMES[htf])
        self.ltf_atr, self.htf_atr = ATR(14), ATR(14)
        self.ema = EMA(p["trend_ema"])
        self.highs: deque = deque(maxlen=p["n"])
        self.lows: deque = deque(maxlen=p["n"])
        self.count = 0

    def on_bar(self, b: Bar) -> Signal | None:
        self.ltf_atr.update(b)
        done = self.agg.push(b)
        if not done:
            return None
        self.htf_atr.update(done)
        self.ema.update(done.close)
        self.count += 1
        sig = None
        if len(self.highs) == self.p["n"] and self.htf_atr.value and self.count > self.p["trend_ema"] // 2:
            up, down = done.close > max(self.highs), done.close < min(self.lows)
            trend = 1 if done.close > self.ema.value else -1
            direction = 1 if up else -1 if down else 0
            if direction and (not self.p["use_trend"] or direction == trend):
                sl = b.close - direction * self.p["atr_mult"] * self.htf_atr.value
                sig = _signal(b, direction, sl, max(self.cfg.min_rr, self.p.get("tp_r", 0)), "donchian")
        self.highs.append(done.high)
        self.lows.append(done.low)
        return sig


class RsiPullback:
    """Control strategy: RSI(2) extreme against the slow trend (Connors-style), 3R target.
    Included because sellers' tests say pullback/bounce systems fail out of sample on gold."""

    def __init__(self, cfg: StrategyConfig, htf: str, ltf: str, params: dict | None = None):
        p = {"rsi_n": 2, "low": 10, "high": 90, "trend_ema": 200, "atr_mult": 1.5, **(params or {})}
        self.p, self.cfg = p, cfg
        self.agg = Aggregator(TIMEFRAMES[htf])
        self.ltf_atr, self.htf_atr = ATR(14), ATR(14)
        self.ema = EMA(p["trend_ema"])
        self.prev = None
        self.up = self.dn = None
        self.count = 0

    def _rsi(self, close: float) -> float | None:
        if self.prev is None:
            self.prev = close
            return None
        ch = close - self.prev
        self.prev = close
        k = 1 / self.p["rsi_n"]
        g, l_ = max(ch, 0), max(-ch, 0)
        self.up = g if self.up is None else self.up + k * (g - self.up)
        self.dn = l_ if self.dn is None else self.dn + k * (l_ - self.dn)
        return 100.0 if self.dn == 0 else 100 - 100 / (1 + self.up / self.dn)

    def on_bar(self, b: Bar) -> Signal | None:
        self.ltf_atr.update(b)
        done = self.agg.push(b)
        if not done:
            return None
        self.htf_atr.update(done)
        self.ema.update(done.close)
        rsi = self._rsi(done.close)
        self.count += 1
        if rsi is None or not self.htf_atr.value or self.count < self.p["trend_ema"]:
            return None
        trend = 1 if done.close > self.ema.value else -1
        if trend > 0 and rsi < self.p["low"] or trend < 0 and rsi > self.p["high"]:
            sl = b.close - trend * self.p["atr_mult"] * self.htf_atr.value
            return _signal(b, trend, sl, max(self.cfg.min_rr, self.p.get("tp_r", 0)), "rsi_pullback")
        return None


STRATEGIES = {
    "liquidity": None,            # Felix's strategy (strategy.Engine)
    "session_breakout": SessionRangeBreakout,
    "donchian": DonchianBreakout,
    "rsi_pullback": RsiPullback,
}


def make_engine(cfg: StrategyConfig, htf: str, ltf: str):
    cls = STRATEGIES.get(cfg.name)
    if cfg.name not in STRATEGIES:
        raise ValueError(f"unknown strategy '{cfg.name}'. Choose one of {list(STRATEGIES)}")
    return Engine(cfg, htf, ltf) if cls is None else cls(cfg, htf, ltf, cfg.params)
