#!/usr/bin/python3
"""Ridgeline Logistics customer portal. Small, old, and behind the load balancer.

It logs the client address the load balancer passes in X-Forwarded-For, in the combined
format everybody's tools already read. The host lookup under /tools was added for the help
desk and hands its input to a shell, which is the whole of this incident.
"""
import datetime
import http.server
import socketserver
import subprocess
import urllib.parse

LOG = '/var/log/portal/access.log'
PAGES = {
    '/': b'<html><title>Ridgeline Logistics - Customer Portal</title><h1>Customer Portal</h1>'
         b'<form action="/track"><input name="id" placeholder="Tracking number"><button>Track</button></form></html>\n',
    '/status': b'{"service":"portal","status":"ok"}\n',
    '/static/portal.css': b'body{font-family:sans-serif;margin:3rem}\n',
    '/favicon.ico': b'\x00\x00\x01\x00',
    '/robots.txt': b'User-agent: *\nDisallow: /tools/\n',
}


class Portal(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = 'RidgelinePortal/2.3', '', 'HTTP/1.1'

    def log_message(self, *args):
        pass

    def record(self, status, size):
        client = (self.headers.get('X-Forwarded-For') or self.client_address[0]).split(',')[0].strip()
        line = '%s - - [%s] "%s" %d %d "%s" "%s"\n' % (
            client, self.received, self.requestline, status, size, self.headers.get('Referer', '-'),
            self.headers.get('User-Agent', '-'))
        with open(LOG, 'a') as log:
            log.write(line)

    def answer(self, status, body, kind='text/html'):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(body)
        self.record(status, len(body))

    def do_GET(self):
        self.received = datetime.datetime.utcnow().strftime('%d/%b/%Y:%H:%M:%S +0000')
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path in PAGES:
            self.answer(200, PAGES[url.path], 'application/json' if url.path == '/status' else 'text/html')
        elif url.path == '/track':
            number = query.get('id', [''])[0][:40]
            self.answer(200, ('<html><h1>Shipment %s</h1><p>In transit. Last scan: Harbor depot.</p></html>\n'
                              % number).encode())
        elif url.path == '/tools/lookup':
            host = query.get('host', [''])[0]
            try:
                done = subprocess.run('getent hosts ' + host, shell=True, capture_output=True, timeout=20)
                out = done.stdout + done.stderr
            except subprocess.TimeoutExpired:
                out = b'lookup timed out\n'
            self.answer(200, b'<pre>' + out + b'</pre>\n')
        else:
            self.answer(404, b'<html><h1>Not found</h1></html>\n')

    do_HEAD = do_GET


class Threaded(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads, allow_reuse_address = True, True


if __name__ == '__main__':
    Threaded(('0.0.0.0', 8080), Portal).serve_forever()
