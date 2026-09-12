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
from common import CONFIG_DIR, DATA, atomic_write, compose, read_config, run
from admin import gitea_api

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ADMIN = 'c3t-platform'

# Three repositories, three trust levels, one place that says so. c3t-lessons is the
# Section Leaders' repository: it holds slide-and-drill text and nothing executable, and
# its CI is a YAML parse (ci_controller.validate_lessons), not the sealed KVM worker.
# The checkout destination is here rather than at the call site because a name that is
# not in this map is refused - a repository nobody clones is a repository the host can
# never read, and branch protection would then block every merge into it forever.
CHECKOUTS = {'c3t-roster': 'roster', 'c3t-exercises': 'exercise-source', 'c3t-lessons': 'lesson-source'}
GUIDES = {'c3t-roster': HERE / 'roster-guide.md', 'c3t-exercises': HERE / 'exercise-guide.md',
          'c3t-lessons': ROOT / 'docs/Section-Leader-Guide.md'}
# The front page of each repository. AUTHORING.md above is the full contract; this is the
# page somebody actually lands on, and it has to answer "what does merging here change on
# the range" before it answers anything else.
READMES = {'c3t-roster': HERE / 'readme-roster.md', 'c3t-exercises': HERE / 'readme-exercises.md',
           'c3t-lessons': HERE / 'readme-lessons.md'}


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


