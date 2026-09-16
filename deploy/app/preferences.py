"""What each person has decided they want, kept in their own home directory.

WHY A FILE AND NOT A FLAG. Everything here is a preference somebody holds for the whole
season, not a decision they make per command: which editor opens for a writeup, whether the
menu draws, whether there is colour. Typing that on every invocation is how a person ends up
with a shell alias that then hides a real flag from them.

WHERE IT LIVES. ~/.config/c3t/profile, which for a cadet is inside the bind-mounted home and
therefore survives `c3t reset` and every nightly container recycle - the same guarantee their
files and their SSH keys have. Nothing here is a permission: a cadet who writes admin: true
into it gets an unknown key and a shrug. Authority lives in the roster and nowhere else.

THE FORMAT is one `key = value` per line with # comments, because it is edited at 1745 by
somebody who has never seen YAML and should not have to learn it to change their editor.
"""
import os
from pathlib import Path
import shlex

# The defaults, and the only keys that mean anything. Anything else in the file is ignored
# rather than rejected, so a stale key from last season never stops somebody logging in.
DEFAULTS = {
    'editor': 'vim',
    'colour': 'auto',
    'screens': 'auto',
    'banner': 'full',
}

CHOICES = {'colour': ('auto', 'always', 'never'), 'screens': ('auto', 'off'),
           'banner': ('full', 'short', 'off')}

TEMPLATE = """\
# Your own C3T settings. Delete a line to go back to the default shown beside it.
# Nothing here grants anything; it only changes what this account looks like to you.

# Which editor opens for a writeup or a deliverable.  (default: vim)
# Anything on your PATH: vim, nano, emacs -nw, vim -u NONE
editor = vim

# Colour in c3t output.  auto | always | never          (default: auto)
# auto means colour when a person is watching and never when output is redirected.
colour = auto

# Menus and the attendance screen.  auto | off          (default: auto)
# off means every command prints and exits, the way the flags always did.
screens = auto

# Your login banner.  full | short | off                (default: full)
banner = full
"""


def path(home=None):
    return Path(home or os.path.expanduser('~')) / '.config' / 'c3t' / 'profile'


def read(home=None):
    """The settings for this account. Never raises: a broken profile is not a broken login."""
    return parse(home)[0]


def parse(home=None):
    """(settings, the keys this account actually wrote down).

    Two return values because "vim" and "they asked for vim" are different facts and the
    merged dictionary cannot tell them apart. editor() used to test the merged value against
    the default and treat a match as "nothing written", so a cadet who deliberately put
    `editor = vim` in their profile got whatever $EDITOR said instead - while `c3t profile`
    read the same merged dictionary and told them, correctly, that their editor was vim.
    """
    values = dict(DEFAULTS)
    declared = set()
    try:
        text = path(home).read_text(encoding='utf-8', errors='replace')
    except OSError:
        return values, declared
    for line in text.splitlines():
        line = line.split('#', 1)[0].strip()
        if '=' not in line:
            continue
        key, _, value = line.partition('=')
        key, value = key.strip().lower(), value.strip()
        if key not in DEFAULTS or not value:
            continue
        if key in CHOICES and value.lower() not in CHOICES[key]:
            continue
        values[key] = value.lower() if key in CHOICES else value
        declared.add(key)
    return values, declared


def editor(home=None):
    """The editor to open, as an argv list.

    The profile wins over $EDITOR deliberately. $EDITOR is often set by a shared skeleton
    file or a login script nobody remembers writing; this file is the one place a person
    went to on purpose. If they have not written one, $EDITOR is honoured, and vim is the
    floor - every workspace has it, and a cadet who lands in an editor they cannot quit
    loses ten minutes of the block.
    """
    settings, declared = parse(home)
    written = settings.get('editor')
    if 'editor' in declared and written:
        chosen = written
    else:
        chosen = os.getenv('EDITOR') or os.getenv('VISUAL') or written or DEFAULTS['editor']
    try:
        parts = shlex.split(chosen)
    except ValueError:
        parts = [DEFAULTS['editor']]
    return parts or [DEFAULTS['editor']]


def create(home=None):
    """Write the annotated template if there is not one already. Returns the path."""
    target = path(home)
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(TEMPLATE, encoding='utf-8')
        try:
            target.chmod(0o644)
        except OSError:
            pass
    return target


def shell_exports(home=None):
    """The same settings as environment variables, for the shell a cadet lands in."""
    return {'EDITOR': ' '.join(editor(home)), 'VISUAL': ' '.join(editor(home))}
