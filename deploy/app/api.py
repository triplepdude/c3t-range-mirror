"""Authenticated state-changing API. Host and web credentials have separate scopes."""
from datetime import date as date_type, datetime, timedelta
import base64
import errno
import hashlib
import hmac
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import zipfile

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
import httpx
from psycopg.types.json import Jsonb

from .common import (MAX_ROSTER_INDEX, SECTIONS, TIERS, audit, can_view, db, digest, flag, get_cadet, is_admin,
                     is_staff, local_date, now, parse_time, read_session, require_staff, secret,
                     sign_session)
from . import plans, queries

app = FastAPI(title='C3T range API', docs_url=None, redoc_url=None, openapi_url=None)
MAX_ARTIFACT = 10 * 1024 * 1024
ATTESTATION = 'I affirm that I will use no AI and receive no assistance during this assessment.'

# How many bytes a request may be, by what it is for.
#
# WHY THIS EXISTS. A cadet's CLI does not go through nginx. It talks to the API directly at
# 172.21.0.10:8000, and the firewall permits exactly that - so every client_max_body_size in
# nginx.conf applies only to the browser paths and none of them protect this one. Every size
# check in this file runs inside a handler, which is after Starlette has already buffered the
# whole body into memory. The API has a 1 GiB cap and a single uvicorn worker, so one POST
# declaring a 1.5 GiB body takes it out, `restart: unless-stopped` brings it back, and the
# cadet repeats. While it is down `c3t` does nothing for anybody, because the API is the only
# address a workspace is allowed to reach. No privilege needed beyond a cadet's own token.
#
# Keyed on the trailing command, not on the /v1 prefix: /v1/{command:path} is ONE route, so a
# blanket /v1 ceiling would have to be large enough for an upload and would then be no limit
# at all for the other twenty commands - or small enough for them and break `c3t upload` and
# `c3t notes` outright. The ceilings below come from the limits the handlers already enforce,
# so no request that works today starts failing.
BODY_CEILINGS = {
    # base64 of MAX_ARTIFACT is about 13.98 MiB; store_artifact refuses more.
    'upload': 16 * 1024 * 1024,
    'htb/evidence': 16 * 1024 * 1024,
    # 200,000 characters. json.dumps escapes non-ASCII as \uXXXX, so a note in a
    # non-Latin script is six bytes a character - 1.2 MB for a legitimate deliverable.
    'notes': 4 * 1024 * 1024,
    'plan': 4 * 1024 * 1024,
}
# A flag, an answer, a roster confirmation for thirty-four cadets: all kilobytes.
BODY_DEFAULT_V1 = 256 * 1024
BODY_PATHS = (('/decks/upload', 45 * 1024 * 1024),   # matches nginx.conf
              ('/drop', 16 * 1024 * 1024),
              ('/internal/', 16 * 1024 * 1024))
BODY_DEFAULT = 64 * 1024


def body_ceiling(path):
    """The most this path is ever allowed to send."""
    if path.startswith('/v1/'):
        return BODY_CEILINGS.get(path[4:].strip('/'), BODY_DEFAULT_V1)
    for prefix, ceiling in BODY_PATHS:
        if path == prefix or path.startswith(prefix.rstrip('/') + '/') or path.startswith(prefix):
            return ceiling
    return BODY_DEFAULT


@app.middleware('http')
async def refuse_oversized_bodies(request: Request, call_next):
    """Refuse a body too large before it is read, and again while it is being read.

    Content-Length alone is not enough: it is absent on a chunked request and it is whatever
    the client says. So the declared length is checked first, and then the stream itself is
    counted, which is the half that makes this real rather than advisory.
    """
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return await call_next(request)
    ceiling = body_ceiling(request.url.path)
    too_big = JSONResponse(status_code=413, content={
        'detail': f'That request is larger than this endpoint accepts '
                  f'({ceiling // (1024 * 1024)} MiB). Nothing was stored.'})
    declared = request.headers.get('content-length')
    if declared and declared.isdigit() and int(declared) > ceiling:
        return too_big

    seen = 0
    original = request.receive

    async def counted():
        nonlocal seen
        message = await original()
        if message.get('type') == 'http.request':
            seen += len(message.get('body') or b'')
            if seen > ceiling:
                # Stop feeding the application. It sees a truncated stream and the client
                # gets the 413 below rather than a handler error about malformed JSON.
                raise _BodyTooLarge()
        return message

    request._receive = counted
    try:
        return await call_next(request)
    except _BodyTooLarge:
        return too_big


class _BodyTooLarge(Exception):
    """Raised out of the receive wrapper when a stream exceeds its ceiling."""


@app.exception_handler(ValueError)
async def invalid_value(request, exc):
    return JSONResponse(status_code=422, content={'detail':str(exc)})

@app.exception_handler(KeyError)
async def missing_parameter(request, exc):
    return JSONResponse(status_code=422, content={'detail':'A required parameter is missing: '+str(exc)})

def bearer(header):
    if not header or not header.startswith('Bearer '):
        raise HTTPException(401, 'Authentication required. Reconnect over SSH.')
    return header[7:]

def host_auth(authorization: str | None = Header(default=None)):
    if not hmac.compare_digest(bearer(authorization).encode(), secret('C3T_HOST_KEY_FILE')):
        raise HTTPException(403, 'Host authentication failed')

def web_auth(authorization: str | None = Header(default=None)):
    if not hmac.compare_digest(bearer(authorization).encode(), secret('C3T_WEB_KEY_FILE')):
        raise HTTPException(403, 'Web exchange authentication failed')

def actor(authorization: str | None = Header(default=None)):
    with db() as conn:
        row = conn.execute('SELECT c.* FROM cadets c JOIN api_tokens t ON c.uid=t.uid WHERE t.digest=%s AND t.expires_at>now() AND c.active AND c.auth_version=t.auth_version', (digest(bearer(authorization)),)).fetchone()
    if not row:
        raise HTTPException(401, 'Session expired or revoked. Reconnect over SSH.')
    return row

def validate_time(value):
    return parse_time(value)

# A Drill Board is a scoring instrument, not a night. Its 1715-1820 window sits inside the
# team practice's, so without this every login between those times would record attendance
# once for the night and once more for each section board deployed that day.
NOT_A_BOARD = "(definition IS NULL OR definition->>'origin' IS DISTINCT FROM 'section-plan')"

def add_attendance(conn, uid, source_ip=None, key_fp=None, session_id=None):
    if source_ip:
        ipaddress.ip_address(source_ip)
    conn.execute('INSERT INTO attendance_events(practice_id,uid,source_ip,key_fp,session_id) SELECT id,%s,%s,%s,%s FROM practices WHERE window_start<=now() AND window_end>=now() AND ' + NOT_A_BOARD, (uid, source_ip, key_fp, session_id))

def runner(endpoint, payload=None):
    try:
        result = httpx.post(os.getenv('C3T_RUNNER_URL', 'http://c3t-runner:8090') + endpoint,
                            json=payload or {}, headers={'Authorization':'Bearer '+secret('C3T_RUNNER_KEY_FILE').decode()}, timeout=45)
        result.raise_for_status()
        return result.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, 'Range runner unavailable or rejected the operation. Contact the platform owner; your recorded work is safe.') from exc

@app.get('/health')
def health():
    with db() as conn:
        conn.execute('SELECT 1')
    return {'status':'ok', 'database':'ok'}

@app.post('/internal/roster', dependencies=[Depends(host_auth)])
def sync_roster(body: dict):
    rows = body.get('cadets', [])
    if not rows:
        raise ValueError('cadets must contain the complete roster')
    seen, indices = set(), set()
    for c in rows:
        uid = c.get('uid', c.get('user',''))
        if not re.fullmatch(r'[a-z][a-z0-9_.-]{0,31}', uid) or uid in seen:
            raise ValueError('Invalid or duplicate account')
        c['uid'] = uid
        if c['section'] not in SECTIONS or not 1 <= int(c['index']) <= MAX_ROSTER_INDEX or c['index'] in indices:
            raise ValueError('Invalid section or duplicate permanent index')
        if int(c['unix_uid']) < 1000 or int(c.get('unix_gid',c['unix_uid'])) < 1000:
            raise ValueError('Workspace IDs must be non-system Unix accounts')
        seen.add(uid)
        indices.add(c['index'])
    # What this sync actually changed, for the audit row below. Separate from `changed`
    # further down, which decides whether to invalidate a cadet's sessions and must keep
    # its exact meaning - this is a wider net, because a name or uid correction is worth
    # recording even though it does not log anybody out.
    created, updated = [], []
    with db() as conn:
        for c in rows:
            old = conn.execute('SELECT * FROM cadets WHERE uid=%s', (c['uid'],)).fetchone()
            if old and old['roster_index'] != int(c['index']):
                raise ValueError('Permanent roster indices cannot change during the academic year')
            key_digest = c.get('key_digest','')
            roles = c.get('roles',[])
            active = c.get('active',True)
            changed = old and (old['key_digest']!=key_digest or old['section']!=c['section'] or old['roles']!=roles or old['active']!=active)
            version = old['auth_version'] + int(bool(changed)) if old else 1
            if not old:
                created.append(c['uid'])
            elif changed or old['full_name'] != c.get('full_name', c['uid']) \
                    or old['unix_uid'] != int(c['unix_uid']) \
                    or old['unix_gid'] != int(c.get('unix_gid', c['unix_uid'])):
                updated.append(c['uid'])
            # joined is written here, not left to the column's CURRENT_DATE default: that
            # default is the database server's date, which is UTC, while every date the
            # platform reasons about is the local practice date. Between 2000 and midnight
            # they differ, and the AAR drops any cadet whose joined date is already
            # tomorrow (queries.report: joined <= practice date). Roster sync runs within
            # five minutes of an XO merge, so a visitor enabled during a practice night is
            # exactly the case that hit it. Never updated on conflict - a join date is
            # history, not configuration.
            conn.execute('INSERT INTO cadets(uid,full_name,section,roles,active,roster_index,unix_uid,unix_gid,auth_version,key_digest,joined) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(uid) DO UPDATE SET full_name=EXCLUDED.full_name,section=EXCLUDED.section,roles=EXCLUDED.roles,active=EXCLUDED.active,unix_uid=EXCLUDED.unix_uid,unix_gid=EXCLUDED.unix_gid,auth_version=EXCLUDED.auth_version,key_digest=EXCLUDED.key_digest',
                         (c['uid'],c.get('full_name',c['uid']),c['section'],roles,active,c['index'],c['unix_uid'],c.get('unix_gid',c['unix_uid']),version,key_digest,local_date()))
            if not old or old['section'] != c['section']:
                conn.execute('INSERT INTO section_history(uid,section,reason) VALUES(%s,%s,%s)', (c['uid'],c['section'],'roster sync' if old else 'initial'))
        gone = [row['uid'] for row in conn.execute(
            'UPDATE cadets SET active=false,auth_version=auth_version+1'
            ' WHERE active AND NOT(uid=ANY(%s)) RETURNING uid', (list(seen),)).fetchall()]
        # Only when something moved, and naming what moved.
        #
        # This used to write a row listing all thirty-three account names on every run. The
        # timer syncs every five minutes whether or not anybody merged anything, so by the
        # middle of October 13,843 of the 19,551 rows in audit_log - 70.8% of the entire
        # forensic record, 8.3 MB of a 21 MB database - were identical no-ops, and the events
        # that matter (a session invalidated, an exercise started, a deck replaced) were
        # buried among them. An audit log is for what changed; that a periodic job ran is
        # what journald is for, and systemd already records every invocation.
        if created or updated or gone:
            audit(conn, 'host', 'roster.sync',
                  {'created': created, 'updated': updated, 'deactivated': gone,
                   'accounts': len(seen)})
    return {'synced': len(rows), 'created': len(created), 'updated': len(updated),
            'deactivated': len(gone)}

RECORD_TABLES = ('attendance', 'attendance_events', 'submissions', 'instances', 'notes', 'attestations')

def records_held(conn, practice_id):
    """What somebody has done against a practice, as {table: count}. Empty means nothing.

    Tasks are not in here on purpose: a deployment writes those, not a cadet. Everything
    else is a record of a person being somewhere or handing something in, and that is what
    decides whether a practice is still a plan or already history.
    """
    held = {}
    for table in RECORD_TABLES:
        count = conn.execute(f'SELECT count(*) AS n FROM {table} WHERE practice_id=%s',
                             (practice_id,)).fetchone()['n']
        if count:
            held[table] = count
    return held

def range_zone():
    return __import__('zoneinfo').ZoneInfo(os.getenv('C3T_TIMEZONE', 'America/New_York'))

def same_clock(value, days):
    """A moment `days` later at the same time on the wall, as the range keeps time.

    Not `value + timedelta(days)`: a practice moved from 11 MAR to 16 MAR crosses the start
    of daylight time, and a window that opened at 1620 has to open at 1620, not at 1720.
    """
    zone = range_zone()
    local = (value if isinstance(value, datetime) else validate_time(value)).astimezone(zone)
    return datetime.combine(local.date() + timedelta(days=days), local.time(), zone)

def on_another_date(row, new_date):
    """A practices row as it would be on `new_date`: every clock time kept, every date moved."""
    days = (new_date - row['date']).days
    moved = {'date': new_date, 'window_start': same_clock(row['window_start'], days),
             'window_end': same_clock(row['window_end'], days), 'definition': row['definition']}
    if row['definition']:
        moved['definition'] = {**row['definition'], 'date': str(new_date),
                               'opens': same_clock(row['definition']['opens'], days).isoformat(),
                               'closes': same_clock(row['definition']['closes'], days).isoformat()}
    return moved

def write_move(conn, row, new_date):
    moved = on_another_date(row, new_date)
    conn.execute('UPDATE practices SET date=%s,window_start=%s,window_end=%s,definition=%s WHERE id=%s',
                 (moved['date'], moved['window_start'], moved['window_end'],
                  Jsonb(moved['definition']) if moved['definition'] else None, row['id']))
    return moved

