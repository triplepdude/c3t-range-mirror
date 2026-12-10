"""Render approved roster state into Unix identity, keys, quotas and API records."""
import contextlib
import datetime as dt
import fcntl
import grp
import json
import os
from pathlib import Path
import re

from common import ADMIN_ROLES, DATA, CONFIG_DIR, atomic_write, read_config, request, run

SECTIONS = ('red', 'grey', 'gold', 'black')
# Permanent network identities. 21-25 and 26 were allocated to the visitor slots and
# the demo account on the first sync and are recorded in the identity ledger, which
# refuses to reuse an index - so additional cadet slots are added above them rather
# than by reflowing the range. 172.24.<index>.0/24 is the cadet's network.
VISITOR_INDICES = range(21, 26)
DEMO_INDEX = 26
MAX_INDEX = 46
CADET_INDICES = tuple(range(1, 21)) + tuple(range(DEMO_INDEX + 1, MAX_INDEX + 1))
ROLES = {'section_leader', 'xo', 'cic', 'platform_owner', 'guest'}
USER = re.compile(r'^(?:[a-z][a-z0-9]*\.[a-z][a-z0-9-]*|visitor0[1-5]|demo)$')


def validate(document, ledger=None):
    if not isinstance(document, dict):
        raise ValueError('roster.yml must be a mapping')
    entries = []
    for kind in ('cadets', 'visitors'):
        rows = document.get(kind, [])
        if not isinstance(rows, list):
            raise ValueError(f'{kind} must be a list')
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError('each roster entry must be a mapping')
            row = dict(row)
            user, index = row.get('user', ''), row.get('index')
            if not isinstance(user, str) or not USER.fullmatch(user) or user == 'demo':
                raise ValueError(f'invalid account: {user!r}')
            expected = VISITOR_INDICES if kind == 'visitors' else CADET_INDICES
            if type(index) is not int or index not in expected:
                raise ValueError(f'{user}: index outside reserved {kind} range')
            if kind == 'visitors' and user != f'visitor{index - 20:02d}':
                raise ValueError('visitor name and permanent index do not match')
            enabled = row.get('enabled', True if kind == 'cadets' else False)
            if type(enabled) is not bool:
                raise ValueError(f'{user}: enabled must be true or false')
            row['enabled'] = enabled
            if enabled and (row.get('section') not in SECTIONS or not row.get('name')):
                raise ValueError(f'{user}: enabled accounts need name and section')
            roles = row.get('roles', [])
            if not isinstance(roles, list) or any(r not in ROLES for r in roles):
                raise ValueError(f'{user}: invalid roles')
            row['roles'] = ['guest'] if kind == 'visitors' else roles
            if kind == 'visitors' and enabled:
                if not row.get('expires'):
                    raise ValueError(f'{user}: enabled visitor needs expires date')
                expiry = dt.date.fromisoformat(str(row['expires']))
                row['enabled'] = expiry > dt.date.today()
            entries.append(row)
    if len({e['user'] for e in entries}) != len(entries) or len({e['index'] for e in entries}) != len(entries):
        raise ValueError('duplicate account or permanent network index')
    ledger = ledger or {}
    for entry in entries:
        old_user = ledger.get(str(entry['index']))
        if old_user and old_user != entry['user']:
            raise ValueError(f'index {entry["index"]} was assigned to {old_user}; never reuse it')
        old_indices = [int(i) for i, user in ledger.items() if user == entry['user']]
        if old_indices and entry['index'] not in old_indices:
            raise ValueError(f'{entry["user"]}: permanent index cannot change')
    return entries


def key_text(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'missing regular public key: {path}')
    if path.stat().st_size > 16384:
        raise ValueError(f'public key file is too large: {path}')
    lines = [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith('#')]
    if not lines:
        raise ValueError(f'no public keys in {path}')
    for line in lines:
        if not line.startswith(('ssh-ed25519 ', 'ssh-rsa ', 'ecdsa-sha2-', 'sk-ssh-ed25519@', 'sk-ecdsa-sha2-')):
            raise ValueError(f'{path}: only bare SSH public keys are allowed (no authorized_keys options)')
    run(['ssh-keygen', '-l', '-f', path], capture_output=True)
    return '\n'.join('restrict,pty ' + line for line in lines) + '\n'


