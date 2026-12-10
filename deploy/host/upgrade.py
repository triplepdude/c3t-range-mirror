#!/usr/bin/env python3
"""Bring a running range up to a commit, without anybody having to remember how.

Until this existed, a fix reached the host one `install` at a time, by whoever made it. The
platform image is built from /opt/c3t and takes the handbook from docs/ there, so a change
installed under deploy/ alone left `c3t howto` serving a handbook three commits old. The
commit stamp went stale the same way and the doctor grew a check to say so. And the one rule
that mattered most - never restart the API while cadets are working - lived in a person's
memory.

So this is the whole procedure, in the order that makes a failure harmless:

  1. look      what differs between the checkout and what is installed, and what each
               difference means: an image to rebuild, a service to restart, a proxy to reload
  2. prove     build every image that would change, from the checkout, under a candidate
               tag, and test the new proxy configuration. Nothing on the range has changed
               yet, so a build that fails costs nothing
  3. refuse    if a practice is in progress and the plan restarts something cadets are using
  4. apply     install the files, promote the images, restart what the plan named and wait
               for it to answer
  5. check     the doctor and the canary, against the range as it now is

This module decides. admin.py does, because the doing needs compose and the doctor.
"""
import os
from pathlib import Path
import stat
import subprocess

# Never installed from a checkout. restore/ is written on the host by `c3tctl offsite`.
SKIP = ('restore/', '.claude/', '.gitignore')

# What a changed file means. A file can mean more than one thing: the cadet CLI is baked
# into the workspace image and also shipped in the platform image.
WORKSPACE = ('deploy/workspace/', 'deploy/app/cli.py', 'deploy/app/colours.py', 'deploy/app/tui.py',
             'deploy/app/preferences.py', 'deploy/app/c3t')
PLATFORM = ('deploy/app/', 'docs/manuals.py', 'sectionplans.py', 'sections/TARGETS.yml')
RUNNER = ('deploy/runner/',)
EDGE = ('deploy/nginx.conf',)
FIREWALL = ('deploy/host/firewall.py', 'deploy/host/dnswatch.py')
UNITS = ('deploy/host/systemd/',)
# The season plan, and what turns it into the rows the API serves. A changed plan that is
# installed and not loaded is a login card announcing a practice `c3t status` has never
# heard of.
CALENDAR = ('schedule.py', 'calendarledger.py', 'export_lessons.py')
# A lab: its manifest, its evidence, its box. Installing one is a copy; what it means is that
# the lab which was proven is no longer the lab which is installed.
LABS = ('labs/',)
# Applied by bootstrap.sh and by nothing here: the compose file, the database schema, and
# the host's own sshd, sudo, sysctl, journald and audit configuration. Getting one of these
# half-applied is how a host stops accepting logins.
SYSTEM = ('deploy/compose.yml', 'deploy/schema.sql', 'deploy/db-init.sh', 'deploy/host/sshd.conf',
          'deploy/host/sudoers', 'deploy/host/sysctl.conf', 'deploy/host/journald.conf',
          'deploy/host/audit.rules', 'deploy/host/range-network.xml', 'deploy/host/bootstrap.sh',
          'deploy/host/profile-environment.sh', 'deploy/host/profile-motd.sh',
          'deploy/host/c3t-shell', 'deploy/host/c3t-admin-cli')
RULES = (('workspace', WORKSPACE), ('platform', PLATFORM), ('runner', RUNNER), ('edge', EDGE),
         ('firewall', FIREWALL), ('units', UNITS), ('calendar', CALENDAR), ('labs', LABS),
         ('system', SYSTEM))
# What a cadet in the middle of a task would notice.
INTERRUPTS = frozenset({'platform', 'runner'})
ORDER = ('workspace', 'platform', 'runner', 'edge', 'firewall', 'units', 'calendar', 'labs')
MEANS = {'workspace': 'rebuild the workspace image; workspaces pick it up when they are next created',
         'platform': 'rebuild the platform image and restart the API and the dashboard',
         'runner': 'rebuild the runner image and restart the runner',
         'edge': 'test the proxy configuration and reload nginx',
         'firewall': 'reload the range firewall',
         'units': 'install the systemd units and enable any new timer',
         'calendar': 'load the calendar into the database again',
         'labs': 'build the boxes of the labs that changed, and prove those labs again'}


