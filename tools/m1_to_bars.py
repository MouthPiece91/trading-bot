"""Step 2: combine M1 files (from dukascopy_ticks_to_m1.py) into bot CSV bars.

Usage: python tools/m1_to_bars.py data/XAUUSD_M5.csv 5 2 XAUUSD_2024_M1.csv XAUUSD_2025_M1.csv ...
(5 = minutes per bar, 2 = hours added to UTC to match a typical MT5 server clock.)
"""
import sys, pandas as pd
out, tf, offset = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
df = pd.concat([pd.read_csv(f, index_col=0, parse_dates=True) for f in sys.argv[4:]]).sort_index()
df = df[~df.index.duplicated()]
df.index = df.index.tz_convert(None) + pd.Timedelta(hours=offset)
r = df.resample(f"{tf}min")
b = pd.DataFrame({"open": r["open"].first(), "high": r["high"].max(), "low": r["low"].min(),
                  "close": r["close"].last(), "tick_volume": r["ticks"].sum(), "spread": r["spread"].max()})
b = b.dropna(subset=["open"])
b = b[b.tick_volume > 0]
b["spread"] = (b["spread"] / 0.01).round().astype(int)
b.index.name = "time"
b.to_csv(out, date_format="%Y-%m-%d %H:%M:%S")
print(len(b), b.index[0], b.index[-1]); print(b["spread"].describe())
