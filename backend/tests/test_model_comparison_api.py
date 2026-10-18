"""Stage 2 API coverage for model comparison storage and orchestration."""

import asyncio
import threading

import numpy as np
import pandas as pd

import pytest
from sqlalchemy import func, select

from models import ModelRun
from services import data_fetcher
from services import model_comparison
from services.model_evaluation import minimum_rows_required
from services.ml_model import ml_model
from conftest import synthetic_candles


def _random_walk_candles(count: int, seed: int = 20261014) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100.0 + np.cumsum(rng.normal(loc=0.08, scale=1.0, size=count))
    timestamps = pd.date_range(
        "2020-01-01", periods=count, freq="D", tz="UTC"
    )
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.2,
            "high": close + 0.8,
            "low": close - 0.8,
            "close": close,
            "volume": np.full(count, 1_000_000.0),
        }
    )


@pytest.fixture
def small_candles(monkeypatch):
    candles = synthetic_candles(140)

    def fake_download(symbol, interval, period, retries=3):
        return candles

    monkeypatch.setattr("services.data_fetcher._fetch_yahoo_chart", fake_download)
    return candles


@pytest.fixture
def large_candles(monkeypatch):
    bars = minimum_rows_required(3) + 150
    candles = _random_walk_candles(bars)
    assert len(candles) >= minimum_rows_required(3) + 100
    assert candles["close"].diff().dropna().gt(0).any()
    assert candles["close"].diff().dropna().lt(0).any()

    def fake_download(symbol, interval, period, retries=3):
        return candles

    monkeypatch.setattr("services.data_fetcher._fetch_yahoo_chart", fake_download)
    return candles


@pytest.mark.asyncio
async def test_comparison_requires_auth_and_maps_unknown_and_invalid_inputs(
    client, authenticated_client
):
    assert (await client.post("/analysis/compare/AAPL")).status_code == 401
    assert (await authenticated_client.post("/analysis/compare/UNKNOWN")).status_code == 404
    assert (
        await authenticated_client.post("/analysis/compare/AAPL?n_splits=2")
    ).status_code == 422
    assert (
        await authenticated_client.post("/analysis/compare/AAPL?n_splits=11")
    ).status_code == 422


@pytest.mark.asyncio
async def test_comparison_persists_four_rows_and_latest(
    authenticated_client, db_session, large_candles
):
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert response.status_code == 200
    payload = response.json()
    rows = (await db_session.execute(select(ModelRun))).scalars().all()
    stored = [row for row in rows if row.metrics.get("comparison_id") == payload["comparison_id"]]
    assert len(stored) == 4
    assert all(row.metrics for row in stored)
    latest = await authenticated_client.get("/analysis/compare/AAPL/latest?interval=1d")
    assert latest.status_code == 200
    assert {model["run_id"] for model in latest.json()["models"]} == {
        model["run_id"] for model in payload["models"]
    }


@pytest.mark.asyncio
async def test_comparison_uses_full_stored_history_when_fetch_result_is_trimmed(
    authenticated_client, db_session, monkeypatch, large_candles
):
    stored = await data_fetcher.fetch_and_store("AAPL", "1d", "10y", db_session)
    assert len(stored) == len(large_candles)

    async def trimmed_fetch(*args, **kwargs):
        return large_candles.tail(60).reset_index(drop=True)

    monkeypatch.setattr(model_comparison, "fetch_and_store", trimmed_fetch)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )

    assert response.status_code == 200
    payload = response.json()
    expected_frame, _ = model_comparison._engineer_features(large_candles)
    assert payload["rows_used"] == len(expected_frame)
    assert payload["rows_used"] > 60


@pytest.mark.asyncio
async def test_comparison_does_not_pollute_model_runs(authenticated_client, large_candles):
    before = await authenticated_client.get("/analysis/model-runs")
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert response.status_code == 200
    after = await authenticated_client.get("/analysis/model-runs")
    assert after.json() == before.json()