@app.post('/internal/practices', dependencies=[Depends(host_auth)])
def seed_practices(body: dict):
    held_in_place = []
    with db() as conn:
        for p in body['practices']:
            begin,end = validate_time(p['window_start']),validate_time(p['window_end'])
            if begin >= end:
                raise ValueError('Practice window ends before it starts')
            # A practice with a permanent id can be seeded onto a new date, which a fall
            # practice never could: its id was its date, so a moved date was a new row. Two
            # things follow. One that already holds records stays where it is and is named
            # in the reply, because history does not move. And one that is deployed moves
            # whole, its exercise window with it, or `c3t start` would go on answering about
            # the night it used to be on.
            old = conn.execute('SELECT * FROM practices WHERE id=%s', (p['id'],)).fetchone()
            if old and str(old['date']) != str(p['date']):
                if records_held(conn, p['id']):
                    held_in_place.append(p['id'])
                    conn.execute('UPDATE practices SET lesson=%s,lead=%s,kind=%s WHERE id=%s',
                                 (p['lesson'],p.get('lead'),p['kind'],p['id']))
                    continue
                if old['definition']:
                    write_move(conn, old, date_type.fromisoformat(str(p['date'])))
                    conn.execute('UPDATE practices SET lesson=%s,lead=%s,kind=%s WHERE id=%s',
                                 (p['lesson'],p.get('lead'),p['kind'],p['id']))
                    continue
            conn.execute('INSERT INTO practices(id,date,lesson,lead,kind,window_start,window_end) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET date=EXCLUDED.date,lesson=EXCLUDED.lesson,lead=EXCLUDED.lead,kind=EXCLUDED.kind,window_start=EXCLUDED.window_start,window_end=EXCLUDED.window_end',
                         (p['id'],p['date'],p['lesson'],p.get('lead'),p['kind'],begin,end))
        # Retire schedule rows the calendar no longer contains. Without this, moving a date
        # in schedule.py adds the new practice and leaves the old one behind with its window
        # still open, so the night has two practices and `c3t status` answers about whichever
        # the query happens to order first.
        #
        # Only ever rows this endpoint could have created and that record nothing: definition
        # IS NULL excludes every deployed exercise and every section Drill Board, which are
        # practices rows too and are deliberately absent from the calendar seed. A stale row
        # carrying any attendance, task, instance, note or attestation is kept and named in
        # the response instead, because that is a record and not a scheduling mistake.
        seeded = [p['id'] for p in body['practices']]
        unseeded = 'p.definition IS NULL AND NOT (p.id = ANY(%s))'
        referenced = ' OR '.join(f'EXISTS(SELECT 1 FROM {t} r WHERE r.practice_id=p.id)'
                                 for t in ('attendance_events','attendance','tasks','instances','notes','attestations'))
        kept = [r['id'] for r in conn.execute(
            f'SELECT p.id FROM practices p WHERE {unseeded} AND ({referenced}) ORDER BY p.date', (seeded,)).fetchall()]
        retired = [r['id'] for r in conn.execute(
            f'DELETE FROM practices p WHERE {unseeded} AND NOT ({referenced}) RETURNING p.id', (seeded,)).fetchall()]
    return {'seeded':len(body['practices']),'retired':retired,'kept_with_records':kept,
            'held_on_old_date':held_in_place}


@app.post('/internal/practices/move', dependencies=[Depends(host_auth)])
def move_practices(body: dict):
    """Move practices to other dates: every one named, or none of them.

    WHAT MOVES. The practice row, its attendance window, and - when its exercise is already
    deployed - the window that exercise opens and closes in. Every clock time is kept. The id
    does not change, so the number a cadet types after --exercise does not change either.

    WHAT REFUSES. A practice anybody has a record against: a login inside its window, a
    confirmed attendance, a hand-in, a started box, a note, an attestation. That is a night
    that happened, and a night that happened does not move. A date that would end up holding
    two practices. And a Drill Board on a date being vacated that somebody has already been
    signed off on, for the same reason as the first.

    A Drill Board nobody has touched goes with the date it was compiled for: it is retired
    here and named in the reply, so the host can remove what it staged. The plans it was
    compiled from are not moved. A plan is filed for a date, and the reply says which dates
    have one so the person moving the practice can tell its Section Leader.

    `dry_run` answers every question above and changes nothing.
    """
    moves = body.get('moves') or []
    if not moves:
        raise ValueError('Name at least one practice to move')
    wanted = {}
    for move in moves:
        wanted[str(move['id'])] = date_type.fromisoformat(str(move['date']))
    by = str(body.get('by') or 'host')[:64]
    reason = ' '.join(str(body.get('reason') or '').split())[:300]
    dry = bool(body.get('dry_run'))
    not_a_board = NOT_A_BOARD.replace('definition', 'p.definition')
    with db() as conn:
        rows = {}
        for practice_id in wanted:
            row = conn.execute('SELECT * FROM practices WHERE id=%s FOR UPDATE', (practice_id,)).fetchone()
            if not row:
                raise HTTPException(404, f'No practice called {practice_id}. `c3tctl schedule sync` '
                                         'loads the calendar; `c3tctl reschedule list` shows it.')
            if (row['definition'] or {}).get('origin') == 'section-plan':
                raise ValueError(f'{practice_id} is a Drill Board. Move the practice it belongs to.')
            rows[practice_id] = row
        today = local_date()
        vacated = set()
        for practice_id, row in rows.items():
            target = wanted[practice_id]
            if target == row['date']:
                raise ValueError(f"{practice_id} is already on {target}.")
            held = records_held(conn, practice_id)
            if held:
                raise HTTPException(409, f"{practice_id} ({row['lesson']}, {row['date']}) holds "
                                    + ', '.join(f'{count} {name}' for name, count in held.items())
                                    + '. That night has happened, and a night that has happened does not move.')
            if row['date'] < today:
                raise HTTPException(409, f"{practice_id} was on {row['date']}, which has passed.")
            if target < today:
                raise HTTPException(409, f'{target} has passed; a practice cannot be moved into it.')
            vacated.add(row['date'])
        # No date may end up holding two practices. Counted against the whole table as it
        # would be afterwards, so a swap - each of two practices onto the other's date -
        # passes, and a move onto an occupied date does not.
        for practice_id, target in wanted.items():
            others = conn.execute(f'SELECT p.id,p.lesson FROM practices p WHERE p.date=%s AND p.id<>%s AND {not_a_board}',
                                  (target, practice_id)).fetchall()
            staying = [other for other in others if wanted.get(other['id'], target) == target]
            landing = [other for other in wanted if other != practice_id and wanted[other] == target]
            if staying or landing:
                there = staying[0]['id'] if staying else landing[0]
                raise HTTPException(409, f'{target} already has a practice: {there}. Swap the two, or move that one first.')
        boards = conn.execute("SELECT id,date FROM practices WHERE date=ANY(%s) AND definition->>'origin'='section-plan' ORDER BY id",
                              (sorted(vacated),)).fetchall()
        for board in boards:
            held = records_held(conn, board['id'])
            if held:
                raise HTTPException(409, f"{board['id']} holds " + ', '.join(f'{count} {name}' for name, count in held.items())
                                    + '. A Drill Board somebody has worked on means that night happened.')
        plans = conn.execute('SELECT practice_date,section,state FROM section_plans WHERE practice_date=ANY(%s) ORDER BY practice_date,section',
                             (sorted(vacated),)).fetchall()
        result = {'moved': [{'id': practice_id, 'lesson': rows[practice_id]['lesson'],
                             'from': str(rows[practice_id]['date']), 'to': str(wanted[practice_id]),
                             'deployed': bool(rows[practice_id]['definition'])} for practice_id in wanted],
                  'boards_retired': [board['id'] for board in boards],
                  'plans_filed': [{'date': str(plan['practice_date']), 'section': plan['section'], 'state': plan['state']} for plan in plans],
                  'dry_run': dry}
        if dry:
            return result
        for board in boards:
            conn.execute('DELETE FROM tasks WHERE practice_id=%s', (board['id'],))
            conn.execute('DELETE FROM practices WHERE id=%s', (board['id'],))
        definitions = {}
        for practice_id, row in rows.items():
            moved = write_move(conn, row, wanted[practice_id])
            if moved['definition']:
                definitions[practice_id] = moved['definition']
        audit(conn, by, 'practice.move', {'moves': result['moved'], 'boards_retired': result['boards_retired'], 'reason': reason})
    # What the staged copy on disk has to say now, for the host to write beside the database.
    result['definitions'] = definitions
    return result

def validate_definition(d):
    for field in ('id','date','lesson','title','mode','opens','closes','target','tasks'):
        if field not in d:
            raise ValueError(f'Missing exercise field {field}')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,119}',d['id']):
        raise ValueError('Invalid exercise ID')
    if d['mode'] not in ('practice','review','assessment'):
        raise ValueError('Invalid exercise mode')
    if d.get('draft',False) or d.get('status')=='draft':
        raise ValueError('Draft exercises cannot be deployed')
    if validate_time(d['closes']) <= validate_time(d['opens']):
        raise ValueError('Invalid exercise dates')
    # `opens` has to fall on the night this exercise is for.
    #
    # Nothing tied the two together, and 2026-10-15-burp-suite shipped with
    # opens: 2026-10-22 - a week after its own practice. queries.practice checks
    # definition['opens'] rather than the practice window, so that night would have been
    # closed for the whole of itself: every `c3t start` answered "The exercise is not open",
    # with no deployment error anywhere to say why. A date that is not its own date is
    # always a mistake, so it is refused here rather than discovered on the projector.
    #
    # Only the date is checked, not the time. A later opening inside the night is a
    # legitimate choice - an assessment the lead does not want started during the lesson -
    # and this must not quietly overrule it.
    zone = __import__('zoneinfo').ZoneInfo(os.getenv('C3T_TIMEZONE', 'America/New_York'))
    opens_on = validate_time(d['opens']).astimezone(zone).date()
    if str(opens_on) != str(d['date']):
        raise ValueError(f"Exercise {d['id']} is dated {d['date']} but opens on {opens_on}; "
                         'an exercise must open on its own practice night.')
    if d['target']['profile'] not in ('none','personal','shared','vm'):
        raise ValueError('Invalid target profile')
    if d.get('origin')=='section-plan':
        if d['target']['profile'] not in ('none','personal'):
            raise ValueError('A Drill Board target is the cadet\'s own or nothing')
        if d['target']['profile']!='none' and not d['target'].get('catalogue'):
            raise ValueError('A Drill Board target must name a platform catalogue entry')
        for field in ('image','compose','golden','lab'):
            if d['target'].get(field):
                raise ValueError(f'A Drill Board target cannot set {field}; it names a catalogue entry')
    ids = set()
    for task in d['tasks']:
        if task['id'] in ids or not isinstance(task['id'],int) or task['id']<=0:
            raise ValueError('Task IDs must be unique positive integers')
        ids.add(task['id'])
        if task['tier'] not in TIERS or task['verify'] not in ('flag','answer','script','artifact','manual'):
            raise ValueError('Invalid tier or verifier')
        if task['verify']=='script' and not task.get('check'):
            raise ValueError('Script tasks require a checker')
        if task['verify']=='flag' and d['target']['profile'] in ('shared','vm'):
            raise ValueError('Per-cadet flag planting is supported in personal targets or the cadet workspace (none). Use a script, artifact, or manual verifier for shared and VM profiles.')
        if task.get('points',10)<0:
            raise ValueError('Task points cannot be negative')
        # A Drill Board is compiled from a training plan by somebody who is not a merge
        # authority, so the two things a plan must never be able to reach are refused here
        # as well as at compile time: a path that gets executed, and a machine of its own
        # choosing. A board's target comes from the platform catalogue by key, which is
        # what makes naming one safe to do without review.
        if d.get('origin')=='section-plan':
            if task.get('check'):
                raise ValueError('A Drill Board never carries a checker path')
            if task['verify'] not in ('manual','flag','answer'):
                raise ValueError('A Drill Board task is signed off by hand, found as a flag, or answered')
            if task['verify']=='answer' and not task.get('answers'):
                raise ValueError('An answered drill has to say what it accepts')
    if not ids:
        raise ValueError('An exercise needs at least one task')
    if d['mode']=='assessment':
        points = sum(t.get('points',10) for t in d['tasks'])
        manual = sum(t.get('points',10) for t in d['tasks'] if t['verify']=='manual')
        if not points or manual * 3 < points:
            raise ValueError('Assessments require at least one third of points to be manual')

