"""Move a practice on the range, in one command, with everything that belongs to it.

    sudo c3tctl reschedule                       the calendar from today, and what has moved
    sudo c3tctl reschedule move 07JAN 08JAN      that night's practice, to another date
    sudo c3tctl reschedule swap 07JAN 12JAN      two practices exchange dates
    sudo c3tctl reschedule lead 07JAN Surname    who leads it
    sudo c3tctl reschedule cancel 21JAN          take a practice off the calendar
    sudo c3tctl reschedule restore sp27-osint    put a cancelled one back
    sudo c3tctl reschedule undo 08JAN            back to where it was before its last move

WHY THIS EXISTS. Moving a practice used to be an edit to schedule.py in a checkout, a rebuild,
a pull request renaming the exercise, an upgrade of the range and three more commands in the
right order - an afternoon, for a decision the CIC or the XO makes in a sentence when a storm
closes post. The people who decide are not the people with the repository open, so in
practice a date did not move: the lesson was skipped.

WHAT ONE MOVE DOES, in this order, and nothing is changed until the first three have passed:

  1. asks the calendar    the practice exists, has not happened, and its new date is free
  2. asks the database    nobody has a record against it: no login in its window, no
                          hand-in, no started box. A night that happened does not move
  3. asks about boards    a Drill Board compiled for the old date that somebody has worked on
                          stops the move; one nobody has touched is retired with it
  4. writes the ledger    /etc/c3t/calendar.json, which schedule.py applies on import, so the
                          login card, the decks and `c3tctl deploy` all see the new date
  5. moves the practice   the row, its attendance window, and the window its exercise opens
                          and closes in if that is already deployed. The id never changes
  6. reloads the calendar the same seed `c3tctl schedule sync` loads
  7. restages             the staged copy of a deployed exercise is rewritten to match

A practice keeps its id, so its lab, its number in `c3t exercises` and anything a cadet wrote
down go with it. Section plans do not: a plan is filed for a date. The command names any that
were filed for the old date so their Section Leaders can refile.
"""
import datetime as dt
import importlib
import json
import os
from pathlib import Path
import shutil
import sys

from common import DATA, SOURCE, atomic_write, request, run, tint

MONTHS = ('JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP', 'OCT', 'NOV', 'DEC')


def short(value):
    """07 JAN, or 07 JAN 2028 when it is not this season's year."""
    date = value if isinstance(value, dt.date) else dt.date.fromisoformat(str(value))
    return f'{date.strftime("%a")} {date.day:02d} {MONTHS[date.month - 1]}'


def today():
    """Today, as a function, so a test can say what day it is."""
    return dt.date.today()


def calendar():
    """(the calendar as it stands, the season as planned, the cancelled), read fresh.

    Read again on every call rather than taken from `schedule.DAYS`, which was worked out
    when the module was imported: this command writes the ledger and then has to see what it
    wrote.
    """
    sys.path.insert(0, str(SOURCE))
    import calendarledger
    import schedule
    baseline = [dict(day) for day in schedule.BASELINE]
    changes = calendarledger.load()
    return (calendarledger.apply(baseline, changes, ids=schedule.practice_id), baseline,
            calendarledger.cancelled(baseline, changes, ids=schedule.practice_id), changes)


def who():
    return os.getenv('SUDO_USER') or os.getenv('USER') or 'root'


def ask(path, data):
    """Ask the API, and hand a refusal back as the sentence it was written as.

    A refusal here is the answer somebody needs - "that night holds 4 attendance_events" -
    and common.request reports it as a path, a status code and a line of JSON.
    """
    try:
        return request(path, data)
    except RuntimeError as exc:
        text = str(exc)
        if ': HTTP 4' in text and '{' in text:
            try:
                detail = json.loads(text[text.index('{'):]).get('detail')
            except ValueError:
                detail = None
            if detail:
                raise ValueError(str(detail)) from None
        raise


