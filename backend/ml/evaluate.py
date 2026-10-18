"""Run model comparison against candles already stored in the configured database."""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pandas as pd
from sqlalchemy import select

from config import settings
from database import AsyncSessionLocal
from models import Instrument, MarketData
from services.ml_model import _engineer_features
from services.model_evaluation import (
    EvaluationTimeout,
    InsufficientDataError,
    evaluate_models,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "docs" / "results"
CSV_FIELDS = (
    "model",
    "mean_accuracy",
    "balanced_accuracy",
    "roc_auc",
    "f1",
    "folds_beating_baseline",
    "baseline_accuracy",
    "rows_used",
    "n_splits",
    "horizon",
    "run_timestamp",
)


class UnsafeDatabaseError(ValueError):
    """Raised when evaluation is pointed at a non-development database."""


def database_name(database_url: str) -> str:
    """Return only the configured database name, without exposing credentials."""

    return unquote(urlsplit(database_url).path.rsplit("/", 1)[-1])


def ensure_safe_database(database_url: str) -> str:
    """Allow evaluation only against development or test databases."""

    name = database_name(database_url)
    if not name.endswith(("_dev", "_test")):
        raise UnsafeDatabaseError(
            f"Refusing to run: database name '{name}' must end with _dev or _test."
        )
    return name


async def _load_market_data(
    symbol: str, interval: str
) -> tuple[pd.DataFrame | None, bool]:
    async with AsyncSessionLocal() as session:
        instrument = await session.scalar(
            select(Instrument).where(Instrument.symbol == symbol)
        )
        if instrument is None:
            return None, False
        result = await session.execute(
            select(MarketData)
            .where(
                MarketData.instrument_id == instrument.instrument_id,
                MarketData.interval == interval,
            )
            .order_by(MarketData.timestamp)
        )
        rows = result.scalars().all()

    frame = pd.DataFrame(
        [
            {
                "timestamp": row.timestamp,
                "open": row.open,
                "high": row.high,
                "low": row.low,
                "close": row.close,
                "volume": row.volume,
            }
            for row in rows
        ]
    )
    return frame, True


def _metric_mean(model: dict[str, object], metric: str) -> object:
    summary = model["summary"]
    return summary[metric]["mean"]


def _csv_rows(
    evaluation: dict[str, object], run_timestamp: str
) -> list[dict[str, object]]:
    rows = []
    for model_name, model_value in evaluation["models"].items():
        model = model_value
        roc_auc = _metric_mean(model, "roc_auc")
        rows.append(
            {
                "model": model_name,
                "mean_accuracy": _metric_mean(model, "accuracy"),
                "balanced_accuracy": _metric_mean(model, "balanced_accuracy"),
                "roc_auc": "n/a" if roc_auc is None else roc_auc,
                "f1": _metric_mean(model, "f1"),
                "folds_beating_baseline": model["beats_baseline"]["accuracy_folds"],
                "baseline_accuracy": model["baseline_accuracy_mean"],
                "rows_used": evaluation["rows_used"],
                "n_splits": evaluation["n_splits"],
                "horizon": evaluation["horizon"],
                "run_timestamp": run_timestamp,
            }
        )
    return rows


def _write_csv(
    rows: list[dict[str, object]], output_dir: Path, symbol: str, interval: str,
    run_time: datetime,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    filename = f"compare_{symbol}_{interval}_{run_time.strftime('%Y%m%d-%H%M%S')}.csv"
    output_path = output_dir / filename
    with output_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return output_path


def _print_table(rows: list[dict[str, object]]) -> None:
    headers = (
        "model", "mean accuracy", "balanced accuracy", "ROC-AUC", "F1",
        "folds beating baseline", "baseline accuracy",
    )
    table_rows = [
        (
            row["model"],
            f"{row['mean_accuracy']:.4f}",
            f"{row['balanced_accuracy']:.4f}",
            str(row["roc_auc"]) if row["roc_auc"] == "n/a" else f"{row['roc_auc']:.4f}",
            f"{row['f1']:.4f}",
            str(row["folds_beating_baseline"]),
            f"{row['baseline_accuracy']:.4f}",
        )
        for row in rows
    ]
    widths = [
        max(len(str(value)) for value in (header, *(row[index] for row in table_rows)))
        for index, header in enumerate(headers)
    ]
    print("  ".join(header.ljust(widths[index]) for index, header in enumerate(headers)))
    print("  ".join("-" * width for width in widths))
    for row in table_rows:
        print("  ".join(str(value).ljust(widths[index]) for index, value in enumerate(row)))


async def evaluate_from_database(
    symbol: str,
    interval: str,
    n_splits: int,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> Path:
    ensure_safe_database(settings.DATABASE_URL)
    frame, instrument_exists = await _load_market_data(symbol, interval)
    if not instrument_exists:
        raise LookupError(f"Unknown symbol: {symbol}")
    if frame is None or frame.empty:
        raise FileNotFoundError(
            f"No data found for {symbol} at interval {interval}; "
            "load data through the app first."
        )

    feature_frame, labels = _engineer_features(frame)
    evaluation = evaluate_models(feature_frame, labels, n_splits=n_splits)
    run_time = datetime.now(timezone.utc)
    rows = _csv_rows(evaluation, run_time.isoformat())
    _print_table(rows)
    return _write_csv(rows, output_dir, symbol, interval, run_time)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--interval", required=True)
    parser.add_argument("--n-splits", type=int, default=5)
    return parser


def run_cli(
    argv: list[str] | None = None, *, output_dir: Path = DEFAULT_OUTPUT_DIR
) -> int:
    args = _parser().parse_args(argv)
    try:
        output_path = asyncio.run(
            evaluate_from_database(
                args.symbol, args.interval, args.n_splits, output_dir
            )
        )
    except UnsafeDatabaseError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except LookupError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except InsufficientDataError as exc:
        print(
            f"Insufficient data: required {exc.required_rows} usable rows, "
            f"available {exc.available_rows} rows for n_splits={exc.n_splits}.",
            file=sys.stderr,
        )
        return 1
    except EvaluationTimeout as exc:
        print(f"Evaluation timed out: {exc}", file=sys.stderr)
        return 1
    print(f"CSV written to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
