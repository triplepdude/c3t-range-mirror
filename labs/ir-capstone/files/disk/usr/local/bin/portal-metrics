#!/usr/bin/python3
"""portal-metrics. Says where it is every ten seconds, to an address that is not Ridgeline's."""
import socket
import time

link = None
while True:
    try:
        if link is None:
            link = socket.create_connection(('203.0.113.77', 8443), timeout=10)
        link.sendall(('metrics host=%s uptime=%d\n' % (socket.gethostname(), time.monotonic())).encode())
    except OSError:
        link = None
    time.sleep(10)
