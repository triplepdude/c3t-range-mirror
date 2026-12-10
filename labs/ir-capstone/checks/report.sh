#!/bin/bash
# Task 9: the one-page incident report, at ~/ir-capstone/report.md.
#
# /work is the cadet's home, read-only. Exit 0 accepts, 1 refuses with what was printed,
# anything else is a fault that sends the cadet to a person.
#
# This reads the SHAPE of a report: the five parts are there and filled in, the timeline
# is on the evidence's clock and in order and runs from the first request to the end, the
# indicators are named exactly, the root cause speaks to both the way in and the way up,
# and there are three recommendations that say something. It cannot tell a good report
# from a dull one. The cadet who leads the night does that, at the front, at 1810.
#
# The indicators are compared as SHA-256 digests (report.digests, beside this file), so the
# values a report must name are not written anywhere a checker could print them from, and
# nothing a cadet wrote is ever printed back.
exec python3 - <<'PY'
import hashlib
import os
import re
import stat
import sys

REPORT = '/work/ir-capstone/report.md'
DIGESTS = '/exercise/checks/report.digests'
PARTS = ('summary', 'timeline', 'indicators', 'root cause', 'recommendations')
PAGE_LINES, PAGE_BYTES = 80, 8000


class Refused(Exception):
    """The report is not there to be read. The message is what the cadet is told."""


