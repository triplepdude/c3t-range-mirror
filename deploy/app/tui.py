"""Arrow-key screens for the range CLI.

WHY THIS EXISTS. A Section Leader has thirty-five minutes and five cadets in front of them,
and `c3t roster confirm --present a.cadet --excused z.ning "ACFT retest"` is a sentence you
have to have learned before you can take attendance. Everything here exists so the default
is a screen you can drive with the arrow keys, while every flag that ever worked still works
unchanged for anybody who has learned them and for anything that scripts them.

WHAT IT IS NOT. Not curses: a workspace is a container that gets rebuilt nightly from an
image, and a terminfo database that goes missing at 1715 is a night nobody can grade. This
is termios plus the handful of ANSI sequences every terminal that has ever reached this
range supports, and it degrades rather than fails.

WHEN IT STAYS OUT OF THE WAY. A screen is only ever drawn when stdin and stdout are both a
terminal. Piped, redirected, scripted, under `--json`, over a non-interactive ssh command,
or with C3T_NO_TUI set in the environment, every command prints and exits exactly as it did
before. That rule is what lets the tests, the offline bundle and anybody's shell script keep
working while the thing a person types gets easier.
"""
import os
import shutil
import sys

try:
    import termios
    import tty
except ImportError:                                   # not a POSIX terminal; never interactive
    termios = tty = None

ESC = '\033'
UP, DOWN, RIGHT, LEFT = 'up', 'down', 'right', 'left'


def width():
    """How wide the terminal is, for text that wraps rather than draws.

    shutil.get_terminal_size returns a literal 0 on Python 3.10 when there is no tty - the
    fallback-on-zero only arrived in 3.11 - and a zero width collapses every wrapped line to
    one word per line. The `or 80` is that bug, not a preference.
    """
    import shutil
    try:
        return shutil.get_terminal_size().columns or 80
    except (OSError, ValueError):
        return 80


def usable(mode='auto'):
    """Whether to draw a screen at all. When in doubt, do not."""
    if mode == 'never' or os.environ.get('C3T_NO_TUI'):
        return False
    if termios is None:
        return False
    if os.environ.get('TERM', '') in ('', 'dumb'):
        return False
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except (ValueError, AttributeError):              # a closed or replaced stream
        return False


class Screen:
    """Raw input for the life of the block, and a terminal put back however we leave.

    The restore runs from a finally, so a traceback, a Ctrl-C or an API error in the middle
    of a redraw all hand the cadet back a working shell rather than a terminal with no echo
    that looks like the range has hung.
    """

    def __init__(self):
        self.fd = None
        self.saved = None
        self.drawn = 0

    def __enter__(self):
        self.fd = sys.stdin.fileno()
        self.saved = termios.tcgetattr(self.fd)
        tty.setcbreak(self.fd)
        sys.stdout.write(ESC + '[?25l')               # hide the cursor
        sys.stdout.flush()
        return self

    def __exit__(self, *exc):
        sys.stdout.write(ESC + '[?25h')
        sys.stdout.flush()
        if self.saved is not None:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
        return False

    def rows(self):
        """How many lines there are to draw in.

        The `or 24` is not belt and braces. On Python 3.10 shutil returns a literal zero for
        a terminal that reports no size - an unsized pty, some ssh invocations - because the
        fallback-on-zero guard only arrived in 3.11. A zero here silently collapsed every
        screen to three visible rows, so a Section Leader with fifteen cadets was paging
        through them three at a time and had no way to know the screen was bigger.
        """
        return max(10, shutil.get_terminal_size((80, 24)).lines or 24)

    def paint(self, lines):
        """Redraw in place: back up over the last frame and clear forward from there.

        Cursor-up rather than a screen clear, so whatever the cadet was reading before they
        ran the command is still above this and still scrollable.
        """
        if self.drawn:
            sys.stdout.write(ESC + f'[{self.drawn}A')
        sys.stdout.write(ESC + '[J')
        sys.stdout.write('\n'.join(lines) + '\n')
        sys.stdout.flush()
        self.drawn = len(lines)

    def done(self):
        """Leave the last frame on screen and stop owning those lines."""
        self.drawn = 0

    def key(self):
        """One keystroke, with the escape sequences folded into names.

        A bare Escape and the start of an arrow sequence are the same first byte. The reader
        asks the terminal whether anything follows rather than blocking on it, so Escape
        cancels immediately instead of waiting for a second key that is never coming.
        """
        try:
            first = sys.stdin.read(1)
        except KeyboardInterrupt:
            # cbreak leaves ISIG on, so Ctrl-C arrives as a signal rather than as a byte.
            # Inside a screen it means the same thing as q: back out, having written
            # nothing, with the terminal put back by __exit__ on the way past.
            return 'escape'
        if first != ESC:
            return first
        saved = termios.tcgetattr(self.fd)
        pending = termios.tcgetattr(self.fd)
        pending[6] = list(pending[6])
        pending[6][termios.VMIN], pending[6][termios.VTIME] = 0, 1
        termios.tcsetattr(self.fd, termios.TCSANOW, pending)
        try:
            rest = sys.stdin.read(2)
        finally:
            termios.tcsetattr(self.fd, termios.TCSANOW, saved)
        return {'[A': UP, '[B': DOWN, '[C': RIGHT, '[D': LEFT,
                'OA': UP, 'OB': DOWN, 'OC': RIGHT, 'OD': LEFT}.get(rest, 'escape')

    def ask(self, label, default=''):
        """A typed line, in cooked mode, so backspace and paste behave like a shell.

        Raw mode is dropped for the duration. Typing a reason for an excused absence with no
        working backspace is the kind of small cruelty that makes people stop using a tool.
        """
        sys.stdout.write(ESC + '[?25h')
        termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)
        try:
            shown = f' [{default}]' if default else ''
            typed = input(f'{label}{shown}: ').strip()
        except (EOFError, KeyboardInterrupt):
            typed = ''
        finally:
            tty.setcbreak(self.fd)
            sys.stdout.write(ESC + '[?25l')
            sys.stdout.flush()
        self.drawn = 0                                # the prompt moved the cursor; redraw fresh
        return typed or default


