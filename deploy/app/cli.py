"""Dependency-free SSH CLI. Token is injected by the host into the workspace."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import textwrap
import urllib.error
import urllib.parse
import urllib.request

try:
    from .colours import colour, PALETTE, supports_colour
    from . import tui
    from . import preferences
except ImportError:
    from colours import colour, PALETTE, supports_colour
    import tui
    import preferences

ATTESTATION = 'I affirm that I will use no AI and receive no assistance during this assessment.'

def request(path, data=None, query=None):
    token = os.getenv('C3T_TOKEN')
    if not token:
        token = Path(os.getenv('C3T_TOKEN_FILE','/run/c3t/token')).read_text().strip()
    url = os.getenv('C3T_API_URL','http://172.21.0.10:8000').rstrip('/')+'/v1/'+path
    if query:
        url += '?'+urllib.parse.urlencode({k:v for k,v in query.items() if v is not None})
    req = urllib.request.Request(url,data=json.dumps(data).encode() if data is not None else None,
                                 headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=50) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            message = json.load(exc).get('detail',str(exc))
        except (ValueError,AttributeError):
            message = str(exc)
        raise RuntimeError(message) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError('C3T API unavailable. Previously recorded work is safe; ask your Section Leader for the offline bundle.') from exc

DRAFT = None

def edit_notes(filename=None):
    """Open the editor on a draft that outlives this process.

    The draft used to live in a TemporaryDirectory, so the moment the POST after it failed -
    the API briefly unreachable, a window closed, anything - the cadet's typed writeup was
    deleted before they saw the error, and the error they saw said their work was safe. It
    now sits in their home directory, which is a persistent bind mount in the workspace, and
    the failure path tells them where it is and how to resend it.
    """
    global DRAFT
    if filename:
        return Path(filename).read_text(encoding='utf-8')
    DRAFT = Path(os.path.expanduser('~'))/'.c3t-draft.md'
    if not DRAFT.exists():
        DRAFT.write_text('',encoding='utf-8')
    # $EDITOR is an argv string, never a shell command.
    result = subprocess.run(preferences.editor()+[str(DRAFT)],check=False)
    if result.returncode:
        raise RuntimeError(f'Editor failed; your draft is kept at {DRAFT}')
    return DRAFT.read_text(encoding='utf-8')

def draft_kept():
    """The line to append to an error after the editor has already run."""
    if DRAFT and DRAFT.exists() and DRAFT.read_text(encoding='utf-8').strip():
        return f'\nYour text is saved at {DRAFT}. Resend it with: c3t notes --file {DRAFT}'
    return ''

def draft_done():
    if DRAFT:
        DRAFT.unlink(missing_ok=True)

def file_data(filename):
    path = Path(filename)
    if path.stat().st_size>10*1024*1024:
        raise RuntimeError('Artifacts are limited to 10 MiB. Large training images belong in the managed artifact library.')
    return {'filename':path.name,'data':base64.b64encode(path.read_bytes()).decode()}

# The commands with no options of their own. Each still needs its one line: `c3t help`
# is what the login card calls "every command", and a command with no description
# there is a command nobody finds.
SIMPLE_COMMANDS = {'status': 'where you stand tonight, in five lines',
                   'lab': "tonight's lab: what it is, where the evidence is, how to work it",
                   'start': "open tonight's lab or exercise, and bring up your box if it has one", 'tasks': "tonight's task list, and how to hand each one in", 'reset': 'rebuild your workspace; your home directory is kept',
                   'extend': 'give your target machine more time',
                   'history': 'every night you have worked, and what you scored',
                   'web': 'a single-use link to your record in a browser',
                   'console': 'your shell in a browser tab, with tonight underneath it',
                   'desktop': 'your Kali desktop in a browser tab: Firefox, Burp, Wireshark, Ghidra',
                   'async': 'everything asynchronous: Hack The Box, TryHackMe, what is due',
                   'evidence': 'a link for uploading a screenshot from your laptop'}

# What `c3t help` prints. argparse's own output lists thirty names in one unreadable line,
# twice, and then describes whichever of them happened to carry a help string - which for a
# long time was four. A cadet told to run this to find "every command" found a wall. The
# groups below are the order somebody actually needs them in on a practice night.
COMMAND_GROUPS = (
    ("Tonight", ('status', 'lab', 'start', 'tasks', 'submit', 'upload', 'check', 'hint', 'notes',
                 'attest', 'reset', 'extend')),
    ("Your section's block", ('drills', 'boards')),
    ("Your record", ('history', 'async', 'htb', 'thm', 'progress')),
    ("Reading and settings", ('welcome', 'howto', 'decks', 'exercises', 'profile', 'help')),
    ("From a browser", ('desktop', 'console', 'web', 'evidence')),
    ("Section Leader and up", ('roster', 'review', 'plan', 'report')),
)


def command_map(p, mode):
    """Every command, grouped, with the one line that says what it is for."""
    blurbs = {}
    for action in p._subparsers._group_actions[0]._choices_actions:
        blurbs[action.dest] = action.help or ''
    print()
    print('  ' + colour('C3T COMMANDS', 'accent', mode)
          + colour('   c3t help COMMAND for one of them in detail', 'muted', mode))
    for title, names in COMMAND_GROUPS:
        shown = [n for n in names if n in blurbs]
        if not shown:
            continue
        print()
        print('  ' + colour(title, 'heading', mode))
        for name in shown:
            print('    ' + colour(f'c3t {name:<10}', 'accent', mode)
                  + colour(blurbs[name], 'muted', mode))
    missing = [n for n in blurbs if not any(n in names for _, names in COMMAND_GROUPS)]
    if missing:
        print()
        print('  ' + colour('Also', 'heading', mode))
        for name in sorted(missing):
            print('    ' + colour(f'c3t {name:<10}', 'accent', mode)
                  + colour(blurbs[name], 'muted', mode))
    print()
    print('  ' + colour('Nothing to memorise: ', 'muted', mode) + colour('c3t', 'accent', mode)
          + colour(' on its own opens the menu.', 'muted', mode))
    print()


def parser():
    p = argparse.ArgumentParser(prog='c3t',description='C3T BFE-Server terminal training log')
    p.add_argument('--color',choices=('auto','always','never'),default='auto')
    p.add_argument('--exercise',metavar='N|board|ID',
                   help='Which exercise: its number from `c3t exercises`, the word board '
                        'for your own section\'s Drill Board today, or the full id')
    p.add_argument('--json',action='store_true',help='Machine-readable output')
    p.add_argument('--plain',action='store_true',
                   help='Never draw a screen; print and exit, the way flags always did')
    sub = p.add_subparsers(dest='command', metavar='COMMAND')
    # Two shorthands for the two things a cadet reads most. `c3t --exercise board tasks` is a
    # lot of typing for "what am I meant to be doing", and the section block is thirty-five
    # minutes long. Both default to today.
    sub.add_parser('welcome', help='the login card: tonight, and where to start')
    decks_cmd = sub.add_parser('decks', help='the published slide decks, and the link to open one')
    decks_cmd.add_argument('--all', action='store_true',
                           help='include the nights that have already gone by')
    sub.add_parser('drills', help="tonight's drills on your own section board")
    sub.add_parser('boards', help="every section's Drill Board tonight")
    for name, blurb in SIMPLE_COMMANDS.items():
        sub.add_parser(name, help=blurb)
    ex = sub.add_parser('exercises', help='every practice you can work on, with its number')
    ex.add_argument('--all', action='store_true',
                    help='include the nights that have already gone by')
    guide = sub.add_parser('howto', help='the cadet handbook: a practice night, start to finish')
    guide.add_argument('role', nargs='?', choices=('cadet', 'sl', 'xo', 'cic'),
                       help='read another role\'s manual; yours is the default')
    prof = sub.add_parser('profile', help='your settings: colour, and whether screens are drawn')
    prof.add_argument('--edit',action='store_true',help='open it in your editor, creating it first')
    help_cmd = sub.add_parser('help', help='this map, or `c3t help COMMAND` for one command')
    help_cmd.add_argument('topic',nargs='?')
    flag = sub.add_parser('submit', help='hand in a flag for a task'); flag.add_argument('task_id',type=int)
    # nargs='+', because plenty of accepted answers are phrases - "svc backup", "the intake
    # log", "500 unknown verb" - and a single positional turned those into an argparse error
    # about unrecognized arguments. Joined with single spaces, which is exactly what
    # grade_answer normalises to anyway, so quoting still works and not quoting now does too.
    flag.add_argument('flag', nargs='+', metavar='ANSWER')
    check = sub.add_parser('check', help='re-run the checker on a task you have handed in'); check.add_argument('task_id',type=int)
    upload = sub.add_parser('upload', help='hand in a file: a screenshot, a capture, a writeup'); upload.add_argument('task_id',type=int); upload.add_argument('file')
    notes = sub.add_parser('notes', help='your notes for tonight, kept with your record'); notes.add_argument('--file')
    hint = sub.add_parser('hint', help='take the hint for a task; it is recorded that you did'); hint.add_argument('hint_id',type=int,metavar='TASK')
    attest = sub.add_parser('attest', help='sign the honour statement for tonight'); attest.add_argument('--agree',action='store_true')
    roster = sub.add_parser('roster', help='take attendance for your section  (Section Leader)'); roster.add_argument('action',nargs='?',choices=('confirm',)); roster.add_argument('--section')
    roster.add_argument('--absent',action='append',default=[]); roster.add_argument('--present',action='append',default=[])
    roster.add_argument('--late',action='append',default=[])
    roster.add_argument('--excused',action='append',nargs=2,metavar=('USER','REASON'),default=[])
    progress = sub.add_parser('progress', help='your section, task by task  (Section Leader)'); progress.add_argument('--section')
    report = sub.add_parser('report', help='the night or the week, for an AAR  (Section Leader)'); report.add_argument('--week',action='store_true'); report.add_argument('--date')
    plan = sub.add_parser('plan', help="write your section's drills for a date  (Section Leader)"); plan.add_argument('--date'); plan.add_argument('--file')
    plan.add_argument('--show',action='store_true',help='just print what you have written so far')
    review = sub.add_parser('review', help="sign off a cadet's task  (Section Leader)"); review.add_argument('uid',nargs='?'); review.add_argument('--task',type=int)
    review.add_argument('--download',metavar='SHA256'); review.add_argument('--output',metavar='FILE')
    decision = review.add_mutually_exclusive_group(); decision.add_argument('--accept',action='store_true'); decision.add_argument('--reject',action='store_true')
    review.add_argument('--reason')
    review.add_argument('--score', type=int, metavar='N',
                        help='award N of the task points instead of all or none')
    thm = sub.add_parser('thm', help='record TryHackMe progress'); thm.add_argument('values',nargs='*'); thm.add_argument('--path'); thm.add_argument('--note')
    htb = sub.add_parser('htb', help='your Hack The Box box: start, user, root, evidence'); htb.add_argument('action',nargs='?',choices=('start','user','root','evidence','review'))
    htb.add_argument('value',nargs='?'); htb.add_argument('--notes',action='store_true'); htb.add_argument('--file'); htb.add_argument('--window')
    decision = htb.add_mutually_exclusive_group(); decision.add_argument('--confirm',action='store_true'); decision.add_argument('--reject',action='store_true')
    htb.add_argument('--reason')
    return p

def dim_note(text, mode):
    return colour(text,'muted',mode)


TIER_STYLE = {'all': 'accent', 'grey+': 'grey', 'gold+': 'gold', 'black': 'black', 'stretch': 'muted'}

# How a cadet hands this particular task in.
#
# The verify type was the most useful field on the board and the only one never shown. A
# cadet who cannot see it types `c3t submit` at an upload task, is told the flag is wrong,
# and believes their answer was judged - which is a true sentence about the wrong question.
#
# `manual` takes an upload like `artifact` does, and that matters more than it looks. Eight of
# the twelve tasks on 16 SEP were manual, this line used to read "hand-checked by your Section
# Leader" and name no command at all, and the API has accepted an upload against a manual task
# the whole time - it files it as "Awaiting Section Leader review", which is precisely the
# queue a Section Leader signs off from. So the one action available on two thirds of the
# board was the one the board declined to mention.
HAND_IN = {'flag': ('submit {n} <flag>', ''), 'answer': ('submit {n} <answer>', ''),
           'script': ('check {n}', 'runs the checker on your work'),
           'artifact': ('upload {n} <file>', ''),
           'manual': ('upload {n} <file>', 'your Section Leader signs it off')}


def local_clock(value, fmt='%Y-%m-%d %H:%M'):
    """A stored timestamp in the range's own timezone.

    Postgres hands these back in UTC, and the screens that showed them were slicing the
    string - so a hand-in made at 1756 during the 1715 block was displayed as 2156, four
    hours out and five once the clocks go back. Nobody reading a practice night wants UTC.
    """
    text = str(value or '')
    if not text:
        return ''
    try:
        from zoneinfo import ZoneInfo
        import datetime as _dt
        stamp = text.replace(' ', 'T', 1)
        if stamp.endswith(('Z', 'z')):
            stamp = stamp[:-1] + '+00:00'
        # Postgres writes a two-digit offset - "+00" - and 3.10's fromisoformat only takes
        # +HH:MM. app.common.parse_time does this normalisation, but common.py is not in the
        # workspace image (only cli, colours, tui and preferences are), so the rule is
        # restated rather than imported. Getting this wrong is why the first version of this
        # function silently fell back to printing UTC.
        stamp = re.sub(r'([+-])(\d{2})$', r'\1\2:00', stamp)
        # It also drops trailing zeros from the seconds, and 3.10 takes three digits or six.
        stamp = re.sub(r'\.(\d+)', lambda found: '.' + (found.group(1) + '000000')[:6], stamp, count=1)
        moment = _dt.datetime.fromisoformat(stamp)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=_dt.timezone.utc)
        return moment.astimezone(
            ZoneInfo(os.getenv('C3T_TIMEZONE', 'America/New_York'))).strftime(fmt)
    except (ValueError, TypeError, ImportError):
        return text[:16].replace('T', ' ')


def glyphs():
    """Box drawing where the terminal can take it, ASCII where it cannot.

    A cadet piping `c3t tasks` into a file, or on a console without a UTF-8 locale, gets a
    list that still lines up instead of a column of question marks.
    """
    try:
        '\u2714\u25d0\u00b7\u2500'.encode(sys.stdout.encoding or 'ascii')
    # TypeError too: `encoding` is not guaranteed to be a string. Anything that wraps or
    # replaces stdout can leave something else there, and this runs on the login path, where
    # an exception is a cadet staring at a traceback instead of tonight's card.
    except (UnicodeEncodeError, LookupError, AttributeError, TypeError, ValueError):
        return {'complete': '+', 'attempted': '~', 'awaiting_review': '>',
                'not_started': '.', 'rule': '-',
                'turn': '`-', 'dot': '-'}
    return {'complete': '\u2714', 'attempted': '\u25d0', 'awaiting_review': '\u25b8',
            'not_started': '\u00b7',
            'rule': '\u2500', 'turn': '\u2514\u2500', 'dot': '\u00b7'}


# House style for a task text is "do the work; hand in A, B and C" - the work and the proof
# in one paragraph. Run together they read as sixty words of instruction, and a cadet who has
# done the work still has to re-read the whole thing to find out what to submit. Split on the
# seam the text already has.
HAND_IN_SEAM = re.compile(r'[,;:]\s+(?:and\s+|then\s+)?hand in\s+', re.I)


def task_parts(text):
    """(what to do, what to hand in). The second is None when the text has no such seam."""
    pieces = HAND_IN_SEAM.split(text, maxsplit=1)
    # The four-word floor keeps a text that merely opens with "Hand in ..." from being split
    # into an empty instruction and a deliverable.
    if len(pieces) == 2 and len(pieces[0].split()) >= 4:
        return pieces[0].rstrip(' ,;:'), pieces[1].strip()
    return text, None


def task_table(tasks, mode='auto', exercise=None):
    """The board a cadet actually reads, laid out in columns that line up.

    The old single line put the status marker after the task text, so on a board where the
    texts are different lengths - which is every board - no two markers were in the same
    column and the one question being asked ("what is left?") could not be answered by
    looking. Marker first, fixed width, and the text wraps under itself instead of running
    off an 80-column terminal.
    """
    mark = glyphs()
    width = max(60, min(shutil.get_terminal_size((100, 24)).columns, 110))
    # A lab is one list for the whole team: a core everybody finishes, and the rest. There
    # `all` is printed as CORE, because on a board with no tiers "ALL" reads as a count.
    lab = any(t['tier'] == 'stretch' for t in tasks)
    tier_name = (lambda tier: 'core' if lab and tier == 'all' else tier)
    tier_width = max((len(tier_name(t['tier'])) for t in tasks), default=5)
    number_width = max((len(str(t['task_id'])) for t in tasks), default=2)
    # 2 indent + marker + 2 + number + 2 + tier + 2 ... + right-hand points column
    left = 2 + 1 + 2 + number_width + 2 + tier_width + 2
    points_width = 8
    text_width = max(24, width - left - points_width)

    print()
    print('  ' + colour(f"{'':3}{'#':>{number_width}}  {'TIER':<{tier_width}}  "
                        f"{'TASK':<{text_width}}{'POINTS':>{points_width}}", 'heading', mode))
    print('  ' + colour(mark['rule'] * (width - 2), 'muted', mode))

    for task in tasks:
        state = task['status']
        work, deliverable = task_parts(task['text'])
        lines = textwrap.wrap(work, text_width) or ['']
        if task.get('title'):
            # A lab names its tasks. The name is what people call across the room.
            lines = [str(task['title'])[:text_width]] + lines
        worth = task.get('points')
        got = task.get('awarded')
        # A part mark says both numbers, because "14" alone on a 20-point task reads as a
        # task worth 14 rather than as a task somebody marked down.
        # Shown whenever a person wrote a number, not only on a pass. A marked-down attempt
        # counted toward the cadet's total in the summary line and appeared nowhere above it,
        # so the total could not be reconciled with anything on the screen.
        plain = f"{got}/{worth}" if task.get('scored_by_hand') else str(worth)
        score = colour(plain, 'ok' if state == 'complete' else 'muted', mode)
        head = ('  ' + colour(f"{mark[state]:<3}", {'complete': 'ok', 'attempted': 'warning',
                                                    'awaiting_review': 'accent',
                                                    'not_started': 'muted'}[state], mode)
                + colour(f"{task['task_id']:>{number_width}}", 'heading', mode) + '  '
                + colour(f"{tier_name(task['tier']).upper():<{tier_width}}", TIER_STYLE.get(task['tier'], 'muted'), mode)
                + '  ' + (colour(f"{lines[0]:<{text_width}}", 'heading', mode) if task.get('title')
                          else f"{lines[0]:<{text_width}}"))
        # Padded by hand rather than with a format spec: `score` carries escape codes, and
        # str.format counts those as characters, which is what pushed the column out of true.
        print(head + ' ' * max(1, points_width - len(plain)) + score)
        for line in lines[1:]:
            print(' ' * left + line)
        if deliverable:
            wrapped = textwrap.wrap('Hand in: ' + deliverable, text_width,
                                    subsequent_indent='         ')
            for line in wrapped:
                print(' ' * left + colour(line, 'muted', mode))
        if state == 'awaiting_review':
            print(' ' * (left - 3) + colour(mark['turn'] + ' ', 'muted', mode)
                  + colour('handed in - waiting on your Section Leader', 'accent', mode))
        elif task.get('verifier_error'):
            print(' ' * left + colour('verifier error - ask your Section Leader', 'fail', mode))
        elif state != 'complete':
            shape, note = HAND_IN.get(task.get('verify'), ('', 'ask your Section Leader'))
            prefix = f"c3t --exercise {exercise} " if exercise else 'c3t '
            hint = (prefix + shape.format(n=task['task_id'])) if shape else note
            print(' ' * (left - 3) + colour(mark['turn'] + ' ', 'muted', mode)
                  + colour(hint, 'accent', mode)
                  + (colour('   ' + note, 'muted', mode) if shape and note else '')
                  + (colour(f"   stuck? {prefix}hint {task['task_id']}", 'muted', mode)
                     if task.get('hint') else ''))

    done = sum(t['status'] == 'complete' for t in tasks)
    earned = sum(t.get('awarded') or 0 for t in tasks)
    total = sum(t.get('points') or 0 for t in tasks)
    needed = [t for t in tasks if t.get('required')]
    summary = f"{done}/{len(tasks)} done  {mark['dot']}  {earned}/{total} points"
    if needed:
        left_required = sum(t['status'] != 'complete' for t in needed)
        summary += f"  {mark['dot']}  " + (
            ('core finished' if lab else 'tier minimum met') if not left_required
            else f"{left_required} core task(s) still open" if lab
            else f"{left_required} required for your tier still open")
    print('  ' + colour(mark['rule'] * (width - 2), 'muted', mode))
    print('  ' + colour(summary, 'accent' if not needed or done == len(tasks) else 'warning', mode))
    print()


def cadet_grid(cadets, mode='auto'):
    """Every cadet's board on one screen, instead of every task text once per cadet.

    The tasks are the same for all of them - only `required` moves with the section - so the
    old layout reprinted twelve paragraphs twenty times and a Section Leader scrolled a page
    and a half to answer "who is stuck?". The texts are the legend, printed once; each cadet
    is one row of markers under the task numbers, which is the question actually being asked.
    """
    if not cadets:
        print(colour('  Nobody on this section has started.', 'muted', mode))
        return
    mark = glyphs()
    width = max(60, min(shutil.get_terminal_size((100, 24)).columns, 110))
    legend = max((c['tasks'] for c in cadets), key=len)

    print()
    print('  ' + colour('TASKS TONIGHT', 'heading', mode))
    number_width = max((len(str(t['task_id'])) for t in legend), default=2)
    tier_width = max((len(t['tier']) for t in legend), default=5)
    indent = 2 + number_width + 2 + tier_width + 2
    text_width = max(24, width - indent - 8)
    for task in legend:
        lines = textwrap.wrap(task_parts(task['text'])[0], text_width) or ['']
        print('  ' + colour(f"{task['task_id']:>{number_width}}", 'heading', mode) + '  '
              + colour(f"{task['tier'].upper():<{tier_width}}", TIER_STYLE.get(task['tier'], 'muted'), mode)
              + '  ' + f"{lines[0]:<{text_width}}" + colour(f"{task['points']:>6}", 'muted', mode))
        for line in lines[1:]:
            print(' ' * indent + line)

    uid_width = max(max(len(c['uid']) for c in cadets), 7)
    cell = number_width + 1
    strip_header = ''.join(f"{t['task_id']:>{number_width}} " for t in legend)
    print()
    print('  ' + colour(f"{'CADET':<{uid_width}}  {'TIER':<6}  {'REQ':<5}  "
                        f"{strip_header}{'POINTS':>8}", 'heading', mode))
    print('  ' + colour(mark['rule'] * min(width - 2,
                        uid_width + 2 + 6 + 2 + 5 + 2 + len(strip_header) + 8), 'muted', mode))
    for c in sorted(cadets, key=lambda c: (-c['required_complete'], c['uid'])):
        strip = ''
        by_id = {t['task_id']: t for t in c['tasks']}
        for task in legend:
            state = by_id.get(task['task_id'], {}).get('status', 'not_started')
            strip += colour(f"{mark[state]:>{number_width}} ",
                            {'complete': 'ok', 'attempted': 'warning',
                             'awaiting_review': 'accent', 'not_started': 'muted'}[state], mode)
        earned = sum(t.get('awarded') or 0 for t in c['tasks'])
        total = sum(t.get('points') or 0 for t in c['tasks'])
        met = c['tier_minimum']
        print('  ' + colour(f"{c['uid']:<{uid_width}}", 'heading', mode) + '  '
              + colour(f"{c['section'].upper():<6}", c['section'], mode) + '  '
              + colour(f"{str(c['required_complete']) + '/' + str(c['required_total']):<5}",
                       'ok' if met else 'warning', mode) + '  '
              + strip + colour(f"{str(earned) + '/' + str(total):>8}",
                               'ok' if met else 'muted', mode)
              + (colour('  reset x' + str(c['resets']), 'muted', mode) if c.get('resets') else ''))
    behind = sorted(c['uid'] for c in cadets if not c['tier_minimum'])
    print('  ' + colour(mark['rule'] * min(width - 2,
                        uid_width + 2 + 6 + 2 + 5 + 2 + len(strip_header) + 8), 'muted', mode))
    print('  ' + colour(f"{len(cadets) - len(behind)}/{len(cadets)} have met their tier minimum"
                        + (f"  {mark['dot']}  behind: " + ', '.join(behind) if behind else ''),
                        'accent' if not behind else 'warning', mode))
    print()


def archive_past(value, key, keep_all=False):
    """Fold dates that have gone by out of a listing, and count what was folded.

    Every one of these lists grows all semester and never shrinks. `c3t exercises` is 72
    lines in September with one night behind it; by December it is four times that, and the
    thing somebody is looking for - tonight, and the next few - has sunk to the bottom.

    Nothing is deleted and no state is written. A date is archived because it is past, which
    means the rule needs no upkeep and cannot be wrong about a date that has not arrived.
    Every archived row is one flag away, and naming one directly by number never stopped
    working, because this filters what is shown and not what exists.
    """
    rows = value.get(key) or []
    if keep_all:
        value['archived'] = 0
        return value
    # The platform's date, not this machine's. The API stamps it from the range timezone,
    # and a workspace agreeing with the server about what "today" is matters most at exactly
    # the hour somebody is still working - which is the hour they are furthest apart.
    import datetime as _dt
    today = str(value.get('today') or _dt.date.today())
    # A row is archived only when it has a date and that date has gone by. An undated row is
    # a data fault, and '' sorts below every real date, so the obvious comparison would file
    # it under "ancient" and make the fault invisible. Never hide what you could not classify.
    current = [row for row in rows
               if not row.get('date') or str(row['date']) >= today]
    value['archived'] = len(rows) - len(current)
    value[key] = current
    return value


def archive_note(value, mode, command):
    """The one line that says what was hidden and how to get it back."""
    hidden = value.get('archived') or 0
    if not hidden:
        return
    nights = 'date' if hidden == 1 else 'dates'
    print('  ' + colour(f"{hidden} earlier {nights} archived.", 'muted', mode)
          + colour(f"  Bring them back:  c3t {command} --all", 'accent', mode))


def review_queue(value, mode='auto'):
    """What is waiting for a sign-off, oldest first.

    Every task on a team practice night is `verify: manual` by design - the manifests say so,
    because a night has to run identically whether or not the range is up. That makes a staff
    sign-off the only route to a mark, and until now nothing listed what was waiting for one:
    `c3t review` needed a cadet's name and a task number, so you had to already know the
    answer to the question you were asking. One cadet's upload sat unreviewed for twenty days.
    """
    mark = glyphs()
    waiting = value.get('waiting') or []
    if not waiting:
        print('\n  ' + colour('Nothing is waiting for a sign-off.', 'ok', mode))
        print('  ' + colour('A hand-in appears here the moment a cadet uploads it.',
                            'muted', mode) + '\n')
        return
    width = max(len(str(row.get('uid') or '')) for row in waiting)
    print('\n  ' + colour(f"{len(waiting)} HAND-IN(S) WAITING FOR A SIGN-OFF", 'heading', mode))
    print('  ' + colour(mark['rule'] * 74, 'muted', mode))
    for row in waiting:
        when = local_clock(row.get('submitted_at'))
        print('  ' + colour(f"{str(row.get('uid') or ''):<{width}}", 'heading', mode)
              + colour(f"  task {row.get('task_id')}  {str(row.get('tier') or '').upper()}"
                       f"  {row.get('points')} pts  {when}", 'muted', mode))
        for line in textwrap.wrap(task_parts(str(row.get('text') or ''))[0], 68) or ['']:
            print('      ' + line)
        # --exercise, named. A night with Drill Boards has five instruments open at once, so
        # the API refuses an unqualified review and tells you to name one (api.py:794) - and
        # every practice in the calendar except two carries four boards. This screen was
        # printing the unqualified form, so the command the platform itself handed a Section
        # Leader answered 409 on the only nights it would ever be typed on.
        #
        # Printed rather than defaulted: the guard exists so a mark cannot land on the team
        # task when somebody meant the board's task of the same number, and quietly choosing
        # for them would be the mistake it is there to stop.
        named = f"c3t --exercise {value.get('practice')} review {row.get('uid')}"
        print('      ' + colour(f"{named} --task {row.get('task_id')}"
                                ' --accept --reason "..."', 'accent', mode))
        if row.get('artifact_hash'):
            print('      ' + colour(f"{named} --download {row['artifact_hash'][:16]}..."
                                    ' --output work', 'muted', mode))
    print('  ' + colour(mark['rule'] * 74, 'muted', mode))
    print('  ' + colour('Part marks:', 'muted', mode)
          + colour(' --score N', 'accent', mode)
          + colour('   Everything for one cadet:', 'muted', mode)
          + colour(f" c3t --exercise {value.get('practice')} review <uid>", 'accent', mode)
          + '\n')


def deck_list(value, mode='auto'):
    """Every published deck, with tonight's called out and the link written in full.

    `c3tctl deck list` has shown this on the host for a while, but only to whoever has a host
    shell - which is the XO and the CIC. A Section Leader lands in a workspace and a cadet
    never leaves one, so for everybody who actually stands up in front of the room the decks
    were not listed anywhere at all.
    """
    mark = glyphs()
    decks = value.get('decks') or []
    today = str(value.get('today') or '')
    if not decks:
        if value.get('archived'):
            print('\n  ' + colour('No deck for today or any night still ahead.', 'muted', mode))
            archive_note(value, mode, 'decks')
            print()
        else:
            print('\n  ' + colour('No deck has been published yet.', 'muted', mode))
            print('  ' + colour(f"They appear at {value.get('index_url', '')} once built.",
                                'muted', mode) + '\n')
        return
    width = max((len(str(d.get('lesson') or '')) for d in decks), default=20)
    print('\n  ' + colour('PUBLISHED DECKS', 'heading', mode)
          + colour('   open these on your laptop, not in here', 'muted', mode))
    print('  ' + colour(mark['rule'] * min(76, 14 + width + 30), 'muted', mode))
    for deck in decks:
        when = str(deck.get('date') or '')
        lesson = str(deck.get('lesson') or '')
        is_today = when == today
        line = ('  ' + colour(f"{when:<11}", 'accent' if is_today else 'muted', mode)
                + colour(f"{lesson:<{width}}", 'heading' if is_today else 'muted', mode))
        if is_today:
            line += colour('  tonight', 'ok', mode)
        print(line)
        size = deck.get('size')
        note = ('FILE MISSING' if deck.get('missing')
                else f"{round(size / 1024)} KB" if size else '')
        print('             ' + colour(str(deck.get('url') or ''), 'accent', mode)
              + colour(f"   {note}", 'fail' if deck.get('missing') else 'muted', mode))
    print('  ' + colour(mark['rule'] * min(76, 14 + width + 30), 'muted', mode))
    archive_note(value, mode, 'decks')
    print('  ' + colour('All of them: ', 'muted', mode)
          + colour(str(value.get('index_url') or ''), 'accent', mode) + '\n')


def welcome(args):
    """The card a cadet sees the moment they log in.

    Written from evidence rather than taste. On the night of 16 SEP fifteen cadets logged in,
    seven typed nothing at all, and only two ever ran `c3t` - because what greeted them at
    the prompt was the stock Kali copyright notice, which says nothing about tonight and
    never mentions the one command that does anything. The shell was a dead end with a legal
    disclaimer on it.

    Two rules hold this together. It never fails: a platform that cannot be reached still
    prints something that tells a cadet what to type, and every path returns 0, because the
    banner must never be the reason a login breaks. And it always ends with a command, so
    there is no state a cadet can land in where the next move is not written on the screen.
    """
    mark = glyphs()
    mode = args.color
    width = max(58, min(shutil.get_terminal_size((78, 24)).columns, 78))
    rule = colour(mark['rule'] * width, 'muted', mode)

    def card_open(right=''):
        head = colour('C3T', 'accent', mode) + colour('  BFE-Server', 'muted', mode)
        pad = max(1, width - 3 - len('  BFE-Server') - len(re.sub(r'\x1b\[[0-9;]*m', '', right)))
        print('\n' + head + ' ' * pad + right)
        print(rule)

    try:
        state = request('status', query={})
    except (OSError, RuntimeError, ValueError):
        # The platform is unreachable. Say so plainly, say what is safe, and still end on a
        # command - a cadet staring at a bare prompt is the failure this whole card exists
        # to prevent, and it is worst of all on the night something is actually broken.
        card_open()
        print(colour('  The platform did not answer just now.', 'warning', mode))
        print('  Your files in /home/cadet are safe and untouched.')
        print('  Try ' + colour('c3t status', 'accent', mode)
              + '. If that fails too, tell your Section Leader.\n')
        return 0

    account = state.get('account') or {}
    practice = state.get('practice') or {}
    progress = state.get('progress') or {}
    section = str(account.get('section') or '').lower()
    card_open(colour(str(account.get('uid') or ''), 'heading', mode)
              + '  ' + colour(section.upper(), section if section in PALETTE else 'muted', mode))

    if practice.get('id'):
        attendance = str(state.get('attendance') or '')
        short = ('marked present' if attendance.lower().startswith('present')
                 else 'draft - your SL confirms it' if 'DRAFT' in attendance
                 else attendance[:34] or 'not marked')
        print('  ' + colour('Tonight   ', 'muted', mode)
              + f"{practice.get('date', '')}  {practice.get('lesson', '')}"
              + colour(f"   {mark['dot']} {short}", 'muted', mode))
        done, total = progress.get('required_complete', 0), progress.get('required_total', 0)
        left = max(0, total - done)
        print('  ' + colour('Your work ', 'muted', mode)
              + colour(f"{done}/{total}", 'ok' if total and not left else 'warning', mode)
              + ' tier tasks done'
              + (colour(f"   {mark['dot']} {left} still open", 'warning', mode) if left else
                 colour(f"   {mark['dot']} tier minimum met", 'ok', mode)))
        if progress.get('notes_required') and not progress.get('notes_submitted'):
            print('  ' + colour('Deliverable still owed', 'warning', mode)
                  + colour('   c3t notes', 'accent', mode))
        first = [('c3t', 'the menu. Everything is in here, nothing to memorise'),
                 ('c3t tasks', "tonight's task list, and how to hand each one in"),
                 ('c3t drills', "your section's Drill Board for the 1715 block")]
        if practice.get('lab') or practice.get('kind') == 'lab':
            # A lab night has no deck. These three are the night, in order.
            first = [('c3t lab', "tonight's lab: what it is and how to work it"),
                     ('c3t start', 'open it: your evidence, and your box if it has one'),
                     ('c3t tasks', 'the tasks, and how to hand each one in')]
    else:
        print('  ' + colour('Tonight   ', 'muted', mode) + 'no practice is scheduled.')
        first = [('c3t', 'the menu. Everything is in here, nothing to memorise'),
                 ('c3t async', 'Hack The Box and TryHackMe, and what is due'),
                 ('c3t exercises', 'every night on the calendar, past and coming')]

    print()
    print('  ' + colour('START HERE', 'heading', mode))
    for command, what in first:
        print('    ' + colour(f"{command:<14}", 'accent', mode) + colour(what, 'muted', mode))
    print()
    print('  ' + colour('Lost?', 'muted', mode) + ' ' + colour('c3t howto', 'accent', mode)
          + colour('     Every command: ', 'muted', mode) + colour('c3t help', 'accent', mode)
          + colour('     This card again: ', 'muted', mode) + colour('c3t welcome', 'accent', mode))
    # One line for the half of the range that is not in this terminal. A feature a cadet has
    # to be told about is a feature seven of fifteen will never use; this card is the one
    # thing every one of them reads.
    print('  ' + colour('Need a GUI?', 'muted', mode) + ' ' + colour('c3t desktop', 'accent', mode)
          + colour('   Kali in your browser: Burp, Wireshark, Ghidra', 'muted', mode))
    if state.get('demo_warning'):
        print('  ' + colour(state['demo_warning'], 'warning', mode))
    print()
    return 0


def review_record(record, mode):
    """One cadet's record, as the person reviewing it reads it: where they are, and what they filed.

    This used to fall through to the raw JSON at the bottom of display. That is how a page
    filed with `c3t notes` reached its reader: on one line, every line break written out as
    backslash n, somewhere inside three screens of braces.
    """
    progress = record['progress']
    section = str(progress.get('section') or '')
    print()
    print('  ' + colour(f"{progress['uid']}  {progress.get('full_name') or ''}".rstrip(), 'heading', mode)
          + ('  ' + colour(section.upper(), section, mode) if section else ''))
    print()
    for task in progress.get('tasks') or []:
        tier = 'core' if task.get('tier') == 'all' else str(task.get('tier') or '')
        what = task.get('title') or ' '.join(str(task.get('text') or '').split())[:48]
        status = str(task.get('status') or '').replace('_', ' ')
        style = {'complete': 'ok', 'attempted': 'warning', 'awaiting_review': 'accent'}.get(task.get('status'), 'muted')
        print(f"  {task['task_id']:>3}  {tier:<8} {colour(f'{status:<16}', style, mode)} {what}")
    print()
    filed = [note for note in record.get('notes') or [] if str(note.get('body') or '').strip()]
    if not filed:
        print('  ' + colour('Nothing filed with c3t notes.', 'muted', mode))
        print()
        return
    for note in filed:
        when = tui.stamp(note.get('submitted_at'))
        print('  ' + colour('FILED WITH c3t notes' + (f'   {when}' if when else ''), 'heading', mode))
        print()
        for line in str(note['body']).rstrip('\n').split('\n'):
            print(('    ' + line).rstrip())
        print()


def display(value, mode='auto', exercise=None):
    if 'text' in value and 'nights' in value:
        print(value['text']); return
    if 'progress' in value and 'submissions' in value:
        review_record(value, mode)
        return
    if 'tasks' in value:
        task_table(value['tasks'], mode, exercise)
        return
    if 'decks' in value:
        deck_list(value, mode)
        return
    if 'waiting' in value:
        review_queue(value, mode)
        return
    if 'account' in value:
        a,p,g = value['account'],value['practice'],value['progress']
        print(colour('C3T BFE-Server','accent',mode)+'  '+a['uid']+'  '+colour(a['section'].upper(),a['section'],mode))
        print(f"{p['date']} | {p['lesson']} | {g['required_complete']}/{g['required_total']} tier tasks")
        print('Attendance: '+value['attendance'])
        # Being told there is no practice and nothing else is how the CLI felt broken on
        # every night that is not a practice night. Name what exists and what still works.
        if not p.get('id') and value.get('available'):
            print()
            print(colour('WHAT IS COMING','heading',mode))
            for item in value['available']:
                mark = 'ready' if item.get('deployed') else 'not staged yet'
                number = f"{item['number']:>3}" if item.get('number') else '  -'
                print(f"  {number}  {item['date']}  {str(item.get('lesson') or item['id'])[:34]:<34} {dim_note(mark,mode)}")
            print('\n  Name one any time by number:  c3t --exercise 2 tasks')
            print('  Tonight, without a practice: c3t htb | c3t async | c3t thm | c3t history | c3t exercises')
        if g['notes_required'] and not g['notes_submitted']:
            print(colour('Deliverable needed: c3t notes','warning',mode))
        if value.get('demo_warning'):
            print(colour(value['demo_warning'],'warning',mode))
        display(value['async'],mode)
        return
    if 'window' in value:
        if not value['window']:
            print(value.get('message','No current asynchronous window')); return
        print(colour('Asynchronous | '+value['window']['id'],'heading',mode))
        for c in value['cadets']:
            box = c.get('assignment') or {}
            thm = c.get('thm') or {}
            print(f"{c['uid']} | {box.get('machine','unassigned')} | HTB {c['htb']['state']} ({c['source']}) | {c['days_left']} days left")
            percent,target = thm.get('percent'),c['thm_target']
            if c.get('thm_exempt'):
                # Green, and it says why. "no report" against a blank target is what this
                # line used to print for a section that has no licences to report against,
                # and a Section Leader reading that sees somebody who has not started.
                reason = c.get('thm_exempt_reason') or 'no licence'
                done = f" | reported {percent}%" if percent is not None else ''
                print('  ' + colour(f"THM {c['thm_path']} [exempt] {reason}{done}", 'ok', mode))
            else:
                bar = '['+'#'*(percent//5)+'-'*(20-percent//5)+']' if percent is not None else '[no report]'
                print(f"  THM {c['thm_path']} {bar} {percent if percent is not None else '?'}% | target {target if target is not None else 'not configured'} | source {thm.get('source','none')}")
            if c['stalled']:
                print(colour('  [!] STALLED - fewer than four days remain','warning',mode))
        return
    if 'cadets' in value:
        cadet_grid(value['cadets'], mode)
        return
    if 'roster' in value:
        print(colour('Attendance DRAFT - login evidence requires human confirmation','heading',mode))
        for c in value['roster']:
            confirmed = c.get('confirmed') or {}
            seen = tui.stamp(c['first_seen'])
            note = f" ({confirmed['reason']})" if confirmed.get('reason') else ''
            print(f"{c['uid']:22} {c['draft']:10} {seen:18} | confirmed: {confirmed.get('status','none')}{note}"+(' GUEST' if c['guest'] else ''))
        print('Take attendance with c3t roster on a terminal, which opens the screen. The flags')
        print('still work: c3t roster confirm [--present U] [--late U] [--absent U] [--excused U REASON]')
        return
    if 'exercises' in value:
        # An empty table after the last night of the semester reads as a broken platform.
        # Say what is true instead: everything is behind us, and here is how to look back.
        if not value['exercises']:
            if value.get('archived'):
                print('\n  ' + colour('Nothing scheduled today or ahead. The semester is behind you.',
                                      'muted', mode))
                archive_note(value, mode, 'exercises')
            else:
                print('\n  ' + colour('No exercises on the calendar yet.', 'muted', mode))
            print()
            return
        print(colour('  #  DATE        LESSON                             STATE','heading',mode))
        for item in value['exercises']:
            state = 'ready' if item.get('deployed') else 'not staged'
            number = f"{item['number']:>3}" if item.get('number') else '  -'
            name = item.get('lesson') or item['id']
            if item.get('origin') == 'section-plan':
                name, number = f"{(item.get('section') or '').capitalize()} drills", '  -'
            print(f"{number}  {item['date']}  {str(name)[:33]:<33}  {state}")
            print(f"     {dim_note(item['id'],mode)}")
        print()
        archive_note(value, mode, 'exercises')
        print('  Name one before the command, by number:  c3t --exercise 7 tasks')
        print('  Your own section board today:            c3t --exercise board tasks')
        return
    if value.get('queued'):
        print(colour('[OK] '+value['message'],'ok',mode))
        return
    if value.get('rebuilt'):
        print(colour('[OK] '+value['message'],'ok',mode))
        if value.get('ip'):
            print(f"Workspace {value.get('workspace','')} at {value['ip']}")
        return
    if 'url' in value:
        print(value['url']); print(value['message']); return
    if 'accepted' in value:
        # Three outcomes, not two. A manual task is marked by a person, so handing one in
        # returns accepted=false - the same value a wrong flag returns. This printed
        # "[FAIL] not accepted" in red at a cadet who had just done the work correctly, on
        # every team task of every night, and exited 1 so a script would read it as an error.
        if value.get('awaiting_review'):
            print(colour('[>>] handed in', 'accent', mode))
            print('Your Section Leader signs this one off. '
                  'It is on their queue now; nothing more to do.')
        else:
            print(colour('[OK] accepted' if value['accepted'] else '[FAIL] not accepted',
                         'ok' if value['accepted'] else 'fail', mode))
        if value.get('evidence'):
            print(value['evidence'])
        return
    if 'rule' in value:
        print(colour(value['rule'],'warning',mode))
        print(f"Ready | target {value.get('target_ip') or 'workspace only'} | expires {value['expires_at']}")
        lab = value.get('lab')
        if lab:
            # The three things somebody who has just opened a lab needs, in the order they
            # need them, each as the thing to type.
            prefix = f"c3t --exercise {exercise} " if exercise else 'c3t '
            print()
            if lab.get('files'):
                print('  ' + colour(f"{'The evidence':<14}", 'muted', mode) + colour('cd ' + lab['files'], 'accent', mode))
            if value.get('target_ip'):
                print('  ' + colour(f"{'Your box':<14}", 'muted', mode) + colour(str(value['target_ip']), 'accent', mode)
                      + colour('   yours alone; nobody else can reach it', 'muted', mode))
            print('  ' + colour(f"{'The guide':<14}", 'muted', mode) + colour(prefix + 'lab', 'accent', mode))
            print('  ' + colour(f"{'The tasks':<14}", 'muted', mode) + colour(prefix + 'tasks', 'accent', mode))
        return
    if 'hint' in value:
        print(colour(f"Hint for task {value['task']}" if value.get('task') else 'Hint', 'heading', mode))
        for piece in textwrap.wrap(str(value['hint']), 84):
            print('  ' + piece)
        return
    print(json.dumps(value,indent=2,ensure_ascii=False))

def menu(state, mode, screens=False):
    """Tonight, and then either a pointer at the screen or the command list itself.

    This used to print twenty-five lines of commands and then draw the arrow-key menu on
    top of them, which is two interfaces answering the same question at once. It also kept
    its own copy of the list, in its own groups, with its own wording - and that copy had
    drifted: it never mentioned `c3t drills` or `c3t boards`, though the login card calls
    drills one of the three things to start with. There is one list now, the one `c3t help`
    prints, and a cadet who is getting a screen is not read it first.
    """
    display(state, mode)
    if screens:
        print('\n  ' + colour('Arrow keys or j and k, or press the number. ', 'muted', mode)
              + colour('q', 'accent', mode) + colour(' quits, ', 'muted', mode)
              + colour('c3t help', 'accent', mode) + colour(' lists every command.', 'muted', mode))
        return
    command_map(parser(), mode)
    if set(state['account']['roles']).intersection(('section_leader','xo','cic','platform_owner')):
        print('  ' + colour('Section Leader commands: ', 'muted', mode)
              + colour('c3t help sl', 'accent', mode))
        print()

def ask_for_a_box(args, state, date):
    """Nothing in the catalogue fits. Say what would, and it reaches the CIC at their login.

    A Section Leader who wants a box the list does not have has exactly two options without
    this: write a drill that does not fit the box they were given, or drop the idea. Both
    are invisible to the person who could have built it.
    """
    print('\n  The catalogue is a short list somebody reviewed, so wanting something else is')
    print('  normal. Say what the box should be and it goes to the CIC.')
    summary = tui.ask('  in one line, what should the box be')
    if len(summary.strip()) < 10:
        print('  Nothing asked for.')
        return
    detail = tui.ask('  anything more: services, what a cadet should be able to do (enter to skip)')
    result = request('target-request', {'summary': summary, 'detail': detail, 'date': date})
    print(colour('  [OK] ' + result['message'], 'ok', args.color))


def choose_grading(args, state, index, text, target):
    """How this drill is graded, in words. Returns the drill spec, or None if they backed out.

    Three kinds, and the reason there are three is that a flag alone is not enough. A flag
    answers "did you get there". Most drills are "what did you find", and for those the
    Section Leader already knows the answer and should be able to type it now rather than
    stand over five cadets at 1748.
    """
    options = [('you sign it off', 'you watched them do it'),
               ('they answer a question', 'you type the answer now; the platform compares it')]
    if target:
        options.append(('they find a flag on the box', 'the platform hides one per cadet'))
    pick = tui.choose(f'Drill {index}: how is it graded?', options)
    if pick is None:
        return None
    if pick == 0:
        return {'text': text, 'verify': 'manual'}

    if pick == 1:
        print(f'\n  "{text}"')
        print('  What should a cadet type for c3t submit to accept it?')
        answers = []
        while len(answers) < 5:
            answer = tui.ask('  accepted answer' if not answers else '  another (enter to stop)')
            if not answer:
                break
            if len(answer) > state['limits']['answer_chars']:
                print(f"  At most {state['limits']['answer_chars']} characters.")
                continue
            answers.append(answer)
        if not answers:
            print('  An answered drill needs at least one answer.')
            return choose_grading(args, state, index, text, target)
        exact = tui.choose('Does capitalisation matter?',
                           [('no', 'find, FIND and Find are all accepted'),
                            ('yes', 'exactly as you typed it')])
        if exact is None:
            return None
        return {'text': text, 'verify': 'answer', 'answers': answers, 'exact': bool(exact)}

    place = choose_place(state, target, index)
    if place is None:
        return None
    spec = {'text': text, 'verify': 'flag', 'where': place['key']}
    path = f"{str(place['dir']).rstrip('/')}/drill{index}.txt"
    print('\n  The flag will be at ' + colour(path, 'accent', args.color)
          + ', different for every cadet.')
    if place['key'] != 'drill-dir':
        print('  They can only read it once they have got that far, which is the drill.')
    add = tui.choose('Add the path to the drill text, so they know where to look?',
                     [('no', 'the drill already says, or you want them to find it'),
                      ('yes', f'appends "the flag is at {path}"')])
    if add is None:
        return None
    if add:
        longer = f'{text} (the flag is at {path})'
        if len(longer) > state['limits']['drill_chars']:
            print('  That would run the drill past the line limit, so it was left as written.')
        else:
            spec['text'] = longer
    return spec


def choose_place(state, target, index):
    places = state['targets'][target].get('flag_places') or []
    if not places:
        return {'key': 'drill-dir', 'dir': '/opt/drill/flags'}
    pick = tui.choose(f'Drill {index}: where should the flag be?',
                      [(place['key'], place.get('label', '')) for place in places])
    return None if pick is None else places[pick]


def write_plan(args, state):
    """Ask for a section training plan, one question at a time.

    A Section Leader should not have to learn YAML, a repository layout and a git workflow
    to write down three drills. They answer, this sends the answers, and the host opens the
    pull request, because a workspace cannot reach Gitea and should not hold a credential
    for it. The XO still merges; nothing about the gate changes.
    """
    limits = state['limits']
    upcoming = list(state['dates'])
    if not upcoming:
        print('No practice dates are scheduled.')
        return None
    pick = tui.choose('Which practice night?',
                      [(str(d['date']), (d['lesson'] or '')
                        + ('   already written' if d['written'] else '')) for d in upcoming],
                      hint='a number picks it, enter chooses, q cancels')
    if pick is None:
        return None
    date = str(upcoming[pick]['date'])
    lesson = upcoming[pick]['lesson']

    names = sorted(state['targets'])
    while True:
        options = [('no box', 'three drills you sign off or answer, as boards were')]
        options += [(name, state['targets'][name]['summary']) for name in names]
        options.append(('ask for a different box', 'none of these fit; tell the CIC what would'))
        pick = tui.choose(f'A box for the block? ({state["section"]} section, {date})', options,
                          hint='a number picks it, enter chooses, q cancels')
        if pick is None:
            return None
        if pick == len(options) - 1:
            ask_for_a_box(args, state, date)
            continue
        target = names[pick - 1] if pick else None
        break
    if target:
        print(f"\n  {target}: {state['targets'][target].get('good_for','')}")
        ports = state['targets'][target].get('ports')
        if ports:
            print(f"  open ports: {', '.join(str(port) for port in ports)}")

    heading = colour(f"{limits['drills']} drills for {date}", 'heading', args.color)
    print('\n' + heading + '  ' + colour(lesson or '', 'muted', args.color))
    print(f"Each one line, at most {limits['drill_chars']} characters, plain ASCII.")
    print('A drill is a task with an outcome you can see from across the room.\n')
    drills = []
    while len(drills) < limits['drills']:
        text = tui.ask(f'  drill {len(drills) + 1}')
        if not text:
            print('  A drill cannot be blank. q at the next menu backs out.')
            continue
        if len(text) > limits['drill_chars']:
            print(f'  That is {len(text)} characters; the limit is {limits["drill_chars"]}. '
                  'It has to fit one line on your slide.')
            continue
        if not text.isascii():
            print('  Plain ASCII only. Smart quotes pasted from a document are the usual cause.')
            continue
        spec = choose_grading(args, state, len(drills) + 1, text, target)
        if spec is None:
            return None
        drills.append(spec)

    focus = tui.ask('  focus, replaces the topic on your slide (enter to skip)')[:limits['focus_chars']]
    notes = tui.ask('  a note for your slide (enter to skip)')[:limits['notes_chars']]

    fields = {'date': date, 'drills': drills, 'target': target,
              'focus': focus or None, 'notes': notes or None}
    print('\n' + colour(f'{state["section"].upper()} SECTION, {date}', 'heading', args.color))
    for line in plain_summary(fields, state, args.color):
        print(line)
    if tui.choose('Send it?', [('not yet', 'nothing is written'),
                               ('send it', 'the host opens the pull request; the XO merges')]) != 1:
        print('Nothing was sent.')
        return None
    return fields


def plain_summary(fields, state, mode):
    """The plan read back in words, because it was written in words."""
    lines = []
    if fields.get('target'):
        lines.append('  Box: ' + colour(fields['target'], 'accent', mode)
                     + '  ' + state['targets'][fields['target']]['summary'])
    else:
        lines.append('  ' + colour('No box', 'muted', mode) + '  drills only')
    for index, drill in enumerate(fields['drills'], 1):
        if drill['verify'] == 'manual':
            how = 'you sign it off'
        elif drill['verify'] == 'answer':
            how = ('accepts: ' + ', '.join(drill['answers'])
                   + ('' if drill.get('exact') else '   any capitalisation'))
        else:
            place = next((p for p in state['targets'][fields['target']].get('flag_places') or []
                          if p['key'] == drill.get('where')), {'dir': '/opt/drill/flags'})
            how = f"flag at {str(place['dir']).rstrip('/')}/drill{index}.txt"
        lines.append(f'  {index}. {drill["text"]}')
        lines.append('     ' + colour(how, 'muted', mode))
    if fields.get('focus'):
        lines.append('  Focus: ' + fields['focus'])
    if fields.get('notes'):
        lines.append('  Note:  ' + fields['notes'])
    return lines


def show_plans(state, mode):
    print(colour(f'{state["section"].upper()} SECTION PLANS', 'heading', mode))
    if state.get('requests'):
        for row in state['requests']:
            note = f"  {row['note']}" if row.get('note') else ''
            print(f"  box request #{row['id']}  {row['state']:<9} {str(row['summary'])[:52]}{note}")
        print()
    if not state['plans']:
        print('  Nothing written yet. Run c3t plan to write one.')
        return
    for row in state['plans']:
        where = row.get('pull_url') or ''
        mark = {'pending': 'waiting for the host to open the pull request',
                'submitted': f"pull request #{row.get('pull_number')} {where}",
                'failed': 'FAILED: ' + str(row.get('detail') or '')}[row['state']]
        print(f"  {row['practice_date']}  {row['state']:<10} {mark}")
    print('\n  Written is not merged. The XO merges it, and merge is the approval.')


# ---------------------------------------------------------------------------
# The platform, from the same menu as everything else.
#
# An admin had four interfaces: this CLI for the night, c3tctl for the platform, Gitea for
# pull requests, systemd for whether any of it ran. Nothing joined them, so the way you
# found out tonight's exercise was never staged was that it was 1750. Everything below is
# reachable from the one prompt, and it runs the same commands somebody would type, printed
# as it goes, so what they learn here transfers the moment they want to type it.
# ---------------------------------------------------------------------------

CTL = '/usr/local/sbin/c3tctl'
_ADMIN_HERE = None


def admin_here():
    """Whether this shell can drive the platform.

    Two conditions, and both matter. The host wrapper sets C3T_HOST_CLI, which a workspace
    never has; and the sudoers rule for c3t-admin has to actually work, which is the only
    honest test of whether this account is allowed. A menu that offers what it cannot run
    is worse than one that offers nothing.
    """
    global _ADMIN_HERE
    if _ADMIN_HERE is None:
        _ADMIN_HERE = bool(os.getenv('C3T_HOST_CLI') == '1' and subprocess.run(
            ['sudo', '-n', CTL, '--help'], capture_output=True).returncode == 0)
    return _ADMIN_HERE


def ctl(argv, mode='auto', capture=False):
    """Run one c3tctl command, showing the command line first."""
    command = ['sudo', '-n', CTL] + [str(part) for part in argv]
    if capture:
        return subprocess.run(command, capture_output=True, text=True)
    print('\n' + colour('$ sudo c3tctl ' + ' '.join(str(part) for part in argv), 'muted', mode))
    return subprocess.run(command)


def practice_date(prompt='Which date?', scope='upcoming', limit=12):
    """Pick a practice date rather than typing one, because a typo here is a silent no-op.

    The list is archived against today, and which half survives depends on what the caller
    is about to do. Staging a night, building its boards and publishing its deck are all
    acts on a night that has not happened; offering last month for those is thirty wrong
    answers in front of the handful of right ones. Marking, tearing down and reporting are
    acts on a night that has, so those get the list the other way up.

    `all` exists and nothing uses it by default, because a picker that can reach any date
    is a picker where the common case is buried - which is the state this replaced.
    """
    try:
        listing = request('exercises')
        rows = listing['exercises']
    except RuntimeError:
        listing, rows = {}, []
    import datetime as _dt
    today = str(listing.get('today') or _dt.date.today())
    dates, seen = [], set()
    for row in rows:
        when = str(row.get('date') or '')
        if row.get('origin') == 'section-plan' or when in seen or not when:
            continue
        if scope == 'upcoming' and when < today:
            continue
        if scope == 'recent' and when > today:
            continue
        seen.add(when)
        dates.append((when, str(row.get('lesson') or row['id'])))
    # Nearest first either way: the night somebody means is almost always the next one or
    # the last one, and it should be the first thing under the cursor, not the furthest.
    dates.sort(reverse=(scope == 'recent'))
    hidden = max(0, len(dates) - limit)
    dates = dates[:limit]
    if not dates:
        typed = tui.ask('  date, as 2026-09-21')
        return typed or None
    options = [('today', 'whatever is scheduled for today')] + dates
    if hidden:
        options.append((f'... {hidden} more not shown',
                        'type a date instead, as 2026-09-21'))
    pick = tui.choose(prompt, options)
    if pick is None:
        return None
    if hidden and pick == len(options) - 1:
        typed = tui.ask('  date, as 2026-09-21')
        return typed or None
    return 'today' if pick == 0 else dates[pick - 1][0]


def show_brief(args):
    """The one list, computed now rather than read from the timer's copy.

    Numbered, and it offers to clear. A brief is computed and never stored, so clearing one
    cannot mean deleting a row - it means acknowledging that exact item so it stops appearing
    until it changes. Offering it here matters more than the flag does: this is the screen
    somebody is actually looking at when they decide they have read something and are not
    going to act on it tonight.
    """
    result = ctl(['brief', '--json'], capture=True)
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        print(colour('Could not read the brief.', 'fail', args.color))
        print(result.stderr[:400])
        return
    items = payload.get('items') or []
    hidden = payload.get('hidden') or 0
    if not items:
        print(colour('\nNothing is waiting on you.', 'ok', args.color))
        if hidden:
            print(colour(f'{hidden} acknowledged item(s) are hidden.', 'muted', args.color))
            if tui.confirm('Bring them back?', default=False):
                ctl(['brief', '--restore'], args.color)
        return
    print()
    number = 0
    for level, heading in (('now', 'ACTION REQUIRED NOW'),
                           ('soon', 'BEFORE TONIGHT'), ('later', 'WHEN TIME ALLOWS')):
        group = [row for row in items if row['urgency'] == level]
        if not group:
            continue
        print(colour(heading, 'heading', args.color))
        for row in group:
            number += 1
            print(colour(f'{number:>3}. ', 'muted', args.color) + row['summary'])
            if row.get('detail'):
                print('      ' + colour(row['detail'], 'muted', args.color))
            if row.get('do'):
                print('      ' + colour(row['do'], 'accent', args.color))
        print()
    if hidden:
        print(colour(f'{hidden} acknowledged item(s) are hidden.', 'muted', args.color))
    if not screens_on(args):
        return
    print(colour('An item clears itself when the condition it reports is resolved. Clearing one '
                 'hides it\nfor a week; removing one hides it indefinitely. Either returns if '
                 'its content changes.', 'muted', args.color))
    choices = [('Leave it all as it is', ''),
               ('Clear one for a week', 'select it from the list. It returns in seven days'),
               ('Remove one for good', 'select it from the list. It does not return'),
               ('Clear everything shown', f'all {number} of them, for a week')]
    if hidden:
        choices.append(('Bring back what is hidden', f'{hidden} item(s)'))
    picked = tui.choose('The brief', choices)
    if picked in (None, 0):
        return
    if picked in (1, 2):
        # The item itself, not its number. Retyping a number you just read is a step that
        # exists only because the flag needed one, and picking the line you are looking at
        # is what the rest of this menu does everywhere else.
        ordered = [row for level in ('now', 'soon', 'later')
                   for row in items if row['urgency'] == level]
        title = ('Which one for a week?' if picked == 1
                 else 'Which one for good? It still returns if what it says changes.')
        which = tui.choose(title,
                           [(row['summary'][:64], row.get('detail', '')[:40]) for row in ordered])
        if which is None:
            return
        ctl(['brief', '--clear' if picked == 1 else '--remove', str(which + 1)], args.color)
    elif picked == 3:
        if tui.confirm(f'Clear all {number} for a week?', default=False):
            ctl(['brief', '--clear'], args.color)
    elif picked == 4:
        ctl(['brief', '--restore'], args.color)


def merge_something(args):
    """Every open pull request, across all three repositories, in one picker.

    This is the interface Gitea was for. Approving from here is not a way round the rule:
    it submits a real review under the account in /etc/c3t/gitea-approver-token and CI must
    still be green, exactly as in the web interface. What it removes is the tab hunting.
    """
    result = ctl(['brief', '--json'], capture=True)
    try:
        items = [row for row in json.loads(result.stdout).get('items', []) if row.get('kind') == 'merge']
    except ValueError:
        items = []
    if not items:
        print(colour('\nNo open pull requests.', 'ok', args.color))
        return
    pick = tui.choose('Which pull request?',
                      [(row['summary'][:58], row.get('detail', '')) for row in items],
                      hint='a number picks it, enter chooses, q cancels')
    if pick is None:
        return
    chosen = items[pick]
    if chosen.get('check') != 'success':
        print(colour(f"\nCI on this one is {chosen.get('check')}. Merging will be refused "
                     'until it passes.', 'warning', args.color))
    if not tui.confirm(f"Approve and merge {chosen['summary'][:44]}?", default=False):
        return
    ctl(['approve', chosen['repository'], chosen['number']], args.color)


SECTIONS = ('black', 'gold', 'grey', 'red')


def visitor_slots():
    """The five slots as the host reports them, or None when it could not say.

    `--json`, not the table. This asked for the table and ran json.loads on it, so the parse
    failed every single time and the except handler returned all five slots as free. That
    reads on screen as "No visitor slot is open" and quietly refuses to close the one that is -
    a guest account left open because the menu guessed instead of asking properly.

    None rather than a guess, for the same reason. A menu that cannot read the state has to
    say so: "all free" is the one wrong answer that loses a guest their access or keeps it.
    """
    result = ctl(['visitor', 'list', '--json'], capture=True)
    try:
        rows = json.loads(result.stdout)
    except (ValueError, AttributeError):
        return None
    return rows if isinstance(rows, list) else None


def open_a_visitor_slot(args):
    """The five slots are slots, not people. Fill one in for a named guest until a date."""
    rows = visitor_slots()
    if rows is None:
        print(colour('\n  The visitor slots could not be read from the host. '
                     'Try: sudo c3tctl visitor list', 'fail', args.color))
        return
    free = [row for row in rows if not row.get('active')]
    if not free:
        print(colour('\nAll five slots are in use. Close one first.', 'warning', args.color))
        for row in rows:
            print(f"  {row['uid']}  {row.get('full_name', '')}")
        return
    pick = tui.choose('Which slot?', [(row['uid'], 'free') for row in free])
    if pick is None:
        return
    slot = free[pick]['uid']
    name = tui.ask("  the guest's real name, for the record")
    if not name:
        return
    section = tui.choose('Which section do they sit with?',
                         [(key, 'sets the tier their task list is measured against')
                          for key in SECTIONS])
    if section is None:
        return
    # Three ways in, because a visitor is usually somebody standing next to you with a laptop
    # and not a git account. Generating is first because it is the common case: a guest from
    # another team has no key on this range and the fastest correct answer is to make one.
    route = tui.choose('How are you giving them a key?', [
        ('Generate one here', 'prints the private half for you to hand over'),
        ('Paste their public key', 'the ssh-ed25519 ... line they sent you'),
        ('A file on this host', 'the absolute path to their .pub'),
    ])
    if route is None:
        return
    key_argv = []
    if route == 0:
        key_argv = ['--generate']
    elif route == 1:
        pasted = tui.ask('  paste the public key line')
        if not pasted:
            return
        key_argv = ['--key-text', pasted]
    else:
        key = tui.ask('  absolute path to their public key file, on this host')
        if not key:
            return
        key_argv = ['--key', key]
    expires = tui.ask('  access ends at the start of which day, as 2026-10-15')
    # Strict ISO here and nowhere else on this CLI, because the roster validator parses it
    # with fromisoformat. A date it cannot read fails late, and a date already past makes a
    # slot that is silently disabled rather than an error.
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', expires or ''):
        print(colour('  That has to be an exact date, as 2026-10-15.', 'warning', args.color))
        return
    print(f"\n  {slot} for {name}, sitting with {SECTIONS[section]}, until {expires}.")
    print(colour('  On this host visitor changes go through a pull request, so nothing '
                 'changes until it is merged.', 'muted', args.color))
    if not tui.confirm(f'Open {slot}?', default=False):
        return
    ctl(['visitor', 'enable', slot, '--name', name, '--section', SECTIONS[section],
         '--expires', expires] + key_argv, args.color)


def close_a_visitor_slot(args):
    slots = visitor_slots()
    if slots is None:
        print(colour('\n  The visitor slots could not be read from the host. '
                     'Try: sudo c3tctl visitor list', 'fail', args.color))
        return
    rows = [row for row in slots if row.get('active')]
    if not rows:
        print(colour('\nNo visitor slot is open.', 'ok', args.color))
        return
    pick = tui.choose('Close which slot?',
                      [(row['uid'], ' '.join(filter(None, [row.get('full_name', ''),
                        'expires ' + row['expires'] if row.get('expires') else ''])))
                       for row in rows])
    if pick is None:
        return
    slot = rows[pick]['uid']
    if not tui.confirm(f'Close {slot}? Their home and any running instance go; history stays.',
                       default=False):
        return
    ctl(['visitor', 'disable', slot], args.color)


def demo_state():
    """What the host says about the demo account, or None when it could not say.

    Reads the machine-readable answer rather than grepping the sentence. The first version of
    this grepped for "is enabled", and rewording that sentence silently turned the menu item
    into an error message - which is the argument against parsing prose, made once, at the
    cost of a menu somebody needed at 1735.
    """
    result = ctl(['demo', 'status', '--json'], capture=True)
    try:
        return json.loads(result.stdout)
    except (ValueError, AttributeError):
        return None


def toggle_the_demo_account(args):
    """One item, because there is only ever one thing to do to it.

    Two menu entries - enable and disable - made the reader work out which one applied before
    they could press anything, and one of the two was always wrong. This reads the state
    first and offers the other one.
    """
    state = demo_state()
    if state is None:
        print(colour('\n  The host could not report the demo account state.', 'fail', args.color))
        print(colour('  sudo c3tctl demo status   says why', 'accent', args.color))
        return
    if state.get('enabled'):
        print('\n  The shared demo account is ' + colour('ON', 'ok', args.color) + '.')
        print(colour("  Anyone holding the key can log in. Nothing it does counts toward "
                     "anybody's record,", 'muted', args.color))
        who = state.get('by')
        when = (state.get('at') or '')[:10]
        print(colour('  and it sits in your brief until you turn it off.', 'muted', args.color))
        if who:
            print(colour(f'  Turned on by {who}{" on " + when if when else ""}.',
                         'muted', args.color))
        if tui.confirm('Turn it off?', default=False):
            ctl(['demo', 'disable'], args.color)
        return
    print('\n  The shared demo account is ' + colour('OFF', 'muted', args.color) + '.')
    print(colour('  For the cadet whose own key has not merged yet: they do tonight\'s work '
                 'instead of', 'muted', args.color))
    print(colour('  watching, and none of it counts toward anybody\'s record. It takes effect '
                 'at once.', 'muted', args.color))
    print(colour('  The key is keys/demo-key in c3t-roster, which every cadet can read, so '
                 'there is', 'muted', args.color))
    print(colour('  nothing for you to send. It is the same key every time.',
                 'muted', args.color))
    if tui.confirm('Turn it on?', default=False):
        ctl(['demo', 'enable'], args.color)


def answer_a_box_request(args):
    result = ctl(['brief', '--json'], capture=True)
    try:
        items = [row for row in json.loads(result.stdout).get('items', []) if row.get('kind') == 'box']
    except ValueError:
        items = []
    if not items:
        print(colour('\nNo box requests are open.', 'ok', args.color))
        return
    pick = tui.choose('Which request?', [(row['summary'][:58], row.get('detail', '')) for row in items])
    if pick is None:
        return
    number = str(items[pick]['summary']).split()[0].lstrip('#')
    state = tui.choose('What is happening to it?',
                       [('building', 'you are making it; stays in the banner'),
                        ('done', 'it is in the catalogue now'),
                        ('declined', 'not this season')])
    if state is None:
        return
    note = tui.ask('  a note the Section Leader will read')
    ctl(['targets', ('building', 'done', 'declined')[state], number] +
        (['--note', note] if note else []), args.color)


def set_a_thm_percentage(args):
    uid = tui.ask('  which cadet, as a.cadet')
    if not uid:
        return
    percent = tui.ask('  percent complete, 0 to 100')
    if not percent:
        return
    path = tui.choose('Which path?', [(key, '') for key in ('CPTC', 'WEBEX', 'FORENSICS', 'NCL')])
    if path is None:
        return
    ctl(['thm', 'set', uid, percent, '--path',
         ('CPTC', 'WEBEX', 'FORENSICS', 'NCL')[path]], args.color)


def what_is_on_the_range(args):
    """Is tonight ready, and if not, what is missing.

    Offers tonight without asking, because that is the question nine times in ten, and only
    then lets somebody look at another night. A picker in front of the common case is a
    picker somebody stops opening.
    """
    pick = tui.choose('Which night?', [
        ('tonight', 'what is staged and what is running right now'),
        ('tomorrow', 'before it matters'),
        ('another night', 'pick a date')])
    if pick is None:
        return
    if pick == 2:
        date = practice_date('Which night?')
        if not date:
            return
    else:
        date = ('today', 'tomorrow')[pick]
    ctl(['range', '--date', date], args.color)


def stage_an_exercise(args):
    date = practice_date('Stage which night?')
    if date:
        ctl(['deploy', '--date', date], args.color)


def build_the_boards(args):
    date = practice_date('Build the boards for which night?')
    if date:
        ctl(['sections', '--date', date], args.color)


def read_the_answer_key(args):
    """Tonight's answers, for whoever is doing the marking.

    Beside the sign-off items rather than under reports, because that is when it is wanted:
    it is 1750, a cadet has handed something in, and the question is whether it is right.
    """
    date = practice_date('The answer key for which night?', scope='recent')
    if date:
        ctl(['key', '--date', date], args.color)


def publish_the_deck(args):
    """Build the night's slides from the merged plans and put them on the web.

    Offered beside `Build the Drill Boards`, because they are the same act: one merged plan
    becomes the board the range grades and the deck that goes on the projector, and doing one
    without the other is how a section ends up attacking tonight's box off last week's slides.
    """
    date = practice_date('Publish the deck for which night?')
    if date:
        ctl(['deck', '--date', date], args.color)


def tear_down_a_date(args):
    date = practice_date('Tear down which night?', scope='recent')
    if not date:
        return
    if tui.confirm(f'Destroy every running target for {date}? Records are untouched.',
                   default=False):
        ctl(['teardown', '--date', date], args.color)


def one_nights_report(args):
    date = practice_date('Report on which night?', scope='recent')
    if date:
        ctl(['report', '--date', date], args.color)


def export_a_semester(args):
    semester = tui.ask('  which semester, as 2026-fall')
    if semester:
        ctl(['export', '--semester', semester], args.color)


def rebuild_every_workspace(args):
    if tui.confirm('Rebuild every cadet container from the image? Their homes are untouched.',
                   default=False):
        ctl(['reap', '--recycle-workspaces'], args.color)


def reset_the_demo_account(args):
    if tui.confirm('Wipe the shared demo account? Everything in it goes.', default=False):
        ctl(['reap', '--wipe-demo'], args.color)


def reschedule_with_a_look_first(args, argv, question):
    """Show what a calendar change would do, then ask, then do it.

    The dry run is the same command with one flag, so what is shown is what will happen and
    a refusal - somebody has a record on that night, the date is taken - is read before
    anything is asked.
    """
    reason = tui.ask('  why, in a line - kept in the record (Return to skip)')
    if reason:
        argv = argv + ['--reason', reason]
    looked = ctl(argv + ['--dry-run'], args.color)
    if looked.returncode:
        return
    if tui.confirm(question, default=False):
        ctl(argv, args.color)


def move_a_practice(args):
    """One night to another date, with its lab and its number.

    The first thing asked is which night, from the list, because a typed date that is not a
    practice is the commonest way for this to do nothing. The second is typed, because the
    date it is going to is by definition not on the list yet.
    """
    date = practice_date('Move which night?')
    if not date:
        return
    target = tui.ask('  to which date, as 08JAN or 2027-01-08')
    if target:
        reschedule_with_a_look_first(args, ['reschedule', 'move', date, target], 'Move it?')


def swap_two_practices(args):
    first = practice_date('Swap which night?')
    if not first:
        return
    second = practice_date('With which night?')
    if second and second != first:
        reschedule_with_a_look_first(args, ['reschedule', 'swap', first, second], 'Swap them?')


def name_who_leads(args):
    date = practice_date('Who leads which night?')
    if not date:
        return
    name = tui.ask('  the name to print, or none to clear it')
    if name:
        ctl(['reschedule', 'lead', date, name], args.color)


def cancel_a_practice(args):
    date = practice_date('Cancel which night?')
    if date:
        reschedule_with_a_look_first(args, ['reschedule', 'cancel', date],
                                     'Take it off the calendar?')


def admin_tree():
    """What an administrator can do, grouped the way a night actually goes."""
    return [
        ('What is waiting on you', 'Gitea, the platform and systemd in one list', show_brief),
        ('Merge a pull request', 'all three repositories, with the CI state', merge_something),
        ("Tonight's range", 'what is up, stage it, build the boards, check it', [
            # First, because it is the question the other seven items are answers to, and
            # until now it took four commands to ask.
            ('What is on the range', 'the PE, the boards, the deck, and what is running',
             what_is_on_the_range),
            ('Stage an exercise for a night', 'approval does not stage it; this does', stage_an_exercise),
            ('Build the Drill Boards', 'required for a plan merged after 1545', build_the_boards),
            ('Publish the deck', "the same plans, on the projector and at /decks/", publish_the_deck),
            ('Show published decks', 'what is on the web now', ctl_leaf(['deck', 'list'])),
            ('Read the answer key', "every drill's accepted answers, and the written key",
             read_the_answer_key),
            ('Check the range', 'full checks including the live isolation probes',
             ctl_leaf(['doctor', '--network'])),
            ('Tear down a night', "destroys that night's running targets", tear_down_a_date),
        ]),
        ('The calendar', 'move a practice, swap two, name who leads', [
            ('Show the calendar', 'from today, and everything that has been moved',
             ctl_leaf(['reschedule'])),
            ('Move a practice', 'to another date; it shows what would happen first',
             move_a_practice),
            ('Swap two practices', 'each takes the other date', swap_two_practices),
            ('Name who leads a night', 'the name on the login card and the roster',
             name_who_leads),
            ('Cancel a practice', 'take it off the calendar; it can be put back',
             cancel_a_practice),
        ]),
        ('People', 'the roster, visitors and the demo account', [
            ('Show the roster', 'every section, and who can actually log in',
             ctl_leaf(['roster', 'show'])),
            ('Sync the roster now', 'rather than waiting for the five-minute timer',
             ctl_leaf(['roster', 'sync'])),
            ('Show the visitor slots', 'all five, and who holds them', ctl_leaf(['visitor', 'list'])),
            ('Open a visitor slot', 'for a named guest until a date', open_a_visitor_slot),
            ('Close a visitor slot', 'removes the home and instance. Records are kept', close_a_visitor_slot),
            ('The shared demo account', 'for a cadet whose own key has not merged yet', [
                ('Turn it on or off', 'takes effect at once; it reads the state first',
                 toggle_the_demo_account),
                ('Is it on?', 'state, who enabled it, and when', ctl_leaf(['demo', 'status'])),
                ('Wipe it now', 'clears its home directory, as the 0005 timer does', reset_the_demo_account),
            ]),
        ]),
        ('Plans and boxes', 'what Section Leaders have sent you', [
            ('Carry written plans to Gitea', 'opens or updates their pull requests', ctl_leaf(['plans'])),
            ('Show box requests', 'targets Section Leaders have asked for', ctl_leaf(['targets', 'list'])),
            ('Answer a box request', 'building, done or declined, with a note',
             answer_a_box_request),
        ]),
        ('Records', 'reports, exports and the watch', [
            ("This week's report", 'the AAR text', ctl_leaf(['report', '--week'])),
            ("One night's report", '', one_nights_report),
            ('Export a semester', 'everything, as JSON', export_a_semester),
            ('AI watch', 'what the range looked up', ctl_leaf(['aiwatch', '--days', '7'])),
            ('Set a THM percentage', 'for one cadet on one path', set_a_thm_percentage),
        ]),
        ('The machine', 'timers, backups, disk', [
            ('Capacity now', 'disk, running instances, runner', ctl_leaf(['monitor'])),
            ('Health check', 'every check except the live network probes', ctl_leaf(['doctor'])),
            ('Back up now', 'database, Gitea and the identity files', ctl_leaf(['backup'])),
            ('Reap expired instances', 'as the ten-minute timer does', ctl_leaf(['reap'])),
            ('Rebuild every workspace', 'from the current image', rebuild_every_workspace),
            ('Reload the schedule', 'load the calendar into the database again', ctl_leaf(['schedule', 'sync'])),
        ]),
    ]


def show_manual(manual, args):
    """Render the role manual in a terminal, from the same prose the Word document uses.

    The markup is deliberately thin - headings, bullets, numbers, tables, code, callouts - so
    this renderer is thin too. What it mostly does is get out of the way: a manual read at
    1750 wants the same shape on paper and on screen, so a reader who has seen one recognises
    the other.
    """
    mode = args.color
    width = min(88, max(60, tui.width()))
    print()
    print('  ' + colour(manual['title'].upper(), 'heading', mode))
    print('  ' + colour(manual['subtitle'], 'muted', mode))
    if manual.get('role') != manual.get('yours'):
        print('  ' + colour(f"This is the {manual['role']} manual. Yours is "
                            f"{manual['yours']}: c3t howto {manual['yours']}", 'accent', mode))
    print()
    rows, in_code, blank = [], False, False
    for line in unwrap_manual(manual['body'].splitlines()):
        stripped = line.strip()
        if stripped.startswith('```'):
            if rows:
                print_table(rows, mode)
                rows, blank = [], True
            in_code = not in_code
            if in_code and blank:
                print()                                 # the blank line the source had above it
                blank = False
            continue
        if in_code:
            print('      ' + colour(line, 'accent', mode))
            continue
        if is_table_row(stripped):
            rows.append(table_cells(stripped))
            continue
        if rows:
            print_table(rows, mode)
            rows, blank = [], True                      # one blank line after it, not two
        if not stripped:
            blank = True
            continue
        if blank:
            print()
            blank = False
        if stripped.startswith('## '):
            print('  ' + colour(stripped[3:], 'heading', mode))
            print('  ' + colour('-' * min(len(stripped) - 3, width - 2), 'muted', mode))
        elif stripped.startswith('### '):
            print('  ' + colour(stripped[4:], 'heading', mode))
        elif stripped.startswith('> '):
            for piece in wrap_plain(plain(stripped[2:]), width - 6):
                print('    ' + colour('| ' + piece, 'accent', mode))
        elif stripped.startswith('- '):
            body = wrap_plain(plain(stripped[2:]), width - 6)
            print('    - ' + body[0])
            for piece in body[1:]:
                print('      ' + piece)
        else:
            for piece in wrap_plain(plain(stripped), width - 4):
                print('  ' + piece)
    if rows:
        print_table(rows, mode)
    print()
    print('  ' + colour(manual.get('footer') or ('The same text as the Word manual. Others: '
                                                 + ', '.join(manual.get('available', []))), 'muted', mode))
    print()


def show_lab(lab, args):
    """Tonight's lab, as the page a cadet reads before they start.

    The same renderer as the handbook, because the guide is written in the same thin markup
    and a cadet who has read one knows how to read the other. In front of the guide goes the
    part that is the same shape for every lab: what the night is, and the four commands that
    work it.
    """
    prefix = f"c3t --exercise {args.exercise} " if args.exercise else 'c3t '
    rows = [('Open it', f'`{prefix}start`')]
    if lab.get('files'):
        rows.append(('The evidence', f"`{lab['files']}` once you have started"))
    if lab.get('target'):
        rows.append(('Your box', f'`{prefix}start` prints its address. It is yours alone'))
    rows += [('The tasks', f"`{prefix}tasks`: {lab.get('tasks', 0)} of them, and the first "
                           f"{lab.get('core', 0)} are the core everybody finishes"),
             ('Hand one in', f'`{prefix}submit 3 <answer>`, as you finish it and not at the end'),
             ('Stuck', f'`{prefix}hint 3` is the hint for task 3')]
    front = ['## Tonight', '', ' '.join(str(lab.get('scenario') or '').split()), '',
             '| To | Type |', '|---|---|'] + [f'| {name} | {what} |' for name, what in rows]
    if lab.get('objectives'):
        front += ['', '## After tonight you can', ''] + [f'- {line}' for line in lab['objectives']]
    show_manual({'title': lab['title'], 'subtitle': f"{lab.get('lesson', '')}  {lab.get('date', '')}".strip(),
                 'role': 'lab', 'yours': 'lab', 'body': '\n'.join(front) + '\n\n' + lab['body'],
                 'footer': f'Read it again any time: {prefix}lab     In a browser: c3t web, then Lab guide'},
                args)


def is_table_row(stripped):
    """A table row is fenced by bars at both ends. `| head -5` wrapped to a line's start is not one."""
    return len(stripped) > 1 and stripped.startswith('|') and stripped.endswith('|')


