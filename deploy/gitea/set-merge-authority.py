#!/usr/bin/env python3
"""Set who may merge into main, as the CIC directed on 11 SEP 2026.

Run as root on BFE-Server:

    sudo python3 ~/ay27-practical-lessons/deploy/gitea/set-merge-authority.py

It is safe to re-run; it sets the same state every time.

THE POLICY

  merge into main     the CIC, the XO and the three coaches
  repository admin    the CIC and the three coaches; the XO stays at write
  approvals required  none

Gitea cannot express "no approval for the merge authorities, one for everybody else".
required_approvals is a single number per branch rule and applies to every pull request, and
Gitea refuses to let anybody approve their own pull request at all - at any privilege level,
including a site administrator, because it is compiled in rather than configured. So the gate
is the merge whitelist instead of the approval count. Anybody not on that list, cadets
included, can open a pull request and cannot land it: one of the five has to read it and
merge it, and that merge is the second pair of eyes.

The XO merges but is not a repository admin. A repository admin in Gitea can edit branch
protection, so admin and merge authority are not the same power: admin is the power to change
who has the power. Keeping that to the CIC and the coaches means the policy cannot be quietly
rewritten by somebody it constrains.

WHAT DOES NOT CHANGE. CI must still pass on the exact commit. Direct push and force push to
main stay off. Administrator merge override stays blocked. Every cadet keeps write access so
they can open pull requests. c3tctl approve still demands a c3t/exercise success posted by the
platform account rather than by any collaborator who can write to the repository.
"""
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from admin import gitea_api

ADMINS = ['l.sabetta', 'b.allison', 'l.stamour', 'l.litle']
MERGERS = ADMINS + ['r.ott']
WRITERS = ['r.ott']
REPOS = ('c3t-roster', 'c3t-lessons', 'c3t-exercises')


def show(label):
    print(label)
    for repo in REPOS:
        rule = gitea_api(f'/repos/c3t/{repo}/branch_protections/main')
        print(f"  {repo:14s} approvals={rule['required_approvals']}  "
              f"merge={sorted(rule['merge_whitelist_usernames'])}")


def main():
    show('=== before ===')
    for repo in REPOS:
        base = f'/repos/c3t/{repo}'
        # Collaborator level first. Gitea silently drops a username from a branch-protection
        # whitelist if that account is not already a collaborator on the repository, which is
        # how the first install ended up with a rule that permitted nobody to merge at all.
        for who in ADMINS:
            gitea_api(f'{base}/collaborators/' + urllib.parse.quote(who),
                      {'permission': 'admin'}, method='PUT')
        for who in WRITERS:
            gitea_api(f'{base}/collaborators/' + urllib.parse.quote(who),
                      {'permission': 'write'}, method='PUT')
        gitea_api(f'{base}/branch_protections/main', {
            'enable_merge_whitelist': True, 'merge_whitelist_usernames': MERGERS,
            'required_approvals': 0,
            'enable_approvals_whitelist': True, 'approvals_whitelist_username': MERGERS,
        }, method='PATCH')
    show('=== after ===')
    print('\n/etc/c3t/config.yml should read, so a re-bootstrap cannot revert this:')
    print('  merge_authorities: [' + ', '.join(MERGERS) + ']')
    print('  merge_approvals: 0')


if __name__ == '__main__':
    main()
