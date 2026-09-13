#!/usr/bin/env python3
"""The target catalogue, and the one place a plan's `target:` key turns into a real box.

Everything a Drill Board runs comes from deploy/targets/catalogue.yml, which lives in this
repository and is changed by a merge authority. A section plan contributes the key and
nothing else. That is the whole security argument for letting Section Leaders do this
themselves: they choose from a list, they do not describe a machine.

So this module never reads a value out of a plan. It takes a key, looks it up, and builds
the manifest and the compose file from the catalogue entry. If the key is not in the
catalogue it raises, and the board is reported and skipped like any other bad plan.
"""
import re
from pathlib import Path

import yaml

SOURCE = Path(__file__).resolve().parents[2]
CATALOGUE = SOURCE / 'deploy/targets/catalogue.yml'
KEY = re.compile(r'[a-z][a-z0-9-]{1,30}')
# Matches the runner's own rule. Restated rather than imported because this runs on the
# host and the runner runs in a container, and the two must not drift silently.
IMAGE = re.compile(r'c3t-exercise/[A-Za-z0-9][A-Za-z0-9_./:-]{0,200}')


def load(path=None):
    """Every target a plan may name, as {key: entry}. Empty rather than raising."""
    path = Path(path or CATALOGUE)
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError):
        return {}
    entries = data.get('targets')
    return entries if isinstance(entries, dict) else {}


def summary_lines(path=None):
    """What a Section Leader sees when they ask what they can put on a drill."""
    return [f"  {key:<12} {entry.get('summary', '')}" for key, entry in sorted(load(path).items())]


def entry(key, path=None):
    known = load(path)
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValueError(f'target {key!r} is not a catalogue name')
    if key not in known:
        raise ValueError(f"target '{key}' is not in the catalogue; available: "
                         + ', '.join(sorted(known)) or 'none')
    found = known[key]
    if not IMAGE.fullmatch(str(found.get('image', ''))):
        raise ValueError(f"catalogue entry '{key}' must name a c3t-exercise/ image")
    if found.get('profile') not in ('personal', 'shared'):
        raise ValueError(f"catalogue entry '{key}' must be a personal or shared target")
    return found


def manifest_target(key, path=None):
    """The `target:` block of a board manifest, built entirely from the catalogue.

    No image here: the runner reads targets/docker-compose.yml beside the manifest, which
    is the path that also honours the memory and CPU limits the catalogue sets. A board
    that ignored those would be one cadet's drill able to take the host's memory.
    """
    found = entry(key, path)
    return {'profile': found['profile'], 'ttl_minutes': int(found.get('ttl_minutes', 45)),
            'catalogue': key}


def compose(key, path=None):
    """The compose file staged beside a board manifest. Platform-written, every byte."""
    found = entry(key, path)
    service = {'image': found['image']}
    if found.get('mem_limit'):
        service['mem_limit'] = str(found['mem_limit'])
    if found.get('cpus'):
        service['cpus'] = float(found['cpus'])
    return yaml.safe_dump({'services': {'target': service}}, sort_keys=True)


def places(key, path=None):
    """Where a flag may be hidden on this target, as [{key, label, dir}].

    Always includes the default, so a plan that names no place still works and so the
    wizard always has something to offer.
    """
    found = entry(key, path)
    default = {'key': 'drill-dir', 'label': 'the drill directory',
               'dir': str(found.get('flag_dir', '/opt/drill/flags'))}
    listed = [dict(place) for place in (found.get('flag_places') or []) if isinstance(place, dict)]
    if not any(place.get('key') == default['key'] for place in listed):
        listed.insert(0, default)
    return listed


def flag_location(key, index, place=None, path=None):
    """Where a `verify: flag` drill's flag is planted.

    The plan contributes a place key and the drill number; every character of the path
    comes from the catalogue. A plan that could write the path itself would be a plan that
    could write anywhere the target's root can, which is the thing this design refuses.
    """
    available = {found['key']: found for found in places(key, path) if found.get('key')}
    chosen = available.get(place or 'drill-dir')
    if chosen is None:
        raise ValueError(f"target '{key}' has no flag place called '{place}'; "
                         'available: ' + ', '.join(sorted(available)))
    directory = str(chosen.get('dir', ''))
    if not directory.startswith('/') or '..' in directory.split('/') or '\n' in directory:
        raise ValueError(f"catalogue entry '{key}' has an unusable flag place '{place}'")
    return f"{directory.rstrip('/')}/drill{int(index)}.txt"


PUBLISHED = SOURCE / 'sections/TARGETS.yml'

HEADER = """\
# The targets a section plan may name. Published from the platform's own catalogue;
# do not edit by hand - a pull request changing this file changes nothing on the range.
#
# Put one of these names in your plan as `target: <name>` and your Drill Board gets
# that box, on your cadets' own network, for the 1715 block. You choose from this list;
# you never describe a machine. That is what makes it something you can do yourself.
version: 1
targets:
"""


def published(path=None):
    """What sections/TARGETS.yml should contain for the current catalogue.

    Two copies exist because a Section Leader validating a plan with `python3 check.py` has
    a bare c3t-lessons checkout and cannot see this repository. This one is authoritative;
    that one is a published listing, and a test fails if they drift.
    """
    out = [HEADER]
    for key, found in sorted(load(path).items()):
        good = ' '.join(str(found.get('good_for', '')).split())
        out.append(f"  {key}:\n"
                   f"    summary: {found.get('summary', '')}\n"
                   f"    good_for: {good}\n"
                   f"    ports: {list(found.get('open_ports') or [])}\n"
                   f"    minutes: {found.get('ttl_minutes', 45)}\n"
                   "    flag_places:\n")
        for place in places(key, path):
            # The directory goes out too. It is not a secret - the drill text has to tell a
            # cadet where to look - and the wizard needs it to show the exact path it is
            # about to hand them.
            out.append(f"      - key: {place['key']}\n"
                       f"        label: {' '.join(str(place.get('label', '')).split())}\n"
                       f"        dir: {place.get('dir', '')}\n")
    return ''.join(out)


def build_list(path=None):
    """`<image> <dockerfile directory>` per line, for bootstrap.sh to build."""
    return [f"{found['image']} {found.get('build', key)}" for key, found in sorted(load(path).items())]


if __name__ == '__main__':
    import sys
    if '--images' in sys.argv:
        print('\n'.join(build_list()))
    elif '--publish' in sys.argv:
        PUBLISHED.write_text(published())
        print(f'wrote {PUBLISHED}')
    else:
        print('Targets a section plan may name:\n')
        print('\n'.join(summary_lines()) or '  (none)')
