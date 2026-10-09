from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from auth import get_current_user
from models import Instrument, RiskRecord, User
from sqlalchemy import select
from services.risk_engine import position_size, risk_reward, atr_stop_suggestion
from services.data_fetcher import fetch_and_store, get_instrument_id
from services.indicators import atr as compute_atr

router = APIRouter()


class PositionSizeRequest(BaseModel):
    account_size: float = Field(..., gt=0, description="Account balance in USD")
    risk_pct: float = Field(1.0, gt=0, le=100, description="Risk percentage per trade")
    entry: float = Field(..., gt=0, description="Entry price")
    stop_loss: float = Field(..., gt=0, description="Stop-loss price")


class RiskRewardRequest(BaseModel):
    entry: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    take_profit: float = Field(..., gt=0)


class ATRStopRequest(BaseModel):
    symbol: str
    interval: str = "1d"
    period: str = "3mo"
    direction: str = Field(..., pattern="^(LONG|SHORT|long|short)$")
    entry: float = Field(..., gt=0)
    multiplier: float = Field(2.0, ge=0.5, le=5.0)


@router.post("/position-size")
async def calc_position_size(
    data: PositionSizeRequest,
    _: User = Depends(get_current_user),
):
    """Calculate position size from account risk parameters."""
    try:
        result = position_size(
            account_size=data.account_size,
            risk_pct=data.risk_pct,
            entry=data.entry,
            stop_loss=data.stop_loss,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/risk-reward")
async def calc_risk_reward(
    data: RiskRewardRequest,
    _: User = Depends(get_current_user),
):
    """Calculate risk/reward ratio for a trade setup."""
    try:
        result = risk_reward(
            entry=data.entry,
            stop_loss=data.stop_loss,
            take_profit=data.take_profit,
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/atr-stop")
async def calc_atr_stop(
    data: ATRStopRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Suggest stop-loss and take-profit levels based on the symbol's current ATR.
    """
    symbol = data.symbol.upper()
    try:
        df = await fetch_and_store(symbol, data.interval, data.period, db)
        if df.empty:
            raise HTTPException(status_code=404, detail=f"No data for {symbol}")

        atr_series = compute_atr(
            df["high"].astype(float),
            df["low"].astype(float),
            df["close"].astype(float),
            14,
        )
        latest_atr = float(atr_series.dropna().iloc[-1])

        result = atr_stop_suggestion(
            entry=data.entry,
            atr_value=latest_atr,
            direction=data.direction,
            multiplier=data.multiplier,
        )
        return result
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Saved trade plans  ->  table `risk_records`
# ---------------------------------------------------------------------------
class SaveRiskRequest(BaseModel):
    symbol: str
    account_size: float = Field(..., gt=0)
    risk_pct: float = Field(1.0, gt=0, le=100)
    entry: float = Field(..., gt=0)
    stop_loss: float = Field(..., gt=0)
    take_profit: float = Field(..., gt=0)


@router.post("/records", status_code=201)
async def save_risk_record(
    data: SaveRiskRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Validate a trade plan, calculate position size, and save it for this user."""
    # A valid LONG has stop < entry < target; a valid SHORT has target < entry < stop.
    is_long = data.stop_loss < data.entry < data.take_profit
    is_short = data.take_profit < data.entry < data.stop_loss
    if not (is_long or is_short):
        raise HTTPException(
            status_code=400,
            detail="Invalid levels: stop-loss and take-profit must be on opposite sides of entry.",
        )

    symbol = data.symbol.upper()
    instrument_id = await get_instrument_id(symbol, db)
    if instrument_id is None:
        raise HTTPException(status_code=404, detail=f"Unknown symbol {symbol}. Load its chart first.")

    try:
        sizing = position_size(data.account_size, data.risk_pct, data.entry, data.stop_loss)
        rr = risk_reward(data.entry, data.stop_loss, data.take_profit)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    record = RiskRecord(
        user_id=user.user_id, instrument_id=instrument_id,
        entry=data.entry, stop_loss=data.stop_loss, take_profit=data.take_profit,
        risk_amount=sizing["risk_amount"], position_size=sizing["units"],
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return {"risk_id": record.risk_id, "direction": "LONG" if is_long else "SHORT", **sizing, **rr}


@router.get("/records")
async def list_risk_records(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """The 50 most recent trade plans of the logged-in user."""
    rows = (
        await db.execute(
            select(RiskRecord, Instrument.symbol)
            .join(Instrument, Instrument.instrument_id == RiskRecord.instrument_id)
            .where(RiskRecord.user_id == user.user_id)
            .order_by(RiskRecord.created_at.desc()).limit(50)
        )
    ).all()
    return [
        {"risk_id": r.risk_id, "symbol": symbol, "entry": r.entry,
         "stop_loss": r.stop_loss, "take_profit": r.take_profit,
         "risk_amount": r.risk_amount, "position_size": r.position_size,
         "created_at": r.created_at}
        for r, symbol in rows
    ]
