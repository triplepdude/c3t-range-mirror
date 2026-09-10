#!/usr/bin/env python3
"""Host-only administration. All platform writes require the root-owned host token."""
import argparse
import csv
import datetime as dt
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
import urllib.parse
import urllib.request
import ssl

from common import CONFIG_DIR, DATA, SOURCE, atomic_write, compose, read_config, request, run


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


def gitea_api(path, data=None, method=None):
    token = (CONFIG_DIR / 'gitea-token').read_text().strip()
    req = urllib.request.Request('https://172.31.1.2/git/api/v1' + path,
            headers={'Authorization': 'token ' + token, 'Content-Type': 'application/json'},
            data=None if data is None else json.dumps(data).encode(), method=method)
    context = ssl.create_default_context(cafile=str(CONFIG_DIR / 'tls/server.crt'))
    with urllib.request.urlopen(req, context=context, timeout=30) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def ci_passed(repository, sha):
    statuses = gitea_api(f'/repos/c3t/{repository}/commits/{sha}/statuses')
    latest = next((s for s in statuses if s['context'] == 'c3t/exercise'), None)
    if not latest or latest['status'] != 'success' or latest.get('creator', {}).get('login') != 'c3t-platform':
        raise ValueError(f'{sha}: Gitea c3t/exercise CI has not passed for this exact commit')
    return latest


MONTHS = {name: number for number, name in enumerate(
    ('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'), 1)}
DAY_MONTH_YEAR = re.compile(r'(\d{1,2})([a-z]{3})(\d{2}|\d{4})?')


def date_arg(value):
    """Accept ISO dates and the way the team actually writes them.

    today, tomorrow and yesterday; 2026-09-11; and 11SEP2026, 11sep26 or 11SEP, in any
    case and with spaces, hyphens, slashes, commas and dots ignored. A missing year means
    the current one. ISO is tried first, so nothing that used to parse stops parsing.
    """
    text = value.strip()
    relative = {'today': 0, 'tomorrow': 1, 'yesterday': -1}.get(text.lower())
    if relative is not None:
        return dt.date.today() + dt.timedelta(days=relative)
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        pass
    match = DAY_MONTH_YEAR.fullmatch(re.sub(r'[\s\-/,.]', '', text.lower()))
    if match and match.group(2) in MONTHS:
        day, month, year = match.groups()
        year = dt.date.today().year if year is None else int(year)
        try:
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


SECTION_OPENS, SECTION_CLOSES = dt.time(17, 15), dt.time(17, 50)


def board_definition(day, section, plan, sha):
    """One merged section plan as an exercise definition. Data only, by construction.

    Every task is verify: manual and the target profile is none, so there is no checker
    path, no image and no flag - nothing a Section Leader wrote can become an argument to
    bash, docker or virsh even if the board were staged, and it never is.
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
        'target': {'profile': 'none'},
        'tasks': [{'id': index, 'text': drill, 'tier': 'all', 'verify': 'manual', 'points': 10}
                  for index, drill in enumerate(plan['drills'], 1)],
        'origin': 'section-plan',
        'section': section,
        'source_commit': sha,
    }


def section_boards(day):
    """Compile the merged section plans for one date into Drill Boards.

    A board is a practices row and three tasks in the database and nothing else. It is
    deliberately never written under /srv/c3t/exercises, so runner.manifest() cannot
    resolve it and c3t start refuses - the drills are signed off by the Section Leader
    who is standing in the room, which is what the 1715 block already is.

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
    made = []
    for (date, section), plan in sorted(plans.items()):
        if date != str(day):
            continue
        if not plan['range']:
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
        print(f'  ++ {definition["id"]}  {len(definition["tasks"])} drills  {definition["lead"]}')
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
    checkout = DATA / 'exercise-source'
    sha = approved_checkout(checkout, read_config()['exercise_branch'])
    definitions = manifest_files(checkout, day)
    if not definitions:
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