def find(days, what, verb='move'):
    """The practice somebody means by a date or by an id."""
    if isinstance(what, dt.date):
        hits = [day for day in days if day['date'] == what.isoformat()]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise ValueError(f'{short(what)} holds {len(hits)} practices; name one by its id: '
                             + ', '.join(day['id'] for day in hits))
        near = sorted(days, key=lambda day: abs((dt.date.fromisoformat(day['date']) - what).days))[:3]
        raise ValueError(f'There is no practice on {short(what)} to {verb}. The nearest: '
                         + '; '.join(f"{short(day['date'])} {day['topic']}"
                                     for day in sorted(near, key=lambda day: day['date'])))
    hits = [day for day in days if day['id'] == what]
    if not hits:
        raise ValueError(f'There is no practice called {what}. `sudo c3tctl reschedule` lists them.')
    return hits[0]


def what_arg(value):
    """A date the way the team writes it, or a practice id."""
    import admin
    import argparse
    try:
        return admin.date_arg(value)
    except argparse.ArgumentTypeError:
        if any(day['id'] == value for day in calendar()[1]):
            return value
        raise argparse.ArgumentTypeError(
            f'{value!r} is neither a date nor a practice id. Use 07JAN, 2027-01-07, or an id '
            'from `sudo c3tctl reschedule`.') from None


def sync():
    """Load the calendar as it stands into the database. What `c3tctl schedule sync` runs."""
    seedfile = SOURCE / 'out/range/platform-seed.json'
    run([SOURCE / '.venv/bin/python', SOURCE / 'export_lessons.py', '--out', SOURCE / 'out/range'],
        capture_output=True)
    seed = json.loads(seedfile.read_text())
    practices = request('/internal/practices', {'practices': seed['practices']})
    windows = request('/internal/async-load', {key: seed[key] for key in ('windows', 'assignments', 'targets')})
    return practices, windows


def restage(definitions):
    """Rewrite the staged copy of each moved exercise so the runner and the database agree.

    The runner reads a staged exercise from disk and takes its closing time from there; the
    API reads it from the database. A move that changed only one would leave `c3t start`
    refusing a lab the API says is open.
    """
    import yaml
    written = []
    for practice_id, definition in (definitions or {}).items():
        folder = DATA / 'exercises/exercises' / practice_id
        manifest = folder / 'exercise.yml'
        if not manifest.is_file() or manifest.is_symlink():
            continue
        staged = yaml.safe_load(manifest.read_text())
        for field in ('date', 'opens', 'closes'):
            staged[field] = definition[field]
        mode = manifest.stat().st_mode & 0o777
        atomic_write(manifest, yaml.safe_dump(staged, sort_keys=False, allow_unicode=False, width=110),
                     mode=mode)
        written.append(practice_id)
    return written


def unstage(board_ids):
    """Remove what was staged for a Drill Board the database no longer has."""
    for board in board_ids or []:
        folder = DATA / 'exercises' / board
        if folder.is_dir() and not folder.is_symlink() and board.startswith('section-'):
            shutil.rmtree(folder, ignore_errors=True)


def old_deck(date):
    """Take a deck off the web when its date no longer has a practice. Never fatal."""
    try:
        import admin
        days = calendar()[0]
        if any(day['date'] == str(date) for day in days):
            return False
        gone = False
        for deck in sorted(admin.DECKS.glob(f'{date}-*.pptx')):
            admin.retire_deck(deck)
            gone = True
        if gone:
            built = json.loads(admin.DECK_MANIFEST.read_text())
            built.pop(str(date), None)
            atomic_write(admin.DECK_MANIFEST, json.dumps(built, indent=2, sort_keys=True), mode=0o644)
            admin.deck_index()
        return gone
    except Exception as exc:                                       # noqa: BLE001
        print(f'  !! the deck published for {date} was not removed: {exc}', file=sys.stderr)
        return False


