"""
Market data layer — fetches OHLCV candles from the Yahoo Finance chart API.

Why not yfinance: yfinance >= 1.x routes HTTP through curl_cffi (its own bundled
libcurl) which ignores Python's `ssl` module, so it cannot use the OS trust store.
In environments where the CA chain is only present in the Windows certificate store
this makes every request fail with CertificateVerifyError. Talking to the public
Yahoo chart endpoint directly with `requests` keeps TLS verification fully enabled
(via truststore -> OS trust store) and removes a heavy dependency.

Cached in SQLite so repeated dashboard loads do not re-hit the network.
"""

import asyncio
import time
from datetime import datetime, timezone, timedelta

import pandas as pd
import requests
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import Instrument, MarketData

# Route TLS verification through the operating system trust store (Windows cert
# store / macOS keychain / Linux CA bundle). Verification stays ON — this only
# changes *which* trust store is consulted, fixing environments where the CA
# chain is absent from certifi's bundled roots.
try:
    import truststore

    truststore.inject_into_ssl()
except Exception:  # pragma: no cover - optional hardening
    pass

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}

_session = requests.Session()
_session.headers.update(_HEADERS)

SUPPORTED_SYMBOLS = {
    "forex": ["EURUSD=X", "GBPUSD=X", "USDJPY=X"],
    "commodities": ["GC=F", "CL=F"],  # Gold, Crude Oil
    "stocks": ["AAPL", "MSFT", "GOOGL", "TSLA"],
}

ALL_SYMBOLS = [s for group in SUPPORTED_SYMBOLS.values() for s in group]

INTRADAY_INTERVALS = {"1m", "2m", "5m", "15m", "30m", "60m", "90m", "1h"}
CACHE_TTL_INTRADAY_HOURS = 1
CACHE_TTL_DAILY_HOURS = 24

# Yahoo caps how far back each intraday interval can reach.
_MAX_RANGE_PER_INTERVAL = {
    "1m": "5d",
    "2m": "5d",
    "5m": "1mo",
    "15m": "1mo",
    "30m": "1mo",
    "90m": "1mo",
    "60m": "2y",
    "1h": "2y",
}

# Approximate calendar span of each supported range. Used to decide whether the
# cached rows actually cover the range being requested — the cache is keyed by
# (symbol, interval) only, so a 3-month cache must not satisfy a 2-year request.
_PERIOD_SPAN = {
    "1d": timedelta(days=1),
    "5d": timedelta(days=5),
    "1mo": timedelta(days=31),
    "3mo": timedelta(days=93),
    "6mo": timedelta(days=186),
    "1y": timedelta(days=366),
    "2y": timedelta(days=732),
    "5y": timedelta(days=1830),
    "10y": timedelta(days=3653),
    "max": timedelta(days=36500),
}


def _get_cache_ttl_hours(interval: str) -> int:
    return CACHE_TTL_INTRADAY_HOURS if interval in INTRADAY_INTERVALS else CACHE_TTL_DAILY_HOURS


