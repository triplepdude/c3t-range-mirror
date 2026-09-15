"""section-web-box: one small web application, with the things an HTTP drill asks about.

Everything a cadet needs to practise reading a request and a response is here and nothing
else is: a login that answers differently for a known and an unknown user, a search box that
reflects what it was given, a cookie that is obviously not random, a redirect, a 404 and a
page that is only linked from a comment. It runs on the cadet's own /24 with no route off it.

One of those responses is a real bug. /export decides which file to read from the `format`
parameter, so a cadet who reads the response to a format the box does not know can turn the
parameter into any path on the box. That is the only way from the network to a file here,
and every flag place the catalogue advertises is reached through it.
"""
import html
import http.server
import os
import socketserver
import stat
import urllib.parse

USERS = {'jhicks': 'autumn2026', 'm.ross': 'Password1'}

# The exports /export knows by name. Anything else it is asked for is looked up as the name
# of a file in this directory, which is where the bug lives - see App.export.
EXPORT_DIR = '/opt/drill/export'
FORMATS = {'csv': 'inventory.csv', 'json': 'inventory.json'}
TYPES = {'csv': 'text/csv', 'json': 'application/json'}
# A flag is a few bytes and the files worth reading here are a few kilobytes. The cap is
# what stops one request for a large file from spending the container's whole 256m.
MAX_EXPORT = 1 << 20

SHELL = """<!doctype html><html><head><title>Quartermaster</title></head><body>
<h1>Quartermaster</h1><p>Supply requests, internal use.</p>
<form method="POST" action="/login">
  <input name="user" placeholder="username">
  <input name="password" type="password" placeholder="password">
  <button>Sign in</button>
</form>
<form method="GET" action="/search"><input name="q" placeholder="search requests"><button>Search</button></form>
<!-- old inventory export still at /export?format=csv -->
</body></html>"""


class App(http.server.BaseHTTPRequestHandler):
    server_version = 'Werkzeug/2.0.3 Python/3.11'
    sys_version = ''

    def reply(self, code, body, kind='text/html', extra=()):
        # Bytes as well as text, because /export hands back whatever was in the file and
        # that is not always something str can hold.
        payload = body if isinstance(body, bytes) else body.encode()
        try:
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('X-Backend', 'qm-app-02')
            for key, value in extra:
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # A cadet who pipes an export into `head` closes the socket partway through the
            # answer. That is ordinary use of the box, not a fault, and it should not leave
            # a traceback in the log an instructor has to read past.
            self.close_connection = True

    def export(self, fmt):
        """The one weakness on this box: `format` is the name of the file that gets read.

        Two formats have a real export behind them; anything else is treated as the name of
        a file in the export directory, which is the shape a cadet meets again in report,
        template and download parameters. Nothing here resolves the name or checks where it
        lands, so a format that walks out of the directory is answered with that file. The
        404 names the path it tried, which is how a cadet learns the parameter is a path.
        """
        path = os.path.join(EXPORT_DIR, FORMATS.get(fmt, fmt))
        try:
            # A directory answers nothing useful and a fifo or a device would hold this
            # thread until the drill ends, so only regular files are served.
            if not stat.S_ISREG(os.stat(path).st_mode):
                raise OSError('not a regular file')
            with open(path, 'rb') as handle:
                body = handle.read(MAX_EXPORT)
        except (OSError, ValueError):
            return self.reply(404, f'<p>no export at {html.escape(path)}</p>')
        return self.reply(200, body, TYPES.get(fmt, 'text/plain'))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path == '/':
            return self.reply(200, SHELL)
        if parsed.path == '/search':
            term = html.escape(query.get('q', [''])[0])
            return self.reply(200, f'<p>No requests matching <b>{term}</b>.</p>')
        if parsed.path == '/export':
            fmt = query.get('format', [''])[0]
            if not fmt:
                # A bare /export still says only what it always said. The parameter has to
                # be tried before it tells a cadet anything about the filesystem.
                return self.reply(400, '<p>format must be csv</p>')
            return self.export(fmt)
        if parsed.path == '/admin':
            return self.reply(302, '', extra=[('Location', '/?denied=1')])
        if parsed.path == '/robots.txt':
            return self.reply(200, 'User-agent: *\nDisallow: /export\nDisallow: /admin\n', 'text/plain')
        return self.reply(404, '<p>not found</p>')

    def do_POST(self):
        length = min(int(self.headers.get('Content-Length') or 0), 4096)
        form = urllib.parse.parse_qs(self.rfile.read(length).decode('utf-8', 'replace'))
        user = form.get('user', [''])[0]
        password = form.get('password', [''])[0]
        if USERS.get(user) == password:
            # Plainly not random, which is the point: a drill can ask what this is.
            token = 'dXNlcj0=' + user
            return self.reply(200, '<p>Signed in.</p>', extra=[('Set-Cookie', f'session={token}; Path=/')])
        if user in USERS:
            return self.reply(401, '<p>Wrong password for that account.</p>')
        return self.reply(401, '<p>No such account.</p>')

    def do_HEAD(self):
        # Without this every `curl -I` against the box answers 501, which teaches a cadet
        # something true about BaseHTTPRequestHandler and nothing about HTTP.
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('X-Backend', 'qm-app-02')
        self.end_headers()

    def log_message(self, *args):
        pass


def main():
    socketserver.TCPServer.allow_reuse_address = True
    socketserver.ThreadingTCPServer(('0.0.0.0', 80), App).serve_forever()


if __name__ == '__main__':
    main()
