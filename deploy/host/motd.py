#!/usr/bin/env python3
"""The banner a rostered account sees at login.

Printed twice over, from two places, because the two kinds of account arrive by different
routes. A cadet never reaches a shell on this host: sshd force-commands them through
c3t-login, which prints this and then execs into their workspace container. The XO, the CIC
and the coaches do get a host shell, and reach it through /etc/profile.d/c3t-motd.sh.

Deliberately local and fast. It reads /srv/c3t/roster-state.json and the schedule module and
nothing else: no database, no API, no network. A banner that can hang is a login that can
hang, and this one runs before the range CLI has even started. Anything that needs live
numbers belongs in `c3t status`, which a cadet sees one line later anyway.
"""
import datetime as dt
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys

STATE = Path('/srv/c3t/roster-state.json')
SOURCE = Path(__file__).resolve().parents[2]

# C3T, and then the name spelled out. The full name will not fit as block letters inside
# eighty columns - "CADET COMPETITIVE" alone is over a hundred - and a banner that wraps is
# worse than one that does not shout.
MARK = r"""
  ██████╗ ██████╗ ████████╗
 ██╔════╝ ╚════██╗╚══██╔══╝
 ██║       █████╔╝   ██║
 ██║       ╚═══██╗   ██║
 ╚██████╗ ██████╔╝   ██║
  ╚═════╝ ╚═════╝    ╚═╝
"""

SECTION_COLOUR = {'black': '\033[38;5;250m', 'gold': '\033[38;5;178m',
                  'grey': '\033[38;5;245m', 'red': '\033[38;5;160m'}
GOLD, NAVY, DIM, BOLD, OFF = '\033[38;5;137m', '\033[38;5;67m', '\033[2m', '\033[1m', '\033[0m'


def paint(colour):
    """Colour only when somebody is watching, and never when NO_COLOR is set."""
    if os.environ.get('NO_COLOR') or not sys.stdout.isatty():
        return lambda text: text
    return lambda text: colour + text + OFF


def quota_used(user):
    """The account's own disk use, or None. Never raises: this is a banner."""
    try:
        out = subprocess.run(['quota', '-u', '-w', '-p', user], capture_output=True,
                             text=True, timeout=3).stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out:
        parts = line.split()
        if len(parts) >= 4 and parts[0].startswith('/'):
            try:
                used, soft = int(parts[1].rstrip('*')), int(parts[2])
            except ValueError:
                return None
            if soft:
                return f'{used / 1048576:.1f} of {soft / 1048576:.0f} GiB'
    return None


def next_practice(today):
    try:
        sys.path.insert(0, str(SOURCE))
        import schedule
    except Exception:
        return None, None
    days = sorted((d for d in schedule.DAYS if d.get('date')), key=lambda d: d['date'])
    for day in days:
        date = dt.date.fromisoformat(str(day['date']))
        if date >= today:
            return day, (date - today).days
    return None, None


def htb_for(section, today):
    try:
        sys.path.insert(0, str(SOURCE))
        import schedule
    except Exception:
        return None, None
    for label, boxes in schedule.HTB_WINDOWS:
        opens, closes = label.split('-')
        year = today.year
        try:
            start = dt.datetime.strptime(f'{opens}{year}', '%d%b%Y').date()
            end = dt.datetime.strptime(f'{closes}{year}', '%d%b%Y').date()
        except ValueError:
            continue
        if end < start:                      # a window that crosses the new year
            end = end.replace(year=year + 1)
        if start <= today <= end and section in boxes:
            return label, boxes[section][0]
    return None, None


