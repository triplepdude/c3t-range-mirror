#!/usr/bin/env python3
"""Log in the way a cadet does, every day, before a cadet has to.

Every piece of the path a cadet takes at 1620 was checked by something, and the path itself
by nothing. sshd was valid, the API answered, the runner responded, the image had been
built. For two weeks all of that was true and the browser shell did not work: its websocket
was being handed to the wrong URL by the edge, and nothing here ever opened one.

So this walks the path, as the shared demo account, which exists to be logged in to and
whose work reaches nobody's record:

  ssh           through sshd, the forced command, the API and the runner, into a workspace
  the card      the login card is what a cadet reads first; it has to be there
  the link      `c3t console` has to print a sign-in link
  sign in       the link has to become a session cookie, once
  the shell     the page, then a websocket through the edge to ttyd, then a command typed
                into it and its output read back
  the desktop   the page, noVNC's entry page, then a websocket to the VNC server and its
                greeting

It uses nothing but what a cadet's own laptop would send, so it fails where they would.
What it does not do is run a browser, so it cannot see a page that loads and draws wrong;
the tests hold the pages to their content policy instead.
"""
import base64
import datetime as dt
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import struct
import subprocess
import tempfile
import time

from common import CONFIG_DIR, DATA, atomic_write, read_config

RESULT = DATA / 'canary.json'
ACCOUNT = 'demo'
KEY = CONFIG_DIR / 'demo-key'
DECISION = CONFIG_DIR / 'demo-account.json'
CERTIFICATE = CONFIG_DIR / 'tls/server.crt'
HOST_KEYS = Path('/etc/ssh')
LINK = re.compile(r'https://[0-9A-Za-z.:-]+/auth/[A-Za-z0-9_-]{40,100}\?next=(?:console|desktop)')


class Failed(Exception):
    """One step did not do what a cadet needs it to. The message is for a person."""


# ---------------------------------------------------------------------------------------
# Just enough of RFC 6455 to be a browser's side of a websocket.

def encode_frame(payload, opcode=0x2, mask=None):
    """One masked frame, as a client must send it."""
    mask = mask or os.urandom(4)
    head = bytearray([0x80 | opcode])
    if len(payload) < 126:
        head.append(0x80 | len(payload))
    elif len(payload) < 65536:
        head.append(0x80 | 126)
        head += struct.pack('>H', len(payload))
    else:
        head.append(0x80 | 127)
        head += struct.pack('>Q', len(payload))
    return bytes(head) + mask + bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))


class WebSocket:
    def __init__(self, stream):
        self.stream = stream

    def exactly(self, count):
        data = b''
        while len(data) < count:
            chunk = self.stream.recv(count - len(data))
            if not chunk:
                raise Failed('the connection closed in the middle of a message')
            data += chunk
        return data

    def send(self, payload, opcode=0x2):
        self.stream.sendall(encode_frame(payload, opcode))

    def receive(self):
        """The next whole message, as bytes. Pings are answered and skipped."""
        message = b''
        while True:
            first, second = self.exactly(2)
            length = second & 0x7f
            if length == 126:
                length = struct.unpack('>H', self.exactly(2))[0]
            elif length == 127:
                length = struct.unpack('>Q', self.exactly(8))[0]
            payload = self.exactly(length)
            opcode = first & 0x0f
            if opcode == 0x8:
                raise Failed('the far end closed the websocket')
            if opcode == 0x9:
                self.send(payload, opcode=0xA)
                continue
            if opcode == 0xA:
                continue
            message += payload
            if first & 0x80:
                return message

    def close(self):
        try:
            self.stream.close()
        except OSError:
            pass


def open_websocket(address, path, cookie, protocol, context, timeout=15):
    """Upgrade to a websocket through the edge, as the signed-in browser would."""
    raw = socket.create_connection((address, 443), timeout=timeout)
    stream = context.wrap_socket(raw, server_hostname=address)
    key = base64.b64encode(os.urandom(16)).decode()
    stream.sendall((f'GET {path} HTTP/1.1\r\nHost: {address}\r\nUpgrade: websocket\r\n'
                    f'Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n'
                    f'Sec-WebSocket-Protocol: {protocol}\r\nOrigin: https://{address}\r\n'
                    f'Cookie: {cookie}\r\n\r\n').encode())
    head = b''
    while b'\r\n\r\n' not in head:
        chunk = stream.recv(1)
        if not chunk:
            break
        head += chunk
    status = head.split(b'\r\n', 1)[0].decode(errors='replace')
    if ' 101 ' not in status + ' ':
        stream.close()
        raise Failed(f'{path} answered "{status or "nothing"}" where a websocket should have opened')
    return WebSocket(stream)


