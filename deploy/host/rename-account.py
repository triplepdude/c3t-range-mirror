#!/usr/bin/env python3
"""Rename a roster account, keeping its permanent index and its record.

    sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/host/rename-account.py j.dooe j.doe

WHEN THIS IS THE RIGHT TOOL. A username is wrong: a surname misspelled at enrolment, a
preferred name, a legal change. It is the same person throughout. It is NOT the tool for
handing somebody else's index to a new cadet, which the identity ledger exists to refuse and
which stays refused.

WHY IT CANNOT BE DONE THROUGH A PULL REQUEST. Usernames are firstinitial.lastname and the
ledger binds a username to a permanent index for the academic year. Editing roster.yml to
change the name against index 18 is rejected on the next sync with "index 18 was assigned to
j.dooe; never reuse it", because from the validator's side that is indistinguishable from
giving one cadet's network to another. The ledger has to be corrected first, deliberately,
by somebody who knows it is the same human.

WHAT IT TOUCHES, in order, and every one of them has to move together:

  identity-ledger.json   the index keeps its number and changes whose it is
  managed-users.json     or every later sync tries to deprovision an account that is gone
  the Unix account       renamed with usermod, home directory moved with it
  /etc/ssh/authorized_keys.d   the old file removed; sync writes the new one
  the workspace container      destroyed, rebuilt from the image on their next login
  Gitea                        the login renamed, so their pull requests stay theirs
  roster.yml                   through a pull request, which this prints for you

The database keeps both rows. The old one is deactivated by the next sync and the new one
starts empty, so any graded work already recorded stays under the old name. Do this before
somebody has a season's submissions behind them, not after.

IT WILL END THEIR SESSION. Renaming a logged-in account drops their SSH connection and their
workspace goes with it. Their home directory is preserved and moved. Run it between blocks.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, run
from admin import gitea_api

USER = re.compile(r'^[a-z][a-z0-9]*\.[a-z][a-z0-9-]*$')


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('old')
    parser.add_argument('new')
    parser.add_argument('--yes', action='store_true', help='required; this ends their session')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('run as root')
    for name in (args.old, args.new):
        if not USER.fullmatch(name):
            parser.error(f'{name}: usernames are firstinitial.lastname')
    if not args.yes:
        parser.error(f'this renames {args.old} and drops their session; pass --yes')

    ledger_path = DATA / 'identity-ledger.json'
    ledger = json.loads(ledger_path.read_text())
    indices = [i for i, who in ledger.items() if who == args.old]
    if len(indices) != 1:
        sys.exit(f'{args.old} holds {len(indices)} indices in the ledger; stopping')
    index = indices[0]
    if args.new in ledger.values():
        sys.exit(f'{args.new} already holds an index; stopping')

    managed_path = DATA / 'managed-users.json'
    managed = json.loads(managed_path.read_text())

    # Unix first, because it is the one step that can fail on something outside our control
    # (a running process, a busy home directory) and it is the easiest to see.
    run(['usermod', '--login', args.new, '--move-home', '--home',
         str(Path('/home') / args.new), args.old])
    old_home = DATA / 'workspaces' / args.old
    new_home = DATA / 'workspaces' / args.new
    if old_home.exists() and not new_home.exists():
        shutil.move(str(old_home), str(new_home))
    subprocess.run(['docker', 'rm', '-f', f'c3t-ws-{args.old}'], capture_output=True)
    (Path('/etc/ssh/authorized_keys.d') / args.old).unlink(missing_ok=True)

    ledger[index] = args.new
    ledger_path.write_text(json.dumps(ledger, indent=2))
    if args.old in managed:
        managed[managed.index(args.old)] = args.new
        managed_path.write_text(json.dumps(managed))

    try:
        gitea_api(f'/admin/users/{args.old}', {'login_name': args.new, 'new_name': args.new,
                                               'source_id': 0}, method='PATCH')
        print(f'  Gitea login renamed to {args.new}')
    except Exception as exc:                                     # noqa: BLE001
        print(f'  Gitea rename failed ({exc}); do it in the admin panel', file=sys.stderr)

    print(f'\n{args.old} -> {args.new}, index {index} kept.\n')
    print('Now open a pull request against c3t-roster changing that line:')
    print(f'    user: {args.old}   ->   user: {args.new}')
    print(f'    keys/{args.old}.pub   ->   keys/{args.new}.pub')
    print('and merge it. Until you do, roster sync will refuse: the ledger now says this')
    print('index belongs to a username the roster has never heard of.')


if __name__ == '__main__':
    main()
