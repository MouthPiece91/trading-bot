"""Step 1: weekly Dukascopy tick files (csv.gz with timestamp,ask,bid) -> M1 BID bars with spread, UTC.

Usage: python tools/dukascopy_ticks_to_m1.py out.csv week1.csv.gz week2.csv.gz ...
Tick files used for the Dec 2026 backtest: github.com/Touhid-HZ/xauusd-tick-data-2024, -2025, -2026 (MIT).
"""
import sys, glob, pandas as pd
out_path, files = sys.argv[1], sorted(sys.argv[2:])
parts = []
for f in files:
    df = pd.read_csv(f, usecols=["timestamp", "ask", "bid"])
    ts = df["timestamp"]
    df.index = pd.to_datetime(ts, unit="ms", utc=True) if pd.api.types.is_numeric_dtype(ts) else pd.to_datetime(ts, utc=True)
    df["spread"] = df["ask"] - df["bid"]
    g = df.resample("1min")
    bars = g["bid"].ohlc()
    bars["spread"] = g["spread"].median()
    bars["spread_max"] = g["spread"].max()
    bars["ticks"] = g["bid"].count()
    bars = bars.dropna(subset=["open"])
    parts.append(bars)
    print(f, len(df), len(bars), flush=True)
pd.concat(parts).sort_index().to_csv(out_path)
