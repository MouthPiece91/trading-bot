# Gold strategy tournament, December 2026

**Result: a simple H4 trend-following breakout (Donchian) was the only strategy whose
out-of-sample edge held across every nearby setting. Felix's liquidity strategy stayed
near zero. Both winners need wide stops, so they need about $15,000-20,000 to trade
at 0.5% risk with the smallest gold size (1 oz).**

Same data, costs and risk engine as [BACKTEST_RESULTS.md](BACKTEST_RESULTS.md): Dukascopy
gold ticks Jan 2024 to Dec 4 2026, real spreads + $0.25/oz/side commission, 0.5% risk,
0.25% in a 3% drawdown, 2% daily limit, 1:3 minimum on every trade.

## Method (fixed before looking at out-of-sample)

1. 66 settings across 4 families, run on **Jan 2024 to Jun 2025** at $100k (so the
   minimum lot doesn't hide the strategy).
2. Per family: the setting with the best average R among those with at least 50 trades.
3. Each pick run **once** on **Jul 2025 to Dec 4 2026**, at $100k, $10k and $4k.

Families, chosen from published tests on gold and the time-series momentum literature:

| Family | Rules | Why it's in |
| --- | --- | --- |
| Felix liquidity | STRATEGY.md, now with "50%: partial + break-even" and "3R or further" targets | Felix's method |
| Session breakout | Asian range (00:00-07:00 London) or 30-min opening range (London 08:00, New York 09:30) breakout, stop at the other side, flat by 16:00 | Reported to hold out of sample on gold (MQL5 blogs; sellers, so treated as claims to test) |
| Donchian | Close beyond the last 20 or 55 H1/H4/M15 bars' high/low, optional 200-EMA trend filter, stop 2x ATR | Trend following / time-series momentum (Moskowitz, Ooi & Pedersen 2012) |
| RSI pullback | RSI(2) below 10 in an uptrend (above 90 in a downtrend), stop 1.5x ATR | Control: reported to fail out of sample on gold |

## Out-of-sample results (Jul 2025 to Dec 2026, $100k)

| Family (pick) | Trades | Win rate | Avg R | 95% range of avg R | Profit factor | Net | Max DD |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **Donchian H4, n=20, trend filter** | 53 | 43% | **+0.70** | +0.17 to +1.23 | 2.16 | +18.6% | 2.8% |
| RSI pullback H4 | 53 | 40% | +0.56 | +0.03 to +1.08 | 1.96 | +15.7% | 2.8% |
| Felix liquidity H4-M15, fixed 3R | 78 | 28% | +0.08 | -0.31 to +0.47 | 1.08 | +1.9% | 4.9% |
| Asian range breakout | 202 | 45% | +0.00 | -0.16 to +0.16 | 0.93 | -2.3% | 8.8% |

For comparison, simply holding gold (no leverage) over the same period: +14.8%, but with
a 39% fall from the $5,588 peak on 29 Jan 2026 to late November 2026. The trend strategy
made more with a 2.8% drawdown because it risks 0.5% per trade and goes short too.

## Checks on the winners (done after the out-of-sample run, so read with care)

- **Donchian is robust:** all 8 nearby settings (n 20/55, trend filter on/off, with or
  without partials) were positive out-of-sample, from +0.39 to +0.70 R. Shorts made money
  too (+7.8R), not only longs (+29.2R). 5 of 6 quarters were positive.
- **RSI pullback is fragile:** with thresholds 5/95 it fell to +0.19 R. In-sample it was
  only +0.11 R. Treat it as unproven.
- **Felix's "partial at 50% + break-even" lowered the average R in every family**
  (Donchian +0.70 -> +0.58, RSI +0.56 -> +0.33). It made the equity line slightly
  smoother. Trend systems earn from the few trades that run, and halving the position
  early cuts those.
- **"3R or further" targets (`at_least_rr`) did not help** Felix's strategy (+0.03 vs +0.07 R in-sample).
- **Opening-range breakouts lost** in-sample for London and New York.

## Account size: the binding constraint

Median Donchian stop out-of-sample: **$77** (80% of stops under $91). With 1 oz as the
smallest size, 0.5% risk needs about **$15,300** for the median trade and **$18,200** to
take 80% of trades. At $10k the bot refused 168 of the signals and took 10. At $4k it
took none. Gold's volatility roughly tripled from 2024 to 2026; if it calms, stops shrink.

## Limits of this evidence

- 3 years, one market. 53 out-of-sample trades. Gold was unusually volatile and trending
  in 2025-26, which is when trend following does best. Trend following has long flat years.
- 4 families were compared out of sample; picking the best of 4 flatters the winner a little.
- Spreads are spot (Dukascopy). Futures or a US broker's MT5 feed will differ.

## Recommendation

1. Make **Donchian H4 (n=20, trend filter, 2x ATR stop, 3R target, no partials)** the core
   strategy for paper trading. Keep Felix's strategy running in dry-run as research.
2. Paper trade on a demo account sized like the real one you'll fund.
3. Re-run this tournament every year with the new year as fresh out-of-sample data.

To switch the bot: in `config.yaml` set
`strategy: {name: donchian, params: {n: 20, use_trend: true, atr_mult: 2.0}}` and
`live_targets: [{symbol: XAUUSD, pair: H4-M15}]`.

## Update 7 Dec 2026: Felix's live settings (2% per trade, 4% daily, 3R as a floor)

Raising the daily limit from 2% to 4% or 5% changed nothing: with one trade at a time it never
blocked a trade. Risk per trade drives the results. Donchian H4, out-of-sample, break-even at 50%:

| Risk per trade | $100k net | Max DD | $10k net | Trades at $10k |
| --- | --- | --- | --- | --- |
| 0.5% | +21.1% | 2.4% | +3.6% | 10 |
| 1% | +41.7% | 4.3% | +30.8% | 46 |
| 2% | +88.7% | 6.7% | +74.0% | 54 |

Simulated 3 years (trades resampled from 2024-26), 1-in-20 worst drawdown at 2% risk: 24% if the
edge is as tested, 37% if it is half as good, 56% if there is none.

**Letting winners run** (`management.mode: runner`, target `tp_r`): stop to break-even at 1.5R, then
from 3R lock +2R and trail 12 x M15 ATR. Chosen on in-sample from 13 variants (tp_r 3/5/8/none x trail
4/8/12 M15 ATRs) at 2% risk; winner tp_r 5, trail 12: in-sample +21.2% vs +9.7% for fixed 3R.

| Out-of-sample, 2% risk, 4% daily | Trades | Avg R | Net | Max DD |
| --- | --- | --- | --- | --- |
| $100k, fixed 3R + break-even | 54 | +0.76 | +88.7% | 6.7% |
| $100k, runner to 5R | 43 | +0.96 | +96.8% | 6.7% |
| $10k, fixed 3R + break-even | 54 | +0.76 | +74.0% | 6.0% |
| $10k, runner to 5R | 43 | +0.96 | +100.2% | 5.5% |
| $4k, fixed 3R + break-even | 46 | +1.05 | +85.9% | 4.2% |
| $4k, runner to 5R | 36 | +1.27 | +81.4% | 4.2% |

These returns come from a period that suited trend following. Plan around the simulated drawdowns, not these.

## Update 7 Dec 2026: Felix's "20/20" daily target ($400 a day on $10,000)

Tested as a 4% daily profit target (`risk.daily_target_pct: 4`, backtest only) on the active
settings (Donchian H4, 2% risk, 4% daily limit, runner to 5R), $10,000 start:

| Version | Jan 2024 to Jun 2025 | Jul 2025 to Dec 2026 | Biggest drop (later period) |
| --- | --- | --- | --- |
| No daily target (active) | +$1,810 (+18.1%) | +$10,018 (+100.2%) | -$1,131 (5.5%) |
| Close the trade at +4% for the day | +$924 (+9.2%) | +$8,938 (+89.4%) | -$1,352 (6.9%) |
| Close half at +4%, rest at break-even | +$1,955 (+19.5%) | +$10,341 (+103.4%) | -$1,214 (5.8%) |

The strategy trades about 3 times a month, one trade at a time, so there is never a day with three
open trades. Closing at the target cut profit roughly in half in the earlier period. Half-and-break-even
was within noise of no target.

Risking 20% a day ($2,000 on $10,000) with one trade at a time means 20% per trade, which the code's
3% hard cap refuses. On the same trades it would have taken $10,000 down to $4,096 in 2024-25 (73.6%
max drawdown); in simulations with the edge halved, half of all 3-year runs end below $5,000.
