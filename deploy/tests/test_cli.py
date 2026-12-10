"""The range CLI: the screens, and the promise that every flag still works without one."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'deploy/app'))

import tui                                                            # noqa: E402
import cli                                                            # noqa: E402


class FakeScreen:
    """A terminal that types what the test tells it to.

    The real one owns termios and the cursor, neither of which exists under pytest. This
    keeps the screen logic itself under test rather than mocking it away: the key handling,
    the touched/untouched bookkeeping and the excused-needs-a-reason refusal are all real.
    """

    keys = []
    answers = []
    painted = []

    def __enter__(self):
        FakeScreen.painted = []
        return self

    def __exit__(self, *exc):
        return False

    def rows(self):
        return 40

    def paint(self, lines):
        FakeScreen.painted = lines

    def done(self):
        pass

    def key(self):
        return FakeScreen.keys.pop(0)

    def ask(self, label, default=''):
        return FakeScreen.answers.pop(0) if FakeScreen.answers else default


def drive(keys, answers=()):
    FakeScreen.keys = list(keys)
    FakeScreen.answers = list(answers)
    return patch.object(tui, 'Screen', FakeScreen)


ROSTER = [
    {'uid': 'a.one', 'name': 'Cadet One', 'first_seen': '2026-09-21T17:02:11-04:00',
     'guest': False, 'confirmed': None},
    {'uid': 'b.two', 'name': 'Cadet Two', 'first_seen': None, 'guest': False, 'confirmed': None},
    {'uid': 'c.three', 'name': 'Cadet Three', 'first_seen': None, 'guest': False,
     'confirmed': {'status': 'excused', 'reason': 'SAMI', 'evidence_default': False}},
]


class InteractionPolicyTests(unittest.TestCase):
    """When a screen may be drawn at all. When in doubt it may not."""

    def on_a_terminal(self, **environment):
        """tui.usable() as a real terminal would see it, which pytest's captured streams are not."""
        import types
        tty = types.SimpleNamespace(isatty=lambda: True)
        with patch.dict(os.environ, {'TERM': 'xterm', **environment}), \
             patch.object(tui, 'sys', types.SimpleNamespace(stdin=tty, stdout=tty)):
            if 'C3T_NO_TUI' not in environment:
                os.environ.pop('C3T_NO_TUI', None)
            return tui.usable()

    def test_not_a_terminal_is_never_interactive(self):
        self.assertFalse(tui.usable())          # pytest captures stdout; this is the real check

    def test_a_terminal_is_unless_it_is_dumb_or_was_told_not_to_be(self):
        self.assertTrue(self.on_a_terminal())
        self.assertFalse(self.on_a_terminal(C3T_NO_TUI='1'))
        self.assertFalse(self.on_a_terminal(TERM='dumb'))

    def test_json_and_plain_opt_out_even_on_a_terminal(self):
        args = cli.parser().parse_args(['--json', 'roster'])
        with patch.object(tui, 'usable', return_value=True):
            self.assertFalse(cli.screens_on(args))
            self.assertFalse(cli.screens_on(cli.parser().parse_args(['--plain', 'roster'])))
            self.assertTrue(cli.screens_on(cli.parser().parse_args(['roster'])))


class ViewportTests(unittest.TestCase):
    def test_a_short_list_is_shown_whole(self):
        self.assertEqual(tui.viewport(4, 0, 10), (0, 4))

    def test_a_long_list_keeps_the_cursor_inside(self):
        for cursor in range(40):
            top, bottom = tui.viewport(40, cursor, 7)
            self.assertTrue(top <= cursor < bottom, (cursor, top, bottom))
            self.assertEqual(bottom - top, 7)
            self.assertLessEqual(bottom, 40)

    def test_clock_survives_whatever_the_api_called_a_timestamp(self):
        self.assertEqual(tui.clock('2026-09-21T17:02:11-04:00'), '17:02')
        # Postgres prints a fraction without its trailing zeros, and 3.10 reads three digits
        # or six: one first-seen time in ten came out as "2026-".
        self.assertEqual(tui.clock('2026-09-21 21:02:11.5+00'), '17:02')
        self.assertEqual(tui.clock('2026-09-21T21:02:11.72222+00:00'), '17:02')
        self.assertEqual(tui.clock(None), '-')

    def test_timestamps_land_on_the_teams_clock_not_the_containers(self):
        """Every container on this range runs UTC. A cadet who walked in at 1702 read as
        2102 on the attendance screen, which looks like somebody who never came."""
        self.assertEqual(tui.clock('2026-09-21T21:02:11+00:00'), '17:02')
        self.assertEqual(tui.clock('2026-09-21 21:02:11+00'), '17:02')     # as Postgres writes it
        self.assertEqual(tui.clock('2026-09-21T21:02:11Z'), '17:02')
        self.assertEqual(tui.stamp('2026-09-21T21:02:11+00:00'), '2026-09-21 17:02')

    def test_an_unparseable_timestamp_never_takes_the_screen_down(self):
        self.assertIsInstance(tui.clock('not a time'), str)
        self.assertEqual(tui.stamp(''), '')


class TerminalSizeTests(unittest.TestCase):
    def test_a_terminal_that_reports_no_size_still_gets_a_usable_screen(self):
        """Python 3.10's shutil hands back a literal zero instead of the fallback, and a
        zero collapsed every list to three visible rows."""
        import shutil as shutil_module
        with patch.object(tui, 'termios'), patch.object(tui, 'tty'), \
             patch.object(shutil_module, 'get_terminal_size',
                          return_value=os.terminal_size((0, 0))):
            screen = tui.Screen()
            self.assertGreaterEqual(screen.rows(), 10)


class NumberShortcutTests(unittest.TestCase):
    """A number picks a row. On a short list it acts on the first digit."""

    def test_a_single_digit_settles_when_no_longer_number_could_be_valid(self):
        typed = tui.Digits(8)
        self.assertEqual(typed.press('3'), (2, True))

    def test_a_longer_list_waits_for_the_second_digit(self):
        typed = tui.Digits(25)
        self.assertEqual(typed.press('1'), (0, False))     # moves to 1, still open
        self.assertEqual(typed.press('2'), (11, True))     # 12, and no 12x exists
        self.assertEqual(typed.pending, '')

    def test_a_number_past_the_end_is_dropped_rather_than_obeyed(self):
        typed = tui.Digits(4)
        self.assertEqual(typed.press('9'), (None, True))
        self.assertEqual(typed.press('0'), (None, True))

    def test_a_number_picks_straight_out_of_a_menu(self):
        with drive(['2']):
            self.assertEqual(tui.choose('pick', ['one', 'two', 'three']), 1)

    def test_a_number_jumps_to_a_cadet_on_the_attendance_screen(self):
        with drive(['2', 'a', 's']):                       # jump to b.two, mark absent, save
            decided = tui.attendance(ROSTER, 'ATTENDANCE')
        self.assertEqual(decided['b.two']['status'], 'absent')