def handed_in():
    """The cadet's file, opened once, without following a link."""
    try:
        handle = os.open(REPORT, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise Refused('There is no ~/ir-capstone/report.md. Copy report-template.md from the evidence '
                      'directory to that name and fill it in.') from None
    except OSError:
        raise Refused('~/ir-capstone/report.md is a link or cannot be opened. Leave the report itself '
                      'there, as a file you can read.') from None
    with os.fdopen(handle, 'rb') as report:
        facts = os.fstat(report.fileno())
        if not stat.S_ISREG(facts.st_mode):
            raise Refused('~/ir-capstone/report.md is not a file.')
        if facts.st_size > 4 * PAGE_BYTES:
            raise Refused(f'The report is {facts.st_size} bytes. One page is about 4000: say less.')
        data = report.read(4 * PAGE_BYTES + 1)
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        raise Refused('The report is not plain text. Write it with nano or vim.') from None


def parts_of(text):
    """{part: its lines}, for the headings the template has."""
    found, current = {}, None
    for line in text.splitlines():
        heading = re.match(r'^##\s+(.*\S)\s*$', line)
        if heading:
            current = next((part for part in PARTS if heading.group(1).lower().startswith(part)), None)
            if current:
                found.setdefault(current, [])
        elif current:
            found[current].append(line)
    return found


def instruction(line):
    """One of the template's own lines in brackets, left where the cadet's words should be."""
    line = line.strip()
    return len(line) > 30 and line.startswith('(') and line.endswith(')')


def prose(lines):
    """The words a part says, without its table, its bullets' labels or the template's hints."""
    return ' '.join(line for line in lines if not instruction(line) and not line.strip().startswith('|')).split()


def clock(cell):
    seen = re.match(r'^\D{0,3}(\d{1,2}):?(\d{2})(?::(\d{2}))?\b', cell.strip())
    if not seen:
        return None
    hours, minutes, seconds = int(seen.group(1)), int(seen.group(2)), int(seen.group(3) or 0)
    return hours * 3600 + minutes * 60 + seconds if hours < 24 and minutes < 60 and seconds < 60 else None


def said(seconds):
    return f'{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}'


def spellings(word):
    """Every way a word of the report could be one of the indicators written out in full."""
    word = word.strip('.,;:()[]<>"\'`*').lower()
    forms = {word, word.split('?')[0]}
    forms |= {form.split('://', 1)[-1] for form in forms}
    for form in list(forms):
        pieces = [piece for piece in form.split('/') if piece]
        forms |= set(pieces) | {'/'.join(pieces[at:]) for at in range(len(pieces))}
    for form in list(forms):
        forms |= {piece for piece in form.split(':') if piece}
        if form.endswith('.service'):
            forms.add(form[:-len('.service')])
        forms.add(form.strip('./'))
    return {form for form in forms if form}


def judge(text):
    """Every way the report falls short, as sentences."""
    wrong = []
    found = parts_of(text)
    absent = [part for part in PARTS if part not in found]
    if absent:
        return ['The report has no "## ' + part.capitalize() + '" part. Keep the five headings the '
                'template has.' for part in absent], 0, 0
    for part in PARTS:
        if any(instruction(line) for line in found[part]):
            wrong.append(f'{part.capitalize()} still has the template\'s line in brackets in it. Take it '
                         'out and put your own words there.')

    if len(prose(found['summary'])) < 25:
        wrong.append(f"Summary is {len(prose(found['summary']))} words. A manager needs three or four "
                     'sentences: what happened, how they got in, what was taken, can they get back in.')

    rows = []
    for line in found['timeline']:
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')] if line.strip().startswith('|') else []
        when = clock(cells[0]) if cells else None
        if when is not None:
            rows.append((when, cells[1] if len(cells) > 1 else '', cells[2] if len(cells) > 2 else ''))
    if len(rows) < 6:
        wrong.append(f'Timeline has {len(rows)} row(s) with a time in the first column. Six is the least '
                     'that tells this story: the first request, the way in, root, what they added, what '
                     'they left running, what they took.')
    else:
        times = [when for when, _, _ in rows]
        strays = [when for when in times if not 3 * 3600 <= when < 4 * 3600]
        if strays:
            wrong.append(f'{said(strays[0])} in the timeline is not on the evidence\'s clock. The whole night '
                         'is between 0327 and 0342 UTC; a time five hours away is your workspace\'s own.')
        elif times != sorted(times):
            late = next(now for before, now in zip(times, times[1:]) if now < before)
            wrong.append(f'The timeline is out of order at {said(late)}. One clock, earliest first.')
        else:
            if min(times) > 3 * 3600 + 39 * 60 + 59:
                wrong.append('The timeline starts when the intruder was already in. When did their first '
                             'request arrive?')
            if max(times) < 3 * 3600 + 40 * 60 + 30:
                wrong.append('The timeline stops before the intruder had finished. What did they do once '
                             'they were root?')
        if any(not what for _, what, _ in rows):
            wrong.append('A timeline row has a time and nothing beside it.')
        unsourced = sum(1 for _, _, where in rows if not where)
        if unsourced:
            wrong.append(f'{unsourced} timeline row(s) do not say where you saw it. A time nobody can check '
                         'is an opinion.')

    wanted = {}
    with open(DIGESTS, encoding='ascii') as listed:
        for line in listed:
            if line.strip() and not line.startswith('#'):
                value, label = line.split(None, 1)
                wanted.setdefault(label.strip(), set()).add(value)
    named = set()
    for word in re.split(r'[\s|,=]+', ' '.join(line for line in found['indicators'] if not instruction(line))):
        named |= {hashlib.sha256(form.encode()).hexdigest() for form in spellings(word)}
    for label, values in wanted.items():
        if not values & named:
            wrong.append(f'Indicators does not name {label}. Write it exactly as the evidence has it, '
                         'so somebody can paste it into a search.')

    cause = ' '.join(prose(found['root cause'])).lower()
    if len(cause.split()) < 25:
        wrong.append(f'Root cause is {len(cause.split())} words. It has two things to explain: how the first '
                     'command got to run, and why that was enough to become root.')
    else:
        if not re.search(r'inject|shell|sanitis|sanitiz|validat|input|escap|quot|semicolon|metachar', cause):
            wrong.append('Root cause does not say how the intruder\'s first command got to run at all.')
        if not re.search(r'sudo|root', cause):
            wrong.append('Root cause does not say why a foothold as the web application was enough to '
                         'become root.')

    advice = [line for line in found['recommendations']
              if re.match(r'^\s*(\d+[.)]|[-*])\s+\S', line) and len(line.split()) >= 6]
    if len(advice) < 3:
        wrong.append(f'Recommendations has {len(advice)} that say something. Three at least, most urgent '
                     'first, each a thing somebody could start tomorrow.')

    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) > PAGE_LINES or len(text.encode()) > PAGE_BYTES:
        wrong.append(f'That is {len(lines)} lines. One page is about sixty: cut until it can be read '
                     'standing up.')
    return wrong, len(rows), len(advice)


try:
    verdict = judge(handed_in())
except Refused as exc:
    print(exc)
    sys.exit(1)
wrong, rows, advice = verdict
if wrong:
    print('\n'.join(f'- {line}' for line in wrong[:8]))
    sys.exit(1)
print(f'The report has every part: a summary, {rows} timeline rows in order, every indicator named, both '
      f'halves of the root cause and {advice} recommendations. File it where your section leader reads '
      'it: c3t notes --file ~/ir-capstone/report.md')
PY