# ---------------------------------------------------------------------------------------
# The steps.

def trust():
    """Trust the range's own certificate and nothing else.

    It is self-signed and names an address, so the name is not checked. The certificate
    is: this must be talking to the edge, not to whatever answers on that address.
    """
    context = ssl.create_default_context(cafile=str(CERTIFICATE))
    context.check_hostname = False
    return context


def known_hosts(address, folder):
    """A known_hosts naming this machine's own host keys, so ssh can be strict about it."""
    lines = []
    for public in sorted(HOST_KEYS.glob('ssh_host_*_key.pub')):
        parts = public.read_text().split()
        if len(parts) >= 2:
            lines.append(f'{address} {parts[0]} {parts[1]}')
    path = Path(folder) / 'known_hosts'
    path.write_text('\n'.join(lines) + '\n')
    return path


def log_in(address, command='console', timeout=120):
    """Everything a session prints, having asked it for a sign-in link and left."""
    with tempfile.TemporaryDirectory(prefix='c3t-canary-') as folder:
        result = subprocess.run(
            ['ssh', '-tt', '-i', str(KEY), '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes',
             '-o', 'StrictHostKeyChecking=yes', '-o', f'UserKnownHostsFile={known_hosts(address, folder)}',
             '-o', 'LogLevel=ERROR', '-o', 'ConnectTimeout=10', f'{ACCOUNT}@{address}'],
            input=f'c3t {command}\nexit\n', capture_output=True, text=True, timeout=timeout)
    return (result.stdout + result.stderr).replace('\r', '')


def get(address, path, context, cookie=None, timeout=15):
    connection = http.client.HTTPSConnection(address, 443, context=context, timeout=timeout)
    try:
        connection.request('GET', path, headers={'Cookie': cookie} if cookie else {})
        response = connection.getresponse()
        return response.status, dict((k.lower(), v) for k, v in response.getheaders()), response.read(400000)
    finally:
        connection.close()


def sign_in(address, link, context):
    """Trade the single-use link for a session, as opening it in a browser does."""
    status, headers, _ = get(address, link.split(address, 1)[1], context)
    cookie = (headers.get('set-cookie') or '').split(';', 1)[0]
    if status != 303 or not cookie.startswith('c3t_session='):
        raise Failed(f'the sign-in link answered {status} and set no session')
    return cookie


def shell(address, cookie, context, patience=20):
    status, _, body = get(address, '/console', context, cookie)
    if status != 200 or b'/console/term/' not in body:
        raise Failed(f'/console answered {status} without the shell in it')
    status, headers, body = get(address, '/console/term/token', context, cookie)
    if status != 200 or 'json' not in headers.get('content-type', ''):
        raise Failed(f'the shell answered {status} for its token; the edge is not passing the path through')
    socket_ = open_websocket(address, '/console/term/ws', cookie, 'tty', context)
    try:
        socket_.send(json.dumps({'AuthToken': json.loads(body).get('token', ''),
                                 'columns': 120, 'rows': 30}).encode())
        marker = f'canary-{os.getpid()}'
        # '0' is ttyd's "this is input". The arithmetic is so the echo of the keystrokes
        # cannot be mistaken for the output of the command.
        socket_.send(b'0' + f'echo {marker}-$((6*7))\r'.encode())
        seen, deadline = b'', time.monotonic() + patience
        while time.monotonic() < deadline:
            message = socket_.receive()
            if message[:1] == b'0':
                seen += message[1:]
                if f'{marker}-42'.encode() in seen:
                    return 'a command typed into the page ran in the workspace'
        raise Failed('the shell opened, and a command typed into it produced nothing')
    except socket.timeout:
        raise Failed('the shell opened and then said nothing for too long') from None
    finally:
        socket_.close()


