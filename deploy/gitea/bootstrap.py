#!/usr/bin/env python3
"""Initialize private Gitea repos, admission hooks and protected main branches."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import secrets
import sys
import urllib.error
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from common import CONFIG_DIR, DATA, atomic_write, compose, run
from admin import gitea_api

HERE = Path(__file__).resolve().parent
ADMIN = 'c3t-platform'


def maybe_get(path):
    try:
        return gitea_api(path)
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        return None


def ensure_token():
    if (CONFIG_DIR / 'gitea-token').is_file():
        identity = gitea_api('/user')
        if identity.get('login') != ADMIN or not identity.get('is_admin'):
            raise ValueError('gitea-token must belong to the c3t-platform administrator')
        return
    args = ('exec', '-T', '--user', 'git', 'c3t-gitea', 'gitea',
            '--config', '/data/gitea/conf/app.ini', 'admin', 'user')
    result = compose(*args, 'list', capture_output=True)
    names = {line.split()[1] for line in result.stdout.splitlines() if len(line.split()) > 1}
    if ADMIN not in names:
        result = compose(*args, 'create', '--username', ADMIN, '--email', 'c3t-platform@localhost',
                         '--admin', '--random-password', '--random-password-length', '40',
                         '--must-change-password=false', capture_output=True)
        # The CLI includes the generated password in its output. It never goes to the journal.
        atomic_write(CONFIG_DIR / 'gitea-initial-admin.txt', result.stdout + result.stderr)
    result = compose(*args, 'generate-access-token', '--username', ADMIN, '--token-name',
                     'c3t-host-' + secrets.token_hex(6), '--scopes', 'all', '--raw', capture_output=True)
    token = result.stdout.strip()
    if not re.fullmatch(r'[a-fA-F0-9]{40,64}', token):
        raise ValueError('Gitea returned an unexpected token format; output was not logged')
    atomic_write(CONFIG_DIR / 'gitea-token', token + '\n')


def protection(approvers):
    return {
        'branch_name': 'main', 'rule_name': 'main',
        'enable_push': False, 'enable_force_push': False,
        'enable_merge_whitelist': True, 'merge_whitelist_usernames': approvers,
        'required_approvals': 1, 'enable_approvals_whitelist': True,
        'approvals_whitelist_username': approvers,
        'dismiss_stale_approvals': True, 'block_on_rejected_reviews': True,
        'block_on_outdated_branch': True, 'block_admin_merge_override': True,
        'enable_status_check': True, 'status_check_contexts': ['c3t/exercise'],
    }


def seed_file(repository, name, body):
    path = f'/repos/c3t/{repository}/contents/' + urllib.parse.quote(name, safe='/')
    if maybe_get(path) is None:
        gitea_api(path, {'branch': 'main', 'message': 'Initialize ' + name,
                        'content': base64.b64encode(body.encode()).decode()}, method='POST')


def install_hook(repository):
    bare = DATA / 'gitea/git/repositories/c3t' / (repository + '.git')
    if bare.is_symlink() or not (bare / 'HEAD').is_file():
        raise ValueError(f'Expected Gitea bare repository at {bare}')
    hooks = bare / 'hooks/pre-receive.d'
    hooks.mkdir(parents=True, exist_ok=True)
    atomic_write(hooks / 'c3t-blob-limit', (HERE / 'pre-receive').read_text(), 0o755)


def clone_repository(repository):
    destination = DATA / ('roster' if repository == 'c3t-roster' else 'exercise-source')
    if repository not in ('c3t-roster', 'c3t-exercises'):
        raise ValueError('repository is outside the checkout allowlist')
    if destination.is_symlink():
        raise ValueError(f'refusing symlink checkout: {destination}')
    if destination.exists() and destination.stat().st_uid != 0:
        raise ValueError(f'existing checkout is not root-owned: {destination}')
    helper = CONFIG_DIR / 'git-credential'
    atomic_write(helper, (HERE / 'git_credential.py').read_text(), 0o700)
    url = f'https://172.31.1.2/git/c3t/{repository}.git'
    settings = {'credential.helper': str(helper), 'credential.useHttpPath': 'true',
                'http.sslCAInfo': str(CONFIG_DIR / 'tls/server.crt'), 'core.hooksPath': '/dev/null'}
    if not (destination / '.git').is_dir():
        if destination.exists() and any(destination.iterdir()):
            raise ValueError(f'existing nonempty directory is not a managed clone: {destination}')
        options = [value for key, setting in settings.items() for value in ('-c', f'{key}={setting}')]
        run(['git', *options, 'clone', '--branch', 'main', url, destination], capture_output=True)
    else:
        current = run(['git', '-C', destination, 'remote', 'get-url', 'origin'], capture_output=True).stdout.strip()
        if current != url:
            raise ValueError(f'{destination}: origin must be the configured private Gitea URL')
    os.chmod(destination, 0o700)
    for key, value in settings.items():
        run(['git', '-C', destination, 'config', '--local', key, value], capture_output=True)


def bootstrap(approvers):
    ensure_token()
    for name in approvers:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,38}', name):
            raise ValueError('invalid approver username')
        if maybe_get('/users/' + urllib.parse.quote(name)) is None:
            raise ValueError(f'Create Gitea approver {name} before configuring merge permissions')
    if maybe_get('/orgs/c3t') is None:
        gitea_api('/orgs', {'username': 'c3t', 'full_name': 'C3T Training', 'visibility': 'private'}, method='POST')
    for repository in ('c3t-roster', 'c3t-exercises'):
        base = f'/repos/c3t/{repository}'
        existing = maybe_get(base)
        if existing is None:
            gitea_api('/orgs/c3t/repos', {'name': repository, 'private': True,
                       'auto_init': True, 'default_branch': 'main'}, method='POST')
            if repository == 'c3t-roster':
                seed_file(repository, 'roster.yml', 'cadets: []\nvisitors:\n' + ''.join(
                    f'  - user: visitor{n:02d}\n    index: {20+n}\n    enabled: false\n' for n in range(1, 6)))
                seed_file(repository, 'keys/.gitkeep', '')
            else:
                seed_file(repository, 'exercises/.gitkeep', '')
            seed_file(repository, 'AUTHORING.md', (HERE / ('roster-guide.md' if repository == 'c3t-roster' else 'exercise-guide.md')).read_text())
        elif not existing.get('private'):
            raise ValueError(f'{repository}: existing repository is public; make it private before continuing')
        install_hook(repository)
        path = base + '/branch_protections'
        rules = gitea_api(path)
        rule = next((r for r in rules if r.get('rule_name', r.get('branch_name')) == 'main'), None)
        gitea_api(path + ('/main' if rule else ''), protection(approvers), method='PATCH' if rule else 'POST')
        for approver in approvers:
            gitea_api(base + '/collaborators/' + urllib.parse.quote(approver), {'permission': 'admin'}, method='PUT')
        clone_repository(repository)
    atomic_write(CONFIG_DIR / 'gitea-ci-identity.json', json.dumps({'login': ADMIN, 'context': 'c3t/exercise'}) + '\n')
    print('Private c3t-roster and c3t-exercises initialized with protected main and 10 MB blob limits.')
    print('Credentials remain in /etc/c3t. Add named XO approvers before the first training PR.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--approver', action='append', help='existing Gitea XO/CIC username, repeatable')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('run as root')
    os.umask(0o077)
    bootstrap(args.approver or [ADMIN])


if __name__ == '__main__':
    main()