def ai_watch(user, roles):
    """What the AI watch has seen since this person last looked.

    The CIC asked to be told at their next login rather than at the end of a season, so the
    watermark is per-account and lives in their own home: read the new records, print them,
    and remember where we got to. Nobody else sees this section, and no cadet is told they
    were noticed - see the top of dnswatch.py for why that is deliberate.

    Every failure here is swallowed. A login must not depend on a report about logins.
    """
    if 'cic' not in roles:
        return []
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import dnswatch
    except Exception:
        return []
    try:
        home = Path(pwd.getpwnam(user).pw_dir)
    except (KeyError, OSError):
        return []
    mark = home / '.c3t-ai-watch'
    try:
        since = mark.read_text().strip() or None
    except OSError:
        since = None
    try:
        fresh = dnswatch.events(since=since)
    except Exception:
        return []

    gold, navy, dim = paint(GOLD), paint(NAVY), paint(DIM)
    out = []
    if fresh:
        newest = fresh[-1]['at']
        out.append('  ' + navy(f'{"AI WATCH":<12}')
                   + gold(f'{len(fresh)} new') + '  '
                   + dim('since ' + (since[:16].replace("T", " ") if since else 'the watch started')))
        for row in fresh[-8:]:
            who = row.get('uid') or row.get('ip') or '?'
            when = str(row.get('at', ''))[5:16].replace('T', ' ')
            out.append('              ' + f'{who:<18}' + f'{row.get("platform", ""):<15}'
                       + dim(f'{row.get("kind", "")}  {when}'))
        if len(fresh) > 8:
            out.append('              ' + dim(f'and {len(fresh) - 8} more'))
        out.append('              ' + dim('sudo c3tctl aiwatch --days 7'))
        try:
            mark.write_text(newest + '\n')
        except OSError:
            pass
    else:
        out.append('  ' + navy(f'{"AI WATCH":<12}')
                   + dim('nothing new' + (' since ' + since[:16].replace('T', ' ') if since else '')))
    try:
        live = subprocess.run(['systemctl', 'is-active', '--quiet', 'c3t-dnswatch.service'],
                              timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        live = True
    if not live:
        out.append('              ' + gold('the collector is not running')
                   + dim('; sudo systemctl restart c3t-dnswatch'))
    return out


def waiting_on_you(roles):
    """Everything waiting on this person, from every system, in one block.

    The same list `sudo c3tctl brief` prints and the same list the `c3t` menu shows. One
    computation in attention.py behind all three, so a banner that says the exercise is
    staged and a menu that says it is not cannot both exist.

    Read from the file the five-minute timer leaves behind rather than computed here. Two
    of its sources are network calls, and a banner that can hang is a login that can hang.
    """
    if not roles & {'cic', 'xo', 'platform_owner'}:
        return []
    try:
        payload = json.loads(Path('/srv/c3t/attention.json').read_text())
    except (OSError, ValueError):
        return []
    # The stored payload holds every item; acknowledgements are applied when it is read, so
    # that --restore can bring one back without recomputing. This has to apply them too.
    # Reading the raw list here was the whole defect: `c3tctl brief` hid an item somebody had
    # cleared and the banner went on printing it, which is precisely the two-surfaces-
    # disagreeing problem the single computation exists to prevent.
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import attention
        items, _ = attention.visible(payload)
    except Exception:                                              # noqa: BLE001
        items = payload.get('items') or []
    if not items:
        return []
    gold, navy, dim = paint(GOLD), paint(NAVY), paint(DIM)
    counts = {level: sum(1 for row in items if row['urgency'] == level)
              for level in ('now', 'soon', 'later')}
    headline = ', '.join(f'{counts[level]} {level}' for level in ('now', 'soon', 'later')
                         if counts[level])
    out = ['  ' + navy(f'{"WAITING":<12}') + gold(headline)
           + '  ' + dim('sudo c3tctl brief, or pick it from the c3t menu')]
    for row in items[:6]:
        mark = {'now': gold('!'), 'soon': dim('-'), 'later': dim(' ')}[row['urgency']]
        out.append(f'              {mark} ' + str(row['summary'])[:66])
    if len(items) > 6:
        out.append('              ' + dim(f'and {len(items) - 6} more'))
    stamp = str(payload.get('at') or '')[:16].replace('T', ' ')
    if stamp:
        out.append('              ' + dim(f'as of {stamp}'))
    return out


def banner(user, today=None):
    today = today or dt.date.today()
    try:
        records = {r['uid']: r for r in json.loads(STATE.read_text())}
    except (OSError, ValueError):
        return ''
    me = records.get(user)
    if not me:
        return ''

    section = me.get('section', 'red')
    gold, navy, dim, bold = paint(GOLD), paint(NAVY), paint(DIM), paint(BOLD)
    tint = paint(SECTION_COLOUR.get(section, ''))
    roles = [r for r in me.get('roles', []) if r != 'guest'] or ['cadet']
    index = me.get('index')

    lines = [gold(MARK.rstrip('\n')),
             '  ' + dim('C A D E T   C O M P E T I T I V E   C Y B E R   T E A M'), '']

    def row(label, value):
        lines.append('  ' + navy(f'{label:<12}') + value)

    row('ACCOUNT', f"{bold(me.get('full_name', user))}  {dim('(' + user + ')')}")
    row('SECTION', tint(section.upper()) + '   ' + dim(', '.join(r.replace('_', ' ') for r in roles)))
    if index:
        row('NETWORK', f"172.24.{index}.0/24   {dim('workspace')} 172.24.{index}.10"
                       f"   {dim('index')} {index}")
    if not me.get('active'):
        lines.append('  ' + gold('NO KEY') + '      '
                     'This account is disabled until your public key is merged into c3t-roster.')
    used = quota_used(user)
    if used:
        row('DISK', used)

    day, away = next_practice(today)
    if day:
        when = 'today' if away == 0 else 'tomorrow' if away == 1 else f'in {away} days'
        row('NEXT', f"{day['day']} {day['date']}  {day['topic']}  {dim(when)}")
        # What a session is for, or that the night is a lab. A calendar line reading "PC8
        # Team R1 Work Session" does not say what to bring to it.
        try:
            import schedule
            note = schedule.NOTES.get(day.get('id'))
        except Exception:
            note = None
        if day.get('kind') == 'lab':
            row('', dim('a lab night: c3t lab reads the guide, c3t start opens it'))
        elif note:
            row('', dim(note if len(note) <= 96 else note[:93] + '...'))
    label, box = htb_for(section, today)
    if label:
        row('HTB', f"{box}   {dim(label)}")
    for extra in (waiting_on_you(set(me.get('roles', []))),
                  ai_watch(user, set(me.get('roles', [])))):
        if extra:
            lines.append('')
            lines.extend(extra)

    lines.append('')
    return '\n'.join(lines) + '\n'


def main():
    user = sys.argv[1] if len(sys.argv) > 1 else os.environ.get('USER', '')
    text = banner(user)
    if text:
        sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
