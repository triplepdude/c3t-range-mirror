"""`c3t plan`: what it composes, what it refuses, and what it hands the host."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'deploy'))
sys.path.insert(0, str(ROOT / 'deploy/app'))

import plans                                                          # noqa: E402
import sectionplans                                                   # noqa: E402


class ComposeTests(unittest.TestCase):
    """The wizard sends fields; this writes the file. Both halves of that matter."""

    FIELDS = {'drills': ['Scan the box three ways and say which scan a defender would log',
                         'Name the one SUID binary that is not part of the stock set',
                         {'text': 'Read the flag out of the drill directory', 'verify': 'flag'}],
              'target': 'linux-box', 'focus': 'Recon', 'submitted_by': 'LeaderA'}

    def test_what_it_writes_is_what_the_validator_accepts(self):
        """The point of composing server-side. A quoting bug in the wizard would otherwise
        become a plan file that reads differently from what was on screen."""
        body = plans.validated(self.FIELDS, 'black', '2026-10-14')
        parsed = sectionplans.validate_blob('sections/2026-10-14/black.yml', body)
        self.assertEqual(parsed['target'], 'linux-box')
        self.assertEqual([d['verify'] for d in parsed['drill_specs']], ['manual', 'manual', 'flag'])
        self.assertEqual(parsed['submitted_by'], 'LeaderA')

    def test_a_quote_in_a_drill_survives_the_round_trip(self):
        """Sooner or later somebody writes a drill with an apostrophe or a quoted flag."""
        text = 'Explain what "2>/dev/null" hid and why it\'s the wrong default here'
        body = plans.validated({**self.FIELDS, 'drills': [text, 'Second drill', 'Third drill']},
                               'black', '2026-10-14')
        parsed = sectionplans.validate_blob('sections/2026-10-14/black.yml', body)
        self.assertEqual(parsed['drills'][0], text)

    def test_a_flag_drill_without_a_target_is_refused(self):
        fields = {**self.FIELDS, 'target': None}
        with self.assertRaises(ValueError) as caught:
            plans.validated(fields, 'black', '2026-10-14')
        self.assertIn('target', str(caught.exception))

    def test_the_wrong_number_of_drills_is_refused(self):
        for drills in ([], ['one'], ['one', 'two', 'three', 'four']):
            with self.assertRaises(ValueError):
                plans.compose({**self.FIELDS, 'drills': drills})

    def test_a_drill_cannot_ask_for_a_verifier_that_does_not_exist(self):
        fields = {**self.FIELDS, 'drills': ['one', 'two', {'text': 'three', 'verify': 'script'}]}
        with self.assertRaises(ValueError):
            plans.compose(fields)

    def test_an_overlong_drill_is_refused_by_the_validator_not_truncated(self):
        long = 'x' * (sectionplans.MAX_DRILL_LEN + 1)
        with self.assertRaises(ValueError) as caught:
            plans.validated({**self.FIELDS, 'drills': [long, 'two', 'three'], 'target': None},
                            'black', '2026-10-14')
        self.assertIn(str(sectionplans.MAX_DRILL_LEN), str(caught.exception))

    def test_the_limits_the_wizard_enforces_come_from_the_validator(self):
        """One source. A wizard with its own copy of 105 is a wizard that will drift."""
        limits = plans.limits()
        self.assertEqual(limits['drill_chars'], sectionplans.MAX_DRILL_LEN)
        self.assertEqual(limits['drills'], sectionplans.MAX_DRILLS)
        self.assertEqual(limits['notes_chars'], sectionplans.MAX_NOTES_LEN)

    def test_the_offered_targets_are_the_published_ones(self):
        offered = plans.targets()
        self.assertTrue(offered)
        for key, entry in offered.items():
            self.assertTrue(entry['summary'], key)

    def test_a_target_outside_the_catalogue_never_reaches_a_file(self):
        with self.assertRaises(ValueError) as caught:
            plans.validated({**self.FIELDS, 'target': 'my-own-box'}, 'black', '2026-10-14')
        self.assertIn('catalogue', str(caught.exception))


class PublisherTests(unittest.TestCase):
    """The host half: one branch per date and section, so writing again updates."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'deploy/host'))

    def test_it_writes_one_branch_per_date_and_section(self):
        import admin
        calls = []

        def api(path, body=None, method=None):
            calls.append((path, method, (body or {}).get('branch'), (body or {}).get('new_branch')))
            if method is None and 'contents' in path:
                raise RuntimeError('not there yet')
            if method is None and 'pulls' in path:
                return []
            return {'number': 9, 'html_url': 'https://range/pulls/9'}

        with patch.object(admin, 'gitea_api', side_effect=api):
            pull = admin.plan_pull_request('sections/2026-10-14/black.yml', '2026-10-14', 'black',
                                           {'uid': 'a.leadera', 'body': 'drills: []\n'})
        self.assertEqual(pull['number'], 9)
        branches = {call[3] or call[2] for call in calls if call[1] in ('POST', 'PUT')}
        self.assertEqual(branches - {None}, {'plan-2026-10-14-black'})

    def test_writing_it_again_updates_the_file_rather_than_creating_it(self):
        import admin
        methods = []

        def api(path, body=None, method=None):
            if method is None and 'contents' in path:
                return {'sha': 'abc123'}
            if method is None and 'pulls' in path:
                return [{'number': 9, 'head': {'ref': 'plan-2026-10-14-black'}}]
            methods.append(method)
            return {'number': 9}

        with patch.object(admin, 'gitea_api', side_effect=api):
            pull = admin.plan_pull_request('sections/2026-10-14/black.yml', '2026-10-14', 'black',
                                           {'uid': 'a.leadera', 'body': 'drills: []\n'})
        self.assertEqual(pull['number'], 9)          # the open one, not a second
        self.assertEqual(methods, ['PUT'])           # updated, and no new pull request


