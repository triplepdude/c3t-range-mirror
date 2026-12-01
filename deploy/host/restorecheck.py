#!/usr/bin/env python3
"""Prove that a snapshot restores, without going near anything that is in use.

A backup nobody has restored is a belief. For this range it stayed one for a whole semester,
and when the restore was finally rehearsed the written procedure turned out to name a Gitea
command that does something else entirely. Nothing but doing it would have found that.

So this does it, every time a snapshot is taken. Both halves of the platform's state are
restored the way a person would restore them after losing the host, each into a container
that exists only for the rehearsal:

  the database   the same PostgreSQL image, initialised by the same db-init.sh, then the same
                 `pg_restore --clean` the restore document tells a person to type. Every
                 table is counted afterwards and compared with the counts written down when
                 the snapshot was taken.

  Gitea          the dump is laid out as a data directory, the database is rebuilt from the
                 SQL in the dump rather than trusted from the copy of the live file beside
                 it, Gitea's own binary is asked to read it, and git checks every
                 repository object by object.

Neither container has a network, and neither is given a volume that production uses. The
live services are asked two questions - which images they run - and are otherwise not
touched. That is the property that makes this safe to run on a practice night, and it is
structural: there is no argument to this module that names a live database.
"""
import datetime as dt
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time
import zipfile

from common import CONFIG_DIR, DATA, SOURCE, atomic_write, compose, run

PROOF = DATA / 'restore-proof.json'
# Root-only, and on the disk the snapshots are on. Not /tmp: for a few seconds this holds a
# readable copy of every repository and of the Gitea user table.
SCRATCH = Path('/var/lib/c3t')
# The account the Gitea image ships with. The scratch tree is handed to it, so the binary
# runs as the user its own configuration expects without an entrypoint having to make one.
GITEA_IMAGE_UID = 1000
# The account production Gitea runs as: USER_UID in compose.yml, and deliberately not 1000.
GITEA_UID = 10002
# What /etc/c3t has to give back for the range to be the same range and not a new one.
SECRETS = ('c3t/secret', 'c3t/config.yml', 'c3t/compose.env', 'c3t/postgres-password')
COUNT_ROWS = (
    "SELECT table_name, (xpath('/row/c/text()', query_to_xml(format("
    "'select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]"
    "::text::bigint FROM information_schema.tables "
    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY 1")


def parse_counts(text):
    """`name|count` lines, as psql -At prints them, to a dict."""
    counts = {}
    for line in text.splitlines():
        name, _, number = line.strip().partition('|')
        if name and number.strip().lstrip('-').isdigit():
            counts[name] = int(number)
    return counts


def live_counts():
    """Rows per table in the running database. Read-only, and the only query made of it."""
    result = compose('exec', '-T', 'c3t-db', 'psql', '-U', 'postgres', '-d', 'c3t',
                     '-At', '-F', '|', '-c', COUNT_ROWS, capture_output=True)
    return parse_counts(result.stdout)


def recorded_counts(before, after):
    """What to write beside a dump: the counts, and which of them moved while it ran.

    The dump is one consistent picture and these are two separate looks either side of it.
    When both looks agree on a table, the dump holds exactly that many rows and a restore
    can be held to the number. When they differ somebody was working, the dump holds
    something in between, and saying so is more honest than recording a number that a
    correct restore might not match.
    """
    moved = {name: [before.get(name), after.get(name)]
             for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)}
    return {'tables': {name: count for name, count in sorted(after.items()) if name not in moved},
            'moved': moved}


def compare_counts(restored, expected):
    """Every way the restored database disagrees with what was written down."""
    wrong = []
    for name, count in sorted((expected.get('tables') or {}).items()):
        if name not in restored:
            wrong.append(f'{name} did not come back at all')
        elif restored[name] != count:
            wrong.append(f'{name} came back with {restored[name]} row(s), not {count}')
    for name, (low, high) in sorted((expected.get('moved') or {}).items()):
        if name not in restored:
            wrong.append(f'{name} did not come back at all')
            continue
        bounds = sorted(value for value in (low, high) if value is not None)
        if bounds and not bounds[0] <= restored[name] <= bounds[-1]:
            wrong.append(f'{name} came back with {restored[name]} row(s), outside '
                         f'{bounds[0]}-{bounds[-1]}')
    return wrong


