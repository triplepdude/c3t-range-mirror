"""section-creds-box: a credential store left where it can be read, and the service those
credentials open.

A password night needs four things in a row, and this box is all four: material to find, a
format to work out, a crack that finishes inside the block, and somewhere the cracked
password is worth something. Port 80 is the provisioning console, and its nightly account
export is browsable because the 2.4 upgrade put the export mount under the document root.
Port 8140 is the sync daemon those accounts belong to; once a cadet authenticates, its GET
command joins the name it was handed onto the profile directory without looking at it,
which is the arbitrary file read the drill ends on.

The console serves the export from a fixed list of four names read once at startup, so the
only way to read anything else on this box is the one weakness above. A cadet never gets a
shell here: all of it happens over these two sockets from the workspace on the same /24.
"""
import hashlib
import http.server
import os
import socketserver
import stat
import sys
import threading
import time

# Verifies the $6$ and $1$ entries without this file ever holding a plaintext password. A
# cadet who reaches the file read can fetch /opt/drill/serve.py, and finding the passwords
# sitting in it would retire the lesson they just did the work for.
import crypt

ACCOUNT_DIR = '/etc/provsync/accounts'
PROFILE_DIR = '/etc/provsync/profiles'
EXPORT_DIR = '/srv/provsync/exports'
EXPORT_FILES = ('README', 'provsync.conf', 'shadow.bak', 'legacy-accounts.csv')
CONSOLE_PORT = 80
SYNC_PORT = 8140
VERSION = 'provsync 1.6'
MAX_LINE = 4096
MAX_FETCH = 65536

STATUS_PAGE = """<!doctype html><html><head><title>Sentinel Provisioning Console</title></head>
<body><h1>Sentinel Provisioning Console</h1>
<p>Account provisioning for S1. This page is status only; provisioning is done through the
sync daemon.</p>
<table>
<tr><td>console</td><td>2.4.1</td></tr>
<tr><td>sync daemon</td><td>provsync 1.6, listening on 8140</td></tr>
<tr><td>accounts managed</td><td>4</td></tr>
<tr><td>last account export</td><td>2026-09-12 02:15</td></tr>
</table>
<!-- 2.4 upgrade: the nightly export mount ended up under the document root. S1-118 open. -->
</body></html>"""

ROBOTS = 'User-agent: *\nDisallow: /exports/\nDisallow: /console/\n'

HELP_TEXT = [
    '214-provsync commands',
    '214-AUTH <user> <password>   authenticate against the provisioning account store',
    '214-STAT                     daemon status and paths',
    '214-LIST                     profiles this account may fetch',
    '214-GET <profile>            fetch one profile out of the profile directory',
    '214 QUIT',
]


def read_lines(path):
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as handle:
            return [line.strip() for line in handle]
    except OSError:
        return []


def load_accounts():
    """Every account the sync daemon will authenticate.

    Read from the same two files the export publishes, so a password that cracks is a
    password that works. A box where the hash a cadet cracks and the check the service runs
    can drift is a box that lies to a cadet halfway through a drill.
    """
    found = {}
    for line in read_lines(os.path.join(ACCOUNT_DIR, 'shadow.bak')):
        fields = line.split(':')
        # '*' and '!' are locked accounts with no hash behind them, which is worth a cadet
        # learning to skip before they spend the block cracking nothing.
        if len(fields) > 1 and fields[1].startswith('$'):
            found[fields[0]] = ('crypt', fields[1], 'enabled')
    for line in read_lines(os.path.join(ACCOUNT_DIR, 'legacy-accounts.csv')):
        fields = [field.strip() for field in line.split(',')]
        if len(fields) >= 4 and fields[1] in ('md5', 'sha1'):
            found[fields[0]] = (fields[1], fields[2].lower(), fields[3])
    return found


def password_ok(record, password):
    algorithm, digest, _ = record
    try:
        if algorithm == 'crypt':
            return crypt.crypt(password, digest) == digest
        return hashlib.new(algorithm, password.encode()).hexdigest() == digest
    except (OSError, ValueError):
        return False


