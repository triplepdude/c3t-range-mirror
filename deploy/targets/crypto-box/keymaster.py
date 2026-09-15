"""section-crypto-box: the box that decides whether a cadet brought a script.

What a cadet finds, and why each of them is here:
  an HTTP note on 80                     enumeration; it names the service on 7731
  a token service on 7731                eight stages of layered encoding, 5.0 s each
  the chain named on every stage line    the box describes its own encoding; no guessing
  a vault reader after a clean run       the reward, and the only way a file leaves here
  a path check that knows one trick      it refuses .. and joins the rest onto the vault

Eight stages at 5.0 seconds is the whole design. Five and not two because the first
measurement was made on an idle host; on a night with twenty boards up, a cadet whose script
is correct must not lose to this machine being busy. One stage is a person, a terminal and the
base64 command; eight of them in a row against a clock is ten lines of Python or a bash
while-read loop, and a cadet finds that out by losing stage two. The service resets instead
of hanging up, because the loop a cadet is writing is the loop they need to keep running.

Nothing here reaches off the container: it binds, it answers, and the runner has already put
it on the cadet's own /24 with no route anywhere else.
"""
import base64
import binascii
import http.server
import os
import random
import socket
import socketserver
import stat
import string
import threading
import time

GAUNTLET_PORT = 7731
STAGES = 8
DEADLINE = 5.0
VAULT = '/opt/drill/vault'
# A token is under thirty characters and a command is under a hundred. Anything longer is a
# client that has lost the protocol, and the buffer it would fill is the container's 256m.
MAX_LINE = 4096
MAX_FILE = 1 << 20
# A wrong answer costs a reset, not a connection, so a cadet debugging a decoder can stay
# put. The cap is only there so a client that reads and never answers cannot own a thread
# for the whole forty-five minutes.
MAX_STAGES = 400
IDLE_STRIKES = 3
READER_IDLE = 120.0
# One thread per session, and the container is capped at 256 pids, which counts threads.
# Twenty-four is more sessions than a section has cadets and still leaves the cap far away.
SESSIONS = threading.Semaphore(24)
TOKEN_CHARS = string.ascii_uppercase + string.digits


class Hangup(Exception):
    """The client went away, or sent a line longer than any token or command needs."""


def rot13(data):
    out = bytearray(data)
    for index, char in enumerate(out):
        if 65 <= char <= 90:
            out[index] = 65 + (char - 65 + 13) % 26
        elif 97 <= char <= 122:
            out[index] = 97 + (char - 97 + 13) % 26
    return bytes(out)


# The four words a stage line is allowed to name. Each one is a single command already on
# the cadet workspace - base64 -d, base32 -d, xxd -r -p, tr - and three lines of Python.
# A word whose obvious tool is missing would make the drill about finding a substitute,
# which is why reversal is not one of them: the cadet workspace ships no rev. Nothing
# in this list is cryptography to break. The lesson is automating what a cadet already
# knows, fast enough that the clock stops being the thing that decides.
ENCODERS = {
    'base64': base64.b64encode,
    'base32': base64.b32encode,
    'hex': binascii.hexlify,
    'rot13': rot13,
}

BANNER = (
    'keymaster 1.4 token service\n'
    'Each stage prints the chain that made its payload, outermost transform first.\n'
    'Undo the chain in the order printed and send the recovered token back as one line.\n'
    'chain words: base64 base32 hex rot13\n'
    'You have %.1f seconds per stage and need %d in a row. A miss resets you to stage 1.\n'
    % (DEADLINE, STAGES)
)

GRANTED = (
    'granted: vault reader online\n'
    'commands: LIST, READ <name>, QUIT\n'
)

NOTE = (
    'keymaster 1.4 issuing service\n'
    'service:      tcp/7731\n'
    'stages:       %d in a row, no misses\n'
    'deadline:     %.1f s per stage\n'
    'stage line:   stage <n>/%d chain=<words> data=<payload>\n'
    'chain words:  base64 base32 hex rot13, outermost first\n'
    'reward:       a reader for the vault at %s\n'
    'operators:    the deadline came down from 30 s after the audit. Use a client.\n'
    % (STAGES, DEADLINE, STAGES, VAULT)
)

