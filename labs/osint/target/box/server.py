"""The OSINT lab's box: one machine that plays a small invented internet.

80/tcp   every web site there is, told apart by the Host header the way one server tells
         a hundred virtual hosts apart: a ferry company, a search engine, a photo site, a
         paste site, a forum, a newspaper, a certificate log, a DNS history service
43/tcp   WHOIS for the invented domains and the three address blocks they live in
53/udp   an authoritative DNS server for their zones, and the same on 53/tcp, where one
         careless zone also answers a transfer

Nothing here is a weakness to exploit. Every answer a cadet needs is published somewhere
on this internet, as it would be on the real one, and the work is finding it.

Everything it serves was written by ../../build.py into sites/ and data/ and is read once,
at start, into memory: no request touches the filesystem except for a flag. The four flags
are files the runner writes after the box is healthy, so each is read when it is asked for.

One thing it does remember: the last requests made to the company's own hosts, the way a
web server's access log would. The old server shows that log to whoever signs in to it,
so a cadet who gets that far sees what the company saw of them all evening - and that the
search engine, the registry and the certificate log told the company nothing.

Bound as root because the ports are low, then run as nobody.
"""
import base64
import collections
import hmac
import html
import http.server
import ipaddress
import json
import os
import re
import socket
import socketserver
import struct
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
PORTS = {name: int(os.environ.get('LAB_' + name.upper(), default))
         for name, default in (('http', 80), ('whois', 43), ('dns', 53))}


def data(name):
    with open(os.path.join(HERE, 'data', name), encoding='ascii') as handle:
        return json.load(handle)


SITE, CORPUS, WHOIS, ZONES = data('site.json'), data('corpus.json'), data('whois.json'), data('zones.json')
CERTIFICATES, ATTIC = data('certificates.json'), data('attic.json')
PAGES = {}                      # host -> {file under sites/<host>/: bytes}
for folder, _, names in os.walk(os.path.join(HERE, 'sites')):
    for name in names:
        full = os.path.join(folder, name)
        site, _, inside = os.path.relpath(full, os.path.join(HERE, 'sites')).partition(os.sep)
        with open(full, 'rb') as handle:
            PAGES.setdefault(site, {})[inside.replace(os.sep, '/')] = handle.read()
KINDS = {'html': 'text/html; charset=utf-8', 'txt': 'text/plain; charset=utf-8', 'csv': 'text/csv; charset=utf-8',
         'jpg': 'image/jpeg', 'pdf': 'application/pdf', 'xml': 'application/xml', 'json': 'application/json'}
TEXT, JSON, HTML = KINDS['txt'], KINDS['json'], KINDS['html']
FLAG = re.compile(rb'@@FLAG:([a-z]+)@@')
VISITORS = b'@@VISITORS@@'
ACCESS_LOG, ACCESS_LOCK = collections.deque(maxlen=400), threading.Lock()


def planted(name):
    try:
        with open(SITE['flags'][name]) as handle:
            return handle.read().strip()
    except (OSError, KeyError):
        return ''


def word_in(text, needle):
    """Whether `needle` is in `text` as a word or a phrase, not as the middle of a longer word."""
    return bool(needle) and re.search(r'(?<![a-z0-9])' + re.escape(needle) + r'(?![a-z0-9])', text) is not None


# ------------------------------------------------------------------------------ search

OPERATORS = ('site', 'inurl', 'intitle', 'intext', 'filetype', 'ext')
TOKEN = re.compile(r'(-?)(?:([A-Za-z]+):)?(?:"([^"]*)"|(\S+))')
SEARCH_HELP = '''Trawl - search the invented internet

  /search?q=WORDS            pages that contain every word
  "storm closes"             the words together, in that order
  -winter                    pages that do not contain the word
  site:ostrelcourier.example only that site, or any host under that domain
  inurl:news                 the address contains it
  intitle:timetable          the title contains it
  filetype:pdf               the address ends in .pdf (csv, txt, html ...)

Operators combine, and any of them can be negated with a minus in front.
Trawl shows the best %d results for a search and has no second page.
Add output=json for the same results as JSON.
'''
for entry in CORPUS:
    entry['_title'] = entry['title'].casefold()
    entry['_text'] = (entry['text'] or '').casefold()
    entry['_url'] = (entry['host'] + entry['path']).casefold()


