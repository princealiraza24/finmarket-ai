"""Verify the quotes endpoint (watchlist) and the live WebSocket feed."""
import subprocess, time, sys, random, json, asyncio, urllib.request, urllib.parse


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
time.sleep(2)

proc = subprocess.Popen(
    [sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000'],
    cwd=r'D:\FIRST PROJECT\backend',
    stdout=open('uvicorn_ws.log', 'w'), stderr=subprocess.STDOUT,
)
time.sleep(6)
BASE = 'http://127.0.0.1:8000'
PASS, FAIL = [], []


def req(path, method='GET', data=None, token=None, form=False, timeout=120):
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
    r = urllib.request.Request(BASE + path, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, {'_error': e.read().decode()[:300]}
    except Exception as e:
        return 0, {'_error': f'{type(e).__name__}: {e}'}


U = f'ws{random.randint(1000, 9999)}'
try:
    req('/auth/register', 'POST', {'username': U, 'email': f'{U}@t.com', 'password': 'pass1234'})
    code, d = req('/auth/login', 'POST', {'username': U, 'password': 'pass1234'}, form=True)
    token = d['access_token']

    # Multi-symbol quotes (drives the watchlist)
    code, d = req('/market/quotes', token=token, timeout=180)
    if code == 200 and isinstance(d, list) and len(d) > 0:
        withprice = [q for q in d if q.get('price') is not None]
        sample = ', '.join(f'{q["symbol"]}={q["price"]}({q["change_pct"]:+.2f}%)' for q in withprice[:4])
        PASS.append(f'GET /market/quotes -> {len(withprice)}/{len(d)} priced [{sample}]')
    else:
        FAIL.append(f'/market/quotes -> {code} {str(d)[:250]}')

    # Single quote
    code, d = req('/market/quote/AAPL', token=token)
    if code == 200 and d.get('price'):
        PASS.append(f'GET /market/quote/AAPL -> {d["price"]} ({d["change_pct"]:+.2f}%)')
    else:
        FAIL.append(f'/market/quote/AAPL -> {code} {str(d)[:200]}')

    # WebSocket live feed
    async def ws_test():
        import websockets
        async with websockets.connect('ws://127.0.0.1:8000/market/ws/AAPL') as ws:
            msg = await asyncio.wait_for(ws.recv(), timeout=60)
            return json.loads(msg)

    try:
        payload = asyncio.run(ws_test())
        if payload.get('price'):
            PASS.append(f'WS /market/ws/AAPL -> pushed {payload["symbol"]}={payload["price"]}')
        else:
            FAIL.append(f'WS payload missing price: {payload}')
    except Exception as e:
        FAIL.append(f'WebSocket -> {type(e).__name__}: {e}')

finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()

print('\n=== QUOTES / WEBSOCKET RESULTS ===')
for p in PASS:
    print(f'  PASS  {p}')
for f in FAIL:
    print(f'  FAIL  {f}')
print(f'\n{len(PASS)} passed, {len(FAIL)} failed')
if FAIL:
    print('\n=== SERVER LOG (tail) ===')
    print(open('uvicorn_ws.log').read()[-2000:])
