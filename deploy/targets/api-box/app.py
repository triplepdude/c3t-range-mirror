"""section-api-box: one JSON API, the kind a cadet meets in Burp Repeater.

Everything here is a move a drill can ask for one at a time: a banner that names only the
API root, a changelog nobody cleaned up that still carries an integration password, a
bearer token issued by POST, reports addressed by id, an export that answers POST and
refuses GET, and error bodies with the failing frame still in them because debug was left
on for the pilot.

Three ways of saying no are deliberately different, because telling them apart is the
lesson. 415 says what it wanted. 403 says nothing at all. 500 says far more than it should:
the directory it was reading from, the path it built, and the variables it built that path
out of. The last one is what turns one attachment name into any file on the box.

Two of the bugs are real ones a cadet will meet again. A report is fetched by id and
nothing compares that id to the token that asked for it, so ids that are not yours answer
anyway. An attachment name is joined onto the export root and opened with nothing in
between, so a name that starts with ../ - or with a slash, which makes os.path.join throw
the root away entirely - reads whatever it likes. The second is reached through the first:
the report that demonstrates the escaping name belongs to the service account, not to the
cadet's account.

It runs as root on the cadet's own /24, with no route off it and no shell on it. Everything
a cadet does here they do over 8080.
"""
import json
import os
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8080
MAX_BODY = 65536
MAX_ARTIFACT = 65536

# Repeated verbatim in the 500 body, which is how a cadet learns the export root without
# ever having guessed it.
CONFIG = {'node': 'ops-api-03', 'version': '2.3.1', 'export_root': '/srv/reports',
          'token_ttl': 900, 'debug': True}

# Tokens are constants, not state. A restarted container has to hand a cadet the same token
# it handed them ten minutes ago, or a drill that is halfway done is a drill that is over.
ACCOUNTS = {
    'r.iyer': {'password': 'ReadOnly2026', 'role': 'analyst', 'token': 'ops_a4f1c9e2b7d3'},
    'svc_ingest': {'password': None, 'role': 'ingest', 'token': 'ops_5c08b6ad1e94'},
}
TOKENS = {account['token']: name for name, account in ACCOUNTS.items()}

# Report 2 is the one worth finding. It belongs to the service account, so a cadet only
# sees it by asking for an id that the reports list never showed them, and the attachment
# name it carries already walks out of the export root. The box demonstrates the bug in its
# own data before a cadet thinks to try it.
REPORTS = [
    {'id': 1, 'owner': 'svc_ingest', 'title': 'Range network baseline', 'status': 'closed',
     'attachment': 'baseline-2026-09-01.json'},
    {'id': 2, 'owner': 'svc_ingest', 'title': 'Ingest retry queue', 'status': 'open',
     'attachment': '../ingest/raw-2026-09-12.json'},
    {'id': 3, 'owner': 'm.ross', 'title': 'Section 2 range usage', 'status': 'closed',
     'attachment': 'usage-sep.csv'},
    {'id': 4, 'owner': 'r.iyer', 'title': 'Rehearsal after action', 'status': 'open',
     'attachment': 'aar-notes.txt'},
    {'id': 5, 'owner': 'm.ross', 'title': 'Signal check sheet', 'status': 'closed',
     'attachment': 'usage-sep.csv'},
    {'id': 6, 'owner': 'r.iyer', 'title': 'Range usage rollup', 'status': 'open',
     'attachment': 'usage-sep.csv'},
]

# The export endpoint is not listed. It is named in the links block of every report, which
# is where an API tells you about itself if you read the whole response instead of the
# first line of it.
INDEX = {
    'version': CONFIG['version'],
    'auth': 'bearer token in the Authorization header',
    'endpoints': [
        'POST /api/v1/token',
        'GET /api/v1/reports',
        'GET /api/v1/reports/{id}',
        'GET /api/v1/audit',
        'GET /api/v1/changelog',
    ],
}

