"""section-capture-box: a box whose traffic is the thing worth looking at.

What a cadet finds, and why each of them is here:
  a broadcast heartbeat on udp/9930    live traffic to practise tcpdump and tshark on
  HTTP Basic credentials inside it     credentials in the clear, and base64 is not secrecy
  a saved capture under /captures/     the same story as a file, for Wireshark
  /logs/ behind those credentials      replaying what was recovered off the wire
  /logs/fetch?name=                    a filename joined to a directory and never checked

The last of those is the weakness, and it is deliberate: the name parameter is pasted onto
the log directory with os.path.join and opened. A cadet who has met directory traversal
here will recognise it in every log viewer, template loader and download endpoint they are
ever asked to look at. It is behind the credential on purpose, so the packet work has to
happen first.

The box reaches nothing off the container. It binds, it answers, and it shouts on its own
broadcast domain, which the runner has already limited to the cadet's own /24.
"""
import fcntl
import html
import http.server
import os
import socket
import socketserver
import stat
import struct
import threading
import time
import urllib.parse

import chatter

LOG_DIR = '/var/log/collector'
CAPTURE_DIR = '/opt/drill/captures'
CAPTURE_NAME = 'collector-1022.pcap'
AUTHORIZATION = 'Basic ' + chatter.CREDENTIAL
REALM = 'collector'
# A log fetch on the real thing is capped too, and here it also keeps a cadet who points
# the traversal at /proc or a multi-megabyte file from spending the container's 256m.
READ_LIMIT = 256 * 1024
SIOCGIFBRDADDR = 0x8919

INDEX = """<!doctype html><html><head><title>collector-02</title></head><body>
<h1>collector-02</h1>
<p>Site backup collector. Queue 0, spool 0k, last run complete.</p>
<table>
<tr><td>agent</td><td>2.6</td></tr>
<tr><td>peer discovery</td><td>enabled, udp/9930, interval 1s</td></tr>
<tr><td>spool</td><td>/var/log/collector</td></tr>
</table>
<ul>
<li><a href="/captures/">saved captures</a></li>
<li><a href="/logs/">collector logs</a> - service account only</li>
</ul>
</body></html>"""


class Collector(http.server.BaseHTTPRequestHandler):
    server_version = 'collectord/2.6'
    sys_version = ''
    # A connection that opens and then says nothing holds a thread for as long as it likes,
    # and the container is capped at 256 processes. Half-open sockets are ordinary during a
    # scan, so the box drops a silent one rather than letting scans accumulate until it has
    # no threads left to answer the cadet who is actually working.
    timeout = 30

    def reply(self, code, body, kind='text/html', extra=()):
        payload = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('X-Collector-Node', chatter.NODE)
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(payload)

    def authorized(self):
        if self.headers.get('Authorization') == AUTHORIZATION:
            return True
        self.reply(401, '<p>collector service account required</p>',
                   extra=[('WWW-Authenticate', f'Basic realm="{REALM}"')])
        return False

    def capture_bytes(self):
        with open(os.path.join(CAPTURE_DIR, CAPTURE_NAME), 'rb') as handle:
            return handle.read()

    def logs_index(self):
        rows = []
        for name in sorted(os.listdir(LOG_DIR)):
            quoted = urllib.parse.quote(name)
            size = os.path.getsize(os.path.join(LOG_DIR, name))
            rows.append(f'<li><a href="/logs/fetch?name={quoted}">{html.escape(name)}</a>'
                        f' - {size} bytes</li>')
        return ('<!doctype html><html><head><title>collector logs</title></head><body>'
                f'<h1>collector logs</h1><p>spool {html.escape(LOG_DIR)}</p>'
                '<ul>' + ''.join(rows) + '</ul></body></html>')

    def fetch(self, query):
        name = query.get('name', [''])[0]
        if not name:
            return self.reply(400, '<p>name is required</p>')
        # The weakness. The name is joined to the spool directory and opened, which means
        # a name containing ../ leaves the spool and an absolute name ignores it entirely.
        path = os.path.join(LOG_DIR, name)
        try:
            details = os.stat(path)
        except OSError:
            return self.reply(404, '<p>no such log</p>')
        if not stat.S_ISREG(details.st_mode):
            # Directories and device nodes are not logs, and opening a fifo would park a
            # thread here until the container died. Regular files only, traversal included.
            return self.reply(404, '<p>no such log</p>')
        try:
            with open(path, 'rb') as handle:
                body = handle.read(READ_LIMIT)
        except OSError:
            return self.reply(403, '<p>cannot read that log</p>')
        return self.reply(200, body, 'text/plain')

    def route(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path == '/':
            return self.reply(200, INDEX)
        if parsed.path == '/captures/':
            return self.reply(200, '<!doctype html><html><head><title>captures</title></head>'
                                   '<body><h1>saved captures</h1><ul>'
                                   f'<li><a href="/captures/{CAPTURE_NAME}">{CAPTURE_NAME}</a>'
                                   ' - segment capture, 22 OCT</li></ul></body></html>')
        if parsed.path == f'/captures/{CAPTURE_NAME}':
            return self.reply(200, self.capture_bytes(), 'application/vnd.tcpdump.pcap',
                              extra=[('Content-Disposition',
                                      f'attachment; filename="{CAPTURE_NAME}"')])
        if parsed.path == '/logs/':
            return self.reply(200, self.logs_index()) if self.authorized() else None
        if parsed.path == '/logs/fetch':
            return self.fetch(query) if self.authorized() else None
        if parsed.path == '/robots.txt':
            return self.reply(200, 'User-agent: *\nDisallow: /logs/\n', 'text/plain')
        return self.reply(404, '<p>not found</p>')

    def do_GET(self):
        try:
            self.route()
        except Exception:
            # A handler that raises must not take the listener down with it. The runner
            # reads an exited container as a failed instance and the cadet's night ends.
            try:
                self.reply(500, '<p>collector error</p>')
            except Exception:
                pass

    def do_HEAD(self):
        # Without this every `curl -I` at the box answers 501, which teaches a cadet
        # something true about BaseHTTPRequestHandler and nothing about HTTP.
        self.do_GET()

    def log_message(self, *args):
        pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, *args):
        # Garbage on the socket is the exercise, not an incident. Printing a traceback per
        # malformed request buries anything the operator would actually want in the log.
        pass


