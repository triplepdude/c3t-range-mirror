#!/usr/bin/env python3
"""Host-only administration. All platform writes require the root-owned host token."""
import argparse
import base64
import csv
import datetime as dt
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import ssl
import zipfile

import yaml

import catalogue
import restorecheck
from common import (ADMIN_ROLES, CONFIG_DIR, DATA, SOURCE, atomic_write, compose, meter, read_config,
                    request, run, tint)


def approved_checkout(path, branch, fetch=True):
    path = Path(path)
    if not (path / '.git').is_dir():
        raise ValueError(f'{path} must be a clone of its approved Gitea repository')
    if run(['git', '-C', path, 'status', '--porcelain'], capture_output=True).stdout.strip():
        raise ValueError(f'{path}: refusing dirty checkout')
    current = run(['git', '-C', path, 'branch', '--show-current'], capture_output=True).stdout.strip()
    if current != branch:
        raise ValueError(f'{path}: must be on {branch}')
    if fetch:
        run(['git', '-C', path, 'fetch', '--prune', 'origin', branch], capture_output=True)
        run(['git', '-C', path, 'merge', '--ff-only', f'origin/{branch}'], capture_output=True)
    head = run(['git', '-C', path, 'rev-parse', 'HEAD'], capture_output=True).stdout.strip()
    approved = run(['git', '-C', path, 'rev-parse', f'origin/{branch}'], capture_output=True).stdout.strip()
    if head != approved:
        raise ValueError('checkout differs from approved remote branch')
    return head


def gitea_api(path, data=None, method=None, token_file='gitea-token'):
    token = (CONFIG_DIR / token_file).read_text().strip()
    req = urllib.request.Request('https://172.31.1.2/git/api/v1' + path,
            headers={'Authorization': 'token ' + token, 'Content-Type': 'application/json'},
            data=None if data is None else json.dumps(data).encode(), method=method)
    context = ssl.create_default_context(cafile=str(CONFIG_DIR / 'tls/server.crt'))
    with urllib.request.urlopen(req, context=context, timeout=30) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


AUTHORED = ('c3t-roster', 'c3t-exercises', 'c3t-lessons')
APPROVER_TOKEN = 'gitea-approver-token'
NO_TOKEN = """No usable approver token. Gitea will only count an approval from a named
merge authority, so this needs that person's own token, created once:

  sudo docker compose --env-file /etc/c3t/compose.env -f /opt/c3t/deploy/compose.yml \\
      exec -T --user git c3t-gitea gitea --config /data/gitea/conf/app.ini admin user \\
      generate-access-token --username YOU --token-name c3t-approve-$(date +%Y%m%d%H%M) \\
      --scopes all --raw \\
    | sudo install -m 0600 /dev/stdin /etc/c3t/gitea-approver-token

The token name has to be one that account has not used before, which is why the date is
in it: Gitea answers a reused name with "access token name has been used already", and
because that failure goes to stderr the pipe still writes an empty file over the target.
Revoke any token you are replacing under Settings, Applications in the web interface.

Every approval this command makes is recorded against that account, because it is that
account approving. Delete the file to stop it."""


def approve(repository=None, number=None, listing=False):
    """Approve and merge a pull request from the host, as the named merge authority.

    Gitea puts Approve behind the Files-changed tab and offers no way to move it, which
    makes the one action the XO performs most often the least reachable thing in the
    interface. This is that action where the XO already is.

    It is not a way around the rule. The approval is a real review submitted by a real
    account on the allowlist, recorded on the pull request under that name, and the merge
    still needs green CI. What it removes is the tab hunting.
    """
    if listing or repository is None:
        found = 0
        for repo in AUTHORED:
            for pull in gitea_api(f'/repos/c3t/{repo}/pulls?state=open'):
                found += 1
                owned = platform_status(repo, pull['head']['sha'])
                state = owned['status'] if owned else None
                reviews = gitea_api(f"/repos/c3t/{repo}/pulls/{pull['number']}/reviews")
                approvals = sum(1 for r in reviews if r['state'] == 'APPROVED')
                print(f"  {repo:14s} #{pull['number']:<4} {state or 'none':8s} "
                      f"approvals={approvals}  {pull['title'][:44]}")
        # Silence is the same output as a broken token or an unreachable Gitea, and this is
        # the command somebody runs at 1700 to find out whether anything is waiting on them.
        if not found:
            print('  Nothing open in c3t-roster, c3t-lessons or c3t-exercises.')
        return
    if number is None:
        raise ValueError('Name the pull request: c3tctl approve <repository> <number>')
    # Present is not the same as usable. The documented one-liner pipes Gitea's stdout
    # straight into the file, so a failure on the Gitea side - a reused token name is the
    # one people hit - leaves a zero-byte file behind, and an existence check then sends a
    # blank credential to the API and reports a bare 401 on the approval instead of the
    # thing that actually went wrong.
    approver = CONFIG_DIR / APPROVER_TOKEN
    if not approver.is_file() or not re.fullmatch(r'[a-fA-F0-9]{40,64}', approver.read_text().strip()):
        raise ValueError(NO_TOKEN)
    base = f'/repos/c3t/{repository}/pulls/{number}'
    pull = gitea_api(base)
    if pull['state'] != 'open':
        raise ValueError(f'{repository} #{number} is {pull["state"]}, not open')
    # A deleted head branch is what leaves a pull request unmergeable with "missing fork
    # information" and no merge button, so say that rather than let the merge fail opaquely.
    if not pull['head'].get('repo') or pull['head']['ref'].startswith('refs/'):
        raise ValueError(f'{repository} #{number} has lost its head branch. Recreate the branch '
                         'and open a fresh pull request; this one cannot be merged.')
    # Not the aggregate /status endpoint: that reports the newest status from anybody, and
    # every cadet has write access here, so a collaborator can post their own c3t/exercise
    # success and turn it green. ci_passed demands one the platform account posted.
    status = platform_status(repository, pull['head']['sha'])
    if not status or status['status'] != 'success':
        reported = status['status'] if status else 'absent'
        raise ValueError(f'The platform has not passed {pull["head"]["sha"][:12]}: its own '
                         f'c3t/exercise status is {reported}. A green tick from any other '
                         'account is not the sealed worker; fix the check first.')
    who = gitea_api('/user', token_file=APPROVER_TOKEN)['login']
    # The token is one person's personal credential, and an approval made with it is recorded
    # as that person approving. sudoers grants every c3t-admin member NOPASSWD c3tctl with no
    # argument restriction, and c3t-admin is xo, cic and platform_owner - the coaches. Without
    # this, a coach runs `sudo c3tctl approve` and Gitea records a genuine approval by the XO,
    # satisfying a merge whitelist that deliberately excludes coaches.
    #
    # Scoped to c3t-admin membership, because that rule is their whole route to this command.
    # The platform owner's operator account is an ordinary sudoer holding root and sits
    # outside every c3t group: it can read the token file directly, so refusing it here would
    # block the person who installed the platform and prevent nothing. sudo sets SUDO_USER
    # itself and env_reset drops an inherited one, so it is trustworthy.
    invoker = os.environ.get('SUDO_USER')
    if invoker and invoker != who:
        import grp
        try:
            constrained = invoker in grp.getgrnam('c3t-admin').gr_mem
        except KeyError:
            constrained = False
        if constrained:
            raise ValueError(
                f'{APPROVER_TOKEN} is the personal token of {who}, and an approval made with '
                f'it is recorded as {who} approving. You are {invoker}. Ask {who} to run this, '
                f'or approve in Gitea with your own account.')
    # Gitea refuses an approval on a pull request the same account opened, at every privilege
    # level including a site administrator: it is compiled in, not a setting. That is not a
    # reason to stop here. Whether an approval was needed at all is the branch rule's business,
    # and the merge below asks it. If one was required, the merge fails and says so; if the
    # rule requires none, the merge is the record of who landed it.
    approved = True
    try:
        gitea_api(base + '/reviews', {'event': 'APPROVED', 'body': f'Approved by {who} with c3tctl.'},
                  method='POST', token_file=APPROVER_TOKEN)
    except urllib.error.HTTPError as exc:
        if exc.code != 422:
            raise
        approved = False
    # delete_branch_after_merge stays off: a deleted branch is what breaks a reopened pull
    # request, and the branch costs nothing.
    #
    # The merge is the one call here that was unguarded, and Gitea answers a refusal with 405
    # and the reason in the body. urllib raises HTTPError, which stringifies as "HTTP Error
    # 405: Method Not Allowed" and throws the body away, so the operator got a status line
    # describing an HTTP verb for a refusal that was actually "The head branch is behind the
    # base branch". That happened twice on 16 SEP and cost an evening.
    #
    # So: say what Gitea said. And for the one refusal that has an obvious remedy - a branch
    # that main has moved past - take it, once, then merge. Updating a branch is a merge from
    # main into it, which changes the head commit, so CI has to pass again on the new commit
    # before the deploy gate will accept it; that is the gate working, and the message says so
    # rather than leaving somebody to guess why a green pull request stopped being green.
    def merge_now():
        gitea_api(base + '/merge', {'Do': 'merge', 'delete_branch_after_merge': False},
                  method='POST', token_file=APPROVER_TOKEN)

    def refusal(exc):
        try:
            detail = json.loads(exc.read() or b'{}')
        except (ValueError, OSError):
            detail = {}
        return str(detail.get('message') or detail.get('error') or '').strip()

    try:
        merge_now()
    except urllib.error.HTTPError as exc:
        why = refusal(exc)
        if 'behind' not in why.lower():
            raise ValueError(f'Gitea refused the merge of {repository} #{number}: '
                             + (why or f'HTTP {exc.code} with no reason given')) from exc
        print(f'  behind main   {why}')
        try:
            gitea_api(base + '/update', {'style': 'merge'}, method='POST',
                      token_file=APPROVER_TOKEN)
        except urllib.error.HTTPError as update_exc:
            raise ValueError(f'{repository} #{number} is behind main and could not be '
                             'updated: ' + (refusal(update_exc) or f'HTTP {update_exc.code}')
                             + f'. Update the branch in Gitea and re-run: '
                               f'sudo c3tctl approve {repository} {number}') from update_exc
        moved = gitea_api(base)['head']['sha']
        raise ValueError(
            f'  updated     {repository} #{number} onto main; its head is now {moved[:12]}.\n'
            '  not merged  that is a new commit, so the sealed worker has to pass it before '
            'the deploy gate will take it.\n'
            f'  next        sudo c3tctl approve {repository} {number}   (once c3t/exercise '
            'is green on the new commit; c3t-ci.timer picks it up within two minutes)')
    merged = gitea_api(base)
    print(f'  approved as {who}' if approved else
          f'  no approval  {who} opened this one, and Gitea never lets an author approve '
          f'their own; the branch rule required none')
    print(f'  merged      {repository} main <- {pull["head"]["ref"]} '
          f'({(merged.get("merge_commit_sha") or "")[:12]})')
    if repository == 'c3t-roster':
        print('  c3t-roster.timer applies it within five minutes; '
              'sudo c3tctl roster sync does it now')
    elif repository == 'c3t-lessons':
        print('  c3t-sections.timer builds the boards at 1545; '
              'sudo c3tctl sections --date <date> does it now')


def platform_status(repository, sha):
    """The newest c3t/exercise status posted by the platform account, or None.

    Gitea lets any collaborator post any context on any commit they can push to, and the
    aggregate /status endpoint reports whatever is newest regardless of who wrote it. So a
    green tick is not by itself evidence the sealed worker ran: every cadet has write access
    to c3t-roster and could post a c3t/exercise success on their own commit. Only a status
    whose creator is the platform account means anything, and only the newest one, because
    ids break the tie when a run starts and finishes in the same second.
    """
    newest = None
    for page in range(1, 21):
        statuses = gitea_api(f'/repos/c3t/{repository}/commits/{sha}/statuses?limit=50&page={page}')
        for status in statuses:
            if status.get('context') == 'c3t/exercise' and status.get('creator', {}).get('login') == 'c3t-platform':
                if newest is None or int(status.get('id', 0)) > int(newest.get('id', 0)):
                    newest = status
        if len(statuses) < 50:
            break
    return newest


def ci_passed(repository, sha):
    latest = platform_status(repository, sha)
    if not latest or latest['status'] != 'success':
        raise ValueError(f'{sha}: Gitea c3t/exercise CI has not passed for this exact commit')
    return latest