def backup(offhost=False):
    cfg = read_config()
    base = Path('/var/lib/c3t/backups')
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder = base / (stamp + '.partial')
    folder.mkdir(mode=0o700)
    with (folder / 'c3t.dump').open('wb') as stream:
        compose('exec', '-T', 'c3t-db', 'pg_dump', '-U', 'postgres', '-Fc', 'c3t', stdout=stream)
    # SQLite uses its online backup API; copying a live Gitea sqlite file is not a backup.
    compose('exec', '-T', '--user', 'git', 'c3t-gitea', 'gitea', 'dump',
            '--config', '/data/gitea/conf/app.ini', '--file', '/data/c3t-backup.zip', '--tempdir', '/tmp')
    shutil.copy2(DATA / 'gitea/c3t-backup.zip', folder / 'gitea.zip')
    (DATA / 'gitea/c3t-backup.zip').unlink()
    for name in ('artifacts', 'exercises', 'roster'):
        run(['rsync', '-a', '--safe-links', str(DATA / name) + '/', str(folder / name) + '/'])
    # Flag derivation and signing secrets are backed up separately, root-readable only.
    run(['tar', '-czf', folder / 'secrets.tar.gz', '-C', '/etc', 'c3t'])
    for name in ('identity-ledger.json', 'managed-users.json', 'roster-state.json', 'last-deploy.json'):
        if (DATA / name).exists():
            shutil.copy2(DATA / name, folder / name)
    checksum = {p.name: file_hash(p) for p in folder.iterdir() if p.is_file()}
    atomic_write(folder / 'SHA256.json', json.dumps(checksum, indent=2))
    complete = base / stamp
    folder.rename(complete)
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=cfg['backup_retention_days'])
    for old in base.iterdir():
        try:
            created = dt.datetime.strptime(old.name, '%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc)
        except ValueError:
            continue
        if created < cutoff and old.is_dir() and not old.is_symlink() and old.resolve().parent == base.resolve():
            shutil.rmtree(old)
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


def monitor():
    disk = shutil.disk_usage(DATA)
    free = round(100 * disk.free / disk.total, 1)
    health = request('/health', runner=True)
    payload = {'disk_free_percent': free, 'running_instances': health.get('instances'), 'runner': health, 'checked_at': dt.datetime.now(dt.timezone.utc).isoformat()}
    request('/internal/health-state', {'name': 'range', 'data': payload})
    if free < 20:
        run(['logger', '-p', 'daemon.err', '-t', 'c3t', f'Disk {free}% free: contact {read_config()["owner"]}'])
        raise ValueError(f'Only {free}% disk free; contact {read_config()["owner"]}')
    print(json.dumps(payload, indent=2))


def doctor(network=False):
    failures = []
    def quota_check():
        import re
        # check=False: `quotaon -p` reports all three quota types and exits non-zero if any
        # one of them is off, so on any filesystem without ext4 project quotas - which
        # bootstrap never enables and the design never asks for - it exits 2 while user and
        # group quotas are both on. The line below is the actual verdict.
        output = run(['quotaon', '-p', read_config()['quota_mount']],
                     capture_output=True, check=False).stdout
        if not re.search(r'user quota on .+ is on', output):
            raise ValueError('User quotas are not enabled')
    checks = [('compose', lambda: compose('ps', '--all')),
              ('runner', lambda: print(request('/health', runner=True))),
              ('API', lambda: print(request('/health'))),
              ('disk', monitor),
              ('sshd', lambda: run(['sshd', '-t'])),
              ('quota', quota_check),
              ('firewall', lambda: run(['iptables', '-C', 'DOCKER-USER', '-j', 'C3T-FORWARD'])),
              ('workspace image', lambda: run(['docker', 'image', 'inspect', 'c3t-workspace:local'], capture_output=True))]
    if network:
        checks.append(('live isolation', lambda: run([SOURCE / '.venv/bin/python', SOURCE / 'deploy/host/probe_network.py'])))
    for name, action in checks:
        try:
            action()
            print(f'PASS {name}')
        except Exception as exc:
            failures.append(name)
            print(f'FAIL {name}: {exc}', file=sys.stderr)
    if not network:
        print('Live isolation was NOT tested. Run c3tctl doctor --network before accepting the host.')
    if failures:
        raise ValueError('Failed checks: ' + ', '.join(failures))


def visitor(args):
    import yaml
    path = DATA / 'roster/roster.yml'
    if args.visitor_action == 'list':
        rows = json.loads((DATA / 'roster-state.json').read_text())
        print(json.dumps([r for r in rows if r['uid'].startswith('visitor')], indent=2))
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
        from roster import key_text
        key_text(args.key)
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
    run(['git', '-C', path.parent, 'checkout', '-b', branch])
    if args.visitor_action == 'enable':
        shutil.copyfile(args.key, path.parent / 'keys' / (args.user + '.pub'))
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    run(['git', '-C', path.parent, 'add', 'roster.yml', 'keys'])
    run(['git', '-C', path.parent, '-c', 'user.name=C3T Platform', '-c', 'user.email=c3t-platform@localhost',
         'commit', '-m', f'{args.visitor_action} {args.user}; requested by {os.getenv("SUDO_USER", "root")}'])
    run(['git', '-C', path.parent, 'push', '-u', 'origin', branch])
    pr = gitea_api('/repos/c3t/c3t-roster/pulls', {'head': branch, 'base': read_config()['roster_branch'],
          'title': f'{args.visitor_action} {args.user}', 'body': 'Visitor access change requested by ' + os.getenv('SUDO_USER', 'root') + '. Requires XO review and CI.'})
    run(['git', '-C', path.parent, 'checkout', read_config()['roster_branch']])
    print('Visitor access is unchanged until review and merge: ' + pr['html_url'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    for cmd in ('deploy', 'teardown'):
        item = sub.add_parser(cmd)
        item.add_argument('--date', type=date_arg, required=True)
    # Run by c3t-sections.timer at 1545, and by hand when a plan merges after that.
    sub.add_parser('sections').add_argument('--date', type=date_arg, required=True)
    sub.add_parser('roster').add_argument('action', choices=['sync'])
    sub.add_parser('schedule').add_argument('action', choices=['sync'])
    sub.add_parser('reap').add_argument('--wipe-demo', action='store_true')
    sub.add_parser('monitor')
    sub.add_parser('doctor').add_argument('--network', action='store_true')
    sub.add_parser('backup').add_argument('--offhost', action='store_true')
    sub.add_parser('export').add_argument('--semester', required=True)
    report = sub.add_parser('report')
    report.add_argument('--week', action='store_true')
    report.add_argument('--date')
    htb = sub.add_parser('htb')
    htb.add_argument('action', choices=['load'])
    htb.add_argument('sheet', type=Path)
    thm = sub.add_parser('thm').add_subparsers(dest='action', required=True)
    setter = thm.add_parser('set')
    setter.add_argument('uid')
    setter.add_argument('percent', type=int)
    setter.add_argument('--path', required=True)
    importer = thm.add_parser('import')
    importer.add_argument('file', type=Path)
    v = sub.add_parser('visitor').add_subparsers(dest='visitor_action', required=True)
    v.add_parser('list')
    for cmd in ('enable', 'disable'):
        item = v.add_parser(cmd)
        item.add_argument('user', choices=[f'visitor{n:02d}' for n in range(1, 6)])
        item.add_argument('--approval', choices=['immediate', 'pr'])
        if cmd == 'enable':
            item.add_argument('--name', required=True)
            item.add_argument('--section', choices=['black','gold','grey','red'], required=True)
            item.add_argument('--key', type=Path, required=True)
            item.add_argument('--expires', required=True)
    args = p.parse_args()
    if os.geteuid() != 0:
        p.error('c3tctl must run as root (sudo c3tctl ...)')
    if args.command == 'deploy':
        deploy(args.date)
    elif args.command == 'sections':
        section_boards(args.date)
    elif args.command == 'teardown':
        for _, doc in manifest_files(DATA / 'exercises', args.date):
            print(request('/teardown', {'exercise': doc['id']}, runner=True))
            request('/internal/instances-destroyed', {'exercise_id': doc['id'], 'reason': 'admin teardown'})
    elif args.command == 'roster':
        __import__('roster').sync()
    elif args.command == 'schedule':
        seedfile = SOURCE / 'out/range/platform-seed.json'
        run([SOURCE / '.venv/bin/python', SOURCE / 'export_lessons.py', '--out', SOURCE / 'out/range'])
        seed = json.loads(seedfile.read_text())
        print(request('/internal/practices', {'practices': seed['practices']}))
        print(request('/internal/async-load', {k: seed[k] for k in ('windows', 'assignments', 'targets')}))
    elif args.command == 'reap':
        print(request('/reap', {'wipe_demo': args.wipe_demo}, runner=True))
        if args.wipe_demo:
            request('/internal/instances-destroyed', {'uid': 'demo', 'reason': 'nightly demo reset'})
        __import__('roster').sync()
    elif args.command == 'doctor':
        doctor(args.network)
    elif args.command == 'backup':
        backup(args.offhost)
    elif args.command == 'monitor':
        monitor()
    elif args.command == 'visitor':
        visitor(args)
    elif args.command == 'export':
        print(json.dumps(request('/internal/export?semester=' + urllib.parse.quote(args.semester)), indent=2))
    elif args.command == 'report':
        query = urllib.parse.urlencode({'week': str(args.week).lower(), **({'date': args.date} if args.date else {})})
        print(json.dumps(request('/internal/report?' + query), indent=2))
    elif args.command == 'htb':
        print(request('/internal/async-load', json.loads(args.sheet.read_text())))
    elif args.command == 'thm':
        rows = [{'uid': args.uid, 'percent': args.percent, 'path': args.path}] if args.action == 'set' else list(csv.DictReader(args.file.open()))
        for row in rows:
            row['percent'] = int(row['percent'])
            if not 0 <= row['percent'] <= 100 or row.get('path') not in ('CPTC','WEBEX','FORENSICS','NCL') or not row.get('uid'):
                raise ValueError('THM rows require uid, path, and percent 0..100')
        for row in rows:
            print(request('/internal/thm', row))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        print(f'c3tctl: {exc}', file=sys.stderr)
        sys.exit(1)