class AttendanceScreenTests(unittest.TestCase):
    def test_only_rows_a_human_touched_come_back(self):
        """The whole point. A row nobody touched is left to login evidence, so a later run
        can still correct the cadet who walked in at 1710."""
        with drive(['s']):
            decided = tui.attendance(ROSTER, 'ATTENDANCE')
        self.assertEqual(decided, {'c.three': {'status': 'excused', 'reason': 'SAMI'}})

    def test_stepping_the_status_makes_it_a_decision(self):
        # The cursor starts on a.one, who logged in and so starts at present. One step right
        # is late, which is the one the pair of keys exists for; one step left wraps to absent.
        for key, status in (('l', 'late'), (tui.RIGHT, 'late'), ('h', 'absent'), (tui.LEFT, 'absent')):
            with self.subTest(key=key), drive([key, 's']):
                self.assertEqual(tui.attendance(ROSTER, 'ATTENDANCE')['a.one'], {'status': status})

    def test_excused_without_a_reason_refuses_to_save(self):
        with drive(['x', 's', 'e', 's'], answers=['ACFT retest']):
            decided = tui.attendance(ROSTER, 'ATTENDANCE')
        self.assertEqual(decided['a.one'], {'status': 'excused', 'reason': 'ACFT retest'})

    def test_u_puts_a_row_back_under_login_evidence(self):
        with drive(['a', 'u', 's']):
            decided = tui.attendance(ROSTER, 'ATTENDANCE')
        self.assertNotIn('a.one', decided)

    def test_quitting_records_nothing(self):
        with drive(['a', 'x', 'q']):
            self.assertIsNone(tui.attendance(ROSTER, 'ATTENDANCE'))

    def test_the_default_follows_the_login_evidence(self):
        with drive([tui.DOWN, 'e', 's'], answers=['walked in at 1712']):
            decided = tui.attendance(ROSTER, 'ATTENDANCE')
        self.assertEqual(decided['b.two']['status'], 'absent')   # never seen


class FlagPathTests(unittest.TestCase):
    """Every one of these worked before there were screens and has to keep working."""

    def run_cli(self, argv, sent):
        def fake(path, data=None, query=None):
            sent.append((path, data, query))
            return {'roster': [], 'count': 0, 'confirmed_by': 'sl', 'practice': 'p'}
        with patch.object(cli, 'request', side_effect=fake):
            return cli.main(argv)

    def test_confirm_never_draws_a_screen(self):
        sent = []
        with patch.object(tui, 'usable', return_value=True), \
             patch.object(tui, 'attendance', side_effect=AssertionError('drew a screen')):
            self.run_cli(['roster', 'confirm', '--present', 'a.one'], sent)
        self.assertEqual(sent[0][0], 'roster/confirm')
        self.assertEqual(sent[0][1]['statuses'], {'a.one': {'status': 'present'}})

    def test_late_reaches_the_api(self):
        sent = []
        self.run_cli(['roster', 'confirm', '--late', 'a.one', '--absent', 'b.two'], sent)
        self.assertEqual(sent[0][1]['statuses'],
                         {'b.two': {'status': 'absent'}, 'a.one': {'status': 'late'}})

    def test_excused_still_carries_its_reason(self):
        sent = []
        self.run_cli(['roster', 'confirm', '--excused', 'a.one', 'SAMI'], sent)
        self.assertEqual(sent[0][1]['statuses'], {'a.one': {'status': 'excused', 'reason': 'SAMI'}})

    def test_decision_flags_without_confirm_still_refuse_loudly(self):
        sent = []
        code = self.run_cli(['roster', '--late', 'a.one'], sent)
        self.assertEqual(code, 1)
        self.assertEqual(sent, [])

    def test_review_flags_are_untouched(self):
        sent = []
        with patch.object(tui, 'usable', return_value=True), \
             patch.object(cli, 'sign_off', side_effect=AssertionError('drew a screen')):
            self.run_cli(['review', 'a.one', '--task', '2', '--accept', '--reason', 'saw it'], sent)
        self.assertEqual(sent[0][0], 'review')
        self.assertTrue(sent[0][1]['accepted'])
        self.assertEqual(sent[0][1]['evidence'], 'saw it')


class SignOffTests(unittest.TestCase):
    RECORD = {'progress': {'tasks': [
        {'task_id': 1, 'tier': 'all', 'text': 'first', 'verify': 'manual', 'status': 'not_started'},
        {'task_id': 2, 'tier': 'all', 'text': 'second', 'verify': 'manual', 'status': 'attempted'}]}}

    def test_it_posts_the_task_the_leader_chose(self):
        sent = []

        def fake(path, data=None, query=None):
            sent.append((path, data, query))
            return dict(self.RECORD)
        args = cli.parser().parse_args(['review', 'a.one'])
        with patch.object(cli, 'request', side_effect=fake), \
             patch.object(tui, 'choose', side_effect=[1, 0]), \
             patch.object(tui, 'ask', return_value='explained the flags'):
            cli.sign_off(args, {}, {})
        self.assertEqual(sent[-1][0], 'review')
        self.assertEqual(sent[-1][1]['task_id'], 2)
        self.assertIs(sent[-1][1]['accepted'], True)

    def test_an_empty_rationale_records_nothing(self):
        sent = []

        def fake(path, data=None, query=None):
            sent.append(path)
            return dict(self.RECORD)
        args = cli.parser().parse_args(['review', 'a.one'])
        with patch.object(cli, 'request', side_effect=fake), \
             patch.object(tui, 'choose', side_effect=[0, 1]), \
             patch.object(tui, 'ask', return_value=''):
            cli.sign_off(args, {}, {})
        self.assertEqual(sent, ['review'])              # the read, and no write

    def test_backing_out_of_the_task_list_just_shows_the_record(self):
        args = cli.parser().parse_args(['review', 'a.one'])
        with patch.object(cli, 'request', return_value=dict(self.RECORD)), \
             patch.object(tui, 'choose', return_value=None):
            self.assertIn('progress', cli.sign_off(args, {}, {}))


class MenuTests(unittest.TestCase):
    def test_a_menu_choice_is_a_command_line_somebody_could_type(self):
        args = cli.parser().parse_args([])
        self.assertEqual(cli.build_argv(['start'], args), ['start'])
        with patch.object(tui, 'ask', side_effect=['3', 'flag{x}']):
            self.assertEqual(cli.build_argv('submit', args), ['submit', '3', 'flag{x}'])

    def test_the_named_instrument_is_carried_into_every_choice(self):
        args = cli.parser().parse_args(['--exercise', 'section-2026-09-21-black'])
        self.assertEqual(cli.build_argv(['roster'], args),
                         ['--exercise', 'section-2026-09-21-black', 'roster'])

    def test_an_abandoned_prompt_runs_nothing(self):
        args = cli.parser().parse_args([])
        with patch.object(tui, 'ask', side_effect=['', '']):
            self.assertIsNone(cli.build_argv('submit', args))


