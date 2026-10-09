"""Test indicator functions against synthetic + real data to locate the NaN bug."""
import sys
sys.path.insert(0, r'D:\FIRST PROJECT\backend')

import numpy as np
import pandas as pd
from services.indicators import sma, ema, rsi, macd, bollinger_bands, atr

print(f'pandas {pd.__version__}  numpy {np.__version__}')

print('\n=== Synthetic monotonic series (50 pts) ===')
s = pd.Series(np.linspace(100, 150, 50))

r = rsi(s, 14)
print(f'  rsi: non-null={r.notna().sum()}/{len(r)}, head={[None if pd.isna(v) else round(v,2) for v in r[:20]]}')

print('\n=== Synthetic zigzag (80 pts) ===')
zz = pd.Series(100 + 10 * np.sin(np.arange(80) / 3.0))
r2 = rsi(zz, 14)
print(f'  rsi: non-null={r2.notna().sum()}/{len(r2)}')
print(f'  first non-null idx={r2.first_valid_index()}, values={[round(v,2) for v in r2.dropna()[:5]]}')

print('\n=== ATR control (same Wilder pattern) ===')
h = pd.Series(np.linspace(101, 151, 50))
l = pd.Series(np.linspace(99, 149, 50))
c = pd.Series(np.linspace(100, 150, 50))
a = atr(h, l, c, 14)
print(f'  atr: non-null={a.notna().sum()}/{len(a)}')

print('\n=== Isolate: does .iloc assignment stick? ===')
base = pd.Series(np.arange(20, dtype=float))
rolled = base.rolling(window=5, min_periods=5).mean()
print(f'  rolled non-null: {rolled.notna().sum()}')
rolled.iloc[10] = 999.0
print(f'  after .iloc[10]=999 -> {rolled.iloc[10]}  (sticks: {rolled.iloc[10] == 999.0})')

print('\n=== Instrumented RSI step-by-step ===')
delta = s.diff()
gain = delta.clip(lower=0)
loss = -delta.clip(upper=0)
avg_gain = gain.rolling(window=14, min_periods=14).mean()
avg_loss = loss.rolling(window=14, min_periods=14).mean()
print(f'  avg_gain non-null before loop: {avg_gain.notna().sum()}')
print(f'  avg_loss non-null before loop: {avg_loss.notna().sum()}')
for i in range(14, len(s)):
    avg_gain.iloc[i] = (avg_gain.iloc[i - 1] * 13 + gain.iloc[i]) / 14
    avg_loss.iloc[i] = (avg_loss.iloc[i - 1] * 13 + loss.iloc[i]) / 14
print(f'  avg_gain non-null after loop: {avg_gain.notna().sum()}')
print(f'  avg_loss non-null after loop: {avg_loss.notna().sum()}, sum={avg_loss.sum()}')

rs = avg_gain / avg_loss.replace(0, np.nan)
rsi_vals = 100 - (100 / (1 + rs))
print(f'  rsi non-null: {rsi_vals.notna().sum()}')
print(f'  avg_loss unique sample: {avg_loss.dropna().unique()[:5]}')

print('\n=== Real AAPL data via fetcher ===')
from services.data_fetcher import _fetch_yahoo_chart
df = _fetch_yahoo_chart('AAPL', '1d', '3mo')
if df is not None and not df.empty:
    print(f'  rows={len(df)}, cols={list(df.columns)}')
    print(f'  close range: {df["close"].min():.2f} .. {df["close"].max():.2f}')
    rr = rsi(df['close'].astype(float), 14)
    print(f'  real rsi non-null: {rr.notna().sum()}/{len(rr)}')
    print(f'  real rsi tail: {[round(v,2) for v in rr.dropna().tail(5)]}')
    aa = atr(df['high'].astype(float), df['low'].astype(float), df['close'].astype(float), 14)
    print(f'  real atr non-null: {aa.notna().sum()}/{len(aa)}')
else:
    print('  fetch failed')