def load_exports():
    """The four files the console publishes, by exact name and nothing else.

    Held in memory from startup so the console has no path handling in it at all. The one
    deliberate weakness on this box is GET on the sync daemon; a second one here would let a
    cadet skip the crack, which is the whole drill.
    """
    published = {}
    for name in EXPORT_FILES:
        try:
            with open(os.path.join(EXPORT_DIR, name), 'rb') as handle:
                published[name] = handle.read(MAX_FETCH)
        except OSError:
            continue
    return published


ACCOUNTS = load_accounts()
EXPORTS = load_exports()


class Console(http.server.BaseHTTPRequestHandler):
    server_version = 'provsync-console/2.4.1'
    sys_version = ''
    # A client that opens the socket and sends no request would otherwise hold a thread for
    # the life of the box. Nothing legitimate here is a person typing HTTP by hand.
    timeout = 30

    def reply(self, code, body, kind='text/html'):
        payload = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('X-Provsync-Node', 's1-prov-01')
        self.end_headers()
        self.wfile.write(payload)

    def index(self):
        rows = ['<a href="%s">%s</a>%s%d' % (name, name, ' ' * max(1, 28 - len(name)), len(body))
                for name, body in sorted(EXPORTS.items())]
        return ('<!doctype html><html><head><title>Index of /exports/</title></head>'
                '<body><h1>Index of /exports/</h1><pre>\n' + '\n'.join(rows) +
                '\n</pre><address>provsync-console/2.4.1</address></body></html>')

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path in ('/', '/index.html'):
            return self.reply(200, STATUS_PAGE)
        if path == '/robots.txt':
            return self.reply(200, ROBOTS, 'text/plain')
        if path == '/exports/':
            return self.reply(200, self.index())
        if path.startswith('/exports/'):
            # Exact name against the list loaded at startup. Nothing here joins a path.
            name = path[len('/exports/'):]
            if name in EXPORTS:
                return self.reply(200, EXPORTS[name], 'text/plain')
            return self.reply(404, '<p>not found</p>')
        if path.startswith('/console'):
            return self.reply(403, '<p>The console is served on the internal VLAN only.</p>')
        return self.reply(404, '<p>not found</p>')

    def do_HEAD(self):
        # Without this every `curl -I` against the box answers 501, which teaches a cadet
        # something true about BaseHTTPRequestHandler and nothing about HTTP.
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('X-Provsync-Node', 's1-prov-01')
        self.end_headers()

    def log_message(self, *args):
        pass


