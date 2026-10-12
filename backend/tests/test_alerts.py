import math
from datetime import datetime, timezone

import pandas as pd
import pytest
from sqlalchemy import select

from models import Alert, Instrument, User
from routers.alerts import check_alerts_once


async def create_user(db_session, email):
    user = User(name="Alert User", email=email, password_hash="not-used")
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest.mark.asyncio
async def test_alert_ownership_and_cancel(authenticated_client, client):
    response = await authenticated_client.post(
        "/alerts",
        json={"symbol": "AAPL", "alert_type": "price_above", "threshold": 200},
    )
    assert response.status_code == 201
    alert_id = response.json()["alert_id"]
    assert (await authenticated_client.get("/alerts")).json()[0]["alert_id"] == alert_id

    second = await client.post(
        "/auth/register",
        json={"name": "Second User", "email": "second@example.com", "password": "strong-password"},
    )
    assert second.status_code == 201
    login = await client.post(
        "/auth/login",
        data={"username": "second@example.com", "password": "strong-password"},
    )
    other_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert (await client.get("/alerts", headers=other_headers)).json() == []
    assert (await client.delete(f"/alerts/{alert_id}", headers=other_headers)).status_code == 404
    assert (await authenticated_client.delete(f"/alerts/{alert_id}")).status_code == 200
    assert (await authenticated_client.delete(f"/alerts/{alert_id}")).status_code == 409


@pytest.mark.asyncio
async def test_alert_validation_and_active_limit(authenticated_client):
    invalid = [
        {"symbol": "NOT_REAL", "alert_type": "price_above", "threshold": 10},
        {"symbol": "AAPL", "alert_type": "price_above", "threshold": 0},
        {"symbol": "AAPL", "alert_type": "rsi_below", "threshold": 101},
    ]
    for payload in invalid:
        assert (await authenticated_client.post("/alerts", json=payload)).status_code == 422

    for index in range(20):
        response = await authenticated_client.post(
            "/alerts",
            json={"symbol": "AAPL", "alert_type": "price_above", "threshold": 100 + index},
        )
        assert response.status_code == 201
    assert (await authenticated_client.post(
        "/alerts", json={"symbol": "AAPL", "alert_type": "price_above", "threshold": 999}
    )).status_code == 409


@pytest.mark.asyncio
async def test_checker_triggers_price_and_rsi_once(db_session):
    user = await create_user(db_session, "checker@example.com")
    instrument = Instrument(symbol="AAPL", asset_class="stocks", provider="test")
    db_session.add(instrument)
    await db_session.commit()
    await db_session.refresh(instrument)
    price_alert = Alert(user_id=user.user_id, instrument_id=instrument.instrument_id,
                        alert_type="price_above", threshold=100, interval="1d", status="active")
    rsi_alert = Alert(user_id=user.user_id, instrument_id=instrument.instrument_id,
                      alert_type="rsi_above", threshold=60, interval="1d", status="active")
    db_session.add_all([price_alert, rsi_alert])
    await db_session.commit()

    quote_calls = []
    candle_calls = []

    async def fake_quote(symbol):
        quote_calls.append(symbol)
        return {"price": 110}

    async def fake_candles(symbol, interval, period, db):
        candle_calls.append((symbol, interval))
        close = pd.Series(range(100, 130), dtype=float)
        return pd.DataFrame({"close": close})

    assert await check_alerts_once(db_session, fake_quote, fake_candles) == 2
    assert quote_calls == ["AAPL"]
    assert candle_calls == [("AAPL", "1d")]
    rows = (await db_session.execute(select(Alert).order_by(Alert.alert_id))).scalars().all()
    assert all(row.status == "triggered" and row.triggered_value is not None for row in rows)
    assert await check_alerts_once(db_session, fake_quote, fake_candles) == 0


@pytest.mark.asyncio
async def test_checker_groups_candles_by_interval_and_skips_bad_quotes(db_session):
    user = await create_user(db_session, "grouping@example.com")
    instrument = Instrument(symbol="AAPL", asset_class="stocks", provider="test")
    db_session.add(instrument)
    await db_session.commit()
    await db_session.refresh(instrument)
    db_session.add_all([
        Alert(user_id=user.user_id, instrument_id=instrument.instrument_id,
              alert_type="price_above", threshold=1, interval="1d", status="active"),
        Alert(user_id=user.user_id, instrument_id=instrument.instrument_id,
              alert_type="rsi_above", threshold=60, interval="1d", status="active"),
        Alert(user_id=user.user_id, instrument_id=instrument.instrument_id,
              alert_type="rsi_above", threshold=60, interval="1h", status="active"),
    ])
    await db_session.commit()
    quote_calls = []
    candle_calls = []

    async def bad_quote(symbol):
        quote_calls.append(symbol)
        return {"price": math.nan}

    async def fake_candles(symbol, interval, period, db):
        candle_calls.append((symbol, interval))
        return pd.DataFrame({"close": pd.Series(range(100, 130), dtype=float)})

    assert await check_alerts_once(db_session, bad_quote, fake_candles) == 2
    assert quote_calls == ["AAPL"]
    assert sorted(candle_calls) == [("AAPL", "1d"), ("AAPL", "1h")]
    statuses = (await db_session.execute(select(Alert.status).order_by(Alert.alert_id))).scalars().all()
    assert statuses == ["active", "triggered", "triggered"]
