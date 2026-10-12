"""Price and RSI alerts with ownership-safe CRUD and a resilient checker."""

import logging
import math
from datetime import datetime, timezone
from typing import Awaitable, Callable

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from auth import get_current_user
from database import get_db
from models import Alert, Instrument, User
from services.data_fetcher import (
    ALL_SYMBOLS,
    _create_instrument,
    fetch_and_store,
    get_instrument_id,
    get_latest_quote,
)
from services.indicators import rsi

logger = logging.getLogger(__name__)
router = APIRouter()

ALERT_TYPES = {"price_above", "price_below", "rsi_above", "rsi_below"}
PRICE_TYPES = {"price_above", "price_below"}
RSI_TYPES = {"rsi_above", "rsi_below"}


class AlertCreate(BaseModel):
    symbol: str
    alert_type: str
    threshold: float
    interval: str = "1d"
    message: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def validate_threshold(self):
        self.alert_type = self.alert_type.lower()
        if self.alert_type not in ALERT_TYPES:
            raise ValueError("alert_type must be one of price_above, price_below, rsi_above, rsi_below")
        if not math.isfinite(self.threshold):
            raise ValueError("threshold must be finite")
        if self.alert_type in PRICE_TYPES and self.threshold <= 0:
            raise ValueError("Price threshold must be greater than zero")
        if self.alert_type in RSI_TYPES and not 0 <= self.threshold <= 100:
            raise ValueError("RSI threshold must be between 0 and 100")
        if not self.interval:
            raise ValueError("interval must not be empty")
        return self


class AlertResponse(BaseModel):
    alert_id: int
    symbol: str
    alert_type: str
    threshold: float
    interval: str
    message: str
    status: str
    created_at: datetime
    triggered_at: datetime | None
    triggered_value: float | None


def _response(alert: Alert, symbol: str) -> dict:
    return {
        "alert_id": alert.alert_id,
        "symbol": symbol,
        "alert_type": alert.alert_type,
        "threshold": alert.threshold,
        "interval": alert.interval,
        "message": alert.message,
        "status": alert.status,
        "created_at": alert.created_at,
        "triggered_at": alert.triggered_at,
        "triggered_value": alert.triggered_value,
    }


async def _get_or_create_instrument(symbol: str, db: AsyncSession) -> int:
    instrument_id = await get_instrument_id(symbol, db)
    return instrument_id if instrument_id is not None else await _create_instrument(symbol, db)


@router.post("", response_model=AlertResponse, status_code=status.HTTP_201_CREATED)
async def create_alert(
    data: AlertCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    symbol = data.symbol.upper()
    if symbol not in ALL_SYMBOLS:
        raise HTTPException(status_code=422, detail=f"Unsupported symbol {symbol}")

    active_count = await db.scalar(
        select(func.count(Alert.alert_id)).where(Alert.user_id == user.user_id, Alert.status == "active")
    )
    if active_count >= 20:
        raise HTTPException(status_code=409, detail="A user may have at most 20 active alerts")

    instrument_id = await _get_or_create_instrument(symbol, db)
    alert = Alert(
        user_id=user.user_id,
        instrument_id=instrument_id,
        alert_type=data.alert_type,
        threshold=data.threshold,
        interval=data.interval,
        message=data.message,
        status="active",
    )
    db.add(alert)
    await db.commit()
    await db.refresh(alert)
    return _response(alert, symbol)


@router.get("", response_model=list[AlertResponse])
async def list_alerts(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    rows = await db.execute(
        select(Alert, Instrument.symbol)
        .join(Instrument, Instrument.instrument_id == Alert.instrument_id)
        .where(Alert.user_id == user.user_id)
        .order_by(Alert.created_at.desc(), Alert.alert_id.desc())
    )
    return [_response(alert, symbol) for alert, symbol in rows.all()]


@router.delete("/{alert_id}", response_model=AlertResponse)
async def cancel_alert(
    alert_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    row = await db.execute(
        select(Alert, Instrument.symbol)
        .join(Instrument, Instrument.instrument_id == Alert.instrument_id)
        .where(Alert.alert_id == alert_id, Alert.user_id == user.user_id)
    )
    found = row.one_or_none()
    if found is None:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert, symbol = found
    if alert.status != "active":
        raise HTTPException(status_code=409, detail="Only active alerts can be cancelled")
    alert.status = "cancelled"
    await db.commit()
    await db.refresh(alert)
    return _response(alert, symbol)


QuoteFn = Callable[[str], Awaitable[dict]]
CandlesFn = Callable[[str, str, str, AsyncSession], Awaitable[pd.DataFrame]]


async def check_alerts_once(
    db: AsyncSession,
    get_quote: QuoteFn = get_latest_quote,
    get_candles: CandlesFn = fetch_and_store,
) -> int:
    """Evaluate active alerts once and return the number successfully triggered."""
    rows = await db.execute(
        select(Alert, Instrument.symbol)
        .join(Instrument, Instrument.instrument_id == Alert.instrument_id)
        .where(Alert.status == "active")
    )
    grouped: dict[str, list[tuple[Alert, str]]] = {}
    for alert, symbol in rows.all():
        grouped.setdefault(symbol, []).append((alert, symbol))

    quotes: dict[str, float] = {}
    candles: dict[tuple[str, str], pd.DataFrame] = {}
    triggered = 0
    for symbol, alerts in grouped.items():
        if any(alert.alert_type in PRICE_TYPES for alert, _ in alerts):
            try:
                quote = await get_quote(symbol)
                value = quote.get("price") if quote else None
                if value is not None and math.isfinite(float(value)) and float(value) > 0:
                    quotes[symbol] = float(value)
            except Exception:
                logger.exception("Failed to fetch quote for alert symbol %s", symbol)

        for alert, _ in alerts:
            if alert.alert_type not in RSI_TYPES:
                continue
            key = (symbol, alert.interval)
            if key in candles:
                continue
            try:
                candles[key] = await get_candles(symbol, alert.interval, "3mo", db)
            except Exception:
                logger.exception("Failed to fetch candles for alert symbol %s interval %s", symbol, alert.interval)

    for symbol, alerts in grouped.items():
        for alert, _ in alerts:
            value = quotes.get(symbol)
            if alert.alert_type in RSI_TYPES:
                df = candles.get((symbol, alert.interval))
                if df is None or df.empty or "close" not in df:
                    continue
                values = rsi(df["close"].astype(float)).dropna()
                if values.empty or not math.isfinite(float(values.iloc[-1])):
                    continue
                value = float(values.iloc[-1])
            if value is None:
                continue
            matched = (
                value > alert.threshold if alert.alert_type.endswith("_above")
                else value < alert.threshold
            )
            if not matched:
                continue
            result = await db.execute(
                update(Alert)
                .where(Alert.alert_id == alert.alert_id, Alert.status == "active")
                .values(
                    status="triggered",
                    triggered_at=datetime.now(timezone.utc),
                    triggered_value=value,
                )
            )
            if result.rowcount:
                triggered += 1
    await db.commit()
    return triggered
