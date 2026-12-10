"""The pivoting lab's three hosts, from one program: `lab.py jump`, `lab.py app`, `lab.py vault`.

What a cadet is given is an SSH account on a jump host. Behind it are two hosts that will not
answer the cadet's workspace at all:

    workspace .10 ---> jump .20 ---> app .21 ---> vault .22

    jump   sshd on 22, open to the cadet. A status page on 127.0.0.1:8081 and nowhere else.
           Nothing on 9000, where app's agent keeps trying to check in.
    app    sshd on 22 and the intranet on 8080, for jump. An ops console on 9090 for jump,
           which jump's sshd will not forward to. Telemetry on udp/5140, for jump.
    vault  one service on 7443. jump and app may connect; it serves app and nobody else.

HOW THE INSIDE IS KEPT INSIDE. The runner puts all three on the cadet's one flat /24, beside
the workspace, with no firewall between them and no capability with which to make one. So
each inside listener carries its own: a classic BPF socket filter that keeps a packet only
when its source address is on that listener's list. The kernel runs it on the SYN, before the
handshake, so a host that is not on the list gets no answer at all. To a scan from the
workspace the port is filtered, as it would be behind a packet filter, while every port with
no listener still answers with a reset. Attaching a socket filter takes no capability.

The limit of it: this is filtering by source address on one Ethernet segment, and a workspace
holds NET_RAW. A cadet who poisons ARP can be "jump" to app. That is a different lesson from
tonight's, and nothing a container without NET_ADMIN can do will stop it.

WHERE THE FLAGS ARE. The runner plants every flag in one service, the first one: jump, under
/opt/lab/flags. The cadet has a shell on jump, so that directory is root's alone. jump pushes
the flags inward over the two ports the inside already opens to it, sealed with a key that is
in the image and readable only by root, so that a host which merely answers to app's address
learns nothing from being sent them. Nothing is read at start-up: the runner plants a moment
after the box is healthy, and a flag that has not arrived yet is answered "still starting".
"""
import ctypes
import hashlib
import hmac
import http.client
import http.server
import json
import os
import pwd
import secrets
import signal
import socket
import socketserver
import struct
import subprocess
import sys
import threading
import time

LAB = '/opt/lab'
FLAGS = LAB + '/flags'
ACCOUNT = 'analyst'
SSHD, SSHD_CONFIG = '/usr/sbin/sshd', '/etc/ssh/sshd_config'
STATUS, INTRANET, OPS, TELEMETRY, VAULT, CALLBACK = 8081, 8080, 9090, 5140, 7443, 9000
SYNC = '/.lab/sync'
# Which of the planted flags each inside host hands out, and the port jump delivers them on.
HANDS_OUT = {'app': (INTRANET, ('intranet', 'byname', 'callback', 'ops', 'telemetry')),
             'vault': (VAULT, ('vault',))}
STARTING = 'Your box is still starting. Ask again in a few seconds.\n'
MISSING = 'No such page. GET / lists what there is.\n'

# The two facts a banner gives away. lab.yml accepts exactly these for tasks 1 and 4.
ASSET_TAG = 'JH-0417'
BUILD = 'larkspur-22'


# ---------------------------------------------------------------------------------------
# The fence: who a listener will hear from.

SO_ATTACH_FILTER = 26
IP_HEADER = -0x100000             # SKF_NET_OFF: an offset from here is into the IP header
LOOPBACK = '127.0.0.0/8'


def admit(sock, sources):
    """Let `sock` hear from these IPv4 sources, and from nobody else.

    `sources` is addresses, and LOOPBACK for the whole of 127.0.0.0/8. The program is: load
    the packet's source address; if it equals a listed address, keep the packet; if loopback
    is listed and the top byte is 127, keep it; otherwise drop it. A listening socket's
    filter is run on the SYN and is inherited by the connections it accepts.
    """
    listed = [struct.unpack('!I', socket.inet_aton(source))[0] for source in sources if source != LOOPBACK]
    loopback = LOOPBACK in sources
    after = 3 if loopback else 1                    # instructions between the address tests and "keep"
    code = [(0x20, 0, 0, IP_HEADER + 12)]           # A = source address
    for left, address in zip(range(len(listed) - 1, -1, -1), listed):
        code.append((0x15, left + after, 0, address))           # A == address: jump to "keep"
    if loopback:
        code += [(0x54, 0, 0, 0xff000000),          # A &= 255.0.0.0
                 (0x15, 1, 0, 0x7f000000)]          # A == 127.0.0.0: jump to "keep"
    code += [(0x06, 0, 0, 0),                       # drop
             (0x06, 0, 0, 0xffffffff)]              # keep, all of it
    program = b''.join(struct.pack('HBBI', op, yes, no, value & 0xffffffff) for op, yes, no, value in code)
    held = ctypes.create_string_buffer(program, len(program))
    sock.setsockopt(socket.SOL_SOCKET, SO_ATTACH_FILTER,
                    struct.pack('HL', len(code), ctypes.addressof(held)))