class BriefClearing(unittest.TestCase):
    """The brief is clearable from the menu, not only from a flag.

    A brief is computed and never stored, so clearing one cannot mean deleting a row - it
    means acknowledging that exact item until it changes. The flag was the easy half; this
    is the screen somebody is actually looking at when they decide they have read something
    and are not going to act on it tonight.
    """

    PAYLOAD = ('{"at": "2026-09-13T01:00:00", "hidden": 0, "items": ['
               '{"urgency": "now", "kind": "merge", "summary": "c3t-roster #7 waits on you",'
               ' "detail": "CI green", "do": "sudo c3tctl approve c3t-roster 7"},'
               '{"urgency": "later", "kind": "watch", "summary": "2 AI lookups this week",'
               ' "detail": "a.cadet", "do": ""}]}')

    def setUp(self):
        self.ran = []

    def fake_ctl(self, argv, *rest, **kwargs):
        self.ran.append(list(argv))
        class Result:
            stdout = BriefClearing.PAYLOAD
            stderr = ''
        return Result()

    def args(self):
        return cli.parser().parse_args([])

    def test_numbers_every_item_across_urgency_groups(self):
        out = io.StringIO()
        with patch.object(cli, 'ctl', self.fake_ctl), drive(keys=['q']), redirect_stdout(out):
            cli.show_brief(self.args())
        self.assertEqual(self.ran[0], ['brief', '--json'])
        # Numbering runs across the groups, so the number a person reads is the number
        # --clear takes. Two items in two different groups means 1 and 2, not 1 and 1.
        printed = out.getvalue()
        self.assertIn('1. c3t-roster #7 waits on you', printed)
        self.assertIn('2. 2 AI lookups this week', printed)

    def test_clearing_one_passes_the_number_through(self):
        with patch.object(cli, 'ctl', self.fake_ctl), patch.object(tui, 'usable', return_value=True), \
             drive(keys=['2', '2']):
            cli.show_brief(self.args())
        # First 2 picks "Clear one"; second 2 picks the second item off the list of items.
        self.assertIn(['brief', '--clear', '2'], self.ran)

    def test_clearing_everything_asks_first(self):
        with patch.object(cli, 'ctl', self.fake_ctl), patch.object(tui, 'usable', return_value=True), \
             drive(keys=['4', '2']):
            cli.show_brief(self.args())
        # confirm() is a two-option choose, so 1 is no and 2 is yes.
        self.assertIn(['brief', '--clear'], self.ran)

    def test_declining_the_confirm_clears_nothing(self):
        with patch.object(cli, 'ctl', self.fake_ctl), patch.object(tui, 'usable', return_value=True), \
             drive(keys=['4', '1']):
            cli.show_brief(self.args())
        self.assertNotIn(['brief', '--clear'], self.ran)

    def test_leaving_it_alone_runs_only_the_read(self):
        with patch.object(cli, 'ctl', self.fake_ctl), patch.object(tui, 'usable', return_value=True), \
             drive(keys=['1']):
            cli.show_brief(self.args())
        self.assertEqual(self.ran, [['brief', '--json']])

    def test_removing_one_is_a_different_flag_from_clearing_it(self):
        with patch.object(cli, 'ctl', self.fake_ctl), patch.object(tui, 'usable', return_value=True), \
             drive(keys=['3', '1']):
            cli.show_brief(self.args())
        # 3 picks "Remove one for good", then 1 picks the first item.
        self.assertIn(['brief', '--remove', '1'], self.ran)
        self.assertNotIn(['brief', '--clear', '1'], self.ran)

    def test_a_non_terminal_still_prints_the_brief_and_offers_nothing(self):
        # --json, --plain, or a pipe. Everything the CLI could do before it could draw, it
        # can still do without drawing - and it must not sit waiting for a keystroke.
        with patch.object(cli, 'ctl', self.fake_ctl), patch.object(tui, 'usable', return_value=False):
            cli.show_brief(self.args())
        self.assertEqual(self.ran, [['brief', '--json']])


class BriefAcknowledgement(unittest.TestCase):
    """attention.acknowledge hides an item until what it says changes."""

    def setUp(self):
        import tempfile
        sys.path.insert(0, str(ROOT / 'deploy/host'))
        import attention
        self.attention = attention
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.original = attention.ACKNOWLEDGED
        attention.ACKNOWLEDGED = Path(self.directory.name) / 'acknowledged.json'
        self.addCleanup(setattr, attention, 'ACKNOWLEDGED', self.original)

    def payload(self, summary='disk is at 80%'):
        return {'at': None, 'items': [self.attention.item('soon', 'platform', summary)]}

    def test_it_comes_back_when_what_it_says_changes(self):
        self.attention.acknowledge(self.payload('disk is at 80%')['items'], by='tester')
        # Same kind, different summary: a different item, so the acknowledgement does not
        # cover it. This is what stops a cleared disk warning hiding a worse one.
        shown, _ = self.attention.visible(self.payload('disk is at 90%'))
        self.assertEqual(len(shown), 1)

    def test_an_expired_acknowledgement_stops_hiding_it(self):
        payload = self.payload()
        self.attention.acknowledge(payload['items'], days=-1, by='tester')
        self.assertEqual(len(self.attention.visible(payload)[0]), 1)


class MenuReadsMachineReadableState(unittest.TestCase):
    """A menu item that parses prose breaks the day somebody rewords the prose.

    This has now happened twice. The demo item grepped `demo status` for the words "is
    enabled", and rewording that sentence turned the item into an error message. The visitor
    item asked for `visitor list` - the human table - and ran json.loads on it, so the parse
    failed every time and the except handler reported all five slots free. That reads as "No
    visitor slot is open" and quietly refuses to close the one that is.

    Both commands have a --json form. These tests assert the menu asks for it.
    """

    def calls_for(self, fn, stdout):
        seen = []

        class Result:
            def __init__(self, text):
                self.stdout = text

        def fake_ctl(args, *rest, **kw):
            seen.append(list(args))
            return Result(stdout)

        with patch.object(cli, 'ctl', fake_ctl):
            return seen, fn()

    def test_the_visitor_menu_asks_for_json(self):
        seen, rows = self.calls_for(cli.visitor_slots, '[{"uid":"visitor01","active":true}]')
        self.assertEqual(seen, [['visitor', 'list', '--json']])
        # The table parsed as JSON used to produce "nothing is open".
        self.assertEqual((rows[0]['uid'], rows[0]['active']), ('visitor01', True))

    def test_unreadable_visitor_state_is_not_reported_as_all_free(self):
        """The old fallback invented five free slots out of a failed parse. 'I cannot tell'
        and 'nothing is open' are different answers and only one of them is honest."""
        _, rows = self.calls_for(cli.visitor_slots, '  VISITOR SLOTS   five permanent slots')
        self.assertIsNone(rows)

    def test_the_demo_menu_asks_for_json(self):
        seen, state = self.calls_for(cli.demo_state, '{"enabled": true}')
        self.assertEqual(seen, [['demo', 'status', '--json']])
        self.assertTrue(state['enabled'])


