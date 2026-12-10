"""Who may merge into main, worked out from the roster instead of typed into a script.

WHY THIS EXISTS. Merge authority was a list of five account names written into two scripts
and a line of config.yml. That was right for exactly as long as the same five people held
the same five jobs. The first time the XO changed, the roster said so within five minutes -
the new XO was in c3t-admin and could run c3tctl - and Gitea went on believing the old one:
the former XO could still merge into the roster that names who is XO, and the new one could
not merge anything. A privilege that outlives the role it came with is the wrong half of
that to get wrong.

So the roster is the only place a role is written. This reads who holds one and makes the
three repositories agree, and `c3tctl roster sync` runs it whenever the people holding an
administrative role change.

THE POLICY, as the CIC directed on 11 SEP 2026 and unchanged by this:

  merge into main     the CIC, the XO and the coaches (platform_owner)
  repository admin    the CIC and the coaches. The XO merges and stays at write: a
                      repository admin can edit branch protection, so admin is the power to
                      change who has the power, and that stays with the people it does not
                      constrain
  approvals required  whatever merge_approvals in config.yml says; this never changes it

WHAT HAPPENS TO SOMEBODY WHO NO LONGER HOLDS A ROLE. They come off the merge list, and their
access drops to what the role they still have earns: write on c3t-roster like every cadet,
write on c3t-lessons only if they lead a section, nothing on c3t-exercises.

WHAT IT WILL NOT DO. Leave the range with fewer than two people who can merge, or with no
CIC among them: it stops, changes nothing and says so, because that is a roster somebody
merged by mistake. It never touches an account that is not on the roster, and it never
touches anybody who is neither an authority now nor holding an authority's access.
"""
import re
import urllib.error
import urllib.parse

from common import CONFIG_DIR, DATA, atomic_write

REPOS = ('c3t-roster', 'c3t-lessons', 'c3t-exercises')
ADMINS = frozenset({'cic', 'platform_owner'})
MERGERS = ADMINS | {'xo'}


def holders(records):
    """{uid: 'admin' or 'write'} for every roster account that may merge."""
    out = {}
    for record in records:
        roles = set(record.get('roles') or [])
        if 'guest' in roles:
            continue
        if roles & ADMINS:
            out[record['uid']] = 'admin'
        elif 'xo' in roles:
            out[record['uid']] = 'write'
    return out


def changed(before, after):
    """Whether the people holding an administrative role differ between two roster states."""
    return holders(before) != holders(after)


def resting(repository, roles):
    """The access a roster account has here when it holds no administrative role."""
    if repository == 'c3t-roster':
        return 'write'
    if repository == 'c3t-lessons' and 'section_leader' in roles:
        return 'write'
    return None


def wanted(records, accounts, current):
    """What each repository should hold, and what has to change to get there.

    `accounts` is every Gitea login; `current` is {repository: {'whitelist': [...],
    'collaborators': {login: permission}}} as Gitea has it now. Returns {repository:
    {'whitelist': [...], 'set': {login: permission}, 'remove': [login, ...]}} naming only
    what differs.
    """
    roles = {record['uid']: set(record.get('roles') or []) for record in records}
    authority = {uid: level for uid, level in holders(records).items() if uid in accounts}
    if len(authority) < 2 or not any('cic' in roles[uid] for uid in authority):
        raise ValueError('The roster names ' + (', '.join(sorted(authority)) or 'nobody')
                         + ' as able to merge. That is fewer than two people or no CIC among '
                           'them, so nothing was changed: check who holds cic, xo and '
                           'platform_owner in roster.yml.')
    plan = {}
    for repository in REPOS:
        have = current[repository]
        change = {'whitelist': sorted(authority), 'set': {}, 'remove': []}
        for uid, level in authority.items():
            if have['collaborators'].get(uid) != level:
                change['set'][uid] = level
        # Somebody holding an authority's access without the role: on the merge list, or a
        # repository admin. Only roster accounts; anything else is not ours to demote.
        former = (set(have['whitelist']) | {login for login, permission in have['collaborators'].items()
                                            if permission == 'admin'}) - set(authority)
        for uid in sorted(former):
            if uid not in roles:
                continue
            level = resting(repository, roles[uid])
            if level is None:
                change['remove'].append(uid)
            elif have['collaborators'].get(uid) != level:
                change['set'][uid] = level
        plan[repository] = change
    return plan


