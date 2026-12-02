"""Exercise CI admission and receipt checks without a production Gitea server."""
import functools
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


@functools.lru_cache(maxsize=1)
def has_git_hook_run():
    """`git hook run` is git 2.36 and later. Older git still has to test the hook."""
    result = subprocess.run(['git', 'hook', '--help'], capture_output=True, text=True)
    return result.returncode == 0


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


bootstrap = module('gitea_bootstrap', ROOT / 'deploy/gitea/bootstrap.py')
controller = module('gitea_ci', ROOT / 'deploy/gitea/ci_controller.py')
credential = module('gitea_credential', ROOT / 'deploy/gitea/git_credential.py')


class GiteaContractTests(unittest.TestCase):
    def test_credentials_only_go_to_local_https_authoring_repos(self):
        expected = {'protocol': 'https', 'host': '172.31.1.2', 'path': 'git/c3t/c3t-roster.git'}
        self.assertTrue(credential.allowed(expected))
        for repository in ('c3t-exercises', 'c3t-lessons'):
            self.assertTrue(credential.allowed({**expected, 'path': f'git/c3t/{repository}.git'}))
        for changed in ({'protocol': 'http'}, {'host': '172.31.1.2.attacker.test'},
                        {'host': 'example.com'}, {'path': 'git/other/repo.git'}, {'path': ''},
                        {'path': 'git/c3t/c3t-lessons'}):
            self.assertFalse(credential.allowed({**expected, **changed}))

    def test_every_repository_is_cloned_and_polled_by_ci(self):
        # The two-repository era hardcoded these lists in four places. A name present in
        # one and missing from another is silent: the repo exists, nothing ever posts
        # c3t/exercise for it, and branch protection then blocks every merge into it.
        self.assertEqual(set(bootstrap.CHECKOUTS), set(controller.REPOS))
        self.assertEqual(set(bootstrap.CHECKOUTS), set(bootstrap.GUIDES))
        for repository in bootstrap.CHECKOUTS:
            self.assertTrue(credential.allowed({'protocol': 'https', 'host': '172.31.1.2',
                                                'path': f'git/c3t/{repository}.git'}), repository)
            self.assertTrue(bootstrap.GUIDES[repository].is_file(), repository)
        self.assertEqual(len(set(bootstrap.CHECKOUTS.values())), len(bootstrap.CHECKOUTS))

    def test_candidate_images_must_be_preapproved_immutable_refs(self):
        image = 'example.test/training/base@sha256:' + 'a' * 64
        self.assertEqual(controller.image_refs('# approved\n' + image + '\n'), {image})
        with self.assertRaises(ValueError):
            controller.image_refs('ubuntu:latest')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'ci-images.lock').write_text('')
            with patch.object(controller, 'CONFIG_DIR', root), patch.object(controller, 'git_show', return_value=image):
                with self.assertRaisesRegex(ValueError, 'outside'):
                    controller.approved_images(root, 'a' * 40)

    def test_protection_requires_review_and_exact_ci_context(self):
        policy = bootstrap.protection(['xo'], 1)
        self.assertFalse(policy['enable_push'])
        self.assertFalse(policy['enable_force_push'])
        self.assertTrue(policy['block_admin_merge_override'])
        self.assertEqual(policy['required_approvals'], 1)
        self.assertEqual(policy['status_check_contexts'], ['c3t/exercise'])
        self.assertEqual(policy['approvals_whitelist_username'], ['xo'])
        self.assertTrue(policy['enable_merge_whitelist'])
        self.assertEqual(policy['merge_whitelist_usernames'], ['xo'])

    def test_merge_policy_comes_from_config_and_defaults_to_two_people(self):
        # A site may put the whole gate on the merge whitelist by requiring no approvals,
        # because Gitea will not let anybody approve their own pull request at any privilege
        # level. What must not happen is the installer quietly restoring its own default over
        # that decision, so both values are read from config.yml and the command line is only
        # the fallback.
        seen = {}

        def record(path, data=None, method=None):
            # The rule is read with no method and written with POST or PATCH, and both use
            # the same path when no rule exists yet, so distinguish on the verb.
            if 'branch_protections' in path:
                if method in ('POST', 'PATCH'):
                    seen.update(data)
                    return {}
                return []
            return {}

        for config, expected_required, expected_who in (
                ({}, 1, ['xo']),
                ({'merge_approvals': 0, 'merge_authorities': ['cic', 'coach']}, 0, ['cic', 'coach'])):
            seen.clear()
            with patch.object(bootstrap, 'ensure_token'), \
                 patch.object(bootstrap, 'read_config', return_value=config), \
                 patch.object(bootstrap, 'maybe_get', return_value={'private': True}), \
                 patch.object(bootstrap, 'install_hook'), \
                 patch.object(bootstrap, 'clone_repository'), \
                 patch.object(bootstrap, 'atomic_write'), \
                 patch.object(bootstrap, 'gitea_api', side_effect=record):
                bootstrap.bootstrap(['xo'])
            self.assertEqual(seen['required_approvals'], expected_required)
            self.assertEqual(seen['merge_whitelist_usernames'], expected_who)

    def test_ci_status_from_another_writer_is_not_trusted(self):
        statuses = [
            {'context': 'c3t/exercise', 'status': 'success', 'creator': {'login': 'cadet'}},
            {'context': 'c3t/exercise', 'status': 'failure', 'creator': {'login': 'c3t-platform'}},
        ]
        with patch.object(controller, 'gitea_api', return_value=statuses):
            status = controller.newest_owned_status('c3t-exercises', 'a' * 40, 'c3t-platform')
        self.assertEqual(status['status'], 'failure')

    def test_receipt_must_name_requested_sha_and_boolean_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'result.json'
            for data in ({'sha': 'b' * 40, 'passed': True}, {'sha': 'a' * 40, 'passed': 'true'},
                         {'sha': 'a' * 40, 'passed': False}, {}):
                path.write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    controller.validate_receipt(path, 'a' * 40)
            path.write_text(json.dumps({'sha': 'a' * 40, 'passed': True}))
            self.assertTrue(controller.validate_receipt(path, 'a' * 40)['passed'])

    def test_candidate_sha_is_never_treated_as_a_git_option(self):
        for value in ('--all', '../../etc/c3t/secret', 'a' * 39, None):
            with self.assertRaises(ValueError):
                controller.checked_sha(value)

    def test_main_and_pr_heads_are_both_tested(self):
        def api(path):
            if path.endswith('/branches/main'):
                return {'commit': {'id': 'a' * 40}}
            return [{'number': 1, 'base': {'ref': 'main'}, 'head': {'sha': 'b' * 40}},
                    {'number': 2, 'base': {'ref': 'experimental'}, 'head': {'sha': 'c' * 40}}]
        with patch.object(controller, 'gitea_api', side_effect=api):
            self.assertEqual(controller.candidates('c3t-exercises'), {'a' * 40: 'main', 'b' * 40: 'PR 1'})

    def test_public_repo_is_not_silently_adopted(self):
        def get(path):
            if '/repos/' in path:
                return {'private': False}
            return {'login': 'xo'}
        with patch.object(bootstrap, 'ensure_token'), \
             patch.object(bootstrap, 'read_config', return_value={}), \
             patch.object(bootstrap, 'maybe_get', side_effect=get):
            with self.assertRaisesRegex(ValueError, 'public'):
                bootstrap.bootstrap(['xo'])


