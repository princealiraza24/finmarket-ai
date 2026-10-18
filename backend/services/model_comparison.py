"""Async orchestration and persistence for model comparisons."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import defaultdict
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import Instrument, ModelRun
from services.data_fetcher import (
    ALL_SYMBOLS,
    INTRADAY_INTERVALS,
    _MAX_RANGE_PER_INTERVAL,
    _PERIOD_SPAN,
    _load_from_db,
    fetch_and_store,
    get_instrument_id,
)
from services.ml_model import _engineer_features
from services.model_evaluation import (
    EvaluationTimeout,
    InsufficientDataError,
    evaluate_models,
)

COMPARISON_PREFIX = "compare:"
MODEL_VERSION = "comparison_v1"
logger = logging.getLogger(__name__)
ALLOWED_INTERVALS = frozenset({"1d", *INTRADAY_INTERVALS, *_MAX_RANGE_PER_INTERVAL})
ALLOWED_PERIODS = frozenset(_PERIOD_SPAN)
_locks: dict[str, asyncio.Lock] = {}


class ComparisonServiceError(RuntimeError):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class ComparisonInProgress(ComparisonServiceError):
    def __init__(self, symbol: str, interval: str) -> None:
        super().__init__(
            f"A comparison for {symbol} at interval {interval} is already running",
            409,
        )


def default_period(interval: str) -> str:
    """Use the fetcher's longest supported range for this interval."""
    return _MAX_RANGE_PER_INTERVAL.get(interval, "max")


def _lock_for(symbol: str, interval: str) -> asyncio.Lock:
    return _locks.setdefault(f"{symbol}|{interval}", asyncio.Lock())


def _response(
    symbol: str,
    interval: str,
    period: str,
    evaluation: dict[str, object],
    rows: list[ModelRun],
) -> dict[str, object]:
    models = []
    for row in sorted(rows, key=lambda item: item.run_id):
        models.append({
            "model_name": row.model_name.removeprefix(COMPARISON_PREFIX),
            "run_id": row.run_id,
            "metrics": row.metrics,
        })
    return {
        "comparison_id": evaluation["comparison_id"],
        "symbol": symbol,
        "interval": interval,
        "period": period,
        "rows_used": evaluation["rows_used"],
        "horizon": evaluation["horizon"],
        "n_splits": evaluation["n_splits"],
        "models": models,
    }


async def _persist(
    db: AsyncSession,
    symbol: str,
    interval: str,
    period: str,
    comparison_id: str,
    evaluation: dict[str, object],
    df: pd.DataFrame,
) -> list[ModelRun]:
    instrument_id = await db.scalar(
        select(Instrument.instrument_id).where(Instrument.symbol == symbol)
    )
    if instrument_id is None:
        raise ComparisonServiceError(f"Unknown symbol: {symbol}", 404)

    first_timestamp = df["timestamp"].iloc[0]
    last_timestamp = df["timestamp"].iloc[-1]
    if hasattr(first_timestamp, "isoformat"):
        first_timestamp = first_timestamp.isoformat()
    if hasattr(last_timestamp, "isoformat"):
        last_timestamp = last_timestamp.isoformat()
    rows_used = int(evaluation["rows_used"])
    dataset_version = (
        f"{symbol}|{interval}|{first_timestamp}|{last_timestamp}|{rows_used}"
    )
    rows = []
    for model_name, metrics in evaluation["models"].items():
        stored_metrics = dict(metrics)
        stored_metrics["period"] = period
        rows.append(ModelRun(
            model_name=f"{COMPARISON_PREFIX}{model_name}",
            model_version=MODEL_VERSION,
            dataset_version=dataset_version,
            instrument_id=instrument_id,
            interval=interval,
            metrics=stored_metrics,
            created_at=datetime.now(timezone.utc),
        ))
    db.add_all(rows)
    await db.commit()
    return rows


async def compare_models(
    db: AsyncSession,
    symbol: str,
    interval: str,
    period: str | None,
    n_splits: int,
) -> dict[str, object]:
    if symbol not in ALL_SYMBOLS:
        raise ComparisonServiceError(f"Unknown symbol: {symbol}", 404)
    if not 3 <= n_splits <= 10:
        raise ComparisonServiceError("n_splits must be between 3 and 10", 422)
    if interval not in ALLOWED_INTERVALS:
        allowed = ", ".join(sorted(ALLOWED_INTERVALS))
        raise ComparisonServiceError(
            f"Invalid interval {interval}. Allowed values: {allowed}", 422
        )
    if period is not None and period not in ALLOWED_PERIODS:
        allowed = ", ".join(sorted(ALLOWED_PERIODS))
        raise ComparisonServiceError(
            f"Invalid period {period}. Allowed values: {allowed}", 422
        )

    selected_period = period or default_period(interval)
    lock = _lock_for(symbol, interval)
    if lock.locked():
        raise ComparisonInProgress(symbol, interval)

    async with lock:
        try:
            df = await fetch_and_store(symbol, interval, selected_period, db)
        except Exception as exc:
            await db.rollback()
            logger.exception(
                "Market data load failed for %s at interval %s",
                symbol,
                interval,
            )
            raise ComparisonServiceError(
                "Could not load market data", 502
            ) from exc
        instrument_id = await get_instrument_id(symbol, db)
        if instrument_id is not None:
            stored_df = await _load_from_db(instrument_id, interval, db)
            if len(stored_df) > len(df):
                df = stored_df
        feature_frame, labels = _engineer_features(df)
        comparison_id = str(uuid.uuid4())
        evaluation = await asyncio.to_thread(
            evaluate_models,
            feature_frame,
            labels,
            n_splits=n_splits,
            comparison_id=comparison_id,
        )
        rows = await _persist(
            db, symbol, interval, selected_period, comparison_id, evaluation, df
        )
        return _response(symbol, interval, selected_period, evaluation, rows)


async def get_latest_comparison(
    db: AsyncSession, symbol: str, interval: str
) -> dict[str, object] | None:
    instrument_id = await db.scalar(
        select(Instrument.instrument_id).where(Instrument.symbol == symbol)
    )
    if instrument_id is None:
        raise ComparisonServiceError(f"Unknown symbol: {symbol}", 404)

    result = await db.execute(
        select(ModelRun)
        .where(
            ModelRun.instrument_id == instrument_id,
            ModelRun.interval == interval,
            ModelRun.model_name.like(f"{COMPARISON_PREFIX}%"),
        )
        .order_by(ModelRun.created_at.desc(), ModelRun.run_id.desc())
    )
    grouped: dict[str, list[ModelRun]] = defaultdict(list)
    for row in result.scalars():
        comparison_id = row.metrics.get("comparison_id")
        if comparison_id:
            grouped[comparison_id].append(row)

    complete = [
        rows for rows in grouped.values()
        if {row.model_name.removeprefix(COMPARISON_PREFIX) for row in rows}
        == {"logistic_regression", "random_forest", "gradient_boosting", "baseline"}
    ]
    if not complete:
        return None
    rows = max(complete, key=lambda items: max(row.run_id for row in items))
    first = rows[0]
    metrics = first.metrics
    return _response(
        symbol,
        interval,
        metrics.get("period", "unknown"),
        {
            "comparison_id": metrics["comparison_id"],
            "rows_used": metrics["rows_used"],
            "horizon": metrics["horizon"],
            "n_splits": metrics["n_splits"],
        },
        rows,
    )
