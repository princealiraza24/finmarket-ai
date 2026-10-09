# FinMarket AI

**AI-Based Real-Time Financial Market Analysis & Risk Management System**

A web platform that combines live candlestick charts, technical indicators, a
machine-learning BUY / SELL / HOLD signal, position-size risk tools and a
strategy backtester in one dashboard.

> **Disclaimer:** an academic decision-support prototype. It does not trade,
> gives no investment advice, and does not guarantee profit.

## Features
- Secure registration and login (bcrypt + JWT)
- 9 instruments: forex, gold, oil and stocks, with 1D / 1H / 15M / 5M charts
- Indicators: SMA, EMA, RSI, MACD, Bollinger Bands, ATR
- Random Forest signal with confidence and feature importance
- Position-size, risk/reward and ATR-stop calculator; saved trade plans
- Backtester (MACD momentum strategy) with drawdown and Sharpe ratio
- Authenticated WebSocket price feed (refresh every 15 s)

## Tech stack
**Backend:** Python, FastAPI, async SQLAlchemy, asyncpg, PostgreSQL, pandas, scikit-learn
**Frontend:** React, Vite, Tailwind CSS, TradingView Lightweight Charts

## Run locally
Requires Python 3.11+, Node.js 20+, PostgreSQL.

```bash
# 1. Create the database:  CREATE DATABASE fyp_market;

# 2. Backend
cd backend
python -m venv venv
venv\Scripts\activate          # Windows   (Mac/Linux: source venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env           # Windows: copy .env.example .env  -> then edit it
python seed_data.py            # creates tables and loads market data
uvicorn main:app --reload

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev
```
Open http://localhost:5173 (API docs: http://localhost:8000/docs).

## Configuration (`backend/.env`)
| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Signs login tokens. 32+ random characters. |
| `DATABASE_URL` | PostgreSQL connection string |
| `CORS_ORIGINS` | Frontend addresses allowed to call the API |

Frontend: `VITE_API_URL` = backend address.

## Known limitations
Market data uses an unofficial Yahoo Finance endpoint (not licensed for commercial use);
quotes refresh by polling; the backtest ignores fees and slippage; no automated test suite yet.

## Author
[Your name], [University], Final Year Project, [year]