def search(query):
    """(entries that match, best first; the words looked for; operators Trawl did not know)

    The words are None when the search named nothing to find, only things to leave out.
    """
    tests, words, unknown = [], [], []
    for minus, operator, phrase, word in TOKEN.findall(query):
        value, operator = (word or phrase).casefold().strip(), operator.casefold()
        if operator and operator not in OPERATORS:
            unknown.append(operator)
            value, operator = f'{operator}:{value}', ''
        if not value:
            continue
        if operator == 'site':
            name, _, under = re.sub(r'^https?://', '', value).partition('/')
            test = (lambda e, n=name.rstrip('.'), u='/' + under:
                    (e['host'] == n or e['host'].endswith('.' + n)) and e['path'].casefold().startswith(u))
        elif operator == 'inurl':
            test = (lambda e, v=value: v in e['_url'])
        elif operator in ('filetype', 'ext'):
            test = (lambda e, v={'htm': 'html', 'jpeg': 'jpg'}.get(value.lstrip('.'), value.lstrip('.')):
                    e['filetype'] == v)
        elif operator == 'intitle':
            test = (lambda e, v=value: word_in(e['_title'], v))
        elif operator == 'intext':
            test = (lambda e, v=value: word_in(e['_text'], v))
        else:
            test = (lambda e, v=value: word_in(e['_title'], v) or word_in(e['_text'], v))
            if not minus:
                words.append(value)
        tests.append((bool(minus), test))
    if not any(not minus for minus, _ in tests):
        return [], None, unknown
    found = []
    for entry in CORPUS:
        if all(test(entry) != minus for minus, test in tests):
            score = sum(5 * word_in(entry['_title'], word) + min(3, entry['_text'].count(word)) for word in words)
            found.append((-score, -entry['weight'], entry['url'], entry))
    return [row[3] for row in sorted(found, key=lambda row: row[:3])], words, unknown


def snippet(entry, words):
    """A line of the page, starting near the first thing that was searched for."""
    if entry['text'] is None:
        return 'No description: this site\'s robots.txt asked Trawl not to read the page.'
    text, low = entry['text'], entry['_text']
    first = min([low.find(word) for word in words if word in low] or [0])
    start = text.rfind(' ', 0, first - 50) + 1 if first > 60 else 0
    return ('... ' if start else '') + text[start:start + 150].rstrip() + (' ...' if len(text) > start + 150 else '')


def search_page(query, as_json):
    found, words, unknown = search(query)
    shown = found[:SITE['results_shown']]
    if as_json:
        return JSON, json.dumps({'query': query, 'total': len(found), 'shown': len(shown), 'results': [
            {'title': entry['title'] or entry['url'], 'url': entry['url'], 'filetype': entry['filetype'],
             'snippet': snippet(entry, words)} for entry in shown]}, indent=1) + '\n'
    lines = [f'Trawl: {len(found)} result{"" if len(found) == 1 else "s"} for  {query}', '']
    for operator in unknown:
        lines += [f'(Trawl does not know the operator "{operator}:", so it looked for those letters as a word.)', '']
    if words is None:
        lines += ['Give Trawl something to look for: a search made only of things to leave out finds nothing.', '']
    for number, entry in enumerate(shown, 1):
        lines += [f'{number:>2}. {entry["title"] or entry["url"]}', f'    {entry["url"]}   [{entry["filetype"]}]',
                  f'    {snippet(entry, words)}', '']
    if len(found) > len(shown):
        lines += [f'Showing {len(shown)} of {len(found)}. Trawl has no second page: narrow the search.',
                  'Operators: site: inurl: intitle: filetype: "a phrase" -word']
    elif found:
        lines.append(f'Showing {len(shown)} of {len(found)}.')
    return TEXT, '\n'.join(lines) + '\n'


# ------------------------------------------------------------------------------ the certificate log

CT_HELP = '''Certwake - search the certificate transparency log

  /?q=lensdrift.example      certificates issued for exactly that name
  /?q=%.lensdrift.example    for any name under it (% stands for anything)
  add output=json            the same entries as JSON

Every certificate a public authority issues is written to a log that anybody may read, and
an entry is never taken out. In a URL a % is written %25: curl -G --data-urlencode does it.
'''


