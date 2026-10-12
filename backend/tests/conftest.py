import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from sqlalchemy.pool import NullPool

import httpx
import pandas as pd
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    pytest.exit("TEST_DATABASE_URL is required and must point to a *_test database.", returncode=2)

database_name = urlsplit(TEST_DATABASE_URL).path.rsplit("/", 1)[-1]
if not database_name.endswith("_test"):
    pytest.exit("Refusing to run tests: TEST_DATABASE_URL database name must end with _test.", returncode=2)

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-with-at-least-32-bytes")
os.environ.setdefault("ALERT_CHECKER_ENABLED", "false")

from database import Base, get_db  # noqa: E402
from main import app  # noqa: E402
from models import Instrument  # noqa: E402


def synthetic_candles(count: int = 140, volume: float = 0.0) -> pd.DataFrame:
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
            "volume": [volume] * count,
        }
    )


@pytest.fixture(scope="session")
def test_engine():
   return create_async_engine(TEST_DATABASE_URL, echo=False, pool_pre_ping=True, poolclass=NullPool)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def database_schema(test_engine):
    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await test_engine.dispose()


@pytest_asyncio.fixture
async def db_session(test_engine, database_schema):
    session_factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture(autouse=True)
async def clean_tables(test_engine, database_schema):
    yield
    async with test_engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            await connection.execute(table.delete())


@pytest.fixture(autouse=True)
def mock_yahoo_download(monkeypatch):
    def fake_download(symbol, interval, period, retries=3):
        return synthetic_candles(volume=0.0 if "=X" in symbol else 1_000_000.0)

    monkeypatch.setattr("services.data_fetcher._fetch_yahoo_chart", fake_download)


@pytest_asyncio.fixture
async def client(test_engine, database_schema):
    session_factory = async_sessionmaker(test_engine, expire_on_commit=False)

    async def override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def authenticated_client(client):
    response = await client.post(
        "/auth/register",
        json={
            "name": "Test User",
            "email": "test-user@example.com",
            "password": "strong-test-password",
        },
    )
    assert response.status_code == 201
    login = await client.post(
        "/auth/login",
        data={"username": "test-user@example.com", "password": "strong-test-password"},
    )
    assert login.status_code == 200

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    ) as authenticated:
        yield authenticated


@pytest_asyncio.fixture
async def seeded_instrument(db_session):
    instrument = Instrument(symbol="AAPL", asset_class="stocks", provider="yahoo")
    db_session.add(instrument)
    await db_session.commit()
    await db_session.refresh(instrument)
    return instrument
