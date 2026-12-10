"""The Cryptography II box: a message vault that uses AES and RSA, and uses each of them wrongly.

80   GET  /                     what is here, as text
     GET  /rsa/small            a flag under e = 3 with no padding: the cube root is the flag
     GET  /rsa/close            a flag under a modulus whose primes are neighbours: Fermat
     GET  /rsa/fleet            six moduli, two of which share a prime: gcd
     GET  /rsa/common           one flag under one modulus and two exponents: Bezout
     GET  /ctr/messages         two messages under one key and one nonce, one of them known
     POST /cbc/token            a token, user=<name>;role=guest, in CBC with nothing to authenticate it
     POST /cbc/admin            the flag for a token that says role=admin: a bit flip
     POST /ecb/encrypt          ECB of note= + your bytes + a flag: one byte at a time
     GET  /padding/message      a flag in CBC
     POST /padding/check        whether a ciphertext decrypts to good padding: the oracle

Nothing here breaks AES or RSA. Every page is a way one of them was used, and each way is
the mistake one task is about. There is no other weakness in the box and it keeps nothing a
cadet sends.

WHAT IS THE SAME FOR EVERYBODY AND WHAT IS NOT. The eight flags are files the runner writes
after the box starts, different for every cadet, so each is read when it is asked for and
never held: a cadet who asks in the first second is told to ask again. The RSA moduli are
the same on every box, because one task's answer is a number taken from one of them; they
come from rsa_public.json, which build.py makes, and the box holds public keys only. It
never needs a private one, since all it does with RSA is encrypt. The AES keys, the nonce
and the oracle's iv are made when this process starts and are in nobody's file: a box that
is reset has new ones, and ciphertext saved from the old box means nothing to the new.

One AES key for each page. With one key for all of them, the padding oracle would decrypt
the token, the token page would be an oracle for the flag in CBC, and four tasks would be
one.
"""
import http.server
import json
import os
import re
import socketserver
import threading
import urllib.parse

import aes

FLAGS = '/opt/lab/flags'
HERE = os.path.dirname(os.path.abspath(__file__))
MAX_BODY = 40000                                       # an ECB request of 8192 bytes, as hex in JSON
MAX_INPUT = 8192
SESSIONS = threading.BoundedSemaphore(32)
NAME = re.compile(r'[A-Za-z0-9_.-]{1,32}')
HOST = re.compile(r'[A-Za-z0-9.-]{1,64}(:[0-9]{1,5})?')
STARTING = 'Your box is still starting. Ask again in a few seconds.'

with open(os.path.join(HERE, 'rsa_public.json')) as handle:
    RSA = json.load(handle)

KEYS = {page: aes.AES128(os.urandom(16)) for page in ('ctr', 'token', 'ecb', 'padding')}
CTR_NONCE = os.urandom(8)                              # the mistake: made once, used for every message
PADDING_IV = os.urandom(16)                            # fixed so that the message is the same each time it is asked for
# What the ECB page puts in front of whatever it is sent.
ECB_PREFIX = b'note='
# The message everybody could read anyway. It is longer than a flag, so the keystream it
# gives away covers all of the message that nobody was meant to read.
CTR_KNOWN = 'Morning report: nothing to report. Gates shut, lamps lit.'

