"""The calendar: the season as planned, the ledger of what moved, and the command that moves it."""
import argparse
import contextlib
import datetime as dt
import importlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'deploy/host'))

import calendarledger
import schedule


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


admin = module('host_admin_calendar_tests', ROOT / 'deploy/host/admin.py')
reschedule = module('host_reschedule_tests', ROOT / 'deploy/host/reschedule.py')

SEASON = [
    dict(date='2027-01-05', id='sp-kickoff', kind='lab', day='Tue', topic='Kickoff', leader=None, lab='range-check'),
    dict(date='2027-01-07', id='sp-pcap', kind='lab', day='Thu', topic='PCAP Analysis', leader=None, lab='pcap-analysis'),
    dict(date='2027-01-12', id='sp-logs', kind='lab', day='Tue', topic='Log Analysis', leader=None, lab='log-analysis'),
    dict(date='2027-01-15', id='sp-hotwash', kind='session', day='Fri', topic='Hotwash', leader=None),
]


def ids(day):
    return day['id']


class TheSeasonAsPlanned(unittest.TestCase):
    def test_every_practice_has_one_date_one_id_and_the_weekday_it_says(self):
        dates = [day['date'] for day in schedule.BASELINE]
        self.assertEqual(len(dates), len(set(dates)), 'two practices planned for one date')
        names = [schedule.practice_id(day) for day in schedule.BASELINE]
        self.assertEqual(len(names), len(set(names)))
        for day in schedule.BASELINE:
            with self.subTest(date=day['date']):
                self.assertEqual(dt.date.fromisoformat(day['date']).strftime('%a'), day['day'])

    def test_a_spring_practice_is_named_without_its_date_and_a_fall_one_keeps_the_name_it_was_filed_under(self):
        spring = [day for day in schedule.BASELINE if day['kind'] in ('lab', 'session')]
        self.assertTrue(spring)
        for day in spring:
            with self.subTest(date=day['date']):
                self.assertNotIn(day['date'], day['id'])
                self.assertRegex(day['id'], r'^[a-z0-9][a-z0-9-]{0,119}$')   # what the API accepts
        fall = next(day for day in schedule.BASELINE if day['date'] == '2026-09-21')
        self.assertEqual(schedule.practice_id(fall), '2026-09-21-networking')

    def test_every_lab_night_names_a_lab_and_every_session_says_what_it_is_for(self):
        for day in schedule.BASELINE:
            if day['kind'] == 'lab':
                self.assertRegex(day.get('lab') or '', r'^[a-z0-9][a-z0-9-]*$', day['date'])
            if day['kind'] == 'session':
                self.assertIn(day['id'], schedule.NOTES, day['date'])

    def test_a_deck_is_built_for_the_fall_kinds_and_for_nothing_in_the_spring(self):
        self.assertTrue(all(schedule.has_deck(day) for day in schedule.BASELINE if day['date'] < '2027'))
        self.assertFalse(any(schedule.has_deck(day) for day in schedule.BASELINE
                             if day['kind'] in ('lab', 'session')))


