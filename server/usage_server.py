#!/usr/bin/env python3
"""Usage aggregator for the Android home-screen widget.

Serves GET /usage (token-authed) with a cached snapshot of:
  - GLM Coding Plan quota   (open.bigmodel.cn /api/monitor/usage/quota/limit)
  - Codex (ChatGPT Plus)    (codex app-server -> account/rateLimits/read)
  - Antigravity weekly      (optional, `agy` CLI in PATH)
  - Notebook (NotebookLM)   (optional, Google auth cookies file; see
                             nb_cookie_refresh.py)

Stdlib only. Config file path is set via CONFIG_PATH (default under the user config directory).
  {"port": 8630, "token": "<random-hex>", "zaiApiKey": "<optional>"}
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import urlopen, Request

HOME = pathlib.Path.home()
CONFIG_PATH = HOME / '.config' / 'usage-widget' / 'config.json'
CACHE_TTL = 120          # seconds; the widget polls every >=15min anyway
FETCH_TIMEOUT = 12       # per-source HTTP timeout (s)
CODEX_TIMEOUT = 25       # codex app-server round trip budget (s)
AGY_TIMEOUT = 45         # agy CLI round trip budget (s; observed ~7.5s)
NB_TIMEOUT = 12          # notebooklm: GET page + POST batchexecute budget
NB_COOKIE_REFRESH_TIMEOUT = 40  # CDP cookie refresher subprocess budget (s)
NB_COOKIE_FILE = CONFIG_PATH.parent / 'nb_cookies.json'
NB_REFRESH_SCRIPT = pathlib.Path(__file__).resolve().parent / 'nb_cookie_refresh.py'
NB_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
         '(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36')
LOG_FILE = HOME / '.local' / 'state' / 'usage-widget' / 'access.log'

_lock = threading.Lock()
_cache = {'ts': 0.0, 'payload': None}


def load_config():
    cfg = json.loads(CONFIG_PATH.read_text())
    return int(cfg.get('port', 8630)), str(cfg.get('token', ''))


# ---------------- GLM ----------------

def _zai_key():
    # First match wins: ZAI_API_KEY env var -> "zaiApiKey" in config.json.
    import os
    key = os.environ.get('ZAI_API_KEY')
    if key:
        return key
    try:
        key = json.loads(CONFIG_PATH.read_text()).get('zaiApiKey')
        if key:
            return key
    except (OSError, ValueError):
        pass
    raise RuntimeError('no ZAI API key: set ZAI_API_KEY or config.json zaiApiKey')


def fetch_glm():
    key = _zai_key()
    req = Request('https://open.bigmodel.cn/api/monitor/usage/quota/limit',
                  headers={'Authorization': key})  # raw token, NOT Bearer
    with urlopen(req, timeout=FETCH_TIMEOUT) as r:
        body = json.loads(r.read().decode())
    limits = body.get('data', {}).get('limits', [])
    out = {'ok': body.get('success') is True, 'level': body.get('data', {}).get('level', '')}
    for lim in limits:
        t = lim.get('type')
        if t == 'TOKENS_LIMIT':
            out['usedPct'] = lim.get('percentage')
            out['resetAt'] = int(lim.get('nextResetTime', 0) // 1000) or None
            unit = lim.get('unit'); num = lim.get('number')
            out['windowMins'] = num * 60 if unit == 3 and num else None  # unit 3 = hours (observed: 5h window)
        elif t == 'TIME_LIMIT':
            out['mcpUsedPct'] = lim.get('percentage')
    out.setdefault('usedPct', None)
    return out


# ---------------- Codex ----------------

def _codex_env():
    env = dict(os.environ)
    env['PATH'] = str(HOME / 'npm-global' / 'bin') + ':' + env.get('PATH', '')
    try:
        proxy = json.loads(CONFIG_PATH.read_text()).get('proxy')
        if proxy:
            env.setdefault('HTTPS_PROXY', proxy)
            env.setdefault('HTTP_PROXY', proxy)
    except (OSError, ValueError):
        pass
    return env


def fetch_codex():
    proc = subprocess.Popen(['codex', 'app-server'], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=_codex_env())
    try:
        def send(v):
            proc.stdin.write((json.dumps(v, ensure_ascii=False) + '\n').encode())
            proc.stdin.flush()

        send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
            'clientInfo': {'name': 'usage-widget', 'title': 'Usage widget', 'version': '1'},
            'capabilities': {'experimentalApi': True,
                             'optOutNotificationMethods': ['item/agentMessage/delta', 'item/reasoning/textDelta']}}})
        send({'jsonrpc': '2.0', 'method': 'initialized', 'params': {}})
        send({'jsonrpc': '2.0', 'id': 2, 'method': 'account/rateLimits/read', 'params': {}})

        deadline = time.time() + CODEX_TIMEOUT
        result = None
        while time.time() < deadline:
            line = proc.stdout.readline()
            if not line:
                break
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if msg.get('id') == 2:
                if msg.get('error'):
                    raise RuntimeError('app-server: %s' % msg['error'].get('message', 'error'))
                result = msg.get('result') or {}
                break
        if result is None:
            raise RuntimeError('no rateLimits response (timeout %.0fs)' % CODEX_TIMEOUT)

        rl = result.get('rateLimits') or {}
        windows = []
        for name in ('primary', 'secondary'):
            w = rl.get(name)
            if isinstance(w, dict) and w.get('usedPercent') is not None:
                windows.append({'id': name,
                                'usedPct': w.get('usedPercent'),
                                'resetAt': w.get('resetsAt'),
                                'windowMins': w.get('windowDurationMins')})
        credits = rl.get('credits') or {}
        reset_credits = result.get('rateLimitResetCredits') or {}
        return {'ok': bool(windows), 'plan': rl.get('planType') or '',
                'windows': windows,
                'credits': (credits.get('balance') if credits.get('hasCredits') else None),
                'resetCredits': reset_credits.get('availableCount', 0)}
    finally:
        try:
            proc.kill()
        except Exception:
            pass


# ---------------- Antigravity (agy, optional) ----------------

def _agy_env():
    env = dict(os.environ)
    agy_dir = HOME / '.local' / 'bin'
    if agy_dir.is_dir():
        env['PATH'] = str(agy_dir) + ':' + env.get('PATH', '')
    try:
        proxy = json.loads(CONFIG_PATH.read_text()).get('proxy')
        if proxy:
            env.setdefault('HTTPS_PROXY', proxy)
            env.setdefault('HTTP_PROXY', proxy)
    except (OSError, ValueError):
        pass
    return env


def fetch_agy():
    """Antigravity weekly quota via headless `agy -p /usage` (tab-separated rows)."""
    agy_bin = shutil.which('agy', path=_agy_env().get('PATH', ''))
    if not agy_bin:
        raise RuntimeError('agy CLI not found in PATH')
    proc = subprocess.run([agy_bin, '-p', '/usage', '--print-timeout', '40s'],
                          capture_output=True, text=True, timeout=AGY_TIMEOUT, env=_agy_env())
    if proc.returncode != 0:
        raise RuntimeError('agy exit %s: %s' % (proc.returncode, proc.stderr.strip()[:80]))
    gemini = None
    for line in proc.stdout.splitlines():
        parts = [p.strip() for p in line.split('\t')]
        if len(parts) >= 4 and parts[0] == 'Gemini Models' and parts[1].endswith('Remaining'):
            remain = int(parts[2].rstrip('%'))
            iso = parts[3].replace('Z', '+00:00')
            try:
                reset = int(datetime.fromisoformat(iso).timestamp())
            except ValueError:
                reset = 0
            gemini = {'ok': True, 'plan': 'AI Plus',
                      'usedPct': 100 - remain, 'remainPct': remain,
                      'resetAt': reset if reset > 1000 else 0}
            break
    if gemini is None:
        raise RuntimeError('no Gemini Models row in agy output')
    return gemini


# ---------------- Notebook (Gemini Notebook / NotebookLM) ----------------
# Daily-window AI usage via the web app's batchexecute RPC "EylDcb".
# Auth = Google cookies (JSON file; refresh helper: nb_cookie_refresh.py).
# Response window entries look like:
#   [.., windowType, [sec, micros], usedPct, remainPct]
# windowType 1 = current window ("Resets at 3:08 PM" row), 2 = weekly limit.
# resetAt = the raw epoch seconds (verified against the UI clock; the
# micros element is an unrelated offset, do NOT apply it).

import http.cookiejar
import re
import urllib.parse
import urllib.request


def _nb_opener():
    cj = http.cookiejar.CookieJar()
    cookies = json.loads(NB_COOKIE_FILE.read_text())
    now = time.time()
    for ck in cookies:
        exp = ck.get('expires', 0)
        if exp and exp < now:
            continue
        c = http.cookiejar.Cookie(
            version=0, name=ck['name'], value=ck['value'],
            port=None, port_specified=False,
            domain=ck.get('domain', '.google.com'), domain_specified=True,
            domain_initial_dot=ck.get('domain', '').startswith('.'),
            path=ck.get('path', '/'), path_specified=True,
            secure=True, expires=exp or None, discard=False,
            comment=None, comment_url=None, rest={}, rfc2109=False)
        cj.set_cookie(c)
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def _nb_rpc(opener):
    # 1) GET the app page for a fresh XSRF token (SNlM0e) and boq build id
    req = Request('https://notebook.google.com/', headers={'User-Agent': NB_UA})
    with opener.open(req, timeout=NB_TIMEOUT) as r:
        html = r.read().decode('utf-8', 'replace')
    m_at = re.search(r"'SNlM0e':'([^']+)'", html) or re.search(r'"SNlM0e":"([^"]+)"', html)
    if not m_at:
        raise RuntimeError('not signed in (no SNlM0e in page)')
    m_bl = re.search(r'boq_labs-tailwind-frontend_[\w.]+_p0', html)
    bl = m_bl.group(0) if m_bl else 'boq_labs-tailwind-frontend_20261129.00_p0'
    # 2) POST the EylDcb usage RPC
    freq = json.dumps([[['EylDcb', '[]', None, 'generic']]])
    url = ('https://notebook.google.com/_/LabsTailwindUi/data/batchexecute'
           '?rpcids=EylDcb&source-path=%2F&bl=' + urllib.parse.quote(bl) +
           '&hl=en&rt=c')
    data = urllib.parse.urlencode({'f.req': freq, 'at': m_at.group(1)}).encode()
    req = Request(url, data=data, headers={
        'User-Agent': NB_UA,
        'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'})
    with opener.open(req, timeout=NB_TIMEOUT) as r:
        body = r.read().decode('utf-8', 'replace')
    for line in body.splitlines():
        if '"wrb.fr","EylDcb"' not in line:
            continue
        outer = json.loads(line)
        inner = json.loads(outer[0][2])
        for w in inner[1]:
            if w[4] != 1:  # windowType 1 = current (daily) window
                continue
            sec, micros = w[5]
            used = w[6]
            return {'ok': True, 'plan': 'AI Plus',
                    'usedPct': int(round(used)),
                    'resetAt': int(sec)}
        raise RuntimeError('no current-window entry in EylDcb response')
    raise RuntimeError('no EylDcb payload in response')


def _refresh_nb_cookies():
    if not NB_REFRESH_SCRIPT.exists():
        raise RuntimeError('nb cookies missing and no refresh helper installed')
    candidates = [sys.executable, shutil.which('python3')]
    py = None
    for cand in candidates:
        if not cand:
            continue
        try:
            subprocess.run([cand, '-c', 'import websockets'], check=True,
                           capture_output=True, timeout=10)
            py = cand
            break
        except Exception:
            continue
    if py is None:
        raise RuntimeError('nb refresh helper needs the websockets package')
    subprocess.run([py, str(NB_REFRESH_SCRIPT), str(NB_COOKIE_FILE)], check=True,
                   capture_output=True, timeout=NB_COOKIE_REFRESH_TIMEOUT)


def fetch_notebook():
    if not NB_COOKIE_FILE.exists():
        _refresh_nb_cookies()
    try:
        return _nb_rpc(_nb_opener())
    except Exception as first:
        # cookies expired / XSRF mismatch -> re-pull via the refresh helper once
        try:
            _refresh_nb_cookies()
            return _nb_rpc(_nb_opener())
        except Exception as exc:
            raise RuntimeError('nb: %s / refresh: %s' % (str(first)[:60], str(exc)[:60]))


# ---------------- snapshot ----------------

def build_snapshot():
    out = {'ts': int(time.time()), 'glm': None, 'codex': None, 'agy': None,
           'nb': None}

    def run(name, fn):
        try:
            out[name] = fn()
        except Exception as exc:
            out[name] = {'ok': False, 'error': str(exc)[:160]}

    t1 = threading.Thread(target=run, args=('glm', fetch_glm))
    t2 = threading.Thread(target=run, args=('codex', fetch_codex))
    t3 = threading.Thread(target=run, args=('agy', fetch_agy))
    t4 = threading.Thread(target=run, args=('nb', fetch_notebook))
    t1.start(); t2.start(); t3.start(); t4.start()
    t1.join(); t2.join(); t3.join(); t4.join()
    return out


def snapshot():
    with _lock:
        now = time.time()
        if _cache['payload'] is not None and now - _cache['ts'] < CACHE_TTL:
            return _cache['payload']
        payload = build_snapshot()
        _cache['ts'] = time.time()
        _cache['payload'] = payload
        return payload


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        line = '[usage-server] %s' % (fmt % args)
        print(line, flush=True)  # some journald setups do not capture user-unit stdout
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(LOG_FILE, 'a') as f:
                f.write(time.strftime('%F %T ') + line + '\n')
        except OSError:
            pass

    def _send(self, code, body):
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        import hmac
        from urllib.parse import urlparse, parse_qs
        _, token = load_config()
        u = urlparse(self.path)
        given = parse_qs(u.query).get('token', [''])[0]
        if not given:
            auth = self.headers.get('Authorization', '')
            given = auth[7:] if auth.startswith('Bearer ') else ''
        if hmac.compare_digest(given, token):
            if u.path == '/health':
                return self._send(200, {'ok': True, 'ts': int(time.time())})
            if u.path == '/usage':
                try:
                    return self._send(200, snapshot())
                except Exception as exc:
                    return self._send(502, {'error': str(exc)[:160]})
        return self._send(403, {'error': 'bad token'})


def main():
    port, _ = load_config()
    srv = ThreadingHTTPServer(('0.0.0.0', port), Handler)
    print('[usage-server] listening on 0.0.0.0:%d' % port, flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