def pinned_image(key):
    """The image a rebuild of this range would run, from the same file compose reads.

    The pin rather than whatever is running: the question is whether the snapshot restores
    onto the platform as it would be rebuilt, and that is the image named here.
    """
    try:
        for line in (CONFIG_DIR / 'compose.env').read_text().splitlines():
            name, _, value = line.partition('=')
            if name.strip() == key and value.strip():
                return value.strip()
    except OSError as error:
        raise ValueError(f'cannot read compose.env for {key}: {error}') from None
    raise ValueError(f'{key} is not pinned in compose.env; run bootstrap to lock images')


def remove_container(name):
    run(['docker', 'rm', '-f', name], capture_output=True, check=False)


def last_line(result):
    said = ((result.stderr or '') + '\n' + (result.stdout or '')).strip().splitlines()
    return said[-1].strip() if said else f'exit status {result.returncode}'


def postgres(dump, scratch, expected=None, wait=90):
    """Rehearse the database restore. Returns what came back; raises ValueError if it did not."""
    name = f'c3t-restore-check-db-{os.getpid()}'
    secrets_dir = scratch / 'pg-secrets'
    secrets_dir.mkdir(mode=0o755)
    for role in ('api', 'web'):
        # Throwaway passwords. The rehearsal has to create the same two roles the real
        # init does, and it must not need the real credentials to do it.
        path = secrets_dir / role
        path.write_text(secrets.token_urlsafe(24))
        path.chmod(0o644)
    remove_container(name)
    try:
        run(['docker', 'run', '-d', '--rm', '--name', name, '--network', 'none',
             '--memory', '1g', '--cpus', '1', '--tmpfs', '/var/lib/postgresql/data:rw,size=2g',
             '-e', 'POSTGRES_DB=c3t', '-e', 'POSTGRES_USER=postgres',
             '-e', 'POSTGRES_PASSWORD=' + secrets.token_urlsafe(24),
             '-v', f'{secrets_dir}/api:/run/secrets/api-db-password:ro',
             '-v', f'{secrets_dir}/web:/run/secrets/web-db-password:ro',
             '-v', f'{SOURCE}/deploy/db-init.sh:/docker-entrypoint-initdb.d/10-init.sh:ro',
             '-v', f'{SOURCE}/deploy/schema.sql:/opt/c3t/schema.sql:ro',
             pinned_image('POSTGRES_IMAGE')], capture_output=True, timeout=120)
        deadline = time.monotonic() + wait
        # Over TCP on purpose. The image runs the init scripts against a server that only
        # listens on its socket, then restarts it; a socket check passes during the first
        # of those and the restore would race the schema being created.
        while run(['docker', 'exec', name, 'pg_isready', '-q', '-h', '127.0.0.1', '-U', 'postgres',
                   '-d', 'c3t'], capture_output=True, check=False).returncode != 0:
            if time.monotonic() > deadline:
                raise ValueError(f'the scratch database did not start within {wait}s')
            time.sleep(0.5)
        with Path(dump).open('rb') as stream:
            restored = run(['docker', 'exec', '-i', name, 'pg_restore', '-U', 'postgres', '-d', 'c3t',
                            '--clean', '--if-exists', '--exit-on-error'],
                           stdin=stream, capture_output=True, check=False, timeout=900)
        if restored.returncode != 0:
            raise ValueError('pg_restore refused the dump: ' + last_line(restored))
        counted = run(['docker', 'exec', name, 'psql', '-U', 'postgres', '-d', 'c3t', '-At', '-F', '|',
                       '-c', COUNT_ROWS], capture_output=True, check=False)
        if counted.returncode != 0:
            raise ValueError('the restored database could not be read: ' + last_line(counted))
        counts = parse_counts(counted.stdout)
        if not counts:
            raise ValueError('the restored database has no tables in it')
        # The web role is read-only by design. A restore that came back with that widened,
        # or with the API unable to write, is a different platform from the one backed up.
        grants = run(['docker', 'exec', name, 'psql', '-U', 'postgres', '-d', 'c3t', '-At', '-c',
                      "select has_table_privilege('c3t_web','cadets','select'), "
                      "has_table_privilege('c3t_web','cadets','insert'), "
                      "has_table_privilege('c3t_api','cadets','insert')"],
                     capture_output=True, check=False).stdout.strip()
        if grants != 't|f|t':
            raise ValueError(f'role privileges did not survive the restore (got {grants or "nothing"})')
    finally:
        remove_container(name)
    result = {'tables': len(counts), 'rows': sum(counts.values()), 'compared': 'not recorded'}
    if expected:
        wrong = compare_counts(counts, expected)
        if wrong:
            raise ValueError('the restored database does not match the snapshot: ' + '; '.join(wrong[:4]))
        result['compared'] = ('exact' if not expected.get('moved')
                              else f"exact but for {len(expected['moved'])} table(s) in use at the time")
    return result