@app.post('/internal/exercises', dependencies=[Depends(host_auth)])
def deploy_exercise(body: dict):
    d = body['definition']
    validate_definition(d)
    with db() as conn:
        previous = conn.execute('SELECT definition FROM practices WHERE id=%s', (d['id'],)).fetchone()
        # A new main-branch commit may only change another exercise. Provenance
        # metadata is not the assessment instrument; its document remains exact. Nor is
        # when it runs: the calendar decides that, and a practice the CIC has moved is the
        # same instrument on another night.
        def instrument(value):
            return {k:v for k,v in value.items() if k not in ('source_commit','date','opens','closes')}
        if previous and previous['definition'] and instrument(previous['definition']) != instrument(d):
            used = conn.execute('SELECT 1 FROM submissions WHERE practice_id=%s LIMIT 1',(d['id'],)).fetchone()
            if used or previous['definition'].get('mode')=='assessment':
                raise HTTPException(409,'A used or assessment exercise is immutable. Copy it forward to a new ID.')
        zone = __import__('zoneinfo').ZoneInfo(os.getenv('C3T_TIMEZONE','America/New_York'))
        if d.get('origin')=='section-plan':
            # 1715-1820, the block it belongs to, so attendance and the AAR stay honest.
            begin,end = validate_time(d['opens']),validate_time(d['closes'])
        else:
            # 1620, matching the schedule seed, and not 1630 which this said for months.
            #
            # The ten minutes are the whole point of the number: the window is what turns a
            # login into attendance evidence, and a cadet who sits down early and connects
            # should have that count. export_lessons.py seeds 1620 and says so; this said
            # 1630, and the two only ever disagreed when a practice row was absent - which
            # happens after `c3tctl retire`. Retiring and redeploying 16 SEP at 1312 on the
            # day therefore moved that night's window forward ten minutes, and the two cadets
            # who logged in before 1630 left no draft attendance row at all.
            begin = datetime.fromisoformat(str(d['date'])+'T16:20:00').replace(tzinfo=zone)
            end = begin.replace(hour=18,minute=20)
        # Staged onto a different date than the row holds: the calendar moved it. The row
        # follows, unless somebody already has a record against it - then the night happened
        # where the row says, and what is being deployed is dated wrongly.
        existing = conn.execute('SELECT date FROM practices WHERE id=%s', (d['id'],)).fetchone()
        if existing and str(existing['date']) != str(d['date']) and d.get('origin')!='section-plan':
            held = records_held(conn, d['id'])
            if held:
                raise HTTPException(409, f"{d['id']} is recorded on {existing['date']} and holds "
                                    + ', '.join(f'{count} {name}' for name, count in held.items())
                                    + f"; it cannot be deployed for {d['date']}.")
            conn.execute('UPDATE practices SET date=%s,window_start=%s,window_end=%s WHERE id=%s',
                         (str(d['date']),begin,end,d['id']))
        conn.execute('INSERT INTO practices(id,date,lesson,lead,kind,window_start,window_end,definition,deployed_at) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,now()) ON CONFLICT(id) DO UPDATE SET definition=EXCLUDED.definition,deployed_at=now()', (d['id'],str(d['date']),d['lesson'],d.get('lead'),d['mode'],begin,end,Jsonb(d)))
        conn.execute('DELETE FROM tasks WHERE practice_id=%s AND NOT(task_id=ANY(%s))', (d['id'],[t['id'] for t in d['tasks']]))
        for task in d['tasks']:
            conn.execute('INSERT INTO tasks(practice_id,task_id,tier,text,verify,points,definition) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(practice_id,task_id) DO UPDATE SET tier=EXCLUDED.tier,text=EXCLUDED.text,verify=EXCLUDED.verify,points=EXCLUDED.points,definition=EXCLUDED.definition', (d['id'],task['id'],task['tier'],task['text'],task['verify'],task.get('points',10),Jsonb(task)))
        audit(conn,'host','exercise.deploy',{'id':d['id']})
    return {'deployed':d['id']}

@app.post('/internal/login', dependencies=[Depends(host_auth)])
def login(body: dict):
    with db() as conn:
        c = get_cadet(conn,body['uid'])
        if not c['active']:
            raise HTTPException(403,'Account disabled')
        add_attendance(conn,c['uid'],body.get('source_ip'),body.get('key_fp'),body.get('session_id'))
        token = secrets.token_urlsafe(32)
        expires = now()+timedelta(hours=12)
        conn.execute('INSERT INTO api_tokens(digest,uid,auth_version,expires_at) VALUES(%s,%s,%s,%s)', (digest(token),c['uid'],c['auth_version'],expires))
        conn.execute('DELETE FROM api_tokens WHERE expires_at<now()')
    return {'token':token,'expires_at':expires,'uid':c['uid'],'section':c['section']}

@app.post('/internal/async-load', dependencies=[Depends(host_auth)])
def async_load(body: dict):
    with db() as conn:
        windows = body.get('windows',[])
        for w in windows:
            conn.execute('INSERT INTO htb_windows(id,opens,closes) VALUES(%s,%s,%s) ON CONFLICT(id) DO UPDATE SET opens=EXCLUDED.opens,closes=EXCLUDED.closes', (w['id'],w['opens'],w['closes']))
        # Windows that have left the schedule have to leave the database with them. This
        # only ever inserted and updated, so dropping the sixth box and lengthening the
        # first left the old labels behind, overlapping the new ones - and `c3t htb` picks
        # the newest window covering today, which with two of them is a coin toss. A window
        # somebody has already claimed against is kept and named rather than deleted; its
        # record is evidence.
        retired, kept = [], []
        if windows:
            live = [w['id'] for w in windows]
            for row in conn.execute('SELECT id FROM htb_windows WHERE NOT (id = ANY(%s))',(live,)).fetchall():
                if conn.execute('SELECT 1 FROM htb_progress WHERE window_id=%s LIMIT 1',(row['id'],)).fetchone():
                    kept.append(row['id'])
                    continue
                conn.execute('DELETE FROM thm_targets WHERE window_id=%s',(row['id'],))
                conn.execute('DELETE FROM htb_assignments WHERE window_id=%s',(row['id'],))
                conn.execute('DELETE FROM htb_windows WHERE id=%s',(row['id'],))
                retired.append(row['id'])
        for a in body.get('assignments',[]):
            if a['section'] not in SECTIONS or type(a['ai_allowed']) is not bool:
                raise ValueError('Invalid assignment section or AI policy')
            conn.execute('INSERT INTO htb_assignments(window_id,section,machine,category,difficulty,ai_allowed) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(window_id,section) DO UPDATE SET machine=EXCLUDED.machine,category=EXCLUDED.category,difficulty=EXCLUDED.difficulty,ai_allowed=EXCLUDED.ai_allowed', (a['window_id'],a['section'],a['machine'],a.get('category'),a.get('difficulty'),a['ai_allowed']))
        for t in body.get('targets',[]):
            conn.execute('INSERT INTO thm_targets(window_id,section,path,percent) VALUES(%s,%s,%s,%s) ON CONFLICT(window_id,section) DO UPDATE SET path=EXCLUDED.path,percent=EXCLUDED.percent', (t['window_id'],t['section'],t['path'],int(t['percent'])))
    return {'loaded':True,'retired':sorted(retired),'kept_with_claims':sorted(kept)}

@app.get('/internal/target-requests', dependencies=[Depends(host_auth)])
def internal_target_requests():
    with db() as conn:
        return {'requests':conn.execute(
            'SELECT r.id,r.uid,c.full_name,r.section,r.practice_date,r.summary,r.detail,r.state,'
            ' r.note,r.created_at FROM target_requests r JOIN cadets c ON c.uid=r.uid'
            " WHERE r.state IN ('open','building') ORDER BY r.created_at").fetchall()}

@app.post('/internal/target-requests/decide', dependencies=[Depends(host_auth)])
def internal_target_decide(body: dict):
    state = body.get('state')
    if state not in ('open','building','done','declined'):
        raise ValueError('A box request is open, building, done or declined')
    with db() as conn:
        conn.execute('UPDATE target_requests SET state=%s,note=%s,decided_by=%s,updated_at=now()'
                     ' WHERE id=%s',(state,str(body.get('note') or '')[:400] or None,
                                     str(body.get('decided_by') or '')[:64] or None,int(body['id'])))
        audit(conn,body.get('decided_by') or 'c3t-platform','target.'+state,
              {'id':body['id'],'note':body.get('note')})
    return {'recorded':True}

@app.get('/internal/plans', dependencies=[Depends(host_auth)])
def internal_plans():
    with db() as conn:
        return {'plans':conn.execute("SELECT practice_date,section,uid,body,pull_number FROM section_plans"
                                     " WHERE state='pending' ORDER BY practice_date,section").fetchall()}

@app.post('/internal/plans/result', dependencies=[Depends(host_auth)])
def internal_plan_result(body: dict):
    state = body.get('state')
    if state not in ('submitted','failed'):
        raise ValueError('A plan result is submitted or failed')
    with db() as conn:
        conn.execute('UPDATE section_plans SET state=%s,pull_number=%s,pull_url=%s,detail=%s,updated_at=now()'
                     ' WHERE practice_date=%s AND section=%s',
                     (state,body.get('pull_number'),body.get('pull_url'),body.get('detail'),
                      body['practice_date'],body['section']))
        audit(conn,'c3t-platform','plan.'+state,{k:body.get(k) for k in ('practice_date','section','pull_number','detail')})
    return {'recorded':True}

@app.post('/internal/health-state', dependencies=[Depends(host_auth)])
def health_state(body: dict):
    with db() as conn:
        conn.execute('INSERT INTO health_state(name,data) VALUES(%s,%s) ON CONFLICT(name) DO UPDATE SET data=EXCLUDED.data,checked_at=now()', (body.get('name','range'),Jsonb(body['data'])))
    return {'recorded':True}

@app.post('/internal/instances-destroyed', dependencies=[Depends(host_auth)])
def instances_destroyed(body: dict):
    exercise_id,uid = body.get('exercise_id'),body.get('uid')
    if not exercise_id and not uid:
        raise ValueError('Specify exercise_id or uid; an unscoped destruction report is refused')
    with db() as conn:
        rows = conn.execute('UPDATE instances SET destroyed_at=now() WHERE destroyed_at IS NULL AND (%s::text IS NULL OR practice_id=%s) AND (%s::text IS NULL OR uid=%s) RETURNING id,practice_id,uid', (exercise_id,exercise_id,uid,uid)).fetchall()
        # Only when something was destroyed. The reap timer posts here every ten minutes
        # whether or not a box was running, and 5,494 of the 5,496 rows this had written
        # carried count: 0 - a record that a periodic job ran, filed in the log that is
        # supposed to say what happened to the range.
        if rows:
            audit(conn,'host','instances.destroyed',{'exercise_id':exercise_id,'uid':uid,'reason':body.get('reason','host teardown'),'count':len(rows)})
    return {'destroyed':len(rows)}

@app.post('/internal/web-exchange', dependencies=[Depends(web_auth)])
def web_exchange(body: dict):
    with db() as conn:
        row = conn.execute('UPDATE web_tokens SET used_at=now() WHERE digest=%s AND used_at IS NULL AND expires_at>now() RETURNING uid,auth_version', (digest(body['token']),)).fetchone()
        if not row:
            raise HTTPException(401,'This link expired or has already been used. Run c3t web again.')
        c = get_cadet(conn,row['uid'])
        if not c['active'] or c['auth_version']!=row['auth_version']:
            raise HTTPException(401,'Account session revoked')
        return {'session':sign_session(c['uid'],c['auth_version'],int((now()+timedelta(hours=12)).timestamp()))}

@app.get('/internal/export', dependencies=[Depends(host_auth)])
def export(semester: str | None = None):
    tables = ('cadets','section_history','practices','tasks','attendance','attendance_events','submissions','instances','notes','attestations','htb_windows','htb_assignments','htb_progress','thm_targets','thm_progress','audit_log')
    with db() as conn:
        return {'semester':semester,'exported_at':now(),'tables':{name:conn.execute(f'SELECT * FROM {name}').fetchall() for name in tables}}

@app.get('/internal/report', dependencies=[Depends(host_auth)])
def admin_report(date: str | None = None, week: bool = False):
    with db() as conn:
        return queries.report(conn,{'uid':'host','section':'black','roles':['admin']},date,week)

def thm_set(conn, a, body, admin=False):
    uid = body.get('uid',a['uid'])
    c = get_cadet(conn,uid)
    if uid != a['uid'] and not admin:
        require_staff(a,c)
    percent = body['percent']
    if type(percent) is not int or not 0<=percent<=100:
        raise ValueError('THM percentage must be an integer from 0 to 100')
    path = body.get('path') or {'black':'CPTC','gold':'WEBEX','grey':'FORENSICS','red':'NCL'}[c['section']]
    if path not in ('CPTC','WEBEX','FORENSICS','NCL'):
        raise ValueError('Unknown THM path')
    source = 'admin' if admin or (uid!=a['uid'] and is_admin(a)) else 'section_leader' if uid!=a['uid'] else 'self'
    by = body.get('set_by') if admin else None if source=='self' else a['uid']
    if by:
        get_cadet(conn,by)
    conn.execute('INSERT INTO thm_progress(uid,path,percent,source,set_by,note) VALUES(%s,%s,%s,%s,%s,%s)', (uid,path,percent,source,by,body.get('note')))
    audit(conn,by or a['uid'],'thm.set',{'uid':uid,'percent':percent,'path':path,'source':source})
    return {'uid':uid,'path':path,'percent':percent,'source':source,'set_by':a['uid']}

@app.post('/internal/thm', dependencies=[Depends(host_auth)])
def admin_thm(body: dict):
    with db() as conn:
        return thm_set(conn,{'uid':'host','roles':['admin']},body,admin=True)

@app.get('/internal/thm-exemptions', dependencies=[Depends(host_auth)])
def admin_thm_exemptions():
    with db() as conn:
        return {'exemptions': conn.execute(
            'SELECT section,reason,set_by,set_at FROM thm_exemptions ORDER BY section').fetchall()}


@app.post('/internal/thm-exemptions', dependencies=[Depends(host_auth)])
def admin_thm_exempt(body: dict):
    """Mark a section exempt from TryHackMe for the semester, or lift it.

    Section-level and window-independent on purpose: a licence shortage is a fact about the
    semester, and a per-window row would have to be set again for every window added later.
    """
    section = str(body.get('section') or '')
    if section not in SECTIONS:
        raise ValueError(f"A section is one of {', '.join(sorted(SECTIONS))}.")
    with db() as conn:
        if body.get('clear'):
            gone = conn.execute('DELETE FROM thm_exemptions WHERE section=%s RETURNING section',
                                (section,)).fetchone()
            audit(conn,'host','thm.exempt.clear',{'section':section})
            return {'section':section,'exempt':False,
                    'message':(f'{section} is back on TryHackMe.' if gone
                               else f'{section} was not exempt.')}
        reason = ' '.join(str(body.get('reason') or '').split())[:200]
        if not reason:
            raise ValueError('An exemption needs a reason; it outlives whoever set it.')
        # Whoever typed sudo, when the host knows and the account is on the roster.
        # This was a hardcoded None, so schema.sql's `set_by text REFERENCES cadets(uid)` -
        # there precisely so November's reader knows who decided - could never be filled,
        # and `c3tctl thm exemptions` prints "(set by ...)" only when it is, which was never.
        who = str(body.get('set_by') or '') or None
        if who and not conn.execute('SELECT 1 FROM cadets WHERE uid=%s',(who,)).fetchone():
            who = None
        conn.execute('INSERT INTO thm_exemptions(section,reason,set_by) VALUES(%s,%s,%s)'
                     ' ON CONFLICT(section) DO UPDATE SET reason=EXCLUDED.reason,'
                     ' set_by=EXCLUDED.set_by,set_at=now()', (section, reason, who))
        audit(conn,'host','thm.exempt',{'section':section,'reason':reason,'set_by':who})
        return {'section':section,'exempt':True,'reason':reason,
                'message':f'{section} is exempt from TryHackMe: {reason}'}


