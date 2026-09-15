"""section-hardening-box: the host a cadet audits instead of breaking into.

A posture agent on 9100 publishes this machine's own configuration the way a compliance
scanner expects to find it, and a maintenance page on 80 says where the agent is. Almost
nothing in the inventory is invented for the drill: the modes, owners, accounts, cron lines
and sshd directives it prints are stat'd and read when the request arrives, so a cadet who
retrieves a file can hold it against what the report claimed. The two things that are not
read live - the operating system release and the package list - are named as a previous
collection, because a scanner that pretends a cached fact is a current one is teaching the
wrong habit.

What it publishes is wrong in ways that have names, and two of those are the way in. The
effective-configuration dump redacts by a denylist that does not cover `auditor_token`, and
the evidence endpoint joins the path it is handed onto the evidence root without checking
where the join landed. A cadet who reads the output they already have gets the token, and
the token gets them any file on the box. They never get a shell, and the drill does not need
them to have one: the finding is the answer, and the file read is how they prove it.
"""
import http.server
import json
import os
import socket
import socketserver
import stat
import threading
import time
import urllib.parse

try:
    import grp
    import pwd
except ImportError:  # pragma: no cover - this box only ever runs on Linux
    grp = pwd = None

AGENT_VERSION = '1.4.2'
CONFIG_FILE = '/etc/posture/agent.conf'
EVIDENCE_ROOT = '/var/lib/posture/evidence'
PACKAGE_LIST = '/var/lib/posture/packages.list'
CRON_DIR = '/etc/cron.d'
SUDO_DIR = '/etc/sudoers.d'
SSHD_CONFIG = '/etc/ssh/sshd_config'
OS_RELEASE = 'Ubuntu 16.04.7 LTS (xenial)'

# A flag is a few bytes and the files worth reading on this box are a few kilobytes. The cap
# is what stops one request for a large file from spending the container's whole 256m.
MAX_EVIDENCE = 1 << 20

# The paths the collection reports modes for. A watchlist rather than a walk of the whole
# filesystem, because the point is a short table a cadet can read line by line and say which
# rows are wrong. Two of them are correct on purpose - /etc/shadow and the evidence root -
# so that "everything here is wrong" is not a winning answer.
WATCHED = ('/etc/posture/agent.conf', '/etc/ssh/sshd_config', '/etc/shadow',
           '/etc/cron.d/maint-rotate', '/etc/sudoers.d/maint',
           '/usr/local/bin/rotate-evidence.sh', '/srv/maint',
           '/var/lib/posture/evidence', '/opt/drill/flags', '/root')

# What the box actually binds, named once so the inventory cannot drift from the listeners.
# The versions are the ones the package inventory reports and the ones the banners claim,
# which is deliberate: a cadet who cross-checks the two should find them agreeing.
SERVICES = (
    {'port': 22, 'service': 'ssh', 'product': 'OpenSSH 7.2p2', 'exposure': 'network'},
    {'port': 80, 'service': 'http', 'product': 'nginx 1.10.3', 'exposure': 'network'},
    {'port': 9100, 'service': 'posture-agent', 'product': 'posture-agent ' + AGENT_VERSION,
     'exposure': 'network'},
)

SSH_BANNER = b'SSH-2.0-OpenSSH_7.2p2 Ubuntu-4ubuntu2.10\r\n'

INDEX = """posture-agent {version} on {host}
Read-only collection endpoint. The installation auditor reads this host through it.

  GET /inventory            host inventory as JSON
  GET /inventory?section=   one section only
  GET /evidence?path=NAME   a collected file, named relative to the evidence root
                            requires header: X-Audit-Token

Sections: host services accounts permissions scheduled sudo ssh packages agent
"""

CONSOLE = """<!doctype html><html><head><title>maint-01</title></head><body>
<h1>maint-01</h1>
<p>Installation maintenance host. Accounts and scheduled work are managed by the
maintenance section; requests go through the section, not through this page.</p>
<p>Host posture is collected locally. The auditor reads the collection from the agent on
port 9100; this page does not proxy it.</p>
<p>The controls this host is accredited against: <a href="/baseline.txt">baseline.txt</a></p>
</body></html>"""

