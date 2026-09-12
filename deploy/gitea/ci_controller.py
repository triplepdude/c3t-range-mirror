#!/usr/bin/env python3
"""Trusted host-side CI broker. Exercise code runs only in the disposable worker."""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'host'))
from common import CONFIG_DIR, DATA, SOURCE, atomic_write, run
from admin import gitea_api

CONTEXT = 'c3t/exercise'
SHA = re.compile(r'^[0-9a-f]{40}$')
REPOS = ('c3t-exercises', 'c3t-roster', 'c3t-lessons')
IMAGE = re.compile(r'^[a-zA-Z0-9][a-zA-Z0-9._:/-]*@sha256:[0-9a-f]{64}$')
PLAN_PATH = re.compile(r'sections/(\d{4}-\d{2}-\d{2})/(black|gold|grey|red)\.ya?ml')
# Seeded by bootstrap.seed_repository and not themselves submitted plans; TEMPLATE.yml in
# particular has empty drills on purpose and must never be validated as one.
# The files under sections/ that are not plans. TARGETS.yml is the published list of
# targets a plan may name; it is generated from the platform's catalogue and a pull
# request editing it changes nothing on the range, which is why it is only a fixture
# here and not something this validates.
PLAN_FIXTURES = ('sections/README.md', 'sections/TEMPLATE.yml', 'sections/EXAMPLE-black.yml',
                 'sections/TARGETS.yml')
MAX_PLAN_BYTES = 16 * 1024
MAX_PLANS = 200


class PlanRejected(Exception):
    """A validation failure whose message may be published on the pull request.

    Every other failure here is reported to Gitea as one opaque sentence, because a
    worker log can contain the intended solve path for an exercise. A section plan has no
    such content - it is text a Section Leader wrote to read off a projector at 1715 - so
    naming the broken field on their own pull request leaks nothing, and it is the
    difference between them fixing it themselves and asking the XO to read a host log.
    """


