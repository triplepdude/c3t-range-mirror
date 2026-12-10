#!/usr/bin/env python3
"""Make Gitea agree with the roster about who may merge into main.

Run as root on BFE-Server:

    sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/set-merge-authority.py            do it
    sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/set-merge-authority.py --dry-run  say what would change

It is safe to re-run; it sets the same state every time. `c3tctl roster sync` runs the same
thing by itself whenever the people holding cic, xo or platform_owner change, so this is for
when you want to see it happen, or to repair a range somebody edited by hand.

THE POLICY, as the CIC directed on 11 SEP 2026

  merge into main     the CIC, the XO and the coaches
  repository admin    the CIC and the coaches; the XO stays at write
  approvals required  whatever merge_approvals in /etc/c3t/config.yml says

Who those people are comes from the roles in the merged roster, not from a list of names
here. deploy/host/authority.py is the rule, and says why each part of it is what it is.

Gitea cannot express "no approval for the merge authorities, one for everybody else".
required_approvals is a single number per branch rule and applies to every pull request, and
Gitea refuses to let anybody approve their own pull request at all - at any privilege level,
including a site administrator, because it is compiled in rather than configured. So the gate
is the merge whitelist instead of the approval count. Anybody not on that list, cadets
included, can open a pull request and cannot land it: one of the authorities has to read it
and merge it, and that merge is the second pair of eyes.

WHAT DOES NOT CHANGE. CI must still pass on the exact commit. Direct push and force push to
main stay off. Administrator merge override stays blocked. c3tctl approve still demands a
c3t/exercise success posted by the platform account rather than by any collaborator who can
write to the repository.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
import authority


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dry-run', action='store_true', help='say what would change and change nothing')
    args = parser.parse_args()
    authority.reconcile(dry_run=args.dry_run)


if __name__ == '__main__':
    main()
