# Project rules for FinMarket AI

## What this project is
Final-year project: AI-based market analysis and risk management web app.
Backend: Python 3.13, FastAPI, async SQLAlchemy, asyncpg, PostgreSQL, pandas, scikit-learn.
Frontend: React, Vite, Tailwind, TradingView Lightweight Charts v5.
This is a decision-support prototype. It never trades and never promises profit.

## Layout
- backend/main.py, config.py, database.py, models.py, auth.py, seed_data.py
- backend/routers/ (auth, market, indicators, analysis, risk, backtest)
- backend/services/ (data_fetcher, indicators, ml_model, risk_engine)
- frontend/src/pages, components, context, api

## Dev environment (this copy only)
Database: fyp_market_dev. Backend on port 8001. Frontend on port 5174.

## Hard rules
1. Analyze first. Explain your plan before editing. Wait for my approval on big changes.
2. Never read, print, edit or commit any .env file or secret.
3. Never delete files or folders. Never run git push, git reset or git clean.
4. The project uses Base.metadata.create_all, not migrations. You may ADD new tables
   and new nullable columns in new tables. NEVER change or remove columns of existing
   tables. If an existing column must change, stop and ask me.
5. Add no new dependency without telling me why. Keep requirements.txt updated if you do.
6. Do not create virtual environments or install packages unless I ask.
7. Make small, focused changes. Comment the code clearly; I must explain it in my viva.
8. After each task run: pytest, and (if the frontend changed) npm run build. Report results.
9. List every file you created or changed at the end of each task.

## Technical gotchas
- All timestamps are timezone-aware UTC.
- Forex data from Yahoo has volume 0. Never let a volume feature remove all rows.
- ML: never shuffle time series, avoid look-ahead leakage, compare against a baseline.
- Lightweight Charts v5: use chart.addSeries(CandlestickSeries, ...). The old
  addCandlestickSeries and addLineSeries methods no longer exist.
- FastAPI validation errors return detail as a list; the frontend uses errorMessage().
- Existing API paths and response shapes must keep working. Add, do not rename.
10. Run Python only with backend\venv\Scripts\python.exe (for example: python -m pytest from the backend folder with that venv). Never use the system Python.
11. Never assign to environment variables to check them, and never set TEST_DATABASE_URL or DATABASE_URL yourself. If a variable is missing, stop and tell me.
12. If you cannot run the tests, say so plainly. Do not say a fix is validated unless pytest ran and passed.
13. Never guess passwords or invent connection strings. Never run a task until I have approved your plan in chat.
