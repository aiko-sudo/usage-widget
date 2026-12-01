#!/usr/bin/env python3
"""Refresh NotebookLM auth cookies for the usage-widget aggregator.

Reads cookies from a Chromium/Chrome instance with a remote-debugging port
(the browser must be signed in to the Google account you use for Notebook)
and writes them to the JSON cookie file the usage server consumes.

Requires the `websockets` package on the interpreter running this script.

Usage:
    python3 nb_cookie_refresh.py [outfile]
Environment:
    USAGE_WIDGET_CDP   debugger endpoint, default http://127.0.0.1:9222
Exit 0 on success, non-zero on failure.
"""
import asyncio
import json
import os
import pathlib
import sys
import urllib.request

CDP = os.environ.get('USAGE_WIDGET_CDP', 'http://127.0.0.1:9222')
OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else \
    pathlib.Path.home() / '.config' / 'usage-widget' / 'nb_cookies.json'
TARGET = 'https://notebook.google.com/'
SKIP = {'_ga', '_gcl_au'}


def _tabs():
    with urllib.request.urlopen(CDP + '/json/list', timeout=5) as r:
        return json.loads(r.read().decode())


async def main():
    import websockets

    # find or open a notebook.google.com tab
    tab = None
    for t in _tabs():
        if t.get('type') == 'page' and 'notebook.google.com' in t.get('url', ''):
            tab = t
            break
    created = False
    if tab is None:
        req = urllib.request.Request(CDP + '/json/new?url=' + TARGET, method='PUT')
        with urllib.request.urlopen(req, timeout=10) as r:
            tab = json.loads(r.read().decode())
        created = True

    ws = await websockets.connect(tab['webSocketDebuggerUrl'], max_size=10 * 1024 * 1024)
    mid = 0
    pending = {}

    async def pump():
        while True:
            m = json.loads(await ws.recv())
            if m.get('id') in pending:
                pending.pop(m['id']).set_result(m)

    async def cmd(method, params=None):
        nonlocal mid
        mid += 1
        fut = asyncio.get_event_loop().create_future()
        pending[mid] = fut
        await ws.send(json.dumps({'id': mid, 'method': method, 'params': params or {}}))
        return await asyncio.wait_for(fut, 15)

    pump_task = asyncio.create_task(pump())
    try:
        await cmd('Network.enable')
        # if we created the tab, wait for the app to actually land on the domain
        if created:
            for _ in range(30):
                r = await cmd('Runtime.evaluate',
                              {'expression': 'location.href', 'returnByValue': True})
                if 'notebook.google.com' in (r['result']['result'].get('value') or ''):
                    break
                await asyncio.sleep(2)
        r = await cmd('Network.getCookies',
                      {'urls': ['https://notebook.google.com/', 'https://google.com/']})
        cookies = [{'name': c['name'], 'value': c['value'], 'domain': c['domain'],
                    'path': c.get('path', '/'), 'expires': c.get('expires', 0)}
                   for c in r['result']['cookies']]
        names = {c['name'] for c in cookies}
        if '__Secure-1PSID' not in names and 'SAPISID' not in names:
            raise RuntimeError('no auth cookies present (not signed in?)')
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps([c for c in cookies if c['name'] not in SKIP]))
        print('refreshed %d cookies -> %s' % (len(cookies) - len(SKIP), OUT))
    finally:
        pump_task.cancel()
        await ws.close()
        if created:
            try:
                tid = tab['id']
                urllib.request.urlopen(f'{CDP}/json/close/{tid}', timeout=5)
            except Exception:
                pass


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except Exception as exc:
        print('refresh failed: %s' % exc, file=sys.stderr)
        sys.exit(1)