def table_cells(row):
    """Split a table row on its bars, but not on a bar inside `code`."""
    parts, current, in_code = [], '', False
    for char in row.strip().strip('|'):
        if char == '`':
            in_code = not in_code
        if char == '|' and not in_code:
            parts.append(current.strip())
            current = ''
        else:
            current += char
    parts.append(current.strip())
    return parts


def unwrap_manual(lines):
    """Join a paragraph that was hard-wrapped in the source back into one line.

    The prose is wrapped at about 95 columns so a diff reads a sentence at a time. The
    terminal does its own wrapping at whatever width it has, so a source line break inside a
    paragraph must not become a line break here - otherwise every paragraph comes out ragged,
    with three words on one line and twelve on the next.

    What begins a block is what the browser's renderer says begins one (handbook.blocks): a
    fence, a heading, a table row, a callout, and a list marker that follows a blank line or
    another item. A wrapped line of a paragraph may begin with "200. ", "- " or an option like
    -Y and stays part of the paragraph.
    """
    joined, current, kind, fenced = [], None, None, False

    def flush():
        nonlocal current, kind
        if current is not None:
            joined.append(current)
        current = kind = None

    for line in lines:
        stripped = line.strip()
        # A fenced block is the one place where a line break is the content. Without this the
        # rule below read every line of a command example as a paragraph continuation and
        # joined them, so `c3t howto` printed a four-command block as one 200-character line -
        # which is the single thing in a manual a person is most likely to copy and paste.
        if stripped.startswith('```'):
            flush()
            fenced = not fenced
            joined.append(line)
        elif fenced:
            joined.append(line)
        elif not stripped or re.match(r'^#{1,3} ', stripped) or is_table_row(stripped):
            flush()
            joined.append(line)
        elif stripped == '>' or stripped.startswith('> '):
            if kind == 'note':
                current = (current + ' ' + stripped[1:].strip()).rstrip()
            else:
                flush()
                current, kind = ('> ' + stripped[1:].strip()), 'note'
        elif (stripped.startswith('- ') or re.match(r'^\d+\. ', stripped)) and kind != 'text':
            flush()
            current, kind = stripped, 'item'
        elif current is None or kind == 'note':
            flush()
            current, kind = stripped, 'text'
        else:
            current += ' ' + stripped                  # a wrapped line of the paragraph or item
    flush()
    return joined


