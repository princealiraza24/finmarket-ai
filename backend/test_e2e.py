"""Final end-to-end check: start backend + Vite dev server, verify CORS and page serving."""
import subprocess, time, sys, json, random, urllib.request, urllib.parse

BACKEND = r'D:\FIRST PROJECT\backend'
FRONTEND = r'D:\FIRST PROJECT\frontend'


def pids(port):
    out = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout
    s = set()
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 5 and p[0].upper() == 'TCP' and p[1].endswith(f':{port}') and p[3].upper() == 'LISTENING':
            s.add(p[4])
    return s


for port in (8000, 5173):
    for pid in pids(port):
        subprocess.run(['taskkill', '/F', '/PID', pid], capture_output=True)
time.sleep(2)

be = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000'],
                      cwd=BACKEND, stdout=open('uvicorn_final.log', 'w'), stderr=subprocess.STDOUT)
fe = subprocess.Popen('npm run dev', cwd=FRONTEND, shell=True,
                      stdout=open('vite_final.log', 'w'), stderr=subprocess.STDOUT)
print('waiting for servers...')
time.sleep(18)

PASS, FAIL = [], []
try:
    print('backend bound:', bool(pids(8000)), '| frontend bound:', bool(pids(5173)))

    # Frontend serves the app shell
    try:
        with urllib.request.urlopen('http://127.0.0.1:5173/', timeout=30) as r:
            html = r.read().decode()
        if r.status == 200 and 'id="root"' in html:
            PASS.append(f'Vite dev server serves index.html ({len(html)} bytes, has #root)')
        else:
            FAIL.append(f'index.html unexpected: status={r.status}, #root={"id=\"root\"" in html}')
    except Exception as e:
        FAIL.append(f'frontend fetch: {type(e).__name__}: {e}')

    # Main entry module compiles through Vite
    try:
        with urllib.request.urlopen('http://127.0.0.1:5173/src/main.jsx', timeout=30) as r:
            body = r.read().decode()
        if r.status == 200 and 'createRoot' in body:
            PASS.append('Vite transforms /src/main.jsx successfully')
        else:
            FAIL.append(f'main.jsx unexpected: status={r.status}')
    except Exception as e:
        FAIL.append(f'main.jsx fetch: {type(e).__name__}: {e}')

    # CORS preflight from the dev-server origin
    req = urllib.request.Request(
        'http://127.0.0.1:8000/auth/login', method='OPTIONS',
        headers={'Origin': 'http://localhost:5173',
                 'Access-Control-Request-Method': 'POST',
                 'Access-Control-Request-Headers': 'content-type'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            allow = r.headers.get('access-control-allow-origin')
        if allow == 'http://localhost:5173':
            PASS.append(f'CORS preflight allows origin ({allow})')
        else:
            FAIL.append(f'CORS allow-origin = {allow!r}')
    except Exception as e:
        FAIL.append(f'CORS preflight: {type(e).__name__}: {e}')

    # Full auth round trip from the browser origin
    U = f'e2e{random.randint(1000, 9999)}'
    body = json.dumps({'username': U, 'email': f'{U}@t.com', 'password': 'pass1234'}).encode()
    req = urllib.request.Request('http://127.0.0.1:8000/auth/register', data=body, method='POST',
                                 headers={'Content-Type': 'application/json',
                                          'Origin': 'http://localhost:5173'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            reg = json.loads(r.read())
        params = urllib.parse.urlencode({'username': U, 'password': 'pass1234'}).encode()
        req = urllib.request.Request('http://127.0.0.1:8000/auth/login', data=params, method='POST',
                                     headers={'Content-Type': 'application/x-www-form-urlencoded',
                                              'Origin': 'http://localhost:5173'})
        with urllib.request.urlopen(req, timeout=20) as r:
            tok = json.loads(r.read())['access_token']
        req = urllib.request.Request('http://127.0.0.1:8000/market/quotes',
                                     headers={'Authorization': f'Bearer {tok}'})
        with urllib.request.urlopen(req, timeout=120) as r:
            quotes = json.loads(r.read())
        PASS.append(f'Browser-origin auth + data round trip OK ({len(quotes)} quotes)')
    except Exception as e:
        FAIL.append(f'round trip: {type(e).__name__}: {e}')

finally:
    for p in (be, fe):
        try:
            p.terminate()
        except Exception:
            pass
    subprocess.run(['taskkill', '/F', '/IM', 'node.exe'], capture_output=True)
    time.sleep(1)

print('\n=== END-TO-END RESULTS ===')
for p in PASS:
    print(f'  PASS  {p}')
for f in FAIL:
    print(f'  FAIL  {f}')
print(f'\n{len(PASS)} passed, {len(FAIL)} failed')
if FAIL:
    print('\n--- vite log ---')
    print(open('vite_final.log').read()[-1500:])
    print('--- uvicorn log ---')
    print(open('uvicorn_final.log').read()[-1500:])
