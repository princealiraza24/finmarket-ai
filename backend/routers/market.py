import asyncio
import json
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, Query
from sqlalchemy.ext.asyncio import AsyncSession
from database import AsyncSessionLocal, get_db
from auth import get_current_user, get_user_from_token
from models import User
from services.data_fetcher import (
    fetch_and_store,
    df_to_ohlcv_list,
    get_latest_quote,
    SUPPORTED_SYMBOLS,
    ALL_SYMBOLS,
)

router = APIRouter()

VALID_INTERVALS = {"1d", "1h", "15m", "5m", "1wk"}
VALID_PERIODS = {"1mo", "3mo", "6mo", "1y", "2y", "5y"}


@router.get("/symbols")
async def get_symbols():
    """Return the supported symbols grouped by asset class."""
    return SUPPORTED_SYMBOLS


@router.get("/ohlcv")
async def get_ohlcv(
    symbol: str = Query(..., description="Ticker symbol e.g. AAPL, EURUSD=X"),
    interval: str = Query("1d", description="Bar interval: 1d, 1h, 15m, 5m, 1wk"),
    period: str = Query("3mo", description="Lookback period: 1mo, 3mo, 6mo, 1y, 2y, 5y"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Return OHLCV candle data for a symbol. Cached in SQLite."""
    symbol = symbol.upper()
    if interval not in VALID_INTERVALS:
        raise HTTPException(status_code=400, detail=f"Invalid interval. Choose from {VALID_INTERVALS}")
    if period not in VALID_PERIODS:
        raise HTTPException(status_code=400, detail=f"Invalid period. Choose from {VALID_PERIODS}")

    df = await fetch_and_store(symbol, interval, period, db)
    if df.empty:
        raise HTTPException(status_code=404, detail=f"No data found for {symbol}")

    return {
        "symbol": symbol,
        "interval": interval,
        "period": period,
        "count": len(df),
        "data": df_to_ohlcv_list(df),
    }


@router.get("/quote/{symbol}")
async def get_quote(
    symbol: str,
    _: User = Depends(get_current_user),
):
    """Return the latest price and % change for a symbol."""
    quote = await get_latest_quote(symbol.upper())
    if quote.get("price") is None:
        raise HTTPException(status_code=404, detail=f"Could not fetch quote for {symbol}")
    return quote


@router.get("/quotes")
async def get_all_quotes(_: User = Depends(get_current_user)):
    """Return latest quotes for all supported symbols (runs in parallel)."""
    tasks = [get_latest_quote(sym) for sym in ALL_SYMBOLS]
    quotes = await asyncio.gather(*tasks, return_exceptions=True)
    result = []
    for q in quotes:
        if isinstance(q, Exception):
            continue
        if q.get("price") is not None:
            result.append(q)
    return result


@router.websocket("/ws/{symbol}")
async def market_websocket(websocket: WebSocket, symbol: str, token: str = Query(default="")):
    """
    WebSocket that pushes a live quote every 15 seconds.
    Connect with:  ws://localhost:8000/market/ws/AAPL?token=<JWT>

    Security: the JWT must be valid and the symbol must be one we support.
    Otherwise the socket is closed right after connecting, with code 1008 (policy violation).
    """
    symbol = symbol.upper()

    # Accept first, THEN validate: if we refused the handshake, browsers would
    # only see a generic code 1006 and could not tell "rejected" from "network
    # error". Closing after accept lets the client receive our 1008 code.
    await websocket.accept()

    # Authenticate. A short-lived DB session is used only for this check.
    async with AsyncSessionLocal() as db:
        user = await get_user_from_token(token, db) if token else None
    if user is None or symbol not in ALL_SYMBOLS:
        await websocket.close(code=1008)
        return

    try:
        while True:
            quote = await get_latest_quote(symbol)
            await websocket.send_text(json.dumps(quote))
            await asyncio.sleep(15)
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass
