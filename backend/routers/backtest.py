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


def _run_backtest(df: pd.DataFrame, initial_capital: float, risk_pct: float) -> dict:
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
    high = df["high"].astype(float).reset_index(drop=True)
    low = df["low"].astype(float).reset_index(drop=True)
    timestamps = df["timestamp"].reset_index(drop=True)

    rsi_vals = rsi(close, 14).reset_index(drop=True)
    _, _, hist = macd(close)
    hist = hist.reset_index(drop=True)
    atr_vals = compute_atr(high, low, close, 14).reset_index(drop=True)

    equity = initial_capital
    position = None
    trades: list[dict] = []
    equity_curve: list[dict] = []

    start_idx = 30  # leave room for indicator warm-up

    def close_position(price, ts_str, reason):
        nonlocal equity, position
        pnl = (price - position["entry"]) * position["units"]
        equity += pnl
        trades.append({
            "entry_date": position["entry_date"],
            "exit_date": ts_str,
            "entry_price": round(position["entry"], 5),
            "exit_price": round(price, 5),
            "units": round(position["units"], 4),
            "pnl": round(pnl, 2),
            "pnl_pct": round((price / position["entry"] - 1) * 100, 3),
            "exit_reason": reason,
        })
        position = None

    for i in range(start_idx, len(close)):
        price = float(close.iloc[i])
        ts_str = str(timestamps.iloc[i])[:10]

        rsi_val = rsi_vals.iloc[i]
        hist_now = hist.iloc[i]
        hist_prev = hist.iloc[i - 1]
        atr_val = atr_vals.iloc[i]

        if pd.isna(rsi_val) or pd.isna(hist_now) or pd.isna(hist_prev) or pd.isna(atr_val):
            equity_curve.append({"date": ts_str, "equity": round(equity, 2)})
            continue

        # --- ATR stop-loss takes priority ---
        if position is not None and price <= position["stop"]:
            close_position(price, ts_str, "stop_loss")
            equity_curve.append({"date": ts_str, "equity": round(max(equity, 0), 2)})
            continue

        if position is None:
            # Bullish MACD crossover -> enter long
            if hist_prev <= 0 < hist_now and atr_val > 0:
                stop_distance = atr_val * 2.0
                risk_amount = equity * (risk_pct / 100)
                units = risk_amount / stop_distance
                if units > 0:
                    position = {
                        "entry": price,
                        "entry_date": ts_str,
                        "stop": price - stop_distance,
                        "units": units,
                    }
        else:
            # Bearish crossover or overbought -> exit
            if hist_prev >= 0 > hist_now or rsi_val > 70:
                close_position(price, ts_str, "signal")

        equity_curve.append({"date": ts_str, "equity": round(max(equity, 0), 2)})

    # Close any position still open at the end of the period
    if position is not None:
        close_position(float(close.iloc[-1]), str(timestamps.iloc[-1])[:10], "end_of_period")

    # Compute metrics
    total_trades = len(trades)
    winning = [t for t in trades if t["pnl"] > 0]
    win_rate = len(winning) / total_trades if total_trades > 0 else 0

    total_return_pct = ((equity - initial_capital) / initial_capital) * 100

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
        daily_returns = np.diff(eq_arr) / eq_arr[:-1]
        daily_returns = daily_returns[~np.isnan(daily_returns)]
        if len(daily_returns) > 1 and daily_returns.std() > 0:
            sharpe = float((daily_returns.mean() / daily_returns.std()) * np.sqrt(252))

    return {
        "metrics": {
            "initial_capital": initial_capital,
            "final_equity": round(equity, 2),
            "total_return_pct": round(total_return_pct, 2),
            "total_trades": total_trades,
            "winning_trades": len(winning),
            "losing_trades": total_trades - len(winning),
            "win_rate": round(win_rate * 100, 1),
            "max_drawdown_pct": round(max_dd * 100, 2),
            "sharpe_ratio": round(sharpe, 3),
        },
        "equity_curve": equity_curve,
        "trades": trades,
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
            None, _run_backtest, df, data.initial_capital, data.risk_pct
        )
        return {"symbol": symbol, "interval": data.interval, "period": data.period, **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backtest failed: {str(e)}")