def plain(text):
    """Strip the markup the terminal has no use for, keeping the words.

    The bold marks go and so do the code marks, but not what is between code marks: `2**3`
    is two cubed, and printing it as 23 is a different lesson.
    """
    return ''.join(piece if index % 2 else piece.replace('**', '')
                   for index, piece in enumerate(text.split('`')))


def wrap_plain(text, width):
    import textwrap
    # Not at a hyphen: a file name or an option broken across two lines is no longer the
    # thing to type.
    return textwrap.wrap(text, width, break_on_hyphens=False) or ['']


def print_table(rows, mode):
    """A table at the terminal's width, with a cell that does not fit wrapped inside its column.

    It used to be cut, with a + where the rest had been. That was written for the fall's
    manuals, whose cells are three words. A lab guide's table is where the explanation is -
    "what this option is and why you need it" - and the cut took the second half of it.
    """
    import textwrap
    rows = [row for row in rows if not set(''.join(row).strip()) <= set('-: ')]
    if not rows:
        return
    columns = max(len(row) for row in rows)
    rows = [[plain(cell) for cell in row] + [''] * (columns - len(row)) for row in rows]
    widths = [max(len(row[i]) for row in rows) for i in range(columns)]
    room = min(88, max(60, tui.width())) - 4 - 3 * (columns - 1)
    while sum(widths) > room and max(widths) > 12:
        widths[widths.index(max(widths))] -= 1
    # A word longer than its column - a path, a command - is kept whole on its own line by
    # textwrap unless told otherwise, and a line wider than the column pushes every column
    # after it out of place. Breaking it is the lesser harm, and the first column, where the
    # commands usually are, is the last one the loop above narrows.
    laid = [[textwrap.wrap(cell, size, break_long_words=True, break_on_hyphens=False) or ['']
             for cell, size in zip(row, widths)] for row in rows]
    wrapped = any(len(cell) > 1 for row in laid[1:] for cell in row)
    print()
    for index, row in enumerate(laid):
        for depth in range(max(len(cell) for cell in row)):
            line = '  ' + '   '.join((cell[depth] if depth < len(cell) else '').ljust(size)
                                     for cell, size in zip(row, widths)).rstrip()
            print(colour(line, 'heading', mode) if index == 0 else line)
        if wrapped and 0 < index < len(laid) - 1:
            print()                                     # air between rows once any of them is tall


