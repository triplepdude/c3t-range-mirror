#!/usr/bin/env python3
"""Give the team back access to the repositories the reset took it away from.

    sudo python3 ~/c3t-range/deploy/gitea/restore-collaborators.py

Safe to re-run; it sets the same access every time.

WHY THIS IS NEEDED. reset-repositories.py recreated all three repositories and then added
back only the five merge authorities. Every other collaborator went with the old repository,
so right now no cadet can see c3t-roster at all. They cannot read it, clone it, or open the
pull request that submits their public key, which is the whole of tonight's practical
exercise. That is a defect in the reset, not a decision.

WHAT IT GRANTS, which is what these repositories held before the reset and nothing more:

  c3t-roster    write, to every roster account with a Gitea login. This is where a cadet
                submits their own public key, so everybody needs to read it and open a pull
                request against it. Write is not merge: main is protected and only the five
                authorities can land anything.

  c3t-lessons   write, to the four Section Leaders. They author their own section's training
                plan here and nobody else does.

  c3t-exercises unchanged. Only the merge authorities have access, because a pull request
                here is executed inside the sealed worker and write access to it is a real
                capability rather than a convenience.

The merge authorities - whoever the roster names as CIC, XO or coach - are not touched here.
set-merge-authority.py is what gives them their access.

WHAT IT DOES NOT DO. It does not make anything public. These repositories stay private and
signed-in-only, because roster.yml carries every cadet's name, section, role and permanent
network index. If you want the front page readable by anyone with the link, that is a
separate decision and a different change.
"""
import json
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from admin import gitea_api



def main():
    if os.geteuid() != 0:
        sys.exit('run as root')
    records = json.loads(Path('/srv/c3t/roster-state.json').read_text())
    accounts = {user['login'] for user in gitea_api('/admin/users?limit=100')}
    # From the roster's roles, not a list of names kept here: the XO changes, and a name
    # left in this file was an account this script would then skip for ever.
    import authority
    MERGE_AUTHORITIES = set(authority.holders(records))

    everyone = sorted({r['uid'] for r in records if r['uid'] in accounts} - MERGE_AUTHORITIES)
    leaders = sorted({r['uid'] for r in records
                      if 'section_leader' in r.get('roles', [])
                      and r['uid'] in accounts} - MERGE_AUTHORITIES)

    for who in everyone:
        gitea_api('/repos/c3t/c3t-roster/collaborators/' + urllib.parse.quote(who),
                  {'permission': 'write'}, method='PUT')
    for who in leaders:
        gitea_api('/repos/c3t/c3t-lessons/collaborators/' + urllib.parse.quote(who),
                  {'permission': 'write'}, method='PUT')

    print(f'c3t-roster   write for {len(everyone)}: {", ".join(everyone)}')
    print(f'c3t-lessons  write for {len(leaders)}: {", ".join(leaders)}')
    for repository in ('c3t-roster', 'c3t-lessons', 'c3t-exercises'):
        collaborators = gitea_api(f'/repos/c3t/{repository}/collaborators')
        print(f'  {repository:14s} {len(collaborators)} collaborators, still private='
              f'{gitea_api("/repos/c3t/" + repository)["private"]}')


if __name__ == '__main__':
    main()
