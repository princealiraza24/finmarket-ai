"""Leakage-safe, in-memory walk-forward evaluation for model comparison.

Every estimator is built and fitted inside its training fold. The baseline is
the majority class observed in that fold's training labels. A model beats the
baseline on accuracy only when its accuracy is strictly greater on that fold;
it beats the ROC-AUC baseline only when its non-null ROC-AUC is strictly
greater than 0.5. Fixed hyperparameters are recorded with every result.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import ClassifierMixin
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline

from services.model_registry import (
    ModelDefinition,
    build_model,
    get_model_definition,
    model_names,
)

HORIZON = 1
MAX_ROWS = 3000
MIN_FIRST_TRAIN_ROWS = 100
MIN_TEST_ROWS_PER_FOLD = 20
COMPARE_TIME_BUDGET_SECONDS = 60.0


class InsufficientDataError(ValueError):
    """Raised when the requested split configuration cannot meet its row floors."""

    def __init__(self, required_rows: int, available_rows: int, n_splits: int) -> None:
        self.required_rows = int(required_rows)
        self.available_rows = int(available_rows)
        self.n_splits = int(n_splits)
        super().__init__(
            "Insufficient data for "
            f"n_splits={self.n_splits}: required at least {self.required_rows} "
            f"usable rows, but only {self.available_rows} are available"
        )


class EvaluationTimeout(RuntimeError):
    """Raised when comparison work exceeds its non-interruptible fit budget."""


def _folds_meet_minimum(row_count: int, n_splits: int) -> bool:
    if row_count <= 0:
        return False
    try:
        splitter = TimeSeriesSplit(n_splits=n_splits, gap=HORIZON)
        folds = list(splitter.split(np.empty((row_count, 1))))
    except ValueError:
        return False
    return bool(
        folds
        and len(folds[0][0]) >= MIN_FIRST_TRAIN_ROWS
        and all(len(test_indices) >= MIN_TEST_ROWS_PER_FOLD for _, test_indices in folds)
    )


def minimum_rows_required(n_splits: int) -> int:
    """Return the exact smallest row count satisfying all configured fold floors."""

    if not 3 <= n_splits <= 10:
        raise ValueError("n_splits must be between 3 and 10")
    row_count = MIN_FIRST_TRAIN_ROWS
    while not _folds_meet_minimum(row_count, n_splits):
        row_count += 1
    return row_count


def _plain(value: Any) -> Any:
    """Convert NumPy values and non-finite numbers into JSON-safe Python values."""

    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, np.ndarray):
        return [_plain(item) for item in value.tolist()]
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer, int)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        numeric = float(value)
        if not math.isfinite(numeric):
            raise ValueError("Evaluation produced a non-finite number")
        return numeric
    return value


def _clock_expired(start: float, clock: Callable[[], float], budget: float) -> bool:
    return clock() - start >= budget


def _check_timeout(
    start: float, clock: Callable[[], float], budget: float
) -> None:
    if _clock_expired(start, clock, budget):
        raise EvaluationTimeout(
            f"Model comparison exceeded the {budget:g}-second time budget"
        )


def _classifier(model: object) -> object:
    if isinstance(model, Pipeline):
        return model.named_steps["clf"]
    return model


def _probabilities(model: object, X_test: pd.DataFrame) -> np.ndarray | None:
    if hasattr(model, "predict_proba"):
        return np.asarray(model.predict_proba(X_test), dtype=float)
    if hasattr(model, "decision_function"):
        scores = np.asarray(model.decision_function(X_test), dtype=float)
        if scores.ndim == 1:
            probabilities = 1.0 / (1.0 + np.exp(-scores))
            return np.column_stack([1.0 - probabilities, probabilities])
    return None


def _roc_auc(
    y_test: np.ndarray, probabilities: np.ndarray | None
) -> float | None:
    if len(np.unique(y_test)) < 2 or probabilities is None:
        return None
    try:
        if probabilities.shape[1] < 2:
            return None
        return float(roc_auc_score(y_test, probabilities[:, 1]))
    except ValueError:
        return None


def _metrics(
    y_test: np.ndarray,
    predictions: np.ndarray,
    probabilities: np.ndarray | None,
    *,
    single_class_test: bool,
    single_class_train: bool,
) -> dict[str, object]:
    return {
        "accuracy": float(accuracy_score(y_test, predictions)),
        "balanced_accuracy": float(balanced_accuracy_score(y_test, predictions)),
        "precision": float(
            precision_score(y_test, predictions, zero_division=0)
        ),
        "recall": float(recall_score(y_test, predictions, zero_division=0)),
        "f1": float(f1_score(y_test, predictions, zero_division=0)),
        "roc_auc": _roc_auc(y_test, probabilities),
        "confusion_matrix": confusion_matrix(
            y_test, predictions, labels=[0, 1]
        ).tolist(),
        "single_class_test": bool(single_class_test),
        "single_class_train": bool(single_class_train),
    }


def _feature_importance(
    model: object, feature_names: list[str], definition: ModelDefinition
) -> dict[str, object]:
    classifier = _classifier(model)
    if definition.name == "logistic_regression":
        values = np.abs(np.asarray(classifier.coef_, dtype=float)[0])
    elif hasattr(classifier, "feature_importances_"):
        values = np.asarray(classifier.feature_importances_, dtype=float)
    else:
        return {
            "values": {},
            "source": {"method": "not_available"},
        }
    return {
        "values": {
            name: float(value) for name, value in zip(feature_names, values)
        },
        "source": {
            "fold": None,
            "fit": "last_successful_fold",
            "method": definition.importance_method,
        },
    }


def _summary(fold_metrics: list[dict[str, object]]) -> dict[str, object]:
    metric_names = (
        "accuracy",
        "balanced_accuracy",
        "precision",
        "recall",
        "f1",
        "roc_auc",
    )
    summary: dict[str, object] = {}
    for name in metric_names:
        values = [
            float(fold["metrics"][name])
            for fold in fold_metrics
            if fold["metrics"][name] is not None
        ]
        summary[name] = {
            "mean": float(np.mean(values)) if values else None,
            "std": float(np.std(values)) if values else None,
        }
    return summary


def _baseline_accuracy(fold_metrics: list[dict[str, object]]) -> float:
    values = [float(fold["baseline_accuracy"]) for fold in fold_metrics]
    return float(np.mean(values))


def _model_result(
    definition: ModelDefinition,
    fold_metrics: list[dict[str, object]],
    importance: dict[str, object],
    feature_names: list[str],
    rows_used: int,
    n_splits: int,
    comparison_id: str | None,
) -> dict[str, object]:
    accuracy_beats = sum(
        float(fold["metrics"]["accuracy"]) > float(fold["baseline_accuracy"])
        for fold in fold_metrics
    )
    auc_beats = sum(
        fold["metrics"]["roc_auc"] is not None
        and float(fold["metrics"]["roc_auc"]) > 0.5
        for fold in fold_metrics
    )
    valid_auc = sum(
        fold["metrics"]["roc_auc"] is not None for fold in fold_metrics
    )
    source = dict(importance["source"])
    source["fold"] = importance["source"].get("fold")
    return {
        "model_name": definition.name,
        "comparison_id": comparison_id,
        "rows_used": rows_used,
        "horizon": HORIZON,
        "n_splits": n_splits,
        "feature_names": feature_names,
        "folds": fold_metrics,
        "summary": _summary(fold_metrics),
        "baseline_accuracy_mean": _baseline_accuracy(fold_metrics),
        "beats_baseline": {
            "accuracy_folds": int(accuracy_beats),
            "roc_auc_folds": int(auc_beats),
            "roc_auc_valid_folds": int(valid_auc),
        },
        "hyperparameters": definition.hyperparameters,
        "feature_importance": importance["values"],
        "importance_source": source,
    }


def evaluate_models(
    X: pd.DataFrame,
    y: pd.Series,
    *,
    n_splits: int = 5,
    comparison_id: str | None = None,
    timeout_seconds: float = COMPARE_TIME_BUDGET_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, object]:
    """Evaluate all registry models with expanding-window walk-forward splits.

    Fits happen only inside each training fold. Random Forest keeps production
    hyperparameters except for ``n_jobs=1``; logistic regression is balanced
    with ``max_iter=1000``; gradient boosting is unweighted. Importance is
    taken from the last fold that actually fit an estimator, skipping
    ``single_class_train`` folds. If no fold fit, importance is empty and
    marked ``not_available``.
    """

    if not 3 <= n_splits <= 10:
        raise ValueError("n_splits must be between 3 and 10")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be positive")

    frame = X.copy()
    labels = pd.Series(y, index=y.index, name="target")
    if len(frame) != len(labels):
        raise ValueError("X and y must contain the same number of rows")
    frame = frame.reset_index(drop=True).tail(MAX_ROWS)
    labels = labels.reset_index(drop=True).tail(MAX_ROWS)
    known = labels.notna().to_numpy()
    frame = frame.loc[known].reset_index(drop=True)
    labels = labels.loc[known].astype(int).reset_index(drop=True)

    required_rows = minimum_rows_required(n_splits)
    available_rows = len(frame)
    if available_rows < required_rows:
        raise InsufficientDataError(required_rows, available_rows, n_splits)

    feature_names = [str(name) for name in frame.columns]
    splitter = TimeSeriesSplit(n_splits=n_splits, gap=HORIZON)
    start = clock()
    results: dict[str, object] = {
        "comparison_id": comparison_id,
        "rows_used": available_rows,
        "horizon": HORIZON,
        "n_splits": n_splits,
        "models": {},
    }
    model_folds: dict[str, list[dict[str, object]]] = {
        name: [] for name in model_names()
    }
    model_importance: dict[str, dict[str, object]] = {}

    for fold_number, (train_indices, test_indices) in enumerate(
        splitter.split(frame), start=1
    ):
        _check_timeout(start, clock, timeout_seconds)
        X_train = frame.iloc[train_indices]
        y_train = labels.iloc[train_indices].to_numpy()
        X_test = frame.iloc[test_indices]
        y_test = labels.iloc[test_indices].to_numpy()
        single_class_train = len(np.unique(y_train)) < 2
        single_class_test = len(np.unique(y_test)) < 2
        majority = int(pd.Series(y_train).mode().iloc[0])

        baseline_predictions = np.full(len(y_test), majority, dtype=int)
        baseline_metrics = _metrics(
            y_test,
            baseline_predictions,
            None,
            single_class_test=single_class_test,
            single_class_train=single_class_train,
        )
        baseline_fold = {
            "fold": fold_number,
            "train_rows": len(train_indices),
            "test_rows": len(test_indices),
            "train_start": int(train_indices[0]),
            "train_end": int(train_indices[-1]),
            "test_start": int(test_indices[0]),
            "test_end": int(test_indices[-1]),
            "baseline_accuracy": float(baseline_metrics["accuracy"]),
            "metrics": baseline_metrics,
        }
        model_folds["baseline"].append(baseline_fold)

        for model_name in model_names():
            if model_name == "baseline":
                continue
            _check_timeout(start, clock, timeout_seconds)
            definition = get_model_definition(model_name)
            model = build_model(model_name)
            if single_class_train:
                predictions = np.full(len(y_test), majority, dtype=int)
                probabilities = None
            else:
                model.fit(X_train, y_train)
                _check_timeout(start, clock, timeout_seconds)
                predictions = np.asarray(model.predict(X_test), dtype=int)
                probabilities = _probabilities(model, X_test)
                model_importance[model_name] = _feature_importance(
                    model, feature_names, definition
                )
                model_importance[model_name]["source"]["fold"] = fold_number
            metrics = _metrics(
                y_test,
                predictions,
                probabilities,
                single_class_test=single_class_test,
                single_class_train=single_class_train,
            )
            model_folds[model_name].append(
                {
                    "fold": fold_number,
                    "train_rows": len(train_indices),
                    "test_rows": len(test_indices),
                    "train_start": int(train_indices[0]),
                    "train_end": int(train_indices[-1]),
                    "test_start": int(test_indices[0]),
                    "test_end": int(test_indices[-1]),
                    "baseline_accuracy": float(baseline_metrics["accuracy"]),
                    "metrics": metrics,
                }
            )

    for model_name in model_names():
        _check_timeout(start, clock, timeout_seconds)
        definition = get_model_definition(model_name)
        importance = model_importance.get(
            model_name,
            {"values": {}, "source": {"method": "not_available"}},
        )
        results["models"][model_name] = _model_result(
            definition,
            model_folds[model_name],
            importance,
            feature_names,
            available_rows,
            n_splits,
            comparison_id,
        )
    return _plain(results)