def _clamp_range(period: str, interval: str) -> str:
    """Yahoo rejects intraday requests spanning too far back — clamp to the allowed range."""
    max_range = _MAX_RANGE_PER_INTERVAL.get(interval)
    if not max_range:
        return period

    order = ["1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "max"]
    try:
        if order.index(period) > order.index(max_range):
            return max_range
    except ValueError:
        return max_range
    return period


def _fetch_yahoo_chart(symbol: str, interval: str, period: str, retries: int = 3) -> pd.DataFrame | None:
    """
    Blocking fetch of OHLCV candles from the Yahoo chart endpoint.
    Retries with backoff on 429 (rate limit). Returns None if no usable data.
    """
    params = {"range": _clamp_range(period, interval), "interval": interval}

    last_error = None
    for attempt in range(retries):
        try:
            resp = _session.get(
                YAHOO_CHART_URL.format(symbol=symbol), params=params, timeout=25
            )
            if resp.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                last_error = "rate limited (HTTP 429)"
                continue
            if resp.status_code != 200:
                last_error = f"HTTP {resp.status_code}"
                time.sleep(0.5 * (attempt + 1))
                continue

            payload = resp.json()
            chart = payload.get("chart") or {}
            if chart.get("error"):
                last_error = str(chart["error"])[:200]
                break

            results = chart.get("result") or []
            if not results:
                last_error = "empty result"
                break

            return _parse_chart_result(results[0])
        except Exception as exc:  # network / JSON / TLS
            last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(0.5 * (attempt + 1))

    print(f"[data_fetcher] {symbol} {interval} {period} failed after {retries} attempts: {last_error}")
    return None


def _parse_chart_result(result: dict) -> pd.DataFrame | None:
    """Convert a Yahoo chart `result[0]` object into an OHLCV DataFrame."""
    timestamps = result.get("timestamp") or []
    indicators = result.get("indicators") or {}
    quotes = indicators.get("quote") or []
    if not timestamps or not quotes:
        return None

    quote = quotes[0]

    def series(key):
        values = quote.get(key) or []
        # Pad/truncate to match the timestamp length
        if len(values) < len(timestamps):
            values = list(values) + [None] * (len(timestamps) - len(values))
        return values[: len(timestamps)]

    opens, highs, lows, closes, volumes = (
        series("open"), series("high"), series("low"), series("close"), series("volume")
    )

    rows = []
    for i, ts in enumerate(timestamps):
        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
        if None in (o, h, l, c):  # skip incomplete bars
            continue
        rows.append(
            {
                "timestamp": datetime.fromtimestamp(int(ts), tz=timezone.utc),
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "volume": float(volumes[i]) if volumes[i] is not None else 0.0,
            }
        )

    if not rows:
        return None

    return pd.DataFrame(rows)[["timestamp", "open", "high", "low", "close", "volume"]]


async def get_instrument_id(symbol: str, db: AsyncSession) -> int | None:
    """Return the instrument_id for a symbol, or None if we have never stored it."""
    result = await db.execute(select(Instrument.instrument_id).where(Instrument.symbol == symbol))
    return result.scalar_one_or_none()


async def _create_instrument(symbol: str, db: AsyncSession) -> int:
    """Insert a row into `instruments` (race-safe) and return its id."""
    asset_class = next(
        (group for group, syms in SUPPORTED_SYMBOLS.items() if symbol in syms), "other"
    )
    stmt = (
        pg_insert(Instrument)
        .values(symbol=symbol, asset_class=asset_class, provider="yahoo")
        .on_conflict_do_nothing(index_elements=["symbol"])
    )
    await db.execute(stmt)
    await db.commit()
    return await get_instrument_id(symbol, db)


def _empty_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])


async def fetch_and_store(
    symbol: str,
    interval: str,
    period: str,
    db: AsyncSession,
) -> pd.DataFrame:
    """
    Return OHLCV data for a symbol, using PostgreSQL as a cache.

    Flow:  cache fresh & wide enough?  -> read from DB
           otherwise                   -> download, upsert into DB, return
    An instrument row is only created AFTER a successful download, so a typo
    like "AAPLL" never pollutes the instruments table.
    """
    ttl_hours = _get_cache_ttl_hours(interval)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=ttl_hours)
    needed_span = _PERIOD_SPAN.get(period, timedelta(days=93))

    instrument_id = await get_instrument_id(symbol, db)

    if instrument_id is not None:
        stats = (
            await db.execute(
                select(
                    func.max(MarketData.fetched_at).label("fresh"),
                    func.min(MarketData.timestamp).label("start"),
                    func.max(MarketData.timestamp).label("end"),
                ).where(
                    MarketData.instrument_id == instrument_id,
                    MarketData.interval == interval,
                )
            )
        ).one()

        if stats.fresh is not None:
            cached_span = (stats.end - stats.start) if (stats.start and stats.end) else timedelta(0)
            # 5% slack for weekends/holidays at the start of the window
            if stats.fresh > cutoff and cached_span >= needed_span * 0.95:
                cached = await _load_from_db(instrument_id, interval, db)
                if not cached.empty:
                    return _trim_to_period(cached, needed_span)

    df = await asyncio.get_event_loop().run_in_executor(
        None, _fetch_yahoo_chart, symbol, interval, period
    )

    if df is None or df.empty:
        # Network problem: fall back to whatever we already have cached
        if instrument_id is None:
            return _empty_frame()
        return await _load_from_db(instrument_id, interval, db)

    if instrument_id is None:
        instrument_id = await _create_instrument(symbol, db)

    await _upsert_to_db(df, instrument_id, interval, db)
    return df


def _trim_to_period(df: pd.DataFrame, span: timedelta) -> pd.DataFrame:
    """Keep only the trailing `span` worth of rows."""
    if df.empty:
        return df
    start = df["timestamp"].iloc[-1] - span
    return df[df["timestamp"] >= start].reset_index(drop=True)


