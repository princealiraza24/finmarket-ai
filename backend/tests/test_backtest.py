from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

import routers.backtest as backtest


def bars(count=40, opens=None, closes=None, lows=None):
    opens = opens or [100.0] * count
    closes = closes or [100.0] * count
    lows = lows or [99.0] * count
    timestamps = [
        datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(hours=index)
        for index in range(count)
    ]
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": opens,
            "high": [max(o, c) + 1 for o, c in zip(opens, closes)],
            "low": lows,
            "close": closes,
        }
    )


def controlled_indicators(monkeypatch, entry_at=30, exit_at=None, atr_value=1.0):
    def fake_rsi(series, period):
        return pd.Series(np.full(len(series), 50.0), index=series.index)

    def fake_macd(series):
        histogram = np.zeros(len(series))
        histogram[entry_at] = 1.0
        if exit_at is not None:
            histogram[exit_at - 1] = 1.0
            histogram[exit_at] = -1.0
        series_result = pd.Series(histogram, index=series.index)
        return series_result, series_result, series_result

    def fake_atr(high, low, close, period):
        return pd.Series(np.full(len(close), atr_value), index=close.index)

    monkeypatch.setattr(backtest, "rsi", fake_rsi)
    monkeypatch.setattr(backtest, "macd", fake_macd)
    monkeypatch.setattr(backtest, "compute_atr", fake_atr)


def test_entries_and_signal_exits_fill_next_bar_open(monkeypatch):
    # Proves signals execute on the next bar open instead of the signal bar close.
    controlled_indicators(monkeypatch, exit_at=33)
    frame = bars(
        opens=[100.0] * 40,
        closes=[100.0] * 40,
    )
    frame.loc[30, "close"] = 101.0
    frame.loc[31, "open"] = 107.0
    frame.loc[31, "high"] = 108.0
    frame.loc[31, "low"] = 106.0
    frame.loc[31:33, "close"] = 107.0
    frame.loc[31:33, "high"] = 108.0
    frame.loc[31:33, "low"] = 106.0
    frame.loc[33, "close"] = 102.0
    frame.loc[34, "open"] = 103.0
    result = backtest._run_backtest(frame, 10000, 1)
    assert result["trades"][0]["entry_price"] == 107.0
    assert result["trades"][0]["exit_price"] == 103.0


@pytest.mark.parametrize(
    ("bar_open", "expected_exit"),
    [(100.0, 98.0), (97.0, 97.0)],
)
def test_stop_uses_low_and_handles_gap_fill(monkeypatch, bar_open, expected_exit):
    # Proves an intrabar low triggers the stop and a gap below it fills at the open.
    controlled_indicators(monkeypatch)
    frame = bars()
    frame.loc[32, "open"] = bar_open
    frame.loc[32, "low"] = 94.0
    result = backtest._run_backtest(frame, 10000, 1)
    trade = result["trades"][0]
    assert trade["exit_reason"] == "stop_loss"
    assert trade["exit_price"] == expected_exit


def test_mark_to_market_includes_unrealised_drawdown(monkeypatch):
    # Proves open-position losses appear in the equity curve and drawdown before exit.
    controlled_indicators(monkeypatch)
    frame = bars(closes=[100.0] * 40)
    frame.loc[31:, "close"] = [100 - index for index in range(9)]
    result = backtest._run_backtest(frame, 10000, 1)
    assert result["metrics"]["max_drawdown_pct"] > 0
    assert min(point["equity"] for point in result["equity_curve"]) < 10000


def test_fees_slippage_and_leverage_cap_position(monkeypatch):
    # Proves costs affect fills and the notional position is capped by max leverage.
    controlled_indicators(monkeypatch)
    frame = bars()
    result = backtest._run_backtest(
        frame,
        1000,
        10,
        fee_pct=1,
        slippage_pct=1,
        max_leverage=1,
    )
    assert result["assumptions"]["fee_pct_per_side"] == 1
    assert result["assumptions"]["slippage_pct_per_side"] == 1
    assert all(trade["units"] * trade["entry_price"] <= 1000 for trade in result["trades"])


def test_interval_sharpe_assumptions_and_timestamps(monkeypatch):
    # Proves interval-aware annualisation and full timestamps are returned.
    controlled_indicators(monkeypatch, exit_at=33)
    result = backtest._run_backtest(
        bars(),
        10000,
        1,
        interval="15m",
    )
    assert result["assumptions"]["sharpe_annualisation_bars"] == 6552
    assert "T" in result["equity_curve"][0]["timestamp"]
    assert "T" in result["trades"][0]["entry_timestamp"]


def test_benchmark_and_additive_metrics_are_returned(monkeypatch):
    # Proves buy-and-hold output and the new trade metrics are additive to the response.
    controlled_indicators(monkeypatch, exit_at=33)
    result = backtest._run_backtest(bars(), 10000, 1)
    assert len(result["benchmark_curve"]) == len(result["equity_curve"])
    assert "benchmark_return_pct" in result["metrics"]
    assert "profit_factor" in result["metrics"]
    assert "average_trade" in result["metrics"]
    assert "assumptions" in result