def lay_out_gitea(archive, data, owner=None):
    """Turn a `gitea dump` zip into the /data directory Gitea runs from.

    These are the steps a restore takes, and they are here as code so that the weekly
    rehearsal and the written procedure cannot drift apart again:

      data/        ->  <data>/gitea/            everything under APP_DATA_PATH
      app.ini      ->  <data>/gitea/conf/app.ini
      repos/       ->  <data>/git/repositories/
      gitea-db.sql ->  loaded into a NEW <data>/gitea/gitea.db

    The zip also carries data/gitea.db, a plain copy of the database file taken while Gitea
    was running. It is discarded. A copy of a live SQLite file is exactly the thing the dump
    exists to avoid, and the SQL beside it is the supported restore path.

    <data>/gitea/log is created because the dump does not carry logs and Gitea refuses to
    start without the directory.
    """
    data = Path(data)
    unpacked = data.parent / (data.name + '.unpacked')
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.namelist():
            # A zip is somebody else's list of paths. Refuse one that climbs out.
            if member.startswith('/') or '..' in Path(member).parts:
                raise ValueError(f'the Gitea dump names a path outside itself: {member}')
        bundle.extractall(unpacked)
    try:
        home = data / 'gitea'
        if (unpacked / 'data').is_dir():
            shutil.copytree(unpacked / 'data', home, dirs_exist_ok=True)
        home.mkdir(parents=True, exist_ok=True)
        (home / 'gitea.db').unlink(missing_ok=True)
        for leftover in home.glob('gitea.db-*'):
            leftover.unlink()
        (home / 'conf').mkdir(exist_ok=True)
        shutil.copy2(unpacked / 'app.ini', home / 'conf/app.ini')
        (home / 'log').mkdir(exist_ok=True)
        repositories = data / 'git/repositories'
        repositories.parent.mkdir(parents=True, exist_ok=True)
        if (unpacked / 'repos').is_dir():
            shutil.copytree(unpacked / 'repos', repositories, dirs_exist_ok=True)
        repositories.mkdir(exist_ok=True)
        database = sqlite3.connect(home / 'gitea.db')
        try:
            database.executescript((unpacked / 'gitea-db.sql').read_text())
            database.commit()
            verdict = database.execute('pragma integrity_check').fetchone()[0]
            if verdict != 'ok':
                raise ValueError(f'the rebuilt Gitea database fails its integrity check: {verdict}')
            # People only. Gitea keeps organisations in the same table, and its own
            # `admin user list`, which this number is compared with, does not list them.
            users = database.execute('select count(*) from user where type = 0').fetchone()[0]
            listed = database.execute(
                'select owner_name, lower_name, is_empty from repository order by 1, 2').fetchall()
        except sqlite3.Error as error:
            raise ValueError(f'the SQL in the Gitea dump does not load: {error}') from None
        finally:
            database.close()
    finally:
        shutil.rmtree(unpacked, ignore_errors=True)
    if owner is not None:
        # 0750, as bootstrap leaves the real one: this holds password hashes and tokens.
        os.chmod(data, 0o750)
        for root, folders, files in os.walk(data):
            for entry in [root] + [os.path.join(root, name) for name in files]:
                os.chown(entry, owner, owner, follow_symlinks=False)
    return {'users': users, 'repositories': [(o, n, bool(empty)) for o, n, empty in listed]}