def screens_on(args):
    """Whether this invocation gets a screen rather than a print.

    Three ways to say no, and all of them are somebody telling us they are not a person at a
    keyboard: --json, --plain, and not being a terminal at all. Everything the CLI could do
    before it could draw, it can still do without drawing.
    """
    return not args.json and not args.plain and tui.usable()


def take_attendance(draft, body, args):
    """The roster screen, then the confirm, then the roster as it now stands."""
    span = f"{tui.clock(draft.get('window_start'))} to {tui.clock(draft.get('window_end'))}"
    decided = tui.attendance(draft['roster'], 'ATTENDANCE  ' + str(draft['practice']), span)
    if decided is None:
        print('Cancelled. Nothing was recorded.')
        return None
    outcome = request('roster/confirm', {**body, 'section': args.section, 'statuses': decided})
    print(colour(f"Confirmed {outcome['count']} of {len(draft['roster'])}.", 'ok', args.color))
    return request('roster', query={'exercise_id': args.exercise, 'section': args.section})


def sign_off(args, body, query):
    """Pick a cadet, pick a task, accept or reject, say what you saw.

    Backing out at any step leaves the cadet's record on screen and writes nothing, so this
    is also the way to just read somebody's work.
    """
    uid = args.uid
    if not uid:
        people = request('progress', query=query)['cadets']
        if not people:
            print('Nobody is in scope on this instrument.')
            return None
        pick = tui.choose('Sign off whose work?',
                          [(c['uid'], f"{c['required_complete']}/{c['required_total']} tier"
                            + ('  minimum met' if c['tier_minimum'] else '')) for c in people])
        if pick is None:
            return None
        uid = people[pick]['uid']
    record = request('review', query={**query, 'uid': uid})
    tasks = record['progress']['tasks']
    if not tasks:
        return record
    pick = tui.choose(f'{uid} - which task?',
                      [(f"{t['task_id']:>2} {t['tier'].upper():6} {t['text'][:62]}",
                        f"{t['verify']} / {t['status'].replace('_', ' ')}") for t in tasks],
                      hint='up/down to move, enter to choose, q to just read the record')
    if pick is None:
        return record
    task = tasks[pick]
    worth = task.get('points', 0)
    decision = tui.choose(f"Task {task['task_id']}: {task['text'][:60]}",
                          [('accept', f'full marks, {worth}'),
                           ('reject', 'no marks'),
                           ('part marks', f'some of the {worth}')])
    if decision is None:
        return record
    score = None
    if decision == 2:
        # Asked before the rationale, because the number is the thing they came here to
        # change and the sentence is easier to write once it is settled.
        typed = tui.ask(f'  how many of the {worth}?')
        if typed is None or not typed.strip().isdigit() or not 0 <= int(typed) <= worth:
            print(f'A score is a whole number from 0 to {worth}. Nothing was recorded.')
            return record
        score = int(typed)
    reason = tui.ask('  what you saw (required, and the reassessment reads it)')
    if not reason:
        print('A manual decision needs a written rationale. Nothing was recorded.')
        return record
    return request('review', {**body, 'uid': uid, 'task_id': task['task_id'],
                              'accepted': decision != 1, 'evidence': reason,
                              **({'score': score} if score is not None else {})})