INDEX = """C3T message vault. It uses AES and RSA, and it uses each of them wrongly.

Everything is JSON. A big number is a decimal string, bytes are hex, and
what you send goes in the body:

  curl -s http://{box}/rsa/small
  curl -s http://{box}/cbc/token -d '{{"name": "mallory"}}'

RSA, with no padding: c = m^e mod n, where m is a flag turned into one big number

  GET  /rsa/small         a flag encrypted with e = 3
  GET  /rsa/close         a flag under a modulus whose two primes are neighbours
  GET  /rsa/fleet         six gateways' public keys, and a flag sent to one of them
  GET  /rsa/common        one flag encrypted twice: the same n, two different e

AES-128, with a key for each page that was made when this box started

  GET  /ctr/messages      two messages in CTR mode. You are told what one of them says
  POST /cbc/token         {{"name": "mallory"}}
                          a login token: user=mallory;role=guest in CBC
  POST /cbc/admin         {{"token": "<hex>"}}
                          a flag, for a token that says role=admin
  POST /ecb/encrypt       {{"input": "<hex>"}}
                          ECB of  note= + your bytes + a flag
  GET  /padding/message   a flag in CBC: an iv and two blocks
  POST /padding/check     {{"iv": "<hex>", "ciphertext": "<hex>"}}
                          whether that decrypts to valid padding, and nothing else

Eight pages hold eight different flags. Every flag begins flag{{c3t_ and ends }}.
"""


class Refused(Exception):
    """A request this box will not serve. Carries the status and the sentence to send back."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def planted(name):
    try:
        with open(os.path.join(FLAGS, name)) as handle:
            return handle.read().strip()
    except OSError:
        return ''


def number(flag):
    """A flag as RSA sees it: its bytes read as one big-endian integer."""
    return int.from_bytes(flag.encode(), 'big')


def hexed(sent, field, usage, least=0, most=MAX_INPUT):
    """One field of the request as bytes, or Refused with how the page is used."""
    value = sent.get(field, '' if least == 0 else None)
    if not isinstance(value, str):
        raise Refused(400, f'Send {field} as a string of hex digits. {usage}')
    try:
        data = bytes.fromhex(value)
    except ValueError:
        raise Refused(400, f'{field} is not hex: two digits for every byte, 0-9 and a-f. {usage}') from None
    if not least <= len(data) <= most:
        wanted = f'exactly {least}' if least == most else f'{least} to {most}'
        raise Refused(400, f'{field} is {len(data)} bytes long, and this page takes {wanted}. {usage}')
    return data


# RSA. The box has the public halves only, and m is the flag.

def small_e(sent, flag, box):
    key = RSA['small_e']
    n, e, m = int(key['n']), key['e'], number(flag)
    if m ** e >= n:
        # Never true for a flag the range plants: 26 bytes cubed is about 620 bits and n
        # is 1024.
        raise Refused(500, 'This flag is too long for a cube root to recover. Tell your lead.')
    return {'n': key['n'], 'e': e, 'c': str(pow(m, e, n))}


def close_primes(sent, flag, box):
    key = RSA['close_primes']
    return {'n': key['n'], 'e': key['e'], 'c': str(pow(number(flag), key['e'], int(key['n'])))}


def fleet(sent, flag, box):
    keys = RSA['fleet']['keys']
    to = next(key for key in keys if key['name'] == RSA['fleet']['to'])
    return {'keys': keys, 'message': {'to': to['name'], 'c': str(pow(number(flag), to['e'], int(to['n'])))}}


def common_modulus(sent, flag, box):
    key = RSA['common_modulus']
    n, m = int(key['n']), number(flag)
    return {'n': key['n'], 'e1': key['e1'], 'c1': str(pow(m, key['e1'], n)),
            'e2': key['e2'], 'c2': str(pow(m, key['e2'], n))}


# AES.

def ctr_messages(sent, flag, box):
    nonce = CTR_NONCE.hex()
    return {'cipher': 'AES-128-CTR', 'messages': [
        {'sent': '0600', 'nonce': nonce, 'ciphertext': KEYS['ctr'].ctr(CTR_NONCE, CTR_KNOWN.encode()).hex(),
         'plaintext': CTR_KNOWN},
        {'sent': '0605', 'nonce': nonce, 'ciphertext': KEYS['ctr'].ctr(CTR_NONCE, flag.encode()).hex()}]}


def cbc_token(sent, flag, box):
    usage = f"""Like this: curl -s http://{box}/cbc/token -d '{{"name": "mallory"}}'"""
    name = sent.get('name')
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise Refused(400, 'Send a name of 1 to 32 letters, digits, dots, dashes or underscores. ' + usage)
    says = f'user={name};role=guest'
    iv = os.urandom(16)
    return {'token': (iv + KEYS['token'].cbc_encrypt(iv, aes.pad(says.encode()))).hex(), 'encrypts': says,
            'layout': 'a 16-byte iv, then AES-128-CBC of what it encrypts, padded with PKCS#7'}


