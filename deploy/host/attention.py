#!/usr/bin/env python3
"""Everything waiting on the XO or the CIC, from every system, in one list.

WHY THIS EXISTS. Running this range used to mean holding four interfaces in your head at
once: Gitea for pull requests, `c3t` for the night, `c3tctl` for the platform, and systemd
for whether any of it ran. Nothing joined them up, so the way you found out that tonight's
exercise was never staged was that it was 1750 and nobody could start it.

So there is one computation, here, and three places show it: the login banner, the `c3t`
menu, and `c3tctl brief`. They cannot disagree with each other, because there is nothing
for them to disagree about - they render the same list.

EVERY SOURCE IS OPTIONAL. A brief that raises because Gitea is slow is a brief nobody can
use at 1700, which is exactly when they need it. Each section is wrapped; a source that
fails contributes a line saying so and the rest still renders.
"""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, atomic_write, read_config, request

STATE = DATA / 'attention.json'
BACKUPS = Path('/var/lib/c3t/backups')
# What has already been said to the alert channel, so each thing is said once.
ALERTED = DATA / 'attention-alerted.json'
# Acknowledged items. A brief is computed, never stored, so "clear this" cannot mean delete a
# row - there is no row. It means: I have seen this one, stop showing it to me until it
# changes. The key is the kind and the summary together, so a pull request that gets a new
# title, a disk warning that crosses another threshold, or a plan that gains a second section
# is a different item and comes back on its own. Nothing is hidden forever: every acknowledgement
# carries an expiry, and `--restore` brings the lot back.
ACKNOWLEDGED = DATA / 'attention-acknowledged.json'
REPOSITORIES = ('c3t-roster', 'c3t-lessons', 'c3t-exercises')
# now, soon, later: what to do before you leave the terminal, before tonight, and sometime.
URGENCY = ('now', 'soon', 'later')


def item(urgency, kind, summary, detail='', do=''):
    return {'urgency': urgency, 'kind': kind, 'summary': summary, 'detail': detail, 'do': do}


def key(row):
    import hashlib
    return hashlib.sha256((row['kind'] + '|' + row['summary']).encode()).hexdigest()[:16]


def acknowledged(now=None):
    """The live acknowledgements, with the expired ones already dropped."""
    now = now or dt.datetime.now(dt.timezone.utc)
    try:
        stored_keys = json.loads(ACKNOWLEDGED.read_text())
    except (OSError, ValueError):
        return {}
    live = {}
    for digest, row in (stored_keys or {}).items():
        try:
            # until: null is a removal and never expires. A row we cannot read the date of is
            # dropped rather than kept, so a corrupt file shows you too much, never too little.
            if row['until'] is None or dt.datetime.fromisoformat(row['until']) > now:
                live[digest] = row
        except (KeyError, TypeError, ValueError):
            continue
    return live