def git(checkout, *args):
    """git, as root, on a checkout somebody else owns."""
    return subprocess.run(['git', '-c', f'safe.directory={checkout}', '-C', str(checkout), *args],
                          capture_output=True, text=True, check=True).stdout


def commit_of(checkout):
    return git(checkout, 'rev-parse', 'HEAD').strip()


def uncommitted(checkout):
    """Tracked files that differ from HEAD. The stamp names a commit, so the tree must be one."""
    return [line[3:] for line in git(checkout, 'status', '--porcelain', '--untracked-files=no').splitlines()
            if line.strip()]


def tracked(checkout):
    return [name for name in git(checkout, 'ls-files', '-z').split('\0')
            if name and not name.startswith(SKIP) and name not in SKIP]


def changed(checkout, installed):
    """Tracked files whose installed copy is missing or different."""
    checkout, installed = Path(checkout), Path(installed)
    names = []
    for name in tracked(checkout):
        source, target = checkout / name, installed / name
        if source.is_symlink() or not source.is_file():
            continue
        try:
            same = target.is_file() and not target.is_symlink() and target.read_bytes() == source.read_bytes()
        except OSError:
            same = False
        if not same:
            names.append(name)
    return names


# Never looked at when asking what is installed that should not be: the virtualenv, caches,
# built decks, the seed `offsite` writes, and the stamp.
NOT_OURS = ('.venv/', 'out/', 'restore/', '.platform-commit', '.pytest_cache/')


def leftover(checkout, installed):
    """Files in the installed tree that this commit does not have.

    Nothing removes a file from /opt/c3t when the repository drops it, so they collect: on
    1 DEC 2026 there was a lesson deleted from the repository in September still sitting in
    content/. They are reported and left alone. Deleting from a tree root executes is a
    thing a person should decide, and the list is short enough to read.
    """
    checkout, installed = Path(checkout), Path(installed)
    known = set(git(checkout, 'ls-files', '-z').split('\0'))
    extra = []
    for path in sorted(installed.rglob('*')):
        if not path.is_file() or path.is_symlink():
            continue
        name = str(path.relative_to(installed))
        if name in known or name.startswith(NOT_OURS) or '__pycache__' in path.parts or name.endswith('.pyc'):
            continue
        extra.append(name)
    return extra


def plan(names):
    """{action: [files that call for it]}, plus 'files' for everything that only needs copying."""
    actions = {}
    for name in names:
        matched = False
        for action, prefixes in RULES:
            if name.startswith(prefixes):
                actions.setdefault(action, []).append(name)
                matched = True
        if not matched:
            actions.setdefault('files', []).append(name)
    return actions


def install(checkout, names, installed):
    """Copy `names` into the installed tree as root would want them. Returns how many.

    Written in place when the file exists, so the inode survives: nginx.conf is bind-mounted
    into the edge by inode, and a replaced file is one the container never sees. An existing
    file keeps its mode, because several host scripts are 755 on disk and 644 in git and the
    mode on disk is the one sudoers and systemd depend on. A new file is 755 only if the
    checkout marks it executable. Nothing is ever group- or world-writable, whoever owned
    the checkout: root runs these.
    """
    checkout, installed = Path(checkout), Path(installed)
    for name in names:
        source, target = checkout / name, installed / name
        if source.is_symlink() or not source.is_file():
            raise ValueError(f'{name} is not a regular file in the checkout; refusing to install it')
        body = source.read_bytes()
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        if target.is_symlink():
            raise ValueError(f'{target} is a symlink; refusing to write through it')
        if target.is_file():
            with target.open('r+b') as handle:
                handle.seek(0)
                handle.write(body)
                handle.truncate()
            mode = stat.S_IMODE(target.stat().st_mode) & 0o755
        else:
            target.write_bytes(body)
            mode = 0o755 if os.access(source, os.X_OK) else 0o644
        os.chmod(target, mode)
        try:
            os.chown(target, 0, 0)
        except PermissionError:
            pass
    return len(names)


def describe(actions):
    """The plan, as lines a person reads before saying yes."""
    lines = []
    for action in ORDER:
        if action in actions:
            files = actions[action]
            lines.append(f'{MEANS[action]}')
            lines.append('      because of ' + ', '.join(files[:4]) + (f' and {len(files) - 4} more' if len(files) > 4 else ''))
    only = len(actions.get('files', []))
    if only:
        lines.append(f'install {only} other file(s) that need nothing restarted')
    return lines
