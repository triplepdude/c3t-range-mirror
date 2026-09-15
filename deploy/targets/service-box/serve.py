"""section-service-box: four listeners, none of them HTTP, on ports that lie about them.

A cadet who runs a default scan against this box gets a service table that is wrong, because
every port here is a convention somebody else's software chose and this box did not keep. The
only way to find out what is behind one is to talk to it.

What is listening and what each one is for:
  tcp/67    drillctl, a line protocol where a scanner's table says DHCP. Its verbs come from
            its own HELP and from the way it complains, so reading error messages is the
            whole technique. One of those verbs turns a name into a path.
  tcp/79    a directory service that sends nothing at all until it is asked something, and
            answers a name it knows differently from a name it does not.
  tcp/5140  a log intake that reads lines and never answers one. The only way to see that it
            worked is to read the spool back through tcp/67.
  udp/69    a status datagram. No TCP tool sees this at all, so it is the part of the box a
            cadet reaches only with `nmap -sU` or `nc -u`, and it is the only place the rest
            of the box is described in one piece.

Nothing here reaches off the container: it binds, it answers, and the runner has already put
it on the cadet's own /24 with no route anywhere else.
"""
import os
import socket
import socketserver
import stat
import sys
import threading
import time

NODE = 'drill-svc-01'
SPOOL = '/var/log/drill'
ROSTER = '/etc/drill/roster.txt'
INTAKE = SPOOL + '/intake.log'
PASSWD = '/etc/passwd'

# A flag is a few bytes and the files worth reading here are a few kilobytes. The cap is what
# stops one LOG of a large file from spending the container's whole 256m.
MAX_READ = 1 << 16
# A line protocol that buffers whatever it is sent is one a cadet exhausts by accident on the
# first `cat /dev/urandom | nc`. Nothing on this box reads past this in one line.
MAX_LINE = 4096
# Threads are the scarce thing here: the runner caps the container at 256 pids and three TCP
# listeners share them. Past this a listener refuses politely instead of failing to start a
# thread, which would take the whole drill down.
MAX_CLIENTS = 24
# The intake writes to disk. Bounded so a cadet holding down a key fills a known number of
# bytes and then starts again, rather than filling the range host's filesystem.
MAX_INTAKE = 1 << 16

START = time.monotonic()
# Who the control service says is on duty. The point of the list is that it is short and the
# roster in /etc/drill is not: the difference is what the directory service is for.
ON_DUTY = (('jhicks', 'console'), ('svc_backup', 'cron'))