class LessonRepositoryTests(unittest.TestCase):
    """c3t-lessons CI: a YAML parse, and provably nothing else."""

    def repository(self, files):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        git = ['git', '-c', 'user.name=Test', '-c', 'user.email=test@localhost', '-C', str(root)]
        subprocess.run(git[:-2] + ['init', '-q', str(root)], check=True, capture_output=True)
        for name, body in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body if isinstance(body, bytes) else body.encode())
        subprocess.run(git + ['add', '-A'], check=True, capture_output=True)
        subprocess.run(git + ['commit', '-q', '-m', 'plans'], check=True, capture_output=True)
        sha = subprocess.run(git + ['rev-parse', 'HEAD'], check=True, capture_output=True,
                             text=True).stdout.strip()
        return root / '.git', sha

    def plan(self, **changes):
        fields = {'drills': ['Scan the target three ways and say what the defender sees',
                             'Write a wrapper that saves -oA output and diffs last week',
                             'Find a service nmap fingerprints wrongly and prove it by hand'],
                  'submitted_by': 'LeaderA', **changes}
        lines = ['drills:'] + [f'  - "{d}"' for d in fields.pop('drills')]
        lines += [f'{key}: {value}' for key, value in fields.items()]
        return '\n'.join(lines) + '\n'

    def test_a_valid_plan_passes_alongside_the_seeded_fixtures(self):
        bare, sha = self.repository({
            'sections/README.md': '# plans\n',
            'sections/TEMPLATE.yml': (ROOT / 'sections/TEMPLATE.yml').read_text(),
            'sections/EXAMPLE-black.yml': (ROOT / 'sections/EXAMPLE-black.yml').read_text(),
            'sections/2026-10-14/black.yml': self.plan(),
            'AUTHORING.md': '# guide\n',
        })
        controller.validate_lessons(bare, sha)

    def test_a_broken_plan_names_the_field_on_the_pull_request(self):
        bare, sha = self.repository({'sections/2026-10-14/gold.yml': self.plan(focus='"TODO"')})
        with self.assertRaises(controller.PlanRejected) as caught:
            controller.validate_lessons(bare, sha)
        # PlanRejected is the one failure whose text is published; it has to be useful.
        self.assertIn('gold.yml', str(caught.exception))
        self.assertIn('placeholder', str(caught.exception))

    def test_anything_that_is_not_a_plan_under_sections_is_refused(self):
        for name in ('sections/notes.txt', 'sections/2026-10-14/purple.yml',
                     'sections/october/black.yml', 'sections/2026-10-14/black.yml.bak'):
            bare, sha = self.repository({name: self.plan()})
            with self.assertRaises(controller.PlanRejected):
                controller.validate_lessons(bare, sha)

    def test_an_oversize_plan_is_refused_without_being_parsed(self):
        bare, sha = self.repository(
            {'sections/2026-10-14/red.yml': self.plan() + '# ' + 'x' * controller.MAX_PLAN_BYTES})
        with self.assertRaisesRegex(controller.PlanRejected, 'bytes'):
            controller.validate_lessons(bare, sha)

    def test_a_lesson_commit_never_reaches_the_worker(self):
        # The point of the whole design. If this assertion ever fails, a Section Leader's
        # pull request has become code execution on the range host.
        bare, sha = self.repository({'sections/2026-10-14/black.yml': self.plan()})
        with patch.object(controller, 'bare_repository', return_value=bare):
            for name in ('approved_images', 'validate_receipt', 'atomic_write'):
                context = patch.object(controller, name,
                                       side_effect=AssertionError(name + ' was called'))
                context.start()
                self.addCleanup(context.stop)
            controller.test_commit('c3t-lessons', sha)