def checked_sha(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ValueError('Gitea returned an invalid commit SHA')
    return value


def candidates(repository):
    """Test main as well as every open PR headed into main, keyed by exact SHA."""
    base = f'/repos/c3t/{repository}'
    main = gitea_api(base + '/branches/main')
    commits = {checked_sha(main['commit']['id']): 'main'}
    page = 1
    while True:
        pulls = gitea_api(base + f'/pulls?state=open&limit=50&page={page}')
        for pull in pulls:
            if pull['base']['ref'] == 'main':
                commits.setdefault(checked_sha(pull['head']['sha']), f"PR {pull['number']}")
        if len(pulls) < 50:
            break
        page += 1
    return commits


def newest_owned_status(repository, sha, identity):
    """The highest-id c3t/exercise status this account posted on that commit.

    By id, not by list position. Gitea orders statuses by creation time and breaks a tie on
    equal created_unix by ascending id, so a job that starts and finishes inside the same
    second lists its `pending` ahead of its `success`. Taking the first match then reads the
    commit as still running, and the next poll tests it again - forever, two minutes apart,
    on `main` and on every open pull request whose validation is a YAML parse. Twenty-six
    statuses had accumulated on one roster commit before this was found.
    """
    newest = None
    for page in range(1, 21):
        statuses = gitea_api(f'/repos/c3t/{repository}/commits/{sha}/statuses?limit=50&page={page}')
        for status in statuses:
            if status.get('context') == CONTEXT and status.get('creator', {}).get('login') == identity:
                if newest is None or int(status.get('id', 0)) > int(newest.get('id', 0)):
                    newest = status
        if len(statuses) < 50:
            break
    return newest


def post_status(repository, sha, state, description):
    gitea_api(f'/repos/c3t/{repository}/statuses/{sha}', {
        'context': CONTEXT, 'state': state, 'description': description[:140],
        'target_url': f'https://172.31.1.2/git/c3t/{repository}/commit/{sha}',
    }, method='POST')


def bare_repository(repository):
    if repository not in REPOS:
        raise ValueError('repository is outside the CI allowlist')
    path = DATA / 'gitea/git/repositories/c3t' / (repository + '.git')
    if path.is_symlink() or not (path / 'HEAD').is_file():
        raise ValueError(f'missing local Gitea repository: {path}')
    return path


def git_show(bare, sha, name):
    return run(['git', '-c', f'safe.directory={bare}', '--git-dir', bare,
                'show', f'{sha}:{name}'], capture_output=True).stdout


def validate_roster(bare, sha):
    """Parse bounded data and public keys; never extract or execute repository files."""
    import yaml
    from roster import validate, key_text
    document = yaml.safe_load(git_show(bare, sha, 'roster.yml'))
    ledger_path = DATA / 'identity-ledger.json'
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    entries = validate(document, ledger)
    with tempfile.TemporaryDirectory(prefix='c3t-roster-ci-') as temporary:
        for entry in entries:
            if not entry['enabled']:
                continue
            key = git_show(bare, sha, f"keys/{entry['user']}.pub")
            if len(key.encode()) > 16384:
                raise ValueError('public key file is too large')
            path = Path(temporary) / (entry['user'] + '.pub')
            path.write_text(key)
            key_text(path)
        demo_exists = subprocess.run(['git', '-c', f'safe.directory={bare}', '--git-dir', str(bare),
                                     'cat-file', '-e', f'{sha}:keys/demo.pub'], capture_output=True).returncode == 0
        if demo_exists:
            path = Path(temporary) / 'demo.pub'
            path.write_text(git_show(bare, sha, 'keys/demo.pub'))
            key_text(path)


def validate_lessons(bare, sha):
    """Parse bounded YAML; never extract or execute repository files.

    Deliberately the same shape as validate_roster: git_show on named blobs and nothing
    else. No git archive, no tempdir extraction, no ci/images.lock, no worker VM. A push
    to c3t-lessons can cause a YAML parse and nothing more.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import sectionplans
    listing = run(['git', '-c', f'safe.directory={bare}', '--git-dir', bare,
                   'ls-tree', '-r', '--name-only', '-z', sha, 'sections/'], capture_output=True).stdout
    names = sorted(name for name in listing.split('\0') if name)
    if len(names) > MAX_PLANS:
        raise PlanRejected(f'sections/ holds {len(names)} files; the limit is {MAX_PLANS}')
    problems = []
    for name in names:
        if name in PLAN_FIXTURES:
            continue
        if not PLAN_PATH.fullmatch(name):
            problems.append(f'{name}: plans are sections/<date>/<black|gold|grey|red>.yml and nothing else')
            continue
        text = git_show(bare, sha, name)
        if len(text.encode()) > MAX_PLAN_BYTES:
            problems.append(f'{name}: is over {MAX_PLAN_BYTES} bytes; a plan is three lines of drills')
            continue
        try:
            sectionplans.validate_blob(name, text)
        except sectionplans.PlanError as exc:
            problems.append(f'{name}: {exc}')
    if problems:
        raise PlanRejected('; '.join(problems))


def validate_receipt(path, sha):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError('worker did not produce a bounded regular result file')
    result = json.loads(path.read_text())
    if not isinstance(result, dict) or result.get('sha') != sha or result.get('passed') is not True:
        raise ValueError('worker result is not a passing receipt for the requested exact SHA')
    return result


def image_refs(text):
    references = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if not IMAGE.fullmatch(line):
            raise ValueError('CI images must be full immutable image@sha256 references, one per line')
        references.add(line)
    return references


def approved_images(bare, sha):
    try:
        listed = git_show(bare, sha, 'ci/images.lock')
    except subprocess.CalledProcessError:
        # git exits non-zero for an absent path, which surfaced in the operator's journal
        # as a bare CalledProcessError with no hint that a file was missing or which one.
        raise ValueError('Commit has no ci/images.lock; add one, empty if the exercise '
                         'needs no prebuilt image') from None
    requested = image_refs(listed)
    allowlist = CONFIG_DIR / 'ci-images.lock'
    if allowlist.is_symlink() or not allowlist.is_file():
        raise ValueError('Operator must create /etc/c3t/ci-images.lock before exercise CI')
    approved = image_refs(allowlist.read_text())
    if requested - approved:
        raise ValueError('Candidate CI images include digests outside the operator-approved allowlist')
    for reference in sorted(requested):
        run(['docker', 'image', 'inspect', reference], capture_output=True)
    return sorted(requested)


def test_commit(repository, sha):
    checked_sha(sha)
    bare = bare_repository(repository)
    if repository == 'c3t-roster':
        validate_roster(bare, sha)
        return
    # Before the worker path, not after it: a section plan must never reach run-job.sh.
    if repository == 'c3t-lessons':
        validate_lessons(bare, sha)
        return
    job = DATA / 'ci/jobs' / repository / sha
    job.mkdir(parents=True, exist_ok=True, mode=0o700)
    images = approved_images(bare, sha)
    atomic_write(job / 'approved-images.txt', ''.join(image + '\n' for image in images))
    archive, result = job / 'source.tar', job / 'result.json'
    # Remove only a previous receipt; never let a failed job reuse an earlier success.
    if result.exists() or result.is_symlink():
        result.unlink()
    run(['git', '-c', f'safe.directory={bare}', '--git-dir', bare, 'archive',
         '--format=tar', '--output', archive, sha], capture_output=True)
    with (job / 'worker.log').open('w') as log:
        run([SOURCE / 'deploy/ci/run-job.sh', archive, sha, result],
            stdout=log, stderr=subprocess.STDOUT, timeout=1800)
    validate_receipt(result, sha)


def poll(force=False):
    identity = json.loads((CONFIG_DIR / 'gitea-ci-identity.json').read_text())['login']
    failures = 0
    for repository in REPOS:
        for sha, source in candidates(repository).items():
            prior = newest_owned_status(repository, sha, identity)
            if not force and prior and prior.get('status', prior.get('state')) in ('success', 'failure', 'error'):
                continue
            post_status(repository, sha, 'pending', 'Disposable worker queued for ' + source)
            try:
                test_commit(repository, sha)
                post_status(repository, sha, 'success', 'Trusted validation passed for this exact commit')
                print(f'PASS {repository} {sha} {source}')
            except Exception as exc:
                failures += 1
                # No exception/worker output reaches Gitea: it may contain private solve
                # paths. PlanRejected is the one exception, and says why on its own class.
                detail = str(exc) if isinstance(exc, PlanRejected) else \
                    'Validation failed; platform owner can inspect the local job log'
                post_status(repository, sha, 'failure', detail)
                # stderr goes to the root-only journal, not to Gitea, and it is where
                # deploy/gitea/README.md sends the platform owner to look. The type
                # name alone told them nothing.
                print(f'FAIL {repository} {sha}: {type(exc).__name__}: {exc}', file=sys.stderr)
    return int(bool(failures))


def main():
    import fcntl
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--force', action='store_true', help='retest completed SHA statuses after a harness or VM fix')
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error('run as root')
    with open('/run/lock/c3t-ci.lock', 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('Another CI broker run is already active.')
            return 0
        return poll(args.force)


if __name__ == '__main__':
    raise SystemExit(main())