# An unauthenticated endpoint that nobody thought of as sensitive. It is the way in: the
# 2.3.0 line is a password, and the 2.2.4 line tells a cadet that breaking something will
# be answered in detail.
CHANGELOG = [
    {'version': '2.3.1', 'date': '2026-09-09',
     'note': 'attachment export reworked, see the links block on a report'},
    {'version': '2.3.0', 'date': '2026-09-02',
     'note': 'integration account r.iyer added for the September rehearsal, password '
             'ReadOnly2026, remove before the exercise'},
    {'version': '2.2.4', 'date': '2026-08-27',
     'note': 'verbose error bodies kept on for the pilot, OPS-118'},
]

AUDIT = [
    {'at': '2026-09-12T04:02:11Z', 'event': 'token issued', 'owner': 'svc_ingest'},
    {'at': '2026-09-12T04:02:13Z', 'event': 'export', 'artifact': '../ingest/raw-2026-09-12.json'},
    {'at': '2026-09-12T06:31:47Z', 'event': 'export failed', 'artifact': 'raw-2026-09-11.json'},
]

STATIC = {
    '/': {'GET'},
    '/api/v1': {'GET'},
    '/api/v1/changelog': {'GET'},
    '/api/v1/token': {'POST'},
    '/api/v1/reports': {'GET'},
    '/api/v1/audit': {'GET'},
}


def allowed(path):
    """The methods a path answers, or None if there is no such path.

    Kept apart from the handlers so that 405 and OPTIONS can be answered from the same
    table the router uses. A cadet who sends OPTIONS gets the truth, which is the cheapest
    way to learn that export is POST-only without being told.
    """
    if path in STATIC:
        return STATIC[path]
    parts = path.strip('/').split('/')
    if parts[:3] != ['api', 'v1', 'reports'] or len(parts) < 4:
        return None
    if not parts[3].isdigit() or len(parts[3]) > 9:
        return None
    if len(parts) == 4:
        return {'GET'}
    if len(parts) == 5 and parts[4] == 'export':
        return {'POST'}
    return None


def find(identifier):
    for record in REPORTS:
        if record['id'] == identifier:
            return record
    return None


def rendered(record):
    body = dict(record)
    body['links'] = {'self': f"/api/v1/reports/{record['id']}",
                     'export': f"/api/v1/reports/{record['id']}/export"}
    return body


def read_artifact(root, artifact):
    """Open an attachment by the name the record carries.

    The name is joined onto the export root and opened. Nothing normalises it and nothing
    checks where it landed. os.path.join drops the root the moment the name starts with a
    slash, and a name starting with ../ climbs out on its own, so this one function is the
    whole file read. It is also the function whose local variables end up in the 500 body.
    """
    path = os.path.join(root, artifact)
    with open(path, 'rb') as handle:
        return handle.read(MAX_ARTIFACT)