def like(pattern, name):
    """Whether `name` fits `pattern`, where % stands for anything.

    Done by hand, piece by piece from the left. As a regular expression a pattern of twenty
    percent signs takes the box's whole processor for minutes, and somebody will type one.
    """
    pieces = pattern.split('%')
    first, last = pieces[0], pieces[-1]
    if len(pieces) == 1:
        return name == pattern
    if len(name) < len(first) + len(last) or not name.startswith(first) or not name.endswith(last):
        return False
    at, end = len(first), len(name) - len(last)
    for piece in pieces[1:-1]:
        at = name.find(piece, at, end)
        if at < 0:
            return False
        at += len(piece)
    return True


def certificates_page(pattern, as_json):
    pattern = pattern.strip().casefold().rstrip('.')
    found = [entry for entry in CERTIFICATES
             if any(like(pattern, name) for name in entry['name_value'].split('\n'))]
    found.sort(key=lambda entry: -entry['id'])
    if as_json:
        return JSON, json.dumps(found, indent=1) + '\n'
    lines = [f'Certwake: {len(found)} certificate{"" if len(found) == 1 else "s"} for  {pattern}', '']
    if found:
        lines.append(f'{"id":<9}{"logged":<12}{"not before":<12}{"not after":<12}names')
    for entry in found:
        lines.append(f'{entry["id"]:<9}{entry["entry_timestamp"][:10]:<12}{entry["not_before"][:10]:<12}'
                     f'{entry["not_after"][:10]:<12}{" ".join(entry["name_value"].split())}')
    if not found and '%' not in pattern:
        lines.append(f'Nothing for exactly that name. %.{pattern} asks for every name under it.')
    return TEXT, '\n'.join(lines) + '\n'


# ------------------------------------------------------------------------------ the attic

ATTIC_HELP = '''DNS Attic - what DNS and WHOIS used to say

  /dns?name=www.lensdrift.example        every address the name has had, with dates
  /ip?addr=192.0.2.50                    every name seen at an address, with dates
  /whois?email=hostmaster@lensdrift.example   domains registered with that address
  /whois?domain=lensdrift.example        who the domain's registrant has been
  add output=json                        the same rows as JSON

The Attic remembers what its sensors happened to see. A name nobody ever looked up
through one of them is not here, however real it is.
'''


def rows_page(title, head, rows, nothing, as_json):
    if as_json:
        return JSON, json.dumps([dict(zip(head, row)) for row in rows], indent=1) + '\n'
    if not rows:
        return TEXT, f'DNS Attic: {nothing}\n'
    widths = [max(len(str(row[column])) for row in rows + [head]) + 2 for column in range(len(head))]
    lines = [f'DNS Attic: {title}', '', ''.join(f'{cell:<{width}}' for cell, width in zip(head, widths)).rstrip()]
    lines += [''.join(f'{cell:<{width}}' for cell, width in zip(row, widths)).rstrip() for row in rows]
    return TEXT, '\n'.join(lines) + '\n'


def attic_page(path, query, as_json):
    def given(name):
        return (query.get(name) or [''])[0].strip().casefold().rstrip('.')
    if path == '/dns' and given('name'):
        name = given('name')
        return rows_page(f'addresses of {name}', ['first_seen', 'last_seen', 'type', 'value'],
                         ATTIC['names'].get(name, []), f'never saw the name {name}.', as_json)
    if path == '/ip' and given('addr'):
        address = given('addr')
        return rows_page(f'names seen at {address}', ['name', 'first_seen', 'last_seen'],
                         ATTIC['addresses'].get(address, []), f'never saw a name at {address}.', as_json)
    if path == '/whois' and given('email'):
        mail = given('email')
        return rows_page(f'domains registered with {mail}', ['domain', 'first_seen', 'last_seen'],
                         ATTIC['mail'].get(mail, []), f'no domain it knows was registered with {mail}.', as_json)
    if path == '/whois' and given('domain'):
        domain = given('domain')
        return rows_page(f'registrants of {domain}', ['from', 'to', 'registrant', 'email'],
                         ATTIC['registrations'].get(domain, []),
                         f'holds no old WHOIS records for {domain}. The registry has today\'s: whois.', as_json)
    return TEXT, ATTIC_HELP


# ------------------------------------------------------------------------------ the web server

