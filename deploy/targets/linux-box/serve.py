"""The services on section-linux-box. Deliberately small and deliberately noisy.

Three listeners with real banners, because the first thing a drill asks a cadet to do is
find out what is running and what version it claims to be. Nothing here reaches off the
container: it binds, it answers, and the runner has already put it on the cadet's own /24
with no route anywhere else.
"""
import http.server
import socket
import socketserver
import threading

BANNERS = {
    22: b'SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.4\r\n',
    9001: b'220 drill-relay ESMTP Postfix (Ubuntu)\r\n',
}


class Page(http.server.BaseHTTPRequestHandler):
    server_version = 'nginx/1.18.0'
    sys_version = ''

    def do_GET(self):
        body = (b'<html><head><title>drill host</title></head><body>'
                b'<h1>It works</h1><p>internal tooling, nothing to see</p>'
                b'<!-- staging notes moved to /notes.txt -->'
                b'</body></html>')
        if self.path == '/notes.txt':
            body = (b'moved the old service to 9001\n'
                    b'reminder: audit the suid list again\n')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html' if self.path != '/notes.txt' else 'text/plain')
        self.send_header('X-Powered-By', 'drill-host/1.4')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        # BaseHTTPRequestHandler answers 501 to anything it has no do_ method for, and
        # `curl -sSI` is the first thing a banner-grabbing drill reaches for.
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.send_header('X-Powered-By', 'drill-host/1.4')
        self.end_headers()

    def log_message(self, *args):
        pass


def banner(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(('0.0.0.0', port))
        listener.listen(8)
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                continue
            with connection:
                try:
                    connection.sendall(BANNERS[port])
                except OSError:
                    pass


def main():
    for port in BANNERS:
        threading.Thread(target=banner, args=(port,), daemon=True).start()
    socketserver.TCPServer.allow_reuse_address = True
    for port in (80, 8080):
        server = socketserver.ThreadingTCPServer(('0.0.0.0', port), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Event().wait()


if __name__ == '__main__':
    main()