# Uploads stop before the disk does. The API's own disk quota (deploy/host/quotas.py) caps
# what hand-ins can hold in total; this is the floor under everything else on the
# filesystem, so a hand-in is never the write that fills it and takes the database with it.
UPLOAD_FLOOR_PERCENT = 10
STORAGE_FULL = ('The range is short of disk space, so uploads are paused. Nothing you have '
                'already handed in is lost; tell your Section Leader.')


def store_artifact(body):
    encoded = body.get('data')
    if not isinstance(encoded,str) or len(encoded)>4*((MAX_ARTIFACT+2)//3):
        raise ValueError('Upload a base64 artifact up to 10 MiB')
    try:
        data = base64.b64decode(encoded,validate=True)
    except (KeyError,ValueError) as exc:
        raise ValueError('Artifact data must be base64') from exc
    if not data or len(data)>MAX_ARTIFACT:
        raise ValueError('Upload a nonempty artifact up to 10 MiB')
    sha = hashlib.sha256(data).hexdigest()
    root = Path(os.getenv('C3T_ARTIFACTS','/srv/c3t/artifacts'))
    root.mkdir(parents=True,exist_ok=True)
    path = root/sha
    if path.exists():
        return sha,str(path)
    disk = shutil.disk_usage(root)
    if disk.free*100 < disk.total*UPLOAD_FLOOR_PERCENT:
        raise HTTPException(507, STORAGE_FULL)
    # Written aside and renamed into place. The name is the content's hash and an existing
    # name is trusted without being read, so a write that died halfway - a full disk, the
    # quota below - must never leave a short file under the real name: every later upload of
    # the same bytes would have been told it succeeded and pointed at the truncated copy.
    part = root/f'.{sha}.{secrets.token_hex(4)}'
    try:
        with part.open('xb') as stream:
            stream.write(data)
        # The directory is mounted only into API/runner. The verifier gets this
        # one file read-only and runs under the cadet UID, so it needs read bits.
        part.chmod(0o644)
        os.replace(part,path)
    except OSError as exc:
        part.unlink(missing_ok=True)
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(507, STORAGE_FULL) from exc
        raise
    return sha,str(path)

DECKS = Path(os.getenv('C3T_DECKS', '/srv/c3t/decks'))
# Kept in step with admin.DECK_URL by hand. Two copies because one is written by the host
# CLI and one is read by a container, and there is no import path between them.
DECK_URL = os.getenv('C3T_DECK_URL', 'https://172.31.1.2/decks/')


def deck_index(conn):
    """The published decks, newest first, each with the link to open on a laptop.

    Served from the API rather than read off nginx, because a workspace cannot reach nginx:
    C3T-INPUT drops every packet a 172.24.0.0/16 address sends this host, by design. The API
    on 172.21.0.10 is the one address a cadet is allowed to talk to, so it is the only place
    this question can be answered from.

    The link itself still points at the host, and that is correct - a deck is a 1 MB slide
    deck for the projector or a laptop, not something to open in a terminal.
    """
    try:
        built = json.loads((DECKS / '.built.json').read_text())
    except (OSError, ValueError):
        built = {}
    lessons = {str(row['date']): row['lesson'] for row in
               conn.execute('SELECT date,lesson FROM practices').fetchall()}
    decks = []
    for date, entry in sorted(built.items(), reverse=True):
        name = str(entry.get('file') or '')
        path = DECKS / name
        decks.append({'date': date, 'file': name, 'url': DECK_URL + name,
                      'lesson': lessons.get(date) or name.removesuffix('.pptx'),
                      'built_at': entry.get('at'),
                      'size': path.stat().st_size if path.is_file() else None,
                      'missing': not path.is_file()})
    return {'decks': decks, 'index_url': DECK_URL, 'today': str(local_date())}


@app.get('/v1/{command}')
def read_command(command: str, exercise_id: str | None = None, uid: str | None = None,
                 section: str | None = None, date: str | None = None, week: bool = False,
                 window_id: str | None = None, artifact_hash: str | None = None,
                 which: str | None = None, a: dict = Depends(actor)):
    # Answered before the database is opened, and before any practice is resolved. A manual is
    # the thing somebody reaches for when the night is not going to plan, so it must not depend
    # on there being a practice today - which is exactly what a route below this one would.
    if command == 'howto':
        return howto_for(a, which)
    with db() as conn:
        if command=='artifact':
            if not artifact_hash or not re.fullmatch(r'[a-f0-9]{64}',artifact_hash):
                raise HTTPException(404,'Unknown artifact')
            # Three ways a file belongs to somebody: handed in against a task, filed against
            # their HTB box, or dropped from their laptop as "just keep it". The third leaves
            # only an audit row, and without it the drop page promised a download - "fetch it
            # on the box with c3t review --download" - that this answered with 403.
            owners = conn.execute(
                'SELECT DISTINCT c.* FROM cadets c JOIN submissions s ON c.uid=s.uid WHERE s.artifact_hash=%s'
                ' UNION SELECT c.* FROM cadets c JOIN htb_progress h ON c.uid=h.uid WHERE h.evidence_path=%s'
                " UNION SELECT c.* FROM cadets c JOIN audit_log l ON c.uid=l.actor"
                " WHERE l.action='evidence.drop' AND l.data->>'artifact_hash'=%s",
                (artifact_hash,artifact_hash,artifact_hash)).fetchall()
            if not any(can_view(a,c) for c in owners):
                raise HTTPException(403,'Artifact is outside your authorized record')
            path = Path(os.getenv('C3T_ARTIFACTS','/srv/c3t/artifacts'))/artifact_hash
            if not path.is_file():
                raise HTTPException(404,'Artifact unavailable')
            return {'artifact_hash':artifact_hash,'data':base64.b64encode(path.read_bytes()).decode()}
        if command in ('async','htb'):
            result = queries.async_rows(conn,a,window_id)
            if command=='htb':
                result['cadets'] = [c for c in result['cadets'] if c['uid']==(uid or a['uid'])]
            return result
        if command=='history':
            return {'submissions':conn.execute('SELECT * FROM submissions WHERE uid=%s ORDER BY submitted_at', (a['uid'],)).fetchall(), 'attendance':conn.execute('SELECT * FROM attendance WHERE uid=%s ORDER BY practice_id', (a['uid'],)).fetchall()}
        if command=='report':
            require_staff(a)
            return queries.report(conn,a,date,week)
        if command=='plan':
            require_staff(a)
            mine = conn.execute('SELECT practice_date,section,state,pull_number,pull_url,detail,body,updated_at'
                                ' FROM section_plans WHERE section=%s ORDER BY practice_date',(a['section'],)).fetchall()
            have = {str(row['practice_date']) for row in mine}
            dates = conn.execute("SELECT id,date,lesson FROM practices WHERE date>=%s"
                                 " AND (definition IS NULL OR definition->>'origin' IS DISTINCT FROM 'section-plan')"
                                 ' ORDER BY date LIMIT 8',(local_date(),)).fetchall()
            for row in dates:
                row['written'] = str(row['date']) in have
            asked = conn.execute('SELECT id,summary,state,note,practice_date,created_at FROM target_requests'
                                 ' WHERE uid=%s ORDER BY created_at DESC LIMIT 10',(a['uid'],)).fetchall()
            return {'section':a['section'],'name':a['full_name'],'dates':dates,'plans':mine,
                    'targets':plans.targets(),'limits':plans.limits(),'requests':asked}
        if command=='decks':
            return deck_index(conn)
        if command=='exercises':
            # `today` travels with the rows so the CLI archives against the range's own date
            # rather than the clock in whatever container happens to be asking.
            return {'today':str(local_date()),
                    'exercises':numbered(conn,conn.execute('SELECT id,date,lesson,kind,definition IS NOT NULL deployed,definition->>\'opens\' opens,definition->>\'closes\' closes,definition->>\'origin\' origin,definition->>\'section\' section FROM practices ORDER BY date,id').fetchall())}
        try:
            p = queries.practice(conn,exercise_id,actor=a)
        except HTTPException as exc:
            if command!='status' or exc.status_code!=404:
                raise
            return {'account':{k:a[k] for k in ('uid','full_name','section','roles')},
                    'practice':{'id':None,'lesson':'No practice scheduled today','date':local_date(),'kind':None,'lab':False,'window_start':None,'window_end':None},
                    'available':numbered(conn,conn.execute("SELECT id,date,lesson,definition IS NOT NULL deployed FROM practices WHERE date>=%s ORDER BY date,id LIMIT 5",(local_date(),)).fetchall()),
                    'progress':{'required_complete':0,'required_total':0,'notes_required':False,'notes_submitted':False},
                    'attendance':'No practice window active','async':queries.async_rows(conn,{**a,'roles':['guest']}),
                    'demo_warning':'DEMO account: work never reaches a personal record.' if a['uid']=='demo' else None}
        if command=='lab':
            return lab_guide(p)
        if command=='roster':
            require_staff(a)
            return queries.roster(conn,p,a,section)
        if command=='progress':
            require_staff(a)
            return {'practice':p['id'],'cadets':[queries.progress(conn,p,c) for c in queries.scoped_cadets(conn,a,section) if c['uid']!='demo']}
        if command=='review' and not uid:
            # The queue. `c3t review` needed a cadet's name, so a Section Leader had to
            # already know who had handed something in and on which task - and nothing
            # anywhere listed that. The design of these nights is deliberately paper-graded
            # (every team task is verify: manual, and the manifests say so), which makes a
            # sign-off the only route to a mark; the half that was missing was any way to
            # see what was waiting for one. One upload sat unreviewed for twenty days.
            require_staff(a)
            scoped = {c['uid'] for c in queries.scoped_cadets(conn,a,section)}
            # "Nobody has decided this yet", not "this row carries no decision".
            #
            # submissions is append-only - there is no UPDATE anywhere in this file - so a
            # sign-off inserts a second row rather than marking the first. Keyed off the
            # upload row's own reviewed_by, the queue never drained: the original upload kept
            # reviewed_by IS NULL for ever, so a hand-in stayed listed after it was accepted
            # and the brief's "oldest for N days" counted up without end.
            #
            # A later decision for the same cadet and task clears it; a re-upload after a
            # rejection puts it back, because that upload's id is higher than the rejection's.
            waiting = [row for row in conn.execute(
                'SELECT s.uid,s.task_id,s.submitted_at,s.artifact_hash,s.evidence,'
                ' t.text,t.tier,t.points,t.verify'
                ' FROM submissions s JOIN tasks t'
                '   ON t.practice_id=s.practice_id AND t.task_id=s.task_id'
                ' WHERE s.practice_id=%s'
                '   AND s.artifact_hash IS NOT NULL AND NOT s.accepted AND NOT s.verifier_error'
                '   AND NOT EXISTS (SELECT 1 FROM submissions d'
                '                    WHERE d.practice_id=s.practice_id AND d.uid=s.uid'
                '                      AND d.task_id=s.task_id AND d.id > s.id'
                '                      AND (d.reviewed_by IS NOT NULL OR d.accepted))'
                ' ORDER BY s.submitted_at', (p['id'],)).fetchall()
                if row['uid'] in scoped]
            return {'practice':p['id'],'waiting':waiting,
                    'message':('Nothing is waiting for a sign-off.' if not waiting else
                               f'{len(waiting)} hand-in(s) waiting for a sign-off.')}
        if command=='review':
            target = get_cadet(conn,uid or a['uid'])
            require_staff(a,target)
            return {'progress':queries.progress(conn,p,target),'notes':conn.execute('SELECT * FROM notes WHERE practice_id=%s AND uid=%s',(p['id'],target['uid'])).fetchall(),'submissions':conn.execute('SELECT * FROM submissions WHERE practice_id=%s AND uid=%s ORDER BY submitted_at',(p['id'],target['uid'])).fetchall()}
        if command not in ('status','tasks'):
            raise HTTPException(404,'Unknown command')
        own = queries.progress(conn,p,a)
        if command=='tasks':
            return {'practice':p['id'],'tasks':own['tasks']}
        attendance = conn.execute('SELECT status FROM attendance WHERE practice_id=%s AND uid=%s',(p['id'],a['uid'])).fetchone()
        return {'account':{k:a[k] for k in ('uid','full_name','section','roles')},
                'practice':{**{k:p[k] for k in ('id','lesson','date','kind','window_start','window_end')},
                            'lab':(p['definition'] or {}).get('origin')=='lab'}, 'progress':own,
                'attendance':attendance['status'] if attendance else 'DRAFT ONLY — awaiting Section Leader confirmation',
                'demo_warning':'DEMO account: no work or attendance reaches a personal record.' if a['uid']=='demo' else None,
                'async':queries.async_rows(conn,{**a,'roles':['guest']})}

@app.post('/v1/{command:path}')
def write_command(command: str, body: dict, a: dict = Depends(actor)):
    with db() as conn:
        if command=='web':
            token = secrets.token_urlsafe(32)
            conn.execute('INSERT INTO web_tokens(digest,uid,auth_version,expires_at) VALUES(%s,%s,%s,%s)', (digest(token),a['uid'],a['auth_version'],now()+timedelta(minutes=5)))
            conn.execute('DELETE FROM web_tokens WHERE expires_at<now()')
            return {'url':os.getenv('C3T_PUBLIC_URL','https://172.31.1.2').rstrip('/')+'/auth/'+token,'message':'Open within 5 minutes, single use; browser session lasts 12 hours.'}
        if command=='thm':
            return thm_set(conn,a,body)
        if command.startswith('htb/'):
            return htb_write(conn,a,command[4:],body)
        if command=='plan':
            require_staff(a)
            date = str(body.get('date') or '').strip()
            if not conn.execute("SELECT 1 FROM practices WHERE date=%s"
                                " AND (definition IS NULL OR definition->>'origin' IS DISTINCT FROM 'section-plan')",
                                (date,)).fetchone():
                raise ValueError(f'{date or "That"} is not a practice date. `c3t plan` lists the ones that are.')
            text = plans.validated({**body,'submitted_by':body.get('submitted_by') or a['full_name']},
                                   a['section'],date)
            # Same branch every time for a date and section, so writing the plan again
            # updates the pull request that is already open instead of opening a second.
            conn.execute('INSERT INTO section_plans(practice_date,section,uid,body,state,detail)'
                         " VALUES(%s,%s,%s,%s,'pending',NULL)"
                         ' ON CONFLICT(practice_date,section) DO UPDATE SET uid=EXCLUDED.uid,'
                         " body=EXCLUDED.body,state='pending',detail=NULL,updated_at=now()",
                         (date,a['section'],a['uid'],text))
            audit(conn,a['uid'],'plan.write',{'date':date,'section':a['section']})
            return {'queued':True,'date':date,'section':a['section'],'body':text,
                    'message':'Held for the host to open the pull request, within five minutes. '
                              'Run c3t plan again to see it land, and the XO still merges it.'}
        if command=='target-request':
            require_staff(a)
            summary = ' '.join(str(body.get('summary') or '').split())[:180]
            detail = ' '.join(str(body.get('detail') or '').split())[:1200]
            if len(summary) < 10:
                raise ValueError('Say in a line what the box should be, so somebody can build it.')
            date = str(body.get('date') or '').strip() or None
            row = conn.execute('INSERT INTO target_requests(uid,section,practice_date,summary,detail)'
                               ' VALUES(%s,%s,%s,%s,%s) RETURNING id',
                               (a['uid'],a['section'],date,summary,detail)).fetchone()
            audit(conn,a['uid'],'target.request',{'id':row['id'],'summary':summary})
            return {'requested':True,'id':row['id'],
                    'message':'Asked for. The CIC sees it at their next login, and you will see '
                              'it in c3t plan --show until it is answered.'}
        if command=='reset':
            # A cadet should be able to rebuild their own container on a Tuesday. It used
            # to need an open practice, because reset meant "rebuild the instance", so on
            # every night that was not a practice night the one repair they can perform
            # themselves answered "no scheduled practice" and left them stuck.
            return rebuild(conn,a,body.get('exercise_id'))
        p = queries.practice(conn,body.get('exercise_id'),require_open=command not in ('roster/confirm','review','attest'),actor=a)
        if command=='review' and not body.get('exercise_id'):
            require_named_instrument(conn,a,p)
        if command=='roster/confirm':
            require_staff(a)
            rows = queries.roster(conn,p,a,body.get('section'))['roster']
            changes = body.get('statuses',{})
            allowed = {r['uid'] for r in rows}
            if set(changes)-allowed or 'demo' in changes:
                raise HTTPException(403,'Roster changes must name cadets in your authorized section; demo never counts.')
            written, signed = 0, []
            for r in rows:
                # A decision somebody made survives a later run; one this command defaulted
                # does not. The distinction matters because the loop below writes a row for
                # every cadet in scope, not just the named ones, so the first confirm of the
                # night manufactures a full set of login-evidence rows. Skipping on the mere
                # presence of a row therefore froze those defaults: a cadet marked absent at
                # 1635 because they had not logged in yet stayed absent for the season, and
                # the 1815 re-run that should have corrected it wrote nothing and said so
                # only as a count of zero.
                if r['uid'] not in changes and r['confirmed'] and not r['confirmed']['evidence_default']:
                    continue
                written += 1
                signed.append(r['uid'])
                entry = changes.get(r['uid'],{'status':'present' if r['first_seen'] else 'absent'})
                if entry.get('status') not in ('present','late','absent','excused'):
                    raise ValueError('Invalid attendance status')
                if entry['status']=='excused' and not entry.get('reason','').strip():
                    raise ValueError('Excused attendance requires a reason')
                conn.execute('INSERT INTO attendance(practice_id,uid,section,status,reason,confirmed_by,evidence_default) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(practice_id,uid) DO UPDATE SET section=EXCLUDED.section,status=EXCLUDED.status,reason=EXCLUDED.reason,confirmed_by=EXCLUDED.confirmed_by,confirmed_at=now(),evidence_default=EXCLUDED.evidence_default', (p['id'],r['uid'],r['section'],entry['status'],entry.get('reason'),a['uid'],r['uid'] not in changes))
            # The uids actually written, not the whole scope. A call that skipped everybody
            # was leaving a row claiming the entire section had been confirmed.
            audit(conn,a['uid'],'roster.confirm',{'practice':p['id'],'uids':sorted(signed),'skipped':sorted(allowed-set(signed)),'overrides':changes})
            return {'confirmed_by':a['uid'],'practice':p['id'],'count':written}
        if command=='attest':
            if body.get('statement') != ATTESTATION:
                raise ValueError('Use c3t attest --agree to explicitly affirm: '+ATTESTATION)
            conn.execute('INSERT INTO attestations(practice_id,uid,statement) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING',(p['id'],a['uid'],ATTESTATION))
            audit(conn,a['uid'],'assessment.attest',{'practice':p['id']})
            return {'attested':True,'statement':ATTESTATION,'message':'This records your affirmation; it is not technical enforcement.'}
        if command in ('start','reset','extend'):
            return instance_action(conn,a,p,command)
        if command=='notes':
            text = body.get('body','').strip()
            if not text or len(text)>200000:
                raise ValueError('Notes must contain between 1 and 200000 characters')
            conn.execute('INSERT INTO notes(practice_id,uid,body) VALUES(%s,%s,%s) ON CONFLICT(practice_id,uid) DO UPDATE SET body=EXCLUDED.body,submitted_at=now()', (p['id'],a['uid'],text))
            return {'saved':True,'message':'Deliverable saved.'}
        if command=='hint':
            if p['definition']['mode']=='assessment':
                raise HTTPException(403,'Hints are disabled during assessment')
            index = int(body.get('hint_id',1))-1
            # A lab's hints belong to its tasks: `c3t hint 3` is the hint for task 3. It is
            # there from the start and costs nothing but the record that it was taken, which
            # is what tells a lead afterwards where the room got stuck.
            by_task = {task['id']: task['hint'] for task in p['definition'].get('tasks') or []
                       if task.get('hint')}
            if by_task:
                if index+1 not in by_task:
                    raise HTTPException(404, f'Task {index+1} has no hint. Tasks that do: '
                                             + ', '.join(str(number) for number in sorted(by_task)))
                audit(conn,a['uid'],'hint.read',{'practice':p['id'],'task':index+1})
                return {'hint':by_task[index+1],'task':index+1}
            hints = p['definition'].get('hints',[])
            if not 0<=index<len(hints):
                raise HTTPException(404,'No such hint')
            start = conn.execute('SELECT min(started_at) at FROM instances WHERE practice_id=%s AND uid=%s',(p['id'],a['uid'])).fetchone()['at']
            if not start or now()<start+timedelta(minutes=hints[index]['after_minutes']):
                raise HTTPException(409,'This hint is not available yet; time begins when you start.')
            audit(conn,a['uid'],'hint.read',{'practice':p['id'],'hint':index+1})
            return {'hint':hints[index]['text']}
        if command in ('submit','check','upload','review'):
            return submit(conn,a,p,command,body)
        raise HTTPException(404,'Unknown command')

def lab_guide(p):
    """What a cadet reads instead of a deck: tonight's lab, and how to work it.

    Built from the staged exercise and limited to what is written for a cadet. The tasks are
    not in here - `c3t tasks` shows those with what each one is worth - and nothing a task
    accepts ever is. Readable before the lab opens, so a lead can read it the night before.
    """
    definition = p['definition'] or {}
    if not definition.get('guide'):
        if not definition:
            raise HTTPException(409, f"The lab for {p['lesson']} on {p['date']} is staged at 0300 "
                                     'the night before. c3t exercises lists what is ahead.')
        raise HTTPException(404, f"{p['lesson']} is not a lab; it has no guide. c3t tasks lists its work.")
    target = (definition.get('target') or {}).get('profile') != 'none'
    files = '~/exercises/' + p['id'] + '/'
    return {'practice': p['id'], 'role': 'lab', 'title': definition.get('title') or p['lesson'],
            'subtitle': definition.get('summary') or '', 'lesson': p['lesson'], 'date': str(p['date']),
            'scenario': definition.get('scenario'), 'objectives': definition.get('objectives') or [],
            'tools': definition.get('tools') or [], 'opens': definition.get('opens'),
            'closes': definition.get('closes'), 'files': files, 'target': target,
            'tasks': len(definition.get('tasks') or []),
            'core': sum(1 for task in definition.get('tasks') or [] if task.get('tier') == 'all'),
            'body': definition['guide']}

def require_named_instrument(conn,a,p):
    """Refuse `c3t review` with no --exercise on a night that also has Drill Boards.

    review is the one write exempt from require_open, and its task ids start at 1 on
    every instrument. So on a board night an unqualified review resolves to the team
    practice and records the sign-off against that practice's task of the same number:
    HTTP 200, no warning, the board still reading 0/3, and the assessment record quietly
    wrong. There is no safe default here - only a question the caller has to answer.
    """
    boards = conn.execute("SELECT id FROM practices WHERE date=%s AND definition->>'origin'='section-plan' ORDER BY id",(p['date'],)).fetchall()
    if not boards:
        return
    mine = next((b['id'] for b in boards if b['id'].endswith('-'+a['section'])),boards[0]['id'])
    raise HTTPException(409,f"This date has section Drill Boards as well as the team practice, so name the one you mean. Your board: c3t --exercise {mine} review UID --task N --accept --reason \"...\" - the team practice is --exercise {p['id']}.")

def grade_answer(task,given):
    """Compare what a cadet typed with what the drill accepts.

    Whitespace is collapsed and case ignored unless the plan asked for exact, because the
    alternative is a cadet who found the right answer being told they did not. Nothing here
    is a regular expression or a pattern: a Section Leader writes the answers and this
    compares strings, which is what makes the verifier safe to let them write.
    """
    definition = task['definition'] or {}
    accepted = [str(answer) for answer in (definition.get('answers') or [])]
    if not accepted:
        raise ValueError('This drill is answer-graded but carries no accepted answer; tell your Section Leader.')
    exact = bool(definition.get('answer_exact'))
    def shape(value):
        value = ' '.join(str(value).split())
        return value if exact else value.casefold()
    hit = shape(given) in {shape(answer) for answer in accepted}
    return hit,('Answer accepted' if hit else 'Not what this drill is looking for; try again.')

def numbered(conn,rows):
    """Stamp each row with the number a cadet types after --exercise."""
    index = queries.numbers(conn)
    for row in rows:
        row['number'] = index.get(row['id'])
    return rows

def rebuild(conn,a,exercise_id=None):
    """Rebuild this cadet's workspace, and their instance too when one is running.

    The workspace half never depends on a practice: it is the cadet's own container, the
    thing that goes wrong, and the only repair they can make without an administrator.
    Their home directory is a bind mount and survives all of it.
    """
    try:
        p = queries.practice(conn,exercise_id,require_open=True,actor=a)
    except HTTPException:
        p = None
    if p and p['definition'].get('origin')=='section-plan' and p['definition']['target']['profile']=='none':
        p = None
    if p and conn.execute('SELECT 1 FROM instances WHERE practice_id=%s AND uid=%s AND destroyed_at IS NULL',(p['id'],a['uid'])).fetchone():
        return instance_action(conn,a,p,'reset')
    result = runner('/rebuild',{'uid':a['uid'],'index':a['roster_index'],'unix_uid':a['unix_uid'],
                                'unix_gid':a['unix_gid'],'section':a['section']})
    audit(conn,a['uid'],'workspace.rebuild',{'practice':p['id'] if p else None})
    return {**result,'rebuilt':True,
            'message':'Workspace rebuilt from the image. Your home directory is untouched.'}

def instance_action(conn,a,p,command):
    if p['definition'].get('origin')=='section-plan' and p['definition']['target']['profile']=='none':
        raise HTTPException(409,f"This board has no target: the drills are signed off by your Section Leader. See them with: c3t --exercise {p['id']} tasks")
    if p['definition']['mode']=='assessment' and not conn.execute('SELECT 1 FROM attestations WHERE practice_id=%s AND uid=%s',(p['id'],a['uid'])).fetchone():
        raise HTTPException(403,'Run c3t attest --agree before starting this assessment.')
    # One advisory lock serializes each account/exercise across concurrent API requests.
    conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',(a['uid']+':'+p['id'],))
    old = conn.execute('SELECT * FROM instances WHERE practice_id=%s AND uid=%s AND destroyed_at IS NULL',(p['id'],a['uid'])).fetchone()
    if command=='extend':
        if not old or old['expires_at']<=now():
            raise HTTPException(409,'No live instance to extend; run c3t start.')
        expires = min(old['expires_at']+timedelta(minutes=60),validate_time(p['definition']['closes']))
        result = runner('/extend',{'uid':a['uid'],'exercise_id':p['id'],'expires_at':expires.isoformat()})
        conn.execute('UPDATE instances SET expires_at=%s WHERE id=%s',(expires,old['id']))
        return result
    result = runner('/'+command,{'uid':a['uid'],'index':a['roster_index'],'unix_uid':a['unix_uid'],'unix_gid':a['unix_gid'],'section':a['section'],'exercise':p['definition']})
    expires = validate_time(result['expires_at'])
    if old and (command=='reset' or old['expires_at']<=now()):
        conn.execute('UPDATE instances SET destroyed_at=now() WHERE id=%s',(old['id'],))
        old = None
    if not old:
        conn.execute('INSERT INTO instances(practice_id,uid,profile,target_ip,runner_id,expires_at) VALUES(%s,%s,%s,%s,%s,%s)', (p['id'],a['uid'],result['profile'],result.get('target_ip'),str(result.get('instance_id','')),expires))
    add_attendance(conn,a['uid'])
    audit(conn,a['uid'],'instance.'+command,{'practice':p['id'],'runner_id':result.get('instance_id')})
    answer = {**result,'rule':'NO AI assistance during practice (1630–1820); ordinary search-result AI overviews are the exception.','progress':queries.progress(conn,p,a)}
    if p['definition'].get('origin')=='lab':
        # Where the lab is, said at the moment it exists. A cadet who has just run
        # `c3t start` is looking at this screen and nowhere else.
        answer['lab'] = {'files':'~/exercises/'+p['id']+'/' if p['definition'].get('has_files') else None,
                         'title':p['definition'].get('title')}
    return answer

def submit(conn,a,p,command,body):
    task_id = int(body['task_id'])
    task = conn.execute('SELECT * FROM tasks WHERE practice_id=%s AND task_id=%s',(p['id'],task_id)).fetchone()
    if not task:
        raise HTTPException(404,'Unknown task')
    uid, reviewed, sha, error, score = a['uid'],None,None,False,None
    awaiting = False
    if command=='review':
        uid = body['uid']
        target = get_cadet(conn,uid)
        # require_staff passes when the target is the actor, because can_view's first clause
        # is what lets anybody read their own record. On a grading route that means a Section
        # Leader, XO or CIC could accept their own manual task and have it recorded as a staff
        # sign-off. A second person is the whole point of a manual decision.
        if uid==a['uid']:
            raise HTTPException(403,'A manual sign-off has to come from somebody else; ask your Section Leader, XO or CIC.')
        require_staff(a,target)
        section = (p['definition'] or {}).get('section')
        if section and target['section']!=section and not is_admin(a):
            raise HTTPException(403,f"{p['id']} is the {section} section's Drill Board and {uid} is in {target['section']}.")
        reviewed = a['uid']
        evidence = body.get('evidence','').strip()
        if not evidence or type(body.get('accepted')) is not bool:
            raise ValueError('A manual decision requires accepted=true/false and a written rationale')
        accepted = body['accepted']
        # Partial credit. Without it every task was all or nothing, so a Section Leader looking
        # at work that was most of the way there had to call it a pass or a zero and write the
        # truth in the rationale where nothing could count it.
        if body.get('score') is not None:
            if type(body['score']) is not int or not 0 <= body['score'] <= task['points']:
                raise ValueError(f"A score is a whole number from 0 to {task['points']}, "
                                 f"which is what task {task_id} is worth.")
            score = body['score']
    else:
        # An instance is required because work is done on a box, and there has to be a box.
        # When the exercise has no target there is nothing to require, and insisting on one
        # was a dead end rather than a safeguard: a Drill Board whose plan declines a box is
        # not written under /srv/c3t/exercises, so runner.manifest() cannot resolve it and
        # `c3t start` refuses by design - correctly, there is nothing to start. But submit
        # then refused too, so a platform-graded drill on such a board could not be handed in
        # by any route at all.
        #
        # That was live, not hypothetical. All four boards on 08 OCT had profile 'none' and
        # carried two or three answer and flag drills each: ten drills the platform was ready
        # to mark and no cadet could submit. Same shape on 16 SEP.
        targetless = (p['definition'].get('target') or {}).get('profile') == 'none'
        if not targetless and not conn.execute(
                'SELECT 1 FROM instances WHERE practice_id=%s AND uid=%s',(p['id'],uid)).fetchone():
            raise HTTPException(409,'Run c3t start before submitting work.')
        if command=='submit':
            if task['verify'] not in ('flag','answer'):
                raise ValueError('This task is not answered at the command line; use check or upload.')
            given = str(body.get('flag',''))
            if task['verify']=='answer':
                accepted,evidence = grade_answer(task,given)
            else:
                accepted = hmac.compare_digest(given,flag(uid,p['id'],task_id))
                evidence = 'Per-account flag accepted' if accepted else 'Flag rejected for this account'
        elif command=='check':
            if task['verify']!='script':
                raise ValueError('This task is not script-verified.')
            try:
                result = runner('/verify',{'uid':uid,'exercise_id':p['id'],'task_id':task_id})
                accepted,error,evidence = bool(result['accepted']),bool(result.get('error')),str(result.get('evidence',''))
            except HTTPException:
                accepted,error,evidence = False,True,'Verifier unavailable — Section Leader may review this task manually.'
        else:
            if task['verify'] not in ('artifact','manual'):
                raise ValueError('This task does not accept an artifact.')
            sha,path = store_artifact(body)
            accepted,evidence = task['verify']=='artifact',f'Artifact SHA256 {sha}'
            said = ' '.join(str(body.get('note') or '').split())[:600]
            if said:
                evidence += f'\nCadet note: {said}'
            if task['definition'].get('check') and task['verify']=='artifact':
                try:
                    result = runner('/verify',{'uid':uid,'exercise_id':p['id'],'task_id':task_id,'artifact_path':path})
                    accepted,error = bool(result['accepted']),bool(result.get('error'))
                    evidence += '\n'+str(result.get('evidence',''))
                except HTTPException:
                    accepted,error = False,True
                    evidence += '\nVerifier unavailable — Section Leader may review manually.'
            elif task['verify']=='manual':
                evidence += '\nAwaiting Section Leader review'
                # Said out loud, because accepted=false is the only other thing the caller
                # has to go on and it is indistinguishable from a rejection. Every team task
                # on every night is manual, so this is the ordinary outcome of doing the work
                # correctly - and the CLI was printing it in red as "[FAIL] not accepted".
                awaiting = True
    if error:
        accepted = False
    conn.execute('INSERT INTO submissions(practice_id,task_id,uid,accepted,evidence,verifier_error,artifact_hash,reviewed_by,score) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)', (p['id'],task_id,uid,accepted,evidence[:16000],error,sha,reviewed,score))
    audit(conn,a['uid'],'task.'+command,{'practice':p['id'],'task':task_id,'uid':uid,'accepted':accepted,'verifier_error':error,'score':score})
    return {'accepted':accepted,'verifier_error':error,'evidence':evidence,'artifact_hash':sha,
            'score':score,'awaiting_review':awaiting}

def htb_write(conn,a,action,body):
    rows = queries.async_rows(conn,a,body.get('window_id'))
    if not rows['window']:
        raise HTTPException(409,'No HTB window is active.')
    window = rows['window']['id']
    uid = body.get('uid',a['uid'])
    if uid!=a['uid']:
        require_staff(a,get_cadet(conn,uid))
    if action=='review':
        if uid==a['uid']:
            raise HTTPException(403,'A manual sign-off has to come from somebody else; ask your Section Leader, XO or CIC.')
        require_staff(a,get_cadet(conn,uid))
        if type(body.get('accepted')) is not bool:
            raise ValueError('Specify an explicit accepted decision')
        existing = conn.execute('SELECT * FROM htb_progress WHERE window_id=%s AND uid=%s',(window,uid)).fetchone()
        if not existing or existing['state']!='complete':
            raise HTTPException(409,'There is no complete claim to review.')
        if body['accepted']:
            conn.execute('UPDATE htb_progress SET confirmed_by=%s,confirmed_at=now() WHERE window_id=%s AND uid=%s',(a['uid'],window,uid))
        else:
            conn.execute("UPDATE htb_progress SET state='in_progress',confirmed_by=NULL,confirmed_at=NULL,updated_at=now() WHERE window_id=%s AND uid=%s",(window,uid))
        audit(conn,a['uid'],'htb.review',{'uid':uid,'window':window,'accepted':body['accepted'],'reason':body.get('reason','')})
        return {'reviewed':True,'accepted':body['accepted']}
    if uid!=a['uid']:
        raise HTTPException(403,'Only the account owner makes HTB claims; staff review them.')
    # A claim belongs inside its window, the way every exercise submission belongs inside its
    # practice window. Checked here rather than in the read path so staff can still review a
    # closed window and everyone can still read one.
    if not rows['window']['opens'] <= local_date() <= rows['window']['closes']:
        raise HTTPException(409,f"HTB window {window} runs {rows['window']['opens']} to "
                                f"{rows['window']['closes']}; a claim is recorded inside its window.")
    existing = conn.execute('SELECT * FROM htb_progress WHERE window_id=%s AND uid=%s',(window,uid)).fetchone()
    if action=='evidence':
        sha,_ = store_artifact(body)
        if not existing:
            conn.execute("INSERT INTO htb_progress(window_id,uid,state,evidence_path) VALUES(%s,%s,'not_started',%s)",(window,uid,sha))
        else:
            conn.execute('UPDATE htb_progress SET evidence_path=%s,updated_at=now() WHERE window_id=%s AND uid=%s',(sha,window,uid))
        return {'artifact_hash':sha}
    states = {'start':'in_progress','user':'user','root':'complete'}
    if action not in states:
        raise HTTPException(404,'Unknown HTB action')
    writeup = body.get('writeup') or (existing or {}).get('writeup')
    if action=='root' and (not writeup or not writeup.strip()):
        raise ValueError('A writeup is required to mark an HTB box complete. Use c3t htb root --notes.')
    state = states[action]
    if existing and ['not_started','in_progress','user','complete'].index(existing['state'])>['not_started','in_progress','user','complete'].index(state):
        state = existing['state']
    conn.execute('INSERT INTO htb_progress(window_id,uid,state,user_at,root_at,writeup) VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(window_id,uid) DO UPDATE SET state=EXCLUDED.state,user_at=coalesce(htb_progress.user_at,EXCLUDED.user_at),root_at=coalesce(htb_progress.root_at,EXCLUDED.root_at),writeup=coalesce(EXCLUDED.writeup,htb_progress.writeup),confirmed_by=NULL,confirmed_at=NULL,updated_at=now()', (window,uid,state,now() if action in ('user','root') else None,now() if action=='root' else None,writeup))
    audit(conn,uid,'htb.'+action,{'window':window,'state':state})
    return {'window':window,'state':state,'source':'self'}


# ------------------------------------------------------------------------------------------
# THE DROP PAGE.
#
# A cadet cannot copy a file onto this range. c3t-shell refuses SSH_ORIGINAL_COMMAND, so scp
# and sftp are both closed, and that is deliberate: the force-shell is what guarantees every
# session goes through c3t-login and becomes attendance. The cost of it is that a screenshot -
# the single most common thing an HTB writeup needs - had nowhere to go.
#
# So the file never touches the box. `c3t evidence` prints a link, the cadet opens it on the
# laptop that has the screenshot, and the file goes from that laptop into the record. What
# lands is an artifact, stored by exactly the code path `c3t upload` already uses, and if they
# do want it on the box afterwards `c3t review --download <hash>` fetches it.
#
# AUTHENTICATION is the browser session `c3t web` already issues: SSH-proven, twelve hours,
# revoked with the account. No new credential and no new secret. The POST additionally
# requires a JSON content type and a header only same-origin script can set, so a page on
# another site cannot post on a signed-in cadet's behalf even if a browser ignored SameSite.

DROP_TYPES = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'gif': 'image/gif',
              'webp': 'image/webp', 'pdf': 'application/pdf', 'txt': 'text/plain',
              'log': 'text/plain', 'md': 'text/plain', 'pcap': 'application/vnd.tcpdump.pcap',
              'pcapng': 'application/vnd.tcpdump.pcap'}

