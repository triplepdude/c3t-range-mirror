"""The services on section-linux-box. Deliberately small and deliberately noisy.

Four listening ports with real banners, because the first thing a drill asks a cadet to do
is find out what is running and what version it claims to be. Nothing here reaches off the
container: it binds, it answers, and the runner has already put it on the cadet's own /24
with no route anywhere else.

One of them gives files back, and it has to. A cadet never gets a shell on this box, so a
flag place the catalogue advertises is only real if a file in it can be pulled over the
wire. That is the backup agent on 9001: the old service the staging note on the web root
says moved there, still answering under the mail banner nobody updated. It knows none of
the SMTP verbs, it names its own to HELP, and its FETCH refuses any name containing '..'
and then hands the rest to os.path.join, which drops the backup root the moment the name
starts with a slash. The lesson is the pair: the banner is not the service, and a blocklist
is not a path check.
"""
import http.server
import os
import socket
import socketserver
import threading

BANNERS = {
    22: b'SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.4\r\n',
    9001: b'220 drill-relay ESMTP Postfix (Ubuntu)\r\n',
}

# Where the agent believes its backup set lives. Named once, because a cadet who gets past
# the filter is escaping this directory and the drill text has to be able to say so.
BACKUP_ROOT = '/srv/shared'
# Each session holds a thread, so sessions are capped well under the container's pids limit
# of 256. A cadet's first instinct is a full port scan from three terminals at once, and the
# box has to still be answering when they come back to it.
SESSIONS = threading.BoundedSemaphore(24)
# Nothing on this protocol has a legitimate long line and no backup member worth fetching is
# large. Both caps exist so one rude client cannot walk a 256m container into the OOM killer.
MAX_LINE = 1024
MAX_FETCH = 64 * 1024
IDLE_SECONDS = 30


class Page(http.server.BaseHTTPRequestHandler):
    server_version = 'nginx/1.18.0'
    sys_version = ''

    def do_GET(self):
        body = (b'<html><head><title>drill host</title></head><body>'
                b'<h1>It works</h1><p>internal tooling, nothing to see</p>'
                b'<!-- staging notes moved to /notes.txt -->'
                b'</body></html>')
        if self.path == '/notes.txt':
            body = (b'moved the old service to 9001\n'
                    b'reminder: audit the suid list again\n')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html' if self.path != '/notes.txt' else 'text/plain')
        self.send_header('X-Powered-By', 'drill-host/1.4')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        # BaseHTTPRequestHandler answers 501 to anything it has no do_ method for, and
        # `curl -sSI` is the first thing a banner-grabbing drill reaches for.
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('X-Powered-By', 'drill-host/1.4')
        self.end_headers()

    def log_message(self, *args):
        pass


def member(name):
    """Where the agent thinks a backup member lives, or None if it refused the name.

    This is the check a cadet has to get past, and it is the one a great deal of real code
    ships with: refuse the string '..' and trust os.path.join with whatever is left. join
    throws the base directory away outright when the name it is handed is absolute, so the
    filter stops the traversal a cadet tries first and stops nothing else.
    """
    if '..' in name:
        return None
    return os.path.join(BACKUP_ROOT, name)