async def _upsert_to_db(df: pd.DataFrame, instrument_id: int, interval: str, db: AsyncSession):
    """
    Bulk insert candles. If a candle already exists (same instrument, interval,
    timestamp) it is UPDATED - this keeps today's still-forming candle current.
    """
    now = datetime.now(timezone.utc)
    df = df.drop_duplicates(subset="timestamp", keep="last")   # PG rejects duplicates in one batch

    records = []
    for r in df.itertuples(index=False):
        ts = r.timestamp.to_pydatetime() if hasattr(r.timestamp, "to_pydatetime") else r.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        records.append({
            "instrument_id": instrument_id, "interval": interval, "timestamp": ts,
            "open": float(r.open), "high": float(r.high), "low": float(r.low),
            "close": float(r.close), "volume": float(r.volume), "fetched_at": now,
        })

    for i in range(0, len(records), 1000):          # chunks stay under PG's parameter limit
        stmt = pg_insert(MarketData).values(records[i:i + 1000])
        stmt = stmt.on_conflict_do_update(
            index_elements=["instrument_id", "interval", "timestamp"],
            set_={c: stmt.excluded[c] for c in ("open", "high", "low", "close", "volume", "fetched_at")},
        )
        await db.execute(stmt)
    await db.commit()


async def _load_from_db(instrument_id: int, interval: str, db: AsyncSession) -> pd.DataFrame:
    """Load cached candles, oldest first."""
    result = await db.execute(
        select(MarketData)
        .where(MarketData.instrument_id == instrument_id, MarketData.interval == interval)
        .order_by(MarketData.timestamp)
    )
    rows = result.scalars().all()
    if not rows:
        return _empty_frame()
    return pd.DataFrame(
        [{"timestamp": r.timestamp, "open": r.open, "high": r.high,
          "low": r.low, "close": r.close, "volume": r.volume} for r in rows]
    )


def _to_unix(ts) -> int | str:
    """Convert a timestamp to Unix seconds (what lightweight-charts expects)."""
    if hasattr(ts, "to_pydatetime"):
        ts = ts.to_pydatetime()
    if hasattr(ts, "timestamp"):
        return int(ts.timestamp()) if ts.tzinfo else int(ts.replace(tzinfo=timezone.utc).timestamp())
    return str(ts)[:10]


def df_to_ohlcv_list(df: pd.DataFrame) -> list[dict]:
    """Convert the DataFrame into chart-ready dicts."""
    return [
        {
            "time": _to_unix(row["timestamp"]),
            "open": round(float(row["open"]), 5),
            "high": round(float(row["high"]), 5),
            "low": round(float(row["low"]), 5),
            "close": round(float(row["close"]), 5),
            "volume": float(row["volume"]),
        }
        for _, row in df.iterrows()
    ]


def _fetch_quote_sync(symbol: str, retries: int = 3) -> dict:
    """Blocking latest-quote fetch, derived from the chart endpoint's meta block."""
    params = {"range": "5d", "interval": "1d"}
    last_error = None

    for attempt in range(retries):
        try:
            resp = _session.get(
                YAHOO_CHART_URL.format(symbol=symbol), params=params, timeout=20
            )
            if resp.status_code == 429:
                time.sleep(1.5 * (attempt + 1))
                last_error = "rate limited"
                continue
            if resp.status_code != 200:
                last_error = f"HTTP {resp.status_code}"
                time.sleep(0.5 * (attempt + 1))
                continue

            results = (resp.json().get("chart") or {}).get("result") or []
            if not results:
                last_error = "empty result"
                break

            result = results[0]
            meta = result.get("meta") or {}
            quotes = ((result.get("indicators") or {}).get("quote") or [{}])[0]
            closes = [c for c in (quotes.get("close") or []) if c is not None]

            price = meta.get("regularMarketPrice")
            if price is None and closes:
                price = closes[-1]

            prev_close = None
            if len(closes) >= 2:
                prev_close = closes[-2]
            elif meta.get("chartPreviousClose") is not None:
                prev_close = meta["chartPreviousClose"]

            if price is None:
                last_error = "no price in response"
                break

            change_pct = 0.0
            if prev_close:
                change_pct = ((float(price) - float(prev_close)) / float(prev_close)) * 100

            return {
                "symbol": symbol,
                "price": round(float(price), 5),
                "change_pct": round(change_pct, 3),
                "prev_close": round(float(prev_close), 5) if prev_close else None,
                "currency": meta.get("currency"),
            }
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            time.sleep(0.5 * (attempt + 1))

    return {"symbol": symbol, "price": None, "change_pct": 0.0, "error": last_error}


async def get_latest_quote(symbol: str) -> dict:
    """Latest price + % change for a symbol."""
    return await asyncio.get_event_loop().run_in_executor(None, _fetch_quote_sync, symbol)