class Web(http.server.BaseHTTPRequestHandler):
    protocol_version, timeout = 'HTTP/1.1', 15

    def log_message(self, *args):
        pass

    def version_string(self):
        return 'httpd'

    def send(self, status, kind, body, extra=()):
        if isinstance(body, str):
            body = body.encode('utf-8')
        if self.logged:
            agent = re.sub(r'[^ -~]', '?', self.headers.get('User-Agent', '-'))[:60]
            asked = re.sub(r'[^ -~]', '?', self.logged)[:90]
            with ACCESS_LOCK:
                ACCESS_LOG.append(f'{time.strftime("%H:%M:%SZ", time.gmtime())}  {self.client_address[0]:<15}  '
                                  f'{self.command:<4}  {asked}  {status}  {agent}')
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        for name, value in extra:
            self.send_header(name, value)
        self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_GET(self):
        self.logged = None
        try:
            self.route()
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            pass
        except ValueError:                             # an address that cannot be read as one
            self.send(400, TEXT, 'That address makes no sense to this server.\n')
        except Exception:                              # noqa: BLE001
            # Never a traceback and never a silence: say something, and stay up.
            try:
                self.send(500, TEXT, 'The box tripped over that request. Tell your lead what you asked for.\n')
            except OSError:
                pass

    do_HEAD = do_GET

    def do_POST(self):
        self.logged = None
        self.send(405, TEXT, 'Nothing on this internet takes a POST. Everything here is read with GET.\n',
                  [('Allow', 'GET, HEAD')])

    do_PUT = do_DELETE = do_OPTIONS = do_PATCH = do_POST

    def tool(self, title, action, field, kind, body):
        """A tool's answer: text for curl, and the same text behind a form for a browser."""
        if kind == TEXT and 'text/html' in self.headers.get('Accept', ''):
            asked = html.escape((self.query.get(field) or [''])[0], quote=True)
            body = (f'<!doctype html>\n<title>{title}</title>\n<h1>{title}</h1>\n'
                    f'<form action="{action}"><input name="{field}" size="60" value="{asked}"> '
                    f'<input type="submit" value="Look"></form>\n'
                    f'<pre style="white-space: pre-wrap">{html.escape(body)}</pre>\n'
                    f'<p><small>{SITE["not_real"]}</small></p>\n')
            kind = HTML
        self.send(200, kind, body)

    def route(self):
        target = urllib.parse.urlsplit(self.path)
        # A request sent to this box as if it were a proxy carries the whole address in its
        # first line. That names the site as well as a Host header does.
        host = (target.netloc or self.headers.get('Host') or '').strip().casefold().rsplit('@', 1)[-1]
        host = re.sub(r':\d+$', '', host).rstrip('.')
        host = SITE['aliases'].get(host, host)
        path = urllib.parse.unquote(target.path) or '/'
        self.query = query = urllib.parse.parse_qs(target.query, keep_blank_values=True)
        as_json = 'json' in (query.get('output') or query.get('format') or [''])[0].casefold()
        tool = SITE['tools'].get(host)
        if tool == 'search':
            asked = ' '.join((query.get('q') or [''])[0].split())[:300]
            if path not in ('/', '/search'):
                return self.send(404, TEXT, 'Trawl has one page: /search?q=...\n')
            kind, body = search_page(asked, as_json) if asked else (TEXT, SEARCH_HELP % SITE['results_shown'])
            return self.tool('Trawl', '/search', 'q', kind, body)
        if tool == 'certificates':
            asked = (query.get('q') or [''])[0][:200]
            if path != '/':
                return self.send(404, TEXT, 'Certwake has one page: /?q=...\n')
            kind, body = certificates_page(asked, as_json) if asked.strip() else (TEXT, CT_HELP)
            return self.tool('Certwake', '/', 'q', kind, body)
        if tool == 'attic':
            kind, body = attic_page(path, query, as_json)
            field = {'/ip': 'addr', '/whois': 'email' if 'email' in query else 'domain'}.get(path, 'name')
            return self.tool('DNS Attic', path if path in ('/ip', '/whois') else '/dns', field, kind, body)
        if host not in PAGES:
            return self.nowhere(host)
        if host == SITE['watched'] or host.endswith('.' + SITE['watched']):
            self.logged = host + target.path + ('?' + target.query if target.query else '')
        login = SITE['login'].get(host)
        if login and not self.signed_in(login):
            return self.send(401, TEXT, 'This host is not public. A user name and a password are needed.\n',
                             [('WWW-Authenticate', f'Basic realm="{login["realm"]}"')])
        if path.rstrip('/') + '/' in SITE['forbidden'].get(host, ()):
            return self.send(403, TEXT, 'Forbidden. This directory does not list what is in it.\n')
        inside = path.lstrip('/')
        for name in ([inside + 'index.html'] if path.endswith('/') else
                     [inside, inside + '.html', inside + '.txt', inside + '/index.html']):
            body = PAGES[host].get(name)
            if body is not None:
                break
        else:
            return self.missing(host, path)
        if b'@@FLAG:' in body:
            # A flag is asked for from its file every time. In the first second of a box's
            # life the runner has not written it yet, and the page says so.
            wanted = {name.decode() for name in FLAG.findall(body)}
            flags = {name: planted(name) for name in wanted}
            if not all(flags.values()):
                return self.send(503, TEXT, 'Your box is still starting. Ask again in a few seconds.\n',
                                 [('Retry-After', '3')])
            body = FLAG.sub(lambda found: flags[found.group(1).decode()].encode(), body)
        if VISITORS in body:
            with ACCESS_LOCK:
                lines = list(ACCESS_LOG)[-15:]
            body = body.replace(VISITORS, html.escape('\n'.join(lines) or '(nothing yet)').encode())
        self.send(200, KINDS.get(name.rsplit('.', 1)[-1], 'application/octet-stream'), body)

    def signed_in(self, login):
        given = self.headers.get('Authorization', '')
        if not given.startswith('Basic '):
            return False
        try:
            user, _, password = base64.b64decode(given[6:].strip(), validate=True).decode('utf-8').partition(':')
        except ValueError:
            return False
        return hmac.compare_digest(user.encode(), login['user'].encode()) \
            and hmac.compare_digest(password.encode(), login['password'].encode())

    def missing(self, host, path):
        prefix = SITE['no_such_member'].get(host)
        if prefix and path.startswith(prefix) and len(path) > len(prefix):
            # A forum that answers "no such member" with a page and a 200, as plenty do: the
            # status code says found and only the words say otherwise.
            name = html.escape(path[len(prefix):][:40])
            return self.send(200, HTML, f'<!doctype html>\n<title>Quayboard</title>\n<h1>Quayboard</h1>\n'
                                        f'<p>Quayboard has no member called {name}.</p>\n')
        self.send(404, TEXT, f'404: {host} has no page at that address.\n')

    def nowhere(self, host):
        """A request that named no site, or a site this internet does not have."""
        try:
            ipaddress.ip_address(host.strip('[]'))
            by_address = True
        except ValueError:
            by_address = not host
        if not by_address:
            known = any(host == domain or host.endswith('.' + domain) for domain in SITE['domains'])
            host = re.sub(r'[^!-~]', '?', host)[:80]
            return self.send(404, TEXT, (f'There is no web site at {host}.\n' if known else
                                         f'This internet has no site called {host}. It is small, and none of it '
                                         f'is real. Ask for / by address for the list of what there is.\n'))
        here = host or 'BOX'
        listing = '\n'.join(f'  {name:<26}{what}' for name, what in SITE['public'])
        self.send(200, TEXT, f'''You asked this machine for a page by its address, so it cannot tell which site you want.

Tonight it plays a whole internet, a small invented one, and every site on it lives here.
Say which one you mean, in any of the three ways a web client has:

  curl -H 'Host: trawl.example' http://{here}/
  curl --resolve trawl.example:80:{here} http://trawl.example/
  curl -x {here}:80 http://trawl.example/

Sites everybody on this internet knows:

{listing}

Also here: WHOIS on 43/tcp and DNS on 53/udp and 53/tcp.

  whois -h {here} lensdrift.example
  dig @{here} lensdrift.example NS

{SITE["not_real"]}
''')


