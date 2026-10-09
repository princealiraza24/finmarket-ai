"""
database.py
-----------
Async connection to PostgreSQL.
- engine:           the connection pool (asyncpg driver)
- AsyncSessionLocal: factory for sessions (one per request)
- Base:             parent class of all ORM models
"""
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from config import settings

# pool_pre_ping: test a connection before using it, so a dropped connection
# never causes a random request to fail.
engine = create_async_engine(settings.DATABASE_URL, echo=False, pool_pre_ping=True)

AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    """FastAPI dependency: one DB session per request, always closed after."""
    async with AsyncSessionLocal() as session:
        yield session
