"""
seed_data.py
------------
Run once: creates all tables, then downloads 2 years of daily candles for
every supported symbol into PostgreSQL.

    python seed_data.py
"""
import asyncio

import models  # noqa: F401  (importing registers the tables with Base)
from database import AsyncSessionLocal, Base, engine
from services.data_fetcher import ALL_SYMBOLS, fetch_and_store


async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("Tables ready:", ", ".join(Base.metadata.tables))

    async with AsyncSessionLocal() as db:
        for symbol in ALL_SYMBOLS:
            df = await fetch_and_store(symbol, "1d", "2y", db)
            print(f"{'OK ' if not df.empty else 'FAIL'} {symbol:<10} {len(df):>4} daily candles")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