class Capped(socketserver.ThreadingMixIn):
    """One thread a connection, and a ceiling on how many: the box has 256 processes."""
    daemon_threads, allow_reuse_address, request_queue_size = True, True, 64

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except RuntimeError:                           # no thread to be had
            self.slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass


class WebServer(Capped, socketserver.TCPServer):
    # Not http.server.HTTPServer: that one asks a resolver for this machine's own name when
    # it binds, and this box has no resolver to ask.
    slots = threading.BoundedSemaphore(48)


# ------------------------------------------------------------------------------ WHOIS

NETWORKS = [(ipaddress.ip_network(block), record) for block, record in WHOIS['networks'].items()]
WHOIS_HELP = ('% Namewharf registry WHOIS. This registry and everything in it is invented.\n\n'
              '% Ask for a domain (lensdrift.example) or an address (192.0.2.50).\n')


def whois(asked):
    asked = asked.strip().casefold()
    asked = re.sub(r'^(domain\s+|=\s*)', '', asked).rstrip('.')
    if not asked:
        return WHOIS_HELP
    if asked in WHOIS['domains']:
        return WHOIS['domains'][asked]
    try:
        address = ipaddress.ip_address(asked)
    except ValueError:
        address = None
    for block, record in NETWORKS if address else ():
        if address in block:
            return record
    shown = re.sub(r'[^A-Z0-9._:@/-]', '?', asked.upper()[:80])
    reply = f'% Namewharf registry WHOIS. This registry and everything in it is invented.\n\nNo match for "{shown}".\n'
    for domain in WHOIS['domains']:
        if asked.endswith('.' + domain):
            reply += f'\n% A registry lists domains, not the hosts inside them. Ask for {domain}.\n'
    return reply


