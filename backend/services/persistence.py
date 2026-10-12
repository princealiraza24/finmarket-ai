"""Best-effort persistence for computed indicators and ML training artifacts."""

import math
from datetime import datetime, timezone
from numbers import Integral
from typing import Iterable

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import Feature, Indicator, ModelRun
from services.data_fetcher import get_instrument_id

CHUNK_SIZE = 1000
INDICATOR_LIMIT = 300
FEATURE_LIMIT = 1000


def _finite_float(value) -> float | None:
    if value is None:
        return None
    numeric = float(value)
    return numeric if math.isfinite(numeric) else None


def _timestamp(value) -> datetime:
    if hasattr(value, "to_pydatetime"):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(float(value), tz=timezone.utc)


def _series_times(payload: dict) -> list:
    """
    compute_all() returns each indicator as {"times": [...], "values": [...]}.
    ("timestamps" is accepted as a fallback for older callers.)
    """
    return payload.get("times", payload.get("timestamps", []))


def _indicator_series(name: str, payload: dict) -> Iterable[tuple[str, list, list]]:
    base_names = {
        "sma20": "sma_20",
        "sma50": "sma_50",
        "ema12": "ema_12",
        "ema26": "ema_26",
        "rsi": "rsi_14",
        "atr": "atr_14",
    }
    if name in base_names:
        yield base_names[name], _series_times(payload), payload.get("values", [])
        return
    nested_names = {
        "macd": {"macd": "macd", "signal": "macd_signal", "histogram": "macd_histogram"},
        "bb": {"upper": "bb_upper", "middle": "bb_middle", "lower": "bb_lower"},
    }
    for field, indicator_name in nested_names.get(name, {}).items():
        yield indicator_name, _series_times(payload), payload.get(field, [])


async def persist_indicators(
    db: AsyncSession, symbol: str, interval: str, computed: dict
) -> None:
    """Upsert finite computed indicators and retain only the newest 300 bars."""
    instrument_id = await get_instrument_id(symbol, db)
    if instrument_id is None:
        return

    rows = []
    for key, payload in computed.items():
        if not isinstance(payload, dict):
            continue
        for indicator_name, timestamps, values in _indicator_series(key, payload):
            for timestamp, value in zip(timestamps, values):
                finite = _finite_float(value)
                if finite is not None:
                    rows.append({
                        "instrument_id": instrument_id,
                        "timestamp": _timestamp(timestamp),
                        "indicator_name": f"{indicator_name}@{interval}",
                        "value": finite,
                    })

    rows.sort(key=lambda row: (row["indicator_name"], row["timestamp"]))
    for start in range(0, len(rows), CHUNK_SIZE):
        statement = pg_insert(Indicator).values(rows[start:start + CHUNK_SIZE])
        statement = statement.on_conflict_do_update(
            index_elements=["instrument_id", "timestamp", "indicator_name"],
            set_={"value": statement.excluded.value},
        )
        await db.execute(statement)

    names = sorted({row["indicator_name"] for row in rows})
    for name in names:
        timestamps = (
            await db.execute(
                select(Indicator.timestamp)
                .where(
                    Indicator.instrument_id == instrument_id,
                    Indicator.indicator_name == name,
                )
                .order_by(Indicator.timestamp.desc())
                .offset(INDICATOR_LIMIT)
            )
        ).scalars().all()
        if timestamps:
            await db.execute(
                delete(Indicator).where(
                    Indicator.instrument_id == instrument_id,
                    Indicator.indicator_name == name,
                    Indicator.timestamp.in_(timestamps),
                )
            )
    await db.commit()


async def persist_training_artifacts(
    db: AsyncSession,
    symbol: str,
    interval: str,
    df: pd.DataFrame,
    feature_frame: pd.DataFrame,
    metrics: dict,
) -> None:
    """Persist finite feature rows and one model-run audit row."""
    instrument_id = await get_instrument_id(symbol, db)
    if instrument_id is None:
        return

    feature_rows = []
    for index, row in feature_frame.iterrows():
        values = {str(key): _finite_float(value) for key, value in row.items()}
        if any(value is None for value in values.values()):
            continue
        timestamp = df.iloc[index]["timestamp"] if isinstance(index, Integral) else index
        feature_rows.append({
            "instrument_id": instrument_id,
            "interval": interval,
            "timestamp": _timestamp(timestamp),
            "features": values,
        })

    feature_rows.sort(key=lambda row: row["timestamp"])
    for start in range(0, len(feature_rows), CHUNK_SIZE):
        statement = pg_insert(Feature).values(feature_rows[start:start + CHUNK_SIZE])
        statement = statement.on_conflict_do_update(
            index_elements=["instrument_id", "interval", "timestamp"],
            set_={"features": statement.excluded.features},
        )
        await db.execute(statement)

    timestamps = (
        await db.execute(
            select(Feature.timestamp)
            .where(Feature.instrument_id == instrument_id, Feature.interval == interval)
            .order_by(Feature.timestamp.desc())
            .offset(FEATURE_LIMIT)
        )
    ).scalars().all()
    if timestamps:
        await db.execute(
            delete(Feature).where(
                Feature.instrument_id == instrument_id,
                Feature.interval == interval,
                Feature.timestamp.in_(timestamps),
            )
        )

    first_timestamp = _timestamp(df["timestamp"].iloc[0]).isoformat()
    last_timestamp = _timestamp(df["timestamp"].iloc[-1]).isoformat()
    dataset_version = f"{symbol}|{interval}|{first_timestamp}|{last_timestamp}|{len(df)}"
    db.add(ModelRun(
        model_name="random_forest",
        model_version="rf_v1",
        dataset_version=dataset_version,
        instrument_id=instrument_id,
        interval=interval,
        metrics=metrics,
    ))
    await db.commit()