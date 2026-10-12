import asyncio
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import func, inspect, select

from models import Feature, Indicator, Instrument, ModelRun
from services import persistence
from services.indicators import compute_all
from services.ml_model import _engineer_features, _train_model, ml_model


def _candles(count=80):
    timestamps = [
        datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=index)
        for index in range(count)
    ]
    close = [100 + index * 0.3 for index in range(count)]
    return pd.DataFrame({
        "timestamp": timestamps,
        "open": [value - 0.2 for value in close],
        "high": [value + 0.8 for value in close],
        "low": [value - 0.7 for value in close],
        "close": close,
        "volume": [1000.0] * count,
    })


@pytest.mark.asyncio
async def test_indicator_persistence_is_idempotent_and_interval_qualified(db_session, seeded_instrument):
    computed = compute_all(_candles(), ["sma20", "rsi"])
    await persistence.persist_indicators(db_session, "AAPL", "1d", computed)
    first_count = await db_session.scalar(
        select(func.count()).select_from(Indicator)
    )
    await persistence.persist_indicators(db_session, "AAPL", "1d", computed)
    second_count = await db_session.scalar(
        select(func.count()).select_from(Indicator)
    )
    names = (await db_session.execute(select(Indicator.indicator_name))).scalars().all()
    assert first_count == second_count
    # Proves rows are really stored (an empty table must fail this test) and named with the interval.
    assert first_count > 0
    assert set(names) == {"sma_20@1d", "rsi_14@1d"}


@pytest.mark.asyncio
async def test_indicator_persistence_skips_non_finite_values(db_session, seeded_instrument):
    computed = {
        "sma20": {
            "times": [1704067200, 1704153600, 1704240000],
            "values": [1.0, float("nan"), float("inf")],
        }
    }
    await persistence.persist_indicators(db_session, "AAPL", "1h", computed)
    rows = (await db_session.execute(select(Indicator))).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_every_real_indicator_shape_is_stored(db_session, seeded_instrument):
    # Proves persistence understands what compute_all() really returns, including the
    # multi-line indicators (MACD and Bollinger Bands).
    computed = compute_all(_candles(120))
    await persistence.persist_indicators(db_session, "AAPL", "1d", computed)
    names = set((await db_session.execute(select(Indicator.indicator_name))).scalars().all())
    assert names == {
        "sma_20@1d", "sma_50@1d", "ema_12@1d", "ema_26@1d", "rsi_14@1d", "atr_14@1d",
        "macd@1d", "macd_signal@1d", "macd_histogram@1d",
        "bb_upper@1d", "bb_middle@1d", "bb_lower@1d",
    }


@pytest.mark.asyncio
async def test_indicator_retention_keeps_only_the_newest_300_bars(db_session, seeded_instrument):
    # Proves old bars are deleted and the newest ones survive.
    data = _candles(400)
    await persistence.persist_indicators(db_session, "AAPL", "1d", compute_all(data, ["sma20"]))
    rows = (await db_session.execute(
        select(Indicator.timestamp).where(Indicator.indicator_name == "sma_20@1d")
        .order_by(Indicator.timestamp)
    )).scalars().all()
    assert len(rows) == 300
    assert rows[-1] == data["timestamp"].iloc[-1].to_pydatetime()


@pytest.mark.asyncio
async def test_feature_upsert_is_idempotent_and_keeps_latest_rows(db_session, seeded_instrument):
    data = _candles(1300)
    features, _ = _engineer_features(data)
    metrics = {"accuracy": 1.0, "precision": 1.0, "recall": 1.0, "f1": 1.0,
               "baseline_accuracy": 0.5, "train_samples": 1, "test_samples": 1}
    await persistence.persist_training_artifacts(
        db_session, "AAPL", "1d", data, features, metrics
    )
    first_count = await db_session.scalar(select(func.count()).select_from(Feature))
    await persistence.persist_training_artifacts(
        db_session, "AAPL", "1d", data, features, metrics
    )
    second_count = await db_session.scalar(select(func.count()).select_from(Feature))
    assert first_count == second_count == 1000
    assert all(isinstance(value, float) for value in (await db_session.scalar(
        select(Feature.features)
    )).values())