PAGE = (
    '<!doctype html><html><head><title>keymaster</title></head><body>'
    '<h1>keymaster</h1><p>Token issuing service. Operators only.</p>'
    '<!-- protocol summary kept at /protocol.txt since the audit -->'
    '</body></html>'
)


def chain_for(stage):
    """Two transforms to start with, three from stage three on.

    A cadet gets to see a short chain work before the length is enough to punish a decoder
    that undoes the words in the order it likes rather than the order it was given. Three
    of four words in a random order is twenty-four different chains, which is more than
    anybody types out by hand and no work at all for a script.
    """
    width = 2 if stage <= 2 else 3
    return random.sample(sorted(ENCODERS), width)


def stage_data(stage):
    """A token, the chain that hid it, and the payload. Every encoder here is ASCII in and
    ASCII out, so a payload is always one printable line."""
    token = 'token-%d-%s' % (stage, ''.join(random.choice(TOKEN_CHARS) for _ in range(6)))
    chain = chain_for(stage)
    data = token.encode()
    for word in reversed(chain):
        data = ENCODERS[word](data)
    return token, chain, data.decode('ascii')


def shown(text):
    """Whatever the client sent, safe to put back on a cadet's terminal and short enough to
    read next to the token it was meant to be."""
    clean = ''.join(char if ' ' <= char <= '~' else '.' for char in str(text))
    return clean[:64] or '(nothing)'


class Reader:
    """One line at a time off a socket, with the clock the stage is judged against.

    The deadline is on the whole line, not on each packet, so a client that dribbles a
    byte at a time does not get longer than a client that sends it in one write.
    """

    def __init__(self, connection):
        self.connection = connection
        self.buffer = b''

    def line(self, limit):
        ends = time.monotonic() + limit
        while b'\n' not in self.buffer:
            if len(self.buffer) > MAX_LINE:
                raise Hangup('line too long')
            left = ends - time.monotonic()
            if left <= 0:
                return None
            self.connection.settimeout(left)
            try:
                chunk = self.connection.recv(1024)
            except socket.timeout:
                return None
            except OSError as error:
                raise Hangup(str(error))
            if not chunk:
                raise Hangup('closed')
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b'\n')
        return line.decode('ascii', 'replace').strip()