# The baseline exists so a drill can be graded on findings rather than on a flag. Each line
# is a control a cadet can hold the inventory against and say pass or fail, and every one of
# them fails somewhere on this box. The identifiers are the usual access-control,
# configuration-management and system-integrity families, written out in plain words rather
# than quoted, because a cadet arguing about wording is not learning anything.
BASELINE = """Installation baseline, local extract. Controls a maintenance host is
accredited against. Reviewed annually; last review 2025-11-04.

  AC-3   A file holding a credential is readable only by the account that uses it.
  AC-6   A service account runs with no interactive shell and no more rights than its work.
  IA-5   Remote administrative login does not use a reusable password.
  CM-6   A scheduled job runs as the least privileged account that can do the work, and
         nothing it executes is writable by anyone but the account that owns the job.
  CM-7   A management endpoint is authenticated, and only the endpoints in the service
         documentation are reachable.
  SI-2   Installed software is a version the vendor still supports.
"""


def read_text(path):
    """A file as text, or empty. Nothing in a collection is worth an exception."""
    try:
        with open(path, 'r', errors='replace') as handle:
            return handle.read()
    except OSError:
        return ''


def read_config():
    """The agent's own configuration, parsed again on every request.

    Re-read rather than cached at start because this same file is what /evidence hands back.
    A cadet comparing the dump with the file should be comparing what is on disk now, not a
    snapshot from whenever the container came up.
    """
    found = {}
    for line in read_text(CONFIG_FILE).splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, _, value = line.partition('=')
        found[key.strip()] = value.strip()
    return found


def masked(config):
    """The effective configuration as /config prints it.

    The redaction is a denylist, and the denylist is `mask_keys` out of the same file, so a
    cadet sees the rule and the values it was applied to in one response. Two credentials
    match the rule and one does not, which is the whole failure mode of deciding what is a
    secret by the spelling of its name.
    """
    rules = [word.strip().lower() for word in config.get('mask_keys', '').split(',') if word.strip()]
    return {key: ('********' if any(rule in key.lower() for rule in rules) else value)
            for key, value in config.items()}


def name_for(lookup, ident):
    """A uid or gid as the name the host knows it by, or the number if it knows none."""
    if lookup is None:
        return str(ident)
    try:
        return lookup(ident)[0]
    except (KeyError, OSError, TypeError):
        return str(ident)


def permissions():
    """Mode, owner and group for each watched path, read at request time."""
    rows = []
    for path in WATCHED:
        try:
            info = os.stat(path)
        except OSError:
            continue
        rows.append({
            'path': path,
            'type': 'directory' if stat.S_ISDIR(info.st_mode) else 'file',
            'mode': format(stat.S_IMODE(info.st_mode), '04o'),
            'owner': name_for(pwd.getpwuid if pwd else None, info.st_uid),
            'group': name_for(grp.getgrgid if grp else None, info.st_gid),
        })
    return rows


def accounts():
    """The login-capable accounts, which is what an auditor asks for first.

    Root and everything the host numbers as a person, which is where a service account that
    was created like a person shows up.
    """
    rows = []
    for line in read_text('/etc/passwd').splitlines():
        fields = line.split(':')
        if len(fields) < 7 or not fields[2].isdigit():
            continue
        uid = int(fields[2])
        if uid != 0 and not (1000 <= uid < 65534):
            continue
        rows.append({'name': fields[0], 'uid': uid, 'gid': fields[3],
                     'home': fields[5], 'shell': fields[6]})
    return rows


def listing(directory):
    try:
        return sorted(os.listdir(directory))
    except OSError:
        return []


def scheduled():
    """Every cron line the host will run, with the account it runs as broken out.

    The account is its own field rather than part of the line because that is the field the
    drill is about, and a cadet reading a wall of crontab syntax will skim past it.
    """
    rows = []
    for name in listing(CRON_DIR):
        path = os.path.join(CRON_DIR, name)
        for line in read_text(path).splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' in line.split()[0]:
                continue
            fields = line.split(None, 6)
            row = {'file': path, 'entry': line}
            if len(fields) == 7:
                row.update({'schedule': ' '.join(fields[:5]), 'runs_as': fields[5],
                            'command': fields[6]})
            rows.append(row)
    return rows


