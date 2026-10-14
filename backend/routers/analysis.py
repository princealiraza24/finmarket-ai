import logging
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from database import get_db
from auth import get_current_user
from models import Instrument, ModelRun, Prediction, User
from services.data_fetcher import get_instrument_id
from services.ml_model import ml_model
from services.model_comparison import (
    ComparisonInProgress,
    ComparisonServiceError,
    EvaluationTimeout,
    InsufficientDataError,
    compare_models,
    get_latest_comparison,
)
from sqlalchemy import select

router = APIRouter()
logger = logging.getLogger(__name__)


class TrainRequest(BaseModel):
    symbol: str
    interval: str = "1d"
    period: str = "2y"


@router.get("/model-runs")
async def model_runs(
    symbol: str | None = Query(None),
    interval: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    statement = (
        select(ModelRun, Instrument.symbol)
        .join(Instrument, Instrument.instrument_id == ModelRun.instrument_id)
        .where(~ModelRun.model_name.like("compare:%"))
        .order_by(ModelRun.created_at.desc(), ModelRun.run_id.desc())
        .limit(limit)
    )
    if symbol:
        statement = statement.where(Instrument.symbol == symbol.upper())
    if interval:
        statement = statement.where(ModelRun.interval == interval)
    rows = (await db.execute(statement)).all()
    return [
        {
            "run_id": run.run_id,
            "model_name": run.model_name,
            "model_version": run.model_version,
            "dataset_version": run.dataset_version,
            "symbol": instrument_symbol,
            "instrument_id": run.instrument_id,
            "interval": run.interval,
            "metrics": run.metrics,
            "created_at": run.created_at,
        }
        for run, instrument_symbol in rows
    ]


@router.post("/compare/{symbol}")
async def compare(
    symbol: str,
    interval: str = Query("1d"),
    period: str | None = Query(None),
    n_splits: int = Query(5, ge=3, le=10),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    symbol = symbol.upper()
    try:
        return await compare_models(db, symbol, interval, period, n_splits)
    except ComparisonInProgress as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except InsufficientDataError as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Insufficient data for n_splits={exc.n_splits}: required rows "
                f"{exc.required_rows}, available rows {exc.available_rows}. "
                "Try a longer period or fewer splits."
            ),
        )
    except EvaluationTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc))
    except ComparisonServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception:
        logger.exception(
            "Unexpected comparison failure for %s at interval %s",
            symbol,
            interval,
        )
        await db.rollback()
        raise HTTPException(status_code=500, detail="Comparison failed unexpectedly")


@router.get("/compare/{symbol}/latest")
async def latest_comparison(
    symbol: str,
    interval: str = Query("1d"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    symbol = symbol.upper()
    try:
        result = await get_latest_comparison(db, symbol, interval)
    except ComparisonServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=f"No complete comparison exists for {symbol} at interval {interval}",
        )
    return result


@router.post("/train")
async def train_model(
    data: TrainRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Train (or retrain) the ML model for a given symbol and interval.
    This may take 5-15 seconds depending on the dataset size.
    """
    symbol = data.symbol.upper()
    try:
        metrics = await ml_model.train(symbol, data.interval, data.period, db)
        return {
            "status": "success",
            "symbol": symbol,
            "interval": data.interval,
            "metrics": metrics,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Training failed: {str(e)}")


@router.get("/predict/{symbol}")
async def predict(
    symbol: str,
    interval: str = Query("1d"),
    period: str = Query("2y"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Get the ML prediction signal for the latest bar of a symbol.
    Returns: BUY, SELL, or HOLD with confidence score.
    """
    symbol = symbol.upper()
    try:
        result = await ml_model.predict(symbol, interval, period, db)

        # Persist the signal in the `predictions` table (audit trail for the report)
        instrument_id = await get_instrument_id(symbol, db)
        if instrument_id is not None and "signal" in result:
            db.add(Prediction(
                instrument_id=instrument_id,
                timestamp=datetime.now(timezone.utc),
                model_version="rf_v1",
                prediction=result["signal"],
                confidence=result.get("confidence", 0.0),
            ))
            await db.commit()

        return {"symbol": symbol, "interval": interval, **result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Prediction failed: {str(e)}")


@router.get("/feature-importance/{symbol}")
async def feature_importance(
    symbol: str,
    interval: str = Query("1d"),
    period: str = Query("2y"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """
    Return feature importances for the trained model (for chart display).
    """
    symbol = symbol.upper()
    try:
        result = await ml_model.predict(symbol, interval, period, db)
        importances = result.get("feature_importances", {})
        # Sort by importance descending
        sorted_items = sorted(importances.items(), key=lambda x: x[1], reverse=True)
        return {
            "symbol": symbol,
            "interval": interval,
            "features": [{"name": k, "importance": v} for k, v in sorted_items],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/model-status/{symbol}")
async def model_status(
    symbol: str,
    interval: str = Query("1d"),
    _: User = Depends(get_current_user),
):
    """Check whether a trained model exists for a symbol/interval."""
    symbol = symbol.upper()
    exists = ml_model.model_exists(symbol, interval)
    return {"symbol": symbol, "interval": interval, "model_trained": exists}