class LoginCardNeverBreaksALogin(unittest.TestCase):
    """`c3t welcome` runs on the login path, so it is not allowed to fail.

    Every one of these is a way a cadet could have been dropped at a bare prompt - or worse,
    at a Python traceback - on the night something upstream was broken. That is the exact
    failure the card exists to prevent, so it has to hold hardest when the platform does not.
    """

    def card(self, state):
        args = type('Args', (), {'color': 'never'})()
        out = io.StringIO()
        with patch.object(cli, 'request', state), redirect_stdout(out):
            code = cli.welcome(args)
        return code, out.getvalue()

    def test_an_unreachable_platform_still_names_a_command(self):
        for failure in (RuntimeError('Connection refused'), OSError('timed out')):
            with self.subTest(failure=failure):
                def boom(*a, **k):
                    raise failure
                code, printed = self.card(boom)
                self.assertEqual(code, 0, 'the login card must exit 0 even when the API is down')
                self.assertNotIn('Traceback', printed)
                self.assertIn('c3t status', printed, 'a cadet left with no command to type is '
                                                     'the failure this card exists to prevent')

    def test_garbage_from_the_api_does_not_raise(self):
        for payload in ({}, {'account': None, 'practice': None, 'progress': None},
                        {'account': {}, 'practice': {'id': 'x'}, 'progress': {}}):
            with self.subTest(payload=payload):
                code, _ = self.card(lambda *a, **k: payload)
                self.assertEqual(code, 0)

    def test_a_night_with_no_practice_still_says_where_to_go(self):
        code, printed = self.card(lambda *a, **k: {
            'account': {'uid': 'a.cadet', 'section': 'gold'}, 'practice': {}, 'progress': {}})
        self.assertEqual(code, 0)
        self.assertIn('no practice', printed)
        self.assertIn('c3t async', printed)

    def test_it_names_the_work_when_there_is_work(self):
        code, printed = self.card(lambda *a, **k: {
            'account': {'uid': 'a.cadet', 'section': 'gold'},
            'practice': {'id': '2026-09-16-linux-cli', 'lesson': 'Linux CLI', 'date': '2026-09-16'},
            'progress': {'required_complete': 1, 'required_total': 4}, 'attendance': 'present'})
        self.assertEqual(code, 0)
        self.assertIn('1/4', printed)
        self.assertIn('3 still open', printed)
        self.assertIn('c3t tasks', printed)


class TaskListIsReadable(unittest.TestCase):
    """The board a cadet reads. House style is 'do the work; hand in A, B and C'."""

    def test_the_hand_in_seam_is_found_however_it_is_punctuated(self):
        for text, work in (
                ('Find the sudoers file; hand in the path', 'Find the sudoers file'),
                ('Find the sudoers file, hand in the path', 'Find the sudoers file'),
                ('Find the sudoers file: hand in the path', 'Find the sudoers file'),
                ('Find the sudoers file, and hand in the path', 'Find the sudoers file'),
                ('Find the sudoers file, then hand in the path', 'Find the sudoers file')):
            with self.subTest(text=text):
                self.assertEqual(cli.task_parts(text), (work, 'the path'))

    def test_a_text_with_no_seam_is_left_whole(self):
        self.assertEqual(cli.task_parts('Read the flag out of the drill directory'),
                         ('Read the flag out of the drill directory', None))

    def test_a_text_that_opens_with_hand_in_is_not_split_into_nothing(self):
        # Without the word floor this became ('', 'the path'), and the board printed a task
        # with no instruction on it at all.
        work, deliverable = cli.task_parts('Hand in the path')
        self.assertEqual(work, 'Hand in the path')
        self.assertIsNone(deliverable)

    def test_every_status_and_verify_type_renders(self):
        tasks = [{'task_id': n, 'tier': tier, 'text': 'Do a thing; hand in the proof',
                  'verify': verify, 'points': 10, 'required': True, 'status': status,
                  'awarded': 0, 'scored_by_hand': False, 'verifier_error': False}
                 for n, (tier, verify, status) in enumerate(
                     [('all', 'flag', 'complete'), ('grey+', 'answer', 'attempted'),
                      ('gold+', 'script', 'not_started'), ('black', 'artifact', 'not_started'),
                      ('all', 'manual', 'not_started')], start=1)]
        out = io.StringIO()
        with redirect_stdout(out):
            cli.task_table(tasks, 'never')
        printed = out.getvalue()
        for expected in ('c3t submit 2 <answer>', 'c3t check 3', 'c3t upload 4 <file>'):
            self.assertIn(expected, printed, f'the board never told anyone how to hand in: {expected}')

    def test_a_manual_task_names_the_upload_that_files_it_for_review(self):
        # The regression this guards is not cosmetic. Eight of the twelve tasks on 16 SEP were
        # manual; this line named no command; not one cadet submitted anything all night. The
        # API has always accepted an upload against a manual task and files it as awaiting
        # review, so the action existed and the board simply did not mention it.
        tasks = [{'task_id': 7, 'tier': 'all', 'text': 'Do a thing', 'verify': 'manual',
                  'points': 10, 'required': True, 'status': 'not_started', 'awarded': 0,
                  'scored_by_hand': False, 'verifier_error': False}]
        out = io.StringIO()
        with redirect_stdout(out):
            cli.task_table(tasks, 'never')
        self.assertIn('c3t upload 7 <file>', out.getvalue(),
                      'a manual task with no command on it is a dead end for the cadet')

    def test_the_exercise_prefix_survives_into_the_hand_in_hint(self):
        tasks = [{'task_id': 1, 'tier': 'all', 'text': 'Do a thing', 'verify': 'flag',
                  'points': 10, 'required': True, 'status': 'not_started', 'awarded': 0,
                  'scored_by_hand': False, 'verifier_error': False}]
        out = io.StringIO()
        with redirect_stdout(out):
            cli.task_table(tasks, 'never', 'section-2026-09-16-black')
        printed = out.getvalue()
        self.assertIn('c3t --exercise section-2026-09-16-black submit 1 <flag>', printed,
                      'a hint that drops --exercise sends a cadet to the wrong board')


class PastDatesAreArchived(unittest.TestCase):
    """Listings that grow all semester show what is ahead, and keep the rest one flag away."""

    rows = [{'date': '2026-09-11', 'id': 'a'}, {'date': '2026-09-16', 'id': 'b'},
            {'date': '2026-11-15', 'id': 'c'}]

    def test_only_dates_that_have_gone_by_are_folded_away(self):
        out = cli.archive_past({'exercises': list(self.rows), 'today': '2026-09-16'}, 'exercises')
        self.assertEqual([r['id'] for r in out['exercises']], ['b', 'c'],
                         'today is not past and must never be archived')
        self.assertEqual(out['archived'], 1)

    def test_all_keeps_everything_and_reports_nothing_hidden(self):
        out = cli.archive_past({'exercises': list(self.rows), 'today': '2026-11-16'},
                               'exercises', keep_all=True)
        self.assertEqual(len(out['exercises']), 3)
        self.assertEqual(out['archived'], 0, 'a flag that hides nothing must say so, or the '
                                             'footer offers to bring back what is already there')

    def test_a_row_with_no_date_is_not_silently_dropped_as_ancient(self):
        # '' sorts below every real date, so the obvious comparison files a malformed row
        # under "ancient" and the fault disappears from the only screen anyone looks at.
        out = cli.archive_past({'exercises': [{'id': 'x'}], 'today': '2026-09-16'}, 'exercises')
        self.assertEqual(out['archived'], 0)
        self.assertEqual([r['id'] for r in out['exercises']], ['x'],
                         'a row with no date is a data fault and must stay where it is seen')

    def test_an_empty_listing_still_says_how_to_look_back(self):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.display(cli.archive_past({'exercises': list(self.rows), 'today': '2026-12-25'},
                                         'exercises'), 'never')
        printed = out.getvalue()
        self.assertIn('c3t exercises --all', printed,
                      'an empty table with no way back reads as a broken platform')

    def test_the_footer_names_the_command_that_brings_them_back(self):
        for command, key in (('exercises', 'exercises'), ('decks', 'decks')):
            with self.subTest(command=command):
                out = io.StringIO()
                with redirect_stdout(out):
                    cli.archive_note({'archived': 4}, 'never', command)
                self.assertIn(f'c3t {command} --all', out.getvalue())

    def test_nothing_archived_prints_no_footer_at_all(self):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.archive_note({'archived': 0}, 'never', 'decks')
        self.assertEqual(out.getvalue(), '')