def say_moved(result, reason):
    for move in result['moved']:
        print(f"  moved       {move['lesson']}   {short(move['from'])}  ->  {short(move['to'])}"
              + ('   (its lab is staged and moved with it)' if move['deployed'] else ''))
    for board in result.get('boards_retired') or []:
        print(f'  retired     {board}, compiled for the old date and not yet used')
    plans = result.get('plans_filed') or []
    if plans:
        by_date = {}
        for plan in plans:
            by_date.setdefault(plan['date'], []).append(plan['section'])
        for date, sections in sorted(by_date.items()):
            print(f"  plans       {', '.join(sections)} filed a section plan for {short(date)}. A plan is "
                  'filed for a date and stays with it:')
            print('              those Section Leaders refile for the new date with `c3t plan`.')
    if reason:
        print(f'  because     {reason}')


def apply_moves(pairs, reason, dry_run):
    """Carry out moves [(day, new date)], all or none. Returns the API's answer."""
    import calendarledger
    payload = {'moves': [{'id': day['id'], 'date': target.isoformat()} for day, target in pairs],
               'by': who(), 'reason': reason or ''}
    for day, target in pairs:
        if dt.date.fromisoformat(day['date']) < today():
            raise ValueError(f"{day['topic']} was on {short(day['date'])}, which has passed. "
                             'A night that has happened does not move.')
        if target < today():
            raise ValueError(f'{short(target)} has passed; a practice cannot be moved into it.')
    check = ask('/internal/practices/move', dict(payload, dry_run=True))
    if dry_run:
        return check
    written = []
    try:
        for day, target in pairs:
            written.append((day, calendarledger.record(
                {'id': day['id'], 'date': target.isoformat(), 'was': day['date'],
                 'by': who(), 'reason': reason or ''})))
        result = ask('/internal/practices/move', payload)
    except Exception:
        # Put the ledger back the way it was, by saying so, rather than by deleting lines:
        # the file is a record and is never rewritten.
        for day, _ in written:
            calendarledger.record({'id': day['id'], 'date': day['date'], 'was': 'a move that failed',
                                   'by': who(), 'reason': 'the move was refused; date restored'})
        raise
    sync()
    restage(result.get('definitions'))
    unstage(result.get('boards_retired'))
    for day, _ in pairs:
        old_deck(day['date'])
    return result


def ensure_seeded():
    """The database has to know the calendar before a practice in it can move."""
    try:
        sync()
    except Exception as exc:                                       # noqa: BLE001
        raise ValueError(f'The calendar could not be loaded into the database first: {exc}') from exc


def after(pairs):
    """What the range does next by itself, and the one thing only a person can do."""
    now = today()
    soon = [target for _, target in pairs if 0 <= (target - now).days <= 1]
    for target in soon:
        # The 0300 timer stages tomorrow's lab; a practice moved onto today or tomorrow after
        # that has to be staged now or it is not there at 1630.
        try:
            import admin
            print(f'  staging     {short(target)} is within a day, so its lab is staged now')
            admin.deploy(target)
        except Exception as exc:                                   # noqa: BLE001
            print(f'  !! staging {target} failed: {exc}\n     sudo c3tctl deploy --date {target}',
                  file=sys.stderr)
    print('\n  The login card, `c3t exercises` and the dashboard show the new date from now.')
    print('  Nothing here tells the team. That is yours.')


def move(args):
    days, _, _, _ = calendar()
    day = find(days, args.what)
    target = args.to
    if target.isoformat() == day['date']:
        raise ValueError(f"{day['topic']} is already on {short(target)}.")
    taken = [other for other in days if other['date'] == target.isoformat() and other['id'] != day['id']]
    if taken:
        raise ValueError(f"{short(target)} already has {taken[0]['topic']}. To exchange the two: "
                         f"sudo c3tctl reschedule swap {day['date']} {target.isoformat()}")
    ensure_seeded()
    result = apply_moves([(day, target)], args.reason, args.dry_run)
    if args.dry_run:
        print(f"Nothing changed. This would move {day['topic']} from {short(day['date'])} to {short(target)}:")
        say_moved(result, args.reason)
        return result
    say_moved(result, args.reason)
    after([(day, target)])
    return result