def broadcast_address(sock):
    """The segment's broadcast address, asked of the kernel rather than assumed.

    255.255.255.255 needs a route to leave the interface and the runner gives a target no
    route off its own /24, so the directed broadcast of the container's interface is the
    address that actually reaches the cadet's workspace.
    """
    for name in ('eth0', 'eth1', 'ens3'):
        try:
            answer = fcntl.ioctl(sock.fileno(), SIOCGIFBRDADDR, struct.pack('256s', name.encode()))
            return socket.inet_ntoa(answer[20:24])
        except OSError:
            continue
    return '255.255.255.255'


def announce(sock, address):
    """The heartbeat. One datagram a second, so a cadet who runs tcpdump for ten seconds
    has seen every message form twice and has no excuse for missing the one that matters.
    """
    seq = 1
    while True:
        try:
            sock.sendto(chatter.datagram(seq), (address, chatter.PORT))
        except OSError:
            pass
        seq += 1
        time.sleep(1.0)


def respond(sock):
    """Answer datagrams sent to the port, so `nmap -sU -p 9930` reports open rather than
    open|filtered and a cadet can confirm on their own what the sniff told them.

    The kernel loops a broadcast back to local sockets, so our own heartbeats arrive here
    too. Replying to anything that already speaks BKP/1 would be the box talking to itself
    until the pids limit stopped it.
    """
    status = b'BKP/1 STAT node=' + chatter.NODE.encode() + b' queue=0 ready\n'
    while True:
        try:
            data, sender = sock.recvfrom(4096)
        except OSError:
            continue
        if data.startswith(b'BKP/1 '):
            continue
        try:
            sock.sendto(status, sender)
        except OSError:
            pass


def forever(work, *arguments):
    """Keep a worker alive whatever it hits. Nothing this box does is worth exiting over."""
    while True:
        try:
            work(*arguments)
        except Exception:
            time.sleep(1.0)


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(('0.0.0.0', chatter.PORT))
    address = broadcast_address(sock)
    for work, arguments in ((announce, (sock, address)), (respond, (sock,)),
                            (lambda: Server(('0.0.0.0', 80), Collector).serve_forever(), ())):
        threading.Thread(target=forever, args=(work,) + arguments, daemon=True).start()
    threading.Event().wait()


if __name__ == '__main__':
    main()
