"""
Technical indicators — pure pandas/NumPy, no external TA library.

Wilder-smoothed indicators (RSI, ATR) are computed on plain NumPy arrays rather
than via in-place pandas assignment. Assigning through `.iloc[i] =` inside a loop
is unreliable: under pandas 3.0 copy-on-write the writes can be dropped when the
series came from a `.rolling().mean()` chain, silently producing an all-NaN result.
"""

import numpy as np
import pandas as pd


def _wilder(values: np.ndarray, period: int) -> np.ndarray:
    """
    Wilder's smoothing (a.k.a. RMA): the exponential average used by RSI and ATR.

        avg[i] = avg[i-1] + (values[i] - avg[i-1]) / period

    Seeded with the simple mean of the first `period` values, matching the
    original Wilder definition. Returns an array the same length as `values`,
    with NaN for the warm-up region.
    """
    n = len(values)
    out = np.full(n, np.nan, dtype=float)
    if n < period or period <= 0:
        return out

    out[period - 1] = np.nanmean(values[:period])
    alpha = 1.0 / period
    for i in range(period, n):
        out[i] = out[i - 1] + alpha * (values[i] - out[i - 1])
    return out


def sma(series: pd.Series, period: int) -> pd.Series:
    """Simple Moving Average."""
    return series.rolling(window=period, min_periods=period).mean()


def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential Moving Average."""
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """
    Relative Strength Index (Wilder). Values in [0, 100]; NaN during warm-up.

    Edge cases: when there are no losses over the window RSI is 100; when there
    are neither gains nor losses it is 50.
    """
    close = series.astype(float).to_numpy()
    delta = np.diff(close, prepend=np.nan)

    gain = np.where(np.isnan(delta), np.nan, np.clip(delta, 0, None))
    loss = np.where(np.isnan(delta), np.nan, np.clip(-delta, 0, None))

    # The first bar has no prior close — treat its gain/loss as zero.
    gain[0] = 0.0
    loss[0] = 0.0

    avg_gain = _wilder(gain, period)
    avg_loss = _wilder(loss, period)

    with np.errstate(divide="ignore", invalid="ignore"):
        rs = avg_gain / avg_loss
        out = 100.0 - (100.0 / (1.0 + rs))

    out = np.where((avg_loss == 0) & (avg_gain > 0), 100.0, out)
    out = np.where((avg_loss == 0) & (avg_gain == 0), 50.0, out)
    out = np.where(np.isnan(avg_gain) | np.isnan(avg_loss), np.nan, out)

    return pd.Series(out, index=series.index)


def macd(
    series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """MACD line, signal line, and histogram."""
    macd_line = ema(series, fast) - ema(series, slow)
    signal_line = macd_line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return macd_line, signal_line, macd_line - signal_line


def bollinger_bands(
    series: pd.Series, period: int = 20, std_dev: float = 2.0
) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Bollinger Bands: (upper, middle, lower)."""
    middle = sma(series, period)
    std = series.rolling(window=period, min_periods=period).std()
    return middle + std * std_dev, middle, middle - std * std_dev


def atr(
    high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
) -> pd.Series:
    """
    Average True Range (Wilder).
    True Range = max(H-L, |H-prevClose|, |L-prevClose|).
    """
    h = high.astype(float).to_numpy()
    l = low.astype(float).to_numpy()
    c = close.astype(float).to_numpy()

    prev_close = np.roll(c, 1)
    prev_close[0] = np.nan

    tr = np.maximum.reduce([
        h - l,
        np.abs(h - prev_close),
        np.abs(l - prev_close),
    ])
    tr[0] = h[0] - l[0]  # first bar has no prior close

    return pd.Series(_wilder(tr, period), index=high.index)


def _to_unix(ts) -> int | str:
    """Convert a timestamp to Unix seconds (lightweight-charts format)."""
    from datetime import timezone

    if hasattr(ts, "to_pydatetime"):
        ts = ts.to_pydatetime()
    if hasattr(ts, "timestamp"):
        return int(ts.timestamp()) if ts.tzinfo else int(ts.replace(tzinfo=timezone.utc).timestamp())
    return str(ts)[:10]


def compute_all(df: pd.DataFrame, selected: list[str] | None = None) -> dict:
    """
    Compute indicators from an OHLCV DataFrame.

    Returns a dict of indicator name -> {times, values...}. `None` marks warm-up
    bars so the frontend can skip them.
    """
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)

    times = [_to_unix(t) for t in df["timestamp"].tolist()]
    all_keys = {"sma20", "sma50", "ema12", "ema26", "rsi", "macd", "bb", "atr"}
    keys = (set(selected) & all_keys) if selected else all_keys

    def to_list(s: pd.Series) -> list:
        return [None if (v is None or np.isnan(v)) else round(float(v), 5) for v in s]

    result: dict = {}

    if "sma20" in keys:
        result["sma20"] = {"times": times, "values": to_list(sma(close, 20))}
    if "sma50" in keys:
        result["sma50"] = {"times": times, "values": to_list(sma(close, 50))}
    if "ema12" in keys:
        result["ema12"] = {"times": times, "values": to_list(ema(close, 12))}
    if "ema26" in keys:
        result["ema26"] = {"times": times, "values": to_list(ema(close, 26))}
    if "rsi" in keys:
        result["rsi"] = {"times": times, "values": to_list(rsi(close, 14))}
    if "macd" in keys:
        m, sig, hist = macd(close)
        result["macd"] = {
            "times": times,
            "macd": to_list(m),
            "signal": to_list(sig),
            "histogram": to_list(hist),
        }
    if "bb" in keys:
        upper, middle, lower = bollinger_bands(close)
        result["bb"] = {
            "times": times,
            "upper": to_list(upper),
            "middle": to_list(middle),
            "lower": to_list(lower),
        }
    if "atr" in keys:
        result["atr"] = {"times": times, "values": to_list(atr(high, low, close, 14))}

    result["timestamps"] = times
    return result