@contextlib.contextmanager
def sync_lock():
    """Serialise roster syncs across units, not just within one.

    c3t-roster.service and c3t-reap.service both reach sync() - reap calls it after
    reaping - and each holds its own flock, /run/c3t-roster.lock and /run/c3t-reap.lock.
    Neither excludes the other, and their timers are *:0/5 and *:0/10, so they coincide on
    the hour and every ten minutes after it. Two concurrent syncs then race on the files
    atomic_write renames into /etc/ssh/authorized_keys.d, and the loser dies on a temporary
    file the winner already renamed:

        [Errno 2] No such file or directory:
        '/etc/ssh/authorized_keys.d/visitor02.new' -> '/etc/ssh/authorized_keys.d/visitor02'

    A third lock rather than sharing either existing one, because both callers hold theirs
    for the whole run and this one is only wanted around the sync. It blocks instead of
    failing: the second caller should do the work late, not skip it.
    """
    with open('/run/c3t-roster-sync.lock', 'w') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def sync():
    with sync_lock():
        _sync()


def _sync():
    import pwd
    import grp
    import yaml
    from admin import approved_checkout
    checkout = DATA / 'roster'
    approved_checkout(checkout, read_config()['roster_branch'])
    ledger_path = DATA / 'identity-ledger.json'
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    document = yaml.safe_load((checkout / 'roster.yml').read_text())
    overrides_path = CONFIG_DIR / 'visitor-overrides.json'
    overrides = json.loads(overrides_path.read_text()) if overrides_path.exists() else {}
    if overrides:
        document['visitors'] = [r for r in document.get('visitors', []) if r['user'] not in overrides] + list(overrides.values())
    entries = validate(document, ledger)
    present = {e['user'] for e in entries}
    for index in VISITOR_INDICES:
        user = f'visitor{index - 20:02d}'
        if user not in present:
            entries.append(dict(user=user, index=index, enabled=False, roles=['guest']))
    # THE DEMO ACCOUNT IS A SWITCH, NOT A ROSTER FACT.
    #
    # It used to be "keys/demo.pub exists on the approved branch", which made turning it on a
    # pull request. That is the wrong shape for what it is actually for: it is 1735, a cadet's
    # own key has not merged, and the choice is between them doing tonight's work and them
    # watching. Waiting for a review to answer that is overhead with no safety in it - the
    # reviewer would approve every one, because the alternative is a cadet sitting out.
    #
    # What the pull request was really buying was a written record of who turned it on. That
    # is kept, and kept better: the decision is in /etc/c3t/demo-account.json with a name and
    # a timestamp, it goes in the audit log, and while it is on it sits in the XO's and the
    # CIC's brief at every login. A merged commit nobody re-reads is a worse record than a
    # line in the list you read every evening.
    #
    # A key already merged on the branch still works, so a range set up the old way does not
    # break; the switch simply also turns it on.
    # The switch decides, in both directions. A merged keys/demo.pub is only the default for
    # a range where nobody has ever touched the switch - otherwise turning the account OFF
    # would still need a pull request, which is the overhead this exists to remove.
    demo_state = CONFIG_DIR / 'demo-account.json'
    demo_on = (checkout / 'keys/demo.pub').is_file()
    demo_key = checkout / 'keys/demo.pub'
    try:
        decision = json.loads(demo_state.read_text())
        if 'enabled' in decision:
            demo_on = bool(decision['enabled'])
            if demo_on:
                demo_key = Path(decision.get('key') or (CONFIG_DIR / 'demo-key.pub'))
    except (OSError, ValueError):
        pass
    entries.append(dict(user='demo', index=DEMO_INDEX, name='Shared demo account', section='red',
                        enabled=demo_on, roles=['guest']))
    # Validate all key material before changing the first account.
    def key_path(user):
        if user == 'demo':
            return demo_key
        return (CONFIG_DIR / 'visitor-keys' if user in overrides else checkout / 'keys') / (user + '.pub')
    keys = {e['user']: key_text(key_path(e['user'])) for e in entries if e['enabled']}
    cfg = read_config()
    for group in ['c3t-users', 'c3t-staff', 'c3t-admin', 'c3t-sl', *('c3t-' + s for s in SECTIONS)]:
        run(['groupadd', '-f', group])
    previous_path = DATA / 'managed-users.json'
    previous = json.loads(previous_path.read_text()) if previous_path.exists() else []
    state_path = DATA / 'roster-state.json'
    prior_records = {r['uid']: r for r in json.loads(state_path.read_text())} if state_path.exists() else {}
    records = []
    for entry in entries:
        user = entry['user']
        try:
            account = pwd.getpwnam(user)
            if user not in previous:
                raise ValueError(f'{user}: pre-existing unmanaged account; migrate deliberately before roster sync')
        except KeyError:
            run(['useradd', '--create-home', '--shell', '/bin/bash', '--comment',
                 entry.get('name', user), user])
            # Key-only account must be unlocked without enabling password login.
            run(['usermod', '--password', '*', user])
            account = pwd.getpwnam(user)
        ledger[str(entry['index'])] = user
        # Persist identity allocation before later service failures can interrupt sync.
        if user not in previous:
            previous.append(user)
        atomic_write(previous_path, json.dumps(previous))
        atomic_write(ledger_path, json.dumps(ledger, indent=2))
        groups = ['c3t-users']
        if entry.get('section'):
            groups.append('c3t-' + entry['section'])
        if set(entry['roles']) & {'section_leader', 'xo', 'cic', 'platform_owner'}:
            groups.append('c3t-staff')
        if 'section_leader' in entry['roles']:
            groups.append('c3t-sl')
        if set(entry['roles']) & ADMIN_ROLES:
            groups.append('c3t-admin')
        # Keep only unrelated supplementary groups; c3t groups follow roster exactly.
        existing = [g.gr_name for g in grp.getgrall() if user in g.gr_mem and not g.gr_name.startswith('c3t-')]
        if {'docker', 'lxd', 'libvirt', 'sudo'} & set(existing) and 'c3t-admin' not in groups:
            raise ValueError(f'{user}: cadet has host-privileged group membership; remove it before sync')
        run(['usermod', '-G', ','.join(existing + groups), user])
        # The display name follows the roster too, not only at creation. A correction to
        # somebody's name reached the dashboard and the database and stopped at the Unix
        # account, which kept the original spelling of a cadet's surname for the rest of the
        # year. usermod is a no-op when it already matches.
        if account.pw_gecos != entry.get('name', user):
            run(['usermod', '--comment', entry.get('name', user), user])
        run(['usermod', '--expiredate', '' if entry['enabled'] else '1970-01-02', user])
        atomic_write(Path('/etc/ssh/authorized_keys.d') / user, keys.get(user, ''), 0o644)
        home = DATA / 'workspaces' / user
        home.mkdir(parents=True, exist_ok=True)
        if home.is_symlink():
            raise ValueError(f'{home}: refusing symlink workspace')
        os.chown(home, account.pw_uid, account.pw_gid)
        os.chmod(home, 0o700)
        # Inodes as well as blocks. Zero means unlimited, so a block quota alone leaves one
        # cadet able to exhaust the filesystem's inode table with small files long before
        # they reach their size limit, which takes the whole platform down and shows as a
        # disk that is not full.
        run(['setquota', '-u', user, str(cfg['quota_soft_kib']), str(cfg['quota_hard_kib']),
             str(cfg.get('quota_soft_inodes', 400000)), str(cfg.get('quota_hard_inodes', 500000)),
             cfg['quota_mount']])
        records.append(dict(uid=user, full_name=entry.get('name', user), section=entry.get('section', 'red'),
                            roles=entry['roles'], active=entry['enabled'], index=entry['index'],
                            unix_uid=account.pw_uid, unix_gid=account.pw_gid,
                            key_digest=__import__('hashlib').sha256(keys.get(user, '').encode()).hexdigest()))
    for user in set(previous) - {e['user'] for e in entries}:
        # managed-users.json is append-only, so this runs for a departed account on every
        # sync forever. That is deliberate - it is what keeps the account expired - but it
        # means the loop has to tolerate the account being gone. An operator who finishes a
        # removal with userdel, or a teardown --remove-accounts followed by a redeploy,
        # would otherwise make usermod exit 6 here and wedge every future sync: this runs
        # before the API push and before roster-state.json is written, so a new cadet's key
        # would land on disk while login.py still refused them for a stale roster-state.
        try:
            pwd.getpwnam(user)
        except KeyError:
            continue
        run(['usermod', '--expiredate', '1970-01-02', user])
        # Group membership too. An expired account cannot log in, but leaving a departed
        # person in c3t-admin leaves the NOPASSWD c3tctl sudoers rule naming them.
        keep = [g.gr_name for g in grp.getgrall() if user in g.gr_mem and not g.gr_name.startswith('c3t-')]
        run(['usermod', '-G', ','.join(keep), user])
        atomic_write(Path('/etc/ssh/authorized_keys.d') / user, '', 0o644)
    result = request('/internal/roster', {'cadets': records})
    for record in records:
        old = prior_records.get(record['uid'])
        changed = old and any(old.get(k) != record.get(k) for k in ('key_digest', 'roles', 'section', 'active'))
        # On a transition, not on a state. `not record['active']` alone has no memory, and
        # every account is enabled:false until its owner submits a key, so this fired for the
        # whole roster on every sync: a runner /disable that rebuilds the firewall and an
        # audit_log row each, eighteen times an hour, against the table that is supposed to
        # be the year-end record. `changed` already covers the active->inactive transition;
        # the second arm is only for an account seen here for the first time.
        if changed or (not old and not record['active']):
            request('/disable', {'uid': record['uid'], 'wipe_home': not record['active'] and record['uid'].startswith('visitor')}, runner=True)
            request('/internal/instances-destroyed', {'uid': record['uid'], 'reason': 'roster change or disabled'})
    # Against the previous roster-state, not against append-only managed-users.json. Keyed
    # off the latter this fires for every account ever removed, on every sync, forever: one
    # runner /disable and one audit_log row each time, unbounded, against a table that is
    # meant to be an evidentiary record. roster-state.json is rewritten from records just
    # below, so a departed account appears in this difference exactly once.
    for user in set(prior_records) - {r['uid'] for r in records}:
        request('/disable', {'uid': user, 'wipe_home': False}, runner=True)
        request('/internal/instances-destroyed', {'uid': user, 'reason': 'removed from roster'})
    # 0640 root:c3t-admin rather than the 0600 default, and this is a fix rather than a
    # relaxation. motd.py builds the login banner out of this file, and for the XO, the CIC
    # and the coaches it runs from /etc/profile.d as themselves, not as root. At 0600 the
    # read raised, the banner swallowed it and returned an empty string, so every
    # administrator on this host had been logging in to no banner at all since it was
    # written - silently, because a banner that fails is indistinguishable from one that has
    # nothing to say. The group is exactly the people already entitled to the roster.
    state = DATA / 'roster-state.json'
    atomic_write(state, json.dumps(records, indent=2), mode=0o640)
    try:
        os.chown(state, 0, grp.getgrnam('c3t-admin').gr_gid)
    except (KeyError, PermissionError, OSError):
        pass
    # Who may merge follows who holds the role. Only when those people changed, so the five-
    # minute timer does not talk to Gitea about nothing; and never allowed to fail the sync,
    # because accounts and keys are already applied by the time this runs.
    try:
        import authority
        if authority.changed(list(prior_records.values()), records):
            print('The people holding an administrative role changed; setting merge authority to match.')
            authority.reconcile(records=records)
    except Exception as exc:                                       # noqa: BLE001
        print(f'Merge authority was NOT updated: {exc}\n'
              'Run: sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/set-merge-authority.py',
              file=sys.stderr)
    print(json.dumps(result, indent=2))
