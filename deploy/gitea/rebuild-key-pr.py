#!/usr/bin/env python3
"""Rebuild a conflicted key pull request on top of the current main.

    sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/rebuild-key-pr.py          # every conflicted one
    sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/rebuild-key-pr.py 5 7      # just these

WHY THESE CONFLICT. Twenty-six cadets edit one line each of the same file on the same night.
A cadet who branches at 1755 and opens their pull request at 1810 has, in between, watched
four other keys merge into the region of roster.yml they also touched. Git then has two
different rewrites of the same lines and no way to choose, so it stops. Nothing is wrong with
anybody's work, and nothing is wrong with the roster.

WHY UPDATING THE BRANCH DOES NOT HELP. The conflict lives in the history, not the content.
Merging main into the branch, or copying main's file onto it, both leave git looking at two
sides that rewrote the same lines, so it conflicts again. The only thing that reliably clears
it is making the cadet's change the single difference from main, which means starting at main.

WHAT THIS DOES. Reads the key and the account out of the conflicted branch, closes the pull
request, cuts a fresh branch from main as it stands right now, writes that same key and
enables that same account, and opens a replacement that says what happened. The key bytes are
the cadet's own and are never regenerated or altered.

WHAT TO SHOW THE CADET, because it is the actual lesson and takes them half a minute:

    git switch main && git pull
    git switch -c key-<user>-2
    cp ~/.ssh/id_ed25519.pub keys/<user>.pub
    $EDITOR roster.yml          # enabled: true on their line
    git add keys/<user>.pub roster.yml && git commit -m "Add public key for <user>"
    git push -u origin key-<user>-2
"""
import argparse
import base64
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from admin import gitea_api

REPO = '/repos/c3t/c3t-roster'


def roster_of(ref=None):
    query = f'?ref={urllib.parse.quote(ref)}' if ref else ''
    body = gitea_api(f'{REPO}/contents/roster.yml{query}')['content']
    return base64.b64decode(body).decode().splitlines()


def would_disable(pull):
    """Accounts this branch turns off that are switched on today.

    The dangerous pull request is not the one that conflicts. It is the one that merges
    cleanly while carrying a stale copy of everybody else's lines, because an editor wrote
    the whole file back. That lands quietly and takes working cadets off the range five
    minutes later, and its check passes, because a roster with six people disabled is
    perfectly valid.
    """
    enabled_now = {line.split('user: ')[1].split(',')[0] for line in roster_of()
                   if 'user: ' in line and 'enabled: true' in line}
    turned_off = {line.split('user: ')[1].split(',')[0]
                  for line in roster_of(pull['head']['ref'])
                  if 'user: ' in line and 'enabled: false' in line}
    return sorted(enabled_now & turned_off)


def needs_rebuild():
    out = []
    for pull in gitea_api(f'{REPO}/pulls?state=open&limit=50'):
        if pull.get('mergeable') is False:
            out.append((pull, 'conflicts with main'))
        else:
            collateral = would_disable(pull)
            if collateral:
                out.append((pull, 'would disable ' + ', '.join(collateral)))
    return out


def rebuild(pull):
    number, branch = pull['number'], pull['head']['ref']
    ref = urllib.parse.quote(branch)
    # The keys this branch ADDS, not every key on it. A branch cut from a main that already
    # held other cadets' keys carries them along, and counting those made a perfectly ordinary
    # pull request look like it was submitting somebody else's credential.
    on_main = {t['path']: t['sha'] for t in gitea_api(f'{REPO}/git/trees/main?recursive=true')['tree']}
    keys = [t['path'] for t in gitea_api(f'{REPO}/git/trees/{ref}?recursive=true')['tree']
            if t['path'].startswith('keys/') and t['path'].endswith('.pub')
            and on_main.get(t['path']) != t['sha']]
    if len(keys) != 1:
        print(f'  #{number}: adds {len(keys)} key files on {branch}; leaving it alone')
        return None
    path = keys[0]
    user = Path(path).stem
    key = base64.b64decode(gitea_api(f'{REPO}/contents/{urllib.parse.quote(path)}?ref={ref}')['content'])

    gitea_api(f'{REPO}/pulls/{number}', {'state': 'closed'}, method='PATCH')
    fresh = f'{branch}-rebuilt'
    gitea_api(f'{REPO}/contents/{urllib.parse.quote(path)}', {
        'branch': 'main', 'new_branch': fresh,
        'message': f'Add public key for {user}',
        'content': base64.b64encode(key).decode()}, method='POST')

    roster = gitea_api(f'{REPO}/contents/roster.yml?ref={urllib.parse.quote(fresh)}')
    text = base64.b64decode(roster['content']).decode()
    lines = [l for l in text.splitlines() if f'user: {user},' in l]
    if len(lines) != 1:
        print(f'  #{number}: {user} appears {len(lines)} times in roster.yml; stopping')
        return None
    if 'enabled: false' in lines[0]:
        gitea_api(f'{REPO}/contents/roster.yml', {
            'branch': fresh, 'sha': roster['sha'], 'message': f'Enable {user}',
            'content': base64.b64encode(
                text.replace(lines[0], lines[0].replace('enabled: false', 'enabled: true')).encode()).decode()},
            method='PUT')

    replacement = gitea_api(f'{REPO}/pulls', {
        'head': fresh, 'base': 'main', 'title': f'Add public key for {user}',
        'body': f"""Replaces #{number}, which could not be merged.

Nothing was wrong with {user}'s work. The branch was cut from main before other cadets' keys
merged into the same region of roster.yml, so git had two different rewrites of the same
lines and no way to choose. Updating the branch from main hits the same wall, because the
conflict is in the history rather than in the content.

This is the identical public key and the same one-line change, made again on top of main as
it stands now. The fix {user} would make themselves is to pull main first and redo the two
edits on a fresh branch, which is worth showing them."""}, method='POST')
    print(f'  #{number} -> #{replacement["number"]}  {user}  mergeable={replacement.get("mergeable")}')
    return replacement


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('numbers', nargs='*', type=int, help='pull requests to rebuild')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('run as root')
    if args.numbers:
        pulls = [(gitea_api(f'{REPO}/pulls/{n}'), 'named on the command line') for n in args.numbers]
    else:
        pulls = needs_rebuild()
    if not pulls:
        print('Every open key pull request is clean.')
        return
    for pull, why in pulls:
        print(f"  #{pull['number']}: {why}")
        rebuild(pull)


if __name__ == '__main__':
    main()