MONTHS = {name: number for number, name in enumerate(
    ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}
DAY_MONTH_YEAR = re.compile(r'(\d{1,2})([a-z]{3})(\d{2}|\d{4})?')


def date_arg(value, today=None):
    """Accept ISO dates and the way the team actually writes them.

    today, tomorrow and yesterday; 2026-09-11; and 11SEP2026, 11sep26 or 11SEP, in any
    case and with spaces, hyphens, slashes, commas and dots ignored. ISO is tried first, so
    nothing that used to parse stops parsing.

    A missing year means whichever such date is nearest to today. It used to mean the
    current year, which was right for exactly as long as the season sat inside one: in
    December `07JAN` is next month, and it was being read as eleven months ago.
    """
    text = value.strip()
    today = today or dt.date.today()
    relative = {'today': 0, 'tomorrow': 1, 'yesterday': -1}.get(text.lower())
    if relative is not None:
        return today + dt.timedelta(days=relative)
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        pass
    match = DAY_MONTH_YEAR.fullmatch(re.sub(r'[\s\-/,.]', '', text.lower()))
    if match and match.group(2) in MONTHS:
        day, month, year = match.groups()
        try:
            if year is None:
                candidates = []
                for candidate in (today.year - 1, today.year, today.year + 1):
                    try:
                        candidates.append(dt.date(candidate, MONTHS[month], int(day)))
                    except ValueError:              # 29 FEB in a year that has none
                        continue
                if not candidates:
                    raise ValueError(f'there is no {day} {month.upper()}')
                return min(candidates, key=lambda date: abs((date - today).days))
            year = int(year)
            return dt.date(year + 2000 if year < 100 else year, MONTHS[month], int(day))
        except ValueError as exc:
            raise argparse.ArgumentTypeError(f'{value!r}: {exc}') from None
    raise argparse.ArgumentTypeError(
        f'{value!r} is not a date. Use 2026-09-11, 11SEP2026, 11sep26, 11SEP, '
        'today, tomorrow or yesterday.')


def manifest_files(checkout, day):
    import yaml
    paths = []
    for path in sorted((checkout / 'exercises').glob('*/exercise.yml')):
        if path.is_symlink():
            raise ValueError(f'symlink exercise manifest: {path}')
        doc = yaml.safe_load(path.read_text())
        if not isinstance(doc, dict):
            raise ValueError(f'{path}: manifest must be a mapping')
        if str(doc.get('date')) == str(day):
            if doc.get('draft') is not False:
                raise ValueError(f'{path}: set draft: false only after authoring and validating the targets')
            if doc.get('id') != path.parent.name:
                raise ValueError(f'{path}: id must match its directory')
            if not (path.parent / 'offline/README.md').is_file():
                raise ValueError(f'{path}: missing offline/README.md')
            paths.append((path, doc))
    return paths


def file_hash(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def content_hashes(folder):
    result = {}
    for path in Path(folder).rglob('*'):
        if path.is_symlink():
            raise ValueError('Exercise trees cannot contain symlinks')
        if path.is_file() and path.name != '.source-commit':
            result[path.relative_to(folder).as_posix()] = file_hash(path)
    return result


def promote_images(sha):
    job = DATA / 'ci/jobs/c3t-exercises' / sha
    receipt = json.loads((job / 'result.json').read_text())
    if receipt.get('sha') != sha or receipt.get('passed') is not True:
        raise ValueError('No locally verified CI receipt for this exact commit')
    images = receipt.get('images', [])
    if images:
        archive = job / 'images.tar'
        if archive.is_symlink() or file_hash(archive) != receipt.get('image_archive_sha256'):
            raise ValueError('Tested image archive missing or digest mismatch; rerun CI')
        run(['docker', 'image', 'load', '--input', archive], capture_output=True)
        for item in images:
            found = run(['docker', 'image', 'inspect', '--format', '{{.Id}}', item['reference']], capture_output=True).stdout.strip()
            if found != item['id']:
                raise ValueError('Loaded image differs from tested image: ' + item['reference'])


# The Section Leader's block runs to the end of the night now, not to 1750. 1750 is when
# conditional release begins, not when the block stops: a cadet still working at 1800 is
# working inside their section's board, and closing it at 1750 marked them absent from the
# half hour they were actually being taught in.
SECTION_OPENS, SECTION_CLOSES = dt.time(17, 15), dt.time(18, 20)


def board_minutes():
    """How long a Drill Board is open, in minutes, plus a little slack.

    The slack is because a cadet who starts their box at 1715 exactly is the exception; one
    who starts at 1719 and is still working at 1820 is the rule, and `c3t extend` should be
    for a deliberate choice rather than for the clock being wrong.
    """
    opens = dt.datetime.combine(dt.date(2000, 1, 1), SECTION_OPENS)
    closes = dt.datetime.combine(dt.date(2000, 1, 1), SECTION_CLOSES)
    return int((closes - opens).total_seconds() // 60) + 10


def board_definition(day, section, plan, sha):
    """One merged section plan as an exercise definition. Data only, by construction.

    A drill is text, and text is all a Section Leader ever writes here. What changed when
    boards gained targets is not that a plan describes a machine - it still cannot - but
    that it may name one, from deploy/targets/catalogue.yml. The image, the profile, the
    limits and the flag path below are all read out of that catalogue by key. There is
    still no checker path anywhere in a board, and there is no way to put one there.
    """
    zone = __import__('zoneinfo').ZoneInfo(read_config().get('timezone', 'America/New_York'))
    sys.path.insert(0, str(SOURCE))
    from schedule import DAYS
    topic = next((d['topic'] for d in DAYS if d['date'] == str(day)), 'Section training')
    focus = plan.get('focus') or topic
    return {
        'id': f'section-{day}-{section}',
        'date': str(day),
        'lesson': topic,
        'lead': plan.get('submitted_by') or f'{section.capitalize()} Section Leader',
        'title': f'{section.capitalize()} section drills - {focus}',
        'mode': 'practice',
        'opens': dt.datetime.combine(day, SECTION_OPENS, zone).isoformat(),
        'closes': dt.datetime.combine(day, SECTION_CLOSES, zone).isoformat(),
        # The box has to outlast the block it is for.
        #
        # manifest_target takes ttl_minutes from the catalogue, which is 45 - comfortable
        # when a board ran 1715 to 1750. The block runs to 1820 now, so a 45-minute box died
        # at 1800 and took the last twenty minutes of the Section Leader's own time with it,
        # mid-drill, for every cadet at once. Derived from the window rather than written
        # down again, so the next schedule change carries it.
        'target': (dict(catalogue.manifest_target(plan['target']),
                        ttl_minutes=board_minutes()) if plan.get('target')
                   else {'profile': 'none'}),
        'tasks': [board_task(index, spec, plan.get('target'))
                  for index, spec in enumerate(plan.get('drill_specs')
                                               or [{'text': d, 'verify': 'manual'}
                                                   for d in plan['drills']], 1)],
        'origin': 'section-plan',
        'section': section,
        'source_commit': sha,
    }


def board_task(index, spec, target):
    """One drill as one task.

    What the plan decides: the words, how it is graded, which of the catalogue's hiding
    places a flag goes in, and what an answer drill accepts. What it never decides: a path,
    an image, or anything that is run. The path below is built here from the catalogue.
    """
    task = {'id': index, 'text': spec['text'], 'tier': 'all',
            'verify': spec.get('verify', 'manual'), 'points': 10}
    if task['verify'] == 'flag':
        if not target:
            raise ValueError(f'drill {index} is flag-verified but the plan names no target')
        task['flag_location'] = catalogue.flag_location(target, index, spec.get('where'))
    if task['verify'] == 'answer':
        answers = [str(answer) for answer in (spec.get('answers') or [])]
        if not answers:
            raise ValueError(f'drill {index} is answered but the plan lists no accepted answer')
        task['answers'] = answers
        task['answer_exact'] = bool(spec.get('exact'))
    return task


def stage_board(definition, target):
    """Write the board where runner.manifest() can find it, so `c3t start` has a box.

    A board with no target is still never written here, which is why a plain three-drill
    night behaves exactly as it did: the runner cannot resolve it and refuses to start it.

    Rewritten in place on every compile rather than refused like a CI-tested exercise. A
    Section Leader who corrects a plan at 1600 should get the corrected board, and the
    thing that actually protects a running instrument is the API: /internal/exercises
    returns 409 once a drill has been signed off, and this only runs after that succeeds.
    """
    staged = DATA / 'exercises' / definition['id']
    temporary = staged.with_name(staged.name + '.staging')
    if temporary.exists():
        shutil.rmtree(temporary)
    (temporary / 'targets').mkdir(parents=True)
    atomic_write(temporary / 'exercise.yml', yaml.safe_dump(definition, sort_keys=False), mode=0o640)
    atomic_write(temporary / 'targets/docker-compose.yml', catalogue.compose(target), mode=0o640)
    # Validated from disk, as the runner will read it, before it replaces anything live.
    sys.path.insert(0, str(SOURCE / 'deploy'))
    from runner.service import validate_exercise
    validate_exercise(temporary / 'exercise.yml')
    if staged.exists():
        shutil.rmtree(staged)
    temporary.rename(staged)
    return staged


def publish_plans():
    """Open or update the pull request for every plan a Section Leader wrote at the shell.

    This is the half of `c3t plan` that cannot live in the API. A workspace cannot reach
    Gitea, and the API is the last component that should hold a credential for it, so the
    plan is stored and this - running as root on the host where the credential already is -
    turns it into a pull request against c3t-lessons. The XO still merges it.

    One branch per date and section, so a Section Leader who writes the plan again updates
    the pull request already open rather than opening a second one beside it.

    A plan that fails here is marked failed with the reason, and `c3t plan --show` prints
    that reason to the person who wrote it. Silence would leave somebody believing they had
    submitted something.
    """
    sys.path.insert(0, str(SOURCE))
    import sectionplans
    pending = request('/internal/plans')['plans']
    if not pending:
        return []
    done = []
    for row in pending:
        date, section = str(row['practice_date']), row['section']
        path = f'sections/{date}/{section}.yml'
        try:
            # Validated again here, against this host's copy of the validator rather than
            # the API image's. They are the same file, and this is the one that has to be
            # right, because what goes past this line is what the XO reads.
            sectionplans.validate_blob(path, row['body'])
            pull = plan_pull_request(path, date, section, row)
            payload = {'practice_date': date, 'section': section, 'state': 'submitted',
                       'pull_number': pull['number'], 'pull_url': pull.get('html_url')}
            print(f"  ++ {path}  pull request #{pull['number']}  by {row['uid']}")
        except Exception as exc:                                   # noqa: BLE001
            payload = {'practice_date': date, 'section': section, 'state': 'failed',
                       'detail': str(exc)[:400]}
            print(f'  !! {path}: {exc}', file=sys.stderr)
        request('/internal/plans/result', payload)
        done.append(payload)
    return done


def mirror_target_requests():
    """Write the open box requests where the login banner can read them.

    The banner is deliberately local and fast - roster state and the schedule and nothing
    else - because a banner that can hang is a login that can hang. So this keeps a small
    file beside the AI watch ledger, refreshed by the same five-minute timer that carries
    plans to Gitea, and motd.py reads that rather than the database.
    """
    import grp
    try:
        requests = request('/internal/target-requests')['requests']
    except Exception as exc:                                        # noqa: BLE001
        print(f'  !! box requests not refreshed: {exc}', file=sys.stderr)
        return []
    path = DATA / 'target-requests.json'
    atomic_write(path, json.dumps(requests, indent=2, default=str), mode=0o640)
    try:
        os.chown(path, 0, grp.getgrnam('c3t-admin').gr_gid)
    except (KeyError, PermissionError, OSError):
        pass
    return requests


def target_requests(args):
    """`c3tctl targets`: what Section Leaders have asked for, and closing one out."""
    if args.action == 'list':
        rows = request('/internal/target-requests')['requests']
        if not rows:
            print('No open box requests.')
            return
        for row in rows:
            when = str(row['created_at'])[:10]
            print(f"  #{row['id']}  {row['section']:<6} {row['uid']:<18} {row['state']:<9} {when}")
            print(f"      {row['summary']}")
            if row.get('detail'):
                print(f"      {row['detail']}")
            if row.get('practice_date'):
                print(f"      wanted for {row['practice_date']}")
        print('\n  sudo c3tctl targets building|done|declined N --note "..."')
        return
    if not args.number:
        raise ValueError('Name the request number, as shown by `sudo c3tctl targets list`')
    print(request('/internal/target-requests/decide',
                  {'id': args.number, 'state': args.action, 'note': args.note,
                   'decided_by': os.environ.get('SUDO_USER') or 'c3t-platform'}))
    mirror_target_requests()


def plan_pull_request(path, date, section, row):
    """Write the plan onto its own branch and make sure a pull request points at it."""
    repository = '/repos/c3t/c3t-lessons'
    branch = f'plan-{date}-{section}'
    encoded = base64.b64encode(row['body'].encode()).decode()
    quoted = urllib.parse.quote(path)
    existing = None
    try:
        existing = gitea_api(f'{repository}/contents/{quoted}?ref={urllib.parse.quote(branch)}')
    except Exception:                                              # noqa: BLE001 - no branch yet
        pass
    body = {'message': f'{section.capitalize()} drills for {date}', 'content': encoded}
    if existing:
        gitea_api(f'{repository}/contents/{quoted}',
                  {**body, 'branch': branch, 'sha': existing['sha']}, method='PUT')
    else:
        try:
            gitea_api(f'{repository}/contents/{quoted}',
                      {**body, 'branch': 'main', 'new_branch': branch}, method='POST')
        except Exception:                                          # branch exists, file does not
            gitea_api(f'{repository}/contents/{quoted}', {**body, 'branch': branch}, method='POST')
    for pull in gitea_api(f'{repository}/pulls?state=open&limit=50'):
        if pull['head']['ref'] == branch:
            return pull
    return gitea_api(f'{repository}/pulls', {
        'head': branch, 'base': 'main',
        'title': f'{section.capitalize()} drills for {date}',
        'body': f"""Written by {row['uid']} with `c3t plan` and carried here by the platform, because a
workspace cannot reach Gitea and the API holds no credential for it.

The file was validated twice before it arrived: once by the API as it was written, and once
by the host against its own copy of the validator. CI runs the same one again.

Merging it prints {section} section's slide for {date} and creates their Drill Board."""},
        method='POST')


def lesson_defaults(day):
    """The drills and default box a lesson ships for a section that filed no plan.

    Returns (drills_by_section, target) or (None, None) on a date that is not a lesson -
    a review night, a workshop, the reassessments - where there is nothing to fall back to.
    """
    sys.path.insert(0, str(SOURCE))
    try:
        from schedule import DAYS
        row = next((d for d in DAYS if d['date'] == str(day)), None)
        if not row or not row.get('slug'):
            return None, None
        import lessondata
        lesson = lessondata.load_lesson(row['slug'])
    except Exception as exc:                                       # noqa: BLE001
        print(f'  !! no lesson defaults for {day}: {exc}', file=sys.stderr)
        return None, None
    return lesson.get('section_drills') or None, lesson.get('section_target')


def section_boards(day):
    """Compile the section plans for one date into Drill Boards, and fill the gaps.

    A board with no target is a practices row and its drills in the database and nothing
    else. It is not written under /srv/c3t/exercises, so runner.manifest() cannot resolve it
    and `c3t start` refuses - there is nothing to start.

    A board whose plan names a catalogue target is staged, so the cadet gets a real box on
    their own /24 for the block. What is staged is written here from the catalogue, not
    copied from the plan.

    WHAT HAPPENS WHEN NOBODY FILES A PLAN. Until now, nothing: the section had a slide and
    the range had no idea the block existed, so a Section Leader who ran out of week left
    their cadets with a projector and thirty-five minutes. The lesson already ships three
    drills per section for exactly that case - they have always been on the slide - so those
    now become a board too, with the lesson's own default box under them and as much of the
    grading done by the platform as the drills allow.

    A filed plan always wins. The board id is the same either way, so a plan merged at 1650
    replaces the default the 1545 run made, and the only thing that freezes a board is a
    drill somebody has already signed off. A plan that says `range: false` is a decision, not
    a gap, and is left alone.

    Reads only sections/*.yml out of the XO-merged main branch of c3t-lessons. One bad
    plan is reported and skipped; it never stops the other three sections.
    """
    checkout = DATA / 'lesson-source'
    if not (checkout / '.git').is_dir():
        print(f'No section-plan checkout at {checkout}; no Drill Boards for {day}.')
        return []
    sha = approved_checkout(checkout, read_config().get('lesson_branch', 'main'))
    sys.path.insert(0, str(SOURCE))
    import sectionplans
    plans, problems = sectionplans.load_all(plan_dir=str(checkout / 'sections'))
    for path, message in problems:
        print(f'  !! {path}: {message}', file=sys.stderr)
    made, covered = [], set()
    for (date, section), plan in sorted(plans.items()):
        if date != str(day):
            continue
        if not plan['range']:
            # A decision, not a gap. Do not hand this section a default board tonight.
            covered.add(section)
            print(f'  -- {section}: plan says range: false; slide only')
            continue
        definition = board_definition(day, section, plan, sha)
        try:
            request('/internal/exercises', {'definition': definition})
        except Exception as exc:
            # A 409 means a drill has already been signed off tonight and the instrument
            # is closed. That is the correct refusal; the other three boards still land.
            print(f'  !! {definition["id"]}: {exc}', file=sys.stderr)
            continue
        made.append(definition['id'])
        note = ''
        if plan.get('target'):
            try:
                stage_board(definition, plan['target'])
                note = f"  target {plan['target']}"
            except Exception as exc:
                # The board still exists and is still signed off by hand; it just has no
                # box. Saying so is the point - a silent fall back to a manual night is how
                # a Section Leader finds out at 1716 in front of their section.
                print(f'  !! {definition["id"]}: target not staged ({exc}); drills only',
                      file=sys.stderr)
        print(f'  ++ {definition["id"]}  {len(definition["tasks"])} drills  '
              f'{definition["lead"]}{note}')
        covered.add(section)

    defaults, default_target = lesson_defaults(day)
    for section in sorted(set(sectionplans.SECTION_KEYS) - covered) if defaults else []:
        entries = defaults.get(section) or []
        if not entries:
            continue
        plan = {'drills': [sectionplans.drill_text(entry) for entry in entries],
                'drill_specs': [sectionplans.drill_spec(entry) for entry in entries],
                'target': default_target, 'range': True, 'submitted_by': None}
        try:
            definition = board_definition(day, section, plan, sha)
        except Exception as exc:                                   # noqa: BLE001
            # A lesson naming a box this range does not have, or a flag drill with nowhere
            # to put a flag. The other sections still get theirs.
            print(f'  !! {section}: default board not built ({exc}); slide only', file=sys.stderr)
            continue
        definition['source'] = 'lesson-default'
        try:
            request('/internal/exercises', {'definition': definition})
        except Exception as exc:                                   # noqa: BLE001
            print(f'  !! {definition["id"]}: {exc}', file=sys.stderr)
            continue
        made.append(definition['id'])
        note = ''
        if default_target:
            try:
                stage_board(definition, default_target)
                note = f'  target {default_target}'
            except Exception as exc:                               # noqa: BLE001
                print(f'  !! {definition["id"]}: target not staged ({exc}); drills only',
                      file=sys.stderr)
        graded = sum(1 for task in definition['tasks'] if task['verify'] != 'manual')
        print(f'  ++ {definition["id"]}  {len(definition["tasks"])} drills  '
              f'{definition["lead"]} (lesson default, {graded} graded by the platform){note}')

    if not made:
        print(f'No Drill Boards for {day}; the 1715 block runs off the projector.')
    return made


def deploy(day):
    # Boards first and unconditionally: they are the 1715 block and they exist on nights
    # with no team PE at all, so they must not sit behind the early return below.
    try:
        section_boards(day)
    except Exception as exc:
        print(f'Drill Boards skipped: {exc}', file=sys.stderr)
    # A lab night next. The lab is the platform's own content, proven on this range and
    # staged from the installed tree, so it does not wait on Gitea or on the sealed worker
    # below - and a failure there must not cost the night its lab. Its own failure is kept
    # and raised at the end, so the timer that ran this fails and the brief says so.
    lab_failure = None
    try:
        labs_staged = __import__('labs').stage(day)
    except Exception as exc:                                       # noqa: BLE001
        labs_staged, lab_failure = [], exc
    try:
        deploy_authored(day, bool(labs_staged))
    finally:
        if lab_failure:
            raise ValueError(f'the lab was {lab_failure}')


def deploy_authored(day, lab_night=False):
    """Stage the exercises authored in c3t-exercises for a date: the fall's, and any since."""
    checkout = DATA / 'exercise-source'
    sha = approved_checkout(checkout, read_config()['exercise_branch'])
    # Stage the bytes CI tested, not the working tree. ci_controller ships the sealed worker
    # a `git archive` of the commit, and git archive honours .gitattributes export-ignore
    # while reading the checked-out tree does not. Reading the checkout here let a pull
    # request add `exercises/<id> export-ignore`, hide the exercise from the worker entirely,
    # and still have it staged on the range on the strength of a green check that never saw
    # it. Materialising the same archive makes the tested tree and the deployed tree
    # identical by construction, so an export-ignored path is simply not deployed either.
    with tempfile.TemporaryDirectory(prefix='c3t-deploy-') as workdir:
        tested = Path(workdir) / 'tree'
        tested.mkdir()
        archive = Path(workdir) / 'source.tar'
        run(['git', '-C', str(checkout), 'archive', '--format=tar', '--output', str(archive), sha],
            capture_output=True)
        # The tar binary, not tarfile.extractall: Python 3.10 has no `filter=` and this
        # archive is built from pull-request content. GNU tar refuses absolute and ..
        # member names on its own.
        run(['tar', '-C', str(tested), '-xf', str(archive)], capture_output=True)
        deploy_tested(tested, sha, day, lab_night)


def deploy_tested(tested, sha, day, lab_night=False):
    definitions = manifest_files(tested, day)
    if not definitions:
        if not lab_night:
            print(f'No exercise for {day}; calendar attendance remains available.')
        return
    receipt = ci_passed('c3t-exercises', sha)
    # Refuse malformed manifests/build definitions before publishing any API state.
    sys.path.insert(0, str(SOURCE / 'deploy'))
    from runner.service import validate_exercise
    from app.api import validate_definition
    for path, definition in definitions:
        validate_exercise(path)
        validate_definition(definition)
        existing = DATA / 'exercises/exercises' / definition['id']
        if existing.exists() and content_hashes(existing) != content_hashes(path.parent):
            raise ValueError(f'{definition["id"]} is already staged with different content; use a new versioned id')
    promote_images(sha)
    for path, definition in definitions:
        staged = DATA / 'exercises/exercises' / definition['id']
        if not staged.exists():
            temporary = staged.with_name(staged.name + '.staging')
            if temporary.exists():
                raise ValueError(f'Interrupted stage at {temporary}; inspect it before retrying')
            shutil.copytree(path.parent, temporary)
            atomic_write(temporary / '.source-commit', sha + '\n')
            temporary.rename(staged)
        bundle = DATA / 'offline' / (definition['id'] + '.tar.gz')
        with tarfile.open(str(bundle) + '.new', 'w:gz') as tar:
            tar.add(path.parent / 'offline', arcname=definition['id'])
            tar.add(path, arcname=definition['id'] + '/exercise.yml')
            if (path.parent / 'files').is_dir():
                tar.add(path.parent / 'files', arcname=definition['id'] + '/files')
        os.replace(str(bundle) + '.new', bundle)
        definition['source_commit'] = sha
        request('/stage', {'exercise': definition}, runner=True)
        request('/internal/exercises', {'definition': definition})
    state = {'date': str(day), 'commit': sha, 'ci_url': receipt.get('target_url'),
             'exercises': [d['id'] for _, d in definitions], 'deployed_at': dt.datetime.now(dt.timezone.utc).isoformat()}
    atomic_write(DATA / 'last-deploy.json', json.dumps(state, indent=2))
    request('/internal/health-state', {'name': 'deployment', 'data': state})
    print(json.dumps(state, indent=2))


BACKUPS = Path('/var/lib/c3t/backups')
# /data/c3t-backup.zip inside the Gitea container: the one place its `git` user can write
# that this host can also read.
GITEA_DUMP = DATA / 'gitea/c3t-backup.zip'
BACKUP_LOCK = Path('/run/c3t-backup-run.lock')
# The newest snapshots that age alone may never remove. See prune_snapshots.
KEEP_SNAPSHOTS = 2
# What a restore cannot do without. A dump that lists none of these is not this database.
BACKUP_TABLES = ('cadets', 'practices', 'attendance', 'submissions', 'audit_log')
# Cadet home directories. The handbook told every cadet "your home is backed up weekly" from
# the first night, and no snapshot ever held one.
HOMES = DATA / 'workspaces'
# A backup of somebody's work, not of what they downloaded. A wordlist or a disk image is
# one command away again; a semester of notes and scripts is not.
HOME_FILE_LIMIT_KB = 50 * 1024
# Above this a single home is left out and named, and above the total the largest are.
# Snapshots live on the disk the range runs on, and two are kept.
HOME_LIMIT_BYTES = 2 * 1024 ** 3
HOMES_LIMIT_BYTES = 20 * 1024 ** 3
# Never worth restoring, and the first thing to grow once there is a browser.
HOME_SELECT = ("find . -xdev -path ./.cache -prune -o "
               "\\( -type d -o -type l -o -type f -size -%dk \\)" % HOME_FILE_LIMIT_KB)


def complete_snapshots(base):
    """Finished snapshots under `base`, oldest first, as (taken, path).

    The name is the only thing that says a snapshot is finished: a run writes into
    `<stamp>.partial` and renames it once everything in it has been checked.
    """
    found = []
    for entry in base.iterdir() if base.is_dir() else []:
        try:
            taken = dt.datetime.strptime(entry.name, '%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
        found.append((taken, entry))
    return sorted(found)


def backup_lock():
    """One backup at a time, whoever started it.

    The unit already runs under flock, but only the unit: `sudo c3tctl backup` from a shell
    never took that lock. That mattered little while a run only ever added things. Now a run
    clears the last run's wreckage first, and wreckage is indistinguishable from another
    run's work in progress unless something guarantees there is no other run.
    """
    handle = BACKUP_LOCK.open('w')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise ValueError('another backup is already running; let it finish') from None
    return handle


def check_postgres_dump(path):
    """Refuse a database dump that a restore could not read."""
    with path.open('rb') as stream:
        if stream.read(5) != b'PGDMP':
            raise ValueError(f'{path.name} is not a PostgreSQL custom-format dump')
    # pg_restore reads the archive's own table of contents. A dump truncated by a full disk
    # or a killed container still starts with the right five bytes.
    #
    # Opened a second time on purpose. The child reads the descriptor, not Python's buffer,
    # and after the read above the descriptor is wherever the buffer stopped filling. A
    # seek(0) that lands inside the buffer moves Python's idea of the position and leaves
    # the descriptor where it was, so pg_restore would be handed the tail of the file.
    with path.open('rb') as stream:
        listing = compose('exec', '-T', 'c3t-db', 'pg_restore', '--list', stdin=stream,
                          capture_output=True, check=False)
    if listing.returncode != 0:
        detail = (listing.stderr or '').strip().splitlines()
        raise ValueError(f'{path.name} does not list: ' + (detail[-1] if detail else 'pg_restore failed'))
    tables = {line.split()[6] for line in listing.stdout.splitlines()
              if ' TABLE DATA ' in line and len(line.split()) > 6}
    missing = [name for name in BACKUP_TABLES if name not in tables]
    if missing:
        raise ValueError(f'{path.name} carries no data for: ' + ', '.join(missing))


def check_gitea_dump(path):
    """Refuse a Gitea dump that a restore could not read."""
    try:
        with zipfile.ZipFile(path) as archive:
            damaged = archive.testzip()
            if damaged:
                raise ValueError(f'{path.name}: {damaged} fails its checksum')
            names = set(archive.namelist())
            if 'gitea-db.sql' not in names or not archive.getinfo('gitea-db.sql').file_size:
                raise ValueError(f'{path.name} has no database in it')
    except (zipfile.BadZipFile, OSError) as error:
        raise ValueError(f'{path.name} is not a readable zip: {error}') from None


def gitea_dump(destination, attempts=3, pause=10):
    """Gitea's supported live dump, checked, at `destination`.

    Two faults met here on 15 NOV 2026 and between them cost three weeks of backups.

    The first is small and will happen again. `gitea dump` packs its data directory by
    listing it and then reading each file, and that directory holds the SQLite database.
    While a write is in flight SQLite keeps a journal beside it, which exists for
    milliseconds. List during a write, read after it, and the dump dies on a file that is
    no longer there. Nothing is wrong and the next attempt succeeds, so it is retried.

    The second turned one bad night into every night. The dying dump left half a zip
    behind, `gitea dump` refuses to start when its output file exists, and the only line
    that removed the file ran after a successful copy. So the file is removed before every
    attempt and after every attempt, whichever way the attempt went.

    `gitea dump` stays because it is Gitea's own supported way to capture a running
    instance. Copying a live sqlite file is not a backup.
    """
    problem = 'no attempt was made'
    for attempt in range(1, attempts + 1):
        GITEA_DUMP.unlink(missing_ok=True)
        try:
            result = compose('exec', '-T', '--user', 'git', 'c3t-gitea', 'gitea', 'dump',
                             '--config', '/data/gitea/conf/app.ini',
                             '--file', '/data/c3t-backup.zip', '--tempdir', '/tmp',
                             capture_output=True, check=False)
            if result.returncode == 0:
                check_gitea_dump(GITEA_DUMP)
                shutil.copy2(GITEA_DUMP, destination)
                return attempt
            said = ((result.stderr or '') + (result.stdout or '')).strip().splitlines()
            fatal = [line for line in said if '[F]' in line]
            problem = (fatal or said or ['gitea dump exited %d' % result.returncode])[-1].strip()
        except (ValueError, OSError) as error:
            problem = str(error)
        finally:
            GITEA_DUMP.unlink(missing_ok=True)
        if attempt < attempts:
            print(f'Gitea dump attempt {attempt} of {attempts} failed: {problem}', file=sys.stderr)
            time.sleep(pause)
    raise ValueError(f'the Gitea dump failed {attempts} times running. Last: {problem}')


def home_owners():
    """Whose home is whose: {account: (unix uid, unix gid)}, for every account there has been.

    Departed accounts as well as current ones. A cadet who left in October still has a
    home here with a season of work in it, and it is the one nobody will think to ask
    about until it is gone.
    """
    try:
        records = json.loads((DATA / 'roster-state.json').read_text())
    except (OSError, ValueError):
        return {}
    return {row['uid']: (int(row['unix_uid']), int(row['unix_gid']))
            for row in records if row.get('unix_uid')}


def as_owner(script, home, owner, **kwargs):
    """Run a shell pipeline inside a cadet's home, as that cadet.

    As the cadet and not as root, because the tree is theirs to arrange. A symlink swapped
    in for a file between the listing and the read would have root copy whatever it points
    at into an archive that is later unpacked into that cadet's home; as the cadet, the
    worst a link can reach is something they could already read.

    The working directory is entered as root before privileges are dropped. It has to be:
    /srv/c3t/workspaces is closed to everybody else, so a cadet cannot walk to their own
    home from outside a container, only be put in it.
    """
    uid, gid = owner
    return subprocess.run(['sh', '-c', script], cwd=home, user=uid, group=gid, extra_groups=[],
                          stdin=subprocess.DEVNULL, **kwargs)


def home_size(home, owner):
    """(bytes, files) of what would be archived from one home."""
    result = as_owner(HOME_SELECT.replace('-type d -o -type l -o ', '') + " -printf '%s\\n'",
                      home, owner, capture_output=True, text=True)
    sizes = [int(line) for line in result.stdout.split() if line.isdigit()]
    return sum(sizes), len(sizes)


def archive_homes(destination):
    """One archive per cadet under `destination`. Returns what was kept and what was not.

    Nothing here may fail the backup of everything else. A home that cannot be read, or is
    too large, is left out and named in homes.json, in the output of the run, and by
    `c3tctl restore`; the database and Gitea are still worth having without it.

    The archives are owned by root. These accounts have a disk quota on this filesystem,
    and a copy that kept their ownership would be charged to them: a cadet at 6 GB would
    find themselves at 12 and unable to save.

    The demo account is left out. It is wiped every night on purpose.
    """
    destination.mkdir(mode=0o700)
    owners = home_owners()
    sized, skipped = [], {}
    for home in sorted(HOMES.iterdir()) if HOMES.is_dir() else []:
        user = home.name
        if user == 'demo' or not home.is_dir() or home.is_symlink():
            continue
        if user not in owners:
            # An unused visitor slot is an empty directory and not worth a line every week.
            if any(home.iterdir()):
                skipped[user] = 'no account on the roster owns it'
            continue
        try:
            size, files = home_size(home, owners[user])
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            skipped[user] = f'could not be read: {error}'
            continue
        if size > HOME_LIMIT_BYTES:
            skipped[user] = f'{size // 2 ** 20} MB of files under {HOME_FILE_LIMIT_KB // 1024} MB each; the limit is {HOME_LIMIT_BYTES // 2 ** 30} GB'
            continue
        sized.append((size, files, user, home))
    included, total = {}, 0
    for size, files, user, home in sorted(sized):
        if total + size > HOMES_LIMIT_BYTES:
            skipped[user] = f'the {HOMES_LIMIT_BYTES // 2 ** 30} GB allowed for all homes was reached before it'
            continue
        archive = destination / f'{user}.tar.gz'
        with archive.open('wb') as stream:
            # --ignore-failed-read: a cadet has sudo in their workspace, so a home can hold
            # a file its owner cannot read. Two of the first seventeen did. That file is
            # left out and counted; it must not cost them the rest of their home.
            result = as_owner(HOME_SELECT + ' -print0 | tar --null --no-recursion --files-from=- '
                              '--ignore-failed-read --create --gzip --file=-', home, owners[user],
                              stdout=stream, stderr=subprocess.PIPE, text=True)
        # 1 is tar saying a file changed while it was being read, which on a live home is
        # Tuesday. Anything else means the archive cannot be trusted.
        if result.returncode not in (0, 1):
            archive.unlink(missing_ok=True)
            said = (result.stderr or '').strip().splitlines()
            skipped[user] = 'tar failed: ' + (said[-1] if said else f'exit {result.returncode}')
            continue
        os.chmod(archive, 0o600)
        unreadable = sum(1 for line in (result.stderr or '').splitlines()
                         if 'Cannot open' in line or 'Cannot stat' in line)
        included[user] = {'bytes': size, 'files': files, 'unreadable': unreadable}
        total += size
    return {'included': included, 'skipped': skipped, 'bytes': total,
            'file_limit_mb': HOME_FILE_LIMIT_KB // 1024}


def prune_snapshots(base, days, keep=KEEP_SNAPSHOTS):
    """Remove snapshots past retention, but never the newest `keep`.

    Retention was by age alone. After three weeks of failed runs both surviving snapshots
    were older than the limit, so the first run to succeed would have deleted every backup
    there was except the one it had just written and nobody had yet restored from. Age says
    when a snapshot may go. It does not get to decide there should be only one.
    """
    snapshots = complete_snapshots(base)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
    spared = {path for _, path in snapshots[-keep:]} if keep else set()
    removed = []
    for taken, path in snapshots:
        if path in spared or taken >= cutoff:
            continue
        if path.is_dir() and not path.is_symlink() and path.resolve().parent == base.resolve():
            shutil.rmtree(path)
            removed.append(path.name)
    return removed


def take_snapshot(base, cfg):
    """Write one snapshot under `base` and return its path. The caller holds the lock."""
    # Holding the lock, anything still called .partial belongs to a run that died. Each one
    # is a full database dump that no retention rule ever looked at, because retention only
    # reads names that parse as a finished snapshot.
    for wreck in sorted(base.glob('*.partial')):
        if wreck.is_dir() and not wreck.is_symlink():
            shutil.rmtree(wreck)
            print(f'Removed an interrupted snapshot: {wreck.name}')
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder = base / (stamp + '.partial')
    folder.mkdir(mode=0o700)
    try:
        # Counted either side of the dump, so the rehearsal below has something to hold the
        # restored database to that did not come out of the dump itself.
        before = restorecheck.live_counts()
        with (folder / 'c3t.dump').open('wb') as stream:
            compose('exec', '-T', 'c3t-db', 'pg_dump', '-U', 'postgres', '-Fc', 'c3t', stdout=stream)
        check_postgres_dump(folder / 'c3t.dump')
        atomic_write(folder / 'rows.json', json.dumps(
            restorecheck.recorded_counts(before, restorecheck.live_counts()), indent=2))
        tries = gitea_dump(folder / 'gitea.zip')
        if tries > 1:
            print(f'Gitea dump succeeded on attempt {tries}.')
        for name in ('artifacts', 'exercises', 'roster'):
            run(['rsync', '-a', '--safe-links', str(DATA / name) + '/', str(folder / name) + '/'])
        homes = archive_homes(folder / 'homes')
        atomic_write(folder / 'homes.json', json.dumps(homes, indent=2))
        locked = sum(1 for row in homes['included'].values() if row.get('unreadable'))
        print(f"Homes: {len(homes['included'])} archived, {homes['bytes'] // 2 ** 20} MB before compression"
              + (f'; {locked} hold a file their owner cannot read, which was left out' if locked else ''))
        for user, reason in sorted(homes['skipped'].items()):
            print(f'Home not backed up: {user}: {reason}')
        # Flag derivation and signing secrets are backed up separately, root-readable only.
        run(['tar', '-czf', folder / 'secrets.tar.gz', '-C', '/etc', 'c3t'])
        for name in ('identity-ledger.json', 'managed-users.json', 'roster-state.json', 'last-deploy.json'):
            if (DATA / name).exists():
                shutil.copy2(DATA / name, folder / name)
        checksum = {p.name: file_hash(p) for p in folder.iterdir() if p.is_file()}
        checksum.update({f'homes/{p.name}': file_hash(p) for p in sorted((folder / 'homes').glob('*.tar.gz'))})
        atomic_write(folder / 'SHA256.json', json.dumps(checksum, indent=2))
        # Restored before it is named, not after. "A directory is only labelled complete
        # when it is" used to mean every file had been written. It now means the files have
        # been put back together into a database and a Gitea that work.
        proof = restorecheck.prove(folder, name=stamp)
        print('Restore rehearsed: ' + restorecheck.describe(proof))
        complete = base / stamp
        folder.rename(complete)
    except BaseException:
        # A snapshot that is not finished is not kept. The next run starts from nothing
        # either way, and a folder of half a backup invites somebody to restore from it.
        shutil.rmtree(folder, ignore_errors=True)
        raise
    for name in prune_snapshots(base, cfg['backup_retention_days']):
        print(f'Removed a snapshot past retention: {name}')
    return complete


def backup(offhost=False):
    cfg = read_config()
    base = BACKUPS
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = backup_lock()
    try:
        complete = take_snapshot(base, cfg)
    finally:
        lock.close()
    if offhost:
        # Three states, not two. null means "nobody has set this up yet" and still fails
        # loudly, because a range that believes it has off-host copies and does not is the
        # failure this check exists to prevent. 'disabled' is a decision someone made and
        # wrote down, and it exits cleanly.
        if cfg.get('offhost_backup') == 'disabled':
            print('Off-host copy is disabled in config.yml; local backup only.')
            return
        if not cfg.get('offhost_backup'):
            raise ValueError('offhost_backup is not configured; local backup succeeded but off-host copy is required')
        run(['rsync', '-a', '-e', 'ssh -o BatchMode=yes -o StrictHostKeyChecking=yes', str(complete), cfg['offhost_backup']])
    print(f'Backup complete: {complete}')


def chosen_snapshot(name=None):
    """A finished snapshot by name, or the newest when no name is given."""
    snapshots = complete_snapshots(BACKUPS)
    if not snapshots:
        raise ValueError('there is no finished snapshot to restore from; take one: sudo c3tctl backup')
    if not name:
        return snapshots[-1][1]
    for _, path in snapshots:
        if path.name == name:
            return path
    raise ValueError(f'no finished snapshot is called {name}. There are: '
                     + ', '.join(path.name for _, path in snapshots))


def restore(verify=False, snapshot=None, gitea_into=None, compare=False):
    """Rehearse a restore, or lay a snapshot's Gitea out for a real one.

    Nothing here writes to anything the running platform uses. Putting records back over a
    live range stays a thing a person does by hand, on purpose, from restore/RESTORE.md.
    """
    folder = chosen_snapshot(snapshot)
    if gitea_into:
        destination = Path(gitea_into)
        # The one thing this could destroy is a Gitea that is already there.
        if destination.exists() and any(destination.iterdir()):
            raise ValueError(f'{destination} is not empty. Move the Gitea that is there aside '
                             'first; this will not write over one.')
        destination.mkdir(parents=True, exist_ok=True)
        laid_out = restorecheck.lay_out_gitea(folder / 'gitea.zip', destination,
                                              owner=restorecheck.GITEA_UID)
        print(f"Laid out {folder.name} in {destination}: {len(laid_out['repositories'])} "
              f"repositories and {laid_out['users']} accounts, owned by uid {restorecheck.GITEA_UID}.")
        return
    if compare:
        try:
            expected = json.loads((folder / 'rows.json').read_text())
        except (OSError, ValueError):
            raise ValueError(f'snapshot {folder.name} predates recorded row counts; '
                             'there is nothing to compare against') from None
        wrong = restorecheck.compare_counts(restorecheck.live_counts(), expected)
        if wrong:
            raise ValueError(f'the live database differs from {folder.name}: ' + '; '.join(wrong))
        print(f"The live database matches {folder.name}: "
              f"{len(expected.get('tables') or {})} tables, row for row in number.")
        return
    if not verify:
        print(f'Newest finished snapshot: {folder}')
        proof = restorecheck.proof_of(folder.name)
        if proof and proof.get('ok'):
            print(f"Last rehearsed {proof['proved_at'][:10]}: " + restorecheck.describe(proof))
        else:
            print('It has not been rehearsed.')
        print()
        print('  sudo c3tctl restore --verify      rehearse it now, in scratch containers')
        print('  restore/RESTORE.md                putting it back for real, which is done by hand')
        return
    damage = snapshot_damage(folder)
    if damage:
        raise ValueError(f'snapshot {folder.name} {damage}')
    lock = backup_lock()
    try:
        proof = restorecheck.prove(folder)
    finally:
        lock.close()
    print(f'Snapshot {folder.name} restores: ' + restorecheck.describe(proof))
    print('Nothing in use was touched: both restores ran in containers with no network.')


IMAGES = {'workspace': ('c3t-workspace', 'deploy/workspace/Dockerfile', 'KALI_IMAGE'),
          'platform': ('c3t-platform', 'deploy/app/Dockerfile', 'PYTHON_IMAGE'),
          'runner': ('c3t-runner', 'deploy/runner/Dockerfile', 'PYTHON_IMAGE')}
# Timers bootstrap enables only when config.yml gives them somewhere to send things.
CONDITIONAL_UNITS = frozenset({'c3t-offhost-backup.timer', 'c3t-offsite.timer'})


def practice_in_progress():
    """The practice cadets are in right now, or about to be, or None."""
    rows = sql_rows("SELECT id, lesson, window_end FROM practices "
                    "WHERE window_start - interval '15 minutes' <= now() AND window_end >= now() "
                    "ORDER BY window_end DESC LIMIT 1")
    return rows[0] if rows else None


def wait_until(what, probe, seconds=90, pause=1.0):
    """Poll `probe` until it stops raising. A restart is not done when the container starts."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            return probe()
        except Exception as problem:                               # noqa: BLE001
            if time.monotonic() > deadline:
                raise ValueError(f'{what} did not come back within {seconds}s: {problem}') from None
            time.sleep(pause)


def build_candidate(action, checkout):
    """Build one image from the checkout under a candidate tag. Nothing uses it yet."""
    name, dockerfile, pin = IMAGES[action]
    print(f'  building {name} from the checkout' + (' (the slow one)' if action == 'workspace' else '') + ' ...',
          flush=True)
    built = run(['docker', 'build', '--build-arg', f'{pin}={restorecheck.pinned_image(pin)}',
                 '-f', checkout / dockerfile, '-t', f'{name}:candidate', checkout],
                capture_output=True, check=False)
    if built.returncode:
        said = [line for line in ((built.stderr or '') + (built.stdout or '')).splitlines() if line.strip()]
        raise ValueError(f'{name} does not build from this commit, so nothing was changed. '
                         + (said[-1].strip()[:300] if said else 'docker build failed'))


def test_proxy(candidate):
    """Load a candidate nginx configuration in the running edge without switching to it."""
    edge = compose('ps', '-q', 'c3t-edge', capture_output=True).stdout.strip()
    if not edge:
        raise ValueError('the edge is not running, so the new proxy configuration cannot be tested')
    script = ("cat > /tmp/c3t-candidate.conf && "
              "sed 's#/etc/nginx/conf.d/\\*.conf#/tmp/c3t-candidate.conf#' /etc/nginx/nginx.conf "
              "> /tmp/c3t-nginx-test.conf && nginx -t -c /tmp/c3t-nginx-test.conf")
    with Path(candidate).open() as stream:
        tested = run(['docker', 'exec', '-i', edge, 'sh', '-c', script], stdin=stream,
                     capture_output=True, check=False)
    if tested.returncode:
        said = [line for line in (tested.stderr or '').splitlines() if 'emerg' in line or 'error' in line]
        raise ValueError('the new proxy configuration does not load, so nothing was changed. '
                         + (said[0].strip()[:300] if said else 'nginx -t failed'))
    return edge


def report_leftovers(up, checkout):
    """Say what is installed that the commit does not have. Never removes anything."""
    try:
        extra = up.leftover(checkout, SOURCE)
    except (OSError, subprocess.SubprocessError):
        return
    if extra:
        print('    ' + tint(f'{len(extra)} installed file(s) are not in this commit and were left alone:', 'warn'))
        print('          ' + ', '.join(extra[:6]) + (f' and {len(extra) - 6} more' if len(extra) > 6 else ''))


def place_units(units):
    """Copy unit files from the installed tree to where systemd reads them."""
    for unit in units:
        target = Path('/etc/systemd/system') / unit
        shutil.copyfile(SOURCE / 'deploy/host/systemd' / unit, target)
        os.chmod(target, 0o644)


def reprove_labs(names, horizon=7):
    """After an upgrade: prove again whatever the upgrade made unproven and somebody needs soon.

    A proof is a proof of three things - the lab, the workspace image, the lab's own box -
    and an upgrade can change any of them. Every lab this commit touched is proven again
    now, while the person who made the change is still here to read why it failed. A rebuilt
    workspace image unproves every lab at once, and proving seventeen is a quarter of an
    hour nobody asked for, so of the rest only the lab nights inside a week are done; the
    0300 deploy proves each of the others the night before it is needed.

    Never fails the upgrade. A lab that cannot be proven is a lab that will not be staged,
    which is the safe state, and the doctor that runs next says so if the night is close.
    """
    import labs
    labtools = labs.tools()
    changed = {name.split('/')[1] for name in names if name.count('/') >= 2}
    today = dt.date.today()
    soon = {row['lab'] for row in labs.state(today)
            if (dt.date.fromisoformat(row['date']) - today).days <= horizon}
    for lab in sorted((changed | soon) & set(labtools.names())):
        problems = labtools.problems(lab)
        if problems:
            print(f'  lab {lab}: fails its contract and will not be staged: {problems[0]}')
            continue
        if not labs.stale(lab):
            continue
        try:
            labs.prove(lab, say=lambda line: print('  ' + line.strip()), wait=labs.UNATTENDED_WAIT)
        except ValueError as exc:
            print(f'  lab {lab}: NOT proven, so it will not be staged: '
                  + str(exc).splitlines()[0])
            print(f'           sudo c3tctl lab prove {lab}')


def upgrade_range(checkout, dry_run=False, during_practice=False):
    """Bring this range up to the commit checked out at `checkout`. See upgrade.py for why."""
    import upgrade as up
    checkout = Path(checkout).resolve()
    if not (checkout / '.git').exists():
        raise ValueError(f'{checkout} is not a git checkout')
    dirty = up.uncommitted(checkout)
    if dirty:
        raise ValueError('the checkout has uncommitted changes (' + ', '.join(dirty[:4])
                         + '). The range is stamped with a commit, so commit them or stash them first.')
    commit = up.commit_of(checkout)
    names = up.changed(checkout, SOURCE)
    stamp = SOURCE / '.platform-commit'
    if not names:
        if not stamp.is_file() or stamp.read_text().strip() != commit:
            atomic_write(stamp, commit + '\n', mode=0o644)
        print(f'The range is already at {commit[:12]}. Nothing to install.')
        if dry_run:
            report_leftovers(up, checkout)
        return
    actions = up.plan(names)
    print()
    print('  ' + tint('C3T UPGRADE', 'heading') + '   '
          + tint(f'to {commit[:12]}, {len(names)} file(s) differ', 'muted'))
    print('  ' + tint('-' * 74, 'muted'))
    for line in up.describe(actions):
        print('    ' + line)
    report_leftovers(up, checkout)
    if 'system' in actions:
        raise ValueError('this commit also changes what only bootstrap applies: '
                         + ', '.join(actions['system'])
                         + '. Nothing was changed. Read deploy/host/bootstrap.sh for what those need.')
    if dry_run:
        print('  ' + tint('Dry run: nothing was built, installed or restarted.', 'warn'))
        print()
        return
    live = practice_in_progress()
    interrupting = sorted(set(actions) & up.INTERRUPTS)
    if live and interrupting and not during_practice:
        raise ValueError(f"a practice is in progress ({live.get('lesson') or live.get('id')}) and this would "
                         f"restart the {' and the '.join(interrupting)}. Nothing was changed. Run it after "
                         'the window closes, or say --during-practice and mean it.')
    print('  ' + tint('-' * 74, 'muted'))
    # Prove it first. Everything below this block changes the range; nothing in it does.
    for action in ('workspace', 'platform', 'runner'):
        if action in actions:
            build_candidate(action, checkout)
    edge = test_proxy(checkout / 'deploy/nginx.conf') if 'edge' in actions else None

    # What systemd already holds as failed, before this upgrade restarts anything.
    failed_before = failed_units() if interrupting else set()
    up.install(checkout, names, SOURCE)
    print(f'  installed {len(names)} file(s) into {SOURCE}')
    # To the minute. A second upgrade on the same day used to take the first one's tag, and
    # the image from before either of them was then called nothing at all.
    moment = dt.datetime.now().strftime('%Y%m%d-%H%M')
    for action in ('workspace', 'platform', 'runner'):
        if action in actions:
            name = IMAGES[action][0]
            keep = f'{name}:rollback-{moment}' if action == 'workspace' else f'{name}:rollback'
            run(['docker', 'tag', f'{name}:local', keep], capture_output=True, check=False)
            run(['docker', 'tag', f'{name}:candidate', f'{name}:local'])
            run(['docker', 'image', 'rm', f'{name}:candidate'], capture_output=True, check=False)
            print(f'  {name}:local is the new image; the one before it is {keep}')
    if 'platform' in actions:
        compose('up', '-d', 'c3t-api', 'c3t-web', capture_output=True)
        wait_until('the API', check_api)
        import canary
        address = read_config().get('server_ip') or '172.31.1.2'

        def dashboard():
            status, _, _ = canary.get(address, '/', canary.trust())
            if status != 200:
                raise ValueError(f'the dashboard answered {status}')
        wait_until('the dashboard', dashboard)
        print('  the API and the dashboard are back')
    if 'runner' in actions:
        compose('up', '-d', 'c3t-runner', capture_output=True)
        wait_until('the runner', check_runner)
        print('  the runner is back')
    if edge:
        run(['docker', 'exec', edge, 'nginx', '-s', 'reload'], capture_output=True)
        print('  nginx reloaded')
    if 'firewall' in actions:
        run(['systemctl', 'reload', 'c3t-firewall.service'])
        print('  firewall reloaded')
    if 'units' in actions:
        units = [Path(name).name for name in actions['units']]
        place_units(units)
        run(['systemctl', 'daemon-reload'])
        for unit in units:
            if unit.endswith(('.timer', '.path')) and unit not in CONDITIONAL_UNITS:
                run(['systemctl', 'enable', '--now', unit], capture_output=True)
        print('  units installed: ' + ', '.join(units))
    if 'calendar' in actions:
        # After the API is back, because the seed is loaded through it, and it may be this
        # very upgrade that taught the API what a spring practice is.
        seeded, _ = __import__('reschedule').sync()
        print(f"  calendar loaded: {seeded.get('seeded')} practice(s)"
              + (f", {len(seeded['retired'])} retired" if seeded.get('retired') else '')
              + (f"; kept where they are recorded: {', '.join(seeded['held_on_old_date'])}"
                 if seeded.get('held_on_old_date') else ''))
    atomic_write(stamp, commit + '\n', mode=0o644)
    if 'labs' in actions or 'workspace' in actions:
        reprove_labs(actions.get('labs', []))
    # A timer that fired while the API or the runner was down found nobody home, and systemd
    # holds that against the unit until it next runs. On 1 DEC an upgrade restarted both at
    # 21:00:04, the monitor and the reaper fired at 21:00:04 and 21:00:11, and the upgrade
    # then failed its own check on two units that had nothing wrong with them. That is this
    # command's doing and not a fault in the range, so each is run again now. One that fails
    # a second time is a real failure and the doctor below says so; one that had already
    # failed before the upgrade began is left exactly as it was.
    if interrupting:
        for unit in sorted(failed_units() - failed_before):
            run(['systemctl', 'start', unit], capture_output=True, check=False)
            print(f'  ran {unit} again: it fired while a service was restarting')
    print('  ' + tint('-' * 74, 'muted'))
    print('  ' + tint(f'The range is at {commit[:12]}. Checking it.', 'ok'))
    try:
        doctor()
        run_canary()
    except ValueError as problem:
        raise ValueError(f'the upgrade is installed and the range does not pass its own checks: {problem}. '
                         'The images before it are tagged rollback; `sudo c3tctl upgrade --from` a checkout of '
                         'the previous commit puts the files back.') from None
    print('  Next: sudo c3tctl offsite --push   # so the rebuild seed names this commit')
    print()


# What config.yml may say in a public repository.
#
# This was a list of three keys to leave out, with everything else published as written. A
# list of what to hide is only right until the day somebody adds a key, and the key added on
# 1 DEC 2026 was a webhook URL, which is a credential: whoever holds it can post to the
# team's channel. So it is a list of what to publish, and a key nobody has thought about
# is hidden until somebody does.
SEED_PUBLIC = frozenset({
    'server_ip', 'timezone', 'data_root', 'source_root', 'quota_mount', 'quota_soft_kib',
    'quota_hard_kib', 'quota_soft_inodes', 'quota_hard_inodes', 'workspace_layer_kib',
    'exercise_branch', 'roster_branch', 'lesson_branch', 'backup_retention_days',
    'visitor_approval', 'merge_approvals'})
# Published as the decision they record - unset, or disabled - and never as the value, which
# names a host, a path or a secret.
SEED_DECISIONS = {
    'offhost_backup': 'SET THIS: an rsync destination for the off-host copy, or disabled',
    'offsite_repo': 'SET THIS: a checkout of the public platform repository, or disabled',
    'alert_webhook': 'SET THIS: a Discord or Slack webhook URL, or disabled'}
SEED_NAMES = {
    'owner': 'SET THIS: the platform owner, named in every disk warning',
    'merge_authorities': 'SET THIS: the accounts allowed to merge, from c3t-roster'}


def seed_config(config):
    """config.yml as the public rebuild seed may carry it: the shape, and nothing private."""
    published = {}
    for key, value in config.items():
        if key in SEED_PUBLIC:
            published[key] = value
        elif key in SEED_DECISIONS:
            published[key] = value if value in (None, 'disabled') else SEED_DECISIONS[key]
        elif key == 'platform_admins':
            published[key] = []
        else:
            published[key] = SEED_NAMES.get(key, 'SET THIS: not published; copy it from the old host')
    for key, prompt in SEED_NAMES.items():
        published.setdefault(key, prompt)
    published.setdefault('platform_admins', [])
    return published


def git_environment():
    """The environment git needs to reach the public repository, or None if it cannot.

    One environment for fetch and push both. Splitting them is what produced a fetch that
    failed in silence and a push that was then refused for a reason nothing explained.
    """
    key = CONFIG_DIR / 'github-key'
    if not key.is_file():
        return None
    return dict(os.environ, GIT_SSH_COMMAND=(
        f'ssh -i {key} -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes'))


def offsite(target, push=False):
    """The disaster-recovery seed: everything needed to rebuild this range, and nothing else.

    THE DIVISION. GitHub holds the machine. Gitea holds the people.

    A full backup - the Postgres dump, the Gitea dump, the artifacts, /etc/c3t - contains
    every cadet's name, their record, their key, and the secrets that derive their flags.
    That belongs on this host and on whatever off-host copy the config names, and nowhere a
    public git forge can see it. What a public repository can usefully hold is the other
    half: the pinned image digests, the calendar, the target catalogue, the exact
    configuration shape and the commit the platform was running. With those and a fresh
    Ubuntu host, ./deploy.sh stands the whole thing up empty in one command, and the people
    and their records come back from the Gitea dump on top.

    So this writes a small, reviewable, diffable tree - a few tens of kilobytes that a human
    can read in a pull request - rather than an opaque archive nobody will ever open until
    the morning they need it and find it does not restore.

    WHAT IS DELIBERATELY NOT HERE: names, keys, flags, tokens, artifacts, submissions,
    attendance, section plans, and anything under /etc/c3t. The counts in summary.json are
    there so a restore can be checked against what was lost, and they name nobody.
    """
    if target is None:
        # Three states, the same as offhost_backup and for the same reason. null means
        # nobody has set this up and it fails loudly; 'disabled' is a decision somebody made
        # and wrote down, and exits cleanly; a path is the checkout to write into.
        configured = read_config().get('offsite_repo')
        if configured == 'disabled':
            print('offsite_repo is disabled in config.yml; no public rebuild seed is kept.')
            return
        if not configured:
            raise ValueError('No --into and no offsite_repo in /etc/c3t/config.yml. Set it to a '
                             'git checkout of the public platform repository, or to the string '
                             'disabled to say the range deliberately keeps no public seed.')
        target = configured
    target = Path(target)
    if not (target / '.git').is_dir():
        raise ValueError(f'{target} is not a git checkout of the platform repository')
    # Catch up with the real repository first. Without this the seed checkout drifts the
    # moment anybody commits anywhere else, and every push from then on is rejected - which
    # is discovered on the morning somebody needs the seed and not before.
    #
    # The fetch needs the deploy key exactly as much as the push does. It did not have it,
    # and because it is check=False it failed in silence: the checkout never caught up, the
    # remote-tracking ref stayed where it was, and the push was then refused as a
    # non-fast-forward with nothing in the output explaining why.
    # A detached HEAD here is a seed nobody will ever see: the commits land on no branch and
    # the next push has nothing to send. Reattach before anything else, every run.
    if not run(['git', '-C', target, 'branch', '--show-current'],
               capture_output=True, check=False).stdout.strip():
        run(['git', '-C', target, 'checkout', '--quiet', '-B', 'main'], check=False)
    environment = git_environment()
    subprocess.run(['git', '-C', str(target), 'fetch', '--quiet', 'origin', 'main'],
                   check=False, env=environment)
    ahead = run(['git', '-C', target, 'merge', '--ff-only', '--quiet', 'origin/main'],
                check=False, capture_output=True).returncode
    if ahead:
        # Not a fast-forward, which means this checkout carries seed commits the public
        # repository has not got - normally because a push failed once. Everything in here is
        # regenerated from the live host on every run, so replaying them on top is always
        # safe and always what was wanted. A weekly unattended timer that needs a human to
        # resolve this is a timer that goes red and stays red.
        run(['git', '-C', target, 'rebase', '--quiet', 'origin/main'], check=False)
    restore = target / 'restore'
    restore.mkdir(exist_ok=True)
    atomic_write(restore / 'config.yml', yaml.safe_dump(seed_config(read_config()), sort_keys=False),
                 mode=0o644)

    # The exact images this range is running, by digest. Without these a rebuild is a
    # different range that happens to have the same shape.
    pins = {}
    for line in (CONFIG_DIR / 'compose.env').read_text().splitlines():
        name, _, value = line.partition('=')
        if name.endswith('_IMAGE') and value:
            pins[name] = value
    atomic_write(restore / 'images.lock', ''.join(f'{k}={v}\n' for k, v in sorted(pins.items())), mode=0o644)
    shutil.copyfile(CONFIG_DIR / 'ci-images.lock', restore / 'ci-images.lock')
    (restore / 'ci-images.lock').chmod(0o644)

    # The calendar, the windows and the catalogue: the content-shaped state that lives in the
    # database rather than in this repository, and that a fresh install has to be told.
    # Counted straight out of the database rather than through an export, because an export
    # is a document about people and this is a number about rows. Nothing here names anybody.
    tables = ('cadets', 'practices', 'tasks', 'attendance', 'submissions', 'notes',
              'htb_windows', 'htb_progress', 'thm_progress', 'section_plans')
    query = ' UNION ALL '.join(f"SELECT '{name}', count(*) FROM {name}" for name in tables)
    counts = {}
    try:
        rows = compose('exec', '-T', 'c3t-db', 'psql', '-U', 'postgres', '-d', 'c3t',
                       '-At', '-F', '\t', '-c', query, capture_output=True).stdout
        counts = {line.split('\t')[0]: int(line.split('\t')[1])
                  for line in rows.splitlines() if '\t' in line}
    except (subprocess.CalledProcessError, OSError, ValueError, IndexError):
        counts = {}
    commit = 'unknown'
    try:
        commit = (SOURCE / '.platform-commit').read_text().strip() or 'unknown'
    except OSError:
        pass
    summary = {
        'taken_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),
        'host': os.uname().nodename,
        'platform_commit': commit,
        'row_counts': counts,
        'note': 'Counts only, so a restore can be checked against what was lost. No names.',
    }
    atomic_write(restore / 'summary.json', json.dumps(summary, indent=2) + '\n', mode=0o644)

    last = DATA / 'last-deploy.json'
    if last.exists():
        shutil.copyfile(last, restore / 'last-deploy.json')
        (restore / 'last-deploy.json').chmod(0o644)

    atomic_write(restore / 'RESTORE.md', RESTORE_GUIDE, mode=0o644)

    author = os.getenv('SUDO_USER', 'root')
    run(['git', '-C', target, 'add', 'restore'], check=False)
    changed = run(['git', '-C', target, 'status', '--porcelain', 'restore'],
                  capture_output=True, check=False).stdout.strip()
    if not changed:
        print(f'The seed in {restore} is already current; nothing to commit.')
        return
    run(['git', '-C', target, '-c', 'user.name=C3T Platform',
         '-c', 'user.email=c3t-platform@localhost', 'commit', '-m',
         'Refresh the restore seed from ' + summary['host'] + ' on '
         + summary['taken_at'][:10] + '\n\nWritten by c3tctl offsite, requested by '
         + author + '. Machine state only: pinned image digests, the configuration shape, '
         'the calendar counts and the commit this host was running. No names, no keys, no '
         'records - those stay in Gitea and in the local snapshot.'], check=False)
    print(f'Committed the restore seed in {target}.')
    if not push:
        print('Not pushed. Push it yourself, or run again with --push.')
        return
    if environment is None:
        raise ValueError(
            'No /etc/c3t/github-key, so this host cannot reach the public repository.\n'
            'Make one and give it write access as a deploy key:\n'
            '  sudo ssh-keygen -t ed25519 -N "" -C c3t-offsite -f /etc/c3t/github-key\n'
            '  sudo cat /etc/c3t/github-key.pub     # add to the repo as a deploy key, write on\n'
            'The commit is already made locally; push it by hand in the meantime.')
    result = subprocess.run(['git', '-C', str(target), 'push', 'origin', 'HEAD:main'],
                            check=False, env=environment)
    if result.returncode:
        raise ValueError(
            f'The push was refused. {target} is ahead of the public repository in a way that '
            'is not a fast-forward,\nwhich happens when somebody has pushed there directly. '
            f'Reconcile it by hand:\n  sudo git -C {target} pull --rebase origin main')
    print('Pushed.')


RESTORE_GUIDE = """\
# Rebuilding this range

This directory is the machine half of BFE-Server. It is written by `sudo c3tctl offsite` and
it holds no names, no keys, no flags and no records. Those live in Gitea and in the snapshot
under /var/lib/c3t/backups, and they are restored on top of what this builds.

## From nothing to a running, empty range

    git clone <this repository> bfe && cd bfe
    sudo cp restore/config.yml /etc/c3t/config.yml    # then edit owner and merge_authorities
    sudo cp restore/ci-images.lock /etc/c3t/ci-images.lock
    sudo ./deploy.sh

`deploy.sh` runs four phases: bootstrap (packages, /opt/c3t, secrets, TLS, quotas, sshd,
sudoers, systemd units, the libvirt range network, the compose stack and every timer), gitea
(the c3t organisation and its three repositories with branch protection), schedule (the 25
practice dates and their HTB windows), and doctor --network (live isolation probes). It
refuses a host that still has containers or VMs on it, and deletes nothing if it does.

`restore/images.lock` names the exact image digests the old host was running. Bootstrap pins
its own; if you need this range to be the same range and not merely the same shape, put those
digests into /etc/c3t/compose.env before bringing the stack up.

## Putting the people back

    sudo c3tctl roster sync

That is enough for a new season: accounts come from the merged main of c3t-roster, which is
in Gitea and not here.

For the same season with its records you need a snapshot: one dated folder from
/var/lib/c3t/backups on the old host, or from wherever the off-host copy went. Below it is
SNAP, and NAME is the folder's own name, which is a timestamp.

### 1. Secrets first, before deploy.sh

    sudo tar -xzf SNAP/secrets.tar.gz -C /etc       # and only then: sudo ./deploy.sh

This is the step whose position matters. Bootstrap keeps every secret it finds and
generates the ones it does not, and the database creates its two roles on first start with
whatever passwords are in /etc/c3t at that moment. Unpack the old secrets afterwards and the
files say one password while the database holds another; the API then loses the database the
next time its container is recreated, which may be days later and will not look related.
If the stack is already up on fresh secrets, start again. It is still an empty range.

### 2. Prove the snapshot survived the journey

    sudo rsync -a SNAP /var/lib/c3t/backups/        # no trailing slash on SNAP
    sudo c3tctl restore --verify --snapshot NAME

That restores it into scratch containers and counts what comes back. It touches nothing
else, so there is no reason not to.

### 3. The database

    C="docker compose --env-file /etc/c3t/compose.env -f /opt/c3t/deploy/compose.yml"
    sudo $C stop c3t-api c3t-web
    sudo sh -c "$C exec -T c3t-db pg_restore -U postgres -d c3t --clean --if-exists --exit-on-error < /var/lib/c3t/backups/NAME/c3t.dump"

### 4. Gitea

    sudo $C stop c3t-gitea
    sudo mv /srv/c3t/gitea /srv/c3t/gitea.empty
    sudo c3tctl restore --gitea-into /srv/c3t/gitea --snapshot NAME

`gitea dump` has no matching restore command; `gitea restore-repo` is for something else.
A dump is put back by laying it out as a data directory and rebuilding the database from
the SQL inside it, and that is what --gitea-into does. It refuses a directory with anything
in it, which is why the empty Gitea is moved aside first.

### 5. Everything else, and start it

    sudo rsync -a /var/lib/c3t/backups/NAME/artifacts/ /srv/c3t/artifacts/
    sudo tar -xzf /var/lib/c3t/backups/NAME/secrets.tar.gz -C /etc
    for home in /var/lib/c3t/backups/NAME/homes/*.tar.gz; do
        user=$(basename "$home" .tar.gz)
        sudo mkdir -p "/srv/c3t/workspaces/$user" && sudo tar -xzf "$home" -C "/srv/c3t/workspaces/$user"
    done
    sudo $C up -d
    sudo c3tctl restore --compare --snapshot NAME
    sudo c3tctl roster sync && sudo c3tctl doctor

The secrets go back a second time because the gitea phase of `deploy.sh` wrote tokens for
the empty Gitea that is now set aside. --compare counts every table in the live database
against the counts recorded in the snapshot and names any that differ.

The homes are one archive per cadet and unpack with their ownership intact. They hold a
cadet's work and not their downloads: files over 50 MB and anything under `.cache` were
left out when the snapshot was taken, and `homes.json` beside them says what else was.

### What has been rehearsed, and what has not

Steps 3 and 4 run every week. `c3tctl backup` restores each snapshot's database and Gitea
into scratch containers, with these commands, before it will call the snapshot complete,
and `c3tctl doctor` fails if the newest snapshot has no rehearsal on record.

The order around them has not been run end to end on a spare host. It follows from how
bootstrap.sh and db-init.sh treat a secret that already exists, which is a reading of the
code and not a rehearsal. Do it once, on a machine that does not matter, before the day it
does.

## What is not here, and where it is

| Thing | Where it lives |
|---|---|
| Cadet names, sections, roles, public keys | Gitea: `c3t-roster` |
| Exercise manifests, targets, verifiers | Gitea: `c3t-exercises` |
| Section training plans | Gitea: `c3t-lessons` |
| Attendance, submissions, HTB and THM records | Postgres, in the snapshot |
| Artifacts a cadet handed in | /srv/c3t/artifacts, in the snapshot |
| Flag derivation secret, session keys, tokens | /etc/c3t, in the snapshot, root-only |

The split is deliberate. A public repository that can rebuild the machine is useful to
everybody and dangerous to nobody. A public repository holding a cadet's record is neither.
"""


# Below this the monitor stops only complaining and takes back what it safely can. It is the
# line the runner already refuses new targets at, so the range is degraded by then anyway.
RECLAIM_BELOW_PERCENT = 15
# Under that pressure, what a cadet installed is the first thing to go: a workspace with more
# than this written outside its home goes back to the image. The home is a bind mount and is
# never touched, so nobody loses work - and a workspace is the only thing on this host a
# cadet can grow as root, beyond the reach of their quota.
RECLAIM_WORKSPACE_BYTES = 2 ** 30
# Superseded workspace images kept besides the one in use, for a rollback. Each holds about
# 2.5 GB that no other image shares, and every rebuild used to leave one behind for good.
WORKSPACE_IMAGES_KEPT = 2


def reclaim():
    """Take back the space that is safe to take, cheapest first, and say what went."""
    before = shutil.disk_usage(DATA).free
    run(['docker', 'builder', 'prune', '-af'], capture_output=True, check=False)
    reaped = reap_and_report(argparse.Namespace(wipe_demo=False, recycle_workspaces=False),
                             workspace_bytes=RECLAIM_WORKSPACE_BYTES)
    reset = [row['workspace'] for row in reaped.get('oversize') or []]
    freed = max(0, shutil.disk_usage(DATA).free - before)
    return (f'Disk below {RECLAIM_BELOW_PERCENT}% free: cleared the build cache and reset '
            f'{len(reset)} workspace(s) holding over 1 GiB outside the home'
            + (f' ({", ".join(reset)})' if reset else '')
            + f'; {freed / 2 ** 30:.1f} GiB recovered.')


def workspace_images():
    """Each c3t-workspace image as (id, created, [tags]), newest first."""
    listing = run(['docker', 'image', 'ls', '--no-trunc', '--format', '{{.ID}} {{.Tag}}',
                   'c3t-workspace'], capture_output=True).stdout
    tags = {}
    for line in listing.splitlines():
        if len(line.split()) == 2 and line.split()[1] != '<none>':
            image, tag = line.split()
            tags.setdefault(image, []).append(tag)
    images = []
    for image, names in tags.items():
        created = run(['docker', 'image', 'inspect', '--format', '{{.Created}}', image],
                      capture_output=True, check=False).stdout.strip()
        images.append((image, created, sorted(names)))
    return sorted(images, key=lambda row: row[1], reverse=True)


def prune_workspace_images(keep=WORKSPACE_IMAGES_KEPT):
    """Untag every workspace image but the one in use and the newest `keep` before it.

    Untag, not force-remove: docker refuses to delete an image a container still uses, which
    is the protection wanted for a workspace that has not been recycled onto the new image
    yet. That image stays and is tried again next week.
    """
    images = workspace_images()
    current = next((row for row in images if 'local' in row[2]), None)
    spare = [row for row in images if row is not current]
    removed, held = [], []
    for image, _, names in spare[keep:]:
        for name in names:
            done = run(['docker', 'image', 'rm', f'c3t-workspace:{name}'],
                       capture_output=True, check=False)
            (removed if done.returncode == 0 else held).append(name)
    return removed, held


def prune():
    """The weekly sweep of what Docker accumulates and nothing else removes."""
    before = shutil.disk_usage(DATA).free
    run(['docker', 'builder', 'prune', '-af', '--filter', 'until=168h'], capture_output=True,
        check=False)
    removed, held = prune_workspace_images()
    freed = max(0, shutil.disk_usage(DATA).free - before)
    print(f'Build cache older than a week cleared; {len(removed)} superseded workspace image '
          f'tag(s) removed' + (f' ({", ".join(removed)})' if removed else '')
          + f'; {freed / 2 ** 30:.1f} GiB recovered.')
    if held:
        print('Still in use by a container, kept until next week: ' + ', '.join(held))


def monitor(as_json=False):
    """Take a capacity reading, record it for the dashboard, and say what it found.

    The reading is the same either way; only the rendering changes. It printed the raw JSON
    payload, which is the right thing to hand a machine and the wrong thing to put in front of
    the person who chose "Health check" from a menu.
    """
    disk = shutil.disk_usage(DATA)
    free = round(100 * disk.free / disk.total, 1)
    health = request('/health', runner=True)
    payload = {'disk_free_percent': free, 'running_instances': health.get('instances'),
               'runner': health, 'checked_at': dt.datetime.now(dt.timezone.utc).isoformat()}
    request('/internal/health-state', {'name': 'range', 'data': payload})
    if as_json:
        print(json.dumps(payload, indent=2))
    else:
        used = disk.total - disk.free
        running = health.get('instances') or 0
        cap = int(os.environ.get('C3T_MAX_INSTANCES', '50'))
        print()
        print('  ' + tint('CAPACITY', 'heading') + '   '
              + tint(os.uname().nodename + '  ' + dt.datetime.now().strftime('%d %b %Y %H:%M'), 'muted'))
        print()
        style = 'ok' if free >= 25 else 'warn' if free >= 20 else 'fail'
        print('    disk       ' + tint(meter(used, disk.total), style)
              + f'  {free}% free'
              + tint(f'   {disk.free // 2 ** 30}G of {disk.total // 2 ** 30}G', 'muted'))
        print('    instances  ' + tint(meter(running, cap), 'ok' if running < cap else 'fail')
              + f'  {running} running' + tint(f'   ceiling {cap}', 'muted'))
        print('    runner     ' + (tint('responding', 'ok') if health.get('ok')
                                   else tint('NOT RESPONDING', 'fail')))
        print()
        print('  ' + tint('Recorded for the dashboard. c3t-monitor.timer does this every five '
                          'minutes.', 'muted'))
        print()
    if free < RECLAIM_BELOW_PERCENT:
        said = reclaim()
        print('  ' + said)
        run(['logger', '-p', 'daemon.warning', '-t', 'c3t', said])
        disk = shutil.disk_usage(DATA)
        free = round(100 * disk.free / disk.total, 1)
    if free < 20:
        run(['logger', '-p', 'daemon.err', '-t', 'c3t', f'Disk {free}% free: contact {read_config()["owner"]}'])
        raise ValueError(f'Only {free}% disk free; contact {read_config()["owner"]}')


def check_compose():
    listing = compose('ps', '--all', '--format', '{{.Service}}\t{{.State}}', capture_output=True).stdout
    rows = [line.split('\t') for line in listing.splitlines() if '\t' in line]
    unhealthy = [name for name, state in rows if state != 'running']
    if unhealthy:
        raise ValueError(', '.join(f'{name} is {state}' for name, state in rows if state != 'running'))
    return f'{len(rows)} services running'


def check_api():
    health = request('/health')
    if health.get('status') not in (None, 'ok', 'healthy'):
        raise ValueError(str(health))
    return 'database reachable' if health.get('database') else 'responding'


def check_runner():
    health = request('/health', runner=True)
    count = health.get('instances')
    return 'no instances running' if not count else f'{count} instance(s) running'


def check_disk():
    usage = shutil.disk_usage(DATA)
    free = round(100 * usage.free / usage.total, 1)
    used = usage.total - usage.free
    size = (meter(used, usage.total, width=12) + f' {free}% free of '
            f'{usage.total // 2 ** 30}G')
    if free < 15:
        raise ValueError(size + '; the runner refuses new instances below 15%')
    if free < 25:
        return size + ' - below 25%, reap or recycle before tonight'
    return size


def check_quotas():
    # check=False: `quotaon -p` reports all three quota types and exits non-zero if any one
    # of them is off, so on any filesystem without ext4 project quotas - which bootstrap
    # never enables and the design never asks for - it exits 2 while user and group quotas
    # are both on. The line below is the actual verdict.
    mount = read_config()['quota_mount']
    output = run(['quotaon', '-p', mount], capture_output=True, check=False).stdout
    if not re.search(r'user quota on .+ is on', output):
        raise ValueError('user quotas are not enabled')
    # The services' own ceilings, which nothing else would notice going missing: hand-ins
    # and Gitea write as their service, not as the cadet, so these are the only bound on them.
    services = __import__('quotas').SERVICE_QUOTAS
    table = run(['repquota', '-n', '-u', mount], capture_output=True, check=False).stdout
    found = {}
    for line in table.splitlines():
        fields = line.split()
        if len(fields) > 4 and fields[0].lstrip('#').isdigit():
            found[int(fields[0].lstrip('#'))] = (int(fields[2]), int(fields[3]), int(fields[4]))
    names = {10001: 'hand-ins', 10002: 'Gitea'}
    missing = [names.get(uid, str(uid)) for uid in services if not found.get(uid, (0, 0, 0))[2]]
    if missing:
        raise ValueError(', '.join(missing) + ' uncapped; sudo python3 /opt/c3t/deploy/host/quotas.py')
    full = [f'{names.get(uid, uid)} {found[uid][0] // 2 ** 20}G of {found[uid][2] // 2 ** 20}G'
            for uid in services if found[uid][1] and found[uid][0] > found[uid][1]]
    if full:
        return f'user quotas on {mount}; past soft limit: ' + ', '.join(full)
    return f'user quotas on {mount}, hand-ins and Gitea capped'


def check_firewall():
    run(['iptables', '-C', 'DOCKER-USER', '-j', 'C3T-FORWARD'], capture_output=True)
    rules = run(['iptables', '-S', 'C3T-ACCESS'], capture_output=True, check=False).stdout.splitlines()
    return f'DOCKER-USER hooked, {max(0, len(rules) - 1)} live access rule(s)'


def check_workspace_image():
    created = run(['docker', 'image', 'inspect', '--format', '{{.Created}}', 'c3t-workspace:local'],
                  capture_output=True).stdout.strip()
    return 'built ' + created[:10]


def failed_units():
    """The C3T services systemd currently holds as failed."""
    listed = run(['systemctl', 'list-units', '--state=failed', '--no-legend', '--plain', 'c3t-*'],
                 capture_output=True, check=False).stdout.split()
    return {word for word in listed if word.startswith('c3t-') and word.endswith('.service')}


def check_units():
    """Every C3T unit systemd is unhappy about, which nothing else here would notice.

    A timer that stopped firing is the quietest failure this platform has: the roster stops
    syncing, or the backup stops running, and everything else keeps working perfectly until
    the night somebody needs the thing that did not happen.
    """
    failed = run(['systemctl', 'list-units', '--state=failed', '--no-legend', '--plain', 'c3t-*'],
                 capture_output=True, check=False).stdout.split()
    names = [word for word in failed if word.startswith('c3t-')]
    if names:
        raise ValueError('failed: ' + ', '.join(names) + ' (journalctl -u ' + names[0] + ' -n 50)')
    # Against the units this repository ships, not against whatever is currently scheduled.
    #
    # This counted `systemctl list-timers c3t-*` and said "N timers scheduled, none failed".
    # A timer that somebody disabled, or that an upgrade never enabled, is not failed - it is
    # absent. The count quietly dropped by one and the check stayed green, which is precisely
    # the failure the docstring above calls the quietest this platform has. Counting what is
    # there can never notice what is not.
    expected = sorted(path.name for path in (SOURCE / 'deploy/host/systemd').glob('*')
                      if path.suffix in ('.timer', '.path'))
    # One deliberate exception. With no destination configured the off-host copy fails every
    # week by design, so bootstrap disables it when config.yml says so; flagging that here
    # would turn an operator's decision into a permanent red tick, which is how a check
    # teaches people to ignore it.
    #
    # Both of these follow the same three-state rule in bootstrap.sh: a destination, or the
    # word "disabled", or absent. Naming only the off-host copy here meant a range that had
    # deliberately turned the offsite seed off (bootstrap.sh:192) failed this check on every
    # run - the exact permanent red tick the paragraph above says it is avoiding. The rule
    # is the thing to encode, not the one unit that happened to be in front of me.
    optional = set()
    try:
        config = read_config()
    except (OSError, ValueError):
        config = {}
    for key, unit in (('offhost_backup', 'c3t-offhost-backup.timer'),
                      ('offsite_repo', 'c3t-offsite.timer')):
        if str(config.get(key, '')).lower() == 'disabled':
            optional.add(unit)
    missing = []
    for unit in expected:
        if unit in optional:
            continue
        state = run(['systemctl', 'is-enabled', unit],
                    capture_output=True, check=False).stdout.strip()
        if state != 'enabled':
            missing.append(f'{unit} is {state or "absent"}')
    if missing:
        raise ValueError('not scheduled: ' + '; '.join(missing)
                         + ' (sudo systemctl enable --now ' + missing[0].split()[0] + ')')
    return (f'{len(expected) - len(optional)} of {len(expected)} units scheduled, none failed'
            + (f'; {", ".join(sorted(optional))} disabled by config' if optional else ''))


def check_platform_stamp():
    """Whether /opt/c3t/.platform-commit still describes what is installed there.

    bootstrap.sh writes this from the repository HEAD at install time, and three things read
    it: the offsite seed records it as "the commit this host was running", build_deck uses it
    as half the key that decides whether a deck needs rebuilding, and a rebuild checks it out.

    Nothing updates it when files are installed individually, which is how every fix between
    deploys reaches this host. It had drifted by twenty-nine commits and a week: the seed
    pushed to the recovery repository named a commit from 11 OCT while the host ran code from
    the 17th, so a rebuild from that seed would have quietly produced last week's platform.
    """
    stamp = SOURCE / '.platform-commit'
    if not stamp.is_file():
        raise ValueError('/opt/c3t/.platform-commit is missing; the offsite seed cannot say '
                         'which commit this host runs (re-run deploy/host/bootstrap.sh)')
    written = stamp.stat().st_mtime
    # Not out/: that is build output, and `schedule sync` rewrites out/range on every run, so
    # counting it failed this check after every calendar change with nothing installed.
    newer = [path for path in SOURCE.rglob('*')
             if path.suffix in ('.py', '.yml', '.conf', '.sql', '.sh')
             and '.venv' not in path.parts and '__pycache__' not in path.parts
             and path.relative_to(SOURCE).parts[0] != 'out'
             and path.is_file() and path.stat().st_mtime > written + 1]
    if newer:
        recent = sorted(newer, key=lambda p: p.stat().st_mtime, reverse=True)[:3]
        raise ValueError(
            f'{len(newer)} installed file(s) are newer than .platform-commit '
            f'({stamp.read_text().strip()[:12]}), so the offsite seed and the deck rebuild '
            'key both name the wrong commit. Newest: '
            + ', '.join(str(p.relative_to(SOURCE)) for p in recent)
            + '  (fix: sudo sh -c "git -C <repo> rev-parse HEAD > /opt/c3t/.platform-commit")')
    return f'installed tree matches {stamp.read_text().strip()[:12]}'


def backup_stopped_because():
    """Why there is no recent snapshot, as far as systemd can tell.

    This said "the weekly timer is not running" whatever the cause. For three weeks in
    November 2026 the timer ran on time every Sunday and the service it started failed, so
    the one sentence the check offered sent whoever read it to look at the wrong unit.
    """
    def state(*args):
        return run(['systemctl', *args], capture_output=True, check=False).stdout.strip()
    if state('is-failed', 'c3t-backup.service') == 'failed':
        return ('c3t-backup.service is failing (journalctl -u c3t-backup.service -n 30); '
                'fix what it names, then: sudo c3tctl backup')
    if state('is-active', 'c3t-backup.timer') != 'active':
        return 'c3t-backup.timer is not running (sudo systemctl enable --now c3t-backup.timer)'
    return 'the timer is scheduled but nothing has been written; try: sudo c3tctl backup'


def snapshot_damage(folder):
    """What is wrong with a finished snapshot, or '' if it is as it was written."""
    try:
        expected = json.loads((folder / 'SHA256.json').read_text())
    except (OSError, ValueError):
        return 'has no readable SHA256.json'
    for name, digest in sorted(expected.items()):
        if not (folder / name).is_file():
            return f'has lost {name}'
        if file_hash(folder / name) != digest:
            return f'no longer matches its manifest: {name}'
    return ''


def check_backup():
    """Whether there is a recent snapshot, and whether it is still what was written.

    Backups run weekly now, so the threshold is nine days: a missed Sunday shows up as a
    warning on the Monday rather than a fortnight later.

    The newest snapshot is also re-read against its own manifest. A backup is only worth
    the restore it allows, and the manifest was being written every week and compared with
    nothing.

    And it has to have been restored. `c3tctl backup` rehearses every snapshot before naming
    it complete, so the only snapshots without a rehearsal on record are ones that predate
    that, and the remedy for those is one command.
    """
    snapshots = complete_snapshots(BACKUPS)
    if not snapshots:
        raise ValueError('no complete backup has ever been taken; run: sudo c3tctl backup')
    taken, newest = snapshots[-1]
    age = (dt.datetime.now(dt.timezone.utc) - taken).days
    if age > 9:
        raise ValueError(f'newest snapshot is {age} days old; ' + backup_stopped_because())
    damage = snapshot_damage(newest)
    if damage:
        raise ValueError(f'newest snapshot {newest.name} {damage}; take another: sudo c3tctl backup')
    proof = restorecheck.proof_of(newest.name)
    if not proof:
        raise ValueError(f'newest snapshot {newest.name} has never been restored, so it is a '
                         'belief and not a backup; rehearse it: sudo c3tctl restore --verify')
    if not proof.get('ok'):
        raise ValueError(f"newest snapshot {newest.name} failed its restore rehearsal: "
                         f"{proof.get('error', 'no reason recorded')}")
    wording = 'today' if age == 0 else f'{age} day(s) ago'
    return f'{len(snapshots)} kept, newest {wording}, checksums match, restore rehearsed'


def check_canary():
    """Whether somebody has logged in end to end lately, and how it went.

    Every other check here asks a component whether it is well. This one reads the result
    of using them: `c3tctl canary` logs in as the demo account each afternoon, through
    sshd, the API, the runner, the workspace image, the edge and both websockets, and this
    reports what it found. The browser shell was broken for two weeks while every other
    line on this page was green.
    """
    import canary
    result = canary.last()
    if not result:
        raise ValueError('nobody has logged in end to end yet; run: sudo c3tctl canary')
    at = dt.datetime.fromisoformat(result['at'])
    age = dt.datetime.now(dt.timezone.utc) - at
    when = at.astimezone().strftime('%H:%M' if age < dt.timedelta(hours=20) else '%d %b %H:%M')
    if age > dt.timedelta(hours=36):
        raise ValueError(f'last ran {when}; c3t-canary.timer should run it daily (sudo c3tctl canary)')
    failed = canary.failure(result)
    if failed:
        raise ValueError(f'{failed[0]} failed at {when}: {failed[1]}')
    isolated = any(name == 'isolation' for name, _, _ in result.get('steps') or [])
    proven = '; cadets proven separated' if isolated else ''
    if result.get('skipped'):
        return f"login skipped at {when}: {result['skipped']}{proven}"
    return f"logged in as {result.get('account', 'demo')} at {when}; shell and desktop answered{proven}"


def run_canary(browser=False):
    """Walk a cadet's path as the demo account, say how far it got, and write it down."""
    import canary
    # The live isolation probes ride along. They need nothing from the login, they take
    # nine seconds, and until this they ran only when somebody remembered `doctor --network`,
    # which in the first three months was never.
    also = (('isolation', check_isolation),)
    if browser:
        import browsercheck
        also = browsercheck.steps() + also
    result = canary.walk(also=also)
    # Only the daily shape is written down. A run with the browser in it is somebody
    # checking their own change, and should not stand in for the afternoon's result.
    if not browser:
        canary.record(result)
    print()
    stamp = os.uname().nodename + '  ' + dt.datetime.now().strftime('%d %b %Y %H:%M')
    print('  ' + tint('C3T CANARY', 'heading') + '   ' + tint(stamp, 'muted'))
    print('  ' + tint('-' * 74, 'muted'))
    if result.get('skipped'):
        print('   ' + tint(' skip ', 'warn') + ' ' + result['skipped'])
        print('          ' + tint('sudo c3tctl demo enable   # to give it an account to use', 'accent'))
    width = max(len(name) for name, _, _ in result['steps'])
    for name, ok, detail in result['steps']:
        mark = tint('  ok  ', 'ok') if ok else tint(' FAIL ', 'fail')
        print(f'   {mark} {name.ljust(width)}  ' + tint(detail, 'muted' if ok else 'fail'))
    print('  ' + tint('-' * 74, 'muted'))
    if result['ok']:
        said = ('The login was skipped; what did not need it passed.' if result.get('skipped')
                else f"A cadet's first minute works, start to finish, in {result.get('seconds', 0)}s.")
        print('  ' + tint(said, 'ok'))
        print()
        return
    name, detail = canary.failure(result)
    print('  ' + tint('Cadets are not provably separated right now.' if name == 'isolation'
                      else f'A cadet logging in now would be stopped at: {name}.', 'fail'))
    print()
    raise ValueError(f'the canary failed at "{name}": {detail}')


def check_deck():
    """Whether the next practice has slides published, and whether they are current.

    In the 1700 check because the deck is the half of a merged plan a person notices last. A
    board that did not compile is loud - a cadet runs `c3t tasks` and gets nothing. A deck
    that did not rebuild is silent until 1715, when the Section Leader turns to a slide
    carrying last week's drills in front of their section.
    """
    sys.path.insert(0, str(SOURCE))
    try:
        import schedule
        upcoming = sorted((row for row in schedule.DAYS
                           if row['date'] >= dt.date.today().isoformat()),
                          key=lambda row: row['date'])
    except Exception:                                              # noqa: BLE001
        return 'no schedule to check against'
    if not upcoming:
        return 'no practice left this season'
    date = upcoming[0]['date']
    if not schedule.has_deck(upcoming[0]):
        # A lab night and a session have no deck to be stale. Whether the lab itself is
        # ready is its own check, below this one.
        return f"{date} is a {upcoming[0]['kind']} night ({upcoming[0]['topic']}); no deck is built for one"
    published = sorted(DECKS.glob(f'{date}-*.pptx'))
    if not published:
        raise ValueError(f'nothing published for {date}; c3tctl deck --date {date}')
    try:
        built = json.loads(DECK_MANIFEST.read_text()).get(date, {})
    except (OSError, ValueError):
        built = {}
    checkout = DATA / 'lesson-source'
    current = ''
    if (checkout / '.git').is_dir():
        current = run(['git', '-C', checkout, 'rev-parse', 'HEAD'],
                      capture_output=True, check=False).stdout.strip()
    stale = current and built.get('plans') and built['plans'] != current
    if stale:
        # Short on purpose: doctor truncates a failure at the width of the field, and the
        # half that has to survive is the command that fixes it.
        raise ValueError(f'the published deck predates the merged plans; '
                         f'c3tctl deck --date {date}')
    when = (built.get('at') or '')[:16].replace('T', ' ')
    return f'{published[0].name}' + (f', built {when}' if when else '')


def check_lab():
    """Whether the next lab night has a lab that this range has solved.

    Beside the deck check and for the same reason: a deck that did not rebuild is a slide
    with last week's drills on it, and a lab that was never proven is a room of cadets at
    1640 finding out together that task three cannot be done.
    """
    return __import__('labs').readiness()


def check_isolation():
    """The live probes, with the probe's own sentence when one of them fails.

    check=False and the message rebuilt by hand, because CalledProcessError stringifies to the
    command line and nothing else. doctor truncates a failure to the width of the field, so an
    operator watching this fail read `Command '['/opt/c3t/.venv/bin/python', '/opt/c3t/deplo`
    and learned nothing at all - while the probe had written a sentence naming the exact
    property that broke, to a stderr this threw away.
    """
    probe = run([SOURCE / '.venv/bin/python', SOURCE / 'deploy/host/probe_network.py'],
                capture_output=True, check=False)
    if probe.returncode:
        lines = [line.strip() for line in (probe.stderr or '').splitlines() if line.strip()]
        reason = lines[-1] if lines else f'probe exited {probe.returncode}'
        # An uncaught exception arrives as "RuntimeError: Cross-cadet network isolation
        # FAILED". The class name is noise in a health check; the sentence after it is the
        # finding.
        head, sep, rest = reason.partition(': ')
        if sep and head.endswith('Error') and ' ' not in head:
            reason = rest
        raise ValueError(reason)
    return 'cadets separated, targets have no route off host'


# Grouped the way somebody reads them at 1700: is it up, is the host sound, will tonight
# work, and - only when asked for - are the isolation properties actually true right now.
CHECKS = (
    ('Services', (('compose project', check_compose), ('API', check_api), ('runner', check_runner))),
    ('This host', (('disk', check_disk), ('sshd config', lambda: (run(['sshd', '-t']), 'valid')[1]),
                   ('user quotas', check_quotas), ('firewall', check_firewall),
                   ('installed tree', check_platform_stamp))),
    ('Tonight', (('workspace image', check_workspace_image), ('scheduled units', check_units),
                 ('next lab', check_lab),
                 ('next deck', check_deck), ('backups', check_backup), ('canary', check_canary))),
)


def bar(done, total, width=20):
    """A proportion, drawn. Blocks when a person is watching, hashes when nobody is."""
    return meter(done, total, width=width)


def doctor(network=False):
    """The 1700 check, laid out to be read at a glance rather than parsed.

    Every group carries its own bar, because the useful question at 1659 is not "how many
    checks passed" but "which part of this is unhappy" - and a group that is 3/4 wants the eye
    before a group that is 4/4. Disk gets a real utilisation bar, since it is the one check
    whose answer is a proportion rather than a yes.
    """
    groups = list(CHECKS)
    if network:
        groups = groups + [('Live isolation', (('isolation probes', check_isolation),))]
    width = max(len(name) for _, checks in groups for name, _ in checks)
    failures, passed, total = [], 0, sum(len(checks) for _, checks in groups)
    started_all = time.monotonic()

    print()
    stamp = os.uname().nodename + '  ' + dt.datetime.now().strftime('%d %b %Y %H:%M')
    print('  ' + tint('C3T HEALTH CHECK', 'heading') + '   ' + tint(stamp, 'muted'))
    print('  ' + tint('-' * 74, 'muted'))

    for heading, checks in groups:
        results = []
        for name, action in checks:
            started = time.monotonic()
            try:
                detail, ok = (action() or ''), True
            except Exception as exc:                                   # noqa: BLE001
                detail, ok = str(exc).strip().splitlines()[0][:86], False
                failures.append(name)
            results.append((name, detail, ok, time.monotonic() - started))
        good = sum(1 for *_, ok, _ in results if ok)
        passed += good
        print()
        style = 'ok' if good == len(results) else 'fail'
        print('  ' + tint(f'{heading.upper():<18}', 'heading')
              + tint(bar(good, len(results)), style)
              + tint(f'  {good}/{len(results)}', style))
        for name, detail, ok, took in results:
            mark = tint('  ok  ', 'ok') if ok else tint(' FAIL ', 'fail')
            slow = tint(f'  {took:.1f}s', 'muted') if took >= 1 else ''
            print(f'   {mark} {name.ljust(width)}  {tint(detail, "muted") if ok else tint(detail, "fail")}{slow}')

    print()
    print('  ' + tint('-' * 74, 'muted'))
    style = 'ok' if not failures else 'fail'
    verdict = 'ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED'
    print('  ' + tint(f'{verdict:<18}', style) + tint(bar(passed, total), style)
          + tint(f'  {passed}/{total}', style)
          + tint(f'   {time.monotonic() - started_all:.1f}s', 'muted'))
    if failures:
        print('  ' + tint('Failed: ' + ', '.join(failures), 'fail'))
    if not network:
        print('  ' + tint('Live isolation not tested.', 'warn')
              + tint('  sudo c3tctl doctor --network', 'accent'))
    print()
    if failures:
        raise ValueError('Failed checks: ' + ', '.join(failures))


ROLE_LABEL = {'cic': 'CIC', 'xo': 'XO', 'section_leader': 'Section Leader',
              'platform_owner': 'Coach', 'guest': 'guest'}
LADDER = ('black', 'gold', 'grey', 'red')


def roster_alternates():
    """Who is on the roster without a training section, from the file's own alternates block.

    They are parked at red because an enabled account needs a section for a tier minimum to
    exist, which makes them indistinguishable from red section in the applied state. The
    roster file does distinguish them, under its own heading, so that is what is read. If the
    heading ever goes, this returns nothing and they simply appear in red, which is where the
    platform genuinely puts them.
    """
    try:
        lines = (DATA / 'roster/roster.yml').read_text().splitlines()
    except OSError:
        return set()
    names, inside = set(), False
    for line in lines:
        if line.strip().startswith('# ---- '):
            inside = 'alternate' in line.lower()
            continue
        if inside:
            match = re.search(r'\{user:\s*([a-z0-9.]+)', line)
            if match:
                names.add(match.group(1))
    return names


def roster_show(as_json=False):
    """Who is on the roster, by section, and who can actually log in.

    The second half is the point. An account exists the moment the roster names it - it gets
    its permanent index, its home and its quota - and it still cannot log in until a public
    key is merged for it. Those two states look identical everywhere else on this platform,
    and the gap between them is what decides whether a section has a leader on the night.
    """
    rows = json.loads((DATA / 'roster-state.json').read_text())
    if as_json:
        print(json.dumps(rows, indent=2))
        return
    spare = roster_alternates()
    cadets = [r for r in rows if not r['uid'].startswith('visitor') and r['uid'] != 'demo'
              and 'platform_owner' not in (r['roles'] or []) and r['uid'] not in spare]
    alternates = [r for r in rows if r['uid'] in spare]
    coaches = [r for r in rows if 'platform_owner' in (r['roles'] or [])]
    visitors = [r for r in rows if r['uid'].startswith('visitor')]
    live = sum(1 for r in cadets if r['active'])

    print()
    print('  ' + tint('ROSTER', 'heading')
          + tint(f'   {len(cadets)} assigned, {live} can log in', 'muted'))
    for section in LADDER:
        members = [r for r in cadets if r['section'] == section]
        if not members:
            continue
        # Section Leader first, then roster order, which is the order the sections were built.
        members.sort(key=lambda r: (0 if 'section_leader' in (r['roles'] or []) else 1, r['index']))
        able = sum(1 for r in members if r['active'])
        style = 'ok' if able == len(members) else 'warn' if able else 'fail'
        print()
        print('  ' + tint(f'{section.upper():<8}', 'heading')
              + tint(meter(able, len(members), width=14), style)
              + tint(f'  {able} of {len(members)} can log in', style))
        for row in members:
            role = next((ROLE_LABEL[r] for r in (row['roles'] or []) if r in ROLE_LABEL), '')
            state = tint('ok', 'ok') if row['active'] else tint('NO KEY', 'fail')
            print(f"    {row['uid']:<19}{(row['full_name'] or '')[:24]:<26}{role:<16}{state}")
    if alternates:
        print()
        print('  ' + tint(f'{"SPARE":<8}', 'heading')
              + tint('  no training section; they sit at red until assigned', 'muted'))
        for row in sorted(alternates, key=lambda r: r['index']):
            state = tint('ok', 'ok') if row['active'] else tint('no key', 'muted')
            print(f"    {row['uid']:<19}{(row['full_name'] or '')[:24]:<26}{'':<16}{state}")
    if coaches:
        print()
        print('  ' + tint(f'{"COACHES":<8}', 'heading')
              + tint('  not on a section roster; they hold the host', 'muted'))
        for row in sorted(coaches, key=lambda r: r['index']):
            state = tint('ok', 'ok') if row['active'] else tint('no key', 'muted')
            print(f"    {row['uid']:<19}{(row['full_name'] or '')[:24]:<26}{'Coach':<16}{state}")
    open_slots = [r for r in visitors if r['active']]
    print()
    print('  ' + tint(f'{"VISITORS":<8}', 'heading')
          + tint('  ' + (', '.join(r['uid'] for r in open_slots) if open_slots
                         else 'no slot is open'), 'muted'))
    missing = [r for r in cadets if not r['active']]
    if missing:
        print()
        blocked = [r for r in missing if set(r['roles'] or []) & {'section_leader', 'xo', 'cic'}]
        print('  ' + tint(f'{len(missing)} cadet(s) have no merged key and cannot log in.', 'warn'))
        if blocked:
            print('  ' + tint('Including ' + ', '.join(
                f"{r['uid']} ({next(ROLE_LABEL[x] for x in r['roles'] if x in ROLE_LABEL)})"
                for r in blocked) + '.', 'fail'))
    print()


def demo_keypair():
    """The platform's own demo key, made once and kept.

    Turning the demo account on used to require somebody to produce a public key first, which
    is a strange thing to ask of the one person who would be turning it on - it is 1735, a
    cadet's roster pull request has not merged, and the answer cannot be "go and generate an
    SSH key pair". So the platform holds the pair: the public half goes in the pull request,
    the private half is written here. Made once and reused, so the account can go on and off
    all season without every cadet who ever used it needing a new file.

    The private half is also published, at keys/demo-key in c3t-roster, so a cadet can fetch
    it themselves rather than waiting for somebody to send them a file - which was the last
    person-shaped delay left in the one feature that exists to remove a person from the path.
    This copy stays root-only and is what the switch reads; the repository copy is a
    publication of it, and rotating the pair means replacing both halves in both places.
    """
    private = CONFIG_DIR / 'demo-key'
    public = CONFIG_DIR / 'demo-key.pub'
    if not public.is_file():
        private.unlink(missing_ok=True)
        run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-C', 'c3t-demo-account',
             '-f', str(private)], capture_output=True)
        private.chmod(0o600)
        public.chmod(0o644)
        print(f'Made the shared demo key pair. The private half is {private}. Publish it as\n'
              'keys/demo-key in c3t-roster, where every cadet can read it, and then there is\n'
              'nothing for you to hand anybody. This copy stays root-only and is what the\n'
              'switch reads.')
    return public


def demo(args):
    """Turn the shared demo account on or off. One command, immediate, written down.

    WHAT THIS IS FOR. A cadet's roster pull request has not merged, it is 1735, and the choice
    is between them doing tonight's work and them watching. The demo account is one shared key
    that lets them do the work; nothing it does counts toward anybody's record.

    WHY IT IS NOT A PULL REQUEST ANY MORE. It used to be, because the account's existence was
    "keys/demo.pub is on the approved branch". That put a review in front of a decision no
    reviewer would ever refuse - the alternative is a cadet sitting out - so the review bought
    nothing and cost the only ten minutes that mattered.

    What the pull request was actually buying was a record of who turned it on, and that is
    kept. The decision is written to /etc/c3t/demo-account.json with a name and a timestamp,
    it goes in the audit log, and for as long as the account is on it appears in the XO's and
    the CIC's brief at every single login. A merged commit nobody re-reads is a worse record
    than a line in the list you read every evening.
    """
    state = CONFIG_DIR / 'demo-account.json'
    try:
        decision = json.loads(state.read_text())
    except (OSError, ValueError):
        decision = {}
    branch_key = (DATA / 'roster/keys/demo.pub').is_file()
    # The same rule roster.sync applies, so status never disagrees with the account: the
    # switch decides once it has been used, and the merged key is only the default before that.
    live = bool(decision['enabled']) if 'enabled' in decision else branch_key

    if args.demo_action == 'status':
        if getattr(args, 'json', False):
            # The menu reads this. It used to grep the sentence below for "is enabled", which
            # broke the moment the sentence was reworded - so the machine-readable answer is
            # its own thing and the prose is free to change.
            print(json.dumps({'enabled': live, 'by': decision.get('by'), 'at': decision.get('at'),
                              'source': 'switch' if 'enabled' in decision else 'roster branch',
                              'key': str(CONFIG_DIR / 'demo-key')}))
            return
        if live:
            who = decision.get('by') or 'a merged key on the roster branch'
            when = (decision.get('at') or '')[:16].replace('T', ' ')
            print('The shared demo account is ON.'
                  + (f' Turned on by {who}{" at " + when if when else ""}.' if decision.get('enabled')
                     else ' Nobody has used the switch; it is on because keys/demo.pub is '
                          'merged on the roster branch.'))
            print('The key is keys/demo-key in c3t-roster, which every cadet can read. '
                  'They do not\nneed anything from you to use it.')
        else:
            print('The shared demo account is OFF.')
        return

    if args.demo_action == 'enable':
        key = Path(args.key) if args.key else demo_keypair()
        from roster import key_text
        key_text(key)                                # refuses anything but a bare public key
        payload = {'enabled': True, 'key': str(key),
                   'by': os.getenv('SUDO_USER', 'root'),
                   'at': dt.datetime.now().astimezone().isoformat(timespec='seconds')}
    else:
        if not live:
            print('The demo account is already off; nothing to do.')
            return
        payload = {'enabled': False, 'by': os.getenv('SUDO_USER', 'root'),
                   'at': dt.datetime.now().astimezone().isoformat(timespec='seconds')}

    atomic_write(state, json.dumps(payload, indent=2), mode=0o600)
    # The journal, not the API: this has to be recorded even when the platform is the thing
    # that is broken, which is one of the times somebody reaches for the demo account.
    run(['logger', '-p', 'auth.notice', '-t', 'c3t',
         f'demo account {args.demo_action}d by {payload["by"]}'], check=False)
    __import__('roster').sync()
    if args.demo_action == 'enable':
        print('The shared demo account is ON, now.')
        print('The key is keys/demo-key in c3t-roster. Every cadet can read it, so there is\n'
              'nothing for you to send: they clone, chmod 600, and log in. It stays the same\n'
              'key every time, so a cadet who used it last month does not need a new file.')
        if branch_key:
            print('keys/demo.pub is also merged on the roster branch. That no longer matters: '
                  'the switch\ndecides in both directions, and the merged file is only the '
                  'default for a range where\nnobody has ever used it.')
    else:
        print('The shared demo account is OFF, now. Its home directory is untouched; '
              '`sudo c3tctl reap --wipe-demo` clears it.')
        if branch_key:
            print('keys/demo.pub is still merged on the roster branch, and it stays off '
                  'regardless:\nthe switch is what decides.')


def visitor_records():
    """What is known about each visitor slot, from both places a slot can be opened.

    The immediate switch writes /etc/c3t/visitor-overrides.json; `--approval pr` writes the
    visitors block of the merged roster. Neither knows about the other, so anything that reads
    one of them alone is right about half the slots and silently wrong about the rest.
    """
    records = {}
    try:
        import yaml
        document = yaml.safe_load((DATA / 'roster/roster.yml').read_text()) or {}
        for row in document.get('visitors') or []:
            if isinstance(row, dict) and row.get('user'):
                records[row['user']] = dict(row)
    except Exception:                                              # noqa: BLE001
        pass
    try:
        for user, row in json.loads((CONFIG_DIR / 'visitor-overrides.json').read_text()).items():
            # The override is the later decision and wins, but only for the keys it carries.
            records[user] = {**records.get(user, {}), **row}
    except (OSError, ValueError):
        pass
    return records


def visitor_public_key(args):
    """The guest's public key, however it arrived, as a validated file on disk.

    Three ways in, because a visitor is usually somebody standing next to you with a laptop
    and not a git account. They have a key and can send you the file; or they have one and can
    paste the line into a chat window; or they have none at all, which is the common case for
    a guest from another team, and then the fastest correct answer is to make one here and
    hand them the private half.

    All three end at the same place: a bare public key in a root-only directory, validated by
    the same roster.key_text that refuses anything carrying authorized_keys options.
    """
    from roster import key_text
    key_dir = CONFIG_DIR / 'visitor-keys'
    key_dir.mkdir(mode=0o700, exist_ok=True)

    if args.key:
        key_text(args.key)                               # refuses anything but a bare public key
        return args.key

    public = key_dir / (args.user + '.pub')
    if args.key_text:
        atomic_write(public, args.key_text.strip() + '\n', mode=0o644)
        try:
            key_text(public)
        except ValueError:
            public.unlink(missing_ok=True)
            raise
        return public

    private = key_dir / args.user
    # A slot is reused across guests, so a fresh pair per enable is the point: the person who
    # held it last term must not still be able to log in as this term's visitor.
    private.unlink(missing_ok=True)
    public.unlink(missing_ok=True)
    run(['ssh-keygen', '-t', 'ed25519', '-N', '', '-C', f'c3t-{args.user}',
         '-f', str(private)], capture_output=True)
    private.chmod(0o600)
    public.chmod(0o644)
    key_text(public)
    print()
    print(f'Made a new key pair for {args.user}. Give the guest the private half below, and')
    print('nothing else. It is also kept root-only at ' + str(private) + '.')
    print('Anyone holding it can log in as this slot until it expires.')
    print()
    print('-' * 72)
    print(private.read_text().rstrip())
    print('-' * 72)
    print()
    print('They save that as a file, chmod 600 it, and connect with:')
    print(f'    ssh -i <that file> {args.user}@' + str(read_config().get('server_ip', '172.31.1.2')))
    print()
    return public


def visitor(args):
    import yaml
    path = DATA / 'roster/roster.yml'
    if args.visitor_action == 'list':
        rows = [r for r in json.loads((DATA / 'roster-state.json').read_text())
                if r['uid'].startswith('visitor')]
        # A slot can be opened two ways and both have to render the same. `visitor enable
        # --approval pr` lands in the merged roster and leaves nothing in the override file;
        # the immediate path writes the override and nothing in the roster. Reading only the
        # overrides showed a slot opened by pull request with a blank expiry, which is the one
        # column that says when it closes itself.
        overrides = visitor_records()
        for row in rows:
            row['expires'] = str(overrides.get(row['uid'], {}).get('expires') or '')
        if getattr(args, 'json', False):
            print(json.dumps(rows, indent=2))
            return
        print()
        print('  ' + tint('VISITOR SLOTS', 'heading')
              + tint('   five permanent slots, indices 21 to 25', 'muted'))
        print()
        print('  ' + tint(f'{"SLOT":<11}{"STATE":<9}{"GUEST":<26}{"SECTION":<9}EXPIRES', 'muted'))
        for row in sorted(rows, key=lambda r: r['uid']):
            record = overrides.get(row['uid'], {})
            live = bool(row.get('active'))
            state = tint('open', 'ok') if live else tint('free', 'muted')
            name = (record.get('name') or row.get('full_name') or '') if live else ''
            if name == row['uid']:
                name = ''
            expires = str(record.get('expires') or '') if live else ''
            section = (record.get('section') or row.get('section') or '') if live else ''
            print(f"  {row['uid']:<11}{state}{'':<5}{name[:25]:<26}{section:<9}{expires}")
        print()
        if not any(r.get('active') for r in rows):
            print('  ' + tint('No slot is open. c3tctl visitor enable <slot> --generate opens one.',
                              'muted'))
            print()
        return
    mode = args.approval or read_config().get('visitor_approval')
    if mode not in ('immediate', 'pr'):
        raise ValueError('Visitor approval policy is unset. Choose --approval immediate or --approval pr, or set visitor_approval in config.yml.')
    approved_checkout(path.parent, read_config()['roster_branch'])
    doc = yaml.safe_load(path.read_text())
    rows = doc.setdefault('visitors', [])
    row = next((r for r in rows if r['user'] == args.user), None)
    if row is None:
        row = {'user': args.user, 'index': 20 + int(args.user[-2:])}
        rows.append(row)
    if args.visitor_action == 'enable':
        args.key = visitor_public_key(args)
        row.update(name=args.name, section=args.section, expires=args.expires, enabled=True)
    else:
        row['enabled'] = False
    from roster import validate
    validate(doc)
    if mode == 'immediate':
        override_file = CONFIG_DIR / 'visitor-overrides.json'
        overrides = json.loads(override_file.read_text()) if override_file.exists() else {}
        if args.visitor_action == 'enable':
            key_dir = CONFIG_DIR / 'visitor-keys'
            key_dir.mkdir(mode=0o700, exist_ok=True)
            atomic_write(key_dir / (args.user + '.pub'), args.key.read_text())
        overrides[args.user] = row
        atomic_write(override_file, json.dumps(overrides, indent=2, default=str))
        event = {'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'actor': os.getenv('SUDO_USER', 'root'),
                 'action': args.visitor_action, 'user': args.user, 'approval': 'immediate', 'record': row}
        with (CONFIG_DIR / 'visitor-audit.jsonl').open('a') as audit:
            audit.write(json.dumps(event, default=str) + '\n')
        __import__('roster').sync()
        return
    branch = 'visitor-' + args.user + '-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%d%H%M%S')
    base = read_config()['roster_branch']
    run(['git', '-C', path.parent, 'checkout', '-b', branch])
    # try/finally, because this borrows the live checkout the host syncs from. Anything that
    # raised between here and the checkout back - a copy of a missing key file, a push Gitea
    # refuses, a pull request the API rejects - left /srv/c3t/roster sitting on the feature
    # branch, and approved_checkout then refuses it as not on the roster branch. Roster sync
    # would have failed every five minutes from then on: no new key, no new cadet, and no
    # visitor expiry, which is the one thing this command exists to schedule.
    try:
        if args.visitor_action == 'enable':
            shutil.copyfile(args.key, path.parent / 'keys' / (args.user + '.pub'))
        path.write_text(yaml.safe_dump(doc, sort_keys=False))
        run(['git', '-C', path.parent, 'add', 'roster.yml', 'keys'])
        run(['git', '-C', path.parent, '-c', 'user.name=C3T Platform', '-c', 'user.email=c3t-platform@localhost',
             'commit', '-m', f'{args.visitor_action} {args.user}; requested by {os.getenv("SUDO_USER", "root")}'])
        run(['git', '-C', path.parent, 'push', '-u', 'origin', branch])
        pr = gitea_api('/repos/c3t/c3t-roster/pulls', {'head': branch, 'base': base,
              'title': f'{args.visitor_action} {args.user}', 'body': 'Visitor access change requested by ' + os.getenv('SUDO_USER', 'root') + '. Requires XO review and CI.'})
    finally:
        run(['git', '-C', path.parent, 'checkout', '--force', base])
        run(['git', '-C', path.parent, 'clean', '-fd'], check=False)
    print('Visitor access is unchanged until review and merge: ' + pr['html_url'])


class Helpful(argparse.ArgumentParser):
    """An argument parser that answers a usage error with the whole page.

    `c3tctl`, `c3tctl roster` and `c3tctl visitor` are what somebody types when they want to
    find out what the options are, and argparse replies to each of them with two lines of
    usage and an error. That is the least useful moment to be terse. It is usually 1700 on a
    practice day, and the reader runs this twice a week.
    """

    def error(self, message):
        self.print_help(sys.stderr)
        sys.stderr.write(f'\n{self.prog}: error: {message}\n')
        sys.exit(2)


DATES = 'Takes today, tomorrow, yesterday, 2026-09-21, 21SEP2026, 21sep26 or 21SEP.'

EPILOG = """\
a practice day, and what runs each of these for you:

  0005   c3t-demo-reset.timer   reap --wipe-demo --recycle-workspaces
                                               wipe the demo workspace and rebuild every
                                               cadet container from the image, homes intact
  0300   c3t-deploy.timer       deploy --date tomorrow
  1545   c3t-sections.timer     sections --date today  merged plans become Drill Boards
  1550   c3t-decks.timer        deck --date today      and the same plans reach the projector
  1700   you, by hand           doctor --network       five minutes that saves the block
  1705   c3t-decks.timer        deck --date today      again, for a plan merged after 1550
  1750   the night's PE runs; targets carry a 130-minute TTL and die at 2000
  every 5 min    c3t-roster.timer, c3t-monitor.timer   roster sync, monitor
                 c3t-plans.timer     plans    `c3t plan` becomes a pull request
  every 10 min   c3t-reap.timer                        reap

and once a week, on a Sunday morning, which is not a practice day:

  0200   c3t-backup.timer       backup                 local snapshot; `backup` drops any
                                                       older than backup_retention_days
  0300   c3t-offsite.timer      offsite                the public rebuild seed, to GitHub
  0400   c3t-offhost-backup.timer   backup --offhost   only if config.yml names a destination
  0430   c3t-prune.timer        prune                  week-old build cache, and every
                                                       workspace image but the live one
                                                       and the two before it

so running these by hand is for when the timer has not come round yet, or has failed.
`prune` does not touch backups: snapshot retention happens inside `backup`, immediately
after it takes one.

examples:
  sudo c3tctl doctor --network
  sudo c3tctl sections --date 11SEP
  sudo c3tctl deploy --date 21SEP2026
  sudo c3tctl report --week
  sudo c3tctl aiwatch --days 7
  sudo c3tctl plans
  sudo c3tctl targets
  sudo c3tctl brief
  sudo c3tctl thm set a.cadet 55 --path NCL
  sudo c3tctl visitor enable visitor01 --name 'A Visitor' --section gold \\
       --key /root/visitor.pub --expires 2026-10-15 --approval pr

when something is wrong:
  systemctl --failed                     which timer is unhappy
  journalctl -u c3t-roster -n 50         and why
  sudo c3tctl doctor                     the host checks, without the live probes
"""


def reap_and_report(args, workspace_bytes=None):
    """Destroy what has expired, and tell the database what went.

    Lifted out of main's argument chain so it can be tested: the reporting below is
    the part that was missing for the whole semester, and a branch inside a
    sixty-arm if is a branch nothing can reach without argv.
    """
    cfg = read_config()
    ceiling = workspace_bytes or int(cfg.get('workspace_layer_kib', 10485760)) * 1024
    reaped = request('/reap', {'wipe_demo': args.wipe_demo,
                               'recycle_workspaces': args.recycle_workspaces,
                               'workspace_bytes': ceiling},
                     runner=True)
    print(reaped)
    # Tell the database what the runner just destroyed.
    #
    # This posted only for the demo account, and only on --wipe-demo. So the runner tore
    # down a cadet's expired box every ten minutes and the instances row kept
    # destroyed_at IS NULL for the rest of the year: the database went on claiming a
    # machine was up long after nothing was running. `c3tctl range` reads both and exists
    # to show exactly that disagreement, and it was being fed a stale answer.
    #
    # The rows did get cleared eventually, which is why this was easy to miss - roster
    # sync runs on the line below and posts a destruction for any account whose roster
    # fields changed. That is a coincidence, not a mechanism.
    #
    # The runner keys instances as "<user>:<exercise_id>", so each one names both halves
    # and the update is exact rather than a sweep over everything not destroyed.
    for key in (reaped or {}).get('reaped') or []:
        uid, _, exercise = str(key).partition(':')
        if uid and exercise:
            request('/internal/instances-destroyed',
                    {'uid': uid, 'exercise_id': exercise, 'reason': 'expired and reaped'})
    if args.wipe_demo:
        request('/internal/instances-destroyed', {'uid': 'demo', 'reason': 'nightly demo reset'})
    __import__('roster').sync()
    return reaped or {}


def main():
    p = Helpful(
        prog='c3tctl',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""\
c3tctl - host-side administration for BFE-Server.

Every platform write goes through the root-owned host token in /etc/c3t, so this runs as
root and only on this machine. Cadets never touch it; they use `c3t` inside their
workspace, which reaches the same API with their own credential and their own authority.""",
        epilog=EPILOG)
    sub = p.add_subparsers(dest='command', required=True, metavar='COMMAND')

    def add(name, brief, detail, epilog=None):
        return sub.add_parser(name, help=brief, description=detail, epilog=epilog,
                              formatter_class=argparse.RawDescriptionHelpFormatter)

    for cmd, brief, detail in (
        ('deploy', 'stage an approved exercise for a date', """\
Stage what a practice date runs on, so cadets can start it.

ON A LAB NIGHT, which is every skills night of the spring, that is the night's lab from
labs/ in the installed platform. Its proof is checked first, and if the lab, the workspace
image or the lab's own box has changed since, the lab is proven again here before it is
staged; a lab that cannot be proven is not staged, and this fails saying which task.
Staging a night a second time when nothing has changed changes nothing.

ON A NIGHT WITH AN AUTHORED EXERCISE, as in the fall, it fetches the exercise repository's
merged main, and refuses unless that exact commit carries a c3t/exercise success status
posted by the c3t-platform account - the context name alone is forgeable by anyone with
write access. It then re-reads the local CI receipt, re-hashes the tested image archive,
loads those exact image IDs, and stages the files read-only under /srv/c3t/exercises. It
never rebuilds a Dockerfile or pulls a tag after approval, and it refuses to reuse an
exercise id with different files.

Section Drill Boards for the date are compiled first, so a board-only night still works.
c3t-deploy.timer does this at 0300 for the following day."""),
        ('teardown', "destroy the running targets for a date's exercises", """\
Destroy the range instances belonging to that date's exercises: containers, VM overlays
and the firewall permissions that went with them.

Records are untouched. Submissions, attendance and notes all survive; this only takes
down what is running. Expired instances are collected by reap on their own anyway."""),
    ):
        add(cmd, brief, detail).add_argument(
            '--date', type=date_arg, required=True, metavar='DATE',
            help='practice date. ' + DATES)

    # Run by c3t-sections.timer at 1545, and by hand when a plan merges after that.
    add('sections', 'compile merged section plans into Drill Boards', """\
Turn the section training plans the XO has merged into that night's Drill Boards.

A board is one practices row and its drills, open 1715 to 1820 where the team's practice
opens at 1620. A board that already has a signed-off drill is frozen and will not be
rewritten.

A plan that names no target is database-only: profile none, nothing is staged under
/srv/c3t/exercises and `c3t start` is a deliberate 409, because there is nothing to
start. Its drills are signed off by the Section Leader or graded against answers the
Section Leader wrote. A plan that names a target from the catalogue is staged, and then
the section gets a real box on each cadet's own /24 and a drill may also be verify: flag.
Either way no text from a plan becomes an argument to bash, docker or virsh: what is
staged is written from deploy/targets/catalogue.yml.

A section with no merged plan gets a board too, from the lesson's own default drills.

c3t-sections.timer does this at 1545, and c3t-deploy.timer at 0300 the night before.
Run it by hand when a plan is merged after 1545."""
        ).add_argument('--date', type=date_arg, required=True, metavar='DATE',
                       help='practice date. ' + DATES)

    add('key', "tonight's answers, for the people who mark", """\
Print everything that decides whether a hand-in is right tonight: every drill on every
section's board with what it accepts, and the written grading key that ships beside the
team exercise.

WHO CAN RUN IT. The XO, the CIC and the coaches - the same people the c3t-admin group lets
run c3tctl at all. Not Section Leaders, and that is deliberate rather than an oversight: this
prints every section's answers and the whole team exercise, and a Section Leader is a cadet
being graded on that same exercise. They sign their own section's drills off from the plan
they wrote.

The two halves used to live apart. The written key is a file readable only by root, four
directories down a path nobody remembers; the section answers are not in it at all, because a
Section Leader typed them into a plan and they live in the database. On a night when a
section has no leader on the range, the person holding both is the CIC.

Flags are not printed and cannot be: the platform computes a different one per cadet and
grades it itself. What prints is where it was planted.

examples:
  sudo c3tctl key                 tonight
  sudo c3tctl key --date 21SEP    another night""").add_argument(
        '--date', type=date_arg, default=None, metavar='DATE',
        help='practice date. ' + DATES)

    deck_parser = add('deck', "build the night's slides and put them on the web", """\
Build one practice deck from the section plans the XO has merged, and publish it.

This is the other half of `sections`. A merged plan becomes a Drill Board at 1545; this
is what puts the same plan on the projector. Before it existed somebody had
to notice the merge, copy the YAML out to an authoring checkout, build it there and carry
the file back, which is three chances to project last week's drills.

Published decks are served at https://172.31.1.2/decks/ over HTTPS, with an index page.
They carry the drill text and the Section Leader's name; the accepted answers for a graded
drill are NOT in the deck and never leave the range.

c3t-decks.timer builds today's at 1550 and again at 1705, so a plan merged after the first
run still reaches the projector. A rebuild that would change nothing is skipped, so running
it by hand costs nothing.

examples:
  sudo c3tctl deck --date today          build it and publish it
  sudo c3tctl deck --date 21SEP --force  rebuild even if nothing changed
  sudo c3tctl deck --date today --out ~/tonight.pptx   and keep a copy here
  sudo c3tctl deck list                  what is on the web now
  sudo c3tctl deck unpublish --date 21SEP""")
    deck_actions = deck_parser.add_subparsers(dest='deck_action', metavar='ACTION')
    deck_list_parser = deck_actions.add_parser('list', help='what is published, and where')
    deck_list_parser.add_argument('--all', action='store_true',
                                  help='include the nights that have already gone by')
    publish_parser = deck_actions.add_parser(
        'publish-upload', help='put staged Section Leader uploads on the web',
        description='Publish decks a Section Leader uploaded from the browser.\n\n'
                    'Runs as root from c3t-deck-upload.path the moment one is staged, '
                    'because /srv/c3t/decks belongs to root and the web tier does not. '
                    'Re-checks the bytes, refuses a deck that prints a graded drill\'s '
                    'accepted answer, and keeps whatever it replaced.')
    publish_parser.add_argument('--dry-run', action='store_true',
                                help='say what would be published and publish nothing')
    deck_actions.add_parser('unpublish', help='take one date off the web'
                            ).add_argument('--date', type=date_arg, required=True,
                                           metavar='DATE', help='practice date. ' + DATES)
    deck_parser.add_argument('--date', type=date_arg, metavar='DATE',
                             help='practice date. ' + DATES)
    deck_parser.add_argument('--ahead', type=int, metavar='DAYS', nargs='?', const=7,
                             help='build every lesson from today out to DAYS ahead '
                                  '(default 7) instead of one date')
    deck_parser.add_argument('--force', action='store_true',
                             help='rebuild even when nothing has changed')
    deck_parser.add_argument('--out', metavar='FILE',
                             help='also write a copy here, for a laptop or a projector stick')
    deck_parser.add_argument('--quiet', action='store_true',
                             help='say nothing when there is no practice on that date')

    roster_parser = add('roster', 'apply or show the roster', """\
Fetch the merged main of c3t-roster and make the host match it.

Creates Unix accounts, home directories and disk quotas, writes each cadet's
authorized_keys from the approved public key, and sets the c3t-* group membership that
decides who gets a shell and who is force-shelled into c3t-shell. An account that leaves
the roster is expired and its key file emptied; a changed key, role or section revokes
every outstanding token and destroys the old workspace.

Nothing here invents a cadet. An entry with enabled: false gets its permanent index, its
account and its quota, and an empty authorized_keys - so it grants nobody anything.

c3t-roster.timer runs this every five minutes and c3t-roster.path on any change, so a
merged roster lands within five minutes without anyone typing this.

`show` changes nothing: it prints who is on the roster, by section, and who can actually log
in. An account exists the moment the roster names it and still cannot log in until a key is
merged for it, and the difference between those two is what decides whether a section has a
leader on the night.""")
    roster_parser.add_argument('action', choices=['sync', 'show'],
                               help='sync applies the merged roster; show only prints it')
    roster_parser.add_argument('--json', action='store_true',
                               help='the raw rows, for a script rather than a person')

    add('schedule', 'load the practice calendar into the database', """\
Rebuild the calendar seed and load it.

The calendar is schedule.py with every change made by `c3tctl reschedule` applied. This
seeds every practice in it with its window and lead, plus the HTB windows, section
assignments and THM targets. It also writes the per-date authoring drafts for the fall's
deck nights under out/range, which preserve each deck's exact PE text and deliberately
invent no targets, tiers or verifiers. A spring lab needs no draft: it is under labs/.

Practices the calendar no longer contains are retired. Only rows this command created and
that hold no attendance, task, instance or note are removed; anything with a record is kept
and named in the output, and deployed exercises and Drill Boards are never touched. A
practice that has a record and whose date differs from the calendar's stays where it is
recorded, and is named too.

`c3tctl reschedule` and `c3tctl upgrade` both run this themselves."""
        ).add_argument('action', choices=['sync'], help='only sync is supported')

    reaper = add('reap', 'destroy expired instances and expired visitors', """\
Collect everything whose time is up.

Destroys range instances past their TTL, expires visitor accounts past their date and
wipes their homes, and rebuilds the C3T-ACCESS firewall chain from scratch so no network
permission outlives the instance that justified it. Finishes with a roster sync.

c3t-reap.timer runs this every ten minutes, and the runner sweeps its own expiries every
thirty seconds as well."""
        )
    reaper.add_argument('--wipe-demo', action='store_true',
                        help="also wipe the shared demo account's workspace, as c3t-demo-reset.timer does at 0005")
    reaper.add_argument('--recycle-workspaces', action='store_true',
                        help='also rebuild every cadet workspace container from the image. '
                             'Homes are bind mounts and are untouched; only what a cadet '
                             'installed inside the container is discarded. c3t-demo-reset.timer '
                             'does this at 0005, so every practice starts on the image and a '
                             'cadet reinstalls what they actually need.')

    approver = add('approve', 'approve and merge a pull request from here', """\
Approve a pull request and merge it, without leaving the host.

Gitea puts Approve behind the Files-changed tab and offers no way to move it, so the
action the XO performs most often is the least reachable thing in the interface. This
is that action where the XO already is.

It is not a way around the rule. The approval is a real review, submitted by a real
account on the merge allowlist, recorded on the pull request under that name for anyone
to read afterwards. CI must still be green: an unmet check is refused here exactly as it
is in the web interface. What this removes is the tab hunting, not the gate.

It needs that person's own Gitea token in /etc/c3t/gitea-approver-token, created once.
Run it with no arguments and it tells you how.

The merged branch is deliberately kept. Deleting it is what leaves a reopened pull
request reporting "missing fork information" with no merge button and nothing to merge
from.""", """\
examples:
  sudo c3tctl approve --list                 what is open, and whether CI is green
  sudo c3tctl approve c3t-roster 3           approve it and merge it
""")
    approver.add_argument('repository', nargs='?', choices=AUTHORED, metavar='REPOSITORY',
                          help='c3t-roster, c3t-exercises or c3t-lessons')
    approver.add_argument('number', nargs='?', type=int, metavar='NUMBER',
                          help='the pull request number')
    approver.add_argument('--list', action='store_true', dest='listing',
                          help='list every open pull request instead, with its CI state')

    add('prune', 'clear old build cache and superseded workspace images', """\
Take back what Docker accumulates and nothing else removes.

Clears build cache older than a week, then removes every c3t-workspace image except the
one in use and the two before it, which are kept for a rollback. An image a container
still uses is kept and tried again next time. Backups are not touched; `backup` ages
those out itself.

c3t-prune.timer runs this at 0430 every Sunday.""")

    add('monitor', 'record range health for the dashboard', """\
Take a health reading and store it for the dashboard.

Records free disk and the runner's view of running instances. Below 20% free it also logs
a warning naming the platform owner and exits non-zero; the runner independently refuses
to start new targets below 15%. Below 15% it also takes space back: it clears Docker's
build cache and resets every workspace holding more than 1 GiB outside its home. Homes are
never touched.

c3t-monitor.timer runs this every five minutes."""
        ).add_argument('--json', action='store_true',
                       help='the raw reading, for a script rather than a person')

    add('doctor', 'check the platform, and the range if asked', """\
The 1700 check. Five minutes that prevents the most common failure.

Without --network it checks, and reports pass or fail for each: the compose project, the
API and the runner; free disk, the sshd configuration, user quotas, the firewall hook and
whether the installed tree still matches its commit stamp; the workspace image, whether
any C3T unit has failed or is not scheduled, whether the next practice has a current
deck, how old the newest backup is and whether it was restored, and how the last canary
login went.

--network additionally proves the isolation properties live: that two cadets cannot reach
each other, that a workspace can reach the API, and that a target cannot reach this host.
It needs nobody logged in: with no workspace running it stands one up for the probe.

It is not a substitute for the acceptance pass in the design: packet captures during a
target's egress attempt, and a rebuild of the whole host from restore/RESTORE.md, are
still done by hand."""
        ).add_argument('--network', action='store_true',
                       help='also run the live isolation probes (needs a logged-in cadet workspace)')

    add('backup', 'take a local snapshot of everything that matters', """\
Snapshot the platform into /var/lib/c3t/backups.

Contains a PostgreSQL custom-format dump, Gitea's supported live dump - not a copy of a
running sqlite file - the artifacts, the exercise and roster checkouts, the permanent
identity ledger, and every cadet's home directory as an archive of its own: their work, so
not files over 50 MB and not `.cache`. A home too large to hold is left out and named in the
output and in homes.json. Both dumps are read back before the snapshot is labelled complete: the
database dump has to list the tables a restore needs, and the Gitea zip has to pass its own
checksums and contain a database. Then the whole snapshot is restored, into scratch
containers that have no network: see `c3tctl restore --help`. A run that fails any of this
removes what it wrote, and the next run starts clean. Finished snapshots carry SHA-256
manifests, which `c3tctl doctor` re-checks.

The newest two are always kept, however old they are. Anything older than
backup_retention_days goes, which in a normal week means exactly two on disk.

Protect the destination: a backup holds flag and session credentials as well as training
records.

c3t-backup.timer runs this at 0200 on Sundays and two snapshots are kept, which is the last
two weeks. It was nightly with thirty days kept, which rewrote several gigabytes of dump and
rsync every night for a range whose records only change on the two evenings a week it is
used. c3t-offhost-backup.timer copies the finished snapshot away at 0400 the same
morning, when `offhost_backup` in /etc/c3t/config.yml names a destination. Set to `disabled`
it is not enabled at all, which is the state a range with no off-host destination should be
in - a unit that fails every week is one people learn to ignore.
`c3tctl doctor` fails if the newest snapshot is more than nine days old, so a Sunday that
does not run is visible on the Monday."""
        ).add_argument('--offhost', action='store_true',
                       help='also rsync the finished snapshot to offhost_backup in config.yml')

    upgrading = add('upgrade', 'bring this range up to a commit, safely', """\
Install a checkout of the platform repository onto this range, and prove the result.

It works out what differs between the checkout and what is installed, and what each
difference means: an image to rebuild, a service to restart, a proxy to reload. Then, in
an order that makes a failure harmless:

  prove    every image that would change is built from the checkout under a candidate tag,
           and the new proxy configuration is loaded in test. Nothing on the range has
           changed yet, so a commit that does not build costs nothing.
  refuse   if a practice is in progress, or starts within fifteen minutes, and the plan
           restarts the API or the runner. Workspaces and the proxy are not interrupted by
           an upgrade; a cadet in the middle of `c3t submit` is.
  apply    install the files, promote the images, restart what the plan named, and wait
           for each to answer before going on.
  check    `doctor`, then `canary`, against the range as it now is.

The checkout must have no uncommitted changes, because the range is stamped with the commit
it was installed from. Changes to the compose file, the database schema, sshd, sudoers and
the other things only bootstrap applies stop it before anything is touched.

The image that was running is kept under a rollback tag. Workspaces already running keep
the image they started with until they are next created, which is nightly.""", """\
examples:
  sudo c3tctl upgrade --from ~/ay27-practical-lessons --dry-run     what would happen
  sudo c3tctl upgrade --from ~/ay27-practical-lessons               do it""")
    upgrading.add_argument('--from', dest='source', required=True, metavar='CHECKOUT',
                           help='a clean git checkout of the platform repository')
    upgrading.add_argument('--dry-run', action='store_true',
                           help='say what differs and what it would mean, and change nothing')
    upgrading.add_argument('--during-practice', action='store_true',
                           help='restart the API or runner even though a practice is in progress')

    add('canary', 'log in as the demo account and use the shell and the desktop', """\
Walk the path a cadet takes, end to end, and say how far it got.

As the shared demo account, which exists to be logged in to and whose work reaches nobody's
record: ssh in through the forced command, read the login card, ask `c3t console` for a
sign-in link, trade the link for a browser session, open the shell's websocket through the
edge and type a command into it, then open the desktop's and read the VNC server's greeting.

It sends only what a cadet's laptop would, so it fails where they would. ssh is strict
about this host's own keys and TLS trusts the range's own certificate and nothing else.

The live isolation probes of `doctor --network` run as its last step: that two cadets
cannot reach each other, that a workspace reaches the API and nothing else on this host,
and that a target has no route off it. They used to run only when somebody asked.

c3t-canary.timer runs this at 1500 every day, `c3tctl doctor` reports the last result, and
a failure goes into the brief and onto the dashboard. If the demo workspace was not running
beforehand it is removed afterwards; if it was, it is left alone.

With the demo account switched off there is nobody to log in as, and this says so and
exits cleanly: that is a decision, not a fault.""", """\
examples:
  sudo c3tctl canary             about ten seconds; exits non-zero if any step fails
  sudo c3tctl canary --browser   also open both pages in headless Chromium; after changing a page"""
        ).add_argument('--browser', action='store_true',
                       help='also drive the shell and the desktop in a real browser and fail on '
                            'anything it objects to (builds a browser image on first use)')

    restoring = add('restore', 'prove a snapshot restores, without touching the range', """\
Rehearse a restore, in scratch containers that have no network and none of the range's
volumes.

  the database   the pinned PostgreSQL image, initialised by db-init.sh, then the same
                 pg_restore --clean that restore/RESTORE.md tells a person to type. Every
                 table is counted and compared with the counts recorded when the snapshot
                 was taken.
  Gitea          the dump is laid out as a data directory, its database is rebuilt from the
                 SQL in the dump, Gitea's own binary reads it, and git checks every object
                 in every repository.
  secrets        the archive has to open and hold what a rebuild cannot regenerate.

`c3tctl backup` does this to every snapshot before it calls it complete, so this command
is for rehearsing an older one, or for looking. It takes under a minute and is safe on a
practice night.

A real restore is still done by hand from restore/RESTORE.md. --gitea-into is the one step
of it that lives here, because it is the step the rehearsal runs every week: it lays a
snapshot's Gitea out in an EMPTY directory, owned by the uid Gitea runs as, and refuses a
directory that has anything in it.""", """\
examples:
  sudo c3tctl restore                       which snapshot is newest, and when it was rehearsed
  sudo c3tctl restore --verify              rehearse the newest
  sudo c3tctl restore --verify --snapshot 20261108T070032Z
  sudo c3tctl restore --compare             has the live database moved since the snapshot?
  sudo c3tctl restore --gitea-into /srv/c3t/gitea      # only into an empty directory""")
    restoring.add_argument('--verify', action='store_true',
                           help='restore the snapshot into scratch containers and check what comes back')
    restoring.add_argument('--snapshot', metavar='NAME',
                           help='a finished snapshot under /var/lib/c3t/backups (default: the newest)')
    restoring.add_argument('--gitea-into', metavar='DIR',
                           help="lay the snapshot's Gitea out in DIR, which must be empty")
    restoring.add_argument('--compare', action='store_true',
                           help='count the live database against the snapshot (read-only)')

    seedling = add('offsite', 'write the rebuild seed into the public repository', """\
Write the machine half of this range into a checkout of the public platform repository.

GitHub holds the machine; Gitea holds the people. A full snapshot carries every cadet's
name, record, key and the secret their flags derive from, and that belongs on this host and
on the off-host copy, not on a public forge. What a public repository can usefully hold is
the other half - pinned image digests, the configuration shape, the calendar row counts and
the commit this host was running - so that a fresh Ubuntu box plus ./deploy.sh is a working
empty range, and the snapshot restores the people on top of it.

It writes restore/ as a few tens of kilobytes of readable, diffable text, commits it, and
with --push sends it using the deploy key in /etc/c3t/github-key. Without that key it stops
after the commit and tells you how to make one. restore/RESTORE.md is the recovery
procedure and is rewritten every time, so it can never drift from the platform it describes.

c3t-offsite.timer runs this weekly, after the Sunday backup.""",
                   """\
examples:
  sudo c3tctl offsite --into /opt/c3t-public
  sudo c3tctl offsite --into /opt/c3t-public --push
""")
    seedling.add_argument('--into', type=Path, default=None, metavar='DIR',
                          help='a git checkout of the public platform repository; defaults to '
                               'offsite_repo in config.yml')
    seedling.add_argument('--push', action='store_true',
                          help='push with the deploy key in /etc/c3t/github-key')

    lab_parser = add('lab', 'the spring labs: which are ready, and prove one', """\
The labs the spring's practices run on: what each night has, and whether it is ready.

A lab is one exercise for the whole team, under labs/ in the platform repository and
installed with it. With no action this lists every lab night from today and says, for each,
whether its lab is written, proven and staged.

PROVING. No lab reaches cadets until this range has solved it. `prove` stages the lab under
a name of its own, starts it on the real runner for the shared demo account, runs the lab's
solve.sh inside that workspace with the tools a cadet has, and hands every answer to the
grader a cadet's answer meets. Then it shows each checker work it must refuse. The receipt
names the lab's content, the workspace image and the lab's own images; when any of the three
changes the proof no longer stands, and `c3tctl deploy` proves the lab again before it
stages it. Nothing is written to the database and nobody's record is touched.

It will not run while a practice is in progress: it works as the demo account, which a
cadet whose key has not merged may be using.

STAGING is not here. `sudo c3tctl deploy --date DATE` stages the lab for a date, and
c3t-deploy.timer does that at 0300 the night before.""", """\
examples:
  sudo c3tctl lab                        every lab night, and what state its lab is in
  sudo c3tctl lab prove pcap-analysis    stand it up and solve it, now
  sudo c3tctl lab prove --all            every lab whose proof is missing or out of date
  sudo c3tctl lab prove pcap-analysis --keep   leave a failed proof standing to look at
  sudo c3tctl lab build pcap-analysis    build its target image without proving it
  sudo c3tctl lab key pcap-analysis      the lead's sheet and the key, before it is staged
  sudo c3tctl lab prove pcap-analysis --from ~/ay27-practical-lessons
                                         rehearse a lab from a checkout, before it is installed
  sudo c3tctl lab evidence memory-forensics ~/fs01.mem
                                         put a large evidence file in place, checked by hash
""")
    lab_actions = lab_parser.add_subparsers(dest='action', metavar='ACTION')
    lab_list = lab_actions.add_parser('list', help='every lab night from today, and its state')
    for parser in (lab_parser, lab_list):
        parser.add_argument('--json', action='store_true', help='the same facts, for a script')
    lab_prove = lab_actions.add_parser('prove', help='stand a lab up on this range and solve it')
    lab_prove.add_argument('lab', nargs='?', metavar='LAB', help='the lab, as `c3tctl lab` names it')
    lab_prove.add_argument('--all', action='store_true',
                           help='every lab whose proof is missing or out of date')
    lab_prove.add_argument('--keep', action='store_true',
                           help='if it fails, leave it standing so you can look')
    lab_prove.add_argument('--clean', metavar='LAB', help='remove what a kept proof left behind')
    lab_prove.add_argument('--during-practice', action='store_true',
                           help='prove it even though a practice is in progress')
    lab_prove.add_argument('--from', dest='source', metavar='CHECKOUT',
                           help='rehearse the lab from a checkout of the platform repository '
                                'instead of the installed tree; nothing is recorded')
    lab_build = lab_actions.add_parser('build', help="build a lab's target image")
    lab_build.add_argument('lab', nargs='?', metavar='LAB')
    lab_build.add_argument('--all', action='store_true', help='every lab that has a target')
    lab_key = lab_actions.add_parser('key', help="the lead's sheet and the key for one lab")
    lab_key.add_argument('lab', metavar='LAB')
    lab_evidence = lab_actions.add_parser(
        'evidence', help='put a large evidence file a lab names where the range looks for it',
        description='Some evidence is too large for git: a memory image is half a gigabyte. A lab '
                    'names such a file by its SHA-256, and this copies the file you built into '
                    '/srv/c3t/artifacts/labs/<lab>/ after checking it is that exact file.')
    lab_evidence.add_argument('lab', metavar='LAB')
    lab_evidence.add_argument('file', metavar='FILE', help='the file, named as lab.yml names it')

    moving = add('reschedule', 'move a practice, swap two, or name who leads one', """\
Change the calendar on the range, in one command, with everything that belongs to it.

With no action it prints the calendar from today and every change made to it here.

A move changes the practice's date and nothing else about it: the id, the lab, the number
a cadet types after --exercise and the lead all go with it. Its attendance window keeps its
times, and if its lab is already staged the window that lab opens and closes in moves too.
The login card, `c3t exercises`, the dashboard and `c3tctl deploy` all show the new date
from that moment.

It refuses, and changes nothing, when:
  - anybody has a record against the practice: a login inside its window, a confirmed
    attendance, a hand-in, a started box. That night happened, and history does not move
  - the practice or its new date is already in the past
  - the new date already has a practice. `swap` exchanges two
  - a Drill Board compiled for the old date has been worked on

A Drill Board for the old date that nobody has touched is retired with it. Section plans are
filed for a date and stay with that date; the command names any that were filed so their
Section Leaders can refile with `c3t plan`.

Every change is written to /etc/c3t/calendar.json, which is the record of who moved what
and why, and is inside every snapshot. schedule.py in the repository stays the season as it
was planned; nothing there needs editing for a night that has to move.

WHO CAN RUN IT. The CIC, the XO and the coaches: the people the c3t-admin group lets run
c3tctl at all. From the `c3t` menu it is under The calendar.""", """\
examples:
  sudo c3tctl reschedule                            the calendar, and what has moved
  sudo c3tctl reschedule move 07JAN 08JAN           move that night to another date
  sudo c3tctl reschedule move 07JAN 08JAN --dry-run say what would happen, change nothing
  sudo c3tctl reschedule move 07JAN 08JAN --reason "post closed for weather"
  sudo c3tctl reschedule swap 07JAN 12JAN           two practices exchange dates
  sudo c3tctl reschedule undo 08JAN                 back to where it was before its last move
  sudo c3tctl reschedule lead 07JAN Surname         who leads it; `none` clears the name
  sudo c3tctl reschedule cancel 21JAN --reason "..."   take a practice off the calendar
  sudo c3tctl reschedule restore sp27-osint         put a cancelled one back
  sudo c3tctl reschedule restore sp27-osint 30MAR   ... on a different date

A date is written the way every other command takes it: 07JAN, 7jan27, 2027-01-07, today,
tomorrow. A practice can also be named by its id, as `sudo c3tctl reschedule` prints it.
""")
    import reschedule as _reschedule
    moves = moving.add_subparsers(dest='action', metavar='ACTION')
    listing = moves.add_parser('list', help='the calendar from today, and every change made here')
    for parser in (moving, listing):
        parser.add_argument('--all', action='store_true', help='include the nights already gone by')
        parser.add_argument('--json', action='store_true', help='the same facts, for a script')

    def changing(name, brief):
        parser = moves.add_parser(name, help=brief)
        parser.add_argument('--reason', default='', metavar='TEXT',
                            help='why, in a line. Kept in the ledger and the audit log')
        parser.add_argument('--dry-run', action='store_true',
                            help='ask every question and change nothing')
        return parser
    mover = changing('move', 'move one practice to another date')
    mover.add_argument('what', type=_reschedule.what_arg, metavar='WHICH',
                       help='the date the practice is on now, or its id')
    mover.add_argument('to', type=date_arg, metavar='TO', help='the date to move it to')
    swapper = changing('swap', 'exchange the dates of two practices')
    swapper.add_argument('first', type=_reschedule.what_arg, metavar='WHICH')
    swapper.add_argument('second', type=_reschedule.what_arg, metavar='WITH')
    undoer = changing('undo', 'put a practice back where it was before its last move')
    undoer.add_argument('what', type=_reschedule.what_arg, metavar='WHICH',
                        help='the date it is on now, or its id')
    leader = moves.add_parser('lead', help='name who leads a practice')
    leader.add_argument('what', type=_reschedule.what_arg, metavar='WHICH')
    leader.add_argument('who', metavar='NAME', help='the name to print, or `none` to clear it')
    canceller = changing('cancel', 'take a practice off the calendar')
    canceller.add_argument('what', type=_reschedule.what_arg, metavar='WHICH')
    restorer = changing('restore', 'put a cancelled practice back')
    restorer.add_argument('what', metavar='ID', help='the id of the cancelled practice')
    restorer.add_argument('to', type=date_arg, nargs='?', metavar='DATE',
                          help='a date other than the one it was last on')

    retire = add('retire', 'remove a deployed exercise the calendar no longer contains', """\
Remove a deployed exercise that is no longer on the calendar.

`schedule sync` deliberately never touches a deployed exercise: it retires only rows it could
have created itself, which keeps a calendar reseed from silently deleting a staged night. That
is the right rule, and it leaves one gap - when a lesson changes after it has been staged, the
old practice sits on the same date as the new one and nothing removes it, so a date lookup has
two rows to choose between.

This is the deliberate act that removes one. It refuses the moment anybody's work is attached:
attendance, a submission, a running instance, a note or an attestation. Tasks alone are not a
record - the deployment wrote them, not a cadet - and they go with it.

It also unstages the read-only copy under /srv/c3t/exercises, so the files and the database
agree afterwards.""",
                 """\
examples:
  sudo c3tctl retire --exercise 2026-09-21-linux-cli-networking
""")
    retire.add_argument('--exercise', required=True, metavar='ID',
                        help='the exercise id, as `c3t exercises` prints it')

    add('export', 'dump every record as JSON, stamped with a semester label', """\
Write every record this platform holds to stdout as JSON, for the CIC's end-of-term review.

--semester is a LABEL, not a filter. There is one season on a range at a time and no row
carries a semester, so the name you give is stamped into the document and changes nothing
about what comes out. It is there so a file on somebody's laptop next August says which
term it is. Asking for a term that never existed produces this term's records under that
name, which is worth knowing before you trust a filename.

    sudo c3tctl export --semester fall26 > fall26.json"""
        ).add_argument('--semester', required=True, metavar='NAME',
                       help='semester label stamped into the export, for example fall26; '
                            'it does not select records')

    report = add('report', 'the consolidated report the CIC reads', """\
Produce the consolidated report: who trained, who is behind, and the AAR skeleton the XO
fills in for the CIC.

Sections are replayed from the section a cadet was in on the night in question, not the
one they are in today, so an old report does not change when the roster does.""")
    report.add_argument('--week', action='store_true', help='the last seven days')
    # type=date_arg like every other --date on this tool. Without it the string went
    # straight into the query and the API answered `HTTP 422: Invalid isoformat string:
    # '21SEP'` - to the one person on the team whose manual documents `report --date 21SEP`
    # as the way to read a single night.
    report.add_argument('--date', type=date_arg, metavar='DATE',
                        help='a single practice date instead. ' + DATES)
    report.add_argument('--json', action='store_true',
                        help='the whole payload rather than the AAR text')

    htb = add('htb', 'load reviewed HTB claims', """\
Load a reviewed HTB export into the platform.

The file is the JSON produced by the platform's own export, holding windows, assignments
and targets. A cadet's claim is not a completion: a Section Leader reads the writeup and
confirms or rejects it with `c3t htb review`, and any new claim clears an existing
sign-off.""")
    htb.add_argument('action', choices=['load'], help='only load is supported')
    htb.add_argument('sheet', type=Path, metavar='FILE', help='JSON export to load')

    archive_parser = add('archive', 'fold nights that have gone by out of the published page', """\
Rewrite the parts of the platform that cannot work out for themselves that a night has passed.

Almost nothing needs this. The listings and the menus archive against today at the moment
somebody looks, so they are right every day on their own. /decks/index.html is the exception:
it is a static page with no script allowed, so its "earlier nights" fold is baked in when the
file is written, and between publishes it goes stale.

Runs daily from c3t-archive.timer. Running it by hand is for when the timer has not come
round yet.""")
    archive_parser.add_argument('--dry-run', action='store_true',
                                help='say what would change and change nothing')

    range_parser = add('range', 'what is on the range for one night, and how to put it there', """\
Everything that decides whether a night can run, on one screen.

The Practice Exercise, the four Drill Boards, the deck, and what is actually running right
now - read from the database, from Docker and from libvirt rather than from any one of them,
because they disagree and the disagreement is the interesting part.

It reads and never writes. What is missing is printed as the command that would fix it.

  sudo c3tctl range                  tonight
  sudo c3tctl range --date tomorrow  the next practice, before it matters
  sudo c3tctl range --json           the same facts, for a script""")
    range_parser.add_argument('--date', type=date_arg, metavar='DATE',
                              help='today, tomorrow, 21SEP2026 or 2026-09-21')
    range_parser.add_argument('--json', action='store_true', help='machine-readable')

    thm_parser = add('thm', 'record TryHackMe path progress', """\
Record TryHackMe progress against a path.

Paths are CPTC, WEBEX, FORENSICS and NCL, and percentages are 0 to 100. Progress is
append-only: every report is a new row with its source, and the current figure is simply
the newest one. Nothing here invents a number - import the real values.

THM paths are an administrative assignment, not a specialty. Everyone trains the full
skill set.""")
    thm = thm_parser.add_subparsers(dest='action', required=True, metavar='ACTION')
    setter = thm.add_parser('set', help='set one cadet on one path',
                            description='Set one cadet\'s percentage on one path.')
    setter.add_argument('uid', help='cadet account, for example a.cadet')
    setter.add_argument('percent', type=int, help='0 to 100')
    setter.add_argument('--path', required=True, choices=['CPTC', 'WEBEX', 'FORENSICS', 'NCL'],
                        help='which path the percentage is against')
    exempt = thm.add_parser('exempt', help='a section with no licences to hand out',
                            description='Mark a section exempt from TryHackMe for the '
                                        'semester, or lift an exemption.\n\n'
                                        'An exempt section reads green on `c3t async` and on '
                                        'the dashboard instead of "no report", and is never '
                                        'counted as behind on a path it was never given a '
                                        'licence for. Anyone on the section who does report '
                                        'progress still has it recorded and shown.')
    exempt.add_argument('section', choices=['black', 'gold', 'grey', 'red'])
    exempt.add_argument('--reason', help='why, for whoever reads this in November')
    exempt.add_argument('--clear', action='store_true', help='lift the exemption instead')
    thm.add_parser('exemptions', help='which sections are exempt, and why')
    importer = thm.add_parser('import', help='load many from a CSV',
                              description='Load many rows from a CSV with columns uid,path,percent.')
    importer.add_argument('file', type=Path, metavar='FILE', help='CSV with columns uid,path,percent')

    visitor_parser = add('visitor', 'manage the five visitor slots', """\
Manage the five visitor accounts, indices 21 to 25.

They are permanent slots, not people: a slot is enabled for a named guest until a date,
then expires on its own, wiping the home and any running instance while leaving the
training history intact. Visitors are always guests - they hold no staff authority
whatever a roster claims.

Enabling needs an approval route. --approval pr opens a roster pull request and changes
nothing until the XO merges it. --approval immediate records a root-owned override and
audit entry and takes effect at once. If neither is given, visitor_approval in config.yml
decides, and an unset policy is an error rather than a guess.""")
    v = visitor_parser.add_subparsers(dest='visitor_action', required=True, metavar='ACTION')
    listing = v.add_parser('list', help='show the five slots and their state',
                           description='Show each visitor slot and whether it is enabled.')
    listing.add_argument('--json', action='store_true', help='the raw rows, for a script')
    for cmd in ('enable', 'disable'):
        item = v.add_parser(
            cmd, help=f'{cmd} one visitor slot',
            description=('Enable a slot for a named guest until a date.'
                         if cmd == 'enable' else
                         'Disable a slot. Its home and any running instance go; history stays.'))
        item.add_argument('user', choices=[f'visitor{n:02d}' for n in range(1, 6)],
                          help='which of the five permanent slots')
        item.add_argument('--approval', choices=['immediate', 'pr'],
                          help='override visitor_approval from config.yml for this one change')
        if cmd == 'enable':
            item.add_argument('--name', required=True, help="the guest's real name, for the record")
            item.add_argument('--section', choices=['black', 'gold', 'grey', 'red'], required=True,
                              help='which section they sit with')
            key_source = item.add_mutually_exclusive_group(required=True)
            key_source.add_argument('--key', type=Path, metavar='FILE',
                                    help='absolute path to a file holding their public key')
            key_source.add_argument('--key-text', metavar='TEXT', dest='key_text',
                                    help='the public key itself, pasted: "ssh-ed25519 AAAA... name"')
            key_source.add_argument('--generate', action='store_true',
                                    help='make a key pair here and print the private half to '
                                         'hand to them, for a guest who has none')
            item.add_argument('--expires', required=True, metavar='DATE',
                              help='ISO date; access ends at the start of that day')

    demo_parser = add('demo', 'the shared demo account, which is one key file', """\
Turn the shared demo account on or off.

It is one permanent account at index 26 that belongs to nobody. A cadet whose own key has
not merged yet uses it to do the exercise instead of sitting out, and it is what you demo
from on a projector. Nothing done on it counts toward anybody's attendance or record.

It is immediate. It used to open a pull request, because the account's existence was
"keys/demo.pub is on the approved branch" - which put a review in front of a decision no
reviewer would ever refuse, since the alternative is a cadet sitting out, and spent the only
ten minutes that mattered.

Who turned it on is still written down, and better. The decision goes to
/etc/c3t/demo-account.json with a name and a timestamp, into the audit log, and - for as
long as the account is on - into the XO's and the CIC's brief at every login. A merged
commit nobody re-reads is a worse record than a line in the list you read every evening.

The key is the platform's own, made once in /etc/c3t/demo-key and reused, so a cadet who
used it last month does not need a new file. Its private half is published as keys/demo-key
in c3t-roster, so a cadet fetches it themselves and you hand over nothing. Rotating it is the
same command with --key, and then the repository copy has to be replaced too.""",
                        """\
examples:
  sudo c3tctl demo status     is it on, who turned it on, when
  sudo c3tctl demo enable     on, now
  sudo c3tctl demo disable    off, now
""")
    demo_actions = demo_parser.add_subparsers(dest='demo_action', required=True, metavar='ACTION')
    demo_enable = demo_actions.add_parser('enable', help='turn it on now')
    demo_enable.add_argument('--key', type=Path, default=None, metavar='FILE',
                             help="a public key to use instead of the platform's own, which is "
                                  'made once in /etc/c3t/demo-key and reused after that')
    demo_status = demo_actions.add_parser('status', help='is it on, who turned it on, and when')
    demo_status.add_argument('--json', action='store_true', help='machine-readable, for the menu')
    demo_actions.add_parser('disable', help='turn it off now')

    briefing = add('brief', 'everything waiting on you, from every system', """\
One list, from Gitea, the platform and systemd together.

Running this range used to mean holding four interfaces at once: Gitea for pull requests,
`c3t` for the night, `c3tctl` for the platform, systemd for whether any of it ran. Nothing
joined them up, so the way you found out tonight's exercise was never staged was that it
was 1750 and nobody could start it.

The same list is printed in your login banner and in the `c3t` menu. There is one
computation behind all three, so they cannot tell you different things.

CLEARING ONE. A brief is computed from Gitea, the platform and systemd every five minutes,
so there is no row to delete - an item goes away when the thing it describes does. Merge the
pull request and it is gone.

For the ones you have read and are choosing not to act on yet, there are two answers:

  --clear   snooze it. Hidden for seven days, then it is back. This is the one to reach for,
            because the thing you were not going to do tonight is usually a thing you will
            have to do next week.
  --remove  remove it. It does not come back when the week is up.

Both are keyed to what the item says, not to some hidden row id, so either way it reappears
the moment it changes: a renamed pull request, a disk warning crossing the next threshold, or
a second section filing a plan are different items. That is deliberate and it is not an
escape hatch you can close - an item you removed at 25% disk is not the item at 15%, and the
second one is precisely the one you want in front of you.""", """\
examples:
  sudo c3tctl brief                     what is waiting, numbered
  sudo c3tctl brief --clear 3           acknowledge item 3 for a week
  sudo c3tctl brief --clear 3 5 6       acknowledge several at once
  sudo c3tctl brief --clear             acknowledge everything shown
  sudo c3tctl brief --clear 4 --days 1  until tomorrow only
  sudo c3tctl brief --remove 2          remove item 2 for good
  sudo c3tctl brief --remove            remove everything shown
  sudo c3tctl brief --restore           bring back everything cleared or removed
""")
    briefing.add_argument('--json', action='store_true', help='machine-readable, for the menu')
    briefing.add_argument('--refresh', action='store_true',
                          help='recompute rather than reading the cached copy')
    briefing.add_argument('--clear', nargs='*', type=int, metavar='N', default=None,
                          help='acknowledge item N, several numbers, or every item when given '
                               'no number, so it stops appearing until it changes')
    briefing.add_argument('--days', type=int, default=7, metavar='DAYS',
                          help='how long an acknowledgement lasts, default 7 days')
    briefing.add_argument('--remove', nargs='*', type=int, metavar='N', default=None,
                          help='remove item N for good rather than for a week. It still comes '
                               'back if what it says changes, which is what you want')
    briefing.add_argument('--restore', action='store_true',
                          help='bring back everything cleared or removed')
    briefing.add_argument('--test-alert', action='store_true',
                          help='send one test message to alert_webhook and say whether it was accepted')

    add('plans', 'open pull requests for plans written with `c3t plan`', """\
Turn every section training plan a Section Leader wrote at the shell into a pull request.

`c3t plan` asks them the questions and stores the answers, because a workspace cannot
reach Gitea and the API is the last component that should hold a credential for it. This
runs as root, where the credential already is, and opens or updates the pull request.
c3t-plans.timer does it every five minutes, so this is for when you do not want to wait.

It does not merge anything. The XO still reads and merges, exactly as before.""")

    boxes = add('targets', 'box requests Section Leaders have made', """\
What Section Leaders have asked the target catalogue to grow, and closing one out.

The catalogue is deliberately a short reviewed list, so a Section Leader will regularly
want something that is not on it. `c3t plan` lets them say so instead of writing a drill
that does not fit the box or giving up quietly, and every open request is printed in the
CIC's login banner until somebody answers it.

Answering it means either building the target - a Dockerfile under deploy/targets and an
entry in deploy/targets/catalogue.yml - or saying why not. Either way close the request,
because an unanswered one stays in the banner.""")
    boxes.add_argument('action', nargs='?', default='list',
                       choices=['list', 'building', 'done', 'declined'])
    boxes.add_argument('number', nargs='?', type=int, metavar='N', help='the request number')
    boxes.add_argument('--note', help='what you did, or why not; the asker sees it')

    watch = add('aiwatch', 'what the range asked for that looks like an AI assistant', """\
Print what cadet workspaces have looked up, or connected to, that names an AI platform.

The match happens in this host's forwarding path, so it sees a lookup whichever resolver
a cadet points their container at. "dns" means a name was asked for, "tls" means a
connection was actually made to it, and "dot" means encrypted DNS, which hides the
question but not the fact that one was asked.

This is evidence about a workspace, never a verdict about a person: a cadet with a phone
in their pocket is outside the range entirely. Read deploy/host/dnswatch.py before acting
on any of it - the limits are written down there.

The CIC gets the new records in their login banner; this is the whole file.""")
    watch.add_argument('--days', type=int, default=7, metavar='N',
                       help='how far back to look (default 7)')
    watch.add_argument('--uid', metavar='USER', help='one cadet only')

    args = p.parse_args()
    if os.geteuid() != 0:
        sys.exit('c3tctl: must run as root (sudo c3tctl ...)')
    if args.command == 'archive':
        archive_sweep(args.dry_run)
    elif args.command == 'range':
        range_view(args)
    elif args.command == 'deploy':
        deploy(args.date)
    elif args.command == 'sections':
        section_boards(args.date)
    elif args.command == 'key':
        answer_key(args)
    elif args.command == 'deck':
        if args.deck_action is None and args.date is None and args.ahead is None:
            raise ValueError('Name a date: c3tctl deck --date today, or a window: '
                             'c3tctl deck --ahead 7. '
                             '`c3tctl deck list` shows what is published.')
        try:
            deck(args)
        except ValueError as exc:
            # A day with no practice on it is not a fault when a timer asked, and it is when
            # a person did. The timer fires every day; only two of them are practice days.
            if args.quiet and 'No deck for' in str(exc):
                # Still rewrite the index. Most days have no lesson, this is the path every
                # one of them takes, and returning here is what let the published page keep
                # calling a deck from four days ago tonight's.
                deck_index()
                return
            raise
    elif args.command == 'teardown':
        for _, doc in manifest_files(DATA / 'exercises', args.date):
            print(request('/teardown', {'exercise': doc['id']}, runner=True))
            request('/internal/instances-destroyed', {'exercise_id': doc['id'], 'reason': 'admin teardown'})
    elif args.command == 'roster' and args.action == 'show':
        roster_show(args.json)
    elif args.command == 'roster':
        __import__('roster').sync()
    elif args.command == 'schedule':
        for answer in __import__('reschedule').sync():
            print(answer)
    elif args.command == 'reschedule':
        __import__('reschedule').main(args)
    elif args.command == 'lab':
        __import__('labs').main(args)
    elif args.command == 'reap':
        reap_and_report(args)
    elif args.command == 'doctor':
        doctor(args.network)
    elif args.command == 'backup':
        backup(args.offhost)
    elif args.command == 'restore':
        restore(args.verify, args.snapshot, args.gitea_into, args.compare)
    elif args.command == 'canary':
        run_canary(args.browser)
    elif args.command == 'upgrade':
        upgrade_range(args.source, args.dry_run, args.during_practice)
    elif args.command == 'monitor':
        monitor(args.json)
    elif args.command == 'prune':
        prune()
    elif args.command == 'brief':
        import attention
        if args.test_alert:
            print(attention.test_alert())
            return
        if args.restore:
            print(f'{attention.restore()} acknowledged item(s) restored.')
        wanted = args.clear if args.clear is not None else args.remove
        forever = args.clear is None and args.remove is not None
        fresh = args.refresh or args.json or wanted is not None
        payload = attention.refresh() if fresh else attention.stored()
        if args.restore and not fresh:
            attention.publish(payload)
        if args.clear is not None and args.remove is not None:
            raise ValueError('--clear snoozes and --remove removes; pick one')
        if wanted is not None:
            shown, _ = attention.visible(payload)
            unknown = [n for n in wanted if not 1 <= n <= len(shown)]
            if unknown:
                raise ValueError('no item numbered ' + ', '.join(str(n) for n in unknown)
                                 + f'; the brief has {len(shown)} item(s)')
            chosen = [shown[n - 1] for n in wanted] if wanted else shown
            added = attention.acknowledge(chosen, days=args.days, forever=forever,
                                          by=os.getenv('SUDO_USER', 'root'))
            if forever:
                print(f'Removed {added} item(s). They come back only if what they say changes.')
            else:
                print(f'Cleared {added} item(s) for {args.days} day(s). '
                      'They come back by themselves.')
            # The dashboard shows the same list and should not go on showing this for the
            # five minutes until the next recomputation.
            attention.publish(payload)
        if args.json:
            # The menu reads this, so it must see what a person reading the brief sees.
            # Emitting every item and leaving the filtering to the caller is how an
            # acknowledged item reappears in one of the three surfaces and not the others.
            shown, hidden = attention.visible(payload)
            print(json.dumps({**payload, 'items': shown, 'hidden': hidden}, default=str))
        else:
            print('\n'.join(attention.render(
                payload, colour=lambda text, style='accent': tint(text, style), numbered=True)))
    elif args.command == 'plans':
        publish_plans()
    elif args.command == 'targets':
        target_requests(args)
    elif args.command == 'aiwatch':
        __import__('dnswatch').report(args)
    elif args.command == 'approve':
        approve(args.repository, args.number, args.listing)
    elif args.command == 'visitor':
        visitor(args)
    elif args.command == 'demo':
        demo(args)
    elif args.command == 'offsite':
        offsite(args.into, args.push)
    elif args.command == 'retire':
        result = request('/internal/retire-exercise',
                         {'id': args.exercise, 'actor': os.getenv('SUDO_USER', 'root')})
        staged = DATA / 'exercises/exercises' / args.exercise
        if staged.is_dir() and not staged.is_symlink():
            run(['chmod', '-R', 'u+w', staged], check=False)
            shutil.rmtree(staged, ignore_errors=True)
            result['unstaged'] = str(staged)
        print(json.dumps(result, indent=2))
    elif args.command == 'export':
        print(json.dumps(request('/internal/export?semester=' + urllib.parse.quote(args.semester)), indent=2))
    elif args.command == 'report':
        query = urllib.parse.urlencode({'week': str(args.week).lower(),
                                        **({'date': args.date.isoformat()} if args.date else {})})
        payload = request('/internal/report?' + query)
        # The API already composes the AAR text; printing the envelope around it and leaving
        # the reader to find it was the bug. --json still hands over the whole payload.
        if args.json or not payload.get('text'):
            print(json.dumps(payload, indent=2))
        else:
            print()
            print(payload['text'].rstrip())
            behind = payload.get('behind') or []
            if behind:
                print()
                print('  ' + tint(f'{len(behind)} cadet(s) behind or missing a deliverable.', 'warn'))
            print()
    elif args.command == 'htb':
        print(request('/internal/async-load', json.loads(args.sheet.read_text())))
    elif args.command == 'thm' and args.action == 'exemptions':
        rows = request('/internal/thm-exemptions')['exemptions']
        if not rows:
            print('No section is exempt from TryHackMe.')
        for row in rows:
            print(f"  {row['section']:<6} {row['reason']}"
                  + (f"  (set by {row['set_by']})" if row.get('set_by') else ''))
    elif args.command == 'thm' and args.action == 'exempt':
        if args.clear:
            print(request('/internal/thm-exemptions', {'section': args.section, 'clear': True}))
        else:
            if not args.reason:
                raise ValueError('An exemption needs --reason. Somebody will read this in '
                                 'November and "why is black exempt?" should not be archaeology.')
            print(request('/internal/thm-exemptions',
                          {'section': args.section, 'reason': args.reason,
                           'set_by': os.environ.get('SUDO_USER')}))
    elif args.command == 'thm':
        rows = [{'uid': args.uid, 'percent': args.percent, 'path': args.path}] if args.action == 'set' else list(csv.DictReader(args.file.open()))
        for row in rows:
            row['percent'] = int(row['percent'])
            if not 0 <= row['percent'] <= 100 or row.get('path') not in ('CPTC','WEBEX','FORENSICS','NCL') or not row.get('uid'):
                raise ValueError('THM rows require uid, path, and percent 0..100')
        for row in rows:
            print(request('/internal/thm', row))
    settle(args.command)


# Commands that change something the brief reports on. After one of these the cached brief is
# stale, and the cached copy is the one the login banner and a plain `c3tctl brief` read - so
# without this, staging tonight's exercise and then looking at the brief still showed it as
# not staged, for up to the five minutes until the timer next ran. An item has to stop being
# listed the moment the thing it reports is dealt with, or the list stops being trusted.
DECKS = DATA / 'decks'
DECK_MANIFEST = DECKS / '.built.json'
# Served by c3t-edge from a read-only bind mount. On 443 only: port 80 is the one page with
# no login exchange on it and it stays one page.
DECK_URL = 'https://172.31.1.2/decks/'


def deck_slug(name):
    """`2026-09-16 C3T Practice - Linux CLI.pptx` -> `2026-09-16-linux-cli.pptx`.

    The built name is written for somebody's Downloads folder and has spaces in it. This is
    written for a URL a Section Leader reads out loud at 1700, so it has neither spaces nor
    percent-escapes in it.
    """
    stem = Path(name).stem
    date, _, topic = stem.partition(' ')
    topic = topic.split(' - ', 1)[-1] if ' - ' in topic else topic
    slug = re.sub(r'[^a-z0-9]+', '-', topic.lower()).strip('-')
    return f'{date}-{slug or "practice"}.pptx'


DECK_UPLOADS = Path('/srv/c3t/deck-uploads')
DECK_SUPERSEDED = Path('/srv/c3t/deck-superseded')


def deck_name_for(date):
    """The published filename for a date, derived the way build_deck derives it.

    Not a fourth copy of the rule. build.py names its output
    `<date> C3T Practice - <topic>.pptx` and build_deck runs that through deck_slug; this
    reproduces both steps from the same schedule so an uploaded deck lands on exactly the
    name a rebuild would produce. Any drift here leaves two decks for one night on the
    public index, each claiming to be that lesson.
    """
    sys.path.insert(0, str(SOURCE))
    try:
        import schedule
        topic = next((d['topic'] for d in schedule.DAYS if d['date'] == str(date)), None)
    except Exception:                                                  # noqa: BLE001
        topic = None
    if not topic:
        raise ValueError(f'No lesson is scheduled on {date}, so there is no deck to replace.')
    return deck_slug(f"{date} C3T Practice - {str(topic).replace('/', '-')}.pptx")


def deck_text(path):
    """Every word the slides show, flattened. Tables and notes included."""
    from pptx import Presentation
    words = []
    for slide in Presentation(str(path)).slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                words.append(shape.text_frame.text)
            if getattr(shape, 'has_table', False) and shape.has_table:
                for row in shape.table.rows:
                    words.extend(cell.text for cell in row.cells)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            words.append(slide.notes_slide.notes_text_frame.text)
    return ' '.join(words)


class LeakCheckUnavailable(RuntimeError):
    """The answer check could not be run. Never treat this as "nothing leaked"."""


def leaked_answers(date, text):
    """Accepted drill answers for this night that the uploaded slides print.

    This is the property /decks/ is unauthenticated because of. A generated deck cannot
    carry an answer - build.py never receives them and lessondata refuses a lesson whose
    answer appears on a sibling slide - so an uploaded deck is the first way one could
    reach a public URL. Root checks it, because root is the only party here that can.

    Short answers are skipped for the same reason the authoring check skips them: a two or
    three character answer is not given away by appearing somewhere, and matching them
    would refuse every deck.
    """
    # Prove the database answers before trusting an empty answer list.
    #
    # sql_rows returns [] for "no rows" and [] for "could not ask" - psql missing, the
    # container down, the query rejected. For every other caller that is a fine conflation;
    # for this one it is the difference between "this deck leaks nothing" and "I have no idea
    # what this deck leaks", on the single gate standing between an unauthenticated /decks/
    # page and a published answer key. An outage must not publish the deck.
    if not sql_rows('SELECT 1 AS reachable'):
        raise LeakCheckUnavailable(
            'the database did not answer, so the deck could not be checked for drill answers')
    haystack = ' '.join(str(text).lower().split())
    found = []
    for row in sql_rows("SELECT definition FROM tasks WHERE practice_id IN"
                        f" (SELECT id FROM practices WHERE date='{date}')"):
        definition = row.get('definition') or {}
        if isinstance(definition, str):
            try:
                definition = json.loads(definition)
            except ValueError:
                continue
        for answer in definition.get('answers') or []:
            needle = ' '.join(str(answer).lower().split())
            if len(needle) < 4:
                continue
            if re.search(r'(?<![a-z0-9])' + re.escape(needle) + r'(?![a-z0-9])', haystack):
                found.append(str(answer))
    return sorted(set(found))


def retire_deck(path):
    """Move a published deck out of the served directory, keeping a copy.

    The unlink this replaces was the one place a deck could be destroyed outright. Only the
    file at the exact target name was ever copied aside; any OTHER deck for the same date -
    which is what a renamed topic leaves behind - was deleted with nothing kept, while the
    upload page was telling the Section Leader "The platform keeps the deck it had, and the
    XO can put it back".
    """
    DECK_SUPERSEDED.mkdir(parents=True, exist_ok=True)
    keep = DECK_SUPERSEDED / f'{path.name}.{int(path.stat().st_mtime)}'
    shutil.copyfile(path, keep)
    os.chmod(keep, 0o640)
    path.unlink()
    # The preview is derived from the deck, so it goes with it. A retired deck whose PDF
    # stayed behind would leave the old slides readable from the directory they were
    # withdrawn from, which is the thing this function exists to prevent.
    path.with_suffix('.pdf').unlink(missing_ok=True)
    shutil.rmtree(path.parent / (path.stem + '.frames'), ignore_errors=True)
    return keep


def publish_uploads(dry_run=False):
    """Put staged Section Leader decks on the web, or say why not.

    Runs as root from c3t-deck-upload.path the moment the API stages one. The API has
    already checked that the bytes are a presentation; everything that needs the database,
    the schedule or write access to the served directory happens here.
    """
    DECK_UPLOADS.mkdir(parents=True, exist_ok=True)
    staged = sorted(DECK_UPLOADS.glob('*.pptx'))
    if not staged:
        print('No deck is waiting to be published.')
        return []
    published = []
    for source in staged:
        date = source.stem
        # The stem becomes a filename, a schedule lookup and - in leaked_answers below - an
        # SQL literal, because sql_rows takes no bound parameters. The API validates this at
        # upload time, but this directory is writable by the web-facing container and the
        # only thing that would otherwise stop a crafted name reaching that query is
        # deck_name_for happening to raise first. That is an ordering, not a check, and it
        # is the single gate standing between an unauthenticated /decks/ URL and a published
        # answer key. So it is checked here too, first.
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date, re.ASCII):
            print(f'{source.name}: ignored, not a date', file=sys.stderr)
            continue
        sidecar = source.with_suffix('.json')
        try:
            meta = json.loads(sidecar.read_text())
        except (OSError, ValueError):
            meta = {}
        who = meta.get('by', 'unknown')

        def refuse(why):
            print(f'{date}: refused ({who}): {why}', file=sys.stderr)
            rejected = DECK_SUPERSEDED / f'rejected-{date}-{int(dt.datetime.now().timestamp())}.pptx'
            DECK_SUPERSEDED.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(rejected))
            sidecar.unlink(missing_ok=True)
            atomic_write(DECK_UPLOADS / f'{date}.refused',
                         json.dumps({'why': why, 'by': who,
                                     'at': dt.datetime.now().astimezone().isoformat(timespec='seconds')},
                                    indent=2), mode=0o664)

        try:
            name = deck_name_for(date)
        except ValueError as exc:
            refuse(str(exc))
            continue
        try:
            text = deck_text(source)
        except Exception as exc:                                       # noqa: BLE001
            refuse(f'that .pptx could not be opened ({type(exc).__name__})')
            continue
        try:
            leaked = leaked_answers(date, text)
        except LeakCheckUnavailable as exc:
            # Left staged, not refused: the upload is fine as far as anybody knows, and the
            # next run publishes it. Refusing would discard a Section Leader's work over an
            # outage that had nothing to do with them.
            print(f'{date}: held back ({who}): {exc}. It stays queued; run '
                  '"sudo c3tctl deck publish-upload" when the platform is back.',
                  file=sys.stderr)
            continue
        if leaked:
            # The one refusal that is not about file formats. /decks/ has no login in front
            # of it, so a deck that prints an accepted answer hands every cadet a graded
            # drill before the block starts.
            refuse('it prints the accepted answer to a graded drill on a page with no login: '
                   + ', '.join(repr(a) for a in leaked[:3])
                   + (f' and {len(leaked) - 3} more' if len(leaked) > 3 else ''))
            continue
        if dry_run:
            print(f'{date}: would publish as {name} (uploaded by {who})')
            continue

        DECKS.mkdir(parents=True, exist_ok=True)
        DECK_SUPERSEDED.mkdir(parents=True, exist_ok=True)
        existing = DECKS / name
        if existing.is_file():
            # Outside the served tree. A deck withdrawn because it was wrong must not stay
            # downloadable from the directory it was withdrawn from.
            keep = DECK_SUPERSEDED / f'{name}.{int(existing.stat().st_mtime)}'
            shutil.copyfile(existing, keep)
            os.chmod(keep, 0o640)
        shutil.copyfile(source, existing.with_suffix('.new'))
        os.chmod(existing.with_suffix('.new'), 0o644)
        os.replace(existing.with_suffix('.new'), existing)
        deck_preview(existing)
        deck_frames(existing)
        for other in DECKS.glob(f'{date}-*.pptx'):
            if other.name != name:
                retire_deck(other)
        try:
            built = json.loads(DECK_MANIFEST.read_text())
        except (OSError, ValueError):
            built = {}
        built[date] = {'file': name, 'source': 'upload', 'by': who,
                       'at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
                       'sha256': meta.get('sha256', '')}
        atomic_write(DECK_MANIFEST, json.dumps(built, indent=2, sort_keys=True), mode=0o644)
        deck_index()
        source.unlink(missing_ok=True)
        sidecar.unlink(missing_ok=True)
        (DECK_UPLOADS / f'{date}.refused').unlink(missing_ok=True)
        published.append(name)
        print(f'{date}: published {name}, uploaded by {who}. '
              f'The deck it replaced is in {DECK_SUPERSEDED}.')
    return published


RENDER_IMAGE = 'c3t-render:local'
VIEWER = SOURCE / 'deploy/render/viewer.html'
# Its own file, not an inline block: /decks/ is served under script-src 'self', which
# permits a script from this origin and silently refuses an inline one. It was inline, and
# every slideshow stalled on "Loading" with nothing in the log to say why.
VIEWER_JS = SOURCE / 'deploy/render/viewer.js'
FRAMES = SOURCE / 'deploy/render/frames.py'


def deck_frames(deck):
    """Build the frames that let a browser play this deck the way PowerPoint does.

    A PDF shows every build already finished, which on these decks is most of the lesson
    given away. deploy/render/frames.py reads the deck's own click order and renders one
    frame per state, so the browser advances exactly as the projector does and a clip plays
    in place. Best effort, like the PDF: a deck with no frames still has both other routes.
    """
    target = DECKS / (deck.stem + '.frames')
    scratch = Path(tempfile.mkdtemp(prefix='c3t-frames-out-', dir='/tmp'))
    try:
        result = run([SOURCE / '.venv/bin/python', FRAMES, deck, '--out', scratch],
                     capture_output=True, check=False)
        if result.returncode or not (scratch / 'frames.json').is_file():
            detail = (result.stderr or result.stdout or '').strip().splitlines()
            print(f'{deck.name}: no slideshow rendered '
                  f'({detail[-1] if detail else "no output"}). The deck is still published.')
            return None
        staged = DECKS / (deck.stem + '.frames.new')
        shutil.rmtree(staged, ignore_errors=True)
        shutil.copytree(scratch, staged)
        for item in staged.rglob('*'):
            os.chmod(item, 0o644)
        os.chmod(staged, 0o755)
        # Replaced whole. A half-copied frame set is a slideshow that stops mid-lesson.
        shutil.rmtree(target, ignore_errors=True)
        os.replace(staged, target)
        for part in (VIEWER, VIEWER_JS):
            if part.is_file():
                atomic_write(DECKS / part.name, part.read_text(), mode=0o644)
        return target
    finally:
        shutil.rmtree(scratch, ignore_errors=True)




def deck_preview(deck):
    """Render a published deck to a PDF beside it, so a browser can show it.

    A cadet reviewing Tuesday should not need PowerPoint, and half of them are reading on a
    phone. The conversion runs in a throwaway container with no network: this host keeps no
    office suite, and a deck is the one artefact here built from text other people merged.

    Best effort on purpose. A deck that is published and has no preview is a deck you can
    still download, and that is a far better outcome than a build that fails at 1550 because
    LibreOffice did.
    """
    target = deck.with_suffix('.pdf')
    scratch = Path(tempfile.mkdtemp(prefix='c3t-render-', dir='/tmp'))
    try:
        if run(['docker', 'image', 'inspect', RENDER_IMAGE],
               capture_output=True, check=False).returncode:
            print(f'{RENDER_IMAGE} is missing; {deck.name} is downloadable but will not '
                  'preview. Build it with: docker build -t ' + RENDER_IMAGE
                  + ' --build-arg BASE_IMAGE=debian:12-slim /opt/c3t/deploy/render')
            return None
        os.chmod(scratch, 0o777)
        result = run(['docker', 'run', '--rm', '--network', 'none',
                      '--memory', '2g', '--cpus', '2',
                      '-v', f'{deck.parent}:/in:ro', '-v', f'{scratch}:/out',
                      RENDER_IMAGE, f'/in/{deck.name}'], capture_output=True, check=False)
        produced = scratch / (deck.stem + '.pdf')
        if result.returncode or not produced.is_file():
            detail = (result.stderr or result.stdout or '').strip().splitlines()
            print(f'{deck.name}: no preview rendered ({detail[-1] if detail else "no output"}). '
                  'The deck is published and downloadable.')
            return None
        shutil.copyfile(produced, target.with_suffix('.pdf.new'))
        os.chmod(target.with_suffix('.pdf.new'), 0o644)
        os.replace(target.with_suffix('.pdf.new'), target)
        return target
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def deck_index():
    """Rewrite /decks/index.html from whatever is actually published.

    Generated rather than nginx autoindex, because the useful listing names the topic and
    the day of the week, and an index of raw filenames sorted by byte order is not that.
    """
    # The topic comes from the schedule, not from the filename. Title-casing a slug turns
    # linux-cli into "Linux Cli", and an acronym rendered wrong on a page the whole team
    # reads is the kind of thing nobody reports and everybody notices.
    sys.path.insert(0, str(SOURCE))
    try:
        import schedule
        topics = {row['date']: row['topic'] for row in schedule.DAYS}
    except Exception:                                              # noqa: BLE001
        topics = {}
    # Split on the date, not on how many there are. By December the semester is thirty
    # decks and the one on the projector tonight is twenty-ninth down the page, so the
    # nights that have gone by fold into a closed section instead of pushing it off screen.
    # Archived, not removed: the files stay exactly where they were and every link still
    # resolves, which matters because these URLs get pasted into chats and survive.
    today = dt.date.today().isoformat()
    current, past = [], []
    for path in sorted(DECKS.glob('*.pptx'), reverse=True):
        stamp = dt.datetime.fromtimestamp(path.stat().st_mtime)
        date = path.stem[:10]
        try:
            day = dt.date.fromisoformat(date).strftime('%a %d %b %Y')
        except ValueError:
            day = date
        topic = topics.get(date) or path.stem[11:].replace('-', ' ').title()
        preview = path.with_suffix('.pdf')
        # Open tonight's by default and nothing else: the point of a dropdown is that
        # thirty nights fit on one screen.
        # The browser's own PDF viewer, not one of ours. /decks/ is served with
        # default-src 'none', so a script-driven slideshow would be blocked by the policy -
        # and the native viewer already pages, zooms and goes fullscreen, on a phone too.
        # #view=Fit opens a whole slide rather than the top of one.
        frames = DECKS / (path.stem + '.frames')
        links = []
        if (frames / 'frames.json').is_file():
            # The one that behaves like the deck: builds advance on a click and a clip
            # plays where it sits.
            links.append(f'<a class="go" href="viewer.html?deck={path.stem}">Watch the slideshow</a>')
        if preview.is_file():
            links.append(f'<a href="{preview.name}#view=Fit">PDF, all at once</a>')
        viewer = ''.join(links) or '<span class="pending">No preview yet - download it below.</span>'
        row = (f'      <li><details{" open" if date == today else ""}>\n'
               f'        <summary><b>{topic}</b><span>{day}</span></summary>\n'
               f'        <div class="actions">{viewer}'
               f'<a class="get" href="{path.name}" download>Download .pptx</a></div>\n'
               f'        <p class="meta">{path.stat().st_size // 1024} KB'
               + (f' &middot; PDF {preview.stat().st_size // 1024} KB' if preview.is_file() else '')
               + f' &middot; built {stamp:%d %b %H:%M}</p>\n'
               f'      </details></li>')
        (current if date >= today else past).append(row)
    body = '\n'.join(current) or '      <li><span>Nothing tonight or still ahead.</span></li>'
    archive = ''
    if past:
        nights = '1 earlier night' if len(past) == 1 else f'{len(past)} earlier nights'
        archive = ('\n  <details class="archive">\n'
                   f'    <summary>{nights}</summary>\n    <ul>\n'
                   + '\n'.join(past) + '\n    </ul>\n  </details>')
    DECKS.mkdir(parents=True, exist_ok=True)
    atomic_write(DECKS / 'index.html', DECK_PAGE % (body, archive), mode=0o644)


DECK_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>C3T practice decks</title>
<style>
  :root { color-scheme: light dark; }
  body { font: 16px/1.5 system-ui, sans-serif; margin: 0; padding: 2rem 1rem; }
  main { max-width: 42rem; margin: 0 auto; }
  h1 { font-size: 1.3rem; margin: 0 0 .25rem; }
  p.note { margin: 0 0 1.5rem; opacity: .7; font-size: .9rem; }
  ul { list-style: none; padding: 0; margin: 0; }
  li { border-top: 1px solid rgba(128,128,128,.35); }
  li summary { display: flex; flex-wrap: wrap; justify-content: space-between; gap: .5rem;
       padding: .75rem 0; cursor: pointer; }
  li summary::marker { color: rgba(128,128,128,.8); }
  li summary span { opacity: .65; font-size: .85rem; font-variant-numeric: tabular-nums; }
  .actions { display: flex; flex-wrap: wrap; gap: .5rem; padding: 0 0 .5rem 1.1rem; }
  .actions a { display: inline-block; padding: .4rem .8rem; border-radius: 6px;
       border: 1px solid rgba(128,128,128,.45); font-size: .9rem; }
  .actions a.go { background: rgba(128,128,128,.14); }
  .meta { margin: 0 0 .75rem 1.1rem; opacity: .6; font-size: .8rem;
       font-variant-numeric: tabular-nums; }
  .pending { align-self: center; opacity: .6; font-size: .85rem; }
  a { text-decoration: none; font-weight: 600; }
  a:hover { text-decoration: underline; }
  details.archive { margin-top: 1.75rem; }
  details.archive summary { cursor: pointer; font-size: .9rem; opacity: .7;
                            padding: .4rem 0; }
  details.archive ul { margin-top: .25rem; opacity: .8; }
</style></head>
<body><main>
  <h1>C3T practice decks</h1>
  <p class="note">Pick a night to open it. The slideshow plays in this browser exactly as
  it does on the projector - the slides build on a click and the clips play - or download
  the .pptx. The accepted answers for a graded drill are not in here: they stay on the
  range.</p>
  <ul>
%s
  </ul>%s
</main></body></html>
"""


def build_deck(day, force=False):
    """Build one practice deck from the XO-merged section plans and publish it.

    WHY THIS EXISTS. A Section Leader's plan merges into c3t-lessons and becomes a Drill
    Board at 1545, and the board is what the range grades. The deck is the other
    half - the thing on the projector at 1630 - and until now nothing carried a merged plan
    into it. Somebody had to notice the merge, copy the YAML out of the checkout into an
    authoring tree on their own laptop, run the build there and carry the file back. That is
    three chances to project last week's drills at this week's section.

    The build is the same build.py the authoring repository runs. C3T_PLAN_DIR points it at
    the approved checkout, so what is rendered is exactly what the XO merged and nothing a
    person retyped on the way.
    """
    date = day.isoformat()
    # Asked here rather than left to build.py, whose refusal is an argparse "invalid choice"
    # listing all twenty-six practice dates. The useful answer to "build Thursday's deck" is
    # that Thursday is not a practice day and when the next one is.
    sys.path.insert(0, str(SOURCE))
    try:
        import schedule
        rows = {row['date']: row for row in schedule.DAYS}
    except Exception:                                              # noqa: BLE001
        rows = {}
    if rows and date not in rows:
        upcoming = [d for d in sorted(rows) if d >= dt.date.today().isoformat()]
        raise ValueError(f'No deck for {date}: no practice is scheduled that day.'
                         + (f' The next one is {upcoming[0]}.' if upcoming else ''))
    if rows and not schedule.has_deck(rows[date]):
        # Worded to begin "No deck for", which is what the timer's --quiet looks for.
        row = rows[date]
        raise ValueError(f"No deck for {date}: {row['topic']} is a {row['kind']} night. "
                         + ('Its teaching is the lab guide, `c3t lab`, and it is staged with: '
                            f'sudo c3tctl deploy --date {date}' if row['kind'] == 'lab' else
                            'A session is run by its lead without one.'))

    checkout = DATA / 'lesson-source'
    sha = 'no-checkout'
    if (checkout / '.git').is_dir():
        sha = approved_checkout(checkout, read_config().get('lesson_branch', 'main'))
    plans = checkout / 'sections'

    try:
        built = json.loads(DECK_MANIFEST.read_text())
    except (OSError, ValueError):
        built = {}
    platform = (SOURCE / '.platform-commit').read_text().strip() if (SOURCE / '.platform-commit').is_file() else ''
    stamp = {'plans': sha, 'platform': platform}
    current = built.get(date)
    # An uploaded deck holds the slot until somebody says otherwise.
    #
    # Without this the 1550 and 1705 timers quietly rebuild over a Section Leader's upload -
    # and worse than overwrite it, the unlink loop below deletes it outright when the topic
    # slug differs, with no error and nothing kept. The first anybody would know is the
    # projector at 1715. --force still rebuilds, and keeps a copy of what it replaced.
    if current and current.get('source') == 'upload' \
            and (DECKS / str(current.get('file', ''))).is_file():
        held = DECKS / current['file']
        if not force:
            print(f"{date}: keeping the deck {current.get('by', 'a Section Leader')} uploaded. "
                  f'Rebuild from the merged plans with: sudo c3tctl deck --date {date} --force')
            return held, False
        DECK_SUPERSEDED.mkdir(parents=True, exist_ok=True)
        keep = DECK_SUPERSEDED / f"{held.name}.{int(held.stat().st_mtime)}"
        shutil.copyfile(held, keep)
        os.chmod(keep, 0o640)
        print(f'{date}: rebuilding over an uploaded deck; the upload is kept at {keep}')
    if not force and current and {k: current.get(k) for k in stamp} == stamp \
            and (DECKS / str(current.get('file', ''))).is_file():
        return DECKS / current['file'], False

    DECKS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='c3t-deck-') as scratch:
        environment = dict(os.environ, C3T_PLAN_DIR=str(plans) if plans.is_dir() else '')
        result = run([sys.executable, str(SOURCE / 'build.py'), date, '--out', scratch],
                     capture_output=True, env=environment, check=False)
        produced = sorted(Path(scratch).glob('*.pptx'))
        if result.returncode or not produced:
            detail = (result.stderr or result.stdout or '').strip().splitlines()
            raise ValueError(f'No deck for {date}: ' + (detail[-1] if detail else 'build produced nothing'))
        name = deck_slug(produced[0].name)
        # Replaced whole, never appended to: a half-written pptx that nginx is already
        # serving is a cadet downloading a corrupt file and not knowing it.
        destination = DECKS / name
        shutil.copyfile(produced[0], destination.with_suffix('.new'))
        os.chmod(destination.with_suffix('.new'), 0o644)
        os.replace(destination.with_suffix('.new'), destination)
        deck_preview(destination)
        deck_frames(destination)

    for other in DECKS.glob(f'{date}-*.pptx'):
        if other.name != name:          # the topic was renamed; do not leave both on the web
            retire_deck(other)
    built[date] = {**stamp, 'file': name, 'at': dt.datetime.now().astimezone().isoformat(timespec='seconds')}
    atomic_write(DECK_MANIFEST, json.dumps(built, indent=2, sort_keys=True), mode=0o644)
    deck_index()
    return DECKS / name, True


def publish_ahead(days, quiet=False, force=False):
    """Publish the deck for every lesson from today out to `days` days ahead.

    WHY THIS EXISTS. A deck was only ever built on the day it was taught: c3t-decks.timer
    ran `--date today` at 1550 and 1705, so the slides for next Monday did not exist until
    next Monday afternoon. Nobody could read ahead, a Section Leader could not see what the
    main lesson was going to cover before writing drills against it, and the first chance to
    notice that a lesson builds badly was ninety minutes before it was taught.

    Every deck here is the default build - whatever plans are merged at the time, and the
    lesson's own three drills per section where none are. That is the point: a deck a week
    out is a draft of a real thing rather than a promise, and it is rebuilt by the same
    timer every day until the night itself, so a plan merged on Thursday is on the slides
    by Thursday evening without anybody asking.

    Idempotent by construction. build_deck compares the merged-plans commit and the platform
    commit against what it built last time and returns early when neither moved, so the
    ordinary run of this does nothing at all and says so quietly.
    """
    sys.path.insert(0, str(SOURCE))
    try:
        import schedule
        # Deck nights only. A lab night in the window is not a deck that failed to build.
        scheduled = sorted(row['date'] for row in schedule.DAYS if schedule.has_deck(row))
    except Exception as exc:                                           # noqa: BLE001
        raise ValueError(f'No lesson schedule to read: {exc}') from exc
    today = dt.date.today()
    horizon = today + dt.timedelta(days=int(days))
    upcoming = [d for d in scheduled if today.isoformat() <= d <= horizon.isoformat()]
    if not upcoming:
        if not quiet:
            print(f'No lesson falls in the next {days} days.')
        return []

    built, skipped, failed = [], [], []
    for date in upcoming:
        try:
            # build_deck takes a date, not the ISO string the schedule stores.
            path, rebuilt = build_deck(dt.date.fromisoformat(date), force=force)
        except Exception as exc:                                       # noqa: BLE001
            # One lesson that will not build must not stop the other six. A deck a week out
            # failing is a thing to fix this week, not a reason to leave the rest unbuilt.
            failed.append((date, str(exc).splitlines()[-1] if str(exc) else type(exc).__name__))
            continue
        (built if rebuilt else skipped).append((date, path.name))
    for date, name in built:
        print(f'{date}: published {name}')
    for date, why in failed:
        print(f'{date}: not built - {why}', file=sys.stderr)
    if not quiet and not built and not failed:
        print(f'{len(skipped)} deck(s) in the next {days} days, all current.')
    if built or failed:
        deck_index()
    return [name for _, name in built]


def deck(args):
    """`c3tctl deck` - build tonight's slides from what the Section Leaders merged."""
    if args.deck_action == 'publish-upload':
        publish_uploads(args.dry_run)
        return

    if args.deck_action == 'list':
        try:
            built = json.loads(DECK_MANIFEST.read_text())
        except (OSError, ValueError):
            built = {}
        published = sorted(DECKS.glob('*.pptx'), reverse=True)
        if not published:
            print(f'Nothing published. Build one: sudo c3tctl deck --date today')
            return
        # Same rule as the web index and `c3t decks`: tonight and ahead by default, and
        # everything behind us one flag away. Nothing is moved or deleted - `--all` is a
        # view, so a deck from September is still served at the URL it has always had.
        today = dt.date.today().isoformat()
        shown = published if args.all else [p for p in published if p.stem[:10] >= today]
        hidden = len(published) - len(shown)
        print(f'\n  Published at {tint(DECK_URL, "accent")}\n')
        if not shown:
            print('  Nothing for today or any night still ahead.')
        width = max((len(p.name) for p in shown), default=1)
        for path in shown:
            record = built.get(path.stem[:10], {})
            when = (record.get('at') or '')[:16].replace('T', ' ')
            print(f'  {path.name.ljust(width)}  {path.stat().st_size // 1024:>5} KB'
                  + (f'   built {when}' if when else ''))
        if hidden:
            nights = 'night' if hidden == 1 else 'nights'
            print(f'\n  {hidden} earlier {nights} archived.  '
                  f'{tint("sudo c3tctl deck list --all", "accent")}')
        print()
        return

    if args.deck_action == 'unpublish':
        date = args.date.isoformat()
        removed = [p.name for p in DECKS.glob(f'{date}-*.pptx')]
        for path in DECKS.glob(f'{date}-*.pptx'):
            path.unlink()
        try:
            built = json.loads(DECK_MANIFEST.read_text())
            built.pop(date, None)
            atomic_write(DECK_MANIFEST, json.dumps(built, indent=2, sort_keys=True), mode=0o644)
        except (OSError, ValueError):
            pass
        deck_index()
        print(f'Removed {len(removed)} deck(s) for {date}.' if removed else f'Nothing published for {date}.')
        return

    if getattr(args, 'ahead', None) is not None:
        publish_ahead(args.ahead, quiet=args.quiet, force=args.force)
        return

    path, rebuilt = build_deck(args.date, force=args.force)
    if args.out:
        shutil.copyfile(path, Path(args.out))
        print(f'Wrote {args.out}')
    if not rebuilt:
        print(f'{path.name} is already current for {args.date}. --force rebuilds it anyway.')
    else:
        print(f'Built {path.name} from the merged plans for {args.date}.')
    print(f'On the web: {DECK_URL}{path.name}')


# Who may read an answer key. The same set the c3t-admin group carries, and the same set the
# sudoers rule lets run c3tctl at all - so this is defence in depth rather than the gate. It is
# checked again here because a sudoers file is edited by people who are thinking about sudo,
# not about who should see tonight's answers. One name for the set, so the two cannot drift.
KEY_ROLES = ADMIN_ROLES


def caller():
    """(who typed sudo, the roles the roster gives them, whether they are on it at all).

    The third value matters. A host administrator installing or running this platform is not a
    roster account - the roster is cadets and staff, not the unix account that owns the box -
    and telling those two apart is the difference between a check that refuses the wrong
    person and one that refuses nobody useful.
    """
    who = os.getenv('SUDO_USER') or os.getenv('USER') or 'root'
    try:
        rows = json.loads((DATA / 'roster-state.json').read_text())
    except (OSError, ValueError):
        return who, set(), False
    for row in rows:
        if row.get('uid') == who:
            return who, set(row.get('roles') or []), True
    return who, set(), False


def sql_rows(statement):
    """Read-only query against the platform database, as a list of dicts."""
    out = run(['docker', 'exec', 'c3t-c3t-db-1', 'psql', '-U', 'postgres', '-d', 'c3t',
               '-t', '-A', '-c', "SELECT coalesce(json_agg(row_to_json(q)),'[]') FROM ("
               + statement + ') q'], capture_output=True, check=False, timeout=20)
    try:
        return json.loads((out.stdout or '').strip() or '[]')
    except ValueError:
        return []


def archive_sweep(dry_run=False):
    """Fold nights that have gone by out of the places that cannot work it out themselves.

    Almost nothing here needs a sweep. `c3t exercises`, `c3t decks` and the menus all archive
    on a comparison against today, computed at the moment somebody looks, so they are right
    every day without anybody running anything.

    /decks/index.html is the exception, and the reason this exists. It is a static file behind
    a Content-Security-Policy of default-src 'none' - no script, deliberately, because these
    URLs get pasted around - so the page cannot ask what today is. The past/current split is
    baked in when the file is written, and it was only ever written when a deck was published.
    Between publishes it rots: on 20 SEP the index still listed the 16 SEP deck as current,
    four days after that lesson, because nothing had been published since.

    So: rewrite it, on a timer, and the fold is never more than a day out.
    """
    today = dt.date.today().isoformat()
    decks = sorted(DECKS.glob('*.pptx'))
    past = [p.name for p in decks if p.stem[:10] < today]
    if not dry_run:
        deck_index()
    verb = 'would archive' if dry_run else 'archived'
    print(f"decks: {len(decks) - len(past)} current, {len(past)} {verb}"
          + (f" ({', '.join(past[:3])}{'...' if len(past) > 3 else ''})" if past else ''))
    exercises = sql_rows("SELECT count(*) FILTER (WHERE date < current_date) AS past,"
                         ' count(*) AS total FROM practices')
    if exercises:
        row = exercises[0]
        print(f"exercises: {row['total'] - row['past']} current, {row['past']} behind us"
              ' (archived live, no sweep needed)')
    return {'decks_archived': len(past)}



def range_state(day):
    """Everything that decides whether a night can run, read in one pass.

    Split from the printing so a test can assert on the facts rather than on the layout,
    and so `--json` says exactly what the screen says.
    """
    date = day.isoformat()
    rows = sql_rows(
        "SELECT id,date::text AS date,lesson,kind,(definition IS NOT NULL) AS staged,"
        " coalesce(definition->>'origin','') AS origin,"
        " coalesce(definition->'target'->>'profile','') AS profile,"
        " coalesce(definition->>'section','') AS section,"
        " window_start::text AS window_start,window_end::text AS window_end"
        f" FROM practices WHERE date='{date}' ORDER BY id")
    plans = {r['section']: r for r in sql_rows(
        "SELECT section,state,pull_number FROM section_plans"
        f" WHERE practice_date='{date}'")}
    tasks = {r['practice_id']: r['n'] for r in sql_rows(
        "SELECT practice_id,count(*) AS n FROM tasks GROUP BY practice_id")}

    exercise = next((r for r in rows if r['origin'] != 'section-plan'), None)
    boards = []
    for section in ('black', 'gold', 'grey', 'red'):
        row = next((r for r in rows if r['origin'] == 'section-plan'
                    and (r['section'] == section or r['id'].endswith('-' + section))), None)
        plan = plans.get(section)
        boards.append({'section': section, 'row': row, 'plan': plan,
                       'tasks': tasks.get((row or {}).get('id'), 0),
                       # A merged plan is the Section Leader's own drills; without one the
                       # board is the lesson's three defaults, which is a board either way.
                       'source': 'section plan' if plan and plan['state'] == 'merged'
                                 else 'default drills' if row else None})
    if exercise:
        exercise['tasks'] = tasks.get(exercise['id'], 0)

    deck = None
    try:
        built = json.loads(DECK_MANIFEST.read_text())
        record = built.get(date)
        if record and (DECKS / record['file']).is_file():
            deck = {'file': record['file'], 'at': record.get('at', ''),
                    'url': DECK_URL + record['file']}
    except (OSError, ValueError):
        pass

    return {'date': date, 'exercise': exercise, 'boards': boards, 'deck': deck,
            'live': live_range()}


def live_range():
    """What is actually running right now, asked of Docker and libvirt rather than the database.

    The two disagree, and the disagreement is the interesting part. Instance rows are written
    when a cadet runs `c3t start` and cleared when something tears the box down; a reap that
    misses leaves a row claiming a box exists when nothing is running. Reading only the
    database would report a range that is up when it is not.
    """
    def names(*filters):
        out = run(['docker', 'ps', '--format', '{{.Names}}', *filters],
                  capture_output=True, check=False, timeout=15)
        return sorted(n for n in (out.stdout or '').split() if n)

    workspaces = names('--filter', 'label=c3t.kind=workspace')
    targets = names('--filter', 'label=c3t.kind=target')
    domains = []
    out = run(['virsh', 'list', '--name'], capture_output=True, check=False, timeout=15)
    domains = sorted(n for n in (out.stdout or '').split() if n.startswith('c3t'))
    rows = sql_rows("SELECT practice_id,uid,profile,expires_at::text AS expires_at,"
                    " (expires_at < now()) AS expired FROM instances"
                    " WHERE destroyed_at IS NULL ORDER BY practice_id,uid")
    return {'workspaces': workspaces, 'targets': targets, 'domains': domains,
            'instances': rows, 'expired': [r for r in rows if r['expired']]}


def range_view(args):
    """What is on the range for one night, and the commands that put the rest there.

    WHY THIS EXISTS. Answering "is tomorrow ready?" meant four commands and knowing which
    four: a psql query for whether the exercise is staged, another for the four Drill
    Boards, `c3tctl deck list` for the slides, and `docker ps` for whether anything is
    actually running - and then holding the answers side by side in your head. The state
    was all there; nothing put it on one screen, so in practice nobody checked and the
    first sign of a night that had not been staged was a room full of cadets.

    It reads and never writes. Everything it suggests is printed as a command to run, not
    offered as a prompt, because staging a night is a decision and this is a status screen.
    """
    day = args.date or dt.date.today()
    state = range_state(day)
    if getattr(args, 'json', False):
        print(json.dumps(state, indent=2, sort_keys=True, default=str))
        return

    today = dt.date.today()
    when = {0: 'today', 1: 'tomorrow', -1: 'yesterday'}.get((day - today).days)
    when = when or ('in ' + str((day - today).days) + ' days' if day > today
                    else str((today - day).days) + ' days ago')
    print('\n  ' + tint('RANGE', 'heading') + '  ' + day.strftime('%A %d %b %Y')
          + '   ' + tint(when, 'muted'))
    print('  ' + tint('\u2500' * 74, 'muted'))

    todo = []

    exercise = state['exercise']
    print('\n  ' + tint('PRACTICE EXERCISE', 'heading'))
    if not exercise:
        print('    ' + tint('nothing on the calendar for this date', 'muted'))
    elif not exercise['staged']:
        print(f"    {exercise['id']}")
        print('    ' + tint('on the calendar, not staged', 'warn')
              + tint(f"  \u00b7 {exercise['lesson']}", 'muted'))
        todo.append((f"sudo c3tctl deploy --date {stamp(day)}",
                     'stage the exercise and build the four Drill Boards'))
    else:
        window = ''
        if exercise.get('window_start'):
            # Local time. Postgres hands these back in UTC, and an operator reading
            # "20:20-22:20" for a block that starts at 1620 has been told the wrong thing
            # about the only number on this screen they might act on.
            window = '  \u00b7 ' + local_window(exercise['window_start'],
                                                exercise.get('window_end'))
        box = exercise.get('profile') or 'none'
        print(f"    {exercise['id']}")
        print('    ' + tint('staged', 'ok')
              + tint(f"  \u00b7 {exercise['lesson']}  \u00b7 {exercise['tasks']} tasks"
                     f"{window}  \u00b7 box: {box}", 'muted'))

    print('\n  ' + tint('DRILL BOARDS', 'heading') + tint('   the 1715 block', 'muted'))
    missing_boards = [b for b in state['boards'] if not b['row']]
    if not exercise and len(missing_boards) == 4:
        # Sunday. Four sections listed as "no board" on a night with no practice reads as
        # four failures, and a status screen that cries wolf on the quiet days is one
        # nobody reads on the loud ones.
        print('    ' + tint('no practice tonight', 'muted'))
        missing_boards = []
    for board in state['boards'] if exercise or missing_boards else []:
        row, plan = board['row'], board['plan']
        if not row:
            print(f"    {board['section']:<7}" + tint('no board', 'warn'))
            continue
        note = board['source'] or ''
        if plan and plan['state'] != 'merged':
            note += f"  \u00b7 plan #{plan['pull_number']} {plan['state']}"
        print(f"    {board['section']:<7}" + tint('staged', 'ok')
              + tint(f"  \u00b7 {board['tasks']} drills  \u00b7 box: "
                     f"{row.get('profile') or 'none'}  \u00b7 {note}", 'muted'))
    if missing_boards and exercise and exercise['staged']:
        todo.append((f"sudo c3tctl sections --date {stamp(day)}",
                     'build the missing Drill Boards'))

    print('\n  ' + tint('DECK', 'heading'))
    if state['deck']:
        print('    ' + tint('published', 'ok')
              + tint(f"  \u00b7 built {state['deck']['at'][:16].replace('T', ' ')}", 'muted'))
        print('    ' + tint(state['deck']['url'], 'accent'))
    elif exercise:
        print('    ' + tint('not published', 'warn'))
        todo.append((f"sudo c3tctl deck --date {stamp(day)}", 'build and publish the slides'))
    else:
        print('    ' + tint('no lesson, no deck', 'muted'))

    live = state['live']
    print('\n  ' + tint('UP RIGHT NOW', 'heading'))
    print('    workspaces  ' + (tint(str(len(live['workspaces'])) + ' running', 'ok')
                                if live['workspaces'] else tint('none', 'muted')))
    boxes = len(live['targets']) + len(live['domains'])
    print('    boxes       ' + (tint(f"{boxes} running", 'ok') if boxes else tint('none', 'muted')))
    if live['instances']:
        stale = live['expired']
        line = f"{len(live['instances'])} open"
        print('    instances   ' + tint(line, 'muted')
              + (tint(f"   {len(stale)} past their expiry and not reaped", 'warn') if stale else ''))
        for row in live['instances'][:4]:
            print('                ' + tint(f"{row['practice_id']}  {row['uid']}"
                                            f"  expires {row['expires_at'][:16]}", 'muted'))
        if len(live['instances']) > 4:
            print('                ' + tint(f"... and {len(live['instances']) - 4} more", 'muted'))
    else:
        print('    instances   ' + tint('none', 'muted'))

    if todo:
        print('\n  ' + tint('TO BRING IT UP', 'heading'))
        width = max(len(command) for command, _ in todo)
        for command, why in todo:
            print('    ' + tint(command.ljust(width), 'accent') + tint('   ' + why, 'muted'))
    elif exercise and exercise['staged']:
        print('\n  ' + tint('Nothing to do. The range is staged for this night.', 'ok'))
    print()


def local_window(start, end):
    """A stored UTC window, written in the range's own timezone."""
    # The configured timezone if it can be read, and the range's own otherwise. This is a
    # status screen formatting a clock; it has no business failing because /etc/c3t is
    # root-only, and the fallback is the value that file almost always holds anyway.
    try:
        name = read_config().get('timezone', 'America/New_York')
    except (OSError, ValueError):
        name = 'America/New_York'
    zone = __import__('zoneinfo').ZoneInfo(name)
    # app.common.parse_time, not datetime.fromisoformat. Postgres renders timestamptz with a
    # two-digit offset - "2026-09-21 20:20:00+00" - and 3.10's fromisoformat only takes
    # +HH:MM. Writing a fourth private parser here is how that bug came back the first time.
    sys.path.insert(0, str(SOURCE / 'deploy'))
    from app.common import parse_time
    def when(text):
        try:
            return parse_time(text).astimezone(zone).strftime('%H%M')
        except (TypeError, ValueError):
            return '?'
    return f"{when(start)}-{when(end)}"


def stamp(day):
    """A date written the way c3tctl takes it back, so a printed command can be pasted."""
    return f"{day.day:02d}{day.strftime('%b').upper()}{day.year}"


def key_file(exercise_id):
    """The prose grading key that ships beside a staged exercise, or None."""
    for root in (DATA / 'exercises/exercises', DATA / 'exercises'):
        candidate = root / str(exercise_id) / 'offline/README.md'
        if candidate.is_file():
            return candidate
    return None


def answer_key(args):
    """Everything that decides whether a hand-in is right tonight, in one place.

    WHY THIS EXISTS. The grading key ships beside the staged exercise as a file readable only
    by root, four directories down a path nobody remembers. Section drill answers are not in
    it at all - they live in the database, because a Section Leader wrote them into a plan.
    So the person marking at 1750 had two sources, one of which needed a path and the other of
    which needed SQL, and on a night when both Section Leaders are absent that person is the
    CIC and they are marking for two sections at once.

    Gated to the XO, the CIC and the coaches. Not Section Leaders: this prints every section's
    answers and the whole team PE, and a Section Leader is a cadet who is being graded on the
    same exercise. They sign off their own section's drills from the plan they wrote.
    """
    who, roles, on_roster = caller()
    # Refused for a roster account without the roles - a Section Leader who has somehow been
    # given c3tctl - and not for somebody who is not on the roster at all. That second person
    # is the machine's administrator: sudoers has already decided they may run this, and the
    # written key is a file they can read with cat either way. A check that says no to them
    # protects nothing and teaches the person who most needs this tool to stop reaching for it.
    if on_roster and not roles & KEY_ROLES:
        raise ValueError(
            f'{who} is not the XO, the CIC or a coach. An answer key covers every section and '
            'the whole team exercise,\nand a Section Leader is graded on that same exercise. '
            'Ask one of them to read it out, or to mark alongside you.')

    day = args.date or dt.date.today()
    practices = sql_rows(
        "SELECT id, lesson, definition->>'origin' AS origin, definition->>'source' AS source,"
        " definition->>'section' AS section, window_start, window_end"
        f" FROM practices WHERE date='{day}' ORDER BY id")
    if not practices:
        raise ValueError(f'No practice on {day}. `c3tctl deck list` shows the nights that exist.')

    lesson = next((row['lesson'] for row in practices if row.get('origin') != 'section-plan'), '')
    print()
    print('  ' + tint('ANSWER KEY', 'heading') + '   '
          + tint(f'{day}  {lesson}', 'accent'))
    print('  ' + tint('Do not project this, and do not leave it open on a screen a cadet can see.',
                      'warn'))
    print('  ' + tint(f'Read by {who}.', 'muted'))
    print('  ' + tint('-' * 74, 'muted'))

    for row in practices:
        tasks = sql_rows(
            "SELECT task_id, tier, points, verify, text, definition"
            f" FROM tasks WHERE practice_id='{row['id']}' ORDER BY task_id")
        if not tasks:
            continue
        graded = sum(1 for task in tasks if task['verify'] != 'manual')
        if row.get('origin') == 'section-plan':
            whose = (row.get('section') or '').capitalize() + ' section'
            origin = 'the lesson defaults' if row.get('source') == 'lesson-default' else 'a filed plan'
            heading = f'{whose} - {origin}'
        else:
            heading = f"Team exercise - {row['id']}"
        print()
        print('  ' + tint(heading.upper(), 'heading')
              + tint(f"   {len(tasks)} tasks, {sum(t['points'] for t in tasks)} points, "
                     f"{graded} graded by the platform", 'muted'))
        for task in tasks:
            definition = task.get('definition') or {}
            print(f"   {task['task_id']:>2}. " + task['text'])
            note = tint(f"[{task['tier']}, {task['points']}]", 'muted')
            if task['verify'] == 'answer':
                accepted = ', '.join(str(a) for a in (definition.get('answers') or []))
                exact = ' (exact match)' if definition.get('answer_exact') else ''
                print(f"       {note} " + tint('accepts: ' + accepted + exact, 'ok'))
            elif task['verify'] == 'flag':
                print(f"       {note} " + tint('flag planted at '
                      + str(definition.get('flag_location', '?')), 'ok'))
                print('       ' + tint('every cadet gets a different flag; the platform checks it',
                                       'muted'))
            elif task['verify'] in ('script', 'artifact'):
                # Said out loud, because the first version of this printer had no branch for a
                # checked task and fell through to "you sign this one off" - which is the one
                # sentence that must never appear against a task the platform already marks.
                what = ('a checker reads what they left in their home directory'
                        if task['verify'] == 'script' else 'a checker reads what they upload')
                print(f"       {note} " + tint('the platform marks this one - ' + what, 'ok'))
                if definition.get('check'):
                    print('       ' + tint('checker: ' + str(definition['check']), 'muted'))
                print('       ' + tint('c3t review still overrides it, with a written reason',
                                       'muted'))
            else:
                print(f"       {note} " + tint('you sign this one off', 'warn'))

    for row in practices:
        if row.get('origin') == 'section-plan':
            continue
        path = key_file(row['id'])
        print()
        if path is None:
            print('  ' + tint(f"No prose key is staged for {row['id']}.", 'warn'))
            continue
        print('  ' + tint('THE WRITTEN KEY', 'heading')
              + tint(f'   {path}', 'muted'))
        print('  ' + tint('-' * 74, 'muted'))
        for line in path.read_text().splitlines():
            print('  ' + line)
    print()


CHANGES_THE_BRIEF = frozenset({
    'deploy', 'teardown', 'sections', 'roster', 'schedule', 'reschedule', 'lab', 'reap', 'approve',
    'visitor', 'demo', 'retire', 'htb', 'thm', 'backup', 'plans', 'targets', 'deck',
    'canary', 'upgrade',
})


def settle(command):
    """Recompute the cached brief after a command that changed what it reports.

    Never allowed to fail the command it follows: the work is already done and committed by
    the time this runs, and a brief that could not be rewritten is a stale list, not a failed
    deployment.
    """
    if command not in CHANGES_THE_BRIEF:
        return
    try:
        __import__('attention').refresh()
    except Exception:                                              # noqa: BLE001
        pass


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f'c3tctl: {exc}', file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print('\nc3tctl: interrupted; nothing further was changed.', file=sys.stderr)
        sys.exit(130)