if __name__ == '__main__':
    unittest.main()


class AnswerDrillTests(unittest.TestCase):
    """The verifier a Section Leader can write, because writing it is typing the answer."""

    def spec(self, **over):
        base = {'drills': ['One drill', 'Two drill',
                           {'text': 'Name the SUID binary', 'verify': 'answer',
                            'answers': ['/usr/local/bin/find', 'find']}]}
        return {**base, **over}

    def test_it_round_trips_through_the_validator(self):
        body = plans.validated(self.spec(), 'black', '2026-10-14')
        parsed = sectionplans.validate_blob('sections/2026-10-14/black.yml', body)
        self.assertEqual(parsed['drill_specs'][2]['answers'], ['/usr/local/bin/find', 'find'])
        self.assertFalse(parsed['drill_specs'][2]['exact'])

    def test_an_answered_drill_needs_no_target(self):
        """The point: a board with no box can still grade itself."""
        body = plans.validated(self.spec(), 'black', '2026-10-14')
        self.assertNotIn('target:', body)

    def test_an_answered_drill_with_nothing_to_accept_is_refused(self):
        with self.assertRaises(ValueError):
            plans.validated(self.spec(drills=['a', 'b', {'text': 'c', 'verify': 'answer'}]),
                            'black', '2026-10-14')

    def test_too_many_accepted_answers_is_refused(self):
        many = [f'answer {n}' for n in range(sectionplans.MAX_ANSWERS + 1)]
        with self.assertRaises(ValueError):
            plans.validated(self.spec(drills=['a', 'b', {'text': 'c', 'verify': 'answer',
                                                         'answers': many}]),
                            'black', '2026-10-14')

    def test_grading_ignores_case_and_spacing_unless_told_otherwise(self):
        from app import api
        task = {'verify': 'answer', 'definition': {'answers': ['/usr/local/bin/find', 'find']}}
        for given in ('find', 'FIND', '  Find  ', '/usr/local/bin/find'):
            self.assertTrue(api.grade_answer(task, given)[0], given)
        self.assertFalse(api.grade_answer(task, 'nmap')[0])

    def test_exact_means_exact(self):
        from app import api
        task = {'verify': 'answer', 'definition': {'answers': ['Nimbus'], 'answer_exact': True}}
        self.assertTrue(api.grade_answer(task, 'Nimbus')[0])
        self.assertFalse(api.grade_answer(task, 'nimbus')[0])

    def test_a_drill_with_no_answers_refuses_rather_than_accepting_everything(self):
        from app import api
        with self.assertRaises(ValueError):
            api.grade_answer({'verify': 'answer', 'definition': {}}, 'anything')

    def test_the_answer_never_travels_with_the_task_list(self):
        """Task text is not access-controlled anywhere here, so the answer lives in the
        task definition, and task_grid returns named fields rather than the definition."""
        from app import queries
        import inspect
        source = inspect.getsource(queries.task_grid)
        self.assertIn("'text': task['text']", source)
        self.assertNotIn("'definition'", source)


class FlagPlaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'deploy/host'))
        import catalogue
        cls.catalogue = catalogue

    def test_every_published_place_resolves_to_a_path(self):
        for key in self.catalogue.load():
            for place in self.catalogue.places(key):
                path = self.catalogue.flag_location(key, 2, place['key'])
                self.assertTrue(path.startswith('/'), path)
                self.assertTrue(path.endswith('/drill2.txt'), path)

    def test_a_place_the_target_does_not_have_is_refused(self):
        with self.assertRaises(ValueError):
            self.catalogue.flag_location('linux-box', 1, 'somewhere-else')

    def test_a_plan_cannot_write_a_path_only_a_place(self):
        """The whole argument for letting a plan place a flag. A key is looked up; a path
        would be a plan choosing where the target's root writes."""
        with self.assertRaises(Exception):
            sectionplans._validate('x', {'target': 'linux-box', 'drills': [
                'a', 'b', {'text': 'c', 'verify': 'flag', 'where': '/etc/shadow'}]})

    def test_the_board_task_builds_the_path_from_the_catalogue(self):
        import admin
        task = admin.board_task(3, {'text': 'Find it', 'verify': 'flag', 'where': 'root-home'},
                                'linux-box')
        self.assertEqual(task['flag_location'], '/root/drill3.txt')

    def test_the_board_task_carries_the_accepted_answers(self):
        import admin
        task = admin.board_task(2, {'text': 'Name it', 'verify': 'answer',
                                    'answers': ['find'], 'exact': True}, None)
        self.assertEqual(task['answers'], ['find'])
        self.assertTrue(task['answer_exact'])

    def test_an_answered_board_task_with_no_answers_is_refused(self):
        import admin
        with self.assertRaises(ValueError):
            admin.board_task(2, {'text': 'Name it', 'verify': 'answer'}, None)