@pytest.mark.asyncio
async def test_model_training_persists_one_run_and_failure_is_best_effort(
    db_session, seeded_instrument, monkeypatch
):
    data = _candles(140)
    async def fake_fetch(*args):
        return data

    monkeypatch.setattr("services.ml_model.fetch_and_store", fake_fetch)
    monkeypatch.setattr("services.ml_model._save_model", lambda *args: None)
    original_persist = persistence.persist_training_artifacts

    async def persist_once(*args, **kwargs):
        await original_persist(*args, **kwargs)

    monkeypatch.setattr(persistence, "persist_training_artifacts", persist_once)
    metrics = await ml_model.train("AAPL", "1d", "2y", db_session)
    row = (await db_session.execute(select(ModelRun))).scalar_one()
    assert metrics.keys() >= {
        "accuracy", "precision", "recall", "f1", "baseline_accuracy",
        "train_samples", "test_samples",
    }
    assert row.model_name == "random_forest"

    async def fail_persistence(*args, **kwargs):
        raise RuntimeError("storage unavailable")

    monkeypatch.setattr(persistence, "persist_training_artifacts", fail_persistence)
    await ml_model.train("AAPL", "1d", "2y", db_session)


@pytest.mark.asyncio
async def test_indicator_endpoint_storage_failure_does_not_break_chart(
    authenticated_client, monkeypatch
):
    async def fail_persistence(*args, **kwargs):
        raise RuntimeError("storage unavailable")

    monkeypatch.setattr("routers.indicators.persist_indicators", fail_persistence)
    response = await authenticated_client.get(
        "/indicators/AAPL?interval=1d&period=3mo&indicators=rsi"
    )
    assert response.status_code == 200
    assert response.json()["indicators"]["rsi"]


@pytest.mark.asyncio
async def test_parallel_indicator_requests_are_idempotent(authenticated_client, db_session):
    responses = await asyncio.gather(*[
        authenticated_client.get("/indicators/AAPL?interval=1d&period=3mo&indicators=rsi")
        for _ in range(4)
    ])
    assert all(response.status_code == 200 for response in responses)
    rows = (await db_session.execute(select(Indicator))).scalars().all()
    keys = [(row.instrument_id, row.timestamp, row.indicator_name) for row in rows]
    assert len(keys) == len(set(keys))


@pytest.mark.asyncio
async def test_model_runs_endpoint_requires_auth_and_orders_newest_first(
    client, authenticated_client, db_session, seeded_instrument
):
    db_session.add_all([
        ModelRun(
            model_name="random_forest", model_version="rf_v1",
            dataset_version="AAPL|1d|first|last|140",
            instrument_id=seeded_instrument.instrument_id, interval="1d",
            metrics={"accuracy": 0.8},
            created_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
        ),
        ModelRun(
            model_name="random_forest", model_version="rf_v1",
            dataset_version="AAPL|1d|first|last|150",
            instrument_id=seeded_instrument.instrument_id, interval="1d",
            metrics={"accuracy": 0.9},
            created_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
        ),
    ])
    await db_session.commit()
    assert (await client.get("/analysis/model-runs")).status_code == 401
    response = await authenticated_client.get("/analysis/model-runs?symbol=AAPL&limit=1")
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["metrics"]["accuracy"] == 0.9
    unknown = await authenticated_client.get("/analysis/model-runs?symbol=UNKNOWN")
    assert unknown.status_code == 200
    assert unknown.json() == []
    assert (await authenticated_client.get("/analysis/model-runs?limit=0")).status_code == 422
    assert (await authenticated_client.get("/analysis/model-runs?limit=101")).status_code == 422


@pytest.mark.asyncio
async def test_schema_has_all_nine_tables(test_engine, database_schema):
    async with test_engine.connect() as connection:
        table_names = await connection.run_sync(
            lambda sync_connection: set(inspect(sync_connection).get_table_names())
        )
    assert {
        "users", "instruments", "market_data", "indicators", "predictions",
        "risk_records", "alerts", "features", "model_runs",
    } <= table_names