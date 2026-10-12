"""
models.py
---------
The project tables required by the specification (ERD):

    users 1---N risk_records N---1 instruments
    instruments 1---N market_data / indicators / predictions

Extra columns beyond the spec (justify these in the viva):
  * market_data.interval   - the system supports several timeframes
                             (1d, 1h, 15m...). Without it, a daily and an
                             hourly candle at the same timestamp would collide.
  * market_data.fetched_at - used by the cache to decide when to re-download.
  * prediction_id / risk_id - surrogate primary keys.
  * risk_records.created_at - when the trade plan was saved.

All timestamps are timezone-aware and stored in UTC.
Prices use Float (not Decimal) because pandas/scikit-learn work on floats.
"""
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class User(Base):
    __tablename__ = "users"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)  # bcrypt hash
    role: Mapped[str] = mapped_column(String(20), default="trader")          # trader | admin
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    risk_records: Mapped[list["RiskRecord"]] = relationship(back_populates="user")
    alerts: Mapped[list["Alert"]] = relationship(back_populates="user")


class Instrument(Base):
    __tablename__ = "instruments"

    instrument_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), unique=True, index=True, nullable=False)
    asset_class: Mapped[str] = mapped_column(String(30), nullable=False)  # forex/commodities/stocks
    provider: Mapped[str] = mapped_column(String(40), default="yahoo")
    alerts: Mapped[list["Alert"]] = relationship(back_populates="instrument")


class Alert(Base):
    """A user-owned price or RSI condition evaluated by the alert checker."""
    __tablename__ = "alerts"

    alert_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.instrument_id"), index=True)
    alert_type: Mapped[str] = mapped_column(String(20), nullable=False)
    threshold: Mapped[float] = mapped_column(Float, nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False, default="1d")
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    triggered_value: Mapped[float | None] = mapped_column(Float, nullable=True)

    user: Mapped["User"] = relationship(back_populates="alerts")
    instrument: Mapped["Instrument"] = relationship(back_populates="alerts")


class MarketData(Base):
    """OHLCV candles. Composite PK = no duplicate candle is possible."""
    __tablename__ = "market_data"

    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.instrument_id"), primary_key=True)
    interval: Mapped[str] = mapped_column(String(10), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[float] = mapped_column(Float, nullable=False)
    high: Mapped[float] = mapped_column(Float, nullable=False)
    low: Mapped[float] = mapped_column(Float, nullable=False)
    close: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[float] = mapped_column(Float, default=0.0)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Indicator(Base):
    """Technical indicators in 'long' format: one row per (instrument, time, name)."""
    __tablename__ = "indicators"

    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.instrument_id"), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    indicator_name: Mapped[str] = mapped_column(String(50), primary_key=True)   # e.g. "rsi_14"
    value: Mapped[float] = mapped_column(Float)


class Prediction(Base):
    """One ML output (BUY / SELL / HOLD) with its confidence."""
    __tablename__ = "predictions"

    prediction_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.instrument_id"), index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    model_version: Mapped[str] = mapped_column(String(50))     # e.g. "rf_v1"
    prediction: Mapped[str] = mapped_column(String(10))        # BUY / SELL / HOLD
    confidence: Mapped[float] = mapped_column(Float)           # 0.0 - 1.0


class RiskRecord(Base):
    """A saved trade plan with its position-size calculation."""
    __tablename__ = "risk_records"

    risk_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"), index=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instruments.instrument_id"))
    entry: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float] = mapped_column(Float)
    take_profit: Mapped[float] = mapped_column(Float)
    risk_amount: Mapped[float] = mapped_column(Float)      # money risked, e.g. 100.00
    position_size: Mapped[float] = mapped_column(Float)    # units to buy/sell
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="risk_records")


class Feature(Base):
    """Finite model features for one instrument, interval, and bar."""
    __tablename__ = "features"

    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.instrument_id"), primary_key=True
    )
    interval: Mapped[str] = mapped_column(String(10), primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    features: Mapped[dict] = mapped_column(JSONB, nullable=False)


class ModelRun(Base):
    """Audit metadata and evaluation metrics for one completed model training run."""
    __tablename__ = "model_runs"

    run_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    model_name: Mapped[str] = mapped_column(String(100), nullable=False)
    model_version: Mapped[str] = mapped_column(String(50), nullable=False)
    dataset_version: Mapped[str] = mapped_column(Text, nullable=False)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.instrument_id"), index=True, nullable=False
    )
    interval: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
