from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import func, select

from ml import evaluate
from models import MarketData
from services.model_evaluation import minimum_rows_required


@pytest.fixture
def candle_fixture():
    count = minimum_rows_required(5) + 150
    timestamps = [
        datetime(2024, 1, 1, tzinfo=timezone.utc) + timedelta(days=index)
        for index in range(count)
    ]
    close = [100.0 + index * 0.25 + (index % 5) * 0.1 for index in range(count)]
    return pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": [price - 0.2 for price in close],
            "high": [price + 0.8 for price in close],
            "low": [price - 0.7 for price in close],
            "close": close,
            "volume": [0.0] * count,
        }
    )


@pytest.mark.asyncio
async def test_database_safety_guard_rejects_production_url_without_leaking_password():
    database_url = "postgresql+asyncpg://user:secret-password@localhost/market"
    with pytest.raises(evaluate.UnsafeDatabaseError) as error:
        evaluate.ensure_safe_database(database_url)
    assert "secret-password" not in str(error.value)
    assert "market" in str(error.value)


@pytest.mark.asyncio
async def test_successful_run_writes_csv_with_all_models(
    db_session, seeded_instrument, candle_fixture, tmp_path
):
    assert len(candle_fixture) >= minimum_rows_required(5) + 100
    db_session.add_all(
        [
            MarketData(
                instrument_id=seeded_instrument.instrument_id,
                interval="1d",
                timestamp=row.timestamp,
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                volume=row.volume,
            )
            for row in candle_fixture.itertuples(index=False)
        ]
    )
    await db_session.commit()

    output_path = await evaluate.evaluate_from_database("AAPL", "1d", 5, tmp_path)

    assert output_path.parent == tmp_path
    frame = pd.read_csv(output_path)
    assert set(frame["model"]) == {
        "logistic_regression", "random_forest", "gradient_boosting", "baseline"
    }
    assert {"rows_used", "n_splits", "horizon", "run_timestamp"} <= set(frame.columns)


@pytest.mark.asyncio
async def test_no_data_raises_cleanly_and_writes_no_rows(
    tmp_path, seeded_instrument, db_session
):
    with pytest.raises(FileNotFoundError, match="load data through the app first") as error:
        await evaluate.evaluate_from_database("AAPL", "1d", 5, tmp_path)

    assert "load data through the app first" in str(error.value)
    assert await db_session.scalar(select(func.count()).select_from(MarketData)) == 0


def test_no_data_cli_mapping_exits_cleanly(tmp_path, monkeypatch, capsys):
    async def no_data(*args, **kwargs):
        raise FileNotFoundError(
            "No data found for AAPL at interval 1d; load data through the app first."
        )

    monkeypatch.setattr(evaluate, "evaluate_from_database", no_data)
    code = evaluate.run_cli(
        ["--symbol", "AAPL", "--interval", "1d"], output_dir=tmp_path
    )

    assert code == 1
    output = capsys.readouterr()
    combined_output = output.out + output.err
    assert "load data through the app first" in combined_output
    assert "Traceback" not in combined_output
    assert "secret-password" not in combined_output