DROP_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Hand in evidence - C3T</title>
<style>
 :root {{ color-scheme: dark; --ink:#e8e6e1; --dim:#8a8a8a; --gold:#bf9a6a; --ok:#5fbf7f;
          --bad:#e05252; --panel:#1b1c1e; --edge:#2e3033; }}
 body {{ margin:0; background:#121314; color:var(--ink); font:15px/1.55 ui-sans-serif,system-ui,sans-serif; }}
 main {{ max-width:34rem; margin:0 auto; padding:2rem 1rem 4rem; }}
 h1 {{ font-size:1.35rem; margin:0 0 .2rem; letter-spacing:.01em; }}
 .who {{ color:var(--dim); margin:0 0 1.6rem; font-size:.92rem; }}
 fieldset {{ border:1px solid var(--edge); border-radius:10px; padding:1rem 1.1rem 1.2rem; margin:0 0 1rem; background:var(--panel); }}
 legend {{ color:var(--gold); font-size:.78rem; letter-spacing:.09em; text-transform:uppercase; padding:0 .4rem; }}
 label {{ display:block; margin:.45rem 0; }}
 input[type=file] {{ width:100%; padding:.7rem 0; }}
 textarea {{ width:100%; box-sizing:border-box; background:#141517; color:var(--ink);
             border:1px solid var(--edge); border-radius:6px; padding:.55rem; font:inherit; min-height:4.5rem; }}
 button {{ background:var(--gold); color:#161616; border:0; border-radius:6px; padding:.7rem 1.4rem;
           font:600 15px/1 inherit; cursor:pointer; }}
 button[disabled] {{ opacity:.5; cursor:default; }}
 #said {{ margin-top:1rem; min-height:1.4rem; }}
 .ok {{ color:var(--ok); }} .bad {{ color:var(--bad); }} .dim {{ color:var(--dim); }}
 code {{ font-family:ui-monospace,monospace; font-size:.86em; word-break:break-all; }}
</style></head><body><main>
<h1>Hand in evidence</h1>
<p class="who">{name} &middot; {section} section &middot; this link expires with your browser session</p>
<form id="drop">
 <fieldset><legend>The file</legend>
  <input id="file" type="file" accept="image/*,.pdf,.txt,.log,.md,.pcap,.pcapng" required>
  <p class="dim">Up to 10 MB. Screenshot, photo of a screen, capture or notes.</p>
 </fieldset>
 <fieldset><legend>What it is for</legend>
{task_choice}
  <label><input type="radio" name="purpose" value="htb"{htb_checked}> My Hack The Box box, {window}</label>
  <label><input type="radio" name="purpose" value="keep"> Just keep it, I will attach it myself</label>
 </fieldset>
 <fieldset><legend>Note, optional</legend>
  <textarea id="note" maxlength="600" placeholder="What this shows."></textarea>
 </fieldset>
 <button id="go" type="submit">Hand it in</button>
</form>
<p id="said"></p>
<script src="/drop/app.js"></script>
</main></body></html>"""

DROP_SCRIPT = """'use strict';
// External rather than inline: the range's Content-Security-Policy is default-src 'self'
// with no unsafe-inline for script, which is the right setting for a page whose URLs carry
// credentials. So this file is served from the same origin instead of being loosened.
var form = document.getElementById('drop'), said = document.getElementById('said'),
    go = document.getElementById('go'), picker = document.getElementById('task_id');
function say(text, kind) { said.textContent = text; said.className = kind || ''; }
// The task picker is only meaningful for the task option. Greying it out the rest of the
// time is the difference between a form that explains itself and one you have to be told
// about, which is the whole reason this page exists rather than a second c3t command.
function syncPicker() {
  if (!picker) { return; }
  var chosen = form.querySelector('input[name=purpose]:checked');
  picker.disabled = !chosen || chosen.value !== 'task';
}
Array.prototype.forEach.call(form.querySelectorAll('input[name=purpose]'), function (radio) {
  radio.addEventListener('change', syncPicker);
});
syncPicker();
form.addEventListener('submit', function (event) {
  event.preventDefault();
  var file = document.getElementById('file').files[0];
  if (!file) { say('Choose a file first.', 'bad'); return; }
  if (file.size > 10 * 1024 * 1024) { say('That file is over 10 MB.', 'bad'); return; }
  var reader = new FileReader();
  reader.onerror = function () { say('The browser could not read that file.', 'bad'); };
  reader.onload = function () {
    go.disabled = true;
    say('Sending ' + file.name + '...', 'dim');
    fetch('/drop', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-C3T-Drop': '1' },
      body: JSON.stringify({
        filename: file.name,
        data: String(reader.result).split(',')[1],
        purpose: form.querySelector('input[name=purpose]:checked').value,
        task_id: picker ? picker.value : null,
        note: document.getElementById('note').value
      })
    }).then(function (response) {
      return response.json().then(function (body) { return { ok: response.ok, body: body }; });
    }).then(function (result) {
      go.disabled = false;
      if (!result.ok) { say(result.body.detail || 'The range refused that upload.', 'bad'); return; }
      said.className = 'ok';
      said.textContent = result.body.message + ' ';
      var mark = document.createElement('code');
      mark.textContent = result.body.artifact_hash;
      said.appendChild(mark);
    }).catch(function () {
      go.disabled = false;
      say('Could not reach the range. Check the VPN and try again.', 'bad');
    });
  };
  reader.readAsDataURL(file);
});
"""


DECK_UPLOADS = Path(os.getenv('C3T_DECK_UPLOADS', '/srv/c3t/deck-uploads'))
MAX_DECK = 30 * 1024 * 1024


def looks_like_a_deck(data):
    """Structurally a PowerPoint presentation, not merely a file called one.

    Extension checks are worth nothing here: the name is generated by the platform anyway,
    so the only question this can usefully answer is whether the bytes are what they claim.

    Every read is bounded. zipfile.read() decompresses a whole member into memory and the
    declared sizes in a zip are written by whoever made it, so an unbounded read of
    [Content_Types].xml is a decompression bomb with extra steps.
    """
    if data[:2] != b'PK':
        return 'That is not a .pptx file.'
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            names = set(bundle.namelist())
            if '[Content_Types].xml' not in names or 'ppt/presentation.xml' not in names:
                return 'That is a zip file, but not a PowerPoint presentation.'
            if sum(item.file_size for item in bundle.infolist()) > 500 * 1024 * 1024:
                return 'That file expands to more than the range will hold.'
            with bundle.open('[Content_Types].xml') as member:
                declared = member.read(1024 * 1024).decode('utf-8', 'replace')
            if 'presentationml.presentation.main+xml' not in declared:
                return 'That is an Office file, but not a presentation.'
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError, ValueError):
        return 'That .pptx could not be read; export it again and retry.'
    return None


def same_origin(request):
    """Refuse a POST a different site told the browser to make.

    The session cookie is SameSite=strict, which already carries most of this, but the range
    serves Gitea from this same origin and a stored-content hole there would be same-site.
    An explicit check costs one header comparison.
    """
    origin = request.headers.get('origin') or ''
    fetch_site = request.headers.get('sec-fetch-site')
    if fetch_site and fetch_site not in ('same-origin', 'none'):
        return False
    if origin:
        expected = os.getenv('C3T_PUBLIC_URL', 'https://172.31.1.2')
        return origin.rstrip('/') == expected.rstrip('/')
    return True


def drop_actor(request):
    """Whoever the browser session says this is, refusing a revoked account."""
    session = read_session(request.cookies.get('c3t_session', ''))
    with db() as conn:
        cadet = get_cadet(conn, session['uid'])
        if not cadet['active'] or cadet['auth_version'] != session['version']:
            raise HTTPException(401, 'Account or session revoked. Run c3t web again from SSH.')
        return cadet


DECK_PAGE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Replace a practice deck - C3T</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
 :root {{ --paper:#121314; --ink:#e8e6e1; --dim:#8a8a8a; --gold:#BF9A6A; --edge:#2a2c2e;
          --panel:#191a1c; --ok:#5FBF7F; --bad:#E05252; --warn:#D9A441; }}
 * {{ box-sizing:border-box; }}
 body {{ margin:0; background:var(--paper); color:var(--ink);
         font:15px/1.6 system-ui,sans-serif; padding:2rem 1rem; }}
 main {{ max-width:40rem; margin:0 auto; }}
 h1 {{ font-size:1.25rem; margin:0 0 .3rem; }}
 .who {{ color:var(--dim); margin:0 0 1.5rem; font-size:.9rem; }}
 fieldset {{ border:1px solid var(--edge); border-radius:10px; padding:1rem 1.1rem 1.2rem;
             margin:0 0 1rem; background:var(--panel); }}
 legend {{ color:var(--gold); font-size:.76rem; letter-spacing:.09em;
           text-transform:uppercase; padding:0 .4rem; }}
 select, input[type=file] {{ width:100%; padding:.6rem; background:#141517; color:var(--ink);
                             border:1px solid var(--edge); border-radius:6px; font:inherit; }}
 .dim {{ color:var(--dim); font-size:.87rem; }}
 button {{ background:var(--gold); color:#161616; border:0; border-radius:6px;
           padding:.7rem 1.4rem; font:600 15px/1 inherit; cursor:pointer; }}
 button[disabled] {{ opacity:.5; cursor:default; }}
 .note {{ border-left:3px solid var(--warn); padding:.6rem .9rem; margin:0 0 1.2rem;
          background:#1b1a17; font-size:.9rem; }}
 #said {{ margin-top:1rem; min-height:1.4rem; }}
 .ok {{ color:var(--ok); }} .bad {{ color:var(--bad); }}
 code {{ font-family:ui-monospace,monospace; font-size:.88em; word-break:break-all; }}
</style></head><body><main>
<h1>Replace a practice deck</h1>
<p class="who">{name} &middot; {role} &middot; this link expires with your browser session</p>
<p class="note">One deck covers the whole night, including every section's slide. Replacing
it replaces all four. The platform keeps the deck it had, and the XO can put it back.</p>
{refusals}
<form id="deck">
 <fieldset><legend>Which night</legend>
  <select id="date" name="date">{dates}</select>
 </fieldset>
 <fieldset><legend>The slides</legend>
  <input id="file" type="file" accept=".pptx,application/vnd.openxmlformats-officedocument.presentationml.presentation" required>
  <p class="dim">A .pptx, up to 30 MB. It is checked before it goes on the web: it must be a
  real presentation, and it may not print a graded drill's accepted answer.</p>
 </fieldset>
 <button id="go" type="submit">Put it on the web</button>
</form>
<p id="said"></p>
<script src="/decks/upload/app.js"></script>
</main></body></html>"""

DECK_SCRIPT = """'use strict';
// External for the same reason the drop page's script is: the range's Content-Security-Policy
// has no unsafe-inline for script, which is the right setting for a page behind a session.
var form = document.getElementById('deck'), said = document.getElementById('said'),
    go = document.getElementById('go');
function say(text, kind) { said.textContent = text; said.className = kind || ''; }
form.addEventListener('submit', function (event) {
  event.preventDefault();
  var file = document.getElementById('file').files[0];
  if (!file) { say('Choose a .pptx first.', 'bad'); return; }
  if (file.size > 30 * 1024 * 1024) { say('That file is over 30 MB.', 'bad'); return; }
  var reader = new FileReader();
  reader.onerror = function () { say('The browser could not read that file.', 'bad'); };
  reader.onload = function () {
    go.disabled = true;
    say('Sending ' + file.name + '...', 'dim');
    fetch('/decks/upload', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-C3T-Deck': '1' },
      body: JSON.stringify({
        date: document.getElementById('date').value,
        filename: file.name,
        data: String(reader.result).split(',')[1]
      })
    }).then(function (response) {
      return response.json().then(function (body) { return { ok: response.ok, body: body }; });
    }).then(function (result) {
      go.disabled = false;
      if (!result.ok) { say(result.body.detail || 'The range refused that deck.', 'bad'); return; }
      said.className = 'ok';
      said.textContent = result.body.message + ' ';
      var mark = document.createElement('code');
      mark.textContent = result.body.url || '';
      said.appendChild(mark);
    }).catch(function () {
      go.disabled = false;
      say('Could not reach the range. Check the VPN and try again.', 'bad');
    });
  };
  reader.readAsDataURL(file);
});
"""


def deck_uploader(request):
    """Whoever this browser session is, refused unless they are staff.

    Section Leader and above, which is the same set that signs off a drill. A cadet with a
    valid session reaching this URL gets a sentence, not a form.
    """
    cadet = drop_actor(request)
    if not is_staff(cadet):
        raise HTTPException(403, 'Replacing a practice deck is for Section Leaders and above.')
    return cadet


@app.get('/decks/upload/app.js')
def deck_script():
    from fastapi.responses import Response
    return Response(DECK_SCRIPT, media_type='application/javascript',
                    headers={'Cache-Control': 'no-store'})


@app.get('/decks/upload')
def deck_upload_page(request: Request):
    from fastapi.responses import HTMLResponse
    import html as _html
    try:
        cadet = deck_uploader(request)
    except HTTPException as exc:
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><title>C3T</title>'
            '<body style="background:#121314;color:#e8e6e1;font:15px/1.6 system-ui;padding:2rem">'
            f'<h1 style="font-size:1.15rem">{_html.escape(str(exc.detail))}</h1>'
            '<p>Run <code>c3t web</code> in your SSH session and open the link it prints.</p>',
            status_code=exc.status_code, headers={'Cache-Control': 'no-store'})
    with db() as conn:
        rows = conn.execute(
            "SELECT DISTINCT date FROM practices WHERE date >= %s - interval '7 days'"
            " AND (definition IS NULL OR definition->>'origin' IS DISTINCT FROM 'section-plan')"
            ' ORDER BY date LIMIT 20', (local_date(),)).fetchall()
        lessons = {str(r['date']): r['lesson'] for r in conn.execute(
            'SELECT date,lesson FROM practices').fetchall()}
    options = ''.join(
        f'<option value="{str(r["date"])}">{_html.escape(str(r["date"]))} &middot; '
        f'{_html.escape(str(lessons.get(str(r["date"])) or ""))}</option>' for r in rows)
    roles = ', '.join(sorted(cadet['roles'])) or 'section leader'
    return HTMLResponse(DECK_PAGE_HTML.format(
        name=_html.escape(cadet['full_name'] or cadet['uid']), role=_html.escape(roles),
        refusals=recent_refusals(_html.escape),
        dates=options or '<option value="">no practice on the calendar</option>'),
        headers={'Cache-Control': 'no-store'})


def recent_refusals(escape):
    """Why the last upload for a date did not go up, said where the person who made it looks.

    Root does the refusing - it is the only party that can see the drill answers - and it
    refuses into journald, which a Section Leader has no way to read. Without this the whole
    experience of a rejected deck is a success message followed by nothing ever appearing on
    the web, which is worse than a plain failure because it looks like it worked.
    """
    notes = []
    try:
        markers = list(DECK_UPLOADS.glob('*.refused'))
    except OSError:
        return ''
    # By when it was refused, and only while it is still news.
    #
    # Sorting the filenames sorts by practice date, so a refusal for a night in December
    # outranked one from this morning. And a marker was only ever cleared by a later
    # SUCCESSFUL publish for the same date - which is not what usually happens, because the
    # normal response to "it prints an answer" is to fix the drill or let the XO rebuild.
    # So the red banner stayed on this page for every Section Leader for the rest of the
    # semester. Fourteen days is long enough to act on and short enough to stop being wallpaper.
    recent = []
    for marker in markers:
        try:
            record = json.loads(marker.read_text())
            when = parse_time(record['at'])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if (now() - when).days <= 14:
            recent.append((when, marker, record))
    for _, marker, record in sorted(recent, key=lambda row: row[0], reverse=True)[:3]:
        notes.append(
            f'<p class="note" style="border-left-color:#E05252">'
            f'<strong>{escape(marker.stem)} was not published.</strong> '
            f'{escape(str(record.get("why", "")))}'
            f'<br><span class="dim">Uploaded by {escape(str(record.get("by", "")))} '
            f'at {escape(str(record.get("at", ""))[:16].replace("T", " "))}. '
            f'Fix the slides and upload again.</span></p>')
    return ''.join(notes)


@app.post('/decks/upload')
async def deck_upload(request: Request):
    """Take a replacement deck from a Section Leader and stage it for root to publish.

    Nothing here reaches the web. c3t-api runs as uid 10001 and /srv/c3t/decks belongs to
    root, deliberately: everything nginx serves unauthenticated is written by root, and that
    stays true. This writes a pair of files into a staging directory the container owns, and
    a path unit wakes `c3tctl deck publish-upload`, which is where the real gate lives - it
    re-checks the bytes and refuses a deck that prints a graded drill's accepted answer.

    So a refusal here is the cheap one. The expensive checks happen where root can be sure.
    """
    if request.headers.get('x-c3t-deck') != '1' or not same_origin(request):
        raise HTTPException(400, 'Use the upload page; this endpoint is not a form target.')
    cadet = deck_uploader(request)
    body = await request.json()
    date = str(body.get('date') or '')
    # Shape first, then that it is a real day. re.ASCII because \d otherwise matches
    # fullwidth and Devanagari digits, and this string becomes a filename. The calendar
    # check matters just as much: "2026-13-99" passes the shape, and without this it
    # reached Postgres and came back as an unhandled DatetimeFieldOverflow - a 500 blaming
    # the platform for a value the platform was asked to check.
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date, re.ASCII):
        raise ValueError('Choose the night from the list.')
    try:
        date_type.fromisoformat(date)
    except ValueError as exc:
        raise ValueError('Choose the night from the list.') from exc
    with db() as conn:
        row = conn.execute('SELECT 1 FROM practices WHERE date=%s LIMIT 1', (date,)).fetchone()
        if not row:
            raise ValueError(f'No practice is on the calendar for {date}.')
    encoded = body.get('data')
    if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_DECK + 2) // 3):
        raise ValueError('Upload a .pptx up to 30 MB.')
    try:
        data = base64.b64decode(encoded, validate=True)
    except (ValueError, KeyError) as exc:
        raise ValueError('That upload did not arrive intact; try again.') from exc
    if len(data) > MAX_DECK:
        raise ValueError('Upload a .pptx up to 30 MB.')
    complaint = looks_like_a_deck(data)
    if complaint:
        raise ValueError(complaint)

    DECK_UPLOADS.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()
    # The date is the whole name, and it has been matched against \d{4}-\d{2}-\d{2} with
    # re.ASCII - without that flag \d also matches fullwidth and Devanagari digits, and a
    # name is the one thing an upload must never get to influence.
    # Sidecar first, then the pptx, and the pptx arrives by rename.
    #
    # c3t-deck-upload.path watches this directory and publish_uploads globs *.pptx. Writing
    # the deck first meant the unit could fire and read a sidecar that did not exist yet:
    # meta fell back to {}, and the deck went on an unauthenticated public page recorded as
    # uploaded by "unknown" with no sha. Who replaced a published deck is the one fact that
    # upload path exists to keep.
    staged = DECK_UPLOADS / f'{date}.pptx'
    (DECK_UPLOADS / f'{date}.json').write_text(json.dumps(
        {'date': date, 'by': cadet['uid'], 'name': cadet['full_name'], 'sha256': digest,
         'original': str(body.get('filename') or '')[-120:],
         'at': now().isoformat(timespec='seconds')}, indent=2))
    staged.with_suffix('.part').write_bytes(data)
    os.replace(staged.with_suffix('.part'), staged)
    with db() as conn:
        audit(conn, cadet['uid'], 'deck.upload',
              {'date': date, 'sha256': digest, 'bytes': len(data)})
    return {'date': date, 'sha256': digest, 'queued': True,
            'url': DECK_URL,
            'message': f'Queued for {date}. It replaces the published deck within a minute at'}