def htb_sign_off(args, body):
    """The same shape for a Hack The Box claim: pick, read it, decide, say why."""
    uid = args.value
    if not uid:
        rows = request('async', query={'window_id': args.window})['cadets']
        waiting = [c for c in rows if (c.get('htb') or {}).get('state') == 'complete'
                   and not (c.get('htb') or {}).get('confirmed_by')]
        if not waiting:
            print('No complete claim is waiting on you.')
            return None
        pick = tui.choose('Which claim?', [(c['uid'], (c.get('assignment') or {}).get('machine', 'unassigned'))
                                           for c in waiting])
        if pick is None:
            return None
        uid = waiting[pick]['uid']
    claim = request('htb', query={'uid': uid, 'window_id': args.window})
    display(claim, args.color)
    decision = tui.choose(f'{uid}: the claim above', ['reject', 'confirm'], start=1)
    if decision is None:
        return claim
    reason = tui.ask('  reason' + (' (required)' if decision == 0 else ' (optional)'))
    if decision == 0 and not reason:
        print('A rejection needs a reason. Nothing was recorded.')
        return claim
    return request('htb/review', {**body, 'uid': uid, 'accepted': decision == 1, 'reason': reason})


def show_boards(args):
    """Every section's Drill Board tonight.

    A function rather than a branch so the caller can own its failures: it runs above
    main's try, and an unreachable API was reaching a cadet as a traceback.
    """
    print(colour('  c3t exercises   (filtered to tonight\'s section boards)', 'muted', args.color))
    import datetime as _dt
    listing = request('exercises')
    rows = listing['exercises']
    today = str(listing.get('today') or _dt.date.today())
    boards = [r for r in rows if r.get('origin') == 'section-plan' and str(r['date']) == today]
    if not boards:
        print('\n  No Drill Boards tonight. The 1715 block runs off the projector.\n')
        return 0
    print()
    print(colour(f"  {'SECTION':<10}{'BOARD':<34}STATE", 'heading', args.color))
    for row in sorted(boards, key=lambda r: r['id']):
        section = (row.get('section') or '').capitalize()
        print(f"  {section:<10}{row['id']:<34}{'ready' if row.get('deployed') else 'not staged'}")
    print('\n  Yours:  c3t drills          Another section:  c3t --exercise ID tasks\n')
    return 0


