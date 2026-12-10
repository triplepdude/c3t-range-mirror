"""The changes the CIC and the XO have made to the calendar on this range.

WHY THIS EXISTS. schedule.py is the season as it was planned, and it lives in a repository.
A practice that has to move because of a storm, a parade or a duty day used to mean editing
that file, rebuilding, opening a pull request to rename the exercise, upgrading the range and
then running three more commands in the right order. That is an afternoon, for a decision
that takes one sentence, and the people who make the decision are not the people with the
repository open.

So a move made on the range is written here instead: one small file beside the rest of the
range's configuration. schedule.py reads it when it is imported and hands every caller the
calendar as it stands tonight, which is why nothing else in the tree had to learn that a
practice can move.

    sudo c3tctl reschedule move 07JAN 08JAN       writes one entry here
    sudo c3tctl reschedule undo sp27-pcap-analysis  writes the entry that reverses it

WHAT IT HOLDS. A list, oldest first, never rewritten. Each entry names a practice by its
permanent id and says what changed: its date, who leads it, or that it is cancelled. The
newest entry for a field wins. An entry that sets a practice back to the date schedule.py
gives it is how a move is undone; nothing is ever deleted, so the file is also the record of
who moved what and when.

WHERE IT IS. /etc/c3t/calendar.json, root-owned like the rest of that directory, and inside
the secrets archive every snapshot takes. A checkout on a laptop has no such file and sees
the season as planned, which is what somebody editing schedule.py wants to see.
"""
import datetime as dt
import json
import os
from pathlib import Path

DEFAULT_PATH = '/etc/c3t/calendar.json'
# A change may set these and nothing else. Anything else in an entry is who and when.
SETTABLE = ('date', 'leader', 'cancelled')


class LedgerError(ValueError):
    """The ledger is unreadable as a ledger, or a change does not make sense."""


def path():
    """Where the ledger is. Read each time, so a test can point it somewhere else."""
    return Path(os.environ.get('C3T_CALENDAR_LEDGER', DEFAULT_PATH))


def load(where=None):
    """Every change, oldest first. No file, or one this account may not read, is no changes.

    A file that exists and does not parse is an error, not an empty calendar: quietly putting
    every practice back where the season plan had it is how a room ends up empty.
    """
    where = Path(where) if where else path()
    try:
        text = where.read_text(encoding='utf-8')
    except (FileNotFoundError, PermissionError, NotADirectoryError):
        return []
    try:
        changes = json.loads(text).get('changes')
    except (ValueError, AttributeError) as exc:
        raise LedgerError(f'{where} is not a calendar ledger: {exc}') from exc
    if not isinstance(changes, list) or not all(isinstance(c, dict) and c.get('id') for c in changes):
        raise LedgerError(f'{where} is not a calendar ledger: every change names a practice id')
    return changes


def settled(changes):
    """{practice id: {field: newest value}} across the whole ledger."""
    state = {}
    for change in changes:
        entry = state.setdefault(change['id'], {})
        for field in SETTABLE:
            if field in change:
                entry[field] = change[field]
    return state


def apply(days, changes=None, ids=None):
    """The calendar as it stands: `days` with every change applied, in date order.

    `ids` maps each day to its permanent id and defaults to schedule.practice_id. A cancelled
    practice is left out; cancelled() below lists them. A change naming an id the season no
    longer has is ignored, because a ledger outlives the plan it was written against.
    """
    if ids is None:
        from schedule import practice_id as ids
    state = settled(load() if changes is None else changes)
    result = []
    for day in days:
        entry = state.get(ids(day), {})
        if entry.get('cancelled'):
            continue
        moved = dict(day)
        # The id is fixed here, from the planned date, before the date can move. A fall
        # practice is named after its date, and a move must not rename it.
        moved.setdefault('id', ids(day))
        if entry.get('date') and entry['date'] != day['date']:
            when = dt.date.fromisoformat(entry['date'])
            moved['date'], moved['day'] = when.isoformat(), when.strftime('%a')
            moved['planned'] = day['date']
        if 'leader' in entry:
            moved['leader'] = entry['leader'] or None
        result.append(moved)
    return sorted(result, key=lambda day: day['date'])


def cancelled(days, changes=None, ids=None):
    """The practices the ledger has cancelled, as the season planned them."""
    if ids is None:
        from schedule import practice_id as ids
    state = settled(load() if changes is None else changes)
    return [dict(day, id=ids(day)) for day in days if state.get(ids(day), {}).get('cancelled')]


def record(change, where=None, now=None):
    """Append one change and return it as written. Root only, and atomic.

    The whole file is rewritten beside itself and renamed into place, so a reader never sees
    half of it and a crash leaves the old ledger rather than a short one.
    """
    if not change.get('id') or not set(change) & set(SETTABLE):
        raise LedgerError('A change names a practice id and sets a date, a leader or cancelled')
    if 'date' in change:
        dt.date.fromisoformat(str(change['date']))
    where = Path(where) if where else path()
    entry = dict(change)
    entry['at'] = (now or dt.datetime.now().astimezone()).isoformat(timespec='seconds')
    changes = load(where) + [entry]
    body = json.dumps({'version': 1, 'changes': changes}, indent=2) + '\n'
    temporary = where.with_name(where.name + '.new')
    where.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(body)
    os.replace(temporary, where)
    return entry
