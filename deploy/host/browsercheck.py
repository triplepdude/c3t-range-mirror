#!/usr/bin/env python3
"""Open the shell and the desktop in a real browser, and listen to what it says.

The canary proves the path with what a laptop would send. It does not run a browser, so it
cannot see a page that loads and then draws wrong, and that is exactly how the first browser
shell shipped broken: every request answered 200, and a browser dropped the page's styles
and script under a Content-Security-Policy that curl has never heard of.

This is the other half, for after changing anything a browser renders. It starts headless
Chromium in a container, signs in with a link from a real login, and for each page waits in
real time for the thing itself: a terminal with a prompt that a typed command changes, a
desktop that is connected and has a picture. Then it reads the browser's own log, where a
policy violation or a blocked frame is written down, and fails on one.

    sudo c3tctl canary --browser

It is not in the daily run. It needs a gigabyte of browser, built on first use from the
pinned Python image, and thirty seconds.
"""
import base64
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.request

import canary
from common import read_config
from restorecheck import pinned_image

IMAGE = 'c3t-browser-check:local'
CONTAINER = 'c3t-browser-check'
PORT = 9222
DOCKERFILE = '''ARG PYTHON_IMAGE
FROM ${PYTHON_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-liberation \\
    && rm -rf /var/lib/apt/lists/* && useradd -m browser
USER browser
WORKDIR /home/browser
ENTRYPOINT ["chromium", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", \\
            "--ignore-certificate-errors", "--user-data-dir=/tmp/profile"]
'''
# What a browser says that is not about our pages: the container has no GPU and no D-Bus.
NOISE = ('GL Driver Message', 'software WebGL', 'WebGL', 'GPU stall', 'willReadFrequently',
         'was preloaded using link preload', 'VideoFrame was garbage collected', 'beforeunload',
         'favicon.ico')


def ensure_image():
    if subprocess.run(['docker', 'image', 'inspect', IMAGE], capture_output=True).returncode == 0:
        return False
    with tempfile.TemporaryDirectory(prefix='c3t-browser-') as folder:
        with open(os.path.join(folder, 'Dockerfile'), 'w') as handle:
            handle.write(DOCKERFILE)
        built = subprocess.run(['docker', 'build', '--build-arg', 'PYTHON_IMAGE=' + pinned_image('PYTHON_IMAGE'),
                                '-t', IMAGE, folder], capture_output=True, text=True)
    if built.returncode:
        said = [line for line in (built.stderr or '').splitlines() if line.strip()]
        raise ValueError('the browser image did not build: ' + (said[-1][:200] if said else 'docker build failed'))
    return True


def stop():
    subprocess.run(['docker', 'rm', '-f', CONTAINER], capture_output=True, check=False)


def start(size='1440,900'):
    """Chromium, listening for DevTools on the loopback of this host and nowhere else."""
    stop()
    subprocess.run(['docker', 'run', '-d', '--rm', '--name', CONTAINER, '--network', 'host',
                    '--shm-size', '1g', '--memory', '2g', IMAGE, f'--window-size={size}',
                    f'--remote-debugging-port={PORT}', 'about:blank'], capture_output=True, check=True)


