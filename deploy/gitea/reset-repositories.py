#!/usr/bin/env python3
"""Recreate the three Gitea repositories with their current content and no history.

    sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/reset-repositories.py --yes

WHY RECREATE RATHER THAN REWRITE. The ask was a clean slate that keeps the content: no
stale branches, no closed pull requests, and the next pull request numbered 1 so the CIC can
open it live in front of the team. A pull request index lives in Gitea's own database and
counts up; nothing in the API rolls it back. Force-pushing an orphan commit would clear the
history and leave the counter where it is, so the repository itself has to go.

WHAT IS PRESERVED. Every file on main, read out before the delete and written back as a
single initial commit. For c3t-roster that means the whole roster, every index and every
role, minus one thing: keys/l.sabetta.pub is dropped and that account goes back to
enabled: false, because submitting it is the demonstration.

WHAT IS REBUILT AFTERWARDS. The blob-size hook, the collaborators, the branch protection
with whatever /etc/c3t/config.yml says the merge authorities are, and the host's own
checkouts under /srv/c3t, which have to be removed first because the repository they were
cloned from no longer exists.

WHAT THIS COSTS. Every closed pull request and every merge commit from the build-out is
gone, so the record of who approved what during setup goes with it. Nothing on the host is
touched apart from the three checkouts; accounts, homes, quotas, the identity ledger and the
database are all untouched, and the ledger still refuses to reuse anybody's index.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import shutil
import sys
import urllib.parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from common import CONFIG_DIR, DATA, read_config
from admin import gitea_api
import bootstrap

DROP_KEYS = ('keys/l.sabetta.pub',)


def collaborators_of(repository):
    """Who can reach this repository today, and at what level."""
    access = {}
    for who in gitea_api(f'/repos/c3t/{repository}/collaborators'):
        login = who['login']
        permission = gitea_api(
            f'/repos/c3t/{repository}/collaborators/{urllib.parse.quote(login)}/permission')
        access[login] = permission.get('permission', 'read')
    return access


def tree(repository):
    """Every file on main, as {path: bytes}."""
    listing = gitea_api(f'/repos/c3t/{repository}/git/trees/main?recursive=true')
    files = {}
    for entry in listing.get('tree', []):
        if entry.get('type') != 'blob':
            continue
        blob = gitea_api(f"/repos/c3t/{repository}/git/blobs/{entry['sha']}")
        files[entry['path']] = base64.b64decode(blob['content'])
    return files


def disable_the_demonstrator(files):
    """Take the CIC's key back out so it can be submitted live."""
    dropped = [path for path in DROP_KEYS if path in files]
    for path in dropped:
        del files[path]
    roster = files.get('roster.yml')
    if roster:
        text = roster.decode()
        for path in DROP_KEYS:
            user = Path(path).stem
            old = f'user: {user},'
            for line in text.splitlines():
                if old in line and 'enabled: true' in line:
                    text = text.replace(line, line.replace('enabled: true', 'enabled: false'))
                    dropped.append(f'{user} back to enabled: false')
        files['roster.yml'] = text.encode()
    return dropped


def reset(repository, files, collaborators, approvers, required):
    gitea_api(f'/repos/c3t/{repository}', method='DELETE')
    gitea_api('/orgs/c3t/repos', {'name': repository, 'private': True,
                                  'auto_init': True, 'default_branch': 'main'}, method='POST')
    # Everything goes in before the branch rule does, which is the only window a direct
    # write is allowed. The order is bootstrap's own, for the same reason: Gitea drops a
    # username from a protection whitelist if it is not already a collaborator.
    for path in sorted(files):
        if path == 'README.md':
            continue                                    # auto_init already made one
        bootstrap.seed_file(repository, path, files[path].decode('utf-8', 'replace'))
    if 'README.md' in files:
        current = gitea_api(f'/repos/c3t/{repository}/contents/README.md')
        gitea_api(f'/repos/c3t/{repository}/contents/README.md', {
            'branch': 'main', 'message': 'Describe what this repository changes',
            'sha': current['sha'],
            'content': base64.b64encode(files['README.md']).decode()}, method='PUT')
    bootstrap.install_hook(repository)
    # Every collaborator the old repository had, at the level it had them, and only then the
    # merge authorities on top. Adding back the authorities alone is what the first run of
    # this script did, and it left every cadet unable to see c3t-roster at all: they could
    # not read it, clone it, or open the pull request that submits their own public key.
    for who, permission in sorted(collaborators.items()):
        gitea_api(f'/repos/c3t/{repository}/collaborators/' + urllib.parse.quote(who),
                  {'permission': permission}, method='PUT')
    for approver in approvers:
        gitea_api(f'/repos/c3t/{repository}/collaborators/' + urllib.parse.quote(approver),
                  {'permission': 'admin'}, method='PUT')
    gitea_api(f'/repos/c3t/{repository}/branch_protections',
              bootstrap.protection(approvers, required), method='POST')
    destination = DATA / bootstrap.CHECKOUTS[repository]
    if destination.exists():
        shutil.rmtree(destination)                      # its origin no longer exists
    bootstrap.clone_repository(repository)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--yes', action='store_true', help='required; this deletes repositories')
    parser.add_argument('--exercises', type=Path, metavar='DIR',
                        help='a directory of authored exercises to seed into c3t-exercises '
                             'alongside what is already there, as part of the initial commit '
                             'rather than through a pull request')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('run as root')
    if not args.yes:
        parser.error('this deletes and recreates all three repositories; pass --yes')
    os.umask(0o077)

    config = read_config()
    approvers = list(config.get('merge_authorities') or ['c3t-platform'])
    required = int(config.get('merge_approvals', 1))

    saved, access = {}, {}
    for repository in bootstrap.CHECKOUTS:
        saved[repository] = tree(repository)
        access[repository] = collaborators_of(repository)
        print(f'  read {repository}: {len(saved[repository])} files, '
              f'{len(access[repository])} collaborators')
    backup = CONFIG_DIR / 'repo-reset-backup.json'
    backup.write_text(json.dumps(
        {r: {p: base64.b64encode(b).decode() for p, b in f.items()} for r, f in saved.items()}))
    os.chmod(backup, 0o600)
    print(f'  backup written to {backup}')

    if args.exercises:
        # Seeded rather than merged, because a reset that immediately needs twenty-five pull
        # requests to be useful is not a reset. What this does not bypass is deployment: it
        # still refuses any commit without a c3t/exercise success posted by the platform, so
        # the sealed worker still has to pass on this exact tree before a cadet sees any of
        # it, and every one of these but tonight's is still draft: true and cannot stage.
        added = 0
        for path in sorted(args.exercises.rglob('*')):
            if not path.is_file():
                continue
            saved['c3t-exercises']['exercises/' + str(path.relative_to(args.exercises))] = path.read_bytes()
            added += 1
        print(f'  seeding {added} exercise files from {args.exercises}')

    for note in disable_the_demonstrator(saved['c3t-roster']):
        print(f'  removed: {note}')

    for repository in bootstrap.CHECKOUTS:
        reset(repository, saved[repository], access[repository], approvers, required)
        rule = gitea_api(f'/repos/c3t/{repository}/branch_protections/main')
        pulls = gitea_api(f'/repos/c3t/{repository}/pulls?state=all')
        print(f"  {repository}: {len(saved[repository])} files, {len(pulls)} pull requests, "
              f"approvals={rule['required_approvals']}, merge={sorted(rule['merge_whitelist_usernames'])}")
    print('Done. Run `sudo c3tctl roster sync` to apply the roster without its key.')


if __name__ == '__main__':
    main()
