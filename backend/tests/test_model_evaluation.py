"""Stage 1 tests for the in-memory model comparison engine."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from sklearn.model_selection import TimeSeriesSplit

from services.ml_model import _engineer_features
from services.model_evaluation import (
    COMPARE_TIME_BUDGET_SECONDS,
    HORIZON,
    EvaluationTimeout,
    InsufficientDataError,
    evaluate_models,
    minimum_rows_required,
)
from services.model_registry import model_names


def _features(rows: int, seed: int = 42) -> tuple[pd.DataFrame, pd.Series]:
    rng = np.random.default_rng(seed)
    values = rng.normal(size=(rows, 7))
    return pd.DataFrame(values, columns=[f"feature_{i}" for i in range(7)]), pd.Series(
        rng.integers(0, 2, size=rows)
    )


def _candles(rows: int, *, volume: float = 0.0) -> pd.DataFrame:
    close = np.linspace(100.0, 140.0, rows)
    return pd.DataFrame(
        {
            "timestamp": pd.date_range(
                "2024-01-01", periods=rows, freq="h", tz="UTC"
            ),
            "open": close - 0.1,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": np.full(rows, volume),
        }
    )


def test_horizon_matches_existing_next_bar_label():
    candles = _candles(180)
    features, labels = _engineer_features(candles)
    expected = (
        candles["close"].shift(-HORIZON)
        .gt(candles["close"])
        .where(candles["close"].shift(-HORIZON).notna())
        .dropna()
        .astype(int)
    )
    expected = expected.loc[features.index]
    pd.testing.assert_series_equal(
        labels.reset_index(drop=True),
        expected.reset_index(drop=True),
        check_names=False,
    )


def test_minimum_rows_is_exact_for_every_supported_split_count(capsys):
    observed: dict[int, int] = {}
    for n_splits in range(3, 11):
        row_count = 1
        while True:
            try:
                folds = list(
                    TimeSeriesSplit(n_splits=n_splits, gap=HORIZON).split(
                        np.empty((row_count, 1))
                    )
                )
            except ValueError:
                folds = []
            if folds and len(folds[0][0]) >= 100 and all(
                len(test) >= 20 for _, test in folds
            ):
                break
            row_count += 1
        observed[n_splits] = row_count
        assert minimum_rows_required(n_splits) == row_count
    print("n_splits -> minimum rows:", observed)
    assert "n_splits -> minimum rows" in capsys.readouterr().out


def test_leakage_gap_is_strict():
    X, y = _features(minimum_rows_required(5), seed=1)
    result = evaluate_models(X, y, n_splits=5)
    for fold in result["models"]["random_forest"]["folds"]:
        assert fold["train_end"] + HORIZON < fold["test_start"]


def test_determinism():
    X, y = _features(minimum_rows_required(5) + 20, seed=123)
    first = evaluate_models(X, y, n_splits=5, comparison_id="same")
    second = evaluate_models(X, y, n_splits=5, comparison_id="same")
    assert first == second


def test_noise_has_no_mean_auc_above_tolerance():
    # Seed 20241014; 2000 rows and a 0.56 ceiling leave room for sampling noise.
    X, y = _features(2000, seed=20241014)
    result = evaluate_models(X, y, n_splits=5)
    for name in model_names():
        if name == "baseline":
            continue
        assert result["models"][name]["summary"]["roc_auc"]["mean"] <= 0.56


def test_planted_signal_beats_baseline():
    # Seed 17; the first feature is a strong, noisy predictor of the label.
    rng = np.random.default_rng(17)
    rows = 2000
    signal = rng.normal(size=rows)
    y = pd.Series((signal + rng.normal(scale=0.25, size=rows) > 0).astype(int))
    X = pd.DataFrame(rng.normal(size=(rows, 7)), columns=[f"feature_{i}" for i in range(7)])
    X["feature_0"] = signal
    result = evaluate_models(X, y, n_splits=5)
    baseline_accuracy = result["models"]["baseline"]["summary"]["accuracy"]["mean"]
    assert any(
        result["models"][name]["summary"]["roc_auc"]["mean"] >= 0.70
        and result["models"][name]["summary"]["accuracy"]["mean"] > baseline_accuracy
        for name in model_names()
        if name != "baseline"
    )


def test_single_class_test_fold_has_null_auc_and_flag():
    n_splits = 3
    X, y = _features(minimum_rows_required(n_splits), seed=7)
    folds = list(TimeSeriesSplit(n_splits=n_splits, gap=HORIZON).split(X))
    _, last_test_indices = folds[-1]
    y.iloc[last_test_indices] = 1
    result = evaluate_models(X, y, n_splits=3)
    random_forest_folds = result["models"]["random_forest"]["folds"]
    flagged_folds = [
        fold for fold in random_forest_folds if fold["metrics"]["single_class_test"]
    ]
    assert flagged_folds
    assert flagged_folds[-1]["fold"] == n_splits
    assert flagged_folds[-1]["metrics"]["roc_auc"] is None
    confusion_matrix = flagged_folds[-1]["metrics"]["confusion_matrix"]
    assert all(isinstance(entry, int) for row in confusion_matrix for entry in row)
    assert confusion_matrix[0] == [0, 0]
    assert sum(confusion_matrix[1]) == len(last_test_indices)
    assert len(flagged_folds[-1]["metrics"]["confusion_matrix"]) == 2
    assert all(len(row) == 2 for row in flagged_folds[-1]["metrics"]["confusion_matrix"])
    json.dumps(result, allow_nan=False)


def test_single_class_training_fold_uses_constant_prediction():
    X, y = _features(minimum_rows_required(3), seed=8)
    y.iloc[:100] = 0
    y.iloc[100:] = 1
    result = evaluate_models(X, y, n_splits=3)
    fold = next(
        fold
        for fold in result["models"]["random_forest"]["folds"]
        if fold["metrics"]["single_class_train"]
    )
    assert fold["metrics"]["roc_auc"] is None
    assert fold["metrics"]["confusion_matrix"][0][1] == 0


def test_zero_volume_features_work():
    n_splits = 3
    warmup_margin = 60
    bars = minimum_rows_required(n_splits) + warmup_margin
    features, labels = _engineer_features(_candles(bars, volume=0.0))
    assert not features.empty
    assert len(features) >= minimum_rows_required(n_splits), (
        f"feature engineering left {len(features)} rows; "
        f"{minimum_rows_required(n_splits)} are required for n_splits={n_splits}"
    )
    result = evaluate_models(features, labels, n_splits=n_splits)
    assert result["rows_used"] > 0


def test_result_is_plain_json_even_for_single_class_fold():
    X, y = _features(minimum_rows_required(3), seed=9)
    y.iloc[:100] = 0
    result = evaluate_models(X, y, n_splits=3)
    json.dumps(result, allow_nan=False)


def test_insufficient_data_exception_carries_context():
    X, y = _features(200, seed=10)
    with pytest.raises(InsufficientDataError) as error:
        evaluate_models(X, y, n_splits=10)
    assert error.value.required_rows == minimum_rows_required(10)
    assert error.value.available_rows == 200
    assert error.value.n_splits == 10


def test_timeout_is_raised_between_model_work():
    X, y = _features(minimum_rows_required(3), seed=11)
    ticks = iter([0.0, 0.0, COMPARE_TIME_BUDGET_SECONDS])
    with pytest.raises(EvaluationTimeout):
        evaluate_models(X, y, n_splits=3, clock=lambda: next(ticks))


def test_no_fit_means_empty_feature_importance():
    X, y = _features(minimum_rows_required(3), seed=12)
    y[:] = 1
    result = evaluate_models(X, y, n_splits=3)
    for name in model_names():
        if name != "baseline":
            assert result["models"][name]["feature_importance"] == {}
            assert result["models"][name]["importance_source"]["method"] == "not_available"
