"""The Cryptography I box: one web service that hands a cadet their own flags, never in the clear.

80    GET /                what is here
      GET /layers          a flag under four encodings, one inside the next, none of them named
      GET /xor/single      a flag XORed with one byte, as hex
      GET /xor/repeating   a flag XORed with a six-byte key used over and over, as hex

There is nothing to break into. The three flags are files the runner writes after the box
starts, different for every cadet, so each is read when it is asked for and never held in
memory: a cadet who asks in the first second is told to ask again, not handed an empty
string that decodes to nothing.

What is the same for everybody is the method, which is the lesson: the order of the four
encodings, and the repeating key. What differs is the flag, and with it the single byte,
which is taken from the flag so that a cadet gets the same ciphertext every time they ask
and never the same one as the cadet beside them.
"""
import base64
import codecs
import hashlib
import http.server
import os
import socketserver
import threading

FLAGS = '/opt/lab/flags'
# Six bytes, so that the nine bytes every flag starts with - flag{c3t_ - give the whole key
# away and then begin it again. That repeat is how a cadet learns how long the key is.
REPEATING_KEY = b'quartz'
# Never 0x00, which would hand the flag over untouched, and never 0x20, which only swaps
# upper and lower case and leaves it readable.
SINGLE_KEYS = [byte for byte in range(1, 256) if byte != 0x20]
SESSIONS = threading.BoundedSemaphore(32)

INDEX = b"""C3T cipher desk. Everything this box hands out was made for you alone.

  GET /layers          a flag, wrapped in four encodings, one inside the next. No key.
  GET /xor/single      a flag, XORed with one byte. You are not told which. Hex.
  GET /xor/repeating   a flag, XORed with a short key used over and over. Hex.

Three pages, three different flags. Every flag on the range begins flag{c3t_ and ends }.
"""
STARTING = b'Your box is still starting. Ask again in a few seconds.\n'


def planted(name):
    try:
        with open(os.path.join(FLAGS, name)) as handle:
            return handle.read().strip()
    except OSError:
        return ''


def layers(flag):
    """ROT13, then base64, then hex, then base32. Each layer has its textbook shape."""
    rotated = codecs.encode(flag, 'rot13').encode()
    return base64.b32encode(base64.b64encode(rotated).hex().encode())


def single(flag):
    digest = hashlib.sha256(b'single-byte key for ' + flag.encode()).digest()
    key = SINGLE_KEYS[int.from_bytes(digest[:4], 'big') % len(SINGLE_KEYS)]
    return bytes(byte ^ key for byte in flag.encode()).hex().encode()


def repeating(flag):
    return bytes(byte ^ REPEATING_KEY[index % len(REPEATING_KEY)]
                 for index, byte in enumerate(flag.encode())).hex().encode()


PAGES = {'/layers': ('layers', layers), '/xor/single': ('single', single),
         '/xor/repeating': ('repeating', repeating)}


class Desk(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = 'c3t-cipherdesk/1.0', '', 'HTTP/1.1'
    timeout = 10                                       # an idle connection is closed, not kept

    def log_message(self, *args):
        pass

    def answer(self, status, body):
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path in ('/', '/index.html'):
            self.answer(200, INDEX)
        elif path in PAGES:
            name, wrap = PAGES[path]
            flag = planted(name)
            if flag:
                self.answer(200, wrap(flag) + b'\n')
            else:
                self.answer(503, STARTING)
        else:
            self.answer(404, b'No such page. GET / lists what there is.\n')

    do_HEAD = do_GET


class Threaded(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads, allow_reuse_address, request_queue_size = True, True, 64

    def process_request(self, request, client_address):
        # A scan opens connections faster than it reads them. Past thirty-two at once the
        # rest are closed rather than queued behind threads that are waiting on a timeout.
        if not SESSIONS.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            SESSIONS.release()


if __name__ == '__main__':
    # The port is bound before the box says it is ready: /tmp/ready is what the image's
    # health check looks for.
    desk = Threaded(('0.0.0.0', 80), Desk)
    open('/tmp/ready', 'w').close()
    desk.serve_forever()
