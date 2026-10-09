from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from config import settings
from database import engine, Base
from routers import auth, market, indicators, analysis, risk, backtest


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create all DB tables on startup
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield


app = FastAPI(
    title="FinMarket AI",
    description="AI-Based Real-Time Financial Market Analysis & Risk Management System",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/auth", tags=["Authentication"])
app.include_router(market.router, prefix="/market", tags=["Market Data"])
app.include_router(indicators.router, prefix="/indicators", tags=["Indicators"])
app.include_router(analysis.router, prefix="/analysis", tags=["ML Analysis"])
app.include_router(risk.router, prefix="/risk", tags=["Risk Management"])
app.include_router(backtest.router, prefix="/backtest", tags=["Backtesting"])


@app.get("/", tags=["Health"])
async def root():
    return {"status": "ok", "message": "FinMarket AI API is running"}


@app.get("/health", tags=["Health"])
async def health():
    return {"status": "healthy"}
