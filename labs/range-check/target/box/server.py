"""The range-check box: three ports that answer, and nothing to break.

80    a page that says the box is alive and that two more ports are open
4747  the check-in service: /flag hands back the flag the runner planted for this cadet,
      /desktop is a page that only says its word once a browser has run its script
9009  five sums, two seconds each: too fast to type, easy to script

The flags are files the runner writes after the box starts, so both are read when they are
asked for and never held in memory: a cadet who connects in the first second gets told to
try again, not handed an empty string.
"""
import http.server
import os
import random
import socket
import socketserver
import threading

FLAGS = '/opt/lab/flags'
CHECKIN, GAUNTLET = 4747, 9009
# The word the desktop page shows. Kept as numbers so that reading the page source with
# curl shows arithmetic, and a browser shows the word.
KEY = 23
WORD = [ord(c) ^ KEY for c in 'ironbridge']
SESSIONS = threading.BoundedSemaphore(32)


def planted(name):
    try:
        with open(os.path.join(FLAGS, name)) as handle:
            return handle.read().strip()
    except OSError:
        return ''


LANDING = b"""<!doctype html><title>C3T range check</title>
<h1>C3T range check</h1>
<p>This box is yours. Nobody else on the range can reach it.</p>
<p>It is listening on two more TCP ports, both above 1024. A scan of every port finds them.</p>
"""

DESKTOP = ("""<!doctype html><title>Desktop check</title>
<h1>Desktop check</h1>
<p>The word is: <b id="word">(a browser has not run this page yet)</b></p>
<script>
var k = %d, c = %s;
document.getElementById('word').textContent =
    c.map(function (x) { return String.fromCharCode(x ^ k); }).join('');
</script>
""" % (KEY, WORD)).encode()

CHECKIN_INDEX = b"""C3T check-in service
GET /flag      your flag, yours alone
GET /desktop   open this one in the Firefox on your Kali desktop
"""


class Quiet(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = 'c3t-checkin/1.0', '', 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def answer(self, status, body, kind='text/plain; charset=utf-8'):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)


class Landing(Quiet):
    def do_GET(self):
        if self.path in ('/', '/index.html'):
            self.answer(200, LANDING, 'text/html; charset=utf-8')
        else:
            self.answer(404, b'Nothing here. Try the other ports.\n')


class Checkin(Quiet):
    def do_GET(self):
        if self.path == '/':
            self.answer(200, CHECKIN_INDEX)
        elif self.path == '/flag':
            flag = planted('checkin')
            if flag:
                self.answer(200, (flag + '\n').encode())
            else:
                self.answer(503, b'Your box is still starting. Ask again in a few seconds.\n')
        elif self.path == '/desktop':
            self.answer(200, DESKTOP, 'text/html; charset=utf-8')
        else:
            self.answer(404, b'No such page. GET / lists what there is.\n')


class Threaded(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads, allow_reuse_address = True, True


def sums(connection):
    """Five sums, two seconds each. Wrong or late and the connection is closed."""
    connection.settimeout(2.0)
    reader = connection.makefile('rb')
    connection.sendall(b'Five sums. You have two seconds for each. Answer with the number and a newline.\n')
    for number in range(1, 6):
        left, right = random.randrange(100, 999), random.randrange(100, 999)
        connection.sendall(f'{number}: {left} + {right} = ?\n'.encode())
        try:
            line = reader.readline(64).strip()
        except (socket.timeout, OSError):
            connection.sendall(b'Too slow. This one is for a script, not for fingers.\n')
            return
        if line != str(left + right).encode():
            connection.sendall(b'Wrong. Connect again for five new ones.\n')
            return
    flag = planted('gauntlet')
    connection.sendall((('Correct. ' + flag) if flag else
                        'Correct, but your box is still starting. Run it again.').encode() + b'\n')


def gauntlet(listener):
    while True:
        connection, _ = listener.accept()
        if not SESSIONS.acquire(blocking=False):
            connection.close()
            continue

        def serve(conn=connection):
            try:
                sums(conn)
            except OSError:
                pass
            finally:
                conn.close()
                SESSIONS.release()
        threading.Thread(target=serve, daemon=True).start()


def listening(port):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(('0.0.0.0', port))
    listener.listen(32)
    return listener


if __name__ == '__main__':
    # Every port is bound before anything is served and before the box says it is ready:
    # /tmp/ready is what the image's health check looks for.
    sums_port = listening(GAUNTLET)
    checkin, landing = Threaded(('0.0.0.0', CHECKIN), Checkin), Threaded(('0.0.0.0', 80), Landing)
    threading.Thread(target=gauntlet, args=(sums_port,), daemon=True).start()
    threading.Thread(target=checkin.serve_forever, daemon=True).start()
    open('/tmp/ready', 'w').close()
    landing.serve_forever()
