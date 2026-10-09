"""Kill anything on port 8000, start a fresh uvicorn, run the smoke test."""
import subprocess, time, sys, os, re, json, urllib.request, urllib.parse


def pids_on_port(port):
    """Return set of PIDs listening on the given TCP port (Windows netstat)."""
    out = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[0].upper() == 'TCP':
            local, state, pid = parts[1], parts[3], parts[4]
            if local.endswith(f':{port}') and state.upper() == 'LISTENING':
                pids.add(pid)
    return pids


def kill(pids):
    for pid in pids:
        r = subprocess.run(['taskkill', '/F', '/PID', str(pid)],
                           capture_output=True, text=True)
        print(f'  taskkill PID {pid}: rc={r.returncode} {r.stdout.strip() or r.stderr.strip()}')


print('=== Cleaning port 8000 ===')
found = pids_on_port(8000)
if found:
    print(f'Found stale listeners: {found}')
    kill(found)
    time.sleep(2)
else:
    print('No stale listeners found.')

remaining = pids_on_port(8000)
print(f'Port 8000 listeners after cleanup: {remaining or "none"}')
if remaining:
    print('ERROR: could not free port 8000. Aborting.')
    sys.exit(1)

print('\n=== Starting fresh uvicorn ===')
log = open('uvicorn_test.log', 'w')
proc = subprocess.Popen(
    [sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000'],
    cwd=r'D:\FIRST PROJECT\backend',
    stdout=log, stderr=subprocess.STDOUT,
)
time.sleep(6)
print(f'Started PID {proc.pid}; is_binding={pids_on_port(8000)}')

BASE = 'http://127.0.0.1:8000'
PASS, FAIL = [], []


def req(url, method='GET', data=None, token=None, form=False):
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
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, {'_error': e.read().decode()[:500]}
    except Exception as e:
        return 0, {'_error': str(e)}


import random
USER = f'smoke{random.randint(1000, 9999)}'

try:
    code, d = req(f'{BASE}/health')
    (PASS if code == 200 else FAIL).append(f'Health -> {code}')

    code, d = req(f'{BASE}/auth/register', 'POST',
                  {'username': USER, 'email': f'{USER}@test.com', 'password': 'smoke1234'})
    if code == 201:
        PASS.append(f'Register -> 201 ({USER})')
    else:
        FAIL.append(f'Register -> {code} {d}')

    code, d = req(f'{BASE}/auth/login', 'POST',
                  {'username': USER, 'password': 'smoke1234'}, form=True)
    token = d.get('access_token') if code == 200 else None
    if token:
        PASS.append('Login -> 200 (token issued)')
    else:
        FAIL.append(f'Login -> {code} {d}')

    if token:
        for name, args in [
            ('GET /auth/me', dict(url=f'{BASE}/auth/me')),
            ('GET /market/symbols', dict(url=f'{BASE}/market/symbols')),
        ]:
            code, d = req(token=token, **args)
            (PASS if code == 200 else FAIL).append(f'{name} -> {code}')

        code, d = req(f'{BASE}/risk/position-size', 'POST',
                      {'account_size': 10000, 'risk_pct': 1, 'entry': 150, 'stop_loss': 148},
                      token=token)
        if code == 200 and d.get('units') == 50.0:
            PASS.append(f'POST /risk/position-size -> units={d["units"]}, risk=${d["risk_amount"]}')
        else:
            FAIL.append(f'Position size -> {code} {d}')

        code, d = req(f'{BASE}/risk/risk-reward', 'POST',
                      {'entry': 150, 'stop_loss': 148, 'take_profit': 154}, token=token)
        if code == 200 and d.get('rr_ratio') == 2.0:
            PASS.append(f'POST /risk/risk-reward -> 1:{d["rr_ratio"]}, favorable={d["is_favorable"]}')
        else:
            FAIL.append(f'Risk/reward -> {code} {d}')

finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    log.close()

print('\n=== RESULTS ===')
for p in PASS:
    print(f'  PASS  {p}')
for f in FAIL:
    print(f'  FAIL  {f}')
print(f'\n{len(PASS)} passed, {len(FAIL)} failed')

if FAIL:
    print('\n=== SERVER LOG (tail) ===')
    with open('uvicorn_test.log') as fh:
        print(fh.read()[-2500:])