def swap(args):
    days, _, _, _ = calendar()
    first, second = find(days, args.first, 'swap'), find(days, args.second, 'swap')
    if first['id'] == second['id']:
        raise ValueError('Those are the same practice.')
    ensure_seeded()
    pairs = [(first, dt.date.fromisoformat(second['date'])), (second, dt.date.fromisoformat(first['date']))]
    result = apply_moves(pairs, args.reason, args.dry_run)
    if args.dry_run:
        print('Nothing changed. This would exchange:')
    say_moved(result, args.reason)
    if not args.dry_run:
        after(pairs)
    return result


def undo(args):
    days, _, _, changes = calendar()
    day = find(days, args.what, 'undo')
    moves = [change for change in changes if change['id'] == day['id'] and 'date' in change]
    if not moves or not moves[-1].get('was') or moves[-1]['date'] != day['date']:
        raise ValueError(f"{day['topic']} has not been moved, so there is nothing to undo.")
    try:
        back = dt.date.fromisoformat(moves[-1]['was'])
    except ValueError:
        raise ValueError(f"{day['topic']} was put back after a move that failed; there is "
                         'nothing further to undo.') from None
    args.what, args.to = day['id'], back
    if not args.reason:
        args.reason = f"undoing the move of {moves[-1].get('at', '')[:10]}"
    return move(args)


def lead(args):
    import calendarledger
    days, _, _, _ = calendar()
    day = find(days, args.what, 'name a lead for')
    name = ' '.join(args.who.split())
    if not name or len(name) > 40 or not all(c.isalnum() or c in " .'-" for c in name):
        raise ValueError('A lead is a name: letters, spaces, full stops, hyphens and apostrophes.')
    cleared = name.lower() in ('none', 'tbd', '-')
    calendarledger.record({'id': day['id'], 'leader': None if cleared else name, 'by': who()})
    sync()
    print(f"  lead        {day['topic']} on {short(day['date'])}: "
          + ('nobody named' if cleared else name))


def cancel(args):
    import calendarledger
    days, _, _, _ = calendar()
    day = find(days, args.what, 'cancel')
    if dt.date.fromisoformat(day['date']) < today():
        raise ValueError(f"{day['topic']} was on {short(day['date'])}, which has passed.")
    ensure_seeded()
    # Asked of the same endpoint a move asks, as a move to a date nobody will use, because
    # the questions are the same ones: does anybody hold a record, has a board been worked.
    far = dt.date(dt.date.fromisoformat(day['date']).year + 5, 12, 31)
    check = ask('/internal/practices/move',
                {'moves': [{'id': day['id'], 'date': far.isoformat()}], 'dry_run': True})
    if args.dry_run:
        print(f"Nothing changed. This would take {day['topic']} off {short(day['date'])}.")
        return check
    calendarledger.record({'id': day['id'], 'cancelled': True, 'by': who(), 'reason': args.reason or ''})
    try:
        for board in check.get('boards_retired') or []:
            request('/internal/retire-exercise', {'id': board, 'actor': who()})
        if check['moved'][0]['deployed']:
            request('/internal/retire-exercise', {'id': day['id'], 'actor': who()})
            staged = DATA / 'exercises/exercises' / day['id']
            if staged.is_dir() and not staged.is_symlink():
                run(['chmod', '-R', 'u+w', staged], check=False)
                shutil.rmtree(staged, ignore_errors=True)
        sync()
    except Exception:
        calendarledger.record({'id': day['id'], 'cancelled': False, 'by': who(),
                               'reason': 'the cancellation was refused; practice restored'})
        raise
    unstage(check.get('boards_retired'))
    old_deck(day['date'])
    print(f"  cancelled   {day['topic']}, {short(day['date'])}"
          + (f'\n  because     {args.reason}' if args.reason else ''))
    print(f"  to put it back: sudo c3tctl reschedule restore {day['id']}")
    print('\n  Nothing here tells the team. That is yours.')
    return check


