#!/usr/bin/env python3
"""The far end of the incident: serves the dropper and listens for the beacon. Lives in the
container that runs the VM, on an address that exists only there."""
import http.server
import socket
import socketserver
import threading

ADDRESS = '203.0.113.77'


class Files(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory='/work/serve', **kwargs)


def beacons():
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((ADDRESS, 4444))
    listener.listen(4)
    while True:
        connection, peer = listener.accept()
        print('beacon from', peer, flush=True)

        def read(conn=connection):
            while conn.recv(4096):
                pass
        threading.Thread(target=read, daemon=True).start()


threading.Thread(target=beacons, daemon=True).start()
socketserver.TCPServer.allow_reuse_address = True
http.server.ThreadingHTTPServer((ADDRESS, 8000), Files).serve_forever()
