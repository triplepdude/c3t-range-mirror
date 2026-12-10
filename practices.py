#!/usr/bin/env python3
"""Change the season plan without hand-editing schedule.py and hoping.

    python3 practices.py list
    python3 practices.py move 21SEP 22SEP
    python3 practices.py swap 21SEP 23SEP
    python3 practices.py add 16SEP --topic "Linux CLI" --lead LeaderB --slug linux-cli
    python3 practices.py add 30MAR --topic "Cloud" --kind lab --id sp27-cloud --lab cloud
    python3 practices.py remove 16SEP
    python3 practices.py lead 21SEP LeaderC

THIS IS NOT HOW A PRACTICE IS MOVED ON THE RANGE. That is one command the CIC or the XO runs
on the host, and it needs no checkout and no pull request:

    sudo c3tctl reschedule move 07JAN 08JAN

This file edits the plan in the repository: schedule.py, as a commit. Use it when the season
itself is being redrawn - a lesson added, the order changed for good - and use c3tctl for a
night that has to move.

WHY THIS EXISTS. schedule.py is the source of truth for every practice date, and it has to
be, because the decks, the exercise ids, the HTB windows and the platform's own calendar are
all derived from it. But moving one date by hand means editing a dict literal, remembering
that `day` has to match the new weekday, remembering that `htb` is an index into a list of
windows whose boundaries the date may have just crossed, and then remembering the four
commands that carry the change outward. Every one of those is a step somebody skips at 1700.

So this edits schedule.py in place - preserving its comments, because they are the reasoning -
recomputes what is derived, refuses what is contradictory, and then prints exactly what to run
next and in what order. It never touches the range itself; carrying the change to the platform
is a separate, deliberate act, and it tells you so.

WHAT IT WILL NOT DO. It will not move a date whose practice already holds records, because a
practice with attendance against it is history and history does not move. It cannot see the
database from here, so it warns rather than refuses, and names the check.
"""
import argparse
import datetime as dt
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SCHEDULE = ROOT / 'schedule.py'
MONTHS = {name: index for index, name in enumerate(
    ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC'), 1)}
SHORT = {value: key for key, value in MONTHS.items()}
KINDS = ('intro', 'lesson', 'reassessment', 'review', 'workshop', 'lab', 'session')


def season_year(month):
    """The year a month with no year means: the one this season has practices in.

    The calendar runs September to May, so 21SEP is 2026 and 07JAN is 2027 whatever the
    date is today. A month the season does not use falls in whichever year is nearer.
    """
    _, found = entries()
    years = sorted({when.year for _, _, when in found if when.month == month})
    if len(years) == 1:
        return years[0]
    first, last = found[0][2], found[-1][2]
    return first.year if month >= first.month else last.year


def parse_date(text, default_year=None):
    """Accept 21SEP, 21SEP2026, 2026-09-21 or 21sep26. The same spellings c3tctl takes."""
    text = text.strip()
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        pass
    match = re.fullmatch(r'(\d{1,2})([A-Za-z]{3})(\d{2}|\d{4})?', text)
    if not match:
        raise SystemExit(f'practices: not a date I understand: {text!r}. '
                         'Try 21SEP, 21SEP2026 or 2026-09-21.')
    day, month, year = match.groups()
    if month.upper() not in MONTHS:
        raise SystemExit(f'practices: no month called {month!r}')
    if year is None:
        year = default_year or season_year(MONTHS[month.upper()])
    elif len(year) == 2:
        year = 2000 + int(year)
    return dt.date(int(year), MONTHS[month.upper()], int(day))


def short(date):
    return f'{date.day:02d}{SHORT[date.month]}'


def entries():
    """Every DAYS entry, as (line number, text, parsed date). Source order, which is date order."""
    lines = SCHEDULE.read_text().splitlines()
    found = []
    for number, line in enumerate(lines):
        match = re.search(r'dict\(date="(\d{4}-\d{2}-\d{2})"', line)
        if match:
            found.append((number, line, dt.date.fromisoformat(match.group(1))))
    if not found:
        raise SystemExit('practices: no DAYS entries found in schedule.py')
    return lines, found


def field(line, name):
    match = re.search(rf'\b{name}=("([^"]*)"|None|True|False|\d+)', line)
    return None if not match else (match.group(2) if match.group(2) is not None else match.group(1))


def windows():
    """The HTB window boundaries, so a moved date lands in the right one."""
    from schedule import BASELINE, HTB_WINDOWS
    spans = []
    for index, (label, _) in enumerate(HTB_WINDOWS):
        start, end = label.split('-')
        # The year of the practices that already point at the window. The labels carry none.
        year = min((int(day['date'][:4]) for day in BASELINE if day.get('htb') == index),
                   default=int(BASELINE[0]['date'][:4]))
        opens = dt.date(year, MONTHS[start[2:]], int(start[:2]))
        closes = dt.date(year, MONTHS[end[2:]], int(end[:2]))
        spans.append((index, label, opens, closes))
    return spans


def window_for(date):
    for index, label, opens, closes in windows():
        if opens <= date <= closes:
            return index, label
    return None, None


def rewrite(lines, changed, note):
    """Write schedule.py back with DAYS in date order, and say what moved."""
    _, found = entries()
    first = found[0][0]
    others = [line for number, line in enumerate(lines)
              if number not in {n for n, _, _ in found}]
    ordered = sorted(changed, key=lambda item: item[2])
    body = lines[:first] + [line for _, line, _ in ordered] + lines[found[-1][0] + 1:]
    SCHEDULE.write_text('\n'.join(body) + '\n')
    print(note)


def reindex(line, date):
    """Put the weekday and the HTB window index back in step with the date."""
    line = re.sub(r'date="\d{4}-\d{2}-\d{2}"', f'date="{date.isoformat()}"', line)
    line = re.sub(r'day="[A-Za-z]{3}"', f'day="{date.strftime("%a")}"', line)
    index, label = window_for(date)
    # Only a practice that has an HTB window can be outside one. The spring's do not.
    if re.search(r'\bhtb=\d+', line):
        if index is None:
            print(f'  ! {short(date)} falls outside every HTB window; leaving htb as it was.',
                  file=sys.stderr)
        else:
            line = re.sub(r'\bhtb=\d+', f'htb={index}', line)
    return line, label


def find_entry(found, date):
    for number, line, when in found:
        if when == date:
            return number, line, when
    raise SystemExit(f'practices: no practice on {short(date)}. `practices.py list` shows them all.')


def command_list(args):
    _, found = entries()
    print(f'{len(found)} practice dates\n')
    for _, line, date in found:
        index, label = window_for(date)
        topic = field(line, 'topic') or ''
        lead = field(line, 'leader') or '-'
        slug = field(line, 'slug') or field(line, 'lab') or ''
        kind = field(line, 'kind') or ''
        print(f'  {short(date)}  {date.strftime("%a")}  {kind:<12} {topic:<32} '
              f'{lead:<9} {label or "-":<12} {slug}')


def command_move(args):
    lines, found = entries()
    source, target = parse_date(args.source), parse_date(args.target)
    number, line, _ = find_entry(found, source)
    if any(when == target for _, _, when in found):
        raise SystemExit(f'practices: there is already a practice on {short(target)}. '
                         'Use swap, or move that one first.')
    moved, label = reindex(line, target)
    changed = [(n, moved if n == number else l, target if n == number else w)
               for n, l, w in found]
    rewrite(lines, changed, f'Moved {field(line, "topic")} from {short(source)} '
                            f'({source.strftime("%a")}) to {short(target)} ({target.strftime("%a")}).')
    aftermath(field(line, 'slug'), source, target, label)


def command_swap(args):
    lines, found = entries()
    first, second = parse_date(args.first), parse_date(args.second)
    number_a, line_a, _ = find_entry(found, first)
    number_b, line_b, _ = find_entry(found, second)
    new_a, _ = reindex(line_a, second)
    new_b, _ = reindex(line_b, first)
    changed = []
    for n, l, w in found:
        if n == number_a:
            changed.append((n, new_a, second))
        elif n == number_b:
            changed.append((n, new_b, first))
        else:
            changed.append((n, l, w))
    rewrite(lines, changed,
            f'Swapped {field(line_a, "topic")} ({short(first)}) with '
            f'{field(line_b, "topic")} ({short(second)}).')
    aftermath(None, first, second, None)


def command_add(args):
    lines, found = entries()
    date = parse_date(args.date)
    if any(when == date for _, _, when in found):
        raise SystemExit(f'practices: there is already a practice on {short(date)}.')
    if args.kind == 'lesson' and not args.slug:
        raise SystemExit('practices: a lesson needs --slug, naming content/<slug>.py')
    if args.slug and not (ROOT / 'content' / f'{args.slug}.py').exists():
        print(f'  ! content/{args.slug}.py does not exist yet. Write it before `make`.',
              file=sys.stderr)
    spring = args.kind in ('lab', 'session')
    if spring and not args.id:
        raise SystemExit('practices: a lab or a session needs --id, a permanent name with no '
                         'date in it, such as sp27-cloud')
    if args.kind == 'lab' and not args.lab:
        raise SystemExit('practices: a lab night needs --lab, naming labs/<lab>/')
    if args.lab and not (ROOT / 'labs' / args.lab / 'lab.yml').exists():
        print(f'  ! labs/{args.lab}/lab.yml does not exist yet. Write it before `make check`.',
              file=sys.stderr)
    if args.id and any(field(line, 'id') == args.id for _, line, _ in found):
        raise SystemExit(f'practices: there is already a practice called {args.id}.')
    index, label = window_for(date)
    parts = [f'date="{date.isoformat()}"']
    if args.id:
        parts.append(f'id="{args.id}"')
    parts += [f'kind="{args.kind}"', f'day="{date.strftime("%a")}"', f'topic="{args.topic}"',
              f'leader="{args.lead}"' if args.lead else 'leader=None']
    if args.slug:
        parts.append(f'slug="{args.slug}"')
    if args.lab:
        parts.append(f'lab="{args.lab}"')
    if not spring:
        parts.append(f'htb={index if index is not None else 0}')
    if args.special:
        parts.append(f'special="{args.special}"')
    line = '    dict(' + ', '.join(parts) + '),'
    rewrite(lines, found + [(10 ** 6, line, date)],
            f'Added {args.topic} on {short(date)} ({date.strftime("%a")})'
            + (f', HTB window {label}.' if label and not spring else '.'))
    aftermath(args.slug, None, date, label)


def command_remove(args):
    lines, found = entries()
    date = parse_date(args.date)
    number, line, _ = find_entry(found, date)
    rewrite(lines, [item for item in found if item[0] != number],
            f'Removed {field(line, "topic")} from {short(date)}.')
    print('\n  The practice row on the range is NOT removed by this. If it was ever deployed:')
    print('    sudo c3tctl retire --exercise '
          + (field(line, 'id') or f'{date.isoformat()}-{field(line, "slug") or "<slug>"}'))
    aftermath(None, date, None, None)


def command_lead(args):
    lines, found = entries()
    date = parse_date(args.date)
    number, line, _ = find_entry(found, date)
    updated = re.sub(r'leader=(?:"[^"]*"|None)', f'leader="{args.who}"', line)
    rewrite(lines, [(n, updated if n == number else l, w) for n, l, w in found],
            f'{field(line, "topic")} on {short(date)} is now led by {args.who}.')
    print('\n  Next: make  (the deck carries the lead\'s name)')


def aftermath(slug, source, target, label):
    """The four steps that carry a calendar change outward, in the order they must happen."""
    print('\n  Carry it outward, in this order:')
    print('    make check                     the calendar, every lab and every section plan still validate')
    print('    make export                    new PE drafts and the platform seed')
    print('    make                           rebuild the decks')
    if slug:
        print(f'    {"":30} content/{slug}.py has to exist for that to work')
    print('    git commit && git push         a fall exercise also needs its c3t-exercises pull request')
    print('    sudo c3tctl upgrade --from .   the range takes the new plan, and reloads the calendar')
    if target:
        print(f'    sudo c3tctl deploy --date {short(target)}    stage it; the 0300 timer does this the night before')
    if source:
        print(f'\n  Check first that {short(source)} holds no records - moving a practice that has '
              'attendance\n  against it moves history. The range refuses to retire one that does:')
        print('    sudo c3tctl report --date ' + short(source))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='practices.py', description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True, metavar='COMMAND')

    sub.add_parser('list', help='every practice date, its lesson, lead and HTB window')

    move = sub.add_parser('move', help='move one practice to a different date')
    move.add_argument('source', metavar='FROM')
    move.add_argument('target', metavar='TO')

    swap = sub.add_parser('swap', help='exchange the dates of two practices')
    swap.add_argument('first', metavar='DATE')
    swap.add_argument('second', metavar='DATE')

    add = sub.add_parser('add', help='add a practice date')
    add.add_argument('date', metavar='DATE')
    add.add_argument('--topic', required=True)
    add.add_argument('--lead')
    add.add_argument('--slug', help='content/<slug>.py, required for a lesson')
    add.add_argument('--kind', choices=KINDS, default='lesson')
    add.add_argument('--id', help='a permanent name with no date in it, required for a lab or a session')
    add.add_argument('--lab', help='labs/<lab>/, required for a lab night')
    add.add_argument('--special', help='the specials.py key, for a non-lesson day')

    remove = sub.add_parser('remove', help='remove a practice date')
    remove.add_argument('date', metavar='DATE')

    lead = sub.add_parser('lead', help='change who leads a practice')
    lead.add_argument('date', metavar='DATE')
    lead.add_argument('who')

    args = parser.parse_args(argv)
    {'list': command_list, 'move': command_move, 'swap': command_swap, 'add': command_add,
     'remove': command_remove, 'lead': command_lead}[args.command](args)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
