"""Merge authority follows the roster: who may merge is whoever holds the role."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'deploy/host'))


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


authority = module('host_authority_tests', ROOT / 'deploy/host/authority.py')


class MergeAuthorityFollowsTheRoster(unittest.TestCase):
    """The roster says who is XO. Gitea has to stop believing the last one."""

    ROSTER = [
        {'uid': 'c.incharge', 'roles': ['cic']},
        {'uid': 'coach.one', 'roles': ['platform_owner']},
        {'uid': 'coach.two', 'roles': ['platform_owner']},
        {'uid': 'new.xo', 'roles': ['section_leader', 'xo']},
        {'uid': 'old.xo', 'roles': []},
        {'uid': 'a.leader', 'roles': ['section_leader']},
        {'uid': 'a.cadet', 'roles': []},
    ]
    ACCOUNTS = {row['uid'] for row in ROSTER} | {'c3t-platform', 'somebody.else'}

    def gitea(self):
        """Gitea as it stands the moment after the roster merged: still naming the old XO."""
        admins = {'c.incharge': 'admin', 'coach.one': 'admin', 'coach.two': 'admin', 'old.xo': 'admin'}
        listed = ['c.incharge', 'coach.one', 'coach.two', 'old.xo']
        return {'c3t-roster': {'whitelist': list(listed),
                               'collaborators': {**admins, 'new.xo': 'write', 'a.leader': 'write', 'a.cadet': 'write'}},
                'c3t-lessons': {'whitelist': list(listed),
                                'collaborators': {**admins, 'new.xo': 'write', 'a.leader': 'write'}},
                'c3t-exercises': {'whitelist': list(listed), 'collaborators': dict(admins)}}

    def plan(self, roster=None, gitea=None):
        return authority.wanted(roster or self.ROSTER, self.ACCOUNTS, gitea or self.gitea())

    def test_the_new_xo_may_merge_everywhere_and_the_old_one_nowhere(self):
        plan = self.plan()
        for repository in authority.REPOS:
            with self.subTest(repository=repository):
                self.assertEqual(plan[repository]['whitelist'], ['c.incharge', 'coach.one', 'coach.two', 'new.xo'])

    def test_the_xo_merges_and_is_not_a_repository_admin(self):
        # Admin is the power to change who has the power; the XO is one of the people the
        # rule constrains.
        plan = self.plan()
        self.assertEqual(plan['c3t-exercises']['set'], {'new.xo': 'write'})
        self.assertNotIn('new.xo', plan['c3t-roster']['set'], 'already at write there; nothing to do')

    def test_the_former_xo_drops_to_what_a_cadet_has(self):
        plan = self.plan()
        self.assertEqual(plan['c3t-roster']['set'], {'old.xo': 'write'})
        self.assertEqual(plan['c3t-lessons']['remove'], ['old.xo'])
        self.assertEqual(plan['c3t-exercises']['remove'], ['old.xo'])

    def test_a_former_xo_who_leads_a_section_keeps_the_plans_repository(self):
        roster = [dict(row, roles=['section_leader']) if row['uid'] == 'old.xo' else row for row in self.ROSTER]
        plan = self.plan(roster)
        self.assertEqual(plan['c3t-lessons']['set'], {'old.xo': 'write'})
        self.assertEqual(plan['c3t-lessons']['remove'], [])

    def test_nobody_else_is_touched(self):
        plan = self.plan()
        named = {uid for change in plan.values() for uid in list(change['set']) + change['remove']}
        self.assertEqual(named, {'new.xo', 'old.xo'})

    def test_an_admin_who_is_not_on_the_roster_is_left_alone(self):
        gitea = self.gitea()
        gitea['c3t-roster']['collaborators']['somebody.else'] = 'admin'
        plan = self.plan(gitea=gitea)
        self.assertNotIn('somebody.else', plan['c3t-roster']['set'])
        self.assertNotIn('somebody.else', plan['c3t-roster']['remove'])

    def test_a_roster_that_would_leave_nobody_to_merge_changes_nothing(self):
        for roster in ([row for row in self.ROSTER if 'cic' not in row['roles']],
                       [{'uid': 'c.incharge', 'roles': ['cic']}, {'uid': 'a.cadet', 'roles': []}]):
            with self.assertRaisesRegex(ValueError, 'nothing was changed'):
                self.plan(roster)

    def test_when_it_already_matches_there_is_nothing_to_do(self):
        gitea = self.gitea()
        for repository in authority.REPOS:
            gitea[repository]['whitelist'] = ['c.incharge', 'coach.one', 'coach.two', 'new.xo']
            gitea[repository]['collaborators'].pop('old.xo')
            gitea[repository]['collaborators']['new.xo'] = 'write'
        gitea['c3t-roster']['collaborators']['old.xo'] = 'write'
        plan = self.plan(gitea=gitea)
        self.assertTrue(all(not change['set'] and not change['remove'] for change in plan.values()), plan)

    def test_only_a_change_in_who_holds_a_role_is_a_change(self):
        before = [dict(row) for row in self.ROSTER]
        moved_section = [dict(row, section='grey') for row in self.ROSTER]
        self.assertFalse(authority.changed(before, moved_section))
        handed_over = [dict(row, roles=[]) if row['uid'] == 'new.xo' else row for row in self.ROSTER]
        self.assertTrue(authority.changed(before, handed_over))

    def test_reconcile_sets_access_before_the_merge_list_and_removes_after_it(self):
        # Gitea silently drops a name from a whitelist when that account is not yet a
        # collaborator, which is how the first install ended with a rule nobody could pass.
        gitea, calls = self.gitea(), []

        def api(path, data=None, method=None):
            if method:
                calls.append((method, path.split('/repos/c3t/')[-1]))
                return None
            if path.startswith('/admin/users'):
                return [{'login': login} for login in self.ACCOUNTS]
            repository = path.split('/')[3]
            if path.endswith('/branch_protections/main'):
                return {'merge_whitelist_usernames': gitea[repository]['whitelist'], 'required_approvals': 0}
            if path.endswith('/permission'):
                return {'permission': gitea[repository]['collaborators'][path.split('/')[-2]]}
            return [{'login': login} for login in gitea[repository]['collaborators']]
        with patch.object(authority, 'config_line', lambda names: False):
            authority.reconcile(say=lambda line: None, api=api, records=self.ROSTER)
        exercises = [call for call in calls if call[1].startswith('c3t-exercises')]
        self.assertEqual([method for method, _ in exercises], ['PUT', 'PATCH', 'DELETE'])
        calls.clear()
        with patch.object(authority, 'config_line', lambda names: False):
            authority.reconcile(dry_run=True, say=lambda line: None, api=api, records=self.ROSTER)
        self.assertEqual(calls, [], 'a dry run asks and does not tell')


if __name__ == '__main__':
    unittest.main()