def listening(port, sources=None, host='0.0.0.0'):
    """A bound, listening TCP socket. With `sources`, one that only they can reach."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    if sources is not None:
        admit(sock, sources)       # before listen(): the port is never open to everybody, even briefly
    sock.listen(64)
    return sock


# ---------------------------------------------------------------------------------------
# The flags: files on jump, and what jump has delivered everywhere else.

HELD = {}


def planted(name):
    """jump only: a flag as the runner wrote it, or '' if it has not been written yet."""
    try:
        with open(os.path.join(FLAGS, name)) as handle:
            return handle.read().strip()
    except OSError:
        return ''


def keystream(key, nonce, length):
    out, block = b'', 0
    while len(out) < length:
        out += hmac.new(key, b'stream' + nonce + block.to_bytes(4, 'big'), hashlib.sha256).digest()
        block += 1
    return out[:length]


def seal(key, flags):
    """Flags for the wire: nonce, tag, then the JSON under a keystream. Standard library only."""
    plain = json.dumps(flags).encode()
    nonce = secrets.token_bytes(16)
    body = bytes(a ^ b for a, b in zip(plain, keystream(key, nonce, len(plain))))
    return nonce + hmac.new(key, b'tag' + nonce + body, hashlib.sha256).digest() + body


def unseal(key, blob):
    """The flags in a sealed message, or None if it was not sealed with this image's key."""
    nonce, tag, body = blob[:16], blob[16:48], blob[48:]
    if len(blob) <= 48 or not hmac.compare_digest(
            tag, hmac.new(key, b'tag' + nonce + body, hashlib.sha256).digest()):
        return None
    try:
        flags = json.loads(bytes(a ^ b for a, b in zip(body, keystream(key, nonce, len(body)))))
    except ValueError:
        return None
    return flags if isinstance(flags, dict) else None


def deliver(key, peers):
    """jump: hand the inside its flags, and keep handing them.

    Once a second until both hosts have everything, then every fifteen. It never stops,
    because it costs nothing and it means an inside host that was slow to start, or that a
    cadet managed to confuse, is put right without anybody resetting the box.
    """
    while True:
        complete = True
        for host, (port, names) in HANDS_OUT.items():
            flags = {name: planted(name) for name in names}
            flags = {name: flag for name, flag in flags.items() if flag}
            complete = complete and len(flags) == len(names)
            if not flags:
                continue
            try:
                link = http.client.HTTPConnection(peers[host], port, timeout=3)
                link.request('POST', SYNC, body=seal(key, flags),
                             headers={'Content-Type': 'application/octet-stream'})
                complete = complete and link.getresponse().status == 204
                link.close()
            except (OSError, http.client.HTTPException):
                complete = False
        time.sleep(15 if complete else 1)


# ---------------------------------------------------------------------------------------
# Small web servers that expect to be scanned.

