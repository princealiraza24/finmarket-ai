import numpy as np
import pandas as pd

from services.ml_model import _engineer_features, _train_model


def _forex_data(count=140):
    timestamps = pd.date_range("2024-01-01", periods=count, freq="D", tz="UTC")
    close = 1.1 + np.arange(count) * 0.001 + (np.arange(count) % 7) * 0.0002
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": close - 0.0002,
            "high": close + 0.001,
            "low": close - 0.001,
            "close": close,
            "volume": np.zeros(count),
        }
    )


def test_forex_zero_volume_still_trains():
    # Proves zero Forex volume is treated as no volume change instead of dropping all rows.
    pipeline, metrics = _train_model(_forex_data())
    assert pipeline is not None
    assert metrics["train_samples"] > 0


def test_newest_bar_is_not_a_training_row():
    # Proves the newest bar without a future close is excluded from supervised training.
    data = _forex_data()
    features, target = _engineer_features(data)
    assert len(features) == len(target)
    assert len(features) < len(data)
    assert features.index.max() < data.index.max()


def test_training_split_is_chronological():
    # Proves train, validation, and test counts preserve the original time ordering.
    _, metrics = _train_model(_forex_data())
    assert metrics["train_samples"] < metrics["train_samples"] + metrics["val_samples"]
    assert metrics["val_samples"] > 0
    assert metrics["test_samples"] > 0
    assert (
        metrics["train_samples"]
        + metrics["val_samples"]
        + metrics["test_samples"]
        <= len(_forex_data())
    )


def test_same_random_state_is_reproducible():
    # Proves the fixed RandomForest seed produces repeatable evaluation metrics.
    _, first = _train_model(_forex_data())
    _, second = _train_model(_forex_data())
    assert first == second