def sudo_rules():
    rows = []
    for name in listing(SUDO_DIR):
        path = os.path.join(SUDO_DIR, name)
        for line in read_text(path).splitlines():
            line = line.strip()
            if line and not line.startswith('#'):
                rows.append({'file': path, 'rule': line})
    return rows


def ssh_settings():
    rows = []
    for line in read_text(SSHD_CONFIG).splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, _, value = line.partition(' ')
        rows.append({'setting': key, 'value': value.strip()})
    return rows


def packages():
    rows = []
    for line in read_text(PACKAGE_LIST).splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        name, _, version = line.partition(' ')
        rows.append({'package': name, 'version': version.strip()})
    return rows


def agent_section(config):
    """What the agent says about itself.

    `exposed_paths` is every path it answers on, which is not the list the index prints. An
    endpoint that is reachable but undocumented is a finding on its own, and a cadet who
    compares the two lists has done the enumeration this box exists to teach.
    """
    return {
        'version': AGENT_VERSION,
        'config_file': CONFIG_FILE,
        'evidence_root': config.get('evidence_root', EVIDENCE_ROOT),
        'package_inventory': config.get('package_inventory', PACKAGE_LIST),
        'exposed_paths': ['/', '/inventory', '/config', '/evidence'],
        'authentication': {'/inventory': 'none', '/config': 'none',
                           '/evidence': 'X-Audit-Token header'},
    }


def inventory():
    config = read_config()
    collected = config.get('collected_at', '')
    return {
        # Which half of this report a cadet can verify against the filesystem and which half
        # is a cached fact from the last collection run. An auditor who cannot tell the
        # difference will believe a package list that is a year old.
        'source': {'read_at_request': ['services', 'accounts', 'permissions', 'scheduled',
                                       'sudo', 'ssh', 'agent'],
                   'last_collection': ['host', 'packages'],
                   'collected_at': collected},
        'host': {'host_name': config.get('host_name', 'maint-01'),
                 'os_release': OS_RELEASE,
                 'role': 'installation maintenance',
                 'collected_at': collected},
        'services': [dict(service) for service in SERVICES],
        'accounts': accounts(),
        'permissions': permissions(),
        'scheduled': scheduled(),
        'sudo': sudo_rules(),
        'ssh': ssh_settings(),
        'packages': packages(),
        'agent': agent_section(config),
    }


class Listener(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    # A section running nmap against one port at the same moment is ordinary traffic here,
    # and the default backlog of five turns the rest into connection refused, which a cadet
    # reads as a closed port and writes down as a fact.
    request_queue_size = 64


class Base(http.server.BaseHTTPRequestHandler):
    sys_version = ''
    head_type = 'text/plain; charset=utf-8'
    # A connection that is opened and abandoned must not hold a thread until the block ends.
    # The container has 256 processes to spend and no way to get one back.
    timeout = 20

    def reply(self, code, body, kind='text/plain; charset=utf-8', extra=()):
        # Bytes as well as text, because /evidence hands back whatever was in the file and
        # that is not always something str can hold.
        payload = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        for key, value in extra:
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)

    def reply_json(self, code, data):
        self.reply(code, json.dumps(data, indent=2) + '\n', 'application/json')

    def do_GET(self):
        try:
            self.route(urllib.parse.urlparse(self.path))
        except Exception:
            # One malformed request must not take a listener out for the rest of the block,
            # and a traceback in the container log is not a finding a cadet can use. If the
            # response was already on its way there is nothing left to say.
            try:
                self.reply_json(500, {'error': 'collection failed'})
            except Exception:
                pass

    def do_HEAD(self):
        # Without this every `curl -I` against the box answers 501, which teaches a cadet
        # something true about BaseHTTPRequestHandler and nothing about the host. The type
        # is the one the listener's own root page sends, so a HEAD and a GET agree.
        self.send_response(200)
        self.send_header('Content-Type', self.head_type)
        self.end_headers()

    def log_message(self, *args):
        pass