class ThmExemptSectionsReadGreen(unittest.TestCase):
    """A section with no TryHackMe licences is not behind; it was never given the chance.

    Before this, `c3t async` printed "[no report] ?% | target not configured" for every cadet
    on a section that had no licences to report against - which is exactly what it prints for
    somebody who simply has not started, on a screen a Section Leader reads to find people
    who have not started.
    """

    def row(self, **over):
        base = {'uid': 'a.cadet', 'section': 'black', 'guest': False, 'assignment': None,
                'htb': {'state': 'not_started'}, 'source': 'none', 'thm': None,
                'thm_path': 'CPTC', 'thm_target': None, 'thm_exempt': False,
                'thm_exempt_reason': None, 'days_left': 20, 'stalled': False}
        base.update(over)
        return {'window': {'id': 'W'}, 'cadets': [base]}

    def shown(self, value):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.display(value, 'never')
        return out.getvalue()

    def test_an_exempt_cadet_says_exempt_and_why(self):
        printed = self.shown(self.row(thm_exempt=True, thm_exempt_reason='no licences'))
        self.assertIn('[exempt]', printed)
        self.assertIn('no licences', printed)
        self.assertNotIn('no report', printed,
                         'an exempt section reading "no report" is the whole bug')
        self.assertNotIn('not configured', printed)

    def test_an_exemption_with_no_reason_still_says_something(self):
        printed = self.shown(self.row(thm_exempt=True))
        self.assertIn('[exempt]', printed)
        self.assertIn('no licence', printed)

    def test_work_actually_done_on_an_exempt_section_is_not_thrown_away(self):
        # One person on black having a licence does not make the section un-exempt, and their
        # reported figure must not vanish because of a policy about everybody else.
        printed = self.shown(self.row(thm_exempt=True, thm_exempt_reason='no licences',
                                      thm={'percent': 60, 'source': 'self'}))
        self.assertIn('reported 60%', printed)

    def test_a_section_that_is_not_exempt_is_untouched(self):
        printed = self.shown(self.row(section='gold', thm_path='WEBEX'))
        self.assertIn('no report', printed)
        self.assertNotIn('exempt', printed)


class TheDatePickerArchivesPastNights(unittest.TestCase):
    """Which half of the calendar survives depends on what the caller is about to do."""

    LISTING = {'today': '2026-09-20', 'exercises': [
        {'id': 'a', 'date': '2026-09-09', 'lesson': 'Intro'},
        {'id': 'b', 'date': '2026-09-16', 'lesson': 'Linux CLI'},
        {'id': 'c', 'date': '2026-09-20', 'lesson': 'Today'},
        {'id': 'd', 'date': '2026-09-21', 'lesson': 'Networking'},
        {'id': 'e', 'date': '2026-09-23', 'lesson': 'HTTP'},
        {'id': 'board', 'date': '2026-09-22', 'lesson': 'Black drills',
         'origin': 'section-plan'},
    ]}

    def offered(self, scope):
        seen = {}
        def choose(prompt, options):
            seen['options'] = options
            return None
        with patch.object(cli, 'request', lambda *a, **k: self.LISTING), \
             patch.object(cli.tui, 'choose', choose):
            cli.practice_date('Which?', scope=scope)
        # option 0 is always the literal "today"; the rest are real dates
        return [date for date, _ in seen['options'][1:]]

    def test_staging_a_night_is_never_offered_one_that_has_gone(self):
        self.assertEqual(self.offered('upcoming'), ['2026-09-20', '2026-09-21', '2026-09-23'])

    def test_marking_and_reporting_get_the_calendar_the_other_way_up(self):
        # Nearest first: the night somebody means is the one that just happened.
        self.assertEqual(self.offered('recent'), ['2026-09-20', '2026-09-16', '2026-09-09'])

    def test_all_still_reaches_everything(self):
        self.assertEqual(len(self.offered('all')), 5)

    def test_a_section_board_is_never_a_date_you_pick(self):
        # Four boards share each practice date; offering them would be the same night
        # listed five times. The board here has a date of its own, so it cannot hide behind
        # the practice it belongs to.
        for scope in ('upcoming', 'recent', 'all'):
            with self.subTest(scope=scope):
                self.assertNotIn('2026-09-22', self.offered(scope))

    def test_a_long_calendar_is_capped_and_says_so(self):
        many = {'today': '2026-09-20', 'exercises': [
            {'id': str(n), 'date': f'2026-1{n // 28}-{n % 28 + 1:02d}', 'lesson': 'L'}
            for n in range(30)]}
        seen = {}
        with patch.object(cli, 'request', lambda *a, **k: many), \
             patch.object(cli.tui, 'choose', lambda p, o: seen.setdefault('o', o) and None):
            cli.practice_date('Which?', scope='upcoming', limit=5)
        labels = [label for label, _ in seen['o']]
        self.assertIn('today', labels[0])
        self.assertTrue(any('more not shown' in label for label in labels),
                        'a truncated picker that does not say so is a picker that lies')

    def test_an_empty_scope_falls_back_to_typing_a_date(self):
        # Every night is behind us and the caller wants an upcoming one: ask, do not
        # present an empty list with only "today" on it.
        past = {'today': '2026-12-31', 'exercises': self.LISTING['exercises']}
        with patch.object(cli, 'request', lambda *a, **k: past), \
             patch.object(cli.tui, 'ask', lambda prompt: '2027-01-04'):
            self.assertEqual(cli.practice_date('Which?', scope='upcoming'), '2027-01-04')