def build_argv(action, args):
    """Turn a menu choice into the argv somebody could have typed themselves.

    Deliberately literal: the menu runs the same command line a cadet would, so what they
    learn from using it transfers the moment they want to type it.
    """
    prefix = ['--exercise', args.exercise] if args.exercise else []
    if isinstance(action, list):
        return prefix + action
    if action == 'submit':
        task, flag = tui.ask('  task number'), tui.ask('  flag')
        return prefix + ['submit', task, flag] if task and flag else None
    if action == 'check':
        task = tui.ask('  task number')
        return prefix + ['check', task] if task else None
    if action == 'upload':
        task, path = tui.ask('  task number'), tui.ask('  file')
        return prefix + ['upload', task, path] if task and path else None
    if action == 'thm':
        percent = tui.ask('  percent complete')
        return prefix + ['thm', percent] if percent else None
    if action == 'reset':
        return prefix + ['reset'] if tui.confirm('Rebuild the container? Your home directory survives.') else None
    return None


# ---------------------------------------------------------------------------
# One prompt for everything, grouped so a single keystroke always settles.
#
# Menus are kept to nine entries or fewer on purpose. A number acts the moment no longer
# number could be valid, so on a list of seventeen the digit 1 has to wait for a second
# key - and 1 is where the most-used thing sits. Grouping is what makes the shortcut real.
# ---------------------------------------------------------------------------