class Whois(socketserver.StreamRequestHandler):
    timeout = 8

    def handle(self):
        try:
            line = self.rfile.readline(512)
            self.wfile.write(whois(line.decode('ascii', 'replace')).encode('ascii', 'replace'))
        except OSError:
            pass


class WhoisServer(Capped, socketserver.TCPServer):
    slots = threading.BoundedSemaphore(16)


# ------------------------------------------------------------------------------ DNS

TYPES = {'A': 1, 'NS': 2, 'CNAME': 5, 'SOA': 6, 'MX': 15, 'TXT': 16}
ANY, AXFR, OPT = 255, 252, 41
NOERROR, FORMERR, NXDOMAIN, NOTIMP, REFUSED = 0, 1, 3, 4, 5
RECORDS, EXISTS, APEX = {}, set(), {}
for zone_name, zone in ZONES.items():
    for owner, ttl, kind, value in zone['records']:
        RECORDS.setdefault(owner.casefold(), []).append((owner, ttl, kind, value))
        labels = owner.casefold().split('.')
        EXISTS.update('.'.join(labels[at:]) for at in range(len(labels)))
        if kind == 'SOA':
            APEX[zone_name] = (owner, value[-1], kind, value)


def wire_name(name):
    return b''.join(bytes([len(label)]) + label.encode('ascii') for label in name.rstrip('.').split('.') if label) + b'\0'


def wire_record(owner, ttl, kind, value):
    if kind == 'A':
        body = socket.inet_aton(value)
    elif kind in ('NS', 'CNAME'):
        body = wire_name(value)
    elif kind == 'MX':
        body = struct.pack('>H', value[0]) + wire_name(value[1])
    elif kind == 'TXT':
        raw = value.encode('ascii')
        body = b''.join(bytes([len(raw[at:at + 255])]) + raw[at:at + 255] for at in range(0, len(raw), 255)) or b'\0'
    else:
        body = wire_name(value[0]) + wire_name(value[1]) + struct.pack('>5L', *value[2:])
    return wire_name(owner) + struct.pack('>HHLH', TYPES[kind], 1, ttl, len(body)) + body


def zone_of(name):
    """The most specific zone this server answers for that holds `name`, or None."""
    labels = name.split('.')
    for at in range(len(labels)):
        if '.'.join(labels[at:]) in ZONES:
            return '.'.join(labels[at:])
    return None


def skip_name(packet, at):
    while True:
        length = packet[at]
        if length & 0xc0 == 0xc0:
            return at + 2
        if length & 0xc0 or at + 1 + length > len(packet):
            raise ValueError('bad name')
        at += 1 + length
        if not length:
            return at