def acknowledge(rows, days=7, by='root', forever=False):
    """Mark these items seen. Returns how many were newly acknowledged.

    `forever` is a removal rather than a snooze: the item does not come back when the week is
    up. It still comes back if what it says changes, because the key is the kind and the
    summary together and there is no way to make it otherwise - which is the right behaviour.
    A disk warning you removed at 25% is not the same item as the one at 15%, and the second
    one is exactly the one you want to see.
    """
    import grp
    live = acknowledged()
    until = (None if forever
             else (dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)).isoformat())
    added = 0
    for row in rows:
        digest = key(row)
        if digest not in live:
            added += 1
        live[digest] = {'until': until, 'by': by, 'summary': row['summary'], 'kind': row['kind'],
                        'at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
    atomic_write(ACKNOWLEDGED, json.dumps(live, indent=2), mode=0o640)
    try:
        os.chown(ACKNOWLEDGED, 0, grp.getgrnam('c3t-admin').gr_gid)
    except (KeyError, PermissionError, OSError):
        pass
    return added


def restore():
    """Bring everything back, including things acknowledged five minutes ago."""
    count = len(acknowledged())
    try:
        ACKNOWLEDGED.unlink()
    except OSError:
        pass
    return count


def hidden_counts(payload=None):
    """How many are snoozed and how many are removed, for a footer that says which.

    Counted against the items that exist right now, not against the acknowledgement file. An
    acknowledgement outlives the thing it silenced - that is deliberate, so a problem that
    comes back stays quiet - but counting those made the footer disagree with `--json`, which
    filters the live payload, and it promised a `--restore` that would bring back nothing.
    The number a person reads has to be the number of items restoring would actually return.
    """
    live = acknowledged()
    if payload is not None:
        present = {key(row) for row in (payload.get('items') or [])}
        live = {name: row for name, row in live.items() if name in present}
    removed = sum(1 for row in live.values() if row.get('until') is None)
    return len(live) - removed, removed


def hidden_label(payload=None):
    snoozed, removed = hidden_counts(payload)
    parts = []
    if snoozed:
        parts.append(f'{snoozed} cleared')
    if removed:
        parts.append(f'{removed} removed')
    return ' and '.join(parts)


def visible(payload):
    """What is left after acknowledgements, and what was hidden, in one pass.

    Returned as a pair so every caller numbers the same list. The number a person types into
    `--acknowledge` has to be the number they read, and that only holds if the filtering and
    the numbering happen together, once.
    """
    live = acknowledged()
    rows = payload.get('items') or []
    shown = [row for row in rows if key(row) not in live]
    return shown, len(rows) - len(shown)


def pull_requests():
    """What is sitting in Gitea waiting for somebody to read it and press Merge.

    Nothing on this platform opens a pull request by itself and nothing merges one, so this
    queue only ever empties because a person emptied it. Carrying the CI state means the
    ones that cannot merge yet are visibly different from the ones that are just waiting.
    """
    from admin import gitea_api
    out = []
    for repository in REPOSITORIES:
        try:
            pulls = gitea_api(f'/repos/c3t/{repository}/pulls?state=open&limit=30')
        except Exception as exc:                                   # noqa: BLE001
            out.append(item('soon', 'gitea', f'{repository}: could not be read', str(exc)[:120]))
            continue
        for pull in pulls:
            state = '?'
            try:
                statuses = gitea_api(f"/repos/c3t/{repository}/commits/{pull['head']['sha']}/statuses")
                owned = [s for s in statuses if s.get('context') == 'c3t/exercise'
                         and (s.get('creator') or {}).get('login') == 'c3t-platform']
                state = owned[0]['status'] if owned else 'not checked yet'
            except Exception:                                      # noqa: BLE001
                pass
            urgency = 'now' if state == 'success' else 'soon'
            who = (pull.get('user') or {}).get('login', '?')
            row = item(urgency, 'merge',
                       f"{repository} #{pull['number']}: {pull.get('title', '')}",
                       f'Opened by {who}. CI check: {state}.',
                       f"sudo c3tctl approve {repository} {pull['number']}")
            # Carried as fields as well as prose, so the menu can offer the merge itself
            # rather than making somebody read a command line and retype it.
            row.update(repository=repository, number=pull['number'], check=state)
            out.append(row)
    return out


def plans_and_boxes():
    """The two queues Section Leaders can put something into."""
    out = []
    try:
        for row in request('/internal/plans')['plans']:
            out.append(item('soon', 'plan',
                            f"{row['section'].capitalize()} section plan for {row['practice_date']} awaits publication",
                            f"Submitted by {row['uid']}.", 'sudo c3tctl plans'))
    except Exception as exc:                                       # noqa: BLE001
        out.append(item('soon', 'plan', 'Pending section plans could not be read', str(exc)[:120]))
    try:
        for row in request('/internal/target-requests')['requests']:
            out.append(item('later', 'box',
                            f"#{row['id']} {row['section']}: {row['summary']}",
                            f"asked by {row['uid']}" + (f", for {row['practice_date']}"
                                                        if row.get('practice_date') else ''),
                            f"sudo c3tctl targets done {row['id']} --note \"...\""))
    except Exception as exc:                                       # noqa: BLE001
        out.append(item('later', 'box', 'Target requests could not be read', str(exc)[:120]))
    return out


def tonight(today=None):
    """Is the next practice actually ready, and is it ready today or in a fortnight."""
    today = today or dt.date.today()
    out = []
    try:
        rows = request('/internal/report?week=false')
    except Exception:                                              # noqa: BLE001
        rows = None
    try:
        listing = json.loads(subprocess.run(
            ['docker', 'exec', 'c3t-c3t-db-1', 'psql', '-U', 'postgres', '-d', 'c3t', '-t', '-A',
             '-c', "SELECT coalesce(json_agg(row_to_json(t)),'[]') FROM ("
                   " SELECT id,date,lesson,definition IS NOT NULL AS deployed,"
                   " definition->>'origin' AS origin, definition->>'source' AS source,"
                   " definition->>'section' AS section FROM practices"
                   " WHERE date>=current_date ORDER BY date,id LIMIT 12) t"],
            capture_output=True, text=True, timeout=20).stdout.strip() or '[]')
    except Exception as exc:                                       # noqa: BLE001
        return [item('soon', 'range', 'Practice schedule could not be read', str(exc)[:120])]
    team = [row for row in listing if row.get('origin') != 'section-plan']
    if not team:
        return out
    nxt = team[0]
    when = dt.date.fromisoformat(str(nxt['date']))
    days = (when - today).days
    if not nxt['deployed']:
        urgency = 'now' if days <= 1 else 'soon' if days <= 7 else 'later'
        out.append(item(urgency, 'range',
                        f"{nxt['lesson']} on {nxt['date']} is not staged"
                        + (' - that is today' if days == 0 else f' - {days} days away'),
                        'Approved but not staged. c3t-deploy.timer stages the following day at 0300.',
                        f"sudo c3tctl deploy --date {nxt['date']}"))
    if days == 0:
        boards = [row for row in listing if row.get('origin') == 'section-plan'
                  and str(row['date']) == str(nxt['date'])]
        if len(boards) < 4:
            out.append(item('now', 'range',
                            f'{len(boards)} of 4 Drill Boards compiled for tonight',
                            'c3t-sections.timer compiles boards at 1545. A plan merged after that needs a manual run.',
                            'sudo c3tctl sections --date today'))
        # Not a failure any more, and still worth reading. Every section has a board because
        # the lesson's own drills fill a gap, so the old "0 of 4 boards" alarm would never
        # fire again - and it was the only thing that ever told the CIC nobody had written a
        # plan. Which sections are on the fallback is the fact that item was really carrying.
        fallback = sorted(row['section'] for row in boards
                          if row.get('source') == 'lesson-default' and row.get('section'))
        if fallback:
            names = ', '.join(name.capitalize() for name in fallback)
            out.append(item('soon', 'plan',
                            f'{len(fallback)} of 4 sections are on the lesson defaults tonight',
                            f'{names} filed no plan, so their block runs the drills the lesson ships. '
                            'Graded by the platform; a plan merged before 1715 still replaces them.',
                            'sudo c3tctl sections --date today'))
    return out


def platform():
    """The things that should have run on their own, and the disk they run on."""
    out = []
    try:
        failed = subprocess.run(['systemctl', 'list-units', '--failed', '--no-legend', '--plain'],
                                capture_output=True, text=True, timeout=10).stdout.split('\n')
        for line in failed:
            name = line.split()[0] if line.split() else ''
            if name.startswith('c3t'):
                out.append(item('now', 'platform', f'{name} failed',
                                'The unit will not retry without intervention.', f'journalctl -u {name} -n 50'))
    except Exception:                                              # noqa: BLE001
        pass
    try:
        # The canary: a login walked end to end every afternoon. A step that failed there
        # is a step a cadet will fail at, at 1620, in front of their Section Leader.
        import canary
        walked = canary.last()
        stopped = canary.failure(walked)
        fresh = walked and (dt.datetime.now(dt.timezone.utc)
                            - dt.datetime.fromisoformat(walked['at'])) < dt.timedelta(hours=36)
        if stopped and fresh:
            summary = ('Cadets are not provably separated from each other' if stopped[0] == 'isolation'
                       else f'A cadet logging in would be stopped at: {stopped[0]}')
            out.append(item('now', 'platform', summary,
                            stopped[1], 'sudo c3tctl canary   # walks it again and says where it stops'))
    except Exception:                                              # noqa: BLE001
        pass
    try:
        # A backup that is merely not happening. The failed-unit line above covers a run that
        # died; it says nothing about a timer somebody disabled, which fails nothing at all.
        taken = []
        for entry in BACKUPS.iterdir():
            try:
                taken.append(dt.datetime.strptime(entry.name, '%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc))
            except ValueError:
                continue
        age = (dt.datetime.now(dt.timezone.utc) - max(taken)).days if taken else None
        if age is None or age > 9:
            out.append(item('now', 'platform',
                            'There is no backup of this range' if age is None
                            else f'The newest backup is {age} days old',
                            'Snapshots are weekly. Past nine days a Sunday has been missed.',
                            'sudo c3tctl doctor   # says why, then: sudo c3tctl backup'))
    except Exception:                                              # noqa: BLE001
        pass
    try:
        import shutil
        disk = shutil.disk_usage(DATA)
        free = round(100 * disk.free / disk.total, 1)
        if free < 25:
            out.append(item('now' if free < 15 else 'soon', 'platform',
                            f'Disk at {free}% free',
                            'The runner refuses new instances below 15% free.',
                            'sudo c3tctl reap --recycle-workspaces'))
    except Exception:                                              # noqa: BLE001
        pass
    try:
        # The demo account, while it is on. This is the record the pull request used to be:
        # a shared key that anybody holding it can log in with is exactly the thing that
        # should be in front of the XO and the CIC every evening until somebody turns it off.
        decision = json.loads((Path('/etc/c3t') / 'demo-account.json').read_text())
        if decision.get('enabled'):
            out.append(item('later', 'platform', 'Shared demo account is enabled',
                            f"Enabled by {decision.get('by', 'an operator')} on "
                            f"{(decision.get('at') or '')[:10]}. The key is shared: any holder can authenticate.",
                            'sudo c3tctl demo disable'))
    except (OSError, ValueError):
        pass
    try:
        import dnswatch
        recent = dnswatch.events(days=7)
        if recent:
            people = sorted({row.get('uid') or row.get('ip') for row in recent})
            out.append(item('later', 'watch',
                            f'{len(recent)} AI platform lookup(s) from {len(people)} workspace(s) in 7 days',
                            ', '.join(str(who) for who in people[:6]),
                            'sudo c3tctl aiwatch --days 7'))
    except Exception:                                              # noqa: BLE001
        pass
    return out


def labs_ahead(today=None):
    """A lab night that is coming and whose lab is not ready for it.

    The fall's exercises were written weeks ahead and nobody could tell from this screen
    whether the one for Thursday worked. A lab says whether it works: it has been solved on
    this range against the image that is running, or it has not. Two weeks out that is worth
    a line; inside two days it is the most important thing on the page.
    """
    import labs
    out = []
    today = today or dt.date.today()
    for row in labs.state(today):
        away = (dt.date.fromisoformat(row['date']) - today).days
        if away > 14:
            break
        if not row['written']:
            what, do = (f"its lab is not written (labs/{row['lab']}/)",
                        'python3 labtools.py   # in the platform repository')
        elif row['problems']:
            what, do = ('its lab fails its own contract: ' + row['problems'][0],
                        f"python3 labtools.py {row['lab']}   # in the platform repository")
        elif row['proof'] != 'proven':
            what, do = f"its lab is not proven: {row['proof']}", f"sudo c3tctl lab prove {row['lab']}"
        else:
            continue
        when = 'tonight' if away == 0 else 'tomorrow' if away == 1 else f'in {away} days'
        out.append(item('now' if away <= 2 else 'soon' if away <= 7 else 'later', 'platform',
                        f"{row['topic']} is {when} and {what.split(':')[0]}",
                        f"{row['date']}: {what}. A lab that is not proven is not staged, so that "
                        'night would open with nothing to start.', do))
    return out


def unused(today=None):
    """Nights that ran and produced nothing, and work nobody has looked at.

    WHY THIS EXISTS. Between 23 SEP and 10 OCT this range held six practice nights and
    recorded, across all of them: no exercise started, no work handed in, and after 01 OCT no
    attendance confirmed by anybody. One cadet's upload from 21 SEP sat twenty days without a
    decision. Every one of those facts was in the database the whole time and none of them was
    on this screen, so the brief reported a healthy platform - approvals pending, decks built,
    timers green - while nobody was using it.

    A brief that only reports what the platform owes you cannot tell you the range has gone
    quiet. These four checks are the ones that would have said so on the first night.
    """
    from admin import sql_rows
    rows = []

    # Same predicate as the review queue: submissions is append-only, so a sign-off adds a
    # row rather than marking the upload. Asking whether THIS row carries a decision keeps
    # every signed-off hand-in on the brief for ever.
    waiting = sql_rows(
        "SELECT s.uid, s.task_id, s.practice_id,"
        " (now()::date - s.submitted_at::date) AS days"
        " FROM submissions s WHERE s.artifact_hash IS NOT NULL AND NOT s.accepted"
        "  AND NOT s.verifier_error"
        "  AND NOT EXISTS (SELECT 1 FROM submissions d"
        "                   WHERE d.practice_id=s.practice_id AND d.uid=s.uid"
        "                     AND d.task_id=s.task_id AND d.id > s.id"
        "                     AND (d.reviewed_by IS NOT NULL OR d.accepted))"
        " ORDER BY s.submitted_at LIMIT 20")
    if waiting:
        oldest = max(int(row['days'] or 0) for row in waiting)
        rows.append(item('now' if oldest >= 1 else 'soon', 'review',
                         f"{len(waiting)} hand-in(s) waiting for a sign-off"
                         + (f', the oldest for {oldest} days' if oldest else ''),
                         'A manual task is only marked by a staff sign-off, so nothing here '
                         'has scored. ' + ', '.join(f"{r['uid']} task {r['task_id']}"
                                                    for r in waiting[:4]),
                         'sudo c3tctl key --date today   # then, naming the instrument: '
                         'c3t --exercise ' + str(waiting[0]['practice_id'])
                         + ' review ' + str(waiting[0]['uid'])
                         + ' --task ' + str(waiting[0]['task_id']) + ' --accept --reason "..."'))

    # Practice nights behind us that recorded nothing at all.
    quiet = sql_rows(
        "SELECT p.date::text AS date, p.lesson, p.kind,"
        " (SELECT count(*) FROM attendance a WHERE a.practice_id=p.id) AS confirmed,"
        " (SELECT count(*) FROM instances i WHERE i.practice_id=p.id) AS started,"
        " (SELECT count(*) FROM submissions s WHERE s.practice_id=p.id) AS handed_in"
        " FROM practices p"
        " WHERE p.date < current_date AND p.date > current_date - 21"
        "  AND (p.definition IS NULL OR p.definition->>'origin' IS DISTINCT FROM 'section-plan')"
        " ORDER BY p.date")
    blank = [r for r in quiet if not int(r['confirmed'] or 0)]
    if blank:
        rows.append(item('soon', 'attendance',
                         f"{len(blank)} practice night(s) in the last three weeks with no "
                         'attendance confirmed',
                         'Attendance is written only by `c3t roster confirm`, so these nights '
                         'have no record that anybody was there: '
                         + ', '.join(r['date'] for r in blank[:6])
                         + (f' and {len(blank) - 6} more' if len(blank) > 6 else ''),
                         'c3t roster confirm   # the Section Leader for each section'))
    # A session has no range work to produce: a hotwash, a huddle and a squad working a live
    # competition are run off the range, and counting them here would report every one of
    # them as a night that went wrong.
    dead = [r for r in quiet if r.get('kind') != 'session'
            and not int(r['started'] or 0) and not int(r['handed_in'] or 0)]
    if len(dead) >= 2:
        rows.append(item('soon', 'engagement',
                         f"{len(dead)} practice night(s) in a row produced no work at all",
                         'No exercise started and nothing handed in on: '
                         + ', '.join(r['date'] for r in dead[:6])
                         + (f' and {len(dead) - 6} more' if len(dead) > 6 else '')
                         + '. Either nobody is logging in, or something refuses them when '
                           'they do.',
                         'sudo c3tctl range --date <night>   # and check c3t start is accepted'))
    return rows


def credentials():
    """Two things about who can log in as whom, which nothing else looks at.

    Both need a person to decide, which is exactly why they belong on this screen rather
    than in a fix: the platform cannot know which of three cadets owns a shared key, and it
    cannot know whether a first-login password has been used yet.
    """
    from admin import sql_rows
    rows = []

    shared = sql_rows(
        "SELECT key_digest, count(*) AS accounts,"
        " string_agg(uid || CASE WHEN array_length(roles,1) IS NULL THEN ''"
        "   ELSE ' (' || array_to_string(roles,',') || ')' END, ', ' ORDER BY uid) AS who"
        " FROM cadets WHERE active AND key_digest <> ''"
        " GROUP BY 1 HAVING count(*) > 1")
    for row in shared:
        who = str(row.get('who') or '')
        staff = any(role in who for role in ('section_leader', 'xo', 'cic', 'platform_owner'))
        rows.append(item('now' if staff else 'soon', 'credentials',
                         f"One SSH key authorises {row.get('accounts')} accounts"
                         + (' - including staff' if staff else ''),
                         'Whoever holds that private key can log in as any of them'
                         + (', and a Section Leader confirms attendance and signs off drills'
                            if staff else '') + ': ' + who
                         + '. The platform cannot tell which one owns it; ask them, then '
                           'correct c3t-roster so each account carries its own key.',
                         'sudo c3tctl roster show   # then a c3t-roster pull request'))

    # First-login passwords, in the clear, for as long as the file exists.
    handout = Path('/etc/c3t/gitea-cadet-users.txt')
    try:
        lines = [line for line in handout.read_text().splitlines()
                 if line.strip() and not line.lower().startswith('username')]
    except OSError:
        lines = []
    if lines:
        rows.append(item('later', 'credentials',
                         f'{len(lines)} first-login Gitea passwords are still on disk in '
                         'the clear',
                         f'{handout} also carries their .edu addresses. It is root-only and '
                         'it is in the backup. Once everybody has signed in and set their '
                         'own password it is a list of live credentials with no remaining '
                         'purpose.',
                         f'sudo shred -u {handout}   # once you have confirmed they have all '
                         'signed in'))
    return rows


def gather(today=None):
    everything = []
    for source in (pull_requests, plans_and_boxes, platform, alert_health, labs_ahead, unused, credentials):
        try:
            everything.extend(source())
        except Exception as exc:                                   # noqa: BLE001
            everything.append(item('soon', 'error', f'Brief section "{source.__name__}" could not be computed', str(exc)[:160]))
    try:
        everything.extend(tonight(today))
    except Exception as exc:                                       # noqa: BLE001
        everything.append(item('soon', 'error', 'Brief section "tonight" could not be computed', str(exc)[:160]))
    everything.sort(key=lambda row: URGENCY.index(row['urgency']))
    return everything


def refresh(today=None):
    """Recompute and leave it where the login banner can read it.

    The banner reads a file rather than calling any of this, because a banner that can hang
    is a login that can hang, and two of the sources above are network calls.
    """
    import grp
    payload = {'at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
               'items': gather(today)}
    atomic_write(STATE, json.dumps(payload, indent=2, default=str), mode=0o640)
    try:
        os.chown(STATE, 0, grp.getgrnam('c3t-admin').gr_gid)
    except (KeyError, PermissionError, OSError):
        pass
    publish(payload)
    try:
        notify(payload)
    except Exception:                                              # noqa: BLE001
        pass
    return payload


def publish(payload):
    """Give the dashboard the same list, for whoever never opens a terminal.

    The three places that showed this list were all terminals: the login banner, the `c3t`
    menu and `c3tctl brief`. In November 2026 it carried "c3t-backup.service failed" under
    ACTION REQUIRED NOW for three weeks, correctly, and was read by nobody, because nobody
    who could act on it logged in over SSH in that time. The dashboard is the page that is
    already open on a practice night.

    Only what survives acknowledgement is sent, so a cleared item is cleared everywhere.
    Never allowed to fail the refresh it follows: the list is already written where the
    banner reads it, and a dashboard that could not be told is a stale page, not a broken
    brief.
    """
    try:
        shown, hidden = visible(payload)
        request('/internal/health-state',
                {'name': 'brief', 'data': {'at': payload.get('at'), 'items': shown, 'hidden': hidden}})
        return True
    except Exception:                                              # noqa: BLE001
        return False


# Telling somebody.
#
# Every other surface this list has waits to be looked at: a login banner, a menu, a command,
# a dashboard. In November 2026 "c3t-backup.service failed" sat on all of them for three
# weeks. This one goes to where the team already is. It is one-way on purpose - the range
# does not take instructions from a chat client - and it says very little: only that the
# platform itself needs somebody now, in the item's own summary line.
#
# Only items of kind "platform" at urgency "now" are ever sent, and only their summary. Those
# are a failed unit, a stale backup, a full disk, a login that does not work. They name no
# cadet. Everything else in the brief is about people and stays on this host.

def alert_destination():
    try:
        return read_config().get('alert_webhook')
    except (OSError, ValueError, AttributeError):
        return None


def post_webhook(url, text):
    """One message to a Discord or Slack incoming webhook. Raises on anything but success."""
    import urllib.parse
    import urllib.request
    host = urllib.parse.urlparse(url).hostname or ''
    if not url.startswith('https://'):
        raise ValueError('the alert webhook must be an https URL')
    # Discord wants "content" and Slack wants "text". Anything else gets both.
    body = ({'content': text} if host.endswith(('discord.com', 'discordapp.com'))
            else {'text': text} if host.endswith('slack.com') else {'content': text, 'text': text})
    request_ = urllib.request.Request(url, data=json.dumps(body).encode(),
                                      headers={'Content-Type': 'application/json',
                                               'User-Agent': 'c3t-range-alert'})
    with urllib.request.urlopen(request_, timeout=8) as response:
        if response.status >= 300:
            raise ValueError(f'the webhook answered {response.status}')


def alertable(payload):
    """{key: summary} for what may leave this host: platform items that need action now."""
    shown, _ = visible(payload)
    return {key(row): row['summary'] for row in shown
            if row.get('kind') == 'platform' and row.get('urgency') == 'now'}


def notify(payload, send=None):
    """Say each new platform problem once, and say when there are none left.

    Never raises and never blocks a refresh for long. A webhook that is refusing messages
    is remembered, and shows up in the brief, because an alert channel that has quietly
    died is the same silence this exists to end.
    """
    url = alert_destination()
    if not url or url == 'disabled':
        return None
    try:
        state = json.loads(ALERTED.read_text())
    except (OSError, ValueError):
        state = {}
    told = state.get('keys') or {}
    current = alertable(payload)
    fresh = [digest for digest in current if digest not in told]
    host = os.uname().nodename
    if fresh:
        text = (f'C3T range {host}: action required now\n'
                + '\n'.join('- ' + current[digest] for digest in fresh)
                + '\nOn the host: sudo c3tctl brief')
    elif told and not current:
        text = f'C3T range {host}: all clear. Nothing on the platform needs action now.'
    else:
        text = None
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    if text:
        try:
            (send or post_webhook)(url, text)
        except Exception as problem:                               # noqa: BLE001
            # Not recorded as told, so the next refresh tries again.
            state['error'] = f'{type(problem).__name__}: {problem}'[:200]
            state['error_at'] = stamp
            atomic_write(ALERTED, json.dumps(state, indent=2), mode=0o640)
            return False
    state = {'keys': {digest: told.get(digest, stamp) for digest in current}}
    atomic_write(ALERTED, json.dumps(state, indent=2), mode=0o640)
    return bool(text)


def alert_health():
    """Brief items about the alert channel itself."""
    url = alert_destination()
    if url is None:
        return [item('later', 'platform', 'Nothing tells anybody when the platform breaks',
                     'The brief waits to be looked at, here and on the dashboard. In November a '
                     'failed backup waited three weeks.',
                     'set alert_webhook in /etc/c3t/config.yml to a Discord or Slack webhook URL, '
                     'or to disabled')]
    if url == 'disabled':
        return []
    try:
        state = json.loads(ALERTED.read_text())
    except (OSError, ValueError):
        return []
    if state.get('error'):
        return [item('soon', 'platform', 'The alert webhook is not accepting messages',
                     state['error'], 'sudo c3tctl brief --test-alert')]
    return []


def test_alert(send=None):
    """Send one message that says it is a test. Returns a sentence; raises with the reason."""
    url = alert_destination()
    if not url or url == 'disabled':
        raise ValueError('alert_webhook is not set in /etc/c3t/config.yml, so there is nowhere to send a test')
    (send or post_webhook)(url, f'C3T range {os.uname().nodename}: this is a test of the alert channel. '
                                'Nothing is wrong.')
    try:
        state = json.loads(ALERTED.read_text())
    except (OSError, ValueError):
        state = {}
    if state.pop('error', None):
        state.pop('error_at', None)
        atomic_write(ALERTED, json.dumps(state, indent=2), mode=0o640)
    return 'Sent. If it did not arrive, the webhook URL is for a different channel.'


def stored():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {'at': None, 'items': []}


def render(payload, colour=lambda text, *a: text, numbered=False):
    lines, at = [], payload.get('at')
    items, hidden = visible(payload)
    if not items:
        if not hidden:
            lines.append('  Nothing is waiting on you.')
        else:
            lines.append('  Nothing is waiting on you. ' + hidden_label(payload)
                         + ' - sudo c3tctl brief --restore')
        return lines
    order = {row['urgency']: [] for row in items}
    for index, row in enumerate(items, 1):
        order[row['urgency']].append((index, row))
    for level in URGENCY:
        group = order.get(level) or []
        if not group:
            continue
        heading = {'now': 'ACTION REQUIRED NOW', 'soon': 'BEFORE TONIGHT',
                   'later': 'WHEN TIME ALLOWS'}[level]
        lines.append('  ' + colour(heading, 'heading'))
        for index, row in group:
            label = colour(f'{index:>2}. ', 'muted') if numbered else '    '
            lines.append('    ' + label + row['summary'])
            if row.get('detail'):
                lines.append('         ' + colour(row['detail'], 'muted'))
            if row.get('do'):
                lines.append('         ' + colour(row['do'], 'accent'))
    if hidden:
        lines.append('  ' + colour(hidden_label(payload) + ' - sudo c3tctl brief --restore', 'muted'))
    if at:
        lines.append('  ' + colour(f'as of {at[:16].replace("T", " ")}', 'muted'))
    return lines


if __name__ == '__main__':
    if os.geteuid() != 0:
        sys.exit('run as root')
    print('\n'.join(render(refresh())))