@pytest.mark.asyncio
async def test_comparison_commit_failure_rolls_back(
    authenticated_client, db_session, monkeypatch, large_candles
):
    original_commit = type(db_session).commit
    commit_calls = 0

    async def fail_model_run_commit(self):
        nonlocal commit_calls
        if any(isinstance(item, ModelRun) for item in self.new):
            commit_calls += 1
            raise RuntimeError("commit failed")
        return await original_commit(self)

    monkeypatch.setattr(type(db_session), "commit", fail_model_run_commit)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert response.status_code == 500
    assert response.json()["detail"] == "Comparison failed unexpectedly"
    assert "commit failed" not in response.text
    assert commit_calls == 1
    comparison_rows = await db_session.scalar(
        select(func.count())
        .select_from(ModelRun)
        .where(ModelRun.model_name.like("compare:%"))
    )
    assert comparison_rows == 0


@pytest.mark.asyncio
async def test_evaluation_timeout_stores_nothing(authenticated_client, db_session, monkeypatch):
    evaluation_calls = 0

    def fail(*args, **kwargs):
        nonlocal evaluation_calls
        evaluation_calls += 1
        raise model_comparison.EvaluationTimeout("timed out")

    monkeypatch.setattr(model_comparison, "evaluate_models", fail)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert response.status_code == 504
    assert evaluation_calls == 1
    assert await db_session.scalar(select(func.count()).select_from(ModelRun)) == 0


@pytest.mark.asyncio
async def test_too_little_data_returns_contextual_422(authenticated_client, small_candles):
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=1y&n_splits=3"
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "required rows" in detail
    assert "available rows" in detail
    assert "n_splits=3" in detail
    assert "longer period or fewer splits" in detail


@pytest.mark.asyncio
async def test_production_model_file_is_unchanged_and_predict_still_works(
    authenticated_client, monkeypatch, tmp_path, large_candles
):
    model_path = tmp_path / "AAPL_1d.pkl"

    monkeypatch.setattr("services.ml_model._model_path", lambda *args: model_path)

    async def data(*args, **kwargs):
        return large_candles

    monkeypatch.setattr("services.ml_model.fetch_and_store", data)
    first_prediction = await authenticated_client.get(
        "/analysis/predict/AAPL?interval=1d&period=1y"
    )
    assert first_prediction.status_code == 200
    assert model_path.exists()
    before_comparison = model_path.read_bytes()
    comparison = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert comparison.status_code == 200
    assert model_path.read_bytes() == before_comparison
    second_prediction = await authenticated_client.get(
        "/analysis/predict/AAPL?interval=1d&period=1y"
    )
    assert second_prediction.status_code == 200
    assert model_path.read_bytes() == before_comparison
    assert first_prediction.json()["signal"] in {"BUY", "SELL", "HOLD"}


@pytest.mark.asyncio
async def test_same_key_is_rejected_while_different_key_is_allowed(
    authenticated_client, monkeypatch
):
    started = threading.Event()
    release = threading.Event()
    evaluation_calls = 0

    def slow_evaluation(*args, **kwargs):
        nonlocal evaluation_calls
        evaluation_calls += 1
        started.set()
        release.wait(timeout=5)
        return {
            "comparison_id": kwargs["comparison_id"],
            "rows_used": 200,
            "horizon": 1,
            "n_splits": kwargs["n_splits"],
            "models": {
                name: {"comparison_id": kwargs["comparison_id"], "rows_used": 200,
                        "horizon": 1, "n_splits": kwargs["n_splits"]}
                for name in (
                    "logistic_regression", "random_forest",
                    "gradient_boosting", "baseline",
                )
            },
        }

    monkeypatch.setattr(model_comparison, "evaluate_models", slow_evaluation)
    first = asyncio.create_task(
        authenticated_client.post("/analysis/compare/AAPL?period=10y&n_splits=3")
    )
    await asyncio.to_thread(started.wait, 5)
    same_key = await authenticated_client.post(
        "/analysis/compare/AAPL?period=10y&n_splits=3"
    )
    different_key = await authenticated_client.post(
        "/analysis/compare/MSFT?period=10y&n_splits=3"
    )
    assert same_key.status_code == 409
    assert different_key.status_code != 409
    release.set()
    assert (await first).status_code == 200
    assert evaluation_calls == 2