class Api(BaseHTTPRequestHandler):
    # The stdlib server claiming to be gunicorn, because the first thing a drill asks is
    # what the header says and the second is whether to believe it.
    server_version = 'gunicorn/20.1.0'
    sys_version = ''
    protocol_version = 'HTTP/1.1'
    # A connection that opens and then says nothing holds a thread until this expires.
    # pids-limit is 256 and a class of cadets will find that by accident.
    timeout = 20
    replied = False

    def send_json(self, code, payload, extra=()):
        body = (json.dumps(payload, indent=2) + '\n').encode()
        self.replied = True
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Api-Node', CONFIG['node'])
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        # The stdlib answers its own protocol errors - a request line it cannot parse, a
        # method it has never heard of - with an HTML page. On a box that is JSON
        # everywhere else that is both the wrong content type and a free hint that this is
        # not the gunicorn the Server header claims. Answer them like everything else, and
        # let json.dumps do the quoting so a hostile request line cannot break the body.
        self.close_connection = True
        try:
            self.send_json(code, {'error': str(message or 'error').lower(), 'code': code})
        except OSError:
            pass

    def caller(self):
        """Who is asking, from the Authorization header, or None.

        This is the only thing on the box that checks a cadet at all, and it checks who
        they are and never what they asked for.
        """
        scheme, _, value = (self.headers.get('Authorization') or '').partition(' ')
        if scheme.lower() != 'bearer':
            return None
        return TOKENS.get(value.strip())

    def body(self):
        """The JSON body of a request, or None once an error has been sent for it."""
        kind = (self.headers.get('Content-Type') or '').split(';')[0].strip().lower()
        if kind != 'application/json':
            # Says what it wanted. That is a helpful refusal, and a cadet should be able to
            # rank it against the 403 and the 500 further down.
            self.send_json(415, {'error': 'unsupported media type',
                                 'expected': 'application/json'})
            return None
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            self.send_json(400, {'error': 'invalid content-length'})
            return None
        if length > MAX_BODY:
            self.send_json(413, {'error': 'payload too large', 'limit': MAX_BODY})
            return None
        raw = self.rfile.read(length) if length > 0 else b''
        try:
            parsed = json.loads(raw.decode('utf-8', 'replace') or '{}')
        except ValueError:
            self.send_json(400, {'error': 'invalid json'})
            return None
        if not isinstance(parsed, dict):
            self.send_json(400, {'error': 'invalid json'})
            return None
        return parsed

    def issue(self):
        given = self.body()
        if given is None:
            return None
        # A body that is the wrong SHAPE gets a 400 that names the fields; a body that is the
        # right shape with the wrong credentials gets the 401 below. Keeping those apart is the
        # whole point, and this endpoint used to collapse them.
        #
        # It took `user`, and nothing anywhere on the box ever said so. A cadet who posted the
        # obvious `username` got the same bare 401 as a wrong password, which told them the
        # credential from the changelog was a decoy - so the box silently failed the one cadet
        # who did everything right. The first person to solve this blind burned most of a block
        # on it and found the field name by scripting a hundred and forty guesses. `username`
        # is accepted now, and a body carrying neither is answered with the schema.
        name = given.get('user') if isinstance(given.get('user'), str) else given.get('username')
        if not isinstance(name, str) or not isinstance(given.get('password'), str):
            return self.send_json(400, {'error': 'malformed request',
                                        'detail': 'body must be {"username": <string>, '
                                                  '"password": <string>}',
                                        'accepts': ['username', 'user', 'password']})
        account = ACCOUNTS.get(name)
        # One answer for an unknown account and a wrong password both, so the login itself
        # teaches nothing about who exists. The way in is the changelog, not this.
        if account is None or account['password'] is None:
            return self.send_json(401, {'error': 'unauthorized'})
        if account['password'] != given.get('password'):
            return self.send_json(401, {'error': 'unauthorized'})
        return self.send_json(200, {'token': account['token'], 'owner': name,
                                    'role': account['role'],
                                    'expires_in': CONFIG['token_ttl']})

    def export(self, record):
        given = self.body()
        if given is None:
            return None
        artifact = given.get('artifact') or record['attachment']
        if not isinstance(artifact, str):
            return self.send_json(400, {'error': 'artifact must be a string'})
        data = read_artifact(CONFIG['export_root'], artifact)
        return self.send_json(200, {'report': record['id'], 'artifact': artifact,
                                    'bytes': len(data),
                                    'content': data.decode('utf-8', 'replace')})

    def handle_path(self, path, method):
        if path == '/':
            return self.send_json(200, {'service': 'ops-api', 'version': CONFIG['version'],
                                        'api': '/api/v1'})
        if path == '/api/v1':
            return self.send_json(200, INDEX)
        if path == '/api/v1/changelog':
            return self.send_json(200, {'releases': CHANGELOG})
        if path == '/api/v1/token':
            return self.issue()
        who = self.caller()
        if who is None:
            # Terse on purpose, and not the same refusal as the 403 below. A drill can ask
            # a cadet which of the two tells them something.
            return self.send_json(401, {'error': 'unauthorized'},
                                  extra=[('WWW-Authenticate', 'Bearer realm="ops-api"')])
        if path == '/api/v1/reports':
            # Filtered by owner, which is what makes the list look like the whole story.
            mine = [rendered(record) for record in REPORTS if record['owner'] == who]
            return self.send_json(200, {'owner': who, 'count': len(mine), 'reports': mine})
        if path == '/api/v1/audit':
            if ACCOUNTS[who]['role'] != 'ingest':
                # No reason given. Reaching this needs the service account's token, which
                # is in the source, which is readable once the export is understood.
                return self.send_json(403, {'error': 'forbidden'})
            return self.send_json(200, {'events': AUDIT})
        parts = path.strip('/').split('/')
        record = find(int(parts[3]))
        if record is None:
            return self.send_json(404, {'error': 'no such report', 'id': int(parts[3])})
        if len(parts) == 4:
            # The token said who is asking and the id said what they get, and nothing in
            # between compared the two. This is the whole of the bug.
            return self.send_json(200, rendered(record))
        return self.export(record)

    def dispatch(self, method):
        path = urllib.parse.urlparse(self.path).path.rstrip('/') or '/'
        methods = allowed(path)
        if methods is None:
            return self.send_json(404, {'error': 'no such endpoint', 'path': path})
        header = [('Allow', ', '.join(sorted(methods)))]
        if method == 'OPTIONS':
            return self.send_json(200, {'path': path, 'allow': sorted(methods)}, extra=header)
        wanted = 'GET' if method == 'HEAD' else method
        if wanted not in methods:
            return self.send_json(405, {'error': 'method not allowed',
                                        'allow': sorted(methods)}, extra=header)
        return self.handle_path(path, wanted)

    def route(self, method):
        self.replied = False
        try:
            self.dispatch(method)
        except Exception as failure:  # noqa: BLE001 - see fail()
            self.fail(failure)

    def fail(self, failure):
        """What a cadet gets when the API breaks: the frame it broke in.

        Debug was left on for the pilot, which is the point of the endpoint and the point
        of the box. Exporting a name that is not there hands back the export root, the
        exact path the API built from it, and the variables it built it out of. That is the
        difference between guessing at a file read and being shown how to do one.

        It is also the reason a raising handler cannot end the night. The runner reads an
        exited container as a failed instance, so every path out of a request ends here.
        """
        where = failure.__traceback__
        while where is not None and where.tb_next is not None:
            where = where.tb_next
        frame = {'file': __file__, 'function': '?', 'line': 0, 'locals': {}}
        if where is not None:
            frame = {'file': where.tb_frame.f_code.co_filename,
                     'function': where.tb_frame.f_code.co_name,
                     'line': where.tb_lineno,
                     'locals': {name: repr(value)[:200]
                                for name, value in where.tb_frame.f_locals.items()
                                if not name.startswith('_')}}
        payload = {'error': 'internal_error',
                   'detail': f'{type(failure).__name__}: {failure}',
                   'frame': frame,
                   'traceback': ''.join(traceback.format_tb(failure.__traceback__)).splitlines(),
                   'config': CONFIG}
        try:
            if not self.replied:
                self.send_json(500, payload)
        except OSError:
            pass

    def do_GET(self):
        self.route('GET')

    def do_POST(self):
        self.route('POST')

    def do_HEAD(self):
        # Without this every `curl -sSI` against the box answers 501, which teaches a cadet
        # something true about BaseHTTPRequestHandler and nothing about HTTP.
        self.route('HEAD')

    def do_OPTIONS(self):
        self.route('OPTIONS')

    def do_PUT(self):
        self.route('PUT')

    def do_PATCH(self):
        self.route('PATCH')

    def do_DELETE(self):
        self.route('DELETE')

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        # A dropped connection is not news. One traceback per abandoned request fills
        # `docker logs` with noise, and that log is something a drill may ask to read.
        pass


def main():
    while True:
        try:
            Server(('0.0.0.0', PORT), Api).serve_forever()
        except Exception:  # noqa: BLE001
            # Never exit. An exited container is a failed instance to the runner, and the
            # cadet's drill dies with it.
            time.sleep(1)


if __name__ == '__main__':
    main()
