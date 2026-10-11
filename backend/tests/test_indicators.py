import numpy as np
import pandas as pd

from services.indicators import atr, bollinger_bands, macd, rsi, sma


def test_sma_of_one_to_ten():
    # Proves SMA uses the expected trailing window and warm-up behavior.
    result = sma(pd.Series(range(1, 11), dtype=float), 3)
    pd.testing.assert_series_equal(
        result,
        pd.Series([np.nan, np.nan, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]),
        check_names=False,
    )


def test_rsi_of_rising_series_reaches_100():
    # Proves a consistently rising series produces the maximum RSI after warm-up.
    result = rsi(pd.Series(range(1, 31), dtype=float), 14)
    assert result.iloc[13] == 100.0
    assert result.iloc[-1] == 100.0


def test_macd_returns_line_signal_and_histogram():
    # Proves MACD outputs aligned series with the histogram equal to line minus signal.
    close = pd.Series(np.linspace(100, 140, 60))
    line, signal, histogram = macd(close)
    assert len(line) == len(signal) == len(histogram) == len(close)
    np.testing.assert_allclose(
        histogram.dropna(),
        (line - signal).dropna(),
        equal_nan=True,
    )


def test_bollinger_bands_have_expected_middle_and_order():
    # Proves Bollinger bands use SMA as the middle band and bracket it correctly.
    close = pd.Series(range(1, 26), dtype=float)
    upper, middle, lower = bollinger_bands(close, period=5, std_dev=2)
    assert middle.iloc[4] == 3.0
    assert upper.iloc[4] > middle.iloc[4] > lower.iloc[4]


def test_atr_uses_true_range_and_wilder_warmup():
    # Proves ATR emits NaN only during warm-up and computes a positive volatility value.
    close = pd.Series([10.0, 11.0, 10.5, 12.0, 11.5, 13.0])
    high = close + 1
    low = close - 1
    result = atr(high, low, close, period=3)
    assert result.iloc[:2].isna().all()
    assert result.iloc[2] == 2.0
    assert result.iloc[-1] > 0