def gitea(archive, scratch):
    """Rehearse the Gitea restore. Returns what came back; raises ValueError if it did not."""
    data = scratch / 'gitea-data'
    data.mkdir(mode=0o755)
    laid_out = lay_out_gitea(archive, data, owner=GITEA_IMAGE_UID)
    missing = [f'{owner}/{name}' for owner, name, _ in laid_out['repositories']
               if not (data / 'git/repositories' / owner / (name + '.git') / 'HEAD').is_file()]
    if missing:
        raise ValueError('the dump lists repositories it does not contain: ' + ', '.join(missing))
    name = f'c3t-restore-check-gitea-{os.getpid()}'
    # One container for both questions. Gitea first: listing users makes its own code open
    # the rebuilt database and check the schema version, which is what starting it would do.
    script = (
        'set -e\n'
        # To a file first, so that a Gitea that cannot open the database fails the script
        # instead of being hidden behind the exit status of a pipe.
        'gitea admin user list --config /data/gitea/conf/app.ini > /tmp/accounts\n'
        "awk '$1 ~ /^[0-9]+$/' /tmp/accounts | wc -l\n"
        'for repo in /data/git/repositories/*/*.git; do\n'
        '  [ -d "$repo" ] || continue\n'
        '  git --git-dir "$repo" fsck --no-dangling --no-progress >/dev/null\n'
        '  echo "repo $(git --git-dir "$repo" rev-list --all --count) $repo"\n'
        'done\n')
    remove_container(name)
    try:
        checked = run(['docker', 'run', '--rm', '--name', name, '--network', 'none',
                       '--memory', '1g', '--cpus', '2', '--user', 'git',
                       '-v', f'{data}:/data', '--entrypoint', 'sh', pinned_image('GITEA_IMAGE'),
                       '-c', script], capture_output=True, check=False, timeout=900)
    finally:
        remove_container(name)
    if checked.returncode != 0:
        raise ValueError('Gitea could not use the restored data: ' + last_line(checked))
    lines = checked.stdout.strip().splitlines()
    seen = int(lines[0]) if lines and lines[0].strip().isdigit() else -1
    if seen != laid_out['users']:
        raise ValueError(f"Gitea lists {seen} account(s) from a database holding {laid_out['users']}")
    commits = {}
    for line in lines[1:]:
        parts = line.split()
        if len(parts) == 3 and parts[0] == 'repo' and parts[1].isdigit():
            commits[parts[2].replace('/data/git/repositories/', '')] = int(parts[1])
    hollow = [f'{owner}/{repo}' for owner, repo, empty in laid_out['repositories']
              if not empty and not commits.get(f'{owner}/{repo}.git')]
    if hollow:
        raise ValueError('repositories came back with no history: ' + ', '.join(hollow))
    return {'users': laid_out['users'], 'repositories': len(laid_out['repositories']),
            'commits': sum(commits.values())}


def secrets_archive(path):
    """The secrets tarball has to open, and has to hold what a rebuild cannot regenerate."""
    try:
        with tarfile.open(path) as bundle:
            names = set(bundle.getnames())
    except (tarfile.TarError, OSError) as error:
        raise ValueError(f'{Path(path).name} does not open: {error}') from None
    missing = [name for name in SECRETS if name not in names]
    if missing:
        raise ValueError(f'{Path(path).name} is missing ' + ', '.join(missing))
    return {'files': len(names)}


