"""Fixed model definitions used by walk-forward model comparison."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sklearn.dummy import DummyClassifier
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


@dataclass(frozen=True)
class ModelDefinition:
    """A reproducible comparison model and its JSON-safe hyperparameters."""

    name: str
    builder: Callable[[], object]
    hyperparameters: dict[str, object]
    importance_method: str


def _pipeline(classifier: object, *, scale: bool) -> Pipeline:
    steps: list[tuple[str, object]] = [
        ("imputer", SimpleImputer(strategy="median")),
    ]
    if scale:
        steps.append(("scaler", StandardScaler()))
    steps.append(("clf", classifier))
    return Pipeline(steps)


def _logistic_regression() -> Pipeline:
    return _pipeline(
        LogisticRegression(
            class_weight="balanced",
            max_iter=1000,
            random_state=42,
        ),
        scale=True,
    )


def _random_forest() -> Pipeline:
    return _pipeline(
        RandomForestClassifier(
            n_estimators=100,
            max_depth=6,
            random_state=42,
            class_weight="balanced",
            n_jobs=1,
        ),
        scale=True,
    )


def _gradient_boosting() -> Pipeline:
    return _pipeline(
        GradientBoostingClassifier(random_state=42),
        scale=False,
    )


def _baseline() -> DummyClassifier:
    return DummyClassifier(strategy="most_frequent")


_MODEL_DEFINITIONS = (
    ModelDefinition(
        name="logistic_regression",
        builder=_logistic_regression,
        hyperparameters={
            "class_weight": "balanced",
            "max_iter": 1000,
            "random_state": 42,
        },
        importance_method="absolute_standardized_coefficients",
    ),
    ModelDefinition(
        name="random_forest",
        builder=_random_forest,
        hyperparameters={
            "n_estimators": 100,
            "max_depth": 6,
            "random_state": 42,
            "class_weight": "balanced",
            "n_jobs": 1,
        },
        importance_method="feature_importances_",
    ),
    ModelDefinition(
        name="gradient_boosting",
        builder=_gradient_boosting,
        hyperparameters={"random_state": 42},
        importance_method="feature_importances_",
    ),
    ModelDefinition(
        name="baseline",
        builder=_baseline,
        hyperparameters={"strategy": "most_frequent"},
        importance_method="not_available",
    ),
)

_MODEL_BY_NAME = {definition.name: definition for definition in _MODEL_DEFINITIONS}


def model_names() -> tuple[str, ...]:
    """Return comparison models in their stable reporting order."""

    return tuple(definition.name for definition in _MODEL_DEFINITIONS)


def get_model_definition(model_name: str) -> ModelDefinition:
    """Return a fixed model definition or raise for an unknown registry key."""

    try:
        return _MODEL_BY_NAME[model_name]
    except KeyError as exc:
        raise ValueError(f"Unknown comparison model: {model_name}") from exc


def build_model(model_name: str) -> object:
    """Build a fresh, unfitted estimator for one fold."""

    return get_model_definition(model_name).builder()