@app.get('/drop/app.js')
def drop_script():
    from fastapi.responses import Response
    return Response(DROP_SCRIPT, media_type='application/javascript',
                    headers={'Cache-Control': 'no-store'})


@app.get('/drop')
def drop_page(request: Request):
    from fastapi.responses import HTMLResponse
    try:
        cadet = drop_actor(request)
    except HTTPException:
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><title>Sign in - C3T</title>'
            '<body style="background:#121314;color:#e8e6e1;font:15px/1.6 system-ui;padding:2rem">'
            '<h1 style="font-size:1.2rem">Not signed in</h1>'
            '<p>Run <code>c3t evidence</code> in your SSH session and open the link it prints.</p>',
            status_code=401, headers={'Cache-Control': 'no-store'})
    label = 'this window'
    import html as _html
    choice = ''
    try:
        with db() as conn:
            row = conn.execute('SELECT id FROM htb_windows WHERE opens<=%s AND closes>=%s '
                               'ORDER BY opens DESC LIMIT 1', (local_date(), local_date())).fetchone()
            if row:
                label = row['id']
            choice = drop_task_choice(conn, cadet, _html.escape)
    except Exception:                                                  # noqa: BLE001
        pass
    return HTMLResponse(DROP_PAGE.format(name=_html.escape(cadet['full_name'] or cadet['uid']),
                                         section=_html.escape(cadet['section'] or 'no'),
                                         window=_html.escape(label), task_choice=choice,
                                         # Tonight's work is the likely answer on a practice
                                         # night, so it is the one already selected. HTB keeps
                                         # the default on every other night of the fortnight.
                                         htb_checked='' if choice else ' checked'),
                        headers={'Cache-Control': 'no-store'})