def homes(folder):
    """Every cadet's home archive has to open and be readable to its last byte.

    Read, not unpacked: listing an archive needs nowhere to put it and proves the same
    thing about the file. A snapshot from before homes were archived has no homes.json and
    is reported as such rather than failed for lacking something it never claimed.
    """
    folder = Path(folder)
    try:
        recorded = json.loads((folder / 'homes.json').read_text())
    except OSError:
        return {'accounts': 0, 'files': 0, 'recorded': False}
    files = 0
    for user, row in sorted((recorded.get('included') or {}).items()):
        archive = folder / 'homes' / f'{user}.tar.gz'
        try:
            with tarfile.open(archive) as bundle:
                held = sum(1 for member in bundle if member.isfile())
        except (tarfile.TarError, OSError, EOFError) as error:
            raise ValueError(f'the home of {user} does not open: {error}') from None
        if not held and row.get('files', 0) - row.get('unreadable', 0) > 0:
            raise ValueError(f"the home of {user} came back empty; {row['files']} file(s) went in")
        files += held
    return {'accounts': len(recorded.get('included') or {}), 'files': files, 'recorded': True,
            'skipped': len(recorded.get('skipped') or {})}


def prove(folder, name=None, record=True):
    """Restore one snapshot folder into scratch containers and say what came back.

    `name` is the snapshot's finished name when the folder is still called something else,
    which it is while a backup is proving its own work before labelling it complete.
    """
    folder = Path(folder)
    name = name or folder.name
    started = time.monotonic()
    proof = {'snapshot': name, 'proved_at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
    scratch = Path(tempfile.mkdtemp(prefix='restore-check.', dir=SCRATCH))
    try:
        expected = None
        if (folder / 'rows.json').is_file():
            expected = json.loads((folder / 'rows.json').read_text())
        proof['postgres'] = postgres(folder / 'c3t.dump', scratch, expected)
        proof['gitea'] = gitea(folder / 'gitea.zip', scratch)
        proof['secrets'] = secrets_archive(folder / 'secrets.tar.gz')
        proof['homes'] = homes(folder)
        proof['ok'] = True
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, zipfile.BadZipFile) as error:
        proof['ok'] = False
        detail = getattr(error, 'stderr', None) or str(error)
        proof['error'] = str(detail).strip().splitlines()[-1][:300] if str(detail).strip() else repr(error)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    proof['seconds'] = round(time.monotonic() - started, 1)
    if record:
        remember(proof)
    if not proof['ok']:
        raise ValueError(f"snapshot {name} does not restore: {proof['error']}")
    return proof


def proofs():
    """Every rehearsal on record, by snapshot name."""
    try:
        stored = json.loads(PROOF.read_text())
    except (OSError, ValueError):
        return {}
    return stored if isinstance(stored, dict) else {}


def remember(proof, keep=8):
    """Record a rehearsal under its snapshot's name, newest few only.

    By name, because rehearsing an old snapshot must not make the newest one look
    unrehearsed. Snapshot names are timestamps, so sorting them is sorting by age.
    """
    stored = proofs()
    stored[proof['snapshot']] = proof
    kept = {name: stored[name] for name in sorted(stored)[-keep:]}
    atomic_write(PROOF, json.dumps(kept, indent=2), mode=0o640)


def proof_of(name):
    return proofs().get(name)


def describe(proof):
    """One line a person can read at 1700."""
    database, forge = proof.get('postgres') or {}, proof.get('gitea') or {}
    kept = proof.get('homes') or {}
    cadets = (f"{kept.get('accounts', 0)} home directories" if kept.get('recorded')
              else 'no home directories (this snapshot predates them)')
    return (f"{database.get('tables', 0)} tables and {database.get('rows', 0)} rows "
            f"(counts {database.get('compared', 'not recorded')}); "
            f"{forge.get('repositories', 0)} repositories, {forge.get('commits', 0)} commits, "
            f"{forge.get('users', 0)} Gitea accounts; {cadets}; in {proof.get('seconds', 0)}s")