def protection(approvers, required):
    """The branch rule for main.

    `required` comes from config.yml rather than being fixed here, because a site that has
    decided its merge authorities may land their own work has no way to say so otherwise:
    Gitea has one required_approvals per branch rule and applies it to every pull request,
    and it refuses to let anybody approve their own at any privilege level. Setting it to
    zero moves the whole gate onto the merge whitelist, so a pull request from anybody not
    on that list still cannot land without one of them reading it and merging. The default
    stays 1, which is two people on every change.

    Reading it here is what stops a later `deploy.sh --only gitea` quietly restoring the
    shipped default over a deliberate local decision.
    """
    return {
        'branch_name': 'main', 'rule_name': 'main',
        'enable_push': False, 'enable_force_push': False,
        'enable_merge_whitelist': True, 'merge_whitelist_usernames': approvers,
        'required_approvals': required, 'enable_approvals_whitelist': True,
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


def seed_repository(repository):
    """Write the starting content of a freshly created repository.

    seed_file only writes a path that is absent, and main is protected from the moment
    the branch rule lands, so in practice these files are written once and thereafter
    only change through a reviewed pull request. Get them right before the install.
    """
    if repository == 'c3t-roster':
        seed_file(repository, 'roster.yml', 'cadets: []\nvisitors:\n' + ''.join(
            f'  - user: visitor{n:02d}\n    index: {20+n}\n    enabled: false\n' for n in range(1, 6)))
        seed_file(repository, 'keys/.gitkeep', '')
    elif repository == 'c3t-exercises':
        seed_file(repository, 'exercises/.gitkeep', '')
        # Required, and required at the repository root rather than inside an exercise's
        # own ci/ directory. Without it every pull request here - including one that only
        # touches documentation - fails before it reaches the worker, on a repository that
        # has never had the file to begin with. Empty is the correct starting value: it
        # permits exercises that build on nothing but the Kali workspace.
        seed_file(repository, 'ci/images.lock',
                  '# Immutable image@sha256:... references this repository is allowed to\n'
                  '# build on, one per line. Every one must already appear in the operator\n'
                  '# allowlist at /etc/c3t/ci-images.lock; CI never pulls a reference chosen\n'
                  '# by a pull request. Empty is valid and means workspace-only exercises.\n')
    else:
        for name in ('README.md', 'TEMPLATE.yml', 'EXAMPLE-black.yml', 'TARGETS.yml'):
            seed_file(repository, 'sections/' + name, (ROOT / 'sections' / name).read_text())
        # The validator itself, so a Section Leader can check a plan before pushing it
        # instead of waiting on CI. It is the same file the host and CI import, copied
        # rather than imported because this repository holds nothing else of the platform.
        seed_file(repository, 'check.py', (ROOT / 'sectionplans.py').read_text())
    seed_file(repository, 'AUTHORING.md', GUIDES[repository].read_text())
    seed_readme(repository)


def seed_readme(repository):
    """Replace the placeholder README that auto_init leaves behind.

    seed_file will not write a path that already exists, and creating the repository with
    auto_init means README.md always does - holding one line, the repository's own name.
    That line is the first thing a Section Leader sees when they open the repository, and
    it tells them nothing about what merging there does to the range. So this one path is
    written over. A README somebody has since edited is left alone.
    """
    path = f'/repos/c3t/{repository}/contents/README.md'
    body = READMES[repository].read_text()
    current = maybe_get(path)
    if current is None:
        seed_file(repository, 'README.md', body)
        return
    existing = base64.b64decode(current.get('content', '')).decode('utf-8', 'replace')
    if existing.strip() not in ('', '# ' + repository):
        return
    gitea_api(path, {'branch': 'main', 'message': 'Describe what this repository changes',
                     'sha': current['sha'],
                     'content': base64.b64encode(body.encode()).decode()}, method='PUT')


def install_hook(repository):
    bare = DATA / 'gitea/git/repositories/c3t' / (repository + '.git')
    if bare.is_symlink() or not (bare / 'HEAD').is_file():
        raise ValueError(f'Expected Gitea bare repository at {bare}')
    hooks = bare / 'hooks/pre-receive.d'
    hooks.mkdir(parents=True, exist_ok=True)
    atomic_write(hooks / 'c3t-blob-limit', (HERE / 'pre-receive').read_text(), 0o755)


def clone_repository(repository):
    if repository not in CHECKOUTS:
        raise ValueError('repository is outside the checkout allowlist')
    destination = DATA / CHECKOUTS[repository]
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
    # config.yml wins over the command line for both, so re-running the installer cannot
    # quietly undo a deliberate local policy. merge_authorities names who may merge into
    # main; merge_approvals is how many approvals a pull request needs, and 0 means the
    # merge whitelist is the whole gate. Absent, both fall back to the shipped default of
    # the named approvers and one approval, which is two people on every change.
    config = read_config()
    approvers = list(config.get('merge_authorities') or approvers)
    required = int(config.get('merge_approvals', 1))
    ensure_token()
    for name in approvers:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,38}', name):
            raise ValueError('invalid approver username')
        if maybe_get('/users/' + urllib.parse.quote(name)) is None:
            raise ValueError(f'Create Gitea approver {name} before configuring merge permissions')
    if maybe_get('/orgs/c3t') is None:
        gitea_api('/orgs', {'username': 'c3t', 'full_name': 'C3T Training', 'visibility': 'private'}, method='POST')
    for repository in CHECKOUTS:
        base = f'/repos/c3t/{repository}'
        existing = maybe_get(base)
        if existing is None:
            gitea_api('/orgs/c3t/repos', {'name': repository, 'private': True,
                       'auto_init': True, 'default_branch': 'main'}, method='POST')
            seed_repository(repository)
        elif not existing.get('private'):
            raise ValueError(f'{repository}: existing repository is public; make it private before continuing')
        install_hook(repository)
        # Collaborators before protection, and the order is the whole point. Gitea drops a
        # username from a branch-protection whitelist if it is not already a collaborator
        # on that repository, and says nothing. Setting protection first therefore stored
        # enable_merge_whitelist true with an empty list - a rule that permits nobody to
        # merge, on all three repositories, discovered only when the XO tries to approve
        # the first pull request. A second run fixed it, which is what hid the ordering.
        for approver in approvers:
            gitea_api(base + '/collaborators/' + urllib.parse.quote(approver), {'permission': 'admin'}, method='PUT')
        path = base + '/branch_protections'
        rules = gitea_api(path)
        rule = next((r for r in rules if r.get('rule_name', r.get('branch_name')) == 'main'), None)
        gitea_api(path + ('/main' if rule else ''), protection(approvers, required),
                  method='PATCH' if rule else 'POST')
        clone_repository(repository)
    atomic_write(CONFIG_DIR / 'gitea-ci-identity.json', json.dumps({'login': ADMIN, 'context': 'c3t/exercise'}) + '\n')
    print('Private ' + ', '.join(CHECKOUTS) + ' initialized with protected main and 10 MB blob limits.')
    print('Section Leaders need write access to c3t-lessons; only exercise authors need c3t-exercises.')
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