@pytest.mark.asyncio
async def test_comparison_never_loads_or_saves_production_model(
    authenticated_client, monkeypatch, large_candles
):
    def fail(*args, **kwargs):
        raise AssertionError("production model operation called")

    monkeypatch.setattr(ml_model, "_load_or_train", fail)
    monkeypatch.setattr("services.ml_model._save_model", fail)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?period=10y&n_splits=3"
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_invalid_interval_is_rejected_before_market_data_load(
    authenticated_client, monkeypatch
):
    fetch_calls = 0

    async def fail_fetch(*args, **kwargs):
        nonlocal fetch_calls
        fetch_calls += 1
        raise AssertionError("market data should not be loaded")

    monkeypatch.setattr(model_comparison, "fetch_and_store", fail_fetch)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=invalid&period=1y&n_splits=3"
    )
    assert response.status_code == 422
    assert "Allowed values" in response.json()["detail"]
    assert fetch_calls == 0


@pytest.mark.asyncio
async def test_invalid_period_is_rejected_before_market_data_load(
    authenticated_client, monkeypatch
):
    fetch_calls = 0

    async def fail_fetch(*args, **kwargs):
        nonlocal fetch_calls
        fetch_calls += 1
        raise AssertionError("market data should not be loaded")

    monkeypatch.setattr(model_comparison, "fetch_and_store", fail_fetch)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=invalid&n_splits=3"
    )
    assert response.status_code == 422
    assert "Allowed values" in response.json()["detail"]
    assert fetch_calls == 0


@pytest.mark.asyncio
async def test_market_data_failure_is_generic_and_stores_nothing(
    authenticated_client, db_session, monkeypatch
):
    async def fail_fetch(*args, **kwargs):
        raise RuntimeError("secret-market-data-detail")

    monkeypatch.setattr(model_comparison, "fetch_and_store", fail_fetch)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=1y&n_splits=3"
    )
    assert response.status_code == 502
    assert "secret-market-data-detail" not in response.text
    assert await db_session.scalar(select(func.count()).select_from(ModelRun)) == 0


@pytest.mark.asyncio
async def test_unexpected_evaluation_failure_is_generic_and_stores_nothing(
    authenticated_client, db_session, monkeypatch, large_candles
):
    evaluation_calls = 0

    def fail_evaluation(*args, **kwargs):
        nonlocal evaluation_calls
        evaluation_calls += 1
        raise RuntimeError("secret-detail")

    monkeypatch.setattr(model_comparison, "evaluate_models", fail_evaluation)
    response = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=1y&n_splits=3"
    )
    assert response.status_code == 500
    assert "secret-detail" not in response.text
    assert evaluation_calls == 1
    assert await db_session.scalar(select(func.count()).select_from(ModelRun)) == 0


@pytest.mark.asyncio
async def test_lock_is_released_after_market_data_failure(
    authenticated_client, monkeypatch, large_candles
):
    original_fetch = model_comparison.fetch_and_store

    async def fail_fetch(*args, **kwargs):
        raise RuntimeError("temporary failure")

    monkeypatch.setattr(model_comparison, "fetch_and_store", fail_fetch)
    failed = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=1y&n_splits=3"
    )
    assert failed.status_code == 502
    assert failed.json()["detail"] == "Could not load market data"
    assert "temporary failure" not in failed.text

    monkeypatch.setattr(model_comparison, "fetch_and_store", original_fetch)
    recovered = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert recovered.status_code == 200


@pytest.mark.asyncio
async def test_lock_is_released_after_unexpected_evaluation_failure(
    authenticated_client, monkeypatch, large_candles
):
    original_evaluate = model_comparison.evaluate_models
    evaluation_calls = 0

    def fail_evaluation(*args, **kwargs):
        nonlocal evaluation_calls
        evaluation_calls += 1
        raise RuntimeError("temporary evaluation failure")

    monkeypatch.setattr(model_comparison, "evaluate_models", fail_evaluation)
    failed = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert failed.status_code == 500
    assert failed.json()["detail"] == "Comparison failed unexpectedly"
    assert "temporary evaluation failure" not in failed.text
    assert evaluation_calls == 1

    monkeypatch.setattr(model_comparison, "evaluate_models", original_evaluate)
    recovered = await authenticated_client.post(
        "/analysis/compare/AAPL?interval=1d&period=10y&n_splits=3"
    )
    assert recovered.status_code == 200


def test_default_period_is_allowed_for_every_interval():
    for interval in model_comparison.ALLOWED_INTERVALS:
        assert model_comparison.default_period(interval) in model_comparison.ALLOWED_PERIODS