def read_current(api):
    current = {}
    for repository in REPOS:
        rule = api(f'/repos/c3t/{repository}/branch_protections/main')
        collaborators = {}
        for person in api(f'/repos/c3t/{repository}/collaborators?limit=100'):
            login = person['login']
            collaborators[login] = api(f'/repos/c3t/{repository}/collaborators/'
                                       + urllib.parse.quote(login) + '/permission')['permission']
        current[repository] = {'whitelist': list(rule.get('merge_whitelist_usernames') or []),
                               'collaborators': collaborators,
                               'approvals': rule.get('required_approvals')}
    return current


def config_line(names):
    """Rewrite merge_authorities in config.yml, so a re-bootstrap cannot put the old list back."""
    path = CONFIG_DIR / 'config.yml'
    text = path.read_text()
    line = 'merge_authorities: [' + ', '.join(names) + ']'
    if re.search(r'(?m)^merge_authorities:.*$', text):
        updated = re.sub(r'(?m)^merge_authorities:.*$', line, text, count=1)
    else:
        updated = text.rstrip('\n') + '\n' + line + '\n'
    if updated != text:
        atomic_write(path, updated, mode=path.stat().st_mode & 0o777)
        return True
    return False


def reconcile(dry_run=False, say=print, api=None, records=None):
    """Make Gitea agree with the roster about who may merge. Safe to run again."""
    import json
    if api is None:
        from admin import gitea_api as api
    if records is None:
        records = json.loads((DATA / 'roster-state.json').read_text())
    accounts = {user['login'] for user in api('/admin/users?limit=200')}
    current = read_current(api)
    plan = wanted(records, accounts, current)
    touched = False
    for repository in REPOS:
        change, have = plan[repository], current[repository]
        base = f'/repos/c3t/{repository}'
        # Collaborator level before the whitelist: Gitea silently drops a name from a
        # branch-protection whitelist when that account is not already a collaborator, which
        # is how the first install ended up with a rule that let nobody merge at all.
        for uid, level in sorted(change['set'].items()):
            say(f'  {repository:14s} {uid}: {have["collaborators"].get(uid) or "no access"} -> {level}')
            touched = True
            if not dry_run:
                api(f'{base}/collaborators/' + urllib.parse.quote(uid), {'permission': level}, method='PUT')
        if sorted(have['whitelist']) != change['whitelist']:
            gone = sorted(set(have['whitelist']) - set(change['whitelist']))
            new = sorted(set(change['whitelist']) - set(have['whitelist']))
            say(f'  {repository:14s} may merge: ' + ', '.join(change['whitelist'])
                + (f'   (added {", ".join(new)})' if new else '')
                + (f'   (removed {", ".join(gone)})' if gone else ''))
            touched = True
            if not dry_run:
                api(f'{base}/branch_protections/main', {
                    'enable_merge_whitelist': True, 'merge_whitelist_usernames': change['whitelist'],
                    'enable_approvals_whitelist': True,
                    'approvals_whitelist_username': change['whitelist']}, method='PATCH')
        # After the whitelist, so nobody is ever a collaborator-less name on it.
        for uid in change['remove']:
            say(f'  {repository:14s} {uid}: {have["collaborators"].get(uid) or "listed"} -> no access')
            touched = True
            if not dry_run:
                try:
                    api(f'{base}/collaborators/' + urllib.parse.quote(uid), method='DELETE')
                except urllib.error.HTTPError as exc:
                    if exc.code != 404:
                        raise
    names = plan[REPOS[0]]['whitelist']
    if not dry_run and config_line(names):
        say('  config.yml     merge_authorities: [' + ', '.join(names) + ']')
        touched = True
    if not touched:
        say('  Merge authority already matches the roster: ' + ', '.join(names))
    elif dry_run:
        say('  Dry run: nothing was changed.')
    return plan