class Keymaster(socketserver.BaseRequestHandler):

    def say(self, text):
        try:
            self.request.sendall(text.encode('ascii', 'replace'))
        except OSError as error:
            raise Hangup(str(error))

    def handle(self):
        if not SESSIONS.acquire(blocking=False):
            # Turning a session away is honest and cheap. Accepting it and dying is not:
            # the runner treats an exited container as a failed instance and the cadet's
            # night ends with it.
            try:
                self.request.sendall(b'busy: too many sessions, try again\n')
            except OSError:
                pass
            return
        try:
            self.session()
        except (Hangup, OSError):
            pass
        except Exception:
            # Every other fault belongs to this one connection. A handler that raises must
            # never take the listener down with it.
            pass
        finally:
            SESSIONS.release()

    def session(self):
        reader = Reader(self.request)
        self.say(BANNER)
        stage = 1
        served = 0
        idle = 0
        while served < MAX_STAGES:
            token, chain, data = stage_data(stage)
            served += 1
            self.say('stage %d/%d chain=%s data=%s\n' % (stage, STAGES, ','.join(chain), data))
            answer = reader.line(DEADLINE)
            if answer is None:
                idle += 1
                if idle >= IDLE_STRIKES:
                    self.say('closing: no answers\n')
                    return
                # The expected token goes out on a miss on purpose. A cadet whose rot13
                # runs the wrong way needs to see the two strings side by side once, and
                # the next stage is new random data, so it gives nothing else away.
                self.say('fail %d/%d timeout expected=%s\nreset\n' % (stage, STAGES, token))
                stage = 1
                continue
            idle = 0
            if answer == token:
                self.say('ok %d/%d\n' % (stage, STAGES))
                if stage >= STAGES:
                    return self.vault(reader)
                stage += 1
                continue
            self.say('fail %d/%d expected=%s got=%s\nreset\n'
                     % (stage, STAGES, token, shown(answer)))
            stage = 1
        self.say('closing: too many attempts on one connection\n')

    def vault(self, reader):
        self.say(GRANTED)
        while True:
            line = reader.line(READER_IDLE)
            if line is None:
                self.say('closing: idle\n')
                return
            word, _, rest = line.partition(' ')
            word = word.strip().upper()
            rest = rest.strip()
            if not word:
                continue
            if word == 'QUIT':
                self.say('bye\n')
                return
            if word == 'LIST':
                self.listing()
            elif word == 'READ':
                self.item(rest)
            else:
                self.say('commands: LIST, READ <name>, QUIT\n')

    def listing(self):
        try:
            names = sorted(os.listdir(VAULT))
        except OSError:
            names = []
        self.say('list: %s\n' % VAULT)
        for name in names:
            mark = '/' if os.path.isdir(os.path.join(VAULT, name)) else ''
            self.say('  %s%s\n' % (shown(name), mark))

    def item(self, name):
        """The one weakness on this box, and the whole reason a flag here is retrievable.

        Whoever wrote this blocked the traversal they had heard of and handed the rest to
        os.path.join, which drops the vault root the moment the name it is given starts
        with a slash. It is the shape a cadet meets again in every download, template and
        report parameter, in every language whose join behaves like this one.
        """
        if not name:
            self.say('read: needs a name\n')
            return
        if '..' in name:
            self.say('read: denied, no traversal\n')
            return
        path = os.path.join(VAULT, name)
        try:
            mode = os.stat(path).st_mode
        except (OSError, ValueError):
            self.say('read: no item at %s\n' % shown(path))
            return
        if stat.S_ISDIR(mode):
            self.say('read: %s is a directory\n' % shown(path))
            return
        if not stat.S_ISREG(mode):
            # Opening a fifo would hold this thread until the drill ends, and no drill
            # asks for a device, so a name that is neither file nor directory stops here.
            self.say('read: %s is not a file\n' % shown(path))
            return
        try:
            with open(path, 'rb') as handle:
                body = handle.read(MAX_FILE + 1)
        except (OSError, ValueError):
            self.say('read: no item at %s\n' % shown(path))
            return
        cut = len(body) > MAX_FILE
        body = body[:MAX_FILE]
        self.say('read: %s %d bytes%s\n----8<----\n'
                 % (shown(path), len(body), ' (truncated)' if cut else ''))
        try:
            self.request.sendall(body if body.endswith(b'\n') else body + b'\n')
        except OSError as error:
            raise Hangup(str(error))
        self.say('----8<----\n')


class Note(http.server.BaseHTTPRequestHandler):
    server_version = 'keymaster/1.4'
    sys_version = ''

    def answer(self, body, kind):
        payload = body.encode()
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path.startswith('/protocol.txt'):
            return self.answer(NOTE, 'text/plain')
        return self.answer(PAGE, 'text/html')

    def do_HEAD(self):
        # Without this, every `curl -I` at the box answers 501, which teaches a cadet
        # something true about BaseHTTPRequestHandler and nothing about this service.
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()

    def log_message(self, *args):
        pass


def main():
    socketserver.TCPServer.allow_reuse_address = True
    # Ten cadets pointing a script at the box at 1715 arrive as ten connections at once,
    # and the default backlog of five turns the rest into connection refused.
    socketserver.ThreadingTCPServer.request_queue_size = 64
    socketserver.ThreadingTCPServer.daemon_threads = True
    for port, handler in ((GAUNTLET_PORT, Keymaster), (80, Note)):
        server = socketserver.ThreadingTCPServer(('0.0.0.0', port), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Event().wait()


if __name__ == '__main__':
    main()