class TheLedger(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'calendar.json'

    def record(self, **change):
        return calendarledger.record(change, self.path)

    def calendar(self):
        return calendarledger.apply(SEASON, calendarledger.load(self.path), ids=ids)

    def test_no_file_is_the_season_as_planned(self):
        self.assertEqual([day['date'] for day in self.calendar()], [day['date'] for day in SEASON])

    def test_a_move_changes_the_date_and_the_weekday_and_nothing_else(self):
        self.record(id='sp-pcap', date='2027-01-08', was='2027-01-07', by='xo')
        moved = next(day for day in self.calendar() if day['id'] == 'sp-pcap')
        self.assertEqual((moved['date'], moved['day'], moved['planned']), ('2027-01-08', 'Fri', '2027-01-07'))
        self.assertEqual((moved['topic'], moved['lab']), ('PCAP Analysis', 'pcap-analysis'))
        self.assertEqual(SEASON[1]['date'], '2027-01-07', 'apply must not edit the plan it was handed')

    def test_the_calendar_stays_in_date_order_after_a_move(self):
        self.record(id='sp-kickoff', date='2027-01-13', by='xo')
        self.assertEqual([day['id'] for day in self.calendar()], ['sp-pcap', 'sp-logs', 'sp-kickoff', 'sp-hotwash'])

    def test_the_newest_change_wins_and_moving_back_is_how_a_move_is_undone(self):
        self.record(id='sp-pcap', date='2027-01-08', by='xo')
        self.record(id='sp-pcap', date='2027-01-07', by='xo')
        back = next(day for day in self.calendar() if day['id'] == 'sp-pcap')
        self.assertEqual(back['date'], '2027-01-07')
        self.assertNotIn('planned', back, 'a practice back on its planned date has not moved')
        self.assertEqual(len(calendarledger.load(self.path)), 2, 'the ledger is a record; nothing is deleted')

    def test_a_cancelled_practice_leaves_the_calendar_and_comes_back(self):
        self.record(id='sp-hotwash', cancelled=True, by='cic')
        self.assertNotIn('sp-hotwash', [day['id'] for day in self.calendar()])
        self.assertEqual([day['id'] for day in calendarledger.cancelled(SEASON, calendarledger.load(self.path), ids=ids)],
                         ['sp-hotwash'])
        self.record(id='sp-hotwash', cancelled=False, by='cic')
        self.assertIn('sp-hotwash', [day['id'] for day in self.calendar()])

    def test_a_lead_can_be_named_and_cleared(self):
        self.record(id='sp-logs', leader='LeaderC', by='xo')
        self.assertEqual(next(d for d in self.calendar() if d['id'] == 'sp-logs')['leader'], 'LeaderC')
        self.record(id='sp-logs', leader=None, by='xo')
        self.assertIsNone(next(d for d in self.calendar() if d['id'] == 'sp-logs')['leader'])

    def test_a_change_for_a_practice_the_season_no_longer_has_is_ignored(self):
        self.record(id='sp-gone', date='2027-02-02', by='xo')
        self.assertEqual(len(self.calendar()), len(SEASON))

    def test_a_ledger_that_does_not_parse_is_an_error_and_not_an_empty_calendar(self):
        self.path.write_text('{"changes": [')
        with self.assertRaises(calendarledger.LedgerError):
            calendarledger.load(self.path)

    def test_a_change_has_to_say_what_it_changes_and_a_date_has_to_be_one(self):
        with self.assertRaises(calendarledger.LedgerError):
            self.record(id='sp-pcap', by='xo')
        with self.assertRaises(ValueError):
            self.record(id='sp-pcap', date='next thursday')
        self.assertFalse(self.path.exists(), 'a refused change must not be written')

    def test_what_is_written_is_private_and_stamped(self):
        entry = self.record(id='sp-pcap', date='2027-01-08', by='xo', reason='weather')
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIn('at', entry)
        self.assertEqual(json.loads(self.path.read_text())['changes'][0]['reason'], 'weather')

    def test_a_file_this_account_may_not_read_is_no_changes(self):
        # The ledger is root's. A deck built from a checkout, and every test here, runs as
        # somebody else and has to see the season as planned rather than fail.
        with patch.object(Path, 'read_text', side_effect=PermissionError):
            self.assertEqual(calendarledger.load(self.path), [])


class ADateWithNoYear(unittest.TestCase):
    """07JAN typed in December is next month, not eleven months ago."""

    def at(self, today, text):
        return admin.date_arg(text, today=dt.date(*today))

    def test_it_means_the_nearest_such_date(self):
        for today, text, expected in (
                ((2026, 12, 10), '07JAN', (2027, 1, 7)),
                ((2026, 12, 10), '21SEP', (2026, 9, 21)),
                ((2027, 1, 20), '21SEP', (2026, 9, 21)),
                ((2027, 1, 20), '04MAY', (2027, 5, 4)),
                ((2026, 9, 16), '16SEP', (2026, 9, 16)),
                ((2027, 2, 1), '29FEB', (2028, 2, 29))):
            with self.subTest(today=today, text=text):
                self.assertEqual(tuple(self.at(today, text).timetuple()[:3]), expected)

    def test_a_year_that_was_typed_is_the_year_that_is_meant(self):
        self.assertEqual(self.at((2026, 12, 10), '07JAN26'), dt.date(2026, 1, 7))
        self.assertEqual(self.at((2026, 12, 10), '2026-01-07'), dt.date(2026, 1, 7))


class Range:
    """What the reschedule command talks to: the API, the ledger and the staged files."""

    def __init__(self, test):
        self.test = test
        self.folder = Path(tempfile.mkdtemp())
        test.addCleanup(lambda: __import__('shutil').rmtree(self.folder, ignore_errors=True))
        self.ledger = self.folder / 'calendar.json'
        self.calls, self.synced, self.refuse = [], 0, None
        self.deployed = set()
        self.boards, self.plans = [], []

    def request(self, path, data=None, runner=False):
        self.calls.append((path, data))
        if path == '/internal/practices/move':
            if self.refuse:
                raise RuntimeError(self.refuse)
            return {'moved': [{'id': m['id'], 'lesson': m['id'], 'from': self.dates[m['id']], 'to': m['date'],
                               'deployed': m['id'] in self.deployed} for m in data['moves']],
                    'boards_retired': list(self.boards), 'plans_filed': list(self.plans),
                    'dry_run': bool(data.get('dry_run')),
                    'definitions': {m['id']: {'date': m['date'], 'opens': m['date'] + 'T16:30:00-05:00',
                                              'closes': m['date'] + 'T23:59:00-05:00'}
                                    for m in data['moves'] if m['id'] in self.deployed}}
        return {}

    def calendar(self):
        changes = calendarledger.load(self.ledger)
        days = calendarledger.apply(SEASON, changes, ids=ids)
        self.dates = {day['id']: day['date'] for day in days}
        return days, [dict(day) for day in SEASON], calendarledger.cancelled(SEASON, changes, ids=ids), changes

    def sync(self):
        self.synced += 1
        return {}, {}

    def run(self, action, **fields):
        args = argparse.Namespace(action=action, reason='', dry_run=False, all=False, json=False, **fields)
        out = io.StringIO()
        with patch.object(reschedule, 'request', self.request), \
                patch.object(reschedule, 'calendar', self.calendar), \
                patch.object(reschedule, 'sync', self.sync), \
                patch.object(reschedule, 'DATA', self.folder), \
                patch.object(reschedule, 'old_deck', lambda date: False), \
                patch.object(reschedule, 'today', lambda: dt.date(2026, 12, 10)), \
                patch.dict(os.environ, {'C3T_CALENDAR_LEDGER': str(self.ledger), 'SUDO_USER': 'x.officer'}), \
                contextlib.redirect_stdout(out):
            reschedule.main(args)
        return out.getvalue()

    def moves(self, dry=False):
        return [data for path, data in self.calls
                if path == '/internal/practices/move' and bool(data.get('dry_run')) == dry]


class MovingAPractice(unittest.TestCase):
    def setUp(self):
        self.range = Range(self)

    def date_of(self, practice):
        return next(day['date'] for day in self.range.calendar()[0] if day['id'] == practice)

    def test_a_move_asks_first_then_writes_the_ledger_then_moves_then_reloads(self):
        said = self.range.run('move', what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 8))
        self.assertEqual(self.date_of('sp-pcap'), '2027-01-08')
        self.assertEqual(len(self.range.moves(dry=True)), 1, 'the questions are asked before anything is written')
        self.assertEqual(self.range.moves()[0]['moves'], [{'id': 'sp-pcap', 'date': '2027-01-08'}])
        self.assertEqual(self.range.moves()[0]['by'], 'x.officer')
        self.assertGreaterEqual(self.range.synced, 2, 'seeded before, so the row exists; and after')
        self.assertIn('Thu 07 JAN  ->  Fri 08 JAN', said)
        self.assertIn('Nothing here tells the team', said)

    def test_a_practice_can_be_named_by_its_id(self):
        self.range.run('move', what='sp-logs', to=dt.date(2027, 1, 13))
        self.assertEqual(self.date_of('sp-logs'), '2027-01-13')

    def test_a_dry_run_changes_nothing(self):
        args = dict(what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 8))
        ns = argparse.Namespace(action='move', reason='', dry_run=True, **args)
        with patch.object(reschedule, 'request', self.range.request), \
                patch.object(reschedule, 'calendar', self.range.calendar), \
                patch.object(reschedule, 'sync', self.range.sync), \
                patch.object(reschedule, 'today', lambda: dt.date(2026, 12, 10)), \
                patch.dict(os.environ, {'C3T_CALENDAR_LEDGER': str(self.range.ledger)}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            reschedule.main(ns)
        self.assertFalse(self.range.ledger.exists())
        self.assertEqual(self.range.moves(), [])
        self.assertIn('Nothing changed', out.getvalue())

    def test_a_date_that_is_taken_is_refused_and_the_refusal_names_swap(self):
        with self.assertRaisesRegex(ValueError, 'reschedule swap 2027-01-07 2027-01-12'):
            self.range.run('move', what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 12))
        self.assertFalse(self.range.ledger.exists())

    def test_a_date_with_no_practice_names_the_nearest_ones(self):
        with self.assertRaisesRegex(ValueError, 'no practice on Wed 06 JAN.*Kickoff.*PCAP Analysis'):
            self.range.run('move', what=dt.date(2027, 1, 6), to=dt.date(2027, 1, 8))

    def test_a_refusal_from_the_database_leaves_the_calendar_where_it_was(self):
        # The dry run passes and the real call is refused: somebody logged in between the two.
        answers = iter([None, '/internal/practices/move: HTTP 409: {"detail":"sp-pcap holds 1 attendance_events."}'])
        answer = self.range.request

        def request(path, data=None, runner=False):
            if path == '/internal/practices/move':
                refusal = next(answers)
                if refusal:
                    raise RuntimeError(refusal)
            return answer(path, data, runner)
        # ... and what reaches the person is the sentence, not a path and a status code.
        with patch.object(self.range, 'request', request), \
                self.assertRaisesRegex(ValueError, r'^sp-pcap holds 1 attendance_events\.$'):
            self.range.run('move', what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 8))
        self.assertEqual(self.date_of('sp-pcap'), '2027-01-07')
        changes = calendarledger.load(self.range.ledger)
        self.assertEqual(len(changes), 2, 'the ledger says what happened rather than forgetting it')

    def test_a_night_that_has_passed_is_refused_before_anything_is_asked(self):
        with patch.object(reschedule, 'today', lambda: dt.date(2027, 1, 10)):
            args = argparse.Namespace(action='move', reason='', dry_run=False,
                                      what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 20))
            with patch.object(reschedule, 'request', self.range.request), \
                    patch.object(reschedule, 'calendar', self.range.calendar), \
                    patch.object(reschedule, 'sync', self.range.sync), \
                    patch.dict(os.environ, {'C3T_CALENDAR_LEDGER': str(self.range.ledger)}), \
                    self.assertRaisesRegex(ValueError, 'which has passed'):
                reschedule.main(args)
        self.assertEqual(self.range.moves(dry=True), [])

    def test_a_swap_is_one_request_carrying_both(self):
        self.range.run('swap', first=dt.date(2027, 1, 7), second=dt.date(2027, 1, 12))
        self.assertEqual((self.date_of('sp-pcap'), self.date_of('sp-logs')), ('2027-01-12', '2027-01-07'))
        self.assertEqual(len(self.range.moves()), 1)
        self.assertEqual(len(self.range.moves()[0]['moves']), 2)

    def test_undo_goes_back_to_where_the_last_move_came_from(self):
        self.range.run('move', what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 8))
        self.range.run('undo', what=dt.date(2027, 1, 8))
        self.assertEqual(self.date_of('sp-pcap'), '2027-01-07')
        with self.assertRaisesRegex(ValueError, 'nothing to undo'):
            self.range.run('undo', what=dt.date(2027, 1, 12))

    def test_a_staged_lab_is_rewritten_to_the_new_date(self):
        import yaml
        staged = self.range.folder / 'exercises/exercises/sp-pcap'
        staged.mkdir(parents=True)
        (staged / 'exercise.yml').write_text(yaml.safe_dump(
            {'id': 'sp-pcap', 'date': '2027-01-07', 'opens': '2027-01-07T16:30:00-05:00',
             'closes': '2027-01-07T23:59:00-05:00', 'tasks': [{'id': 1}]}))
        self.range.deployed.add('sp-pcap')
        self.range.run('move', what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 8))
        after = yaml.safe_load((staged / 'exercise.yml').read_text())
        self.assertEqual((after['date'], after['opens'][:10], after['closes'][:10]),
                         ('2027-01-08', '2027-01-08', '2027-01-08'))
        self.assertEqual(after['tasks'], [{'id': 1}], 'only the three scheduling fields change')

    def test_a_board_for_the_old_date_is_unstaged_and_a_filed_plan_is_named(self):
        board = self.range.folder / 'exercises/section-2027-01-07-gold'
        board.mkdir(parents=True)
        self.range.boards = ['section-2027-01-07-gold']
        self.range.plans = [{'date': '2027-01-07', 'section': 'gold', 'state': 'submitted'}]
        said = self.range.run('move', what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 8))
        self.assertFalse(board.exists())
        self.assertIn('gold filed a section plan for Thu 07 JAN', said)
        self.assertIn('c3t plan', said)

    def test_a_lead_is_a_name_and_none_clears_it(self):
        self.range.run('lead', what=dt.date(2027, 1, 12), who='LeaderC')
        self.assertEqual(next(d for d in self.range.calendar()[0] if d['id'] == 'sp-logs')['leader'], 'LeaderC')
        self.range.run('lead', what=dt.date(2027, 1, 12), who='none')
        self.assertIsNone(next(d for d in self.range.calendar()[0] if d['id'] == 'sp-logs')['leader'])
        with self.assertRaises(ValueError):
            self.range.run('lead', what=dt.date(2027, 1, 12), who='$(reboot)')

    def test_cancel_takes_a_practice_off_and_restore_puts_it_back(self):
        said = self.range.run('cancel', what=dt.date(2027, 1, 15))
        self.assertNotIn('sp-hotwash', [d['id'] for d in self.range.calendar()[0]])
        self.assertIn('reschedule restore sp-hotwash', said)
        self.range.run('restore', what='sp-hotwash', to=None)
        self.assertEqual(self.date_of('sp-hotwash'), '2027-01-15')

    def test_restore_onto_a_date_since_taken_asks_for_another(self):
        self.range.run('cancel', what=dt.date(2027, 1, 15))
        self.range.run('move', what=dt.date(2027, 1, 12), to=dt.date(2027, 1, 15))
        with self.assertRaisesRegex(ValueError, 'now has Log Analysis'):
            self.range.run('restore', what='sp-hotwash', to=None)
        self.range.run('restore', what='sp-hotwash', to=dt.date(2027, 1, 19))
        self.assertEqual(self.date_of('sp-hotwash'), '2027-01-19')

    def test_the_listing_shows_what_moved_and_from_where(self):
        self.range.run('move', what=dt.date(2027, 1, 7), to=dt.date(2027, 1, 8))
        said = self.range.run('list')
        self.assertIn('was Thu 07 JAN', said)
        self.assertIn('Thu 07 JAN  ->  Fri 08 JAN', said)
        self.assertIn('x.officer', said)


if __name__ == '__main__':
    unittest.main()
