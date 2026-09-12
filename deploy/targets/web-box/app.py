"""section-web-box: one small web application, with the things an HTTP drill asks about.

Everything a cadet needs to practise reading a request and a response is here and nothing
else is: a login that answers differently for a known and an unknown user, a search box that
reflects what it was given, a cookie that is obviously not random, a redirect, a 404 and a
page that is only linked from a comment. It runs on the cadet's own /24 with no route off it.
"""
import html
import http.server
import socketserver
import urllib.parse

USERS = {'jhicks': 'autumn2026', 'm.ross': 'Password1'}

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
        payload = body.encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('X-Backend', 'qm-app-02')
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        if parsed.path == '/':
            return self.reply(200, SHELL)
        if parsed.path == '/search':
            term = html.escape(query.get('q', [''])[0])
            return self.reply(200, f'<p>No requests matching <b>{term}</b>.</p>')
        if parsed.path == '/export':
            if query.get('format', [''])[0] != 'csv':
                return self.reply(400, '<p>format must be csv</p>')
            return self.reply(200, 'id,item,qty\n1,batteries,40\n2,cable,12\n', 'text/csv')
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