class BoardsFailsLikeEveryOtherCommand(unittest.TestCase):
    """`c3t boards` runs above main's try, so it has to own its failures.

    `welcome` was moved out of the handler and given its own; `boards` was moved out and
    given none, so an unreachable API answered a cadet with a Python traceback instead of
    the [FAIL] line every other read command gives them.
    """

    def test_an_unreachable_api_is_a_fail_line_not_a_traceback(self):
        def down(*a, **k):
            raise RuntimeError('C3T API unavailable: connection refused')
        out, err = io.StringIO(), io.StringIO()
        with patch.object(cli, 'request', down), \
             redirect_stdout(out), patch('sys.stderr', err):
            code = cli.main(['--color', 'never', 'boards'])
        self.assertEqual(code, 1)
        self.assertIn('[FAIL]', err.getvalue())
        self.assertIn('connection refused', err.getvalue())
        self.assertNotIn('Traceback', out.getvalue() + err.getvalue())

    def test_the_board_screen_renders_no_character_a_plain_terminal_cannot_print(self):
        # glyphs() exists to fall back to ASCII; a literal em dash in the same output
        # defeats it, and UnicodeEncodeError is a ValueError that main prints as a codec
        # error over a half-drawn board.
        tasks = [{'task_id': 1, 'tier': 'all', 'text': 'Do a thing', 'verify': 'manual',
                  'points': 10, 'required': True, 'status': 'awaiting_review', 'awarded': 0,
                  'scored_by_hand': False, 'verifier_error': False}]
        out = io.StringIO()
        with redirect_stdout(out):
            cli.task_table(tasks, 'never')
        out.getvalue().encode('ascii')  # raises if anything here is not printable


class ScreensShowLocalTimeAndEveryMarkAwarded(unittest.TestCase):
    """Postgres stores UTC; nobody reading a practice night wants it."""

    def test_every_shape_postgres_and_the_api_actually_write(self):
        # A hand-in made at 1756 during the 1715 block was displayed as 2156: Postgres writes
        # "+00", 3.10's fromisoformat refuses it, and the fallback sliced the string.
        for raw, want in (('2026-09-21 21:56:59.722226+00', '2026-09-21 17:56'),
                          ('2026-09-21 21:56:59.72222+00', '2026-09-21 17:56'),   # a trailing zero dropped
                          ('2026-09-21T21:56:59.5Z', '2026-09-21 17:56'),
                          ('2026-11-02T22:15:00+00:00', '2026-11-02 17:15'),  # EST
                          ('2026-10-14T21:22:00Z', '2026-10-14 17:22'),
                          ('2026-09-21 21:56:59', '2026-09-21 17:56')):       # naive = UTC
            with self.subTest(raw=raw):
                self.assertEqual(cli.local_clock(raw), want)

    def test_something_unparseable_is_shown_rather_than_crashing_the_screen(self):
        self.assertEqual(cli.local_clock('not a time'), 'not a time')
        self.assertEqual(cli.local_clock(None), '')

    def test_a_marked_down_attempt_shows_its_mark_on_its_own_line(self):
        # The summary sums `awarded` whatever the status, so a part mark on a rejected task
        # counted toward the total and appeared nowhere above it.
        tasks = [{'task_id': 1, 'tier': 'all', 'text': 'Do a thing', 'verify': 'manual',
                  'points': 20, 'required': True, 'status': 'attempted', 'awarded': 5,
                  'scored_by_hand': True, 'verifier_error': False}]
        out = io.StringIO()
        with redirect_stdout(out):
            cli.task_table(tasks, 'never')
        printed = out.getvalue()
        row = next(line for line in printed.splitlines() if 'Do a thing' in line)
        self.assertIn('5/20', row, 'the mark that counted was not on the task line')
        self.assertIn('5/20 points', printed, 'and the summary should agree with it')