def cli_leaf(action):
    """A leaf that runs this same CLI, exactly as somebody would have typed it."""
    return ('cli', action)


def ctl_leaf(argv):
    """A leaf that runs c3tctl on the host."""
    return ('ctl', argv)


def cadet_tree(state=None):
    # No branch is longer than nine. A digit acts at once only when no longer number could
    # be meant, so a tenth entry makes 1 - Start tonight's exercise - wait for Return.
    #
    # On a lab night the guide takes the place the slides have on a deck night: same
    # position, same key, and the branch stays at nine.
    practice = (state or {}).get('practice') or {}
    reading = (('The lab guide', "tonight's lab: what it is and how to work it", cli_leaf(['lab']))
               if practice.get('lab') or practice.get('kind') == 'lab' else
               ('The slides', 'tonight\'s deck and the ones coming, to open on your laptop',
                cli_leaf(['decks'])))
    return [
        ('My exercise', 'tonight, and the deliverable', [
            ("Start tonight's exercise", 'brings up your target', cli_leaf(['start'])),
            ('Task list', 'and where you are on it', cli_leaf(['tasks'])),
            ("Tonight's Drill Board", "your section's drills, and how to hand each one in",
             cli_leaf(['drills'])),
            reading,
            ('Hand in a flag or an answer', '', cli_leaf('submit')),
            ('Verify a task', 'runs the automated checker', cli_leaf('check')),
            ('Upload an artifact', '', cli_leaf('upload')),
            ('Write the deliverable', 'opens your editor', cli_leaf(['notes'])),
            ('Buy your target more time', '', cli_leaf(['extend'])),
        ]),
        ('Hack The Box and TryHackMe', 'the fortnight between practices', [
            ('Where you are', 'your box, your claim, days left', cli_leaf(['htb'])),
            ('Claim the user flag', '', cli_leaf(['htb', 'user'])),
            ('Claim root and write it up', 'opens your editor for the writeup',
             cli_leaf(['htb', 'root', '--notes'])),
            ('Hand in a screenshot', 'opens on your laptop, not this box',
             cli_leaf(['evidence'])),
            ('Report a THM percentage', '', cli_leaf('thm')),
            ('Everything asynchronous', '', cli_leaf(['async'])),
        ]),
        ('My record', 'status, history and the dashboard', [
            ('Status', 'tonight at a glance', cli_leaf(['status'])),
            ('History', 'every submission and every night', cli_leaf(['history'])),
            ('Dashboard link', 'single use, good for five minutes', cli_leaf(['web'])),
            ('Desktop in a browser', 'Firefox, Burp, Wireshark and Ghidra on your own Kali', cli_leaf(['desktop'])),
            ('Shell in a browser', "your shell, with tonight's tasks underneath", cli_leaf(['console'])),
            ('Hand in a screenshot', 'a link to open on your laptop', cli_leaf(['evidence'])),
            ('Read your manual', 'the handbook for your role, in this terminal',
             cli_leaf(['howto'])),
            ('Every exercise', 'and the number that names it', cli_leaf(['exercises'])),
            ("Every section's board", 'what the other sections are working tonight',
             cli_leaf(['boards'])),
        ]),
        ('Rebuild my workspace', 'any night; your home directory survives', cli_leaf('reset')),
        ('Help', 'the commands behind all of this', cli_leaf(['help'])),
    ]


