import asyncio
import os
import uuid
import numpy as np
import pandas as pd
import joblib
import logging
from pathlib import Path
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score
from sqlalchemy.ext.asyncio import AsyncSession
from services.data_fetcher import fetch_and_store
from services.indicators import rsi, macd, bollinger_bands, atr
from services import persistence

MODELS_DIR = Path(__file__).parent.parent / "models_store"
MODELS_DIR.mkdir(exist_ok=True)
logger = logging.getLogger(__name__)

CONFIDENCE_THRESHOLD = 0.55


async def _safe_rollback(db) -> None:
    """
    Roll back a failed database save so the session stays usable.
    The rollback itself must never break training: there may be no database session at all
    (db is None, e.g. in unit tests), or the rollback itself may fail.
    """
    if db is None:
        return
    try:
        await db.rollback()
    except Exception:
        logger.exception("Rollback failed")


# One lock per model file, so two simultaneous requests (the dashboard often sends
# the same request twice) never train or read the same model at the same moment.
_locks: dict[str, asyncio.Lock] = {}


def _lock_for(path: Path) -> asyncio.Lock:
    return _locks.setdefault(str(path), asyncio.Lock())


def _save_model(pipeline, path: Path) -> None:
    """
    Save atomically: write to a uniquely named temporary file first, then rename it
    over the real file. A reader therefore sees either the old complete model or the
    new complete model, never a half-written file.
    """
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        joblib.dump(pipeline, tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _model_path(symbol: str, interval: str) -> Path:
    safe = symbol.replace("=", "_").replace("/", "_")
    return MODELS_DIR / f"{safe}_{interval}.pkl"


def _build_features(df: pd.DataFrame) -> pd.DataFrame:
    """
    Feature matrix for EVERY bar (including the newest one, which has no
    "next close" yet). Only uses information available at each bar's close.
    """
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    volume = df["volume"].astype(float)

    feat = pd.DataFrame(index=df.index)
    feat["return_1"] = close.pct_change(1)
    feat["return_5"] = close.pct_change(5)
    feat["rsi_14"] = rsi(close, 14)

    _, _, hist = macd(close)
    feat["macd_hist"] = hist

    bb_upper, _, bb_lower = bollinger_bands(close)
    bb_range = (bb_upper - bb_lower).replace(0, np.nan)
    feat["bb_position"] = (close - bb_lower) / bb_range  # 0 = at lower band, 1 = at upper

    feat["atr_pct"] = atr(high, low, close, 14) / close.replace(0, np.nan)
    # Forex (and some other) instruments have NO volume data: every bar is 0.
    # 0 / 0 = NaN, and one NaN column would make dropna() delete EVERY row,
    # leaving "not enough data". Missing volume change simply means "no change".
    feat["volume_change"] = (
        volume.pct_change(1).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    )
    return feat


def _engineer_features(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """
    TRAINING data: features X and binary target y.
    Target: 1 if the NEXT bar's close is higher than this bar's close, else 0.

    The newest bar has no next close, so it has NO label and is excluded from
    training. (Comparing against NaN would silently label it 0 = "down", which
    is wrong, so the label is set to NaN there and dropped.)
    """
    close = df["close"].astype(float)
    feat = _build_features(df)

    next_close = close.shift(-1)
    target = (next_close > close).astype(float).where(next_close.notna())

    combined = pd.concat([feat, target.rename("target")], axis=1).dropna()
    return combined.drop("target", axis=1), combined["target"].astype(int)


def _train_model(df: pd.DataFrame) -> tuple[Pipeline, dict]:
    """
    Train a RandomForest classifier with time-series-aware split.
    Returns the trained pipeline and evaluation metrics.
    """
    X, y = _engineer_features(df)

    if len(X) < 60:
        raise ValueError(f"Not enough data to train: only {len(X)} usable rows after feature engineering")

    n = len(X)
    train_end = int(n * 0.70)
    val_end = int(n * 0.85)

    X_train, y_train = X.iloc[:train_end], y.iloc[:train_end]
    X_val, y_val = X.iloc[train_end:val_end], y.iloc[train_end:val_end]
    X_test, y_test = X.iloc[val_end:], y.iloc[val_end:]

    pipeline = Pipeline([
        ("scaler", StandardScaler()),
        ("clf", RandomForestClassifier(
            n_estimators=100,
            max_depth=6,
            random_state=42,
            class_weight="balanced",
            n_jobs=-1,
        )),
    ])
    pipeline.fit(X_train, y_train)

    # Evaluate on test set
    y_pred = pipeline.predict(X_test)
    metrics = {
        "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
        "precision": round(float(precision_score(y_test, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_test, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
        # Baseline: accuracy of always guessing the more common class. The model
        # is only useful if it beats this number.
        "baseline_accuracy": round(float(max(y_test.mean(), 1 - y_test.mean())), 4),
        "train_samples": len(X_train),
        "val_samples": len(X_val),
        "test_samples": len(X_test),
    }
    return pipeline, metrics


def _predict_signal(pipeline: Pipeline, df: pd.DataFrame) -> dict:
    """
    Predict the signal for the most recent bar.
    Returns: {signal, confidence, feature_importances}
    """
    # Use ALL bars' features so the prediction is for the newest bar
    X = _build_features(df).dropna()
    if X.empty:
        return {"signal": "HOLD", "confidence": 0.0, "feature_importances": {}}

    X_latest = X.iloc[[-1]]
    proba = pipeline.predict_proba(X_latest)[0]
    confidence = float(max(proba))
    predicted_class = int(pipeline.predict(X_latest)[0])

    if confidence < CONFIDENCE_THRESHOLD:
        signal = "HOLD"
    elif predicted_class == 1:
        signal = "BUY"
    else:
        signal = "SELL"

    # Feature importances from the RF classifier
    clf = pipeline.named_steps["clf"]
    feature_names = X.columns.tolist()
    importances = {
        name: round(float(imp), 4)
        for name, imp in zip(feature_names, clf.feature_importances_)
    }

    return {
        "signal": signal,
        "confidence": round(confidence, 4),
        "confidence_pct": round(confidence * 100, 1),
        "raw_probabilities": {"down": round(float(proba[0]), 4), "up": round(float(proba[1]), 4)},
        "feature_importances": importances,
    }


class FinancialMLModel:
    """Manages training, loading, and prediction for per-symbol models."""

    async def train(self, symbol: str, interval: str, period: str, db: AsyncSession) -> dict:
        """Fetch data, train model, persist to disk. Returns metrics dict."""
        df = await fetch_and_store(symbol, interval, period, db)
        if df.empty:
            raise ValueError(f"No data available for {symbol}")

        # Run blocking training in thread pool
        loop = asyncio.get_event_loop()
        pipeline, metrics = await loop.run_in_executor(None, _train_model, df)

        # Save model
        path = _model_path(symbol, interval)
        await loop.run_in_executor(None, _save_model, pipeline, path)
        # Saving the run to the database is best-effort: a storage problem must never
        # break training or the AI signal. With no database session, there is nothing to save.
        if db is not None:
            try:
                feature_frame, _ = _engineer_features(df)
                await persistence.persist_training_artifacts(
                    db, symbol, interval, df, feature_frame, metrics
                )
            except Exception:
                await _safe_rollback(db)
                logger.exception("Could not persist training artifacts for %s %s", symbol, interval)

        return metrics

    async def _load_or_train(self, symbol: str, interval: str, period: str, db: AsyncSession):
        """
        Return a usable model. Trains one if none exists, and also rebuilds one if the
        saved file is corrupted or unreadable (for example after a crash mid-save).
        """
        path = _model_path(symbol, interval)
        loop = asyncio.get_running_loop()

        async with _lock_for(path):
            if path.exists():
                try:
                    return await loop.run_in_executor(None, joblib.load, str(path))
                except Exception:
                    path.unlink(missing_ok=True)   # bad file: delete it and retrain
            await self.train(symbol, interval, period, db)
            return await loop.run_in_executor(None, joblib.load, str(path))

    async def predict(self, symbol: str, interval: str, period: str, db: AsyncSession) -> dict:
        """Load (or train if missing) the model and predict the signal for the latest bar."""
        loop = asyncio.get_running_loop()

        pipeline = await self._load_or_train(symbol, interval, period, db)

        df = await fetch_and_store(symbol, interval, period, db)
        if df.empty:
            return {"signal": "HOLD", "confidence": 0.0, "feature_importances": {}}

        return await loop.run_in_executor(None, _predict_signal, pipeline, df)

    def model_exists(self, symbol: str, interval: str) -> bool:
        return _model_path(symbol, interval).exists()


# Singleton instance
ml_model = FinancialMLModel()