class Sync(socketserver.StreamRequestHandler):
    # Long enough for a cadet typing commands into nc with one hand on their notes, short
    # enough that a connection somebody walked away from does not hold a thread all night.
    timeout = 300

    def send(self, text):
        self.wfile.write(text.encode() + b'\r\n')

    def handle(self):
        self.account = None
        self.errors = 0
        try:
            self.send('220 %s (S1 provisioning sync) ready' % VERSION)
            while self.step():
                pass
        except (OSError, TimeoutError):
            return

    def step(self):
        raw = self.rfile.readline(MAX_LINE)
        if not raw:
            return False
        if len(raw) >= MAX_LINE and not raw.endswith(b'\n'):
            # The rest of an oversized line would be read back as commands, so the honest
            # answer is to say so and hang up rather than act on half of it.
            self.send('500 line too long')
            return False
        line = raw.decode('utf-8', 'replace').strip()
        if not line:
            return self.unrecognised()
        command = line.split()[0].upper()
        argument = line[len(line.split()[0]):].strip()
        if command not in ('QUIT', 'HELP', 'STAT', 'AUTH', 'LIST', 'GET'):
            return self.unrecognised()
        # The budget below counts consecutive bad lines only, so a cadet who mistypes and
        # then types something real is never dropped for it.
        self.errors = 0
        if command == 'QUIT':
            self.send('221 closing')
            return False
        if command == 'HELP':
            for text in HELP_TEXT:
                self.send(text)
            return True
        if command == 'STAT':
            self.send('211 %s profiles=%s accounts=%d auth=%s'
                      % (VERSION, PROFILE_DIR, len(ACCOUNTS), self.account or 'none'))
            return True
        if command == 'AUTH':
            return self.authenticate(argument)
        if command in ('LIST', 'GET'):
            if not self.account:
                self.send('530 authenticate first')
                return True
            return self.listing() if command == 'LIST' else self.fetch(argument)

    def unrecognised(self):
        """What the daemon says to a line it cannot parse, and when it stops answering.

        Before AUTH it is one reply and a hang-up, which is what a daemon reachable by
        anything on the subnet should do and what keeps a version scan quick: a connection
        left open after a probe that missed costs `nmap -sV` a six second timeout, and there
        are dozens of probes. After AUTH it takes two bad lines in a row, so a cadet working
        the protocol by hand is not dropped for one typo.
        """
        self.errors += 1
        self.send('500 unknown command')
        if self.account is None or self.errors >= 2:
            self.send('421 closing')
            return False
        return True

    def authenticate(self, argument):
        fields = argument.split(None, 1)
        if len(fields) != 2:
            self.send('501 AUTH <user> <password>')
            return True
        user, password = fields
        record = ACCOUNTS.get(user)
        if record is None:
            self.send('530 no such account')
        elif record[2] != 'enabled':
            # A cracked password on a retired account is a real outcome, so the daemon says
            # which of the two happened instead of leaving a cadet to guess.
            self.send('530 account %s is %s' % (user, record[2]))
        elif password_ok(record, password):
            self.account = user
            self.send('230 %s authenticated, profile fetch enabled' % user)
        else:
            self.send('530 authentication failed')
        return True

    def listing(self):
        try:
            names = sorted(os.listdir(PROFILE_DIR))
        except OSError:
            names = []
        self.send('215 %d profiles' % len(names))
        for name in names:
            self.send(name)
        self.send('.')
        return True

    def fetch(self, name):
        if not name:
            self.send('501 GET <profile>')
            return True
        # The whole lesson of this box, in one line: the daemon trusts that a profile name
        # is a profile name. It is the same join a cadet will find in a file download
        # parameter, a template loader and a log viewer for the rest of their career.
        path = os.path.join(PROFILE_DIR, name)
        try:
            info = os.stat(path)
        except (OSError, ValueError):
            self.send('550 no such profile')
            return True
        if not stat.S_ISREG(info.st_mode):
            self.send('550 not a regular file')
            return True
        if info.st_size > MAX_FETCH:
            self.send('550 profile too large')
            return True
        try:
            # O_NONBLOCK so a name that resolves to a pipe or to something under /proc that
            # never finishes returns an error instead of parking a thread for the night.
            descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                body = os.read(descriptor, MAX_FETCH)
            finally:
                os.close(descriptor)
        except (OSError, ValueError):
            self.send('550 profile unreadable')
            return True
        self.send('213 %d bytes' % len(body))
        # Trailing newline so a profile that does not end in one does not run into the next
        # reply on a cadet's terminal.
        self.wfile.write(body + b'\r\n')
        return True


class SyncServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    # socketserver's default backlog is five. A section that scans the box at the same
    # moment gets connections refused at five, and a refused connection reads to a cadet
    # like a box that is down.
    request_queue_size = 64

    def handle_error(self, request, client_address):
        # One line, not a traceback. `docker logs` is how an operator decides whether this
        # box is healthy, and a cadet feeding it garbage is not a fault of the box.
        fault = sys.exc_info()[1]
        print('sync: %s from %s' % (type(fault).__name__, client_address[0]), flush=True)


class ConsoleServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        fault = sys.exc_info()[1]
        print('console: %s from %s' % (type(fault).__name__, client_address[0]), flush=True)


def keep_serving(build):
    """Hold one listener up for the life of the container.

    The runner treats an exited container as a failed instance and takes the board down
    with it, so a listener that falls over is rebuilt here rather than being allowed to end
    a cadet's night at 1740.
    """
    while True:
        try:
            server = build()
        except OSError:
            time.sleep(1)
            continue
        try:
            server.serve_forever()
        except Exception:
            # Broad on purpose. Anything that gets past a handler and out of the accept loop
            # has to end in a new listener, not in one dead port on a box that still looks up.
            pass
        finally:
            print('listener restarting', flush=True)
            try:
                server.server_close()
            except OSError:
                pass
        time.sleep(1)


def main():
    threading.Thread(target=keep_serving,
                     args=(lambda: ConsoleServer(('0.0.0.0', CONSOLE_PORT), Console),),
                     daemon=True).start()
    threading.Thread(target=keep_serving,
                     args=(lambda: SyncServer(('0.0.0.0', SYNC_PORT), Sync),),
                     daemon=True).start()
    threading.Event().wait()


if __name__ == '__main__':
    main()
