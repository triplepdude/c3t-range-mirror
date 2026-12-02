"""Small host helpers. Never evaluate shell strings or load secrets from the repo."""
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request
import urllib.error

CONFIG_DIR = Path(os.environ.get('C3T_CONFIG_DIR', '/etc/c3t'))
DATA = Path('/srv/c3t')
SOURCE = Path('/opt/c3t')
# The roles that administer the range. One set, read by two things that must agree: the
# roster sync fills the c3t-admin group from it, which is who sudoers lets run c3tctl, and
# `c3tctl key` checks it again before printing tonight's answers.
ADMIN_ROLES = frozenset({'xo', 'cic', 'platform_owner'})


def run(args, **kwargs):
    # check defaults to True but stays overridable: a caller that reads a command's output
    # to decide the verdict should not also be forced to accept its exit status as one.
    kwargs.setdefault('check', True)
    return subprocess.run([str(a) for a in args], text=True, **kwargs)


def read_config():
    import yaml
    with (CONFIG_DIR / 'config.yml').open() as fh:
        return yaml.safe_load(fh)


def atomic_write(path, body, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.new')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write(body)
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def request(path, data=None, runner=False):
    address = 'http://172.21.0.1:8090' if runner else 'http://127.0.0.1:8000'
    secret = (CONFIG_DIR / ('runner-token' if runner else 'host-token')).read_text().strip()
    req = urllib.request.Request(address + path, headers={
        'Authorization': 'Bearer ' + secret, 'Content-Type': 'application/json'},
        data=None if data is None else json.dumps(data, default=str).encode())
    try:
        with urllib.request.urlopen(req, timeout=180 if runner else 30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        detail = exc.read(4096).decode(errors='replace')
        raise RuntimeError(f'{path}: HTTP {exc.code}: {detail}') from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f'{path}: service unavailable ({exc.reason})') from None


def compose(*args, **kwargs):
    return run(['docker', 'compose', '--env-file', CONFIG_DIR / 'compose.env',
                '-f', SOURCE / 'deploy/compose.yml', *args], **kwargs)


# ----------------------------------------------------------------------------------------
# Drawing for a person, not for a pipe.
#
# Every one of these degrades to plain ASCII the moment nobody is watching, so a command's
# output is the same text whether it is read on a terminal or captured into a file, a ticket
# or a journal entry. Colour that survives redirection is colour somebody has to strip.

STYLES = {'ok': '\033[38;5;78m', 'fail': '\033[38;5;203m', 'warn': '\033[38;5;214m',
          'muted': '\033[38;5;245m', 'accent': '\033[38;5;137m', 'heading': '\033[1m'}


def watching(stream=None):
    """True when a person is looking at this, which is the only time to draw anything."""
    stream = stream or sys.stdout
    try:
        return not os.environ.get('NO_COLOR') and os.environ.get('TERM') != 'dumb' and stream.isatty()
    except (AttributeError, ValueError):
        return False


def tint(text, style='accent', stream=None):
    if not watching(stream):
        return str(text)
    return STYLES[style] + str(text) + '\033[0m'


def meter(done, total, width=22, stream=None):
    """A proportion, drawn. Blocks for a terminal, hashes for anything else."""
    filled = 0 if not total else min(width, round(width * done / total))
    full, empty = ('\u2588', '\u2591') if watching(stream) else ('#', '-')
    return '[' + full * filled + empty * (width - filled) + ']'
