"""`c3t plan`: what it composes, what it refuses, and what it hands the host."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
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