class BackupAgent(socketserver.StreamRequestHandler):
    """The service on 9001, wearing the retired relay's banner.

    A cadet who only grabs the banner leaves believing this is Postfix. A cadet who talks to
    it finds 502 for every mail verb and four verbs of its own behind HELP, which is the
    drill: confirm a service by using it, do not read it off the greeting.
    """
    timeout = IDLE_SECONDS

    def handle(self):
        try:
            if not SESSIONS.acquire(blocking=False):
                self.say('421 4.7.0 Error: too many connections')
                return
            try:
                self.converse()
            finally:
                SESSIONS.release()
        except Exception:
            # A cadet killing nc mid-transfer, a scanner sending one byte and leaving, a
            # name that is not a path at all: normal traffic on a range, all of it. The
            # process has to outlive every bit of it, because the runner reads an exited
            # container as a failed instance and that ends the cadet's night.
            pass

    def say(self, text):
        self.wfile.write(text.encode('ascii', 'replace') + b'\r\n')

    def converse(self):
        self.wfile.write(BANNERS[9001])
        while True:
            line = self.rfile.readline(MAX_LINE + 1)
            if not line:
                return
            if not line.endswith(b'\n'):
                self.say('500 5.5.2 Error: line too long')
                return
            verb, _, argument = line.decode('utf-8', 'replace').strip().partition(' ')
            if not self.command(verb.upper(), argument.strip()):
                return

    def command(self, verb, argument):
        """Answer one line. False when the session is over."""
        if verb == 'QUIT':
            self.say('221 2.0.0 Bye')
            return False
        if verb == 'HELP':
            self.say('214-drill-backup-agent 1.4, relay retired, banner never changed')
            self.say('214-STATUS      when the nightly job last ran, and what it runs')
            self.say('214-LIST        names in the backup root')
            self.say('214-FETCH name  send one member of the backup set')
            self.say('214 QUIT')
            return True
        if verb == 'STATUS':
            # The absolute path here is the nudge. A cadet who reads it and tries FETCH on
            # it has found the bug without being told there is one.
            self.say('250-drill-backup-agent 1.4')
            self.say('250-last run Sep 21 17:05 as svc_backup')
            self.say(f'250-backup root {BACKUP_ROOT}')
            self.say('250 script /usr/local/bin/backup.sh')
            return True
        if verb == 'LIST':
            return self.listing()
        if verb == 'FETCH':
            return self.fetch(argument)
        # Postfix's own wording, so an SMTP drill against this port fails the way a cadet
        # expects it to and the surprise is that MAIL FROM fails the same way.
        self.say('502 5.5.2 Error: command not recognized')
        return True

    def listing(self):
        try:
            names = sorted(os.listdir(BACKUP_ROOT))
        except OSError:
            self.say('451 4.3.0 Error: backup root unavailable')
            return True
        for name in names:
            self.say(f'250-{name}')
        self.say(f'250 {len(names)} members')
        return True

    def fetch(self, argument):
        if not argument:
            self.say('501 5.5.4 Syntax: FETCH name')
            return True
        path = member(argument)
        if path is None:
            self.say('550 5.7.0 Error: relative paths are not accepted')
            return True
        try:
            with open(path, 'rb') as handle:
                size = os.fstat(handle.fileno()).st_size
                if size > MAX_FETCH:
                    self.say('552 5.3.4 Error: member too large for this agent')
                    return True
                # Announce, then the bytes as they are with nothing wrapped around them, so
                # a cadet can pipe the session straight into a file. Read in chunks: the
                # size above is a claim, and /proc will happily lie about it.
                self.say(f'354 sending {size} bytes')
                sent = 0
                while sent < MAX_FETCH:
                    chunk = handle.read(min(8192, MAX_FETCH - sent))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    sent += len(chunk)
            self.say('250 2.0.0 Ok')
        except IsADirectoryError:
            self.say('550 5.1.1 Error: that member is a directory')
        except (OSError, ValueError):
            self.say('550 5.1.1 Error: no such member in the backup set')
        return True


def banner(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('0.0.0.0', port))
        listener.listen(8)
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                continue
            with connection:
                try:
                    connection.sendall(BANNERS[port])
                except OSError:
                    pass


def main():
    threading.Thread(target=banner, args=(22,), daemon=True).start()
    socketserver.TCPServer.allow_reuse_address = True
    for port in (80, 8080):
        server = socketserver.ThreadingTCPServer(('0.0.0.0', port), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    # 9001 is threaded because a session now stays open. Sequential accept was fine while
    # the port only spat a banner and hung up; it would mean one idle telnet locks every
    # other cadet out of the only file read on the box.
    agent = socketserver.ThreadingTCPServer(('0.0.0.0', 9001), BackupAgent)
    threading.Thread(target=agent.serve_forever, daemon=True).start()
    threading.Event().wait()


if __name__ == '__main__':
    main()
