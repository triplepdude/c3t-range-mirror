"""section-git-box: a static site that was deployed straight out of a git checkout.

What a cadet finds, and why each of them is here:
  a site on 80 with no build step and a        the deploy note that explains, in the
    revision stamped into every response         site's own words, why .git is downloadable
  /.git served with the rest of the checkout   `git clone http://.../.git/`, dumb HTTP
  three commits, the last one a deletion       reading history, not the working tree
  a maintenance endpoint named nowhere         a recovered credential is still a credential
    except in the deleted file
  os.path.join on a caller-supplied name       arbitrary file read, as root

Every flag place the catalogue advertises sits outside the document root, so the only way
to one is through the history. Nothing else on this box opens a path it was handed: the
static side refuses a segment it did not expect, because a cadet who can walk out of the
document root with `curl --path-as-is` has skipped the entire lesson.

It runs on the cadet's own /24 with no route off it.
"""
import http.server
import os
import socketserver
import urllib.parse

DOCROOT = '/srv/www/armory'
# The credential the third commit removed from the tree. build_repo.py imports these two
# names rather than repeating them, because a history that hands a cadet a token the
# service rejects is worse than a box with no history at all.
MAINT_HEADER = 'X-Maint-Token'
MAINT_TOKEN = 'arm_maint_7f3c1e9b04d8'
# A support endpoint has no business returning a gigabyte. The container has 256m and the
# read is unbounded otherwise: `file=/dev/zero` would end the drill for everyone on it.
FETCH_LIMIT = 1 << 20

TYPES = {'.html': 'text/html', '.css': 'text/css', '.md': 'text/plain',
         '.txt': 'text/plain', '.env': 'text/plain'}

FORBIDDEN = ('<html><head><title>403 Forbidden</title></head><body>'
             '<h1>403 Forbidden</h1><hr><p>nginx/1.24.0</p></body></html>')
MISSING = ('<html><head><title>404 Not Found</title></head><body>'
           '<h1>404 Not Found</h1><hr><p>nginx/1.24.0</p></body></html>')


def revision():
    """The checked-out commit, read from the checkout the same way a deploy unit reads it.

    It goes out on every response as X-Deploy-Rev. A cadet grabbing headers first sees
    forty hex characters that look like a commit and has a reason to ask where the
    repository is, which is the nudge this box is willing to give.
    """
    try:
        with open(os.path.join(DOCROOT, '.git/refs/heads/main')) as handle:
            return handle.read().strip()[:40] or 'unknown'
    except OSError:
        return 'unknown'


DEPLOY_REV = revision()


class Site(http.server.BaseHTTPRequestHandler):
    server_version = 'nginx/1.24.0'
    sys_version = ''
    # A half-open connection otherwise holds a thread for as long as the container lives,
    # and the runner caps this box at 256 pids.
    timeout = 20

    def reply(self, code, body, kind='text/html'):
        payload = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('X-Deploy-Rev', DEPLOY_REV)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(payload)

    def resolve(self, url_path):
        """A path under the document root, or None. No segment is taken on trust."""
        parts = [part for part in urllib.parse.unquote(url_path).split('/')
                 if part not in ('', '.')]
        if any(part == '..' or '\0' in part for part in parts):
            return None
        return os.path.join(DOCROOT, *parts) if parts else DOCROOT

    def static(self, url_path):
        target = self.resolve(url_path)
        if target is None:
            return self.reply(404, MISSING)
        if os.path.isdir(target):
            index = os.path.join(target, 'index.html')
            if not os.path.isfile(index):
                # autoindex is off, which is how a real docroot answers for /.git and is
                # also the answer that tells a cadet with a wordlist that it is there.
                return self.reply(403, FORBIDDEN)
            target = index
        try:
            with open(target, 'rb') as handle:
                body = handle.read()
        except OSError:
            return self.reply(404, MISSING)
        kind = TYPES.get(os.path.splitext(target)[1], 'text/plain')
        self.reply(200, body, kind)

    def maintenance(self, name):
        if self.headers.get(MAINT_HEADER, '') != MAINT_TOKEN:
            return self.reply(403, 'maintenance token required\n', 'text/plain')
        if not name:
            return self.reply(400, 'file parameter required\n', 'text/plain')
        # The bug, and the one the box exists to teach. os.path.join returns its second
        # argument whole when that argument is absolute, and it normalises nothing, so
        # file=/root/x and file=../../../root/x both land outside the document root. This
        # is what a support endpoint looks like when it is written in a hurry against a
        # caller nobody expected to be hostile; the fix is to resolve the result and
        # refuse anything that is no longer inside the root.
        target = os.path.join(DOCROOT, name)
        try:
            with open(target, 'rb') as handle:
                body = handle.read(FETCH_LIMIT)
        except (OSError, ValueError):
            return self.reply(404, 'no such file\n', 'text/plain')
        self.reply(200, body, 'text/plain')

    def route(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == '/ops/fetch':
            query = urllib.parse.parse_qs(parsed.query)
            return self.maintenance(query.get('file', [''])[0])
        self.static(parsed.path)

    def do_GET(self):
        try:
            self.route()
        except Exception:
            # A handler that raises must not take the listener with it. The runner counts
            # an exited container as a failed instance, and that ends the drill for the
            # cadet who happened to send the request that broke it.
            try:
                self.reply(500, 'internal error\n', 'text/plain')
            except OSError:
                self.close_connection = True

    def do_HEAD(self):
        # Without this every `curl -I` against the box answers 501, which teaches a cadet
        # something true about BaseHTTPRequestHandler and nothing about this box.
        self.do_GET()

    def log_message(self, *args):
        pass


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        # socketserver prints a traceback for every reset connection, and a scan resets
        # plenty. The logs are what an operator reads when a drill is reported broken, so
        # a wall of those would hide the one line that matters.
        pass


def main():
    Server(('0.0.0.0', 80), Site).serve_forever()


if __name__ == '__main__':
    main()