def cbc_admin(sent, flag, box):
    usage = f"""Like this: curl -s http://{box}/cbc/admin -d '{{"token": "<hex>"}}'"""
    token = hexed(sent, 'token', usage, least=32, most=256)
    if len(token) % 16:
        raise Refused(400, f'A token is an iv and whole 16-byte blocks. This is {len(token)} bytes. ' + usage)
    try:
        plain = aes.unpad(KEYS['token'].cbc_decrypt(token[:16], token[16:]))
    except ValueError:
        raise Refused(400, 'That token does not decrypt: its padding is wrong. Change bytes of an iv or '
                           'a block and leave the length alone.') from None
    # Read the way a careless service reads it: split on ; and =, take what parses, ignore
    # what does not. A block of noise in the middle of a token is ignored with the rest.
    said = {}
    for part in plain.split(b';'):
        key, equals, value = part.partition(b'=')
        if equals:
            said[key] = value
    decrypted = plain.decode('latin-1')
    if said.get(b'role') != b'admin':
        return 403, {'error': 'Admins only.', 'role': said.get(b'role', b'').decode('latin-1'),
                     'decrypted': decrypted}
    return {'role': 'admin', 'flag': flag, 'decrypted': decrypted}


def ecb_encrypt(sent, flag, box):
    usage = f"""Like this: curl -s http://{box}/ecb/encrypt -d '{{"input": "41414141"}}'"""
    data = hexed(sent, 'input', usage)
    return {'ciphertext': KEYS['ecb'].ecb_encrypt(aes.pad(ECB_PREFIX + data + flag.encode())).hex()}


def padding_message(sent, flag, box):
    return {'cipher': 'AES-128-CBC, PKCS#7 padding', 'iv': PADDING_IV.hex(),
            'ciphertext': KEYS['padding'].cbc_encrypt(PADDING_IV, aes.pad(flag.encode())).hex()}


def padding_check(sent, flag, box):
    usage = f"""Like this: curl -s http://{box}/padding/check -d '{{"iv": "<32 hex digits>", "ciphertext": "<hex>"}}'"""
    iv = hexed(sent, 'iv', usage, least=16, most=16)
    data = hexed(sent, 'ciphertext', usage, least=16, most=1024)
    if len(data) % 16:
        raise Refused(400, f'The ciphertext is whole 16-byte blocks. This is {len(data)} bytes. ' + usage)
    try:
        aes.unpad(KEYS['padding'].cbc_decrypt(iv, data))
    except ValueError:
        return {'padding': 'bad'}
    return {'padding': 'ok'}


# path: (the flag the page is built around, or None; what answers)
PAGES = {
    '/rsa/small': ('small', small_e),
    '/rsa/close': ('close', close_primes),
    '/rsa/fleet': ('fleet', fleet),
    '/rsa/common': ('common', common_modulus),
    '/ctr/messages': ('ctr', ctr_messages),
    '/cbc/token': (None, cbc_token),
    '/cbc/admin': ('token', cbc_admin),
    '/ecb/encrypt': ('ecb', ecb_encrypt),
    '/padding/message': ('padding', padding_message),
    '/padding/check': (None, padding_check),
}