class Site(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """An HTTP server on a socket that is already bound, filtered and listening.

    Forty-eight requests at once and no more: a scan that opens every port it finds a
    thousand times over is turned away at the door instead of becoming a thousand threads.
    """
    daemon_threads = True

    def __init__(self, sock, pages, **facts):
        super().__init__(sock.getsockname(), pages, bind_and_activate=False)
        self.socket.close()
        self.socket = sock
        self.slots = threading.BoundedSemaphore(48)
        self.facts = facts

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:                                      # noqa: BLE001  no thread to be had
            self.slots.release()
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass                                                   # a scanner hung up; that is not news


class Pages(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = 'records-office/1.0', '', 'HTTP/1.1'
    timeout = 10                                               # an idle connection is dropped

    def log_message(self, *args):
        pass

    def say(self, status, text):
        body = text.encode()
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()                                          # the same answer, and say() leaves the body off

    def flag(self, name, preface=''):
        """A flag this host hands out, or 503 while it has not arrived."""
        held = planted(name) if self.server.facts.get('planted') else HELD.get(name, '')
        if held:
            self.say(200, preface + held + '\n')
        else:
            self.say(503, STARTING)

    def page(self):
        return self.path.split('?', 1)[0]

    def do_POST(self):
        """Flags from jump, and only from jump, and only if they were sealed with our key.

        Anything else gets the same 404 as any other page that is not here, so there is
        nothing on this path for a cadet to find and nothing to tell them it exists.
        """
        facts = self.server.facts
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = 0
        if (self.page() == SYNC and facts.get('key') and 48 < length <= 4096
                and self.client_address[0] == facts['peers']['jump']):
            flags = unseal(facts['key'], self.rfile.read(length))
            if flags is not None:
                HELD.update({str(name): str(flag) for name, flag in flags.items()})
                self.send_response(204)
                self.send_header('Content-Length', '0')
                self.send_header('Connection', 'close')
                self.end_headers()
                return
        self.say(404, MISSING)


class Status(Pages):
    """jump, on 127.0.0.1 only: the page the first forward of the night is pointed at."""

    def do_GET(self):
        if self.page() in ('/', '/index.html'):
            self.say(200, 'jump host status page\n\n'
                          '  This page listens on 127.0.0.1 and nowhere else, so the only way to it\n'
                          '  from another machine is a forward that ends on this host.\n\n'
                          '  sshd      up; forwarding on, to a short list of destinations\n'
                          '  app       reachable from here\n'
                          '  vault     reachable from here; it will not serve this host\n\n'
                          '  GET /flag    your flag for reaching a loopback port\n')
        elif self.page() == '/flag':
            self.flag('loopback')
        else:
            self.say(404, MISSING)


class Intranet(Pages):
    """app, port 8080, for jump: the office intranet."""

    def do_GET(self):
        asked = (self.headers.get('Host') or '').strip().lower()[:80]
        page = self.page()
        if page in ('/', '/index.html'):
            self.say(200, 'Records office intranet (host app)\n\n'
                          f'  You are {self.client_address[0]}, and you asked for http://{asked}{page}\n\n'
                          '  GET /flag     your flag for reaching the intranet\n'
                          '  GET /staff    the staff page. It answers to this site\'s own name and\n'
                          f'                no other: http://app:{INTRANET}/staff\n'
                          '  GET /agent    what the check-in agent on this host is doing\n')
        elif page == '/flag':
            self.flag('intranet')
        elif page == '/staff':
            # A port forward changes the address a client types, and so the Host header it
            # sends. A SOCKS proxy that resolves names at the far end does not. Half the
            # internal sites a cadet will ever pivot to behave like this one.
            if asked in (f'app:{INTRANET}', 'app'):
                self.flag('byname', f'Staff page, served to a request for http://app:{INTRANET}/staff\n\n')
            else:
                self.say(421, 'This page answers to the site\'s own name and no other.\n\n'
                              f'  you asked for    http://{asked}/staff\n'
                              f'  it is served at  http://app:{INTRANET}/staff\n\n'
                              'A port forward makes you type a different address, and the site can\n'
                              'tell. A SOCKS proxy that looks names up at the far end lets you type\n'
                              'the real one.\n')
        elif page == '/agent':
            agent = self.server.facts['agent']
            when = 'not yet' if agent['at'] is None else f"{int(time.monotonic() - agent['at'])} s ago"
            self.say(200, 'check-in agent on app\n\n'
                          f'  every 5 seconds    POST http://jump:{CALLBACK}/checkin\n'
                          f"  last attempt       {when}\n"
                          f"  what happened      {agent['result']}\n"
                          f"  check-ins sent     {agent['sent']}\n")
        else:
            self.say(404, MISSING)


class Ops(Pages):
    """app, port 9090, for jump alone - not even for app itself - and not on jump's forward list."""

    def do_GET(self):
        if self.page() in ('/', '/index.html'):
            self.say(200, 'ops console (host app)\n\n'
                          '  This port answers the jump host and nothing else, and the jump host\'s\n'
                          '  sshd will not open a forward to it. You carried your own way in.\n\n'
                          '  GET /flag    your flag\n')
        elif self.page() == '/flag':
            self.flag('ops')
        else:
            self.say(404, MISSING)


class Vault(Pages):
    """vault, port 7443. jump may connect, so a scan through it finds the door. Only app is served."""

    def do_GET(self):
        peers, peer = self.server.facts['peers'], self.client_address[0]
        if peer != peers['app']:
            who = 'the jump host' if peer == peers['jump'] else peer
            self.say(403, 'vault: refused.\n\n'
                          f"  This vault serves app ({peers['app']}) and nobody else.\n"
                          f'  You are {who} ({peer}).\n\n'
                          'Ask again from app.\n')
        elif self.page() in ('/', '/index.html'):
            self.say(200, 'vault\n\n  You are app, so you are served.\n\n  GET /flag    what is kept here\n')
        elif self.page() == '/flag':
            self.flag('vault')
        else:
            self.say(404, MISSING)


def serve(site):
    threading.Thread(target=site.serve_forever, daemon=True).start()
    return site


def background(work, *args):
    """Run `work` on a thread for as long as the box lives.

    Each of these is a loop with no way out. If one ever raises all the same, it is started
    again a second later: a box whose ssh door or check-in agent has quietly died is a cadet
    stuck on a task that cannot be done, with nothing on their screen to say why.
    """
    def keep():
        while True:
            try:
                work(*args)
            except Exception as problem:                       # noqa: BLE001
                print(f'lab: {work.__name__} stopped ({problem!r}); starting it again', file=sys.stderr)
            time.sleep(1)
    threading.Thread(target=keep, daemon=True).start()


# ---------------------------------------------------------------------------------------
# app's two small services that are not web pages.

def telemetry(sock, peers):
    """udp/5140: one word in, one line back, for jump and nobody else.

    Nothing SSH offers carries a datagram, which is the point of the last task. A packet
    from anywhere else is read and dropped without a reply, as a filter would leave it.
    """
    while True:
        try:
            data, sender = sock.recvfrom(512)
        except OSError:
            continue
        if sender[0] != peers['jump']:
            continue
        if data.strip().lower() == b'flag':
            reply = (HELD.get('telemetry') + '\n') if HELD.get('telemetry') else STARTING
        else:
            reply = 'telemetry (host app): send the word flag\n'
        try:
            sock.sendto(reply.encode(), sender)
        except OSError:
            pass


def checkins(peers, agent):
    """The agent that still reports to a collector nobody runs any more.

    Every five seconds it posts a check-in to jump:9000. Nothing listens there until a cadet
    makes jump listen with a remote forward, and then the post - and the flag in it - comes
    out in their workspace. What happened to the last one is on the intranet at /agent, which
    is how a cadet tells "refused" (no listener that app can reach) from "sent".
    """
    while True:
        time.sleep(5)
        flag = HELD.get('callback')
        if not flag:
            continue
        body = f'host=app&status=ok&token={flag}\n'.encode()
        request = (f'POST /checkin HTTP/1.1\r\nHost: jump:{CALLBACK}\r\nUser-Agent: checkin-agent/1.4\r\n'
                   'Content-Type: application/x-www-form-urlencoded\r\n'
                   f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode() + body
        try:
            with socket.create_connection((peers['jump'], CALLBACK), timeout=3) as link:
                link.sendall(request)
                link.settimeout(2)
                try:
                    answer = link.recv(256)
                except socket.timeout:
                    answer = None
            agent['sent'] += 1
            if answer is None:
                result = 'sent; the far end took it and said nothing'
            elif answer:
                result = 'sent; the far end answered'
            else:
                result = 'sent; the far end closed the connection'
        except ConnectionRefusedError:
            result = f'connection refused: nothing that app can reach is listening on jump:{CALLBACK}'
        except (ConnectionResetError, BrokenPipeError):
            result = f'reset: jump:{CALLBACK} took the connection and nothing behind it was listening'
        except OSError as problem:
            result = f'failed: {problem.strerror or problem}'
        agent.update(at=time.monotonic(), result=result)


# ---------------------------------------------------------------------------------------
# sshd: the real one, twice.

LIVE, LIVE_LOCK = set(), threading.Lock()
PATH = {'PATH': '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'}

COMMON = f'''# Written by the lab when this host starts.
AddressFamily inet
HostKey /etc/ssh/ssh_host_ed25519_key
HostKey /etc/ssh/ssh_host_rsa_key
PermitRootLogin no
AllowUsers {ACCOUNT}
PasswordAuthentication yes
PubkeyAuthentication yes
KbdInteractiveAuthentication no
UsePAM no
UseDNS no
PrintMotd yes
PrintLastLog no
X11Forwarding no
PermitTunnel no
LoginGraceTime 60
MaxSessions 16
MaxStartups 30:30:100
ClientAliveInterval 60
ClientAliveCountMax 3
Subsystem sftp internal-sftp
'''


def jump_config(peers):
    """jump's sshd: forwarding on, and only to the destinations a bastion has a reason to open.

    The list is what makes chisel worth carrying in: app's ops console is not on it, so no
    -L and no -D through this sshd reaches it, and a cadet's own binary on this host does.
    sshd compares what the client asked for with these entries as text, so each destination
    is here by name and by address. vault is any port, so that the list does not print the
    answer to "which port does vault listen on" and a scan through the proxy still finds it.
    """
    allowed = [f'127.0.0.1:{STATUS}', f'localhost:{STATUS}']
    for host, port in (('app', INTRANET), ('app', 22), ('vault', '*')):
        allowed += [f'{host}:{port}', f'{peers[host]}:{port}']
    return COMMON + f'''
# This host is a bastion. It relays for the office and for nothing else.
AllowTcpForwarding yes
# A remote forward may listen on the address the client asks for.
GatewayPorts clientspecified
# Local and dynamic forwards may open these destinations, and no others.
PermitOpen {' '.join(allowed)}
'''


def app_config():
    return COMMON + '''
AllowTcpForwarding yes
GatewayPorts no
'''


def sshd_checked(config):
    """Write sshd's configuration and have sshd itself say it is valid, or stop the box here."""
    with open(SSHD_CONFIG, 'w') as handle:
        handle.write(config)
    os.chmod(SSHD_CONFIG, 0o644)                 # any account may read it; one task depends on that
    os.makedirs('/run/sshd', mode=0o755, exist_ok=True)
    check = subprocess.run([SSHD, '-t', '-f', SSHD_CONFIG], capture_output=True, text=True)
    if check.returncode:
        raise SystemExit(f'sshd refuses its configuration: {check.stderr.strip()}')


def sshd_daemon():
    """jump: sshd in the foreground, logging to this container's log."""
    return os.posix_spawn(SSHD, [SSHD, '-D', '-e', '-f', SSHD_CONFIG], PATH)


def sshd_sessions(sock):
    """app: an sshd of its own (`sshd -i`) for every connection the fence lets through.

    sshd makes its own listening socket and there is no way to hand it one with a filter on
    it. So this listens, behind the fence, and gives each accepted connection to an sshd run
    the way inetd would run it. It is the same sshd with the same configuration file; what it
    loses is MaxStartups, and the ceiling below stands in for that.
    """
    while True:
        try:
            link, _ = sock.accept()
        except OSError:
            continue
        try:
            with LIVE_LOCK:                      # held across the spawn, so the reaper cannot
                if len(LIVE) < 24:               # forget a child before it has been written down
                    LIVE.add(os.posix_spawn(
                        SSHD, [SSHD, '-i', '-e', '-f', SSHD_CONFIG], PATH,
                        file_actions=[(os.POSIX_SPAWN_DUP2, link.fileno(), 0),
                                      (os.POSIX_SPAWN_DUP2, link.fileno(), 1)]))
        except OSError:
            pass
        finally:
            link.close()


def reap(daemon=None):
    """What PID 1 owes the container: collect every child that exits, for as long as it runs.

    That is each sshd session on app, sshd itself on jump (started again if it ever stops),
    and whatever a cadet left running with nohup, which becomes ours when its shell goes.
    """
    while True:
        try:
            pid, _ = os.waitpid(-1, 0)
        except ChildProcessError:
            time.sleep(1)
            continue
        with LIVE_LOCK:
            LIVE.discard(pid)
        if daemon is not None and pid == daemon:
            time.sleep(1)
            daemon = sshd_daemon()


# ---------------------------------------------------------------------------------------
# What a cadet reads on the hosts they can log in to.

def banner(text):
    with open('/etc/motd', 'w') as handle:
        handle.write(text)


def note(name, text):
    home = pwd.getpwnam(ACCOUNT)
    path = os.path.join(home.pw_dir, name)
    with open(path, 'w') as handle:
        handle.write(text)
    os.chown(path, home.pw_uid, home.pw_gid)


def jump_banner(peers):
    return f'''
  jump - bastion for the records office              asset tag: {ASSET_TAG}

  This host relays traffic and does nothing else. There are no tools on it.

  Inside, reachable from this host and not from your workspace:
    app     {peers['app']:<14} intranet on tcp/{INTRANET}; ssh for this same account
    vault   {peers['vault']:<14} serves app and nobody else

  On this host, listening on loopback only:
    status page    http://127.0.0.1:{STATUS}/

  The last administrator's notes are in ~/handover.txt

'''


HANDOVER = f'''Handover notes for whoever has the jump host next
=================================================

1. Forwarding. sshd on this host opens forwards to the destinations the office
   needs and refuses every other: the status page here, app's intranet and its
   ssh, and vault. The list is in /etc/ssh/sshd_config, which anybody can read.

2. app also runs an ops console, on a third TCP port. It answers this host and
   nothing else, and it is left off the list above on purpose. If you need it
   you will have to bring your own way of getting there from here.

3. app's check-in agent still posts to this host on tcp/{CALLBACK} every few
   seconds. The collector that used to listen there is gone, so the agent is
   refused, and nobody has turned it off. http://app:{INTRANET}/agent shows
   what it last saw.

4. app answers telemetry on udp/{TELEMETRY}, to this host only. Send it the word
   flag and it sends one line back.

5. python and perl on this host are root's alone, and there is no curl, nc or
   nmap. Tools live on your own machine. This host carries their traffic.
'''


def app_banner(peers):
    return f'''
  app - records office intranet                      build: {BUILD}

  You came in through the jump host. Nothing else can reach this host's ssh.
  vault ({peers['vault']}) serves this host and nobody else.
  There are no tools here either.

'''


# ---------------------------------------------------------------------------------------
# The three roles.

def jump(peers, key):
    banner(jump_banner(peers))
    note('handover.txt', HANDOVER)
    sshd_checked(jump_config(peers))
    serve(Site(listening(STATUS, host='127.0.0.1'), Status, planted=True))
    daemon = sshd_daemon()
    background(deliver, key, peers)
    deadline = time.monotonic() + 15
    while True:                                  # ready means sshd answers, not that it was started
        try:
            socket.create_connection(('127.0.0.1', 22), timeout=1).close()
            break
        except OSError:
            if time.monotonic() > deadline:
                raise SystemExit('sshd did not start listening on port 22')
            time.sleep(0.1)
    ready()
    reap(daemon)


def app(peers, key):
    banner(app_banner(peers))
    sshd_checked(app_config())
    agent = {'at': None, 'result': 'nothing yet', 'sent': 0}
    trusted = [peers['jump'], peers['app'], LOOPBACK]          # jump, and this host talking to itself
    door = listening(22, trusted)
    serve(Site(listening(INTRANET, trusted), Intranet, peers=peers, key=key, agent=agent))
    serve(Site(listening(OPS, [peers['jump']]), Ops))          # jump alone: see Ops
    datagrams = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    datagrams.bind(('0.0.0.0', TELEMETRY))
    background(telemetry, datagrams, peers)
    background(checkins, peers, agent)
    background(sshd_sessions, door)
    ready()
    reap()


def vault(peers, key):
    serve(Site(listening(VAULT, [peers['jump'], peers['app']]), Vault, peers=peers, key=key))
    ready()
    reap()


def ready():
    """Every port this host owns is bound. The image's health check looks for this file."""
    open('/tmp/ready', 'w').close()


def quick_failures():
    """Make a name that does not exist fail in a second instead of ten.

    A box can look up the names on its own network and nothing else: every other question
    goes to a resolver address that never answers. A cadet who mistypes a host name in a
    forward would otherwise wait out two five-second timeouts on every attempt before being
    told. Best effort; the box works without it.
    """
    try:
        with open('/etc/resolv.conf') as handle:
            lines = [line for line in handle.read().splitlines() if not line.startswith('options')]
        with open('/etc/resolv.conf', 'w') as handle:
            handle.write('\n'.join(lines + ['options timeout:1 attempts:1']) + '\n')
    except OSError:
        pass


def main():
    roles = {'jump': jump, 'app': app, 'vault': vault}
    if len(sys.argv) != 2 or sys.argv[1] not in roles:
        raise SystemExit('usage: lab.py jump|app|vault')
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    # The runner writes every service's address into /etc/hosts before it starts the first
    # one, so the names resolve whether or not the hosts they belong to are up yet.
    peers = {name: socket.gethostbyname(name) for name in roles}
    with open(LAB + '/key') as handle:
        key = handle.read().strip().encode()
    quick_failures()
    roles[sys.argv[1]](peers, key)


if __name__ == '__main__':
    main()