class Tab:
    """One page, driven over the DevTools protocol."""

    def __init__(self, patience=30):
        deadline = time.monotonic() + patience
        while True:
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/json', timeout=2) as response:
                    page = next(t for t in json.load(response) if t['type'] == 'page')
                break
            except Exception as problem:                           # noqa: BLE001
                if time.monotonic() > deadline:
                    raise ValueError(f'the browser did not start: {problem}') from None
                time.sleep(0.4)
        path = page['webSocketDebuggerUrl'].split(f':{PORT}', 1)[1]
        stream = socket.create_connection(('127.0.0.1', PORT), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        stream.sendall((f'GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{PORT}\r\nUpgrade: websocket\r\n'
                        f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n'
                        'Sec-WebSocket-Version: 13\r\n\r\n').encode())
        head = b''
        while b'\r\n\r\n' not in head:
            head += stream.recv(1)
        self.socket = canary.WebSocket(stream)
        self.stream, self.serial, self.events = stream, 0, []
        for domain in ('Page', 'Runtime', 'Log', 'Network'):
            self.call(domain + '.enable')

    def call(self, method, **params):
        self.serial += 1
        mine = self.serial
        self.socket.send(json.dumps({'id': mine, 'method': method, 'params': params}).encode(), opcode=0x1)
        self.stream.settimeout(60)
        while True:
            message = json.loads(self.socket.receive())
            if message.get('id') == mine:
                if 'error' in message:
                    raise ValueError(f"{method}: {message['error']}")
                return message.get('result', {})
            self.events.append(message)

    def wait(self, seconds):
        """Let real time pass, keeping what the browser reports meanwhile."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.stream.settimeout(max(0.05, deadline - time.monotonic()))
            try:
                self.events.append(json.loads(self.socket.receive()))
            except (socket.timeout, TimeoutError):
                break

    def go(self, url, settle=2.5):
        self.events.clear()
        self.call('Page.navigate', url=url)
        self.wait(settle)

    def js(self, expression):
        result = self.call('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
        if result.get('exceptionDetails'):
            return None
        return result.get('result', {}).get('value')

    def until(self, expression, seconds=30):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = self.js(expression)
            if value:
                return value
            self.wait(0.5)
        return self.js(expression)


def objections(events):
    """What the browser refused or failed to do on our pages, with the noise taken out."""
    found = []
    for event in events:
        method, params = event.get('method'), event.get('params', {})
        text = None
        if method == 'Log.entryAdded' and params['entry'].get('level') in ('error', 'warning'):
            text = f"{params['entry'].get('source')}: {params['entry'].get('text', '')}"
        elif method == 'Runtime.exceptionThrown':
            detail = params['exceptionDetails']
            text = 'script error: ' + (detail.get('exception', {}).get('description') or detail.get('text', ''))
        elif method == 'Network.loadingFailed' and not params.get('canceled'):
            text = f"request failed: {params.get('errorText')} {params.get('blockedReason', '')}".strip()
        elif method == 'Network.responseReceived' and params['response'].get('status', 200) >= 400:
            text = f"HTTP {params['response']['status']} {params['response'].get('url', '')}"
        if text and not any(noise in text for noise in NOISE):
            found.append(text[:240])
    return sorted(set(found))


FRAME = 'document.getElementById("%s").contentWindow'
SCREEN_TEXT = ('(() => { const t = %s.term; if (!t) return ""; const b = t.buffer.active; const out = []; '
               'for (let i = 0; i < b.length; i++) { const s = b.getLine(i).translateToString(true); '
               'if (s.trim()) out.push(s); } return out.join("\\n"); })()')


def shell_page(tab, link):
    tab.go(link, settle=3)
    if tab.js('location.pathname') != '/console':
        raise ValueError('the sign-in link did not land on the shell page')
    if not tab.js('document.styleSheets.length && document.styleSheets[0].cssRules.length'):
        raise ValueError('the shell page loaded without its stylesheet')
    height = tab.js('Math.round(document.getElementById("term").getBoundingClientRect().height)') or 0
    if height < 200:
        raise ValueError(f'the shell is drawn {height} pixels high; its page is not being styled')
    frame = FRAME % 'term'
    if not tab.until(f'{frame}.term && {frame}.term.buffer.active.length > 0 ? 1 : 0', seconds=25):
        raise ValueError('no terminal appeared in the shell frame')
    marker = f'browser-{os.getpid()}'
    tab.js(f'{frame}.term.input("echo {marker}-$((6*7))\\r", true)')
    if not tab.until(f'({SCREEN_TEXT % frame}).includes("{marker}-42") ? 1 : 0', seconds=20):
        raise ValueError('a command typed into the shell page produced nothing')
    wrong = objections(tab.events)
    if wrong:
        raise ValueError('the browser objected: ' + ' | '.join(wrong[:3]))
    return f'styled, {height}px of terminal, and a typed command ran'


def desktop_page(tab, link):
    tab.go(link, settle=3)
    if tab.js('location.pathname') != '/desktop':
        raise ValueError('the sign-in link did not land on the desktop page')
    frame = FRAME % 'screen'
    if not tab.until(f'{frame}.document.documentElement.classList.contains("noVNC_connected") ? 1 : 0', seconds=45):
        raise ValueError('the desktop never connected: '
                         + str(tab.js(f'({frame}.document.getElementById("noVNC_status") || {{}}).textContent') or 'no status'))
    tab.wait(5)
    canvas = f'{frame}.document.querySelector("#noVNC_container canvas")'
    size = tab.js(f'{canvas} ? {canvas}.width + "x" + {canvas}.height : ""') or 'no canvas'
    colours = tab.js('(() => { const c = %s; if (!c) return 0; const x = c.getContext("2d"); const seen = new Set(); '
                     'for (let i = 0; i < 400; i++) { const d = x.getImageData((i * 37) %% c.width, (i * 91) %% c.height, 1, 1).data; '
                     'seen.add(d[0] + "," + d[1] + "," + d[2]); } return seen.size; })()' % canvas) or 0
    if colours < 8:
        raise ValueError(f'the desktop connected and is a blank screen ({colours} colours in it)')
    wrong = objections(tab.events)
    if wrong:
        raise ValueError('the browser objected: ' + ' | '.join(wrong[:3]))
    return f'connected at {size} with a picture on it'


def steps():
    """(name, action) pairs for canary.walk(also=...). The browser is started by the first."""
    address = read_config().get('server_ip') or '172.31.1.2'
    state = {}

    def link(command):
        printed = canary.log_in(address, command)
        found = canary.LINK.search(printed)
        if not found:
            raise ValueError(f'`c3t {command}` printed no sign-in link')
        return found.group(0)

    def shell():
        ensure_image()
        start()
        state['tab'] = Tab()
        return shell_page(state['tab'], link('console'))

    def desktop():
        try:
            if 'tab' not in state:
                ensure_image()
                start()
                state['tab'] = Tab()
            return desktop_page(state['tab'], link('desktop'))
        finally:
            stop()
    return (('the shell, in a browser', shell), ('the desktop, in a browser', desktop))
