import pytest


@pytest.mark.asyncio
async def test_register_ok(client):
    # Proves valid registration creates and returns a user.
    response = await client.post(
        "/auth/register",
        json={"name": "Alice", "email": "alice@example.com", "password": "password123"},
    )
    assert response.status_code == 201
    assert response.json()["email"] == "alice@example.com"


@pytest.mark.asyncio
async def test_register_duplicate_email(client):
    # Proves duplicate email addresses are rejected.
    payload = {"name": "Alice", "email": "alice@example.com", "password": "password123"}
    assert (await client.post("/auth/register", json=payload)).status_code == 201
    assert (await client.post("/auth/register", json=payload)).status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload",
    [
        {"name": "Alice", "email": "not-an-email", "password": "password123"},
        {"name": "Alice", "email": "alice@example.com", "password": "short"},
    ],
)
async def test_register_rejects_bad_email_or_short_password(client, payload):
    # Proves Pydantic validation rejects malformed email and weak passwords.
    response = await client.post("/auth/register", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_login_ok_and_wrong_password(client):
    # Proves correct credentials issue a bearer token and wrong credentials do not.
    await client.post(
        "/auth/register",
        json={"name": "Alice", "email": "alice@example.com", "password": "password123"},
    )
    valid = await client.post(
        "/auth/login",
        data={"username": "alice@example.com", "password": "password123"},
    )
    invalid = await client.post(
        "/auth/login",
        data={"username": "alice@example.com", "password": "wrong-password"},
    )
    assert valid.status_code == 200
    assert valid.json()["token_type"] == "bearer"
    assert invalid.status_code == 401


@pytest.mark.asyncio
async def test_auth_me_requires_token_and_returns_user(client, authenticated_client):
    # Proves /auth/me rejects anonymous requests and returns the authenticated user.
    assert (await client.get("/auth/me")).status_code == 401
    response = await authenticated_client.get("/auth/me")
    assert response.status_code == 200
    assert response.json()["email"] == "test-user@example.com"


@pytest.mark.asyncio
async def test_risk_records_valid_long_and_short(authenticated_client, seeded_instrument):
    # Proves valid long and short trade plans are saved and listed for the user.
    long_response = await authenticated_client.post(
        "/risk/records",
        json={
            "symbol": "AAPL",
            "account_size": 10000,
            "risk_pct": 1,
            "entry": 100,
            "stop_loss": 95,
            "take_profit": 110,
        },
    )
    short_response = await authenticated_client.post(
        "/risk/records",
        json={
            "symbol": "AAPL",
            "account_size": 10000,
            "risk_pct": 1,
            "entry": 100,
            "stop_loss": 105,
            "take_profit": 90,
        },
    )
    records = await authenticated_client.get("/risk/records")
    assert long_response.status_code == short_response.status_code == 201
    assert long_response.json()["direction"] == "LONG"
    assert short_response.json()["direction"] == "SHORT"
    assert len(records.json()) == 2


@pytest.mark.asyncio
async def test_risk_records_reject_invalid_sides(authenticated_client, seeded_instrument):
    # Proves stop-loss and take-profit on the same side of entry are rejected.
    response = await authenticated_client.post(
        "/risk/records",
        json={
            "symbol": "AAPL",
            "account_size": 10000,
            "risk_pct": 1,
            "entry": 100,
            "stop_loss": 105,
            "take_profit": 110,
        },
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_risk_records_reject_unknown_symbol(authenticated_client):
    # Proves unknown symbols do not create orphaned risk records.
    response = await authenticated_client.post(
        "/risk/records",
        json={
            "symbol": "UNKNOWN",
            "account_size": 10000,
            "risk_pct": 1,
            "entry": 100,
            "stop_loss": 95,
            "take_profit": 110,
        },
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_market_ohlcv_uses_mocked_candles(authenticated_client):
    # Proves OHLCV responses come from deterministic mocked data rather than the internet.
    response = await authenticated_client.get("/market/ohlcv?symbol=AAPL&interval=1d&period=3mo")
    body = response.json()
    assert response.status_code == 200
    assert body["count"] == 140
    assert body["data"][0]["open"] == 99.8


@pytest.mark.asyncio
async def test_backtest_preserves_existing_fields_and_adds_assumptions(authenticated_client):
    # Proves the backtest API accepts cost/leverage controls and keeps additive response fields.
    response = await authenticated_client.post(
        "/backtest/run",
        json={
            "symbol": "AAPL",
            "interval": "1d",
            "period": "1y",
            "initial_capital": 10000,
            "risk_pct": 1,
            "fee_pct": 0.1,
            "slippage_pct": 0.05,
            "max_leverage": 1,
        },
    )
    body = response.json()
    assert response.status_code == 200
    assert {"metrics", "equity_curve", "trades"}.issubset(body)
    assert {"benchmark_curve", "assumptions"}.issubset(body)
    assert body["assumptions"]["fee_pct_per_side"] == 0.1
