"""section-files-box: one HTTP drop share, full of files that lie about what they are.

The whole box is a directory of artefacts and the two ways to ask for them. A cadet pulls
them down with curl and then does the work in their own workspace with file, strings, xxd,
binwalk, exiftool and unzip: an extension that does not match its magic bytes, a picture
with an archive on the end of it, three layers of compression, metadata that names a person
and a tool, and a blob that says nothing until it is carved at the right offset.

The listing and /files are honest about the share and nothing else: /files takes the base
name of what it is given, so it never leaves the drop. /preview does not, and that is the
one weakness on this box - see preview() below. It is not linked from anywhere: the note
that names it is inside the archive stitched onto one of the frames, and the imager's own
access log, carved out of the blob, shows it being used. Every flag place the catalogue
advertises outside the drop itself is reached through it and through nothing else.
"""
import html
import http.server
import os
import stat
import threading
import urllib.parse

SHARE = '/opt/drill/share'
# A flag is a few bytes and the artefacts are a few kilobytes. The cap is what stops one
# request for something large from spending the container's whole 256m.
MAX_READ = 1 << 16
# Connections served at once. Every connection here is a thread and the container is capped
# at 256 pids; past that the interpreter cannot start a thread at all and answers a scan
# with a page of tracebacks instead of a page. The cap is well under the ceiling so that a
# cadet holding sockets open, on purpose or by accident, costs them their own connections
# and not the box.
MAX_WORKERS = 64
# What the listing claims each file is, taken from its name. Every one of these is a claim
# the bytes can disagree with, which is the point of the box.
TYPES = {'.pdf': 'application/pdf', '.png': 'image/png', '.txt': 'text/plain',
         '.log': 'text/plain', '.csv': 'text/csv'}
DEFAULT_TYPE = 'application/octet-stream'

PAGE = """<!doctype html><html><head><title>Imager drop</title></head><body>
<h1>Imager drop</h1>
<p>Frames and telemetry off imager-node-02. Card is copied here as it comes; nothing on
this share has been sorted.</p>
<table>
<tr><th>file</th><th>bytes</th><th>type</th></tr>
%s</table>
<!-- thumbnailer retired 06 SEP, the imager's own handover went into the drop with the frames -->
</body></html>"""


def claimed_type(name):
    return TYPES.get(os.path.splitext(name)[1].lower(), DEFAULT_TYPE)


class Drop(http.server.BaseHTTPRequestHandler):
    server_version = 'nginx/1.22.1'
    sys_version = ''
    # A cadet who opens a connection and walks away must not hold one of the slots above
    # until the drill ends.
    timeout = 15

    def reply(self, code, body, kind='text/html', headers=()):
        payload = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('X-Generated-By', 'c3t-range-imager/2.1')
        for key, value in headers:
            self.send_header(key, value)
        self.end_headers()
        # HEAD gets the same headers and no body, so that `curl -sSI` against any path here
        # answers what a GET would instead of the 501 BaseHTTPRequestHandler would give.
        if self.command != 'HEAD':
            self.wfile.write(payload)

    def listing(self):
        rows = []
        for name in sorted(os.listdir(SHARE)):
            path = os.path.join(SHARE, name)
            if not stat.S_ISREG(os.stat(path).st_mode):
                continue
            rows.append('<tr><td><a href="/files/{0}">{0}</a></td><td>{1}</td><td>{2}</td></tr>\n'
                        .format(html.escape(name), os.path.getsize(path), claimed_type(name)))
        return self.reply(200, PAGE % ''.join(rows))

    def artefact(self, name):
        """The drop, served the way the listing links it.

        The base name is taken and the rest thrown away, so a cadet who tries to walk out
        of the share here gets the file they started in. That is deliberate: one of the two
        download paths on this box is written correctly, and finding out which is the drill.
        """
        path = os.path.join(SHARE, os.path.basename(name))
        try:
            if not stat.S_ISREG(os.stat(path).st_mode):
                raise OSError('not a regular file')
            with open(path, 'rb') as handle:
                body = handle.read(MAX_READ)
        except OSError:
            return self.reply(404, '<p>not in the drop</p>')
        # The type comes off the extension, so the response repeats whatever the file name
        # claims. A cadet who believes the Content-Type here has already made the mistake.
        return self.reply(200, body, claimed_type(path))

    def preview(self, name):
        """The one weakness on this box: the name is used as a path and never resolved.

        The thumbnailer called this with a file name out of the drop, so the drop directory
        is pasted on the front and that is the whole of the checking. A name that climbs out
        of the share is answered with whatever it lands on, which is the shape a cadet meets
        again in every download, report and template parameter they will ever test. The 404
        names the path that was tried, because that is how a cadet learns the parameter is a
        path at all, and only regular files are opened, because a fifo or a device would
        hold this thread until the drill ends.
        """
        path = os.path.join(SHARE, name)
        try:
            if not stat.S_ISREG(os.stat(path).st_mode):
                raise OSError('not a regular file')
            with open(path, 'rb') as handle:
                body = handle.read(MAX_READ)
        except (OSError, ValueError):
            return self.reply(404, f'<p>no preview for {html.escape(path)}</p>')
        return self.reply(200, body, 'text/plain')

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if parsed.path in ('/', '/index.html'):
                return self.listing()
            if parsed.path.startswith('/files/'):
                return self.artefact(urllib.parse.unquote(parsed.path[len('/files/'):]))
            if parsed.path == '/preview':
                name = query.get('name', [''])[0]
                if not name:
                    # A bare /preview says only what it always said. The parameter has to be
                    # tried before the box tells a cadet anything about its filesystem.
                    return self.reply(400, '<p>preview needs a name</p>')
                return self.preview(name)
            return self.reply(404, '<p>not found</p>')
        except Exception:
            # An instance that dies is a cadet's night over, so a handler that raises loses
            # its own request and nothing else. Nothing on this box is worth a traceback.
            return self.reply(500, '<p>imager error</p>')

    do_HEAD = do_GET

    def log_message(self, *args):
        pass

    def handle_one_request(self):
        # A dropped or half-open connection is normal on a range and is not an event worth
        # a stack trace in the log a Section Leader reads when a drill goes wrong.
        try:
            super().handle_one_request()
        except OSError:
            self.close_connection = True


class Server(http.server.ThreadingHTTPServer):
    def process_request(self, request, client_address):
        if threading.active_count() > MAX_WORKERS:
            # Dropped, not queued: a cadet who has filled the box with half-open sockets
            # gets a closed connection back, which is a true answer and costs nothing.
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def handle_error(self, request, client_address):
        # A reset, a half-open socket and a connection refused at the cap are all normal on
        # a range. None of them is worth a stack trace in the log a Section Leader reads
        # when a drill has actually gone wrong.
        pass


def main():
    server = Server(('0.0.0.0', 80), Drop)
    # serve_forever only returns when something asks it to and nothing here ever does. The
    # loop is for the case it returns anyway: the runner counts an exited container as a
    # failed instance, so this process does not get to stop while the drill is running.
    while True:
        try:
            server.serve_forever()
        except OSError:
            continue


if __name__ == '__main__':
    main()
