import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from auth import get_current_user
from models import User
from services.data_fetcher import fetch_and_store
from services.indicators import compute_all
from services.persistence import persist_indicators

logger = logging.getLogger(__name__)

router = APIRouter()

VALID_INTERVALS = {"1d", "1h", "15m", "5m", "1wk"}
VALID_PERIODS = {"1mo", "3mo", "6mo", "1y", "2y", "5y"}


@router.get("/{symbol}")
async def get_indicators(
    symbol: str,
    interval: str = Query("1d"),
    period: str = Query("3mo"),
    indicators: str = Query(
        "sma20,sma50,rsi,macd,bb,atr",
        description="Comma-separated list: sma20,sma50,ema12,ema26,rsi,macd,bb,atr",
    ),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Return computed technical indicators for a symbol.
    Example: GET /indicators/AAPL?interval=1d&period=3mo&indicators=rsi,macd,bb
    """
    symbol = symbol.upper()
    if interval not in VALID_INTERVALS:
        raise HTTPException(status_code=400, detail=f"Invalid interval. Choose from {VALID_INTERVALS}")
    if period not in VALID_PERIODS:
        raise HTTPException(status_code=400, detail=f"Invalid period. Choose from {VALID_PERIODS}")

    selected = [i.strip().lower() for i in indicators.split(",") if i.strip()]

    df = await fetch_and_store(symbol, interval, period, db)
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No market data found for {symbol}")

    result = compute_all(df, selected)
    try:
        await persist_indicators(db, symbol, interval, result)
    except Exception:
        await db.rollback()
        logger.exception("Could not persist indicators for %s %s", symbol, interval)
    return {
        "symbol": symbol,
        "interval": interval,
        "period": period,
        "bar_count": len(df),
        "indicators": result,
    }