class Digits:
    """Typing a row number, for lists longer than one keystroke can address.

    A digit moves straight to that row. When no longer number could be valid - the list
    has eight items and you pressed 3 - it acts at once, which is what makes short menus
    feel like a numbered menu rather than a text field. On a longer list it waits, so 1
    then 2 is twelve rather than one, and enter or a pause settles it.
    """

    def __init__(self, count):
        self.count = count
        self.pending = ''

    def press(self, key):
        """Returns (row index or None, settled). Row is 0-based."""
        self.pending += key
        value = int(self.pending)
        if value == 0 or value > self.count:
            self.pending = ''
            return None, True
        settled = value * 10 > self.count
        if settled:
            self.pending = ''
        return value - 1, settled

    def clear(self):
        self.pending = ''

    def label(self):
        return f'  typing {self.pending}...' if self.pending else ''


def viewport(count, cursor, room):
    """Which slice of a long list to show, keeping the cursor inside it."""
    if count <= room:
        return 0, count
    top = min(max(0, cursor - room // 2), count - room)
    return top, top + room


def choose(title, options, hint=None, start=0):
    """Pick one of a list. Returns the index, or None if they backed out.

    `options` is a list of strings, or of (label, detail) pairs where the detail is dimmed
    and never truncated into nonsense - a long task line wraps rather than lying about what
    it says.
    """
    if not options:
        return None
    with Screen() as screen:
        cursor = max(0, min(start, len(options) - 1))
        typed = Digits(len(options))
        while True:
            room = max(3, screen.rows() - 6)
            top, bottom = viewport(len(options), cursor, room)
            lines = [bold(title), '']
            for index in range(top, bottom):
                option = options[index]
                label, detail = option if isinstance(option, tuple) else (option, '')
                here = index == cursor
                # A nested reset ends the highlight halfway along the row, so a selected row
                # is assembled with no inner colour at all and reversed whole.
                number = f'{index + 1:>2}'
                body = f' {">" if here else " "} {number if here else dim(number)} {label}'
                if detail:
                    body += '  ' + (detail if here else dim(detail))
                lines.append(reverse(f' {">" if here else " "} {number} {label}'
                                     + ('  ' + detail if detail else '')) if here else body)
            if bottom < len(options) or top > 0:
                lines.append(dim(f'   showing {top + 1}-{bottom} of {len(options)}'))
            lines += ['', dim(hint or 'a number picks it, arrows or j/k move, enter chooses, q cancels')
                          + typed.label()]
            screen.paint(lines)
            key = screen.key()
            if key.isdigit():
                row, settled = typed.press(key)
                if row is not None:
                    cursor = row
                    if settled:
                        screen.done()
                        return cursor
                continue
            typed.clear()
            if key in (UP, 'k'):
                cursor = (cursor - 1) % len(options)
            elif key in (DOWN, 'j'):
                cursor = (cursor + 1) % len(options)
            elif key in ('\r', '\n'):
                screen.done()
                return cursor
            elif key in ('q', 'escape', '\x03', '\x04'):
                screen.done()
                return None


def confirm(question, default=False):
    """A yes or no, defaulting to the safe answer."""
    if not usable():
        return default
    picked = choose(question, ['no', 'yes'], hint='enter to choose, q to cancel',
                    start=1 if default else 0)
    return picked == 1


def ask(label, default=''):
    """A typed line outside any screen, where the terminal is already in its normal mode."""
    try:
        shown = f' [{default}]' if default else ''
        typed = input(f'{label}{shown}: ').strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ''
    return typed or default


# Set from the CLI when --color never or NO_COLOR says so. The screens still work without
# any of these: the cursor row carries a > of its own and never relies on the highlight.
PLAIN = False


def bold(text):
    return text if PLAIN else f'{ESC}[1m{text}{ESC}[0m'


def dim(text):
    return text if PLAIN else f'{ESC}[2m{text}{ESC}[0m'


def reverse(text):
    return text if PLAIN else f'{ESC}[7m{text}{ESC}[0m'


def tint(text, style):
    if PLAIN:
        return text
    codes = {'ok': 78, 'warn': 214, 'fail': 203, 'muted': 245, 'accent': 137}
    return f'{ESC}[38;5;{codes.get(style, 137)}m{text}{ESC}[0m'


# ---------------------------------------------------------------------------
# The screens themselves. They know the shape of what the API returns, which is
# why they live next to the CLI rather than pretending to be a general toolkit.
# ---------------------------------------------------------------------------

STATUSES = ('present', 'late', 'excused', 'absent')
STATUS_STYLE = {'present': 'ok', 'late': 'warn', 'excused': 'accent', 'absent': 'fail'}


def zone():
    """The team's clock, which is not the container's.

    Every container on this range runs UTC, and the platform has always converted through
    C3T_TIMEZONE rather than trusting one. Getting this wrong is not cosmetic: a cadet who
    walked in at 1702 showed up on the attendance screen as 2102, which reads as somebody
    who was not at practice at all.
    """
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(os.environ.get('C3T_TIMEZONE', 'America/New_York'))
    except Exception:                                 # no tz database; UTC beats a crash
        return None


def moment(value):
    """Whatever the API called a timestamp, as an aware datetime on the team's clock."""
    import datetime as dt
    if not value:
        return None
    if isinstance(value, dt.datetime):
        parsed = value
    else:
        text = str(value).strip().replace('Z', '+00:00')
        if len(text) > 10 and text[10] == ' ':        # Postgres writes a space, not a T
            text = text[:10] + 'T' + text[11:]
        if len(text) > 3 and text[-3] in '+-' and text[-6] not in '+-':
            text += ':00'                             # a bare +00 offset
        point = text.find('.')
        if point > 0:                                 # "59.5" or "59.72222": six digits, always
            end = point + 1
            while end < len(text) and text[end].isdigit():
                end += 1
            text = text[:point + 1] + (text[point + 1:end] + '000000')[:6] + text[end:]
        try:
            parsed = dt.datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    here = zone()
    return parsed.astimezone(here) if here else parsed


def clock(value):
    """17:02 on the team's clock, or a dash."""
    when = moment(value)
    if when:
        return when.strftime('%H:%M')
    return '-' if not value else str(value)[:5]


def stamp(value):
    """Date and time, for a printed list rather than a column."""
    when = moment(value)
    return when.strftime('%Y-%m-%d %H:%M') if when else (str(value) if value else '')


def attendance(roster, heading, window=None):
    """Take attendance on one screen. Returns the decisions, or None if cancelled.

    Only the rows a human actually decided are returned, and that is the whole point rather
    than an optimisation. A row nobody touched is left out, so the platform fills it from
    login evidence and marks it as such, and a later run can still correct it. If this sent
    every row, confirming at 1700 would freeze the cadet who walked in at 1710 as absent for
    the season.
    """
    if not roster:
        return {}
    state = []
    for row in roster:
        decided = row.get('confirmed') or {}
        human = bool(decided) and not decided.get('evidence_default')
        state.append({
            'uid': row['uid'],
            'name': row.get('name') or row['uid'],
            'seen': clock(row.get('first_seen')),
            'guest': row.get('guest'),
            'status': decided.get('status') if human else ('present' if row.get('first_seen') else 'absent'),
            'reason': (decided.get('reason') or '') if human else '',
            'touched': human,
        })
    width = max(len(r['uid']) for r in state)
    problem = ''

    with Screen() as screen:
        cursor = 0
        typed = Digits(len(state))
        while True:
            room = max(3, screen.rows() - 9)
            top, bottom = viewport(len(state), cursor, room)
            lines = [bold(heading)]
            if window:
                lines.append(dim(f'attendance window {window}'))
            lines += ['', dim(f'    #  {"CADET".ljust(width)}  SEEN   STATUS    NOTE')]
            for index in range(top, bottom):
                row, here = state[index], index == cursor
                mark = '*' if row['touched'] else ' '
                status = row['status'].upper().ljust(8)
                if not here:
                    status = tint(status, STATUS_STYLE[row['status']])
                number = f'{index + 1:>2}'
                body = (f' {">" if here else " "} {number if here else dim(number)} '
                        f'{row["uid"].ljust(width)}  {row["seen"]:5}  {status}{mark} {row["reason"][:34]}')
                if here:
                    body = reverse(f' > {number} {row["uid"].ljust(width)}  {row["seen"]:5}  '
                                   f'{row["status"].upper().ljust(8)}{mark} {row["reason"][:34]}')
                lines.append(body)
            if bottom < len(state) or top > 0:
                lines.append(dim(f'   showing {top + 1}-{bottom} of {len(state)}'))
            lines += ['']
            if problem:
                lines.append(tint('   ' + problem, 'fail'))
                problem = ''
            lines += [dim('   a number jumps to a cadet   arrows or j/k move   h/l change status'),
                      dim('   p present  x excused  a absent  e note  u back to login evidence'),
                      dim('   s save   q cancel   * means you decided it, blank means login evidence')
                      + typed.label()]
            screen.paint(lines)

            key = screen.key()
            row = state[cursor]
            if key.isdigit():
                jump, _ = typed.press(key)
                if jump is not None:
                    cursor = jump
                continue
            typed.clear()
            row = state[cursor]
            if key in (UP, 'k'):
                cursor = (cursor - 1) % len(state)
            elif key in (DOWN, 'j'):
                cursor = (cursor + 1) % len(state)
            elif key in (LEFT, RIGHT, 'h', 'l'):
                # h and l are the vim pair, and from the default of present one press of l
                # gives late, which is the one this exists for.
                step = 1 if key in (RIGHT, 'l') else -1
                row['status'] = STATUSES[(STATUSES.index(row['status']) + step) % len(STATUSES)]
                row['touched'] = True
            elif key in ('p', 'x', 'a'):
                row['status'] = {'p': 'present', 'x': 'excused', 'a': 'absent'}[key]
                row['touched'] = True
            elif key in ('e', '\r', '\n'):
                row['reason'] = screen.ask(f'  note for {row["uid"]}', row['reason'])[:200]
                if row['reason']:
                    row['touched'] = True
            elif key == 'u':
                row['status'] = 'present' if row['seen'] != '-' else 'absent'
                row['reason'], row['touched'] = '', False
            elif key == 's':
                missing = next((r for r in state if r['status'] == 'excused' and not r['reason'].strip()), None)
                if missing:
                    cursor = state.index(missing)
                    problem = f'{missing["uid"]} is excused with no reason. Press e and say why.'
                    continue
                screen.done()
                return {r['uid']: ({'status': r['status'], 'reason': r['reason']} if r['reason']
                                   else {'status': r['status']})
                        for r in state if r['touched']}
            elif key in ('q', 'escape', '\x03', '\x04'):
                screen.done()
                return None