class CommandMapTests(unittest.TestCase):
    """`c3t help` is what the login card calls "every command".

    argparse listed thirty names in one unreadable line, twice, and then described only the
    four that happened to carry a help string. A cadet sent there to find out what exists
    found a wall, which is the same failure as the night seven of fifteen typed nothing.
    """

    def actions(self):
        p = cli.parser()
        return p._subparsers._group_actions[0]._choices_actions

    def test_every_command_says_what_it_is_for(self):
        undocumented = [a.dest for a in self.actions() if not (a.help or '').strip()]
        self.assertEqual(undocumented, [],
                         'these commands would be invisible in c3t help')

    def test_every_command_is_in_a_group(self):
        grouped = {name for _, names in cli.COMMAND_GROUPS for name in names}
        missing = sorted({a.dest for a in self.actions()} - grouped)
        self.assertEqual(missing, [], 'add these to COMMAND_GROUPS so they are not orphaned')

    def test_the_groups_name_no_command_that_does_not_exist(self):
        real = {a.dest for a in self.actions()}
        for title, names in cli.COMMAND_GROUPS:
            for name in names:
                with self.subTest(group=title, command=name):
                    self.assertIn(name, real)

    def test_help_prints_the_map_rather_than_the_argparse_dump(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            cli.command_map(cli.parser(), 'never')
        printed = buffer.getvalue()
        self.assertIn('C3T COMMANDS', printed)
        for probe in ('c3t status', 'c3t submit', 'c3t drills', 'c3t roster'):
            self.assertIn(probe, printed)
        # The blob argparse prints is one line naming every command at once.
        self.assertNotIn('status,start,tasks', printed)

    def test_the_menu_does_not_print_a_list_over_the_screen(self):
        """Typing c3t used to print twenty-five lines of commands and then draw the
        arrow-key menu on top of them: two interfaces answering the same question."""
        state = {'account': {'roles': []}, 'text': 'tonight', 'nights': []}
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            cli.menu(state, 'never', screens=True)
        printed = buffer.getvalue()
        self.assertNotIn('c3t submit', printed)
        self.assertIn('c3t help', printed)

    def test_without_a_screen_the_menu_prints_the_one_shared_list(self):
        state = {'account': {'roles': []}, 'text': 'tonight', 'nights': []}
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            cli.menu(state, 'never', screens=False)
        printed = buffer.getvalue()
        self.assertIn('C3T COMMANDS', printed)
        # The old hand-kept copy never mentioned these, though the login card calls drills
        # one of the three places to start.
        self.assertIn('c3t drills', printed)
        self.assertIn('c3t boards', printed)


class BrowserLinksLandWhereTheyAreAskedTo(unittest.TestCase):
    """`c3t console` and `c3t desktop` are `c3t web` with a destination.

    The console existed for two weeks with no command that led to it and no link on any
    page. A feature a cadet has to be told the URL of is a feature the range does not have.
    """

    def link(self, command):
        sent = []

        def fake(path, data=None, query=None):
            sent.append(path)
            return {'url': 'https://172.31.1.2/auth/' + 'a' * 43, 'message': 'ignored'}
        out = io.StringIO()
        with patch.object(cli, 'request', side_effect=fake), redirect_stdout(out):
            code = cli.main(['--color', 'never', command])
        return code, sent, out.getvalue()

    def test_each_mints_one_sign_in_link_and_says_where_it_goes(self):
        for command in ('console', 'desktop'):
            code, sent, printed = self.link(command)
            with self.subTest(command=command):
                self.assertEqual(code, 0)
                self.assertEqual(sent, ['web'], 'the same single-use token the dashboard uses')
                self.assertIn('https://172.31.1.2/auth/' + 'a' * 43 + '?next=' + command, printed)
                self.assertIn('single use', printed)

    def test_help_lists_both_under_from_a_browser(self):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(['--color', 'never', 'help'])
        printed = out.getvalue()
        section = printed.split('From a browser', 1)[1]
        self.assertIn('c3t desktop', section)
        self.assertIn('c3t console', section)
        self.assertIn('Burp', section)


class TheLoginCardPointsAtTheDesktop(unittest.TestCase):
    """A feature a cadet has to be told about is one most of them never use.

    On 16 SEP seven of fifteen cadets logged in and typed nothing. The card is the one thing
    every one of them reads, so the half of the range that is not in the terminal gets a
    line on it.
    """

    def card(self, practice):
        args = type('Args', (), {'color': 'never'})()
        out = io.StringIO()
        state = {'account': {'uid': 'a.cadet', 'section': 'red'}, 'practice': practice,
                 'progress': {'required_complete': 0, 'required_total': 4}, 'attendance': 'present'}
        with patch.object(cli, 'request', lambda *a, **k: state), redirect_stdout(out):
            cli.welcome(args)
        return out.getvalue()

    def test_it_is_there_on_a_practice_night_and_on_a_quiet_one(self):
        for practice in ({'id': 'p', 'date': '2027-01-12', 'lesson': 'Linux and the shell'}, {}):
            printed = self.card(practice)
            with self.subTest(practice=bool(practice)):
                self.assertIn('c3t desktop', printed)
                self.assertIn('Burp', printed)

    def test_it_comes_after_start_here_and_does_not_crowd_it(self):
        printed = self.card({'id': 'p', 'date': '2027-01-12', 'lesson': 'Linux and the shell'})
        self.assertLess(printed.index('START HERE'), printed.index('c3t desktop'))
        self.assertLess(printed.index('c3t tasks'), printed.index('c3t desktop'))
        self.assertLessEqual(max(len(line) for line in printed.splitlines()), 80,
                             'the card has to fit a terminal nobody resized')


class NoMenuIsLongerThanNine(unittest.TestCase):
    """A digit acts at once only while no longer number could be meant.

    The manuals promise that pressing a number runs that item. With a tenth entry, 1 has to
    wait to see whether it is going to be 10, and the first item on the cadet menu is the
    one pressed most: Start tonight's exercise.
    """

    def branches(self, nodes, path='c3t'):
        yield path, nodes
        for label, _, action in nodes:
            if isinstance(action, list):
                yield from self.branches(action, f'{path} > {label}')

    def test_every_branch_of_every_menu(self):
        lab_night = {'practice': {'kind': 'lab', 'lab': True}}
        for tree in (cli.cadet_tree(), cli.cadet_tree(lab_night), cli.staff_tree(), cli.admin_tree()):
            for path, nodes in self.branches(tree):
                with self.subTest(menu=path):
                    self.assertLessEqual(len(nodes), 9)

    def test_on_a_lab_night_the_guide_is_where_the_slides_are_on_a_deck_night(self):
        deck = dict((label, action) for label, _, action in cli.cadet_tree()[0][2])
        lab = dict((label, action) for label, _, action in cli.cadet_tree({'practice': {'lab': True}})[0][2])
        self.assertIn('The slides', deck)
        self.assertNotIn('The slides', lab)
        self.assertEqual(lab['The lab guide'], cli.cli_leaf(['lab']))
        self.assertEqual(list(deck).index('The slides'), list(lab).index('The lab guide'),
                         'same place, same key')


LAB_TASKS = [
    {'task_id': 1, 'tier': 'all', 'title': 'Find the evidence', 'text': 'Hand in the check word.',
     'verify': 'answer', 'points': 10, 'required': True, 'status': 'complete', 'awarded': 10,
     'scored_by_hand': False, 'hint': True, 'verifier_error': False},
    {'task_id': 2, 'tier': 'all', 'title': 'Scan your box', 'text': 'Hand in the lower port.',
     'verify': 'answer', 'points': 10, 'required': True, 'status': 'not_started', 'awarded': 0,
     'scored_by_hand': False, 'hint': True, 'verifier_error': False},
    {'task_id': 3, 'tier': 'stretch', 'title': 'Keep the scan', 'text': 'Save the scan, then check it.',
     'verify': 'script', 'points': 20, 'required': False, 'status': 'not_started', 'awarded': 0,
     'scored_by_hand': False, 'hint': False, 'verifier_error': False},
]


class ALabOnTheScreen(unittest.TestCase):
    """One lab for everybody: a core, the rest, and the command that hands each one in."""

    def shown(self, value, exercise=None):
        out = io.StringIO()
        with redirect_stdout(out):
            cli.display(value, 'never', exercise)
        return out.getvalue()

    def test_a_reviewer_reads_the_page_a_cadet_filed_as_a_page(self):
        report = '# Incident report: portal01\n\n## Summary\n\nAn outside client scanned the portal.\n'
        record = {'progress': {'uid': 'a.cadet', 'full_name': 'Cadet, A.', 'section': 'red', 'tasks': LAB_TASKS},
                  'notes': [{'body': report, 'submitted_at': '2027-02-11T18:05:00-05:00'}], 'submissions': []}
        printed = self.shown(record)
        self.assertIn('a.cadet  Cadet, A.', printed)
        self.assertIn('core     complete', printed)
        self.assertIn('Find the evidence', printed)
        self.assertIn('FILED WITH c3t notes   2027-02-11 18:05', printed)
        self.assertIn('    ## Summary\n\n    An outside client scanned the portal.', printed)
        self.assertNotIn('\\n', printed, 'a page printed as JSON has its line breaks written out')
        self.assertNotIn('{', printed)
        nothing = self.shown({**record, 'notes': []})
        self.assertIn('Nothing filed with c3t notes.', nothing)

    def test_the_tasks_read_core_and_stretch_and_carry_their_names(self):
        printed = self.shown({'tasks': LAB_TASKS})
        self.assertIn('CORE', printed)
        self.assertIn('STRETCH', printed)
        self.assertNotIn(' ALL ', printed, 'on a board with no tiers ALL reads as a count')
        self.assertIn('Scan your box', printed)
        self.assertIn('1 core task(s) still open', printed)
        self.assertNotIn('tier', printed.lower().replace('tier  ', ''))

    def test_a_task_with_a_hint_says_how_to_take_it_until_it_is_done(self):
        printed = self.shown({'tasks': LAB_TASKS})
        self.assertIn('stuck? c3t hint 2', printed)
        self.assertNotIn('c3t hint 1', printed, 'task 1 is done; nobody needs its hint')
        self.assertNotIn('c3t hint 3', printed, 'task 3 has none to take')
        self.assertIn('c3t submit 2 <answer>', printed)
        self.assertIn('c3t check 3', printed)

    def test_naming_an_exercise_carries_through_to_every_command_printed(self):
        printed = self.shown({'tasks': LAB_TASKS}, exercise='29')
        self.assertIn('c3t --exercise 29 submit 2 <answer>', printed)
        self.assertIn('stuck? c3t --exercise 29 hint 2', printed)

    def test_a_fall_board_still_reads_the_way_it_did(self):
        fall = [dict(task, tier='all' if task['task_id'] < 3 else 'grey+', title=None) for task in LAB_TASKS]
        printed = self.shown({'tasks': fall})
        self.assertIn('ALL', printed)
        self.assertIn('GREY+', printed)
        self.assertIn('required for your tier still open', printed)

    def test_start_says_where_the_lab_is(self):
        printed = self.shown({'rule': 'NO AI assistance during practice', 'target_ip': '172.24.7.20',
                              'expires_at': '2027-01-05T19:00:00-05:00',
                              'lab': {'files': '~/exercises/sp27-kickoff/', 'title': 'Range check'}})
        self.assertIn('cd ~/exercises/sp27-kickoff/', printed)
        self.assertIn('172.24.7.20', printed)
        self.assertIn('c3t lab', printed)
        self.assertIn('c3t tasks', printed)
        plain = self.shown({'rule': 'NO AI', 'target_ip': None, 'expires_at': 'x'})
        self.assertNotIn('The evidence', plain, 'a fall exercise has no lab to point at')

    def test_a_hint_is_printed_as_a_hint_and_not_as_json(self):
        printed = self.shown({'hint': 'nmap scans a thousand ports unless you tell it otherwise.', 'task': 4})
        self.assertIn('Hint for task 4', printed)
        self.assertNotIn('{', printed)

    def test_the_guide_opens_with_the_night_and_the_commands_that_work_it(self):
        lab = {'practice': 'sp27-kickoff', 'title': 'Range check: every tool, once', 'lesson': 'Spring Kickoff',
               'date': '2027-01-05', 'scenario': 'Tonight you touch every part of the range once.',
               'objectives': ['Open a lab and hand in an answer'], 'files': '~/exercises/sp27-kickoff/',
               'target': True, 'tasks': 10, 'core': 6,
               'body': '## The evidence\n\nEvery cadet gets the same files.\n'}
        args = type('Args', (), {'color': 'never', 'exercise': None})()
        out = io.StringIO()
        with redirect_stdout(out):
            cli.show_lab(lab, args)
        printed = out.getvalue()
        for expected in ('RANGE CHECK: EVERY TOOL, ONCE', 'Tonight you touch every part', 'c3t start',
                         '~/exercises/sp27-kickoff/', '10 of them, and the first 6 are the core',
                         'c3t hint 3', 'After tonight you can', 'The evidence', 'Every cadet gets the same files'):
            self.assertIn(expected, printed)
        self.assertLess(printed.index('Tonight you touch'), printed.index('Every cadet gets the same files'))

    def test_the_login_card_on_a_lab_night_starts_with_the_lab(self):
        state = {'account': {'uid': 'a.cadet', 'section': 'red', 'roles': []},
                 'practice': {'id': 'sp27-kickoff', 'date': '2027-01-05', 'lesson': 'Spring Kickoff',
                              'kind': 'lab', 'lab': True},
                 'progress': {'required_complete': 0, 'required_total': 6}, 'attendance': 'DRAFT ONLY'}
        args = type('Args', (), {'color': 'never', 'exercise': None, 'json': False})()
        out = io.StringIO()
        with patch.object(cli, 'request', return_value=state), redirect_stdout(out):
            cli.welcome(args)
        card = out.getvalue()
        start_here = card[card.index('START HERE'):]
        self.assertLess(start_here.index('c3t lab'), start_here.index('c3t start'))
        self.assertLess(start_here.index('c3t start'), start_here.index('c3t tasks'))
        self.assertNotIn('c3t drills', start_here)



class AGuideInATerminal(unittest.TestCase):
    """The same thin markup the browser renders, at whatever width the terminal has."""

    def render(self, body, width=80):
        args = type('Args', (), {'color': 'never', 'exercise': None})()
        out = io.StringIO()
        with patch.object(tui, 'width', return_value=width), redirect_stdout(out):
            cli.show_manual({'title': 'A guide', 'subtitle': 'for a test', 'role': 'lab', 'yours': 'lab',
                             'body': body, 'footer': 'the end'}, args)
        return out.getvalue()

    def test_a_cell_too_long_for_its_column_is_wrapped_and_none_of_it_is_cut(self):
        cell = ('Where the symbol table for this exact kernel is. Without it the tool cannot read '
                'a Linux image at all, and says so in a way that points nowhere near the cause')
        printed = self.render(f'| Part | What it is |\n|---|---|\n| `-s symbols` | {cell} |\n| `-q` | Quiet |\n')
        self.assertIn(cell, ' '.join(printed.split()))
        self.assertTrue(all(len(line) <= 80 for line in printed.splitlines()), printed)
        rows = [line for line in printed.splitlines() if line.strip()]
        second_column = rows[[i for i, line in enumerate(rows) if '-s symbols' in line][0]].index('Where')
        continued = rows[[i for i, line in enumerate(rows) if '-s symbols' in line][0] + 1]
        self.assertEqual(len(continued) - len(continued.lstrip()), second_column,
                         'the rest of the cell stays under the cell, not under the first column')

    def test_a_bar_inside_code_does_not_split_a_cell(self):
        printed = self.render("| Command | Does |\n|---|---|\n| `grep -E 'a|b' f` | finds either |\n")
        self.assertIn("grep -E 'a|b' f   finds either", printed)

    def test_a_wrapped_line_of_prose_stays_in_its_paragraph_whatever_it_begins_with(self):
        printed = self.render('Filter the capture with\n-Y http.request and count what is left: about\n'
                              '200. Then pipe it\n| head -5 if it is long,\n- as it will be.\n\n'
                              '- a list\n  -p- wrapped\n- begins after a blank line\n')
        said = ' '.join(printed.split())
        self.assertIn('Filter the capture with -Y http.request and count what is left: about 200. Then '
                      'pipe it | head -5 if it is long, - as it will be.', said)
        self.assertIn('- a list -p- wrapped - begins after a blank line', said)

    def test_what_is_between_code_marks_is_printed_as_it_was_written(self):
        printed = self.render('Two cubed is `2**3`, which is **not** `23`.\n\n'
                              '| Write | For |\n|---|---|\n| `pow(m, e, n)` or `m**e % n` | **textbook** RSA |\n')
        self.assertIn('Two cubed is 2**3, which is not 23.', printed)
        self.assertIn('pow(m, e, n) or m**e % n', printed)
        self.assertIn('textbook RSA', printed)

    def test_a_name_with_a_hyphen_in_it_is_not_broken_across_two_lines(self):
        printed = self.render('x' * 58 + ' then run oracle-start-here.py against your box.\n')
        self.assertIn('oracle-start-here.py', printed)

    def test_no_real_guide_or_manual_loses_a_word_from_a_table(self):
        sys.path[:0] = [str(ROOT), str(ROOT / 'docs')]
        import labtools
        import manuals
        bodies = {f'manual {key}': manual['body'] for key, manual in manuals.MANUALS.items()}
        bodies.update({f'lab {lab}': labtools.read(lab).get('guide') or '' for lab in labtools.names()})
        for name, body in bodies.items():
            for width in (64, 80, 100):
                printed = set(self.render(body, width).split())
                for line in body.splitlines():
                    if not cli.is_table_row(line.strip()) or set(line.strip()) <= set('|-: '):
                        continue
                    for cell in cli.table_cells(line):
                        # A word longer than the narrowest column is broken across lines, not lost.
                        lost = [word for word in cli.plain(cell).split() if len(word) <= 12 and word not in printed]
                        self.assertEqual(lost, [], f'{name} at {width} columns: {line.strip()[:60]}')


if __name__ == '__main__':
    unittest.main()
