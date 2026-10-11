import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from auth import get_current_user
from models import User
from services.data_fetcher import fetch_and_store
from services.indicators import rsi, macd, bollinger_bands, atr as compute_atr
from services.ml_model import ml_model

router = APIRouter()


class BacktestRequest(BaseModel):
    symbol: str
    interval: str = "1d"
    period: str = "2y"
    initial_capital: float = Field(10000.0, gt=0)
    risk_pct: float = Field(1.0, gt=0, le=10)
    fee_pct: float = Field(0.0, ge=0, le=10)
    slippage_pct: float = Field(0.0, ge=0, le=10)
    max_leverage: float = Field(1.0, gt=0, le=20)


def _run_backtest(
    df: pd.DataFrame,
    initial_capital: float,
    risk_pct: float,
    fee_pct: float = 0.0,
    slippage_pct: float = 0.0,
    max_leverage: float = 1.0,
    interval: str = "1d",
) -> dict:
    """
    Signal-based backtest of a MACD momentum strategy with ATR risk control.

    Rules
    -----
    Entry (long):  MACD histogram crosses from <= 0 to > 0 (bullish momentum shift).
    Exit:          histogram crosses back below 0, RSI exceeds 70 (overbought),
                   or price hits the ATR-based stop-loss.
    Sizing:        risk `risk_pct` of current equity per trade, stop placed at
                   2 x ATR from entry, so units = risk_amount / (2 x ATR).
    """
    close = df["close"].astype(float).reset_index(drop=True)
    open_prices = df["open"].astype(float).reset_index(drop=True)
    high = df["high"].astype(float).reset_index(drop=True)
    low = df["low"].astype(float).reset_index(drop=True)
    timestamps = df["timestamp"].reset_index(drop=True)

    rsi_vals = rsi(close, 14).reset_index(drop=True)
    _, _, hist = macd(close)
    hist = hist.reset_index(drop=True)
    atr_vals = compute_atr(high, low, close, 14).reset_index(drop=True)

    cash = initial_capital
    position = None
    trades: list[dict] = []
    equity_curve: list[dict] = []
    pending_action = None

    start_idx = 30  # leave room for indicator warm-up

    def execution_price(price: float, side: str) -> float:
        factor = 1 + slippage_pct / 100 if side == "buy" else 1 - slippage_pct / 100
        return price * factor

    def close_position(price, timestamp, reason):
        nonlocal cash, position
        fill = execution_price(price, "sell")
        notional = fill * position["units"]
        exit_fee = notional * fee_pct / 100
        cash += notional - exit_fee
        pnl = cash - position["cash_before_entry"]
        trades.append({
            "entry_date": position["entry_timestamp"],
            "exit_date": timestamp,
            "entry_timestamp": position["entry_timestamp"],
            "exit_timestamp": timestamp,
            "entry_price": round(position["entry"], 5),
            "exit_price": round(fill, 5),
            "units": round(position["units"], 4),
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl / position["cash_before_entry"] * 100, 3),
            "exit_reason": reason,
        })
        position = None

    def marked_equity(price: float) -> float:
        return cash if position is None else cash + position["units"] * price

    benchmark_units = 0.0
    benchmark_cash = initial_capital

    for i in range(start_idx, len(close)):
        bar_open = float(open_prices.iloc[i])
        price = float(close.iloc[i])
        timestamp = timestamps.iloc[i]
        timestamp_str = timestamp.isoformat() if hasattr(timestamp, "isoformat") else str(timestamp)

        if benchmark_units == 0:
            benchmark_entry = execution_price(bar_open, "buy")
            benchmark_units = initial_capital / benchmark_entry
            benchmark_cash = initial_capital - benchmark_entry * benchmark_units * (1 + fee_pct / 100)
        benchmark_equity = benchmark_cash + benchmark_units * price

        rsi_val = rsi_vals.iloc[i]
        hist_now = hist.iloc[i]
        hist_prev = hist.iloc[i - 1]
        atr_val = atr_vals.iloc[i]

        if pd.isna(rsi_val) or pd.isna(hist_now) or pd.isna(hist_prev) or pd.isna(atr_val):
            equity_curve.append({
                "date": timestamp_str,
                "timestamp": timestamp_str,
                "equity": round(marked_equity(price), 2),
                "benchmark": round(max(benchmark_equity, 0), 2),
            })
            continue

        # Signals generated on this bar are applied to the next bar's open.
        if pending_action == "entry" and position is None and atr_val > 0:
            entry = execution_price(bar_open, "buy")
            equity_before_entry = marked_equity(bar_open)
            stop_distance = atr_val * 2.0
            risk_amount = equity_before_entry * (risk_pct / 100)
            units = risk_amount / stop_distance
            max_value = equity_before_entry * max_leverage
            units = min(units, max_value / (entry * (1 + fee_pct / 100))) if entry > 0 else 0
            entry_fee = entry * units * fee_pct / 100
            if units > 0:
                cash -= entry * units + entry_fee
                position = {
                    "entry": entry,
                    "entry_timestamp": timestamp_str,
                    "stop": entry - stop_distance,
                    "units": units,
                    "cash_before_entry": equity_before_entry,
                }
        elif pending_action == "signal_exit" and position is not None:
            close_position(bar_open, timestamp_str, "signal")
        pending_action = None

        # Stops use the bar low and fill at the stop, unless the bar gapped below it.
        if position is not None and float(low.iloc[i]) <= position["stop"]:
            stop_fill = bar_open if bar_open <= position["stop"] else position["stop"]
            close_position(stop_fill, timestamp_str, "stop_loss")

        current_equity = marked_equity(price)
        equity_curve.append({
            "date": timestamp_str,
            "timestamp": timestamp_str,
            "equity": round(max(current_equity, 0), 2),
            "benchmark": round(max(benchmark_equity, 0), 2),
        })

        if position is None and hist_prev <= 0 < hist_now and atr_val > 0:
            pending_action = "entry"
        elif position is not None and (hist_prev >= 0 > hist_now or rsi_val > 70):
            pending_action = "signal_exit"

    # Close any position still open at the end of the period
    if position is not None:
        final_timestamp = timestamps.iloc[-1]
        final_timestamp_str = final_timestamp.isoformat() if hasattr(final_timestamp, "isoformat") else str(final_timestamp)
        close_position(float(close.iloc[-1]), final_timestamp_str, "end_of_period")
        if equity_curve:
            equity_curve[-1]["equity"] = round(max(cash, 0), 2)

    # Compute metrics
    total_trades = len(trades)
    winning = [t for t in trades if t["pnl"] > 0]
    win_rate = len(winning) / total_trades if total_trades > 0 else 0

    final_equity = cash if position is None else marked_equity(float(close.iloc[-1]))
    total_return_pct = ((final_equity - initial_capital) / initial_capital) * 100

    # Max drawdown
    eq_values = [e["equity"] for e in equity_curve]
    max_dd = 0.0
    if eq_values:
        peak = eq_values[0]
        for v in eq_values:
            if v > peak:
                peak = v
            dd = (peak - v) / peak if peak > 0 else 0
            if dd > max_dd:
                max_dd = dd

    # Sharpe ratio (annualized)
    sharpe = 0.0
    if len(eq_values) > 2:
        eq_arr = np.array(eq_values, dtype=float)
        returns = np.diff(eq_arr) / eq_arr[:-1]
        returns = returns[~np.isnan(returns)]
        annualisation = {"1d": 252, "1h": 252 * 6.5, "15m": 252 * 26, "5m": 252 * 78,
                         "1wk": 52}.get(interval, 252)
        if len(returns) > 1 and returns.std() > 0:
            sharpe = float((returns.mean() / returns.std()) * np.sqrt(annualisation))

    profits = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    losses = abs(sum(t["pnl"] for t in trades if t["pnl"] < 0))
    benchmark_return_pct = 0.0
    if equity_curve:
        benchmark_return_pct = (equity_curve[-1]["benchmark"] / initial_capital - 1) * 100

    return {
        "metrics": {
            "initial_capital": initial_capital,
            "final_equity": round(final_equity, 2),
            "total_return_pct": round(total_return_pct, 2),
            "total_trades": total_trades,
            "winning_trades": len(winning),
            "losing_trades": total_trades - len(winning),
            "win_rate": round(win_rate * 100, 1),
            "max_drawdown_pct": round(max_dd * 100, 2),
            "sharpe_ratio": round(sharpe, 3),
            "profit_factor": round(profits / losses, 3) if losses else (0.0 if not profits else None),
            "average_trade": round(sum(t["pnl"] for t in trades) / total_trades, 2) if total_trades else 0.0,
            "benchmark_return_pct": round(benchmark_return_pct, 2),
        },
        "equity_curve": equity_curve,
        "trades": trades,
        "benchmark_curve": [
            {"timestamp": point["timestamp"], "date": point["date"], "equity": point["benchmark"]}
            for point in equity_curve
        ],
        "assumptions": {
            "execution": "signals and non-stop exits execute at the next bar open",
            "stop_loss": "stop fills at the stop price, or at the bar open when the bar gaps below it",
            "fee_pct_per_side": fee_pct,
            "slippage_pct_per_side": slippage_pct,
            "max_leverage": max_leverage,
            "sharpe_annualisation_bars": {"1d": 252, "1h": 1638, "15m": 6552, "5m": 19656, "1wk": 52}.get(interval, 252),
        },
    }


@router.post("/run")
async def run_backtest(
    data: BacktestRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Run a signal-based backtest for a symbol.
    Uses RSI + MACD crossover signals with ATR-based stop-loss.
    """
    symbol = data.symbol.upper()
    df = await fetch_and_store(symbol, data.interval, data.period, db)
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No data found for {symbol}")

    if len(df) < 60:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient data: {len(df)} bars. Need at least 60 for backtesting.",
        )

    import asyncio
    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(
            None, _run_backtest, df, data.initial_capital, data.risk_pct,
            data.fee_pct, data.slippage_pct, data.max_leverage, data.interval
        )
        return {"symbol": symbol, "interval": data.interval, "period": data.period, **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backtest failed: {str(e)}")
