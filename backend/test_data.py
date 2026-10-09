"""Test the data/ML/backtest endpoints end-to-end (these hit yfinance)."""
import subprocess, time, sys, random, json, urllib.request, urllib.parse


def pids_on_port(port):
    out = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout
    pids = set()
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 5 and p[0].upper() == 'TCP' and p[1].endswith(f':{port}') and p[3].upper() == 'LISTENING':
            pids.add(p[4])
    return pids


for pid in pids_on_port(8000):
    subprocess.run(['taskkill', '/F', '/PID', pid], capture_output=True)

proc = subprocess.Popen(
    [sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000'],
    cwd=r'D:\FIRST PROJECT\backend',
    stdout=open('uvicorn_data.log', 'w'), stderr=subprocess.STDOUT,
)
time.sleep(6)
BASE = 'http://127.0.0.1:8000'
PASS, FAIL = [], []


def req(path, method='GET', data=None, token=None, form=False, timeout=180):
    url = path if path.startswith('http') else BASE + path
    headers = {}
    if token:
        headers['Authorization'] = f'Bearer {token}'
    if data and form:
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    elif data:
        headers['Content-Type'] = 'application/json'
    body = None
    if data:
        body = urllib.parse.urlencode(data).encode() if form else json.dumps(data).encode()
    r = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, {'_error': e.read().decode()[:400]}
    except Exception as e:
        return 0, {'_error': f'{type(e).__name__}: {e}'}


U = f'data{random.randint(1000, 9999)}'
try:
    rcode, rbody = req('/auth/register', 'POST',
                       {'username': U, 'email': f'{U}@t.com', 'password': 'pass1234'})
    if rcode != 201:
        print(f'FATAL: register failed -> {rcode} {rbody}')
        sys.exit(1)
    code, d = req('/auth/login', 'POST', {'username': U, 'password': 'pass1234'}, form=True)
    if 'access_token' not in d:
        print(f'FATAL: login failed -> {code} {d}')
        sys.exit(1)
    token = d['access_token']

    # 1. OHLCV
    code, d = req('/market/ohlcv?symbol=AAPL&interval=1d&period=3mo', token=token)
    if code == 200 and d.get('count', 0) > 40:
        PASS.append(f'GET /market/ohlcv -> {d["count"]} candles, last close={d["data"][-1]["close"]}')
    else:
        FAIL.append(f'OHLCV -> {code} {str(d)[:200]}')

    # 2. Indicators
    code, d = req('/indicators/AAPL?interval=1d&period=3mo&indicators=rsi,macd,bb,atr,sma20', token=token)
    if code == 200:
        ind = d.get('indicators', {})
        has = [k for k in ('rsi', 'macd', 'bb', 'atr', 'sma20') if k in ind]
        non_null = sum(1 for v in ind.get('rsi', {}).get('values', []) if v is not None)
        PASS.append(f'GET /indicators -> {has}, {non_null} RSI values')
    else:
        FAIL.append(f'Indicators -> {code} {str(d)[:200]}')

    # 3. Train ML model
    code, d = req('/analysis/train', 'POST', {'symbol': 'AAPL', 'interval': '1d', 'period': '2y'}, token=token)
    if code == 200 and 'metrics' in d:
        m = d['metrics']
        PASS.append(f'POST /analysis/train -> acc={m["accuracy"]}, f1={m["f1"]}, train={m["train_samples"]}')
    else:
        FAIL.append(f'Train -> {code} {str(d)[:250]}')

    # 4. Predict
    code, d = req('/analysis/predict/AAPL?interval=1d&period=2y', token=token)
    if code == 200 and 'signal' in d:
        PASS.append(f'GET /analysis/predict -> {d["signal"]} @ {d["confidence_pct"]}%')
    else:
        FAIL.append(f'Predict -> {code} {str(d)[:250]}')

    # 5. Feature importance
    code, d = req('/analysis/feature-importance/AAPL?interval=1d&period=2y', token=token)
    if code == 200 and d.get('features'):
        top = d['features'][0]
        PASS.append(f'GET /analysis/feature-importance -> top={top["name"]} ({top["importance"]})')
    else:
        FAIL.append(f'Feature importance -> {code} {str(d)[:200]}')

    # 6. Backtest
    code, d = req('/backtest/run', 'POST',
                  {'symbol': 'AAPL', 'interval': '1d', 'period': '2y',
                   'initial_capital': 10000, 'risk_pct': 1}, token=token)
    if code == 200 and 'metrics' in d:
        m = d['metrics']
        PASS.append(f'POST /backtest/run -> {m["total_trades"]} trades, return={m["total_return_pct"]}%, '
                    f'win={m["win_rate"]}%, dd=-{m["max_drawdown_pct"]}%, sharpe={m["sharpe_ratio"]}, '
                    f'curve={len(d["equity_curve"])} pts')
    else:
        FAIL.append(f'Backtest -> {code} {str(d)[:250]}')

    # 7. ATR stop
    code, d = req('/risk/atr-stop', 'POST',
                  {'symbol': 'AAPL', 'interval': '1d', 'period': '3mo',
                   'direction': 'LONG', 'entry': 200, 'multiplier': 2.0}, token=token)
    if code == 200 and 'suggested_stop' in d:
        PASS.append(f'POST /risk/atr-stop -> stop={d["suggested_stop"]}, tp={d["suggested_tp"]}, atr={d["atr_used"]}')
    else:
        FAIL.append(f'ATR stop -> {code} {str(d)[:200]}')

    # 8. Forex symbol (no volume edge case)
    code, d = req('/market/ohlcv?symbol=EURUSD=X&interval=1d&period=1mo', token=token)
    if code == 200 and d.get('count', 0) > 10:
        PASS.append(f'GET /market/ohlcv EURUSD=X -> {d["count"]} candles (forex edge case)')
    else:
        FAIL.append(f'Forex OHLCV -> {code} {str(d)[:200]}')

finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()

print('\n=== DATA/ML/BACKTEST RESULTS ===')
for p in PASS:
    print(f'  PASS  {p}')
for f in FAIL:
    print(f'  FAIL  {f}')
print(f'\n{len(PASS)} passed, {len(FAIL)} failed')
if FAIL:
    print('\n=== SERVER LOG (tail) ===')
    print(open('uvicorn_data.log').read()[-3000:])