def drop_task_choice(conn, cadet, escape):
    """The "tonight's task" option, or '' when there is no open task to hand a file to.

    Only artifact and manual tasks appear, because those are the two the API accepts an
    upload against - offering a flag task here would produce a refusal the cadet could not
    have predicted from the page.
    """
    try:
        p = queries.practice(conn, None, require_open=True, actor=cadet)
    except Exception:                                                  # noqa: BLE001
        return ''
    if not p:
        return ''
    rows = conn.execute("SELECT task_id,text,verify,points FROM tasks WHERE practice_id=%s "
                        "AND verify IN ('artifact','manual') ORDER BY task_id", (p['id'],)).fetchall()
    if not rows:
        return ''
    options = []
    for row in rows:
        # The instruction, not the deliverable: the "hand in ..." half of a task text is a
        # paragraph, and a paragraph does not fit in a dropdown.
        work = re.split(r'[,;:]\s+(?:and\s+|then\s+)?hand in\s+', str(row['text']), maxsplit=1,
                        flags=re.I)[0]
        if len(work) > 70:
            work = work[:69].rsplit(' ', 1)[0] + '\u2026'
        options.append(f'<option value="{int(row["task_id"])}">'
                       f'{int(row["task_id"])} &middot; {escape(work)}</option>')
    return ('  <label><input type="radio" name="purpose" value="task" checked> '
            f'A task on tonight\'s board, {escape(str(p.get("lesson") or p["id"]))}</label>\n'
            f'  <select id="task_id" name="task_id">{"".join(options)}</select>\n'
            '  <p class="dim">Only tasks that take a file are listed. A task your Section '
            'Leader hand-checks takes one too - that is how it reaches their review queue.</p>')


