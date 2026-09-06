"""Exercise CI admission and receipt checks without a production Gitea server."""
import functools
import importlib.util
import json
import os
from pathlib import Path
import subprocess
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
        for changed in ({'protocol': 'http'}, {'host': '172.31.1.2.attacker.test'},
                        {'host': 'example.com'}, {'path': 'git/other/repo.git'}, {'path': ''}):
            self.assertFalse(credential.allowed({**expected, **changed}))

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
        policy = bootstrap.protection(['xo'])
        self.assertFalse(policy['enable_push'])
        self.assertFalse(policy['enable_force_push'])
        self.assertTrue(policy['block_admin_merge_override'])
        self.assertEqual(policy['required_approvals'], 1)
        self.assertEqual(policy['status_check_contexts'], ['c3t/exercise'])
        self.assertEqual(policy['approvals_whitelist_username'], ['xo'])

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
        with patch.object(bootstrap, 'ensure_token'), patch.object(bootstrap, 'maybe_get', side_effect=get):
            with self.assertRaisesRegex(ValueError, 'public'):
                bootstrap.bootstrap(['xo'])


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
