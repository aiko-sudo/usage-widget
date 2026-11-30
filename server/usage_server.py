#!/usr/bin/env python3
"""Usage aggregator for the Android home-screen widget.

Serves GET /usage (token-authed) with a cached snapshot of:
  - GLM Coding Plan quota   (open.bigmodel.cn /api/monitor/usage/quota/limit)
  - Codex (ChatGPT Plus)    (codex app-server -> account/rateLimits/read)

Stdlib only. Config file path is set via CONFIG_PATH (default under the user config directory).
  {"port": 8630, "token": "<random-hex>", "zaiApiKey": "<optional>"}
"""
import json
import os
import pathlib
import shutil
import subprocess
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


# ---------------- snapshot ----------------

def build_snapshot():
    out = {'ts': int(time.time()), 'glm': None, 'codex': None, 'agy': None}

    def run(name, fn):
        try:
            out[name] = fn()
        except Exception as exc:
            out[name] = {'ok': False, 'error': str(exc)[:160]}

    t1 = threading.Thread(target=run, args=('glm', fetch_glm))
    t2 = threading.Thread(target=run, args=('codex', fetch_codex))
    t3 = threading.Thread(target=run, args=('agy', fetch_agy))
    t1.start(); t2.start(); t3.start(); t1.join(); t2.join(); t3.join()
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
