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
  the runner's account map     or the runner refuses their next workspace as a reassigned
                               index, and they cannot log in at all while everything else
                               looks correct
  Gitea                        the login renamed, so their pull requests stay theirs
  roster.yml                   through a pull request, which this prints for you
  the database                 NOT by this script, and it cannot be. cadets.roster_index is
                               UNIQUE, so the new row cannot take the index while the old row
                               holds it, and the old row cannot be dropped while any evidence
                               still points at it. See finish-rename.sql, which releases the
                               index, moves the evidence and retires the old row in one
                               transaction that refuses to run if anything graded is attached.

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
import time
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

    # End the session before touching the account, because usermod refuses to rename a user
    # that owns a running process and says so with exit 8. Saying in the docstring that this
    # ends their session is not the same as ending it: the first run against a logged-in
    # cadet died on that, having changed nothing.
    #
    # Three things hold the account open and all three have to go: the workspace container
    # holds the shell they are actually typing into, logind holds the SSH session, and
    # systemd --user lingers after both. Order matters - the container first, so the shell
    # it owns is gone before logind is asked to close the session.
    subprocess.run(['docker', 'rm', '-f', f'c3t-ws-{args.old}'], capture_output=True)
    subprocess.run(['loginctl', 'terminate-user', args.old], capture_output=True)
    uid = subprocess.run(['id', '-u', args.old], capture_output=True, text=True).stdout.strip()
    if uid.isdigit():
        subprocess.run(['systemctl', 'stop', f'user@{uid}.service'], capture_output=True)
    for _ in range(20):
        if subprocess.run(['pgrep', '-u', args.old], capture_output=True).returncode:
            break
        time.sleep(0.5)
    else:
        subprocess.run(['pkill', '-KILL', '-u', args.old], capture_output=True)
        time.sleep(1)
    remaining = subprocess.run(['pgrep', '-u', args.old], capture_output=True, text=True).stdout.split()
    if remaining:
        sys.exit(f'{args.old} still owns {len(remaining)} process(es); nothing has been changed')

    run(['usermod', '--login', args.new, '--move-home', '--home',
         str(Path('/home') / args.new), args.old])
    old_home = DATA / 'workspaces' / args.old
    new_home = DATA / 'workspaces' / args.new
    if old_home.exists() and not new_home.exists():
        shutil.move(str(old_home), str(new_home))
    (Path('/etc/ssh/authorized_keys.d') / args.old).unlink(missing_ok=True)

    # The runner keeps its own account map and refuses an index or a host uid it has seen
    # under another name: "Roster indices and host UIDs cannot be reassigned". That guard is
    # right and has to stay, but a rename trips it, and the symptom is the worst kind - the
    # roster, the ledger, the key and Gitea all agree, and the cadet simply cannot log in,
    # because c3t-login asks for a workspace and the runner says no. It has to be stopped to
    # edit: it holds this file and would write its own copy back over ours.
    runner_state = DATA / 'runner/state.json'
    if runner_state.exists():
        compose = ['docker', 'compose', '--env-file', '/etc/c3t/compose.env',
                   '-f', '/opt/c3t/deploy/compose.yml']
        subprocess.run(compose + ['stop', 'c3t-runner'], capture_output=True)
        state = json.loads(runner_state.read_text())
        entry = state.get('accounts', {}).pop(args.old, None)
        if entry is not None:
            entry['user'] = args.new
            state['accounts'][args.new] = entry
            runner_state.write_text(json.dumps(state, indent=2))
            print(f'  runner account map moved to {args.new}')
        subprocess.run(compose + ['start', 'c3t-runner'], capture_output=True)

    ledger[index] = args.new
    ledger_path.write_text(json.dumps(ledger, indent=2))
    if args.old in managed:
        managed[managed.index(args.old)] = args.new
        managed_path.write_text(json.dumps(managed))

    # The dedicated rename endpoint, and then a read to prove it. PATCH /admin/users/<name>
    # accepts new_name and username, returns 200, and renames nothing - which is worse than
    # failing, because the first version of this reported success on the strength of no
    # exception and left the account under its old login while everything else had moved.
    try:
        gitea_api(f'/admin/users/{args.old}/rename', {'new_username': args.new}, method='POST')
    except Exception as exc:                                     # noqa: BLE001
        print(f'  Gitea rename call failed ({exc})', file=sys.stderr)
    try:
        gitea_api(f'/users/{args.new}')
        print(f'  Gitea login renamed to {args.new}')
    except Exception:                                            # noqa: BLE001
        print(f'  Gitea STILL shows {args.old}. Rename it under Site Administration, '
              'User Accounts, or their pull requests stay under the old name.', file=sys.stderr)

    print(f'\n{args.old} -> {args.new}, index {index} kept.\n')
    print('Now open a pull request against c3t-roster changing that line:')
    print(f'    user: {args.old}   ->   user: {args.new}')
    print(f'    keys/{args.old}.pub   ->   keys/{args.new}.pub')
    print('and merge it. Until you do, roster sync will refuse: the ledger now says this')
    print('index belongs to a username the roster has never heard of.')
    print()
    print('Then the database, which this script deliberately does not touch. The first sync')
    print(f'after the merge fails on a unique violation, because the old {args.old} row still')
    print(f'holds index {index}. Release it and move what is attached:')
    print(f"    sudo docker exec c3t-c3t-db-1 psql -U postgres -d c3t \\")
    print(f"        -c \"UPDATE cadets SET roster_index=NULL, active=false WHERE uid='{args.old}'\"")
    print('    sudo c3tctl roster sync')
    print('    sudo docker exec -i c3t-c3t-db-1 psql -U postgres -d c3t -v ON_ERROR_STOP=1 \\')
    print('        < /opt/c3t/deploy/host/finish-rename.sql')
    print('Their login evidence lives on the old row until that last step, so a Section Leader')
    print('confirming attendance would mark them absent for a night they attended.')


if __name__ == '__main__':
    main()