class Agent(Base):
    server_version = 'posture-agent/' + AGENT_VERSION

    def evidence(self, query):
        config = read_config()
        token = config.get('auditor_token', '')
        if not token or self.headers.get('X-Audit-Token', '') != token:
            return self.reply_json(401, {'error': 'evidence requires the X-Audit-Token header'})
        wanted = query.get('path', [''])[0]
        root = config.get('evidence_root', EVIDENCE_ROOT)
        # The one deliberate weakness on this box. The auditor names a file and the agent
        # joins that name onto the evidence root and reads whatever the join produced.
        # os.path.join drops the root entirely when the name is absolute, and a name with ..
        # in it walks out of the root on its own, so the parameter is not a file name at all
        # - it is a path. That is the same mistake behind the report, template and download
        # parameters a cadet will meet for the rest of their career, and it is the only route
        # from the cadet's network to a file here.
        target = os.path.normpath(os.path.join(root, wanted))
        try:
            info = os.stat(target)
            if stat.S_ISDIR(info.st_mode):
                # A bundle is a directory, so listing one is the documented behaviour. It is
                # also how a cadet finds the name of a file nobody told them about.
                return self.reply_json(200, {'path': target, 'entries': sorted(os.listdir(target))})
            if not stat.S_ISREG(info.st_mode):
                # A fifo or a device would hold this thread until the drill ends.
                return self.reply_json(415, {'path': target, 'error': 'not a regular file'})
            with open(target, 'rb') as handle:
                body = handle.read(MAX_EVIDENCE)
        except OSError:
            # The path it tried goes in the answer, which is how a cadet learns the parameter
            # is being joined onto something rather than looked up in a list.
            return self.reply_json(404, {'path': target, 'error': 'no evidence at that path'})
        return self.reply(200, body)

    def route(self, parsed):
        query = urllib.parse.parse_qs(parsed.query)
        config = read_config()
        if parsed.path == '/':
            return self.reply(200, INDEX.format(version=AGENT_VERSION,
                                                host=config.get('host_name', 'maint-01')))
        if parsed.path == '/inventory':
            report = inventory()
            section = query.get('section', [''])[0]
            if section:
                if section not in report:
                    return self.reply_json(404, {'error': 'no such section',
                                                 'sections': sorted(report)})
                return self.reply_json(200, {section: report[section]})
            return self.reply_json(200, report)
        if parsed.path == '/config':
            return self.reply_json(200, {'config_file': CONFIG_FILE, 'effective': masked(config)})
        if parsed.path == '/evidence':
            return self.evidence(query)
        return self.reply_json(404, {'error': 'no such endpoint',
                                     'documented': ['/inventory', '/evidence']})


class Console(Base):
    head_type = 'text/html; charset=utf-8'
    # The package inventory says nginx 1.10.3 and so does this, because a cadet who checks
    # the header against the reported version and finds them agreeing has learned to check.
    server_version = 'nginx/1.10.3 (Ubuntu)'

    def route(self, parsed):
        if parsed.path == '/':
            return self.reply(200, CONSOLE, 'text/html; charset=utf-8')
        if parsed.path == '/baseline.txt':
            return self.reply(200, BASELINE)
        return self.reply(404, 'not found\n')


def banner(port, text):
    """One port that answers with a version string and nothing else.

    The version matches the package inventory, so the first thing a cadet does - grab the
    banner - lines up with the report they read later.
    """
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind(('0.0.0.0', port))
                listener.listen(64)
                while True:
                    try:
                        connection, _ = listener.accept()
                    except OSError:
                        continue
                    with connection:
                        try:
                            connection.settimeout(10)
                            connection.sendall(text)
                        except OSError:
                            pass
        except OSError:
            # Losing the listening socket must not lose the port for the rest of the block.
            time.sleep(1)


def serve(port, handler):
    """Keep one listener up for as long as the container runs.

    serve_forever only returns when something has gone wrong with the listening socket. The
    runner treats an exited container as a failed instance, so this process must not die -
    and a cadet whose port went quiet halfway through has lost the drill either way.
    """
    while True:
        try:
            with Listener(('0.0.0.0', port), handler) as server:
                server.serve_forever()
        except OSError:
            time.sleep(1)


def main():
    threading.Thread(target=banner, args=(22, SSH_BANNER), daemon=True).start()
    for port, handler in ((80, Console), (9100, Agent)):
        threading.Thread(target=serve, args=(port, handler), daemon=True).start()
    threading.Event().wait()


if __name__ == '__main__':
    main()