def staff_tree():
    return [
        ('My section tonight', 'attendance and sign-offs', [
            ('Take attendance', 'the screen; s saves', cli_leaf(['roster'])),
            ('Section progress', 'task by task', cli_leaf(['progress'])),
            ('Sign off a drill or a task', 'pick a cadet, pick a task', cli_leaf(['review'])),
            ('Review a Hack The Box claim', '', cli_leaf(['htb', 'review'])),
            ("This week's report", 'the AAR text', cli_leaf(['report', '--week'])),
        ]),
        ('Next week', "write your section's drills", [
            ('Write a plan', 'three drills, answered one question at a time',
             cli_leaf(['plan'])),
            ('Where my plans got to', 'and any box I asked for', cli_leaf(['plan', '--show'])),
        ]),
    ]


def run_tree(args, nodes, title):
    """Walk a menu. A branch opens; a leaf runs, and says what it ran."""
    while True:
        pick = tui.choose(title, [(label, detail) for label, detail, _ in nodes],
                          hint='a number picks it, arrows or j/k move, q goes back')
        if pick is None:
            return
        label, _, action = nodes[pick]
        if isinstance(action, list):
            run_tree(args, action, label)
            continue
        print()
        try:
            if callable(action):
                action(args)
            elif action[0] == 'ctl':
                ctl(action[1], args.color)
            else:
                argv = build_argv(action[1], args)
                if argv is not None:
                    # Shown for the same reason ctl() shows its own: a menu that runs something
                    # invisible teaches nobody the command, and the command is what a cadet needs
                    # at 1750 when the menu is two screens away and they are in a hurry.
                    print(colour('$ c3t ' + ' '.join(str(part) for part in argv),
                                 'muted', args.color))
                    main(argv)
        except SystemExit:
            pass
        except (OSError, RuntimeError, ValueError) as exc:
            print(colour('[FAIL] ' + str(exc), 'fail', args.color))
        except KeyboardInterrupt:
            print('\nStopped.')
        print()


def run_menu(state, args):
    """The printed menu, and then the same list you can drive with the arrow keys.

    An administrator sitting on the host gets the platform in here too, so there is one
    prompt rather than one for the night, one for the platform and a browser for Gitea.
    """
    roles = set(state['account']['roles'])
    nodes = list(cadet_tree(state))
    if roles & {'section_leader', 'xo', 'cic', 'platform_owner'}:
        nodes = staff_tree() + nodes
    if admin_here():
        nodes = [('The platform', 'everything under the night, from one place',
                  admin_tree())] + nodes
    run_tree(args, nodes, 'What next?')
    return 0


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    command = args.command
    # A preference written once in ~/.config/c3t/profile behaves exactly like the flag, and
    # the flag still wins: somebody who typed --color never gets told their file disagreed.
    chosen = preferences.read()
    if args.color == 'auto' and chosen['colour'] != 'auto':
        args.color = chosen['colour']
    if chosen['screens'] == 'off':
        args.plain = True
    tui.PLAIN = not supports_colour(args.color)
    if command == 'drills':
        # Exactly `c3t --exercise board tasks`, and it says so, because the shorthand should
        # teach the long form rather than replace it.
        print(colour('  c3t --exercise board tasks', 'muted', args.color))
        args.exercise, command, args.command = 'board', 'tasks', 'tasks'
    elif command == 'boards':
        # Its own handler: this branch sits above main's try, so without one an unreachable
        # API answers a cadet with a Python traceback instead of the [FAIL] line every other
        # read command gives them. `welcome` was moved out here too and owns its failures;
        # this was moved out and did not.
        try:
            return show_boards(args)
        except (OSError, RuntimeError, ValueError) as exc:
            print(colour('[FAIL] ' + str(exc), 'fail', args.color), file=sys.stderr)
            return 1
    if command=='help':
        if args.topic=='sl':
            print("""Most of these open a screen you drive with the arrow keys. You never have to
learn the flags, and they are all still there when you want them.

  c3t roster        take attendance. p x a set present, excused, absent; left/right
                    or h l step through all four, and from present one press of l
                    is late. e writes a note; s saves and confirms. Rows you did
                    not touch are filled in from login evidence and can still change.
  c3t review        pick a cadet, pick a task, accept or reject, say what you saw.
  c3t htb review    the same, for a Hack The Box claim.
  c3t progress      your section, task by task. You never pass --section: your own
                    is what you get. The flag is there for the XO and the CIC.
  c3t report --week the week, for your AAR.

The same things, typed, for a script or a hurry:

  c3t roster confirm --present a.cadet --late s.smith --excused z.ning "ACFT retest"
  c3t --exercise board review a.cadet --task 2 --accept --reason "explained the flags"
  c3t --exercise board review a.cadet --task 3 --accept --score 6 --reason "found it, could not explain it"
  c3t htb review a.cadet --confirm | --reject --reason TEXT
  c3t thm set a.cadet 55 --path NCL

--exercise goes BEFORE the command, and takes a short name:

  c3t --exercise board roster        your own section's Drill Board, today
  c3t --exercise board review        sign off a drill on it
  c3t --exercise 7 tasks             practice number 7; `c3t exercises` lists them

The full id still works everywhere. Drills you sign off yourself; a board whose plan
names a target is also something your cadets can `c3t start`.
--plain anywhere prints and exits instead of drawing a screen.""")
        elif args.topic:
            p.parse_args([args.topic,'--help'])
        else:
            command_map(p, args.color)
        return 0
    if command == 'welcome':
        # Outside the try below on purpose: welcome() owns every one of its own failures,
        # because this runs on the login path and must not print a traceback at a cadet.
        return welcome(args)
    body = {'exercise_id':args.exercise}
    query = {'exercise_id':args.exercise}
    try:
        if not command:
            state = request('status',query=query)
            screens = screens_on(args)
            menu(state,args.color,screens)
            return run_menu(state,args) if screens else 0
        if command in ('status','tasks','history','async','exercises','progress','report','decks'):
            for key in ('section','date','week'):
                if hasattr(args,key):
                    query[key] = str(getattr(args,key)).lower() if key=='week' else getattr(args,key)
            result = request(command,query=query)
            if command in ('exercises','decks'):
                result = archive_past(result, command, keep_all=getattr(args, 'all', False))
        elif command in ('start','reset','extend','web'):
            result = request(command,body)
        elif command in ('console','desktop'):
            # The same sign-in link `c3t web` gives, landing somewhere else. One link, one
            # use: whichever page it opens, the other two are a click away in its top bar.
            result = request('web',body)
            result = {'url': result.get('url','') + '?next=' + command,
                      'message': 'Open within 5 minutes, single use; the browser session lasts 12 hours.\n'
                                 + ('Your desktop takes about ten seconds to appear the first time.'
                                    if command=='desktop' else
                                    'Shell, Desktop and My record are tabs across the top of that page.')}
        elif command=='howto':
            result = request('howto', query={'which': args.role})
            if args.json:
                pass
            else:
                show_manual(result, args)
                return 0
        elif command=='lab':
            result = request('lab', query=query)
            if not args.json:
                show_lab(result, args)
                return 0
        elif command=='profile':
            target = preferences.create()
            if args.edit:
                subprocess.run(preferences.editor()+[str(target)],check=False)
            result = {'file':str(target),**preferences.read(),
                      'note':'edit the file, or c3t profile --edit; a cadet home survives every rebuild'}
        elif command=='evidence':
            # A screenshot cannot be copied onto this range: scp and sftp are closed so that
            # every session goes through c3t-login and becomes attendance. So the file never
            # comes to the box - the box hands out a link and the laptop that already has the
            # screenshot uploads it. Same sign-in link the dashboard uses, landing elsewhere.
            result = request('web',body)
            link = result.get('url','')
            result = {'open_this_on_the_laptop_with_the_screenshot': link + '?next=drop',
                      'good_for': 'five minutes to open, twelve hours to keep using',
                      'accepts': 'images, PDF, packet captures and text, up to 10 MB',
                      'afterwards': 'c3t review --download <hash> --output shot.png '
                                    'puts it on this box too'}
        elif command in ('submit','check','upload'):
            body['task_id'] = args.task_id
            if command=='submit':
                # nargs='+' gives a list. Joined with single spaces, which is what
                # grade_answer collapses to, so `c3t submit 1 svc backup` and
                # `c3t submit 1 "svc  backup"` reach the grader identically.
                body['flag'] = ' '.join(args.flag) if isinstance(args.flag, list) else args.flag
            elif command=='upload':
                body.update(file_data(args.file))
            result = request(command,body)
        elif command=='notes':
            body['body'] = edit_notes(args.file); result = request(command,body); draft_done()
        elif command=='hint':
            body['hint_id'] = args.hint_id; result = request(command,body)
        elif command=='attest':
            if not args.agree:
                print(ATTESTATION+'\nRun c3t attest --agree to record this affirmation.'); return 1
            body['statement'] = ATTESTATION; result = request(command,body)
        elif command=='roster':
            # Without `confirm` this command only shows the draft, so the decision flags were
            # accepted and then silently dropped: `c3t roster --present a.cadet` printed the
            # same unconfirmed list and signed nothing. Say so rather than look like a no-op.
            if args.action!='confirm' and (args.absent or args.present or args.excused or args.late):
                named = args.absent + args.present + args.late + [u for u,_ in args.excused]
                raise RuntimeError(
                    'Attendance decisions need the confirm action: '
                    'c3t roster confirm ' + ' '.join(
                        [f'--present {u}' for u in args.present] +
                        [f'--late {u}' for u in args.late] +
                        [f'--absent {u}' for u in args.absent] +
                        [f'--excused {u} "{r}"' for u,r in args.excused]) +
                    f'\nWithout it this only shows the draft, and {", ".join(named)} '
                    'would not have been recorded.')
            if args.action=='confirm':
                # `confirm` means do it now and ask nothing, which is what makes it the
                # escape hatch for scripts and for anybody who has learned the flags. The
                # screen below only ever appears on the bare `c3t roster`.
                body['section'] = args.section
                body['statuses'] = {u:{'status':'absent'} for u in args.absent}
                body['statuses'].update({u:{'status':'present'} for u in args.present})
                body['statuses'].update({u:{'status':'late'} for u in args.late})
                body['statuses'].update({u:{'status':'excused','reason':reason} for u,reason in args.excused})
                result = request('roster/confirm',body)
            else:
                draft = request('roster',query={**query,'section':args.section})
                if screens_on(args) and draft.get('roster'):
                    result = take_attendance(draft,body,args)
                    if result is None:
                        return 0
                else:
                    result = draft
        elif command=='plan':
            state = request('plan')
            if args.show:
                show_plans(state,args.color); return 0
            if args.file:
                # Somebody who would rather write the YAML themselves. Same endpoint, same
                # validator, same pull request; they just skipped the questions.
                import yaml as _yaml
                data = _yaml.safe_load(Path(args.file).read_text()) or {}
                if not args.date:
                    p.error('--file needs --date')
                fields = {'date':args.date,'drills':data.get('drills'),'target':data.get('target'),
                          'focus':data.get('focus'),'notes':data.get('notes')}
            elif screens_on(args):
                fields = write_plan(args,state)
                if fields is None:
                    return 0
            else:
                p.error('c3t plan needs a terminal, or --file PLAN.yml --date DATE')
            result = request('plan',fields)
        elif command=='review':
            if args.download:
                if not args.output:
                    p.error('Artifact download requires --output FILE')
                data = request('artifact',query={'artifact_hash':args.download})
                # Never overwrite a local deliverable accidentally.
                with Path(args.output).open('xb') as target:
                    target.write(base64.b64decode(data['data'],validate=True))
                result = {'downloaded':args.output,'artifact_hash':args.download}
            elif args.accept or args.reject:
                if not args.uid:
                    p.error('Name the cadet: c3t review USER --task N --accept --reason TEXT')
                if not args.task or not args.reason:
                    p.error('Review decisions require --task and --reason')
                result = request('review',{**body,'uid':args.uid,'task_id':args.task,
                                            'accepted':args.accept,'evidence':args.reason,
                                            **({'score':args.score} if args.score is not None else {})})
            elif screens_on(args):
                result = sign_off(args,body,query)
                if result is None:
                    return 0
            else:
                if not args.uid:
                    p.error('Name the cadet: c3t review USER')
                result = request('review',query={**query,'uid':args.uid})
        elif command=='thm':
            if not args.values:
                result = request('htb')
            else:
                if args.values[0]=='set':
                    if len(args.values)!=3:
                        p.error('Use c3t thm set USER PERCENT')
                    body['uid'],body['percent'] = args.values[1],int(args.values[2])
                elif len(args.values)==1:
                    body['percent'] = int(args.values[0])
                else:
                    p.error('Use c3t thm PERCENT or c3t thm set USER PERCENT')
                body.update(path=args.path,note=args.note); result = request('thm',body)
        elif command=='htb':
            body['window_id'] = args.window
            if not args.action:
                result = request('htb',query={'window_id':args.window})
            elif args.action=='review':
                if args.confirm or args.reject:
                    if not args.value:
                        p.error('HTB review requires a cadet account')
                    result = request('htb/review',{**body,'uid':args.value,'accepted':args.confirm,'reason':args.reason})
                elif screens_on(args):
                    result = htb_sign_off(args,body)
                    if result is None:
                        return 0
                else:
                    if not args.value:
                        p.error('HTB review requires a cadet account')
                    result = request('htb',query={'uid':args.value,'window_id':args.window})
            elif args.action=='evidence':
                if not args.value:
                    p.error('HTB evidence requires a file')
                result = request('htb/evidence',{**body,**file_data(args.value)})
            else:
                if args.action=='root' and (args.notes or args.file):
                    body['writeup'] = edit_notes(args.file)
                result = request('htb/'+args.action,body); draft_done()
        else:
            p.error('Unknown command')
        if args.json:
            print(json.dumps(result,ensure_ascii=False))
        else:
            display(result, args.color, args.exercise)
        # Filed for review is not a failure, so it is not a non-zero exit either.
        return 1 if result.get('accepted') is False \
            and not result.get('awaiting_review') else 0
    except (OSError,RuntimeError,ValueError) as exc:
        print(colour('[FAIL] '+str(exc)+draft_kept(),'fail',args.color),file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # Ctrl-C is a decision, not a fault. A page of traceback over a cadet's shell reads
        # like the range broke, and the draft-kept note is the one thing they need to see.
        print('\nStopped.'+draft_kept(),file=sys.stderr)
        return 130

if __name__=='__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print()
        sys.exit(130)