def uptime():
    seconds = int(time.monotonic() - START)
    return '%d:%02d:%02d' % (seconds // 3600, seconds // 60 % 60, seconds % 60)


def account(name):
    """The passwd record for one name, or None if there is no such account.

    Read from /etc/passwd rather than a table in this file so that the accounts the directory
    service admits to are the accounts the box actually has. A cadet who compares its answers
    against the duty roster is comparing two real things.
    """
    try:
        with open(PASSWD, 'r', errors='replace') as handle:
            for line in handle:
                fields = line.rstrip('\n').split(':')
                if len(fields) >= 7 and fields[0] == name:
                    return fields
    except OSError:
        return None
    return None


class Listener(socketserver.ThreadingTCPServer):
    """One TCP listener. Threaded, and deaf to anything one client can do to it.

    daemon_threads so a wedged client cannot keep the process alive past a shutdown, and
    handle_error silent because socketserver's default prints a traceback per bad client and
    a cadet fuzzing a port would bury everything else in `docker logs`. The listener stays up
    either way: that is socketserver's own guarantee and the reason these are built on it.
    """
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 16

    def handle_error(self, request, client_address):
        pass


class Session(socketserver.StreamRequestHandler):
    """What every listener here shares: a timeout, a client cap, and no way to raise out.

    Each subclass keeps its own semaphore, so one service being hammered does not starve the
    other two. A client that arrives when the cap is reached is told so and dropped, because
    a refused connection a cadet can read is better than a thread that never starts.
    """
    timeout = 120
    busy = b''

    def handle(self):
        if not self.clients.acquire(blocking=False):
            self.write(self.busy)
            return
        try:
            self.session()
        except OSError:
            pass
        finally:
            self.clients.release()

    def write(self, payload):
        try:
            if payload:
                self.wfile.write(payload)
        except OSError:
            pass

    def readline(self):
        """One line, b'' at end of input, None for a line longer than this box will read.

        readline(MAX_LINE + 1) is what keeps an oversized line from being buffered: it stops
        at the cap, and a chunk that came back over the cap is the signal that the client is
        sending more than a line protocol should be asked to hold. The three answers are kept
        apart because a client that hung up and a client that is flooding deserve different
        replies, and one of them deserves no reply at all.
        """
        line = self.rfile.readline(MAX_LINE + 1)
        return None if len(line) > MAX_LINE else line


class Control(Session):
    """tcp/67. A control channel where every scanner's table says DHCP.

    Port 67 is UDP bootps by convention and this is a TCP line protocol, so a cadet who trusts
    `nmap`'s service column is wrong before they start. Everything they need after that is in
    the replies: HELP names the verbs, an unknown verb says it is unknown, and a verb given
    nothing says what the argument should have been. A cadet who reads error messages gets
    through this box; a cadet who only reads a scan report does not.
    """
    clients = threading.Semaphore(MAX_CLIENTS)
    busy = b'421 too many clients on this node\r\n'
    verbs = ('HELP', 'STAT', 'WHO', 'LOGS', 'LOG', 'QUIT')

    def send(self, text):
        self.write(text.encode('utf-8', 'replace') + b'\r\n')

    def send_many(self, code, lines):
        # SMTP's convention, because it is the one a cadet meets again: a dash after the code
        # on every line but the last, so a client knows where the reply ends.
        for line in lines[:-1]:
            self.send('%s-%s' % (code, line))
        self.send('%s %s' % (code, lines[-1]))

    def session(self):
        self.send('220 drillctl 2.1 (%s) ready' % NODE)
        while True:
            line = self.readline()
            if line is None:
                self.send('500 line too long')
                return
            if not line:
                return
            words = line.decode('utf-8', 'replace').strip().split(None, 1)
            if not words:
                continue
            verb = words[0].upper()
            argument = words[1].strip() if len(words) > 1 else ''
            if verb == 'QUIT':
                self.send('221 bye')
                return
            if verb not in self.verbs:
                self.send("500 unknown verb '%s'; HELP lists what this service answers"
                          % verb[:32])
                continue
            getattr(self, 'verb_' + verb.lower())(argument)

    def verb_help(self, argument):
        self.send_many('214', ['verbs: ' + ' '.join(self.verbs),
                               'LOG takes the name of one log; every other verb takes none',
                               'this node relays for the section networks only'])

    def verb_stat(self, argument):
        try:
            spool = len(os.listdir(SPOOL))
        except OSError:
            spool = 0
        self.send_many('211', ['node ' + NODE,
                               'uptime ' + uptime(),
                               'spool %d files' % spool,
                               'relay state nominal'])

    def verb_who(self, argument):
        self.send_many('250', ['%-11s %s' % pair for pair in ON_DUTY]
                       + ['records are on the directory service'])

    def verb_logs(self, argument):
        try:
            names = sorted(name for name in os.listdir(SPOOL) if not name.startswith('.'))
        except OSError:
            names = []
        if not names:
            self.send('250 spool is empty')
            return
        self.send_many('250', names)

    def verb_log(self, name):
        """The one weakness on this box: the name of a log is the path that gets read.

        LOG joins its argument onto the spool directory and opens the result. Nothing resolves
        the name and nothing checks where it lands, so an argument that walks up out of
        /var/log/drill is answered with whatever is there instead. This is the shape a cadet
        meets again in log viewers, download links, report parameters and template names, and
        the refusal names the directory it tried, which is how the argument gives itself away
        as a path in the first place.

        The service runs as root because the container does, so the read is as wide as the
        filesystem. That is also the reason every flag place the catalogue advertises for this
        box can actually be retrieved: this verb is the only route from the cadet's network to
        a file here, and a flag place it does not reach would be a drill with no answer.
        """
        if not name:
            self.send('501 LOG needs a name; LOGS lists the spool')
            return
        path = SPOOL + '/' + name
        try:
            # A directory answers nothing useful, and a fifo or a device would hold this
            # thread until the drill ends, so only regular files are read.
            if not stat.S_ISREG(os.stat(path).st_mode):
                raise OSError('not a regular file')
            with open(path, 'rb') as handle:
                body = handle.read(MAX_READ)
        except (OSError, ValueError):
            self.send("550 no log '%s' in %s" % (name[:120], SPOOL))
            return
        self.send('250-%s %d bytes' % (path, len(body)))
        self.write(body if body.endswith(b'\n') or not body else body + b'\n')
        self.send('250 end of %s' % name[:120])


class Directory(Session):
    """tcp/79. Silent until it is asked something, and honest about what it does not have.

    A cadet who connects and waits learns only that the port is open. The service says nothing
    until a name arrives, which is the first thing worth knowing about a raw listener: some of
    them speak first and some of them do not, and a scanner cannot tell you which.

    Then it enumerates. A name with an account gets a record; a name without one gets a
    refusal that quotes the name back. That difference is the whole of account enumeration,
    and it is the same difference a login form, an SMTP VRFY and a password reset page give
    away when nobody thought about it. The duty roster on this box lists more people than it
    has accounts for, so the two lists together are the exercise.
    """
    timeout = 30
    clients = threading.Semaphore(MAX_CLIENTS)
    busy = b'finger: too many connections, try again\r\n'

    def send(self, text):
        self.write(text.encode('utf-8', 'replace').replace(b'\n', b'\r\n'))

    def session(self):
        line = self.readline()
        if line is None:
            self.send('finger: query too long\n')
            return
        # End of input is an empty query, which is what `finger @host` sends and what the
        # on-duty list is the answer to.
        name = line.decode('utf-8', 'replace').strip()
        if not name:
            self.on_duty()
            return
        fields = account(name)
        if fields is None:
            self.send("finger: no such user '%s'.\n" % name[:64])
            return
        gecos = (fields[4].split(',') + ['', ''])[:2]
        self.send('Login: %-20s Name: %s\n' % (fields[0], gecos[0] or fields[0]))
        self.send('Directory: %-16s Shell: %s\n' % (fields[5], fields[6]))
        self.send('Office: %s\n' % (gecos[1] or 'not recorded'))
        self.send('No mail.\nNo Plan.\n')

    def on_duty(self):
        # An empty query is a real finger query and it answers with who is on, not with every
        # account. A cadet who wants the rest has to ask for names one at a time.
        self.send('Login       Tty       Idle  When\n')
        for name, where in ON_DUTY:
            self.send('%-11s %-9s    -  Mon 17:02\n' % (name, where))


class Intake(Session):
    """tcp/5140. A syslog-style intake that reads lines and never answers one.

    A listener that accepts a connection, takes input and stays quiet is an ordinary thing on
    a real network, and it is the case a cadet handles worst: there is no banner to grab and
    no reply to read, so the only way to prove it did anything is to find the side effect
    somewhere else. Everything sent here lands in the spool that tcp/67 reads back by name,
    so LOGS and LOG are how a cadet confirms this port is not a dead socket.

    The write goes to one fixed path with one fixed size cap. The name never comes from the
    network, because a second place where input becomes a path would be a second weakness and
    this box teaches one.
    """
    timeout = 30
    clients = threading.Semaphore(MAX_CLIENTS)
    lock = threading.Lock()

    def session(self):
        while True:
            line = self.readline()
            if not line:
                return
            self.record(line)

    def record(self, raw):
        text = ''.join(c for c in raw.decode('utf-8', 'replace') if ' ' <= c <= '~')[:200]
        if not text:
            return
        with Intake.lock:
            try:
                mode = 'a'
                if os.path.getsize(INTAKE) > MAX_INTAKE:
                    mode = 'w'
                with open(INTAKE, mode) as handle:
                    handle.write('%s %s intake: %s\n'
                                 % (time.strftime('%b %d %H:%M:%S'), NODE, text))
            except OSError:
                pass


def status():
    """What udp/69 answers with: the one description of this box that exists in one piece.

    Everything here can be worked out from the TCP side with enough patience, except that a
    cadet has to know to be patient. Putting the map on UDP is what makes `nmap -sU` and
    `nc -u` part of the drill rather than an optional flourish, and it names the roster file,
    which is the thing worth reading once tcp/67 has given up a file read.
    """
    return '\n'.join(['node ' + NODE,
                      'role log relay for the section networks',
                      'control tcp/67',
                      'directory tcp/79',
                      'intake tcp/5140',
                      'spool ' + SPOOL,
                      'roster ' + ROSTER,
                      'uptime ' + uptime()]) + '\n'


def status_service(port):
    """udp/69 by hand, because one datagram needs no thread and no connection state.

    It answers anything, including the empty datagram a plain `nmap -sU` sends, because a UDP
    port that answers nothing is indistinguishable from a UDP port that is not there and the
    lesson would be lost.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('0.0.0.0', port))
    while True:
        try:
            _, address = sock.recvfrom(2048)
            sock.sendto(status().encode('utf-8', 'replace')[:1400], address)
        except OSError:
            # Linux reports a previous datagram's ICMP error on the next call here. Sleeping
            # rather than spinning keeps that from eating the container's half a CPU.
            time.sleep(0.05)


def main():
    threading.Thread(target=status_service, args=(69,), daemon=True).start()
    for port, handler in ((67, Control), (79, Directory), (5140, Intake)):
        try:
            listener = Listener(('0.0.0.0', port), handler)
        except OSError as problem:
            # One port that will not bind is three services a cadet can still use. Say which
            # one failed, in one line, and keep the rest of the box serving.
            print('%s: could not bind %d: %s' % (NODE, port, problem), file=sys.stderr)
            continue
        threading.Thread(target=listener.serve_forever, daemon=True).start()
    threading.Event().wait()


if __name__ == '__main__':
    main()
