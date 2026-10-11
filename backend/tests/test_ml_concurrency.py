"""Regression tests for the 'EOF: reading array data' error (half-written model file)."""
import asyncio

import numpy as np
import pandas as pd
import pytest

import services.ml_model as ml


def _frame(n=600):
    rng = np.random.default_rng(7)
    close = 100 + np.cumsum(rng.normal(size=n))
    return pd.DataFrame({
        "timestamp": pd.date_range("2024-01-01", periods=n, freq="5min", tz="UTC"),
        "open": close, "high": close + 1, "low": close - 1, "close": close,
        "volume": rng.integers(100, 1000, size=n).astype(float),
    })


@pytest.fixture
def patched(monkeypatch, tmp_path):
    async def fake_fetch(symbol, interval, period, db):
        return _frame()
    monkeypatch.setattr(ml, "fetch_and_store", fake_fetch)
    monkeypatch.setattr(ml, "MODELS_DIR", tmp_path)   # never touch the real models_store
    ml._locks.clear()
    return tmp_path


async def test_parallel_requests_for_a_new_model_all_succeed(patched):
    # Proves two simultaneous first-time requests no longer read a half-written file.
    results = await asyncio.gather(*[ml.ml_model.predict("AAPL", "5m", "5d", None) for _ in range(4)])
    assert all(r["signal"] in {"BUY", "SELL", "HOLD"} for r in results)


async def test_corrupted_model_file_is_rebuilt(patched):
    # Proves a truncated file on disk is deleted and retrained instead of crashing.
    (patched / "AAPL_5m.pkl").write_bytes(b"not a real model")
    result = await ml.ml_model.predict("AAPL", "5m", "5d", None)
    assert result["signal"] in {"BUY", "SELL", "HOLD"}


async def test_no_temporary_files_left_behind(patched):
    # Proves the atomic save cleans up after itself.
    await ml.ml_model.predict("AAPL", "5m", "5d", None)
    assert list(patched.glob("*.tmp")) == []
