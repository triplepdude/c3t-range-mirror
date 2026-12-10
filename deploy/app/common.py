"""Shared database and policy functions; no Docker or host privileges here."""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from fastapi import HTTPException

SECTIONS = ('black', 'gold', 'grey', 'red')
# Tracks deploy/schema.sql's CHECK on roster_index and deploy/host/roster.py's
# MAX_INDEX. Cadets hold 1-20 and 27-46, visitors 21-25, the demo account 26.
MAX_ROSTER_INDEX = 46
ADMIN_ROLES = {'xo', 'cic', 'platform_owner', 'admin'}
# Generalist ladder: Red -> Grey -> Gold -> Black.
TIERS = {'all': set(SECTIONS), 'gold+': {'gold', 'black'}, 'grey+': {'grey', 'gold', 'black'}, 'black': {'black'},
         # Required of nobody. A spring lab is one lab for the whole team: its core tasks are
         # tier all, which is what "at minimum" counts for every section alike, and the rest
         # are there for whoever gets to them and for the points.
         'stretch': set()}

def now():
    return datetime.now(timezone.utc)

# Postgres renders timestamptz as "2026-09-21 17:50:00+00" - a two-digit offset. Python
# 3.10, which is what Ubuntu 22.04 ships and therefore what this platform runs on, only
# accepts +HH:MM from fromisoformat; the tolerant parser arrived in 3.11. A timestamp read
# back out of the database would raise ValueError, which the API turns into a 422 "bad
# request" - blaming the caller for the platform's own stored value. Hand-authored YAML
# also tends to use "Z". Normalise both before parsing.
_OFFSET = re.compile(r'([+-])(\d{2})(:?)(\d{2})?$')
# Postgres also drops trailing zeros from the seconds - "17:50:00.5+00", "17:50:00.12345+00" -
# and 3.10 takes exactly three digits after the point or exactly six. One stored timestamp in
# ten ends in a zero, so this failed for one in ten and passed every time anybody looked.
_FRACTION = re.compile(r'\.(\d+)')

def six_digits(text):
    """The same timestamp with its fraction of a second written the one way 3.10 reads."""
    return _FRACTION.sub(lambda found: '.' + (found.group(1) + '000000')[:6], text, count=1)

def parse_time(value):
    """An ISO-8601 timestamp that must carry an explicit UTC offset."""
    text = str(value).strip()
    if text.endswith(('Z', 'z')):
        text = text[:-1] + '+00:00'
    match = _OFFSET.search(text)
    if match and not match.group(3):
        sign, hours, _, minutes = match.groups()
        text = text[:match.start()] + f'{sign}{hours}:{minutes or "00"}'
    parsed = datetime.fromisoformat(six_digits(text))
    if parsed.tzinfo is None:
        raise ValueError('All timestamps require an explicit timezone offset')
    return parsed

def local_date():
    return now().astimezone(ZoneInfo(os.getenv('C3T_TIMEZONE', 'America/New_York'))).date()

def db():
    return psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row, connect_timeout=3)

def secret(name):
    defaults = {'C3T_SECRET_FILE': '/etc/c3t/secret', 'C3T_HOST_KEY_FILE': '/etc/c3t/host-token',
                'C3T_RUNNER_KEY_FILE': '/etc/c3t/runner-token', 'C3T_WEB_KEY_FILE': '/etc/c3t/web-token',
                'C3T_WEB_SESSION_KEY_FILE': '/etc/c3t/web-session-key'}
    value = Path(os.getenv(name, defaults[name])).read_bytes().strip()
    if len(value) < 32:
        raise RuntimeError(f'{name} must contain at least 32 bytes')
    return value

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def flag(uid, exercise_id, task_id):
    value = hmac.new(secret('C3T_SECRET_FILE'), f'{uid}:{exercise_id}:{task_id}'.encode(), hashlib.sha256).hexdigest()[:16]
    return f'flag{{c3t_{value}}}'

def is_admin(actor):
    return 'guest' not in actor['roles'] and bool(ADMIN_ROLES.intersection(actor['roles']))

def is_staff(actor):
    return 'guest' not in actor['roles'] and (is_admin(actor) or 'section_leader' in actor['roles'])

def can_view(actor, target):
    # A Section Leader is a cadet, and their authority covers the cadets in their section.
    # A coach carries a section only because an enabled roster entry needs one to set a tier
    # minimum; they are not on that section's attendance roster and are not somebody a cadet
    # grades, sets a THM percentage for, or reads the submission history of. Excluding
    # platform_owner rather than every admin keeps the XO and the CIC visible: those two are
    # black-section cadets who attend practice and have to appear on its roster.
    if actor['uid'] == target['uid'] or is_admin(actor):
        return True
    return is_staff(actor) and actor['section'] == target['section'] and 'platform_owner' not in target['roles']

def require_staff(actor, target=None):
    if not is_staff(actor) or (target and not can_view(actor, target)):
        raise HTTPException(403, 'Section Leader authority is limited to your own section.')

def required(task, section):
    return section in TIERS[task['tier']]

def get_cadet(conn, uid):
    result = conn.execute('SELECT * FROM cadets WHERE uid=%s', (uid,)).fetchone()
    if not result:
        raise HTTPException(404, 'Unknown account')
    return result

def audit(conn, actor, action, data):
    conn.execute('INSERT INTO audit_log(actor,action,data) VALUES(%s,%s,%s)', (actor, action, Jsonb(data)))

def sign_session(uid, version, expires):
    payload = base64.urlsafe_b64encode(json.dumps({'uid': uid, 'version': version, 'expires': expires}, separators=(',', ':')).encode()).decode().rstrip('=')
    signature = hmac.new(secret('C3T_WEB_SESSION_KEY_FILE'), payload.encode(), hashlib.sha256).hexdigest()
    return payload + '.' + signature

def read_session(token):
    try:
        payload, signature = token.split('.')
        expected = hmac.new(secret('C3T_WEB_SESSION_KEY_FILE'), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise ValueError()
        decoded = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        if decoded['expires'] <= now().timestamp():
            raise ValueError()
        return decoded
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, 'Run c3t web from your SSH session to sign in.')
