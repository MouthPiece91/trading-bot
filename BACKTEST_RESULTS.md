# Gold (XAU/USD) backtest, December 2026

**Verdict: the risk engine works; the strategy has not shown an edge. Do not trade it
with real money.** Paper trading it now would only confirm a coin flip.

## Data and method

- **Data:** Dukascopy spot gold tick data, 2 Jan 2024 to 4 Dec 2026, with real bid/ask
  spreads (via github.com/Touhid-HZ/xauusd-tick-data-2024/-2025/-2026). Built into M5
  bars with `tools/`. Median spread: $0.40 (2024), $0.62 (2025), $0.68 (2026).
- **Costs:** the bar's real spread, plus an assumed $0.25 per ounce per side commission
  (`commission_per_lot_side: 25`). Real futures costs depend on the broker; check them.
- **Risk:** Felix's rules as coded: 0.5% per trade, 0.25% in a 3% drawdown, 2% daily
  limit including open risk, 1:3 minimum, cost filter 15% of 1R, spread filter $1.50.
  The 8% max drawdown halt was off while measuring, so the strategy's full record shows.
- **No peeking:** 48 combinations (2 timeframe pairs x 3 entry modes x 4 management modes
  x 2 target modes) were run on **Jan 2024 to Jun 2025 only**. The rule fixed in advance:
  at least 50 trades, then highest average R. Winner: **H4-M15, `confirm_close`, no
  management, `fixed_rr` target at 3R** (76 trades, +0.045 R, profit factor 1.03).
  It was then run **once** on **Jul 2025 to Dec 2026**.

## Results

| | In-sample, Jan 2024 to Jun 2025 ($10k) | Out-of-sample, Jul 2025 to Dec 2026 ($10k) | Out-of-sample ($4k) |
| --- | --- | --- | --- |
| Trades | 76 | 64 | 19 |
| Win rate | n/a | 28.1% | 21.1% |
| Average R per trade | +0.045 | +0.068 | -0.209 |
| Profit factor | 1.03 | 1.09 | 0.77 |
| Net return | +0.6% | +1.4% | -1.4% |
| Max drawdown | 4.4% | 5.0% | 3.4% |
| Longest losing streak | 8 | 13 | 6 |
| Worst single day | | -1.34% | |

Same strategy on the whole period with **zero costs**: 175 trades, -0.028 R per trade.
So there is no raw signal for costs to eat; the result is noise around zero.

Out-of-sample, first half vs second half of the trades: +0.32 R vs -0.18 R. Unstable.

## What this means

1. **+0.07 R on 64 trades is not evidence.** With a 28% win rate at about 3R, one trade's
   result has a standard deviation of about 1.7 R. The 95% range for the true average is
   roughly -0.36 R to +0.50 R. It could be a winner or a loser; this data cannot tell.
2. **1:3 is not an edge by itself.** At 1:3, breaking even needs a 25% win rate before
   costs. The strategy won 25-28%. A target ratio decides how wins and losses are
   shaped, not whether the system makes money.
3. **The risk engine did its job.** No day lost more than 1.34%. The 2% daily limit,
   the step-down to 0.25% and the minimum-lot rule all fired as designed.
4. **$4,000 is too small for this strategy on gold.** The smallest gold position is
   1 ounce ($1 per $1 move). At 0.5% of $4,000 = $20, any stop wider than about $20
   is refused. Gold's median one-hour range was $17 in 2026 (up from $5 in 2024),
   so 65 of the out-of-sample setups were refused at $4k for this reason.
   At $10,000 the limit is $50, and only 16 were refused.
5. **M5 entries fail the cost filter.** On H1-M5, about 150 setups a year had stops so
   tight that the spread alone was over 15% of the risk.
6. **Strict 3R liquidity targets almost never exist.** With `tp_mode: nearest`, the
   nearest opposing liquidity was rarely 3R away: under 15 trades in 18 months.

## Known limitation found in the existing code

`zone_limit` keeps a limit order open for up to `zone_max_age` higher-timeframe bars,
and while it waits it blocks every other signal ("already in a trade" in the hundreds).
Its results above are from 4 to 10 trades and mean nothing.

## Reproduce

```
python tools/dukascopy_ticks_to_m1.py XAUUSD_2025_M1.csv <weekly tick files>
python tools/m1_to_bars.py data/XAUUSD_M5.csv 5 2 XAUUSD_2024_M1.csv XAUUSD_2025_M1.csv XAUUSD_2026_M1.csv
tradebot backtest --symbol XAUUSD --pair H4-M15 --entry-mode confirm_close --management none
```
(`config.yaml` already has `tp_mode: fixed_rr`, the tested setting.)