class Desk(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = 'c3t-vault/1.0', '', 'HTTP/1.1'
    timeout = 10                                       # an idle connection is closed, not kept
    # An answer goes out as two writes, headers then body. On a connection that is kept
    # open, the kernel holds the second back until the first is acknowledged, and the other
    # end waits 40 ms before acknowledging: every answer took 44 ms, and a padding oracle
    # attack of four thousand questions took three minutes instead of five seconds.
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def answer(self, status, body, kind='application/json'):
        if not isinstance(body, bytes):
            body = (json.dumps(body, indent=1) + '\n').encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        if self.close_connection:
            self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def sent(self, query):
        """What the request carries: its query string, then a JSON object or a form in its body.

        The body is always read, whatever the page, so that the next request on the same
        connection starts where a request starts. A script that keeps one connection open
        makes thousands of requests, and that is what the last two tasks need.
        """
        found = {key: values[-1] for key, values in urllib.parse.parse_qs(query).items()}
        if self.headers.get('Transfer-Encoding'):
            self.close_connection = True
            raise Refused(411, 'Send the body with a Content-Length, not in chunks.')
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self.close_connection = True
            raise Refused(413, f'A request body here is at most {MAX_BODY} bytes.')
        body = self.rfile.read(length).strip() if length else b''
        if not body:
            return found
        if body[:1] in (b'{', b'[', b'"'):
            try:
                given = json.loads(body)
            except (ValueError, RecursionError):
                given = None
            if not isinstance(given, dict):
                raise Refused(400, 'The body is not a JSON object. One looks like {"name": "mallory"}, '
                                   'with double quotes, and curl wants single quotes around the whole of it.')
        else:
            given = {key: values[-1] for key, values in
                     urllib.parse.parse_qs(body.decode('utf-8', 'replace')).items()}
        found.update(given)
        return found

    def serve(self):
        path, _, query = self.path.partition('?')
        host = self.headers.get('Host') or ''
        box = host if HOST.fullmatch(host) else 'BOX'
        try:
            sent = self.sent(query)
            if path in ('/', '/index.html'):
                return self.answer(200, INDEX.format(box=box).encode(), 'text/plain; charset=utf-8')
            if path not in PAGES:
                raise Refused(404, f'No such page. curl -s http://{box}/ lists what there is.')
            name, page = PAGES[path]
            flag = planted(name) if name else None
            if flag == '':
                raise Refused(503, STARTING)
            result = page(sent, flag, box)
            status, body = result if isinstance(result, tuple) else (200, result)
            self.answer(status, body)
        except Refused as no:
            self.answer(no.status, {'error': no.message})
        except TimeoutError:
            raise                                      # the client stopped sending; the caller hangs up
        except Exception:                              # noqa: BLE001
            # A fault of the box's own. Say so in the shape every other answer has, rather
            # than hanging up on a script that is two thousand requests into an attack.
            self.close_connection = True
            self.answer(500, {'error': 'The vault tripped over that request. Tell your lead what you sent.'})

    do_GET = do_POST = do_HEAD = serve


class Vault(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads, allow_reuse_address, request_queue_size = True, True, 64

    def server_bind(self):
        # The stock method asks the resolver for this host's full name, and a box has no
        # resolver it can reach. Nothing here uses the name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = 'vault', self.server_address[1]

    def process_request(self, request, client_address):
        # A scan opens connections faster than it reads them. Past thirty-two at once the
        # rest are closed rather than queued behind threads that are waiting on a timeout.
        if not SESSIONS.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            SESSIONS.release()                         # no thread was started to give it back
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            SESSIONS.release()

    def handle_error(self, request, client_address):
        pass                                           # a client that hung up is not news


if __name__ == '__main__':
    # A cipher that is wrong would make every AES task unsolvable and look like a hard lab.
    # The published vectors are checked before the box says it is ready, so it never does.
    aes.selftest()
    vault = Vault(('0.0.0.0', int(os.environ.get('VAULT_PORT', '80'))), Desk)
    # The port is bound before the box says it is ready: /tmp/ready is what the image's
    # health check looks for.
    open('/tmp/ready', 'w').close()
    # Port 80 needed root and nothing after it does. The flags are planted world-readable.
    if os.getuid() == 0:
        os.setgroups([])
        os.setgid(65534)
        os.setuid(65534)
    vault.serve_forever()