class SeededLessonRepoTests(unittest.TestCase):
    """What bootstrap writes into c3t-lessons, checked before it becomes write-once.

    seed_file only writes an absent path and main is protected immediately afterwards, so
    these files are effectively fixed at install time. Getting them wrong is not a bug you
    fix with an edit; it is a bug you fix with a pull request against a protected branch.
    """

    def seeded(self):
        """What bootstrap writes under sections/, asked of bootstrap itself: a list typed
        into this file would agree with CI and not with what is installed."""
        written = []
        with patch.object(bootstrap, 'seed_file', lambda repository, name, body: written.append(name)), \
             patch.object(bootstrap, 'seed_readme', lambda repository: None):
            bootstrap.seed_repository('c3t-lessons')
        return sorted(name for name in written if name.startswith('sections/'))

    def test_ci_recognises_exactly_the_files_bootstrap_seeds(self):
        # A seeded file CI does not know about is rejected as "not a plan" on every pull
        # request, forever, on a branch nobody can push to.
        self.assertEqual(sorted(controller.PLAN_FIXTURES), self.seeded())

    def test_a_section_leader_can_validate_a_plan_with_only_the_seeded_files(self):
        # c3t-lessons holds plans and check.py. It has no schedule.py, no Makefile and no
        # rest of the platform, so the validator has to stand up on its own there.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'sections/2026-10-14').mkdir(parents=True)
            (root / 'check.py').write_text((ROOT / 'sectionplans.py').read_text())
            for name in self.seeded():
                (root / name).write_text((ROOT / name).read_text())
            good = root / 'sections/2026-10-14/black.yml'
            good.write_text((ROOT / 'sections/EXAMPLE-black.yml').read_text())
            ok = subprocess.run([sys.executable, 'check.py'], cwd=root, capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            # It reports the board id, which is the string the section has to type at 1715.
            self.assertIn('section-2026-10-14-black', ok.stdout)
            good.write_text('drills:\n  - "one"\n  - "two"\n')
            bad = subprocess.run([sys.executable, 'check.py'], cwd=root, capture_output=True, text=True)
            self.assertEqual(bad.returncode, 1)
            self.assertIn('black.yml', bad.stdout)


class GitBlobHookTests(unittest.TestCase):
    def test_new_blob_above_limit_is_rejected(self):
        # Use real git plumbing and its supplied POSIX shell to test the actual receive hook.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / 'repo.git'
            subprocess.run(['git', 'init', '--bare', str(repo)], check=True, capture_output=True)
            large = root / 'large.bin'
            with large.open('wb') as stream:
                stream.truncate(10_000_001)
            oid = subprocess.run(['git', '--git-dir', str(repo), 'hash-object', '-w', str(large)],
                                 check=True, capture_output=True, text=True).stdout.strip()
            tree = subprocess.run(['git', '--git-dir', str(repo), 'mktree'],
                                  input=f'100644 blob {oid}\tlarge.bin\n', check=True,
                                  capture_output=True, text=True).stdout.strip()
            commit = subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                                     '--git-dir', str(repo), 'commit-tree', tree, '-m', 'Large blob'],
                                    check=True, capture_output=True, text=True).stdout.strip()
            hooks = repo / 'hooks'
            hook = hooks / 'pre-receive'
            hook.write_text((ROOT / 'deploy/gitea/pre-receive').read_text(), newline='\n')
            hook.chmod(0o755)
            updates = root / 'updates'
            updates.write_text(f"{'0' * 40} {commit} refs/heads/main\n", newline='\n')
            # `git hook run` locates /bin/sh correctly on both Linux and Git for Windows, but
            # it only arrived in git 2.36; Ubuntu 22.04 ships 2.34, where this test used to
            # fail for the environment rather than for the hook. Fall back to running the
            # hook the way a real receive-pack does - stdin, from inside the repository.
            if has_git_hook_run():
                result = subprocess.run(
                    ['git', '-c', 'core.hooksPath=' + str(hooks), '--git-dir', str(repo),
                     'hook', 'run', '--to-stdin=' + str(updates), 'pre-receive'],
                    text=True, capture_output=True)
            else:
                with updates.open('rb') as stream:
                    result = subprocess.run(
                        ['/bin/sh', str(hook)], stdin=stream, text=True, capture_output=True,
                        cwd=str(repo), env={**os.environ, 'GIT_DIR': str(repo)})
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Rejected blob', result.stderr)


if __name__ == '__main__':
    unittest.main()