def desktop(address, cookie, context, patience=30):
    status, _, body = get(address, '/desktop', context, cookie)
    if status != 200 or b'/desktop/vnc/c3t.html' not in body:
        raise Failed(f'/desktop answered {status} without the desktop in it')
    # A workspace that was created by this very login is still starting its X server. A
    # cadet clicking through would wait the same few seconds, so this does.
    for _ in range(patience):
        status, _, body = get(address, '/desktop/vnc/c3t.html', context, cookie)
        if status == 200:
            break
        time.sleep(1)
    if status != 200 or b'c3t-start.js' not in body:
        raise Failed(f"the desktop's own page answered {status} after {patience}s; "
                     'is the workspace image current?')
    socket_ = open_websocket(address, '/desktop/vnc/websockify', cookie, 'binary', context)
    try:
        greeting = socket_.receive()
    except socket.timeout:
        raise Failed('the desktop socket opened and the X server behind it never spoke') from None
    finally:
        socket_.close()
    if not greeting.startswith(b'RFB '):
        raise Failed('the desktop socket opened on something that is not a VNC server')
    return 'the X server greeted the browser (' + greeting.decode(errors='replace').strip() + ')'


def run(address=None):
    """Walk the path. Returns {'ok', 'steps': [(name, ok, detail)], ...} and never raises."""
    started = time.monotonic()
    result = {'at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
              'account': ACCOUNT, 'steps': [], 'ok': False, 'skipped': None}
    try:
        decision = json.loads(DECISION.read_text())
    except (OSError, ValueError):
        decision = {}
    if not decision.get('enabled') or not KEY.is_file():
        # Somebody decided the shared account should be off. That is theirs to decide, and
        # it leaves this with nobody to log in as; it is not a failure of the range.
        result.update(ok=True, skipped='the demo account is off, so there is nobody to log in as')
        return result
    address = address or read_config().get('server_ip') or '172.31.1.2'

    def step(name, action):
        try:
            detail = action()
        except Failed as problem:
            result['steps'].append((name, False, str(problem)))
            return None
        except (OSError, subprocess.SubprocessError, ssl.SSLError, ValueError) as problem:
            result['steps'].append((name, False, f'{type(problem).__name__}: {problem}'[:200]))
            return None
        result['steps'].append((name, True, detail if isinstance(detail, str) else ''))
        return detail if detail is not None else True

    def session():
        printed = log_in(address)
        if 'START HERE' not in printed:
            last = [line for line in printed.splitlines() if line.strip()][-1:] or ['nothing was printed']
            raise Failed('logged in over ssh and no login card came back: ' + last[0][:160])
        found = LINK.search(printed)
        if not found:
            raise Failed('the login worked, and `c3t console` printed no sign-in link')
        state['link'] = found.group(0)
        return 'ssh, the forced command, the API, the runner and the workspace image'

    def signed_in():
        state['cookie'] = sign_in(address, state['link'], context)
        return 'the link became a browser session'

    state = {}
    context = trust()
    if step('log in', session) and step('sign in', signed_in):
        step('the shell', lambda: shell(address, state['cookie'], context))
        step('the desktop', lambda: desktop(address, state['cookie'], context))
    result['ok'] = bool(result['steps']) and all(ok for _, ok, _ in result['steps'])
    result['seconds'] = round(time.monotonic() - started, 1)
    return result


def workspace_running():
    found = subprocess.run(['docker', 'ps', '-q', '--filter', f'name=^c3t-ws-{ACCOUNT}$'],
                           capture_output=True, text=True, check=False)
    return bool(found.stdout.strip())


def walk(also=()):
    """run(), then anything in `also`, and leave the range as it was found.

    `also` is (name, action) pairs: more to prove while a workspace is known to be up. Each
    action returns a sentence or raises, and becomes a step like the others. They run even
    when the login was skipped, because none of them needs the demo account.

    Logging in creates the demo workspace, desktop and all. If it was not there before,
    nobody was using it, and it is removed again; left alone it would sit until the nightly
    reset and make a quiet afternoon look like somebody was logged in. If it was there,
    somebody may be in it, and it is not touched.
    """
    already = workspace_running()
    result = run()
    for name, action in also:
        try:
            result['steps'].append((name, True, action() or ''))
        except Exception as problem:                               # noqa: BLE001
            result['steps'].append((name, False, str(problem).strip().splitlines()[0][:200]
                                    if str(problem).strip() else type(problem).__name__))
    result['ok'] = all(ok for _, ok, _ in result['steps'])
    if not already and not result.get('skipped'):
        subprocess.run(['docker', 'rm', '-f', f'c3t-ws-{ACCOUNT}'], capture_output=True, check=False)
    return result


def record(result):
    atomic_write(RESULT, json.dumps(result, indent=2), mode=0o640)


def last():
    try:
        return json.loads(RESULT.read_text())
    except (OSError, ValueError):
        return None


def failure(result):
    """(what failed, why) for the first step that did, or None."""
    for name, ok, detail in (result or {}).get('steps') or []:
        if not ok:
            return name, detail
    return None