def resolve(packet, stream):
    """The reply to one DNS message, or None for something that is not a question."""
    if len(packet) < 12:
        return None
    ident, flags, questions, answers, authorities, extras = struct.unpack('>6H', packet[:12])
    if flags & 0x8000:
        return None                                    # an answer, not a question: say nothing
    echo = (flags & 0x7900) | 0x8000                   # the opcode and RD back, with QR set

    def reply(code, question=b'', answer=(), authority=(), extra=(), authoritative=False, room=None):
        extra = list(extra) + ([b'\0' + struct.pack('>HHLH', OPT, 1232, 0, 0)] if room else [])
        head = echo | (0x0400 if authoritative else 0) | code
        whole = (struct.pack('>6H', ident, head, 1 if question else 0, len(answer), len(authority), len(extra))
                 + question + b''.join(answer) + b''.join(authority) + b''.join(extra))
        if not stream and len(whole) > (room or 512):
            # Too long for one datagram: say so, and the client asks again over TCP.
            return struct.pack('>6H', ident, head | 0x0200, 1, 0, 0, len(extra[-1:]) if room else 0) \
                + question + (extra[-1] if room else b'')
        return whole

    try:
        if questions != 1:
            return reply(FORMERR)
        end = skip_name(packet, 12)
        labels, at = [], 12
        while packet[at]:
            if packet[at] & 0xc0:
                return reply(FORMERR)
            labels.append(packet[at + 1:at + 1 + packet[at]].decode('ascii'))
            at += 1 + packet[at]
        kind, family = struct.unpack('>HH', packet[end:end + 4])
        question, at, room = packet[12:end + 4], end + 4, None
        for _ in range(answers + authorities + extras):
            at = skip_name(packet, at)
            record_kind, size, _, length = struct.unpack('>HHLH', packet[at:at + 10])
            at += 10 + length
            if record_kind == OPT:
                room = max(512, min(size, 1232))
    except (ValueError, IndexError, struct.error, UnicodeDecodeError):
        return reply(FORMERR)
    if (flags >> 11) & 0xf:
        return reply(NOTIMP, question, room=room)
    name = '.'.join(labels).casefold()
    zone = zone_of(name)
    if family not in (1, 255) or zone is None:
        # Not ours. A server that answers for its own zones and nothing else refuses, and
        # that is the difference between it and the resolver a laptop normally asks.
        return reply(REFUSED, question, room=room)
    soa = wire_record(*APEX[zone])
    if kind == AXFR:
        if not stream or name != zone or not ZONES[zone]['transfers']:
            return reply(REFUSED, question, room=room)
        whole = [wire_record(*record) for record in ZONES[zone]['records']]
        return reply(NOERROR, question, whole + whole[:1], authoritative=True)
    here = RECORDS.get(name, [])
    found = [record for record in here if kind in (ANY, TYPES[record[2]])]
    alias = next((record for record in here if record[2] == 'CNAME'), None)
    if alias and kind not in (ANY, TYPES['CNAME']):
        found = [alias] + [record for record in RECORDS.get(alias[3].casefold(), []) if TYPES[record[2]] == kind]
    if not found:
        return reply(NOERROR if name in EXISTS else NXDOMAIN, question, authority=[soa], authoritative=True, room=room)
    glue = []
    for _, _, record_kind, value in found:
        target = value if record_kind == 'NS' else value[1] if record_kind == 'MX' else None
        glue += [record for record in RECORDS.get((target or '').casefold(), []) if record[2] == 'A']
    return reply(NOERROR, question, [wire_record(*record) for record in found],
                 extra=[wire_record(*record) for record in glue], authoritative=True, room=room)


def dns_datagrams(listener):
    while True:
        try:
            packet, sender = listener.recvfrom(1500)
            answer = resolve(packet, stream=False)
            if answer:
                listener.sendto(answer, sender)
        except Exception:                              # noqa: BLE001
            # Whatever a scanner sends, the name server is still there for the next question.
            pass


class DnsStream(socketserver.StreamRequestHandler):
    timeout = 6

    def handle(self):
        try:
            for _ in range(24):                        # questions on one connection, at most
                size = self.rfile.read(2)
                if len(size) < 2:
                    return
                packet = self.rfile.read(struct.unpack('>H', size)[0])
                answer = resolve(packet, stream=True)
                if not answer:
                    return
                self.wfile.write(struct.pack('>H', len(answer)) + answer)
                self.wfile.flush()
        except OSError:
            pass


class DnsServer(Capped, socketserver.TCPServer):
    slots = threading.BoundedSemaphore(16)


if __name__ == '__main__':
    # Every port is bound before anything is served, and before the box says it is ready.
    web = WebServer(('0.0.0.0', PORTS['http']), Web)
    registry = WhoisServer(('0.0.0.0', PORTS['whois']), Whois)
    names = DnsServer(('0.0.0.0', PORTS['dns']), DnsStream)
    datagrams = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    datagrams.bind(('0.0.0.0', PORTS['dns']))
    if os.getuid() == 0:
        os.setgroups([])
        os.setgid(65534)
        os.setuid(65534)
    for work in (registry.serve_forever, names.serve_forever, lambda: dns_datagrams(datagrams)):
        threading.Thread(target=work, daemon=True).start()
    open('/tmp/ready', 'w').close()                    # what the image's health check looks for
    web.serve_forever()