@app.post('/drop')
async def drop_upload(request: Request):
    # same_origin as well as the header, for the reason its own docstring gives: the range
    # serves Gitea from this origin, so SameSite=strict does not settle it. That argument
    # applied here the moment this endpoint stopped shelving a file and started writing a
    # row in submissions on the cadet's behalf.
    if request.headers.get('x-c3t-drop') != '1' or not same_origin(request):
        raise HTTPException(400, 'Use the drop page; this endpoint is not a form target.')
    cadet = drop_actor(request)
    body = await request.json()
    name = str(body.get('filename') or 'evidence')[-120:]
    suffix = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if suffix not in DROP_TYPES:
        raise HTTPException(422, 'Hand in an image, a PDF, a capture or a text file. '
                                 'Archives and executables are not accepted here.')
    purpose = body.get('purpose')
    note = (body.get('note') or '').strip()[:600]

    if purpose == 'task':
        # Straight through submit(), the same function `c3t upload` reaches. Everything that
        # makes an upload real lives in there - the "run c3t start first" guard, the refusal
        # for a task that does not take a file, running an artifact checker, the row in
        # submissions and the audit line - and a second copy of it here would be a second
        # copy that drifts. The web form is a different way in, not a different rule.
        try:
            task_id = int(body.get('task_id'))
        except (TypeError, ValueError):
            raise HTTPException(422, 'Choose which task this is for.')
        with db() as conn:
            practice = queries.practice(conn, None, require_open=True, actor=cadet)
            # The note travels with it. The form asks "What this shows", and for a task
            # hand-in that sentence was read into the audit row and then thrown away - so
            # the Section Leader reading the review queue saw the artifact hash and nothing
            # the cadet wrote about it.
            result = submit(conn, cadet, practice, 'upload',
                            {**body, 'task_id': task_id, 'note': note})
            audit(conn, cadet['uid'], 'evidence.drop',
                  {'artifact_hash': result.get('artifact_hash'), 'filename': name,
                   'purpose': purpose, 'task': task_id, 'note': note})
        if result.get('verifier_error'):
            message = (f'Stored against task {task_id}, but the checker could not run. '
                       'Your Section Leader can still review it. Reference')
        elif result.get('accepted'):
            message = f'Accepted for task {task_id}. Reference'
        else:
            message = (f'Filed against task {task_id}. Your Section Leader sees it at '
                       'review. Reference')
        return {'artifact_hash': result.get('artifact_hash'), 'message': message,
                'accepted': bool(result.get('accepted'))}

    sha, _ = store_artifact(body)
    with db() as conn:
        window = conn.execute('SELECT id FROM htb_windows WHERE opens<=%s AND closes>=%s ORDER BY opens DESC LIMIT 1',
                              (local_date(), local_date())).fetchone()
        if purpose == 'htb' and window:
            existing = conn.execute('SELECT 1 FROM htb_progress WHERE window_id=%s AND uid=%s',
                                    (window['id'], cadet['uid'])).fetchone()
            if existing:
                conn.execute('UPDATE htb_progress SET evidence_path=%s,updated_at=now() WHERE window_id=%s AND uid=%s',
                             (sha, window['id'], cadet['uid']))
            else:
                conn.execute("INSERT INTO htb_progress(window_id,uid,state,evidence_path) VALUES(%s,%s,'not_started',%s)",
                             (window['id'], cadet['uid'], sha))
            message = f"Filed against {window['id']}. Your Section Leader sees it at review. Reference"
        else:
            if purpose == 'htb':
                message = 'Stored, but no HTB window is open today, so it is not filed against one. Reference'
            else:
                message = ('Stored. Attach it with c3t upload, or fetch it on the box with '
                           'c3t review --download. Reference')
        audit(conn, cadet['uid'], 'evidence.drop',
              {'artifact_hash': sha, 'filename': name, 'purpose': purpose, 'note': note})
    return {'artifact_hash': sha, 'message': message}


# ------------------------------------------------------------------------------------------
# `c3t howto`: the role manual, served from the one place it is written.
#
# The manuals are prose in docs/manuals.py and Word documents on the way out, which is right
# for a document somebody prints and hands to a cadre. But the person who needs it most is
# holding a terminal at 1750 and does not have the file, and a manual you have to go and find
# is a manual nobody reads. So the same text is served here.
#
# One source, not two. If it is wrong here it is wrong in the Word document, and a test in
# tests/test_manuals.py fails the build when either one names a command that does not exist.

ROLE_MANUAL = (('cic', 'cic'), ('xo', 'xo'), ('platform_owner', 'xo'),
               ('section_leader', 'sl'), ('coach', 'sl'))


def manual_for(roles):
    """Which manual this account's roles earn them. Falls through to the cadet handbook."""
    for role, manual in ROLE_MANUAL:
        if role in (roles or []):
            return manual
    return 'cadet'


def howto_for(a, which=None):
    # Same two-step as plans.py: a sibling inside the package in the image, a top-level module
    # when this runs from the source tree. Neither /opt/c3t nor /opt/c3t/app is on sys.path in
    # the container, so the bare import alone finds nothing.
    try:
        from . import manuals
    except ImportError:                                # running from the source tree
        try:
            import manuals
        except ImportError:
            raise HTTPException(503, 'The role manuals are not installed in this image.')
    mine = manual_for(a.get('roles'))
    # Anybody may read any of them. There is nothing in a manual that is not also in --help,
    # and a Section Leader who wants to read what their cadets were told should just read it.
    chosen = (which or mine).lower()
    if chosen not in manuals.MANUALS:
        raise HTTPException(404, 'No manual called ' + chosen
                            + '. There are four: ' + ', '.join(sorted(manuals.MANUALS)))
    manual = manuals.MANUALS[chosen]
    return {'role': chosen, 'yours': mine, 'title': manual['title'],
            'subtitle': manual['subtitle'], 'body': manual['body'],
            'available': sorted(manuals.MANUALS)}


@app.post('/internal/retire-exercise', dependencies=[Depends(host_auth)])
def retire_exercise(body: dict):
    """Remove a deployed exercise that the calendar no longer contains.

    WHY THIS IS SEPARATE FROM schedule sync. That endpoint retires only rows it could have
    created itself - `definition IS NULL` - which deliberately excludes every deployed
    exercise and every section Drill Board. That exclusion is right: a deployed exercise is
    not a scheduling mistake and a calendar reseed must never silently delete one.

    But a lesson can change after it has been staged. When it does, the old practice sits on
    the same date as the new one and nothing removes it, which leaves two rows a date lookup
    has to choose between. This is the deliberate act that removes one, and it refuses the
    moment anybody's work is attached to it - attendance, a submission, a running instance, a
    note or an attestation. Tasks alone are not a record: they were written by the deployment,
    not by a cadet, and they go with it.
    """
    exercise = str(body.get('id') or '')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,119}', exercise):
        raise HTTPException(404, 'Unknown exercise')
    with db() as conn:
        row = conn.execute('SELECT id, date, definition IS NOT NULL AS deployed FROM practices WHERE id=%s',
                           (exercise,)).fetchone()
        if not row:
            raise HTTPException(404, f'No practice called {exercise}')
        held = records_held(conn, exercise)
        if held:
            raise ValueError(
                f'{exercise} holds ' + ', '.join(f'{n} {name}' for name, n in held.items())
                + '. That is somebody\'s record and this will not delete it. Move the calendar '
                  'around it, or export the semester first.')
        tasks = conn.execute('DELETE FROM tasks WHERE practice_id=%s RETURNING task_id', (exercise,)).fetchall()
        conn.execute('DELETE FROM practices WHERE id=%s', (exercise,))
        audit(conn, body.get('actor') or 'host', 'exercise.retire',
              {'id': exercise, 'date': str(row['date']), 'tasks': len(tasks)})
    return {'retired': exercise, 'tasks_removed': len(tasks)}