def restore(args):
    import calendarledger
    days, _, gone, _ = calendar()
    hits = [day for day in gone if day['id'] == args.what or day['date'] == str(args.what)]
    if not hits:
        raise ValueError('That practice is not cancelled. Cancelled now: '
                         + (', '.join(f"{day['id']} ({day['topic']})" for day in gone) or 'none'))
    day = hits[0]
    settled = calendarledger.settled(calendarledger.load()).get(day['id'], {})
    date = args.to or dt.date.fromisoformat(settled.get('date') or day['date'])
    if date < today():
        raise ValueError(f"{day['topic']} would come back on {short(date)}, which has passed. "
                         f"Name a date: sudo c3tctl reschedule restore {day['id']} 30MAR")
    taken = [other for other in days if other['date'] == date.isoformat()]
    if taken:
        raise ValueError(f"{short(date)} now has {taken[0]['topic']}. Name another date: "
                         f"sudo c3tctl reschedule restore {day['id']} 30MAR")
    calendarledger.record({'id': day['id'], 'cancelled': False, 'date': date.isoformat(),
                           'by': who(), 'reason': args.reason or ''})
    sync()
    print(f"  restored    {day['topic']} on {short(date)}")


def listing(args):
    """The calendar from today, and every change made to it on this range."""
    days, baseline, gone, changes = calendar()
    now = today().isoformat()
    shown = days if args.all else [day for day in days if day['date'] >= now]
    if args.json:
        print(json.dumps({'calendar': shown, 'cancelled': gone, 'changes': changes}, indent=2, default=str))
        return
    planned = {day.get('id') or '': day for day in baseline}
    print(tint('  THE CALENDAR', 'heading') + ('' if args.all else ', from today'))
    if not shown:
        print('  No practice left this season.')
    width = max((len(day['topic']) for day in shown), default=10)
    for day in shown:
        moved = f"   was {short(day['planned'])}" if day.get('planned') else ''
        what = day.get('lab') or day.get('slug') or ''
        print(f"  {short(day['date'])} {day['date'][:4]}  {day['topic']:<{width}}  {day['kind']:<8} "
              f"{(day.get('leader') or '-'):<10} {what}" + tint(moved, 'warn'))
    if gone:
        print('\n  ' + tint('CANCELLED', 'heading'))
        for day in gone:
            print(f"  {short(day['date'])}  {day['topic']}   sudo c3tctl reschedule restore {day['id']}")
    recent = [change for change in changes if 'date' in change or 'cancelled' in change][-8:]
    if recent:
        print('\n  ' + tint('CHANGED ON THIS RANGE', 'heading') + ', newest last')
        names = {(day.get('id')): day['topic'] for day in days + gone}
        for change in recent:
            name = names.get(change['id'], change['id'])
            if change.get('cancelled'):
                did = 'cancelled'
            elif 'date' in change:
                was = change.get('was') or ''
                try:
                    was = short(was)
                except ValueError:
                    pass
                did = f"{was}  ->  {short(change['date'])}"
            else:
                did = 'restored'
            print(f"  {change.get('at', '')[:10]}  {name}: {did}   by {change.get('by', '?')}"
                  + (f"   ({change['reason']})" if change.get('reason') else ''))
    print('\n  move     sudo c3tctl reschedule move 07JAN 08JAN --reason "..."')
    print('  swap     sudo c3tctl reschedule swap 07JAN 12JAN')
    print('  lead     sudo c3tctl reschedule lead 07JAN Surname')
    del planned


ACTIONS = {'list': listing, 'move': move, 'swap': swap, 'lead': lead, 'cancel': cancel,
           'restore': restore, 'undo': undo}


def main(args):
    return ACTIONS[args.action or 'list'](args)
