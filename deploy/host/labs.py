"""Build, prove and stage the spring's labs. labtools.py decides; this does.

    sudo c3tctl lab                       every lab night: written, built, proven, staged
    sudo c3tctl lab prove pcap-analysis   stand it up and solve it, on this range, now
    sudo c3tctl lab prove --all           every lab whose proof is missing or out of date
    sudo c3tctl lab build pcap-analysis   build its target image without proving it
    sudo c3tctl lab key pcap-analysis     the lead's sheet and the key, before it is staged
    sudo c3tctl lab prove pcap-analysis --from ~/ay27-practical-lessons
                                          rehearse a lab from a checkout, before it is installed

THE RULE: no lab reaches cadets until this range has solved it.

A proof is the lab as a cadet meets it. The exercise tree is staged under a name of its own,
the real runner starts it for the shared demo account - a workspace from the image that is
running, the lab's own box on that account's own network, its files where `c3t start` puts
them - and then solve.sh is run inside that workspace as that account. What it hands in is
judged by the grader a cadet's answer meets: the API's own comparison for an answer, the
flag the runner planted for a flag, the lab's checker for a script. Then it is shown work it
must refuse: a wrong answer, and break.sh for every checker.

What comes out is a receipt: the lab's content hash, the id of the workspace image, the ids
of the lab's own images. `c3tctl deploy` stages a lab only when its receipt matches all
three as they are at that moment, and proves it first when it does not. So a lab changed
after it was proven, or a workspace image rebuilt without a tool the lab needs, is found at
0300 the night before and not at 1635 in front of the team.

WHY THE DEMO ACCOUNT. It exists to be logged in to, its work reaches nobody's record, and
it is the account the daily canary already walks the login path as. A proof never touches
the database: it talks to the runner, so there is no practice row, no submission and no
attendance to tidy away afterwards. It will not run while a practice is in progress,
because a cadet whose key has not merged may be doing tonight's work as demo.
"""
import contextlib
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time

import yaml

from common import CONFIG_DIR, DATA, SOURCE, atomic_write, request, run, tint

PROOFS = DATA / 'lab-proofs.json'
STAGED = DATA / 'exercises/exercises'
ACCOUNT = 'demo'
LOCK = '/run/c3t-lab-proof.lock'
UNATTENDED_WAIT = 900             # a timer or an upgrade waits this long for a proof in progress
WORKSPACE_IMAGE = 'c3t-workspace:local'
WRONG = 'c3t-proof-this-is-not-the-answer'
# What solve.sh and break.sh are given before their own first line. `answer N VALUE` is how
# a solver hands something in; the harness reads the files it leaves.
PRELUDE = '''set -euo pipefail
mkdir -p "$C3T_ANSWERS" "$C3T_WORK"
cd "$C3T_WORK"
answer() { printf '%s\\n' "$2" > "$C3T_ANSWERS/$1"; printf '  task %s: %s\\n' "$1" "$2"; }
'''


class ProofFailed(ValueError):
    """The lab could not be solved as shipped. The message says which task and why."""


# Set by `lab prove --from DIR`: read labs from a checkout instead of the installed tree.
REHEARSING = None


def tools():
    """labtools, reading the installed labs - or a checkout's, for a rehearsal."""
    sys.path.insert(0, str(SOURCE))
    import labtools
    # Its own tree unless a rehearsal says otherwise. Set both ways every time, so a
    # rehearsal cannot leave the next command reading somebody's working copy.
    labtools.LABS = (Path(REHEARSING) / 'labs') if REHEARSING else (labtools.ROOT / 'labs')
    return labtools


def docker(*args, check=True, timeout=600, input_data=None):
    done = subprocess.run(['docker', *[str(arg) for arg in args]], capture_output=True, text=True,
                          timeout=timeout, input=input_data)
    if check and done.returncode:
        raise ValueError(f"docker {args[0]} failed: {(done.stderr or done.stdout).strip()[-600:]}")
    return done


def image_id(reference):
    done = docker('image', 'inspect', '--format', '{{.Id}}', reference, check=False, timeout=30)
    return done.stdout.strip() if done.returncode == 0 else None


def python_image():
    """The pinned base every target is built on, from the file bootstrap wrote."""
    for line in (CONFIG_DIR / 'compose.env').read_text().splitlines():
        if line.startswith('PYTHON_IMAGE='):
            return line.split('=', 1)[1].strip().strip('"\'')
    raise ValueError('compose.env names no PYTHON_IMAGE; this range was not bootstrapped')


def images(lab):
    """[(image, build directory)] for a lab's own box, from its compose file. Empty if none."""
    compose = tools().folder(lab) / 'target/docker-compose.yml'
    if not compose.is_file():
        return []
    services = yaml.safe_load(compose.read_text())['services']
    return [(service['image'], compose.parent / service['build']) for service in services.values()]


def build(lab, quiet=False, only_missing=False):
    """Build a lab's target images from the installed tree. Returns {image: id}.

    With no network unless the lab says its image needs one, on the same pinned base as the
    catalogue's boxes, and tagged in the one namespace the runner takes without a digest.
    """
    labtools = tools()
    data = labtools.load(lab)
    needs_network = bool(data['target'].get('network'))
    built = {}
    for image, context in images(lab):
        if only_missing and image_id(image):
            built[image] = image_id(image)
            continue
        if not quiet:
            print(f'  building {image}' + (' (with the network)' if needs_network else ''))
        args = ['build', '--pull=false', '--build-arg', 'BASE_IMAGE=' + python_image(),
                '--tag', image, '--file', context / 'Dockerfile']
        if not needs_network:
            args += ['--network', 'none']
        docker(*args, context, timeout=1800)
        built[image] = image_id(image)
    return built


def receipts():
    try:
        return json.loads(PROOFS.read_text())
    except (OSError, ValueError):
        return {}


def missing_evidence(lab):
    """The large evidence a lab names that this range does not hold, as sentences."""
    labtools = tools()
    out = []
    for artifact in labtools.read(lab).get('artifacts') or []:
        held = DATA / 'artifacts' / labtools.artifact_path(lab, artifact['name'])
        if not held.is_file() or held.is_symlink():
            out.append(f"its evidence file {artifact['name']} is not on this range; "
                       f"labs/{lab}/{artifact['made_by']} makes it, and "
                       f"sudo c3tctl lab evidence {lab} FILE puts it in place")
        elif held.stat().st_size != artifact['bytes']:
            out.append(f"its evidence file {artifact['name']} is {held.stat().st_size} bytes here and "
                       f"the lab expects {artifact['bytes']}")
    return out


def install_evidence(lab, source):
    """Put one large evidence file where the runner will look for it, if it is the right file."""
    labtools = tools()
    source = Path(source)
    wanted = {artifact['name']: artifact for artifact in labtools.load(lab).get('artifacts') or []}
    if source.name not in wanted:
        raise ValueError(f"{lab} names no evidence file called {source.name}. It names: "
                         + (', '.join(sorted(wanted)) or 'none'))
    if not source.is_file() or source.is_symlink():
        raise ValueError(f'{source} is not a regular file')
    sys.path.insert(0, str(SOURCE / 'deploy'))
    from runner.service import file_sha256
    digest = file_sha256(source)
    if digest != wanted[source.name]['sha256']:
        raise ValueError(f"{source} is not the file the lab was written against: its SHA-256 is "
                         f"{digest[:16]}... and lab.yml says {wanted[source.name]['sha256'][:16]}... "
                         'If the evidence was rebuilt, the answers changed with it: update lab.yml.')
    held = DATA / 'artifacts' / labtools.artifact_path(lab, source.name)
    held.parent.mkdir(parents=True, exist_ok=True)
    for folder in (held.parent.parent, held.parent):
        os.chmod(folder, 0o755)
    partial = held.with_name(held.name + '.new')
    shutil.copyfile(source, partial)
    os.chmod(partial, 0o644)
    os.replace(partial, held)
    return held


def stale(lab, receipt=None):
    """Why a lab's proof does not stand, or None when it does."""
    absent = missing_evidence(lab)
    if absent:
        return absent[0]
    receipt = receipts().get(lab) if receipt is None else receipt
    if not receipt:
        return 'it has never been proven on this range'
    if receipt.get('content') != tools().content_hash(lab):
        return 'the lab has changed since it was proven'
    if receipt.get('workspace_image') != image_id(WORKSPACE_IMAGE):
        return 'the workspace image has been rebuilt since it was proven'
    for image, _ in images(lab):
        if receipt.get('images', {}).get(image) != image_id(image):
            return f'its target image {image} is not the one that was proven'
    return None


def account():
    """The demo account as the roster holds it, for the runner."""
    for record in json.loads((DATA / 'roster-state.json').read_text()):
        if record['uid'] == ACCOUNT:
            return {'uid': ACCOUNT, 'index': record['index'], 'unix_uid': record['unix_uid'],
                    'unix_gid': record['unix_gid'], 'section': record.get('section', 'red'),
                    'active': True}
    raise ValueError('The roster has no demo account to prove a lab as; run: sudo c3tctl roster sync')


@contextlib.contextmanager
def one_at_a_time(wait=0):
    """One proof at a time. They all work as the same account on the same network.

    `wait` is how many seconds to stand in line. A person at a prompt is told at once that
    the range is busy. The 0300 timer and an upgrade are nobody at a prompt: they used to be
    told the same thing and went away, and an upgrade made while somebody was proving a lab
    left every lab it had changed unproven without anybody having decided that.
    """
    until = time.monotonic() + wait
    with open(LOCK, 'w') as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise ValueError('Another lab is being proven right now; they share the demo '
                                     'account. Run this again when it has finished.') from None
                time.sleep(5)
        yield


def in_workspace(workspace, who, script, environment, seconds):
    """Run a script inside the proof workspace as the cadet. Returns (exit status, output)."""
    args = ['exec', '-i', '--user', f"{who['unix_uid']}:{who['unix_gid']}", '--workdir', '/home/cadet']
    for key, value in environment.items():
        args += ['--env', f'{key}={value}']
    # The script is sent on standard input, written down, and then run with nothing on its
    # own standard input. It used to be run straight from the pipe (`bash -s`), and the first
    # command in a solver that reads standard input - ssh does, without being asked - ate
    # the rest of the solver and left a proof that stopped half way with no error.
    receive = 'script=$(mktemp) && cat > "$script" && exec /bin/bash "$script" < /dev/null'
    try:
        done = docker(*args, workspace, '/bin/bash', '-c', receive, check=False, timeout=seconds,
                      input_data=PRELUDE + script)
    except subprocess.TimeoutExpired:
        return 124, f'still running after {seconds} seconds'
    return done.returncode, (done.stdout + done.stderr)


def grade(task, given, flag):
    """Whether the grader a cadet meets would accept `given` for this task."""
    if task['verify'] == 'answer':
        sys.path.insert(0, str(SOURCE / 'deploy'))
        from app.api import grade_answer
        return grade_answer({'definition': task}, given)[0]
    if task['verify'] == 'flag':
        return given.strip() == flag
    raise ValueError('only an answer or a flag is compared')


def home_entries():
    """What is at the top of the demo account's home, by name."""
    home = DATA / 'workspaces' / ACCOUNT
    try:
        return {entry.name for entry in home.iterdir()}
    except OSError:
        return set()


def clean(proof_id, who, had_workspace, was_active, keep=False, home_before=None):
    """Take down everything a proof stood up. Never raises: it runs in a finally."""
    def quietly(action):
        try:
            action()
        except Exception as exc:                                   # noqa: BLE001
            print(f'  !! tidying after the proof: {exc}', file=sys.stderr)
    if keep:
        print(f'  kept for you to look at: exercise {proof_id}, as account {ACCOUNT}. '
              f'Remove it with: sudo c3tctl lab prove --clean {proof_id.removeprefix("proof-")}')
        return
    quietly(lambda: request('/teardown', {'exercise_id': proof_id}, runner=True))
    home = DATA / 'workspaces' / ACCOUNT
    for leftover in (home / '.c3t-proof', home / 'exercises' / proof_id):
        if leftover.is_symlink() or leftover.is_file():
            quietly(leftover.unlink)
        elif leftover.is_dir():
            quietly(lambda path=leftover: shutil.rmtree(path))
    for folder in (STAGED / proof_id, DATA / 'materials' / proof_id):
        if folder.is_dir() and not folder.is_symlink():
            quietly(lambda path=folder: shutil.rmtree(path))
    # Whatever the solver left in the home that was not there before. A checked task is
    # solved by leaving work in the home directory, and the next person to be handed the
    # demo account must not find a finished task waiting in it.
    if home_before is not None:
        for entry in sorted(home.iterdir()) if home.is_dir() else []:
            if entry.name in home_before:
                continue
            if entry.is_symlink() or entry.is_file():
                quietly(entry.unlink)
            elif entry.is_dir():
                quietly(lambda path=entry: shutil.rmtree(path))
    if not was_active:
        # The demo account was switched off when this began. Put the runner back to that.
        quietly(lambda: request('/disable', {'uid': ACCOUNT}, runner=True))
    elif not had_workspace:
        quietly(lambda: docker('rm', '-f', f'c3t-ws-{ACCOUNT}', check=False, timeout=60))


def prove(lab, during_practice=False, keep=False, say=print, wait=0):
    """Stand a lab up on this range and solve it. Returns the receipt, or raises ProofFailed.

    `wait`: seconds to wait for a proof already running to finish, before giving up.
    """
    labtools = tools()
    try:
        data = labtools.load(lab)
    except labtools.LabError as exc:
        raise ProofFailed(str(exc)) from None
    import admin
    live = admin.practice_in_progress()
    if live and not during_practice:
        raise ValueError(f"A practice is in progress ({live.get('lesson') or live.get('id')}). A proof "
                         'works as the shared demo account, which a cadet may be using tonight. '
                         'Run it after the window closes.')
    sys.path.insert(0, str(SOURCE / 'deploy'))
    from runner.service import flag_for, validate_exercise
    started = time.monotonic()
    with one_at_a_time(wait):
        built = build(lab, quiet=True, only_missing=False)
        proof_id = f'proof-{lab}'
        who = account()
        had_workspace = bool(docker('ps', '-q', '--filter', f'name=^c3t-ws-{ACCOUNT}$',
                                    check=False, timeout=30).stdout.strip())
        runner_state = {}
        with contextlib.suppress(OSError, ValueError):
            runner_state = json.loads((DATA / 'runner/state.json').read_text())
        was_active = runner_state.get('accounts', {}).get(ACCOUNT, {}).get('active', True)
        clean(proof_id, who, True, True)             # whatever an interrupted proof left behind
        home_before = home_entries()
        now = dt.datetime.now().astimezone()
        made = labtools.definition(lab, proof_id, now.date(), data['title'], data=data,
                                   opens=(now - dt.timedelta(minutes=1)).isoformat(timespec='seconds'),
                                   closes=(now + dt.timedelta(hours=2)).isoformat(timespec='seconds'))
        results, passed = [], False
        try:
            absent = missing_evidence(lab)
            if absent:
                raise ProofFailed(absent[0])
            labtools.write_tree(lab, made, STAGED / proof_id, data=data)
            validate_exercise(STAGED / proof_id / 'exercise.yml')
            request('/stage', {'exercise': {'id': proof_id}}, runner=True)
            instance = request('/start', {**who, 'exercise': {'id': proof_id}}, runner=True)
            workspace = instance['workspace']
            environment = {'HOME': '/home/cadet', 'C3T_CADET': ACCOUNT, 'C3T_LAB': proof_id,
                           'C3T_TARGET': instance.get('target_ip') or '',
                           'C3T_FILES': f'/home/cadet/exercises/{proof_id}',
                           'C3T_ANSWERS': '/home/cadet/.c3t-proof/answers',
                           'C3T_WORK': '/home/cadet/.c3t-proof/work', 'TERM': 'dumb'}
            seconds = int(data.get('solve_seconds', 300))
            solver = labtools.folder(lab) / 'solve.sh'
            graded = [task for task in made['tasks'] if task['verify'] != 'manual']
            if graded:
                status, output = in_workspace(workspace, who, solver.read_text(), environment, seconds)
                if status:
                    raise ProofFailed(f'solve.sh stopped with status {status}:\n'
                                      + '\n'.join('    ' + line for line in output.strip().splitlines()[-25:]))
            answers = DATA / 'workspaces' / ACCOUNT / '.c3t-proof/answers'
            secret = (CONFIG_DIR / 'secret').read_bytes().strip()
            for task in made['tasks']:
                number, verify = task['id'], task['verify']
                if verify == 'manual':
                    results.append({'task': number, 'how': 'signed off by a person; nothing to prove'})
                    continue
                if verify == 'script':
                    answer = request('/verify', {'uid': ACCOUNT, 'exercise_id': proof_id, 'task_id': number},
                                     runner=True)
                    if not answer.get('accepted') or answer.get('error'):
                        raise ProofFailed(f"task {number}: its checker refused the solver's work: "
                                          + str(answer.get('evidence', '')).strip()[-400:])
                    results.append({'task': number, 'how': 'checker accepted the solver\'s work'})
                    continue
                handed = answers / str(number)
                if not handed.is_file() or handed.is_symlink():
                    raise ProofFailed(f'task {number}: solve.sh handed nothing in for it')
                given = handed.read_text(errors='replace').strip()
                flag = flag_for(secret, ACCOUNT, proof_id, number) if verify == 'flag' else None
                if not grade(task, given, flag):
                    raise ProofFailed(f"task {number}: the solver found {given[:120]!r}, and "
                                      + ('that is not the flag planted for this account' if verify == 'flag'
                                         else 'the lab accepts ' + ' | '.join(task['answers'])))
                if grade(task, WRONG, flag):
                    raise ProofFailed(f'task {number}: it accepts an answer that is plainly wrong')
                results.append({'task': number, 'how': f'{verify} found by the solver and accepted'})
            scripted = [task for task in made['tasks'] if task['verify'] == 'script']
            if scripted:
                status, output = in_workspace(workspace, who, (labtools.folder(lab) / 'break.sh').read_text(),
                                              environment, 120)
                if status:
                    raise ProofFailed(f'break.sh stopped with status {status}: {output.strip()[-400:]}')
                for task in scripted:
                    answer = request('/verify', {'uid': ACCOUNT, 'exercise_id': proof_id,
                                                 'task_id': task['id']}, runner=True)
                    if answer.get('accepted') or answer.get('error'):
                        raise ProofFailed(f"task {task['id']}: its checker did not cleanly refuse known-bad "
                                          'work: ' + str(answer.get('evidence', '')).strip()[-400:])
            passed = True
        except RuntimeError as exc:
            # The runner refused something. That is a lab that cannot be stood up as shipped.
            raise ProofFailed(f'the runner would not stand it up: {exc}') from None
        finally:
            clean(proof_id, who, had_workspace, was_active, keep=keep and not passed,
                  home_before=home_before)
        receipt = {'content': made['content'], 'workspace_image': image_id(WORKSPACE_IMAGE),
                   'images': built, 'at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
                   'seconds': round(time.monotonic() - started, 1), 'tasks': results}
        if not REHEARSING:
            every = receipts()
            every[lab] = receipt
            atomic_write(PROOFS, json.dumps(every, indent=2, sort_keys=True), mode=0o640)
    solved = len([r for r in results if 'accepted' in r['how']])
    if REHEARSING:
        # A receipt is for the lab that is installed. This one is somebody's working copy.
        say(f"  rehearsed {lab} from {REHEARSING}: {solved} graded task(s) solved and accepted in "
            f"{receipt['seconds']:.0f} s. Not recorded: install it, then prove it.")
    else:
        say(f"  proven   {lab}: {solved} graded task(s) solved and accepted in {receipt['seconds']:.0f} s")
    return receipt


def platform_commit():
    stamp = SOURCE / '.platform-commit'
    return stamp.read_text().strip() if stamp.is_file() else None


def stage(day, say=print):
    """Stage the lab for every lab night on `day`. Returns the practice ids staged.

    A lab that is missing, fails its contract or cannot be proven raises, after any other
    lab night on the same date has had its turn, so the timer that called this fails and the
    brief says so the next morning.
    """
    import reschedule
    labtools = tools()
    days, _, _, _ = reschedule.calendar()
    nights = [night for night in days if night['date'] == str(day) and night['kind'] == 'lab']
    staged, failures = [], []
    for night in nights:
        lab, practice_id = night.get('lab'), night['id']
        try:
            data = labtools.load(lab)
            build(lab, quiet=True, only_missing=True)
            why = stale(lab)
            if why:
                say(f'  proving  {lab}: {why}')
                prove(lab, say=say, wait=UNATTENDED_WAIT)
            made = labtools.definition(lab, practice_id, day, night['topic'], night.get('leader'),
                                       data=data, source_commit=platform_commit())
            sys.path.insert(0, str(SOURCE / 'deploy'))
            from app.api import validate_definition
            validate_definition(made)
            # The API first: it is what refuses to change an instrument somebody has already
            # handed work in against, and the files must not move under a lab in use.
            request('/internal/exercises', {'definition': made})
            place(lab, made, data)
            request('/stage', {'exercise': {'id': practice_id}}, runner=True)
            staged.append(practice_id)
            say(f"  staged   {practice_id}  {night['topic']}  ({labtools.describe(lab)})")
        except Exception as exc:                                   # noqa: BLE001
            failures.append(f"{night['topic']} ({lab}): {exc}")
    if failures:
        raise ValueError('not staged for ' + str(day) + ':\n  ' + '\n  '.join(failures))
    return staged


def place(lab, made, data):
    """Put the exercise tree where the runner reads it, replacing whatever was there whole."""
    labtools = tools()
    target = STAGED / made['id']
    fresh, old = target.with_name(target.name + '.staging'), target.with_name(target.name + '.old')
    for leftover in (fresh, old):
        if leftover.exists():
            shutil.rmtree(leftover)
    labtools.write_tree(lab, made, fresh, data=data)
    if made.get('source_commit'):
        atomic_write(fresh / '.source-commit', made['source_commit'] + '\n')
    sys.path.insert(0, str(SOURCE / 'deploy'))
    from runner.service import validate_exercise
    validate_exercise(fresh / 'exercise.yml')
    if target.exists():
        target.rename(old)
    fresh.rename(target)
    if old.exists():
        shutil.rmtree(old)
    # The copy the XO, the CIC and the coaches hold for a night the range is down.
    bundle = DATA / 'offline' / (made['id'] + '.tar.gz')
    bundle.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(str(bundle) + '.new', 'w:gz') as tar:
        tar.add(target / 'offline', arcname=made['id'])
        tar.add(target / 'exercise.yml', arcname=made['id'] + '/exercise.yml')
        if (target / 'files').is_dir():
            tar.add(target / 'files', arcname=made['id'] + '/files')
    os.replace(str(bundle) + '.new', bundle)
    os.chmod(bundle, 0o600)


def state(today=None):
    """Every lab night from today: [{'date','id','topic','lab','written','problems','proof','staged'}]."""
    import reschedule
    labtools = tools()
    today = (today or dt.date.today()).isoformat()
    days, _, _, _ = reschedule.calendar()
    written = set(labtools.names())
    rows = []
    for night in days:
        if night['kind'] != 'lab' or night['date'] < today:
            continue
        lab = night.get('lab')
        row = {'date': night['date'], 'id': night['id'], 'topic': night['topic'], 'lab': lab,
               'written': lab in written, 'problems': [], 'proof': None, 'staged': False}
        if row['written']:
            row['problems'] = labtools.problems(lab)
            if not row['problems']:
                row['proof'] = stale(lab) or 'proven'
            manifest = STAGED / night['id'] / 'exercise.yml'
            if manifest.is_file():
                with contextlib.suppress(OSError, ValueError, yaml.YAMLError):
                    current = yaml.safe_load(manifest.read_text())
                    row['staged'] = (current.get('date') == night['date']
                                     and current.get('content') == labtools.content_hash(lab))
        rows.append(row)
    return rows


def readiness(today=None, horizon=7):
    """One line for the doctor about the next lab night. Raises when it is close and not ready."""
    today = today or dt.date.today()
    rows = state(today)
    if not rows:
        return 'no lab night left this season'
    row = rows[0]
    away = (dt.date.fromisoformat(row['date']) - today).days
    when = 'tonight' if away == 0 else 'tomorrow' if away == 1 else f'in {away} days'
    name = f"{row['topic']} ({row['date']}, {when})"
    if not row['written']:
        problem = f"labs/{row['lab']} is not written"
    elif row['problems']:
        problem = f"labs/{row['lab']} fails its contract; python3 labtools.py {row['lab']}"
    elif row['proof'] != 'proven':
        problem = f"{row['proof']}; sudo c3tctl lab prove {row['lab']}"
    elif away <= 0 and not row['staged']:
        problem = f"it is not staged; sudo c3tctl deploy --date {row['date']}"
    else:
        return f"{name}: proven on this range" + (', staged' if row['staged'] else ', staged at 0300 the night before')
    if away > horizon:
        return f'{name}: {problem}'
    raise ValueError(f'{name}: {problem}')


def listing(args):
    rows = state()
    if getattr(args, 'json', False):
        print(json.dumps(rows, indent=2))
        return
    print('  ' + tint('LAB NIGHTS', 'heading') + ', from today')
    if not rows:
        print('  None left this season.')
    width = max((len(row['topic']) for row in rows), default=10)
    for row in rows:
        if not row['written']:
            what = tint('not written yet', 'warn') + tint(f"   labs/{row['lab']}/", 'muted')
        elif row['problems']:
            what = tint(f"{len(row['problems'])} problem(s)", 'fail') + tint(
                f"   python3 labtools.py {row['lab']}", 'muted')
        elif row['proof'] != 'proven':
            what = tint('not proven', 'warn') + tint(f": {row['proof']}", 'muted')
        else:
            what = tint('proven', 'ok') + (tint(', staged', 'ok') if row['staged'] else
                                           tint(', staged at 0300 the night before', 'muted'))
        date = dt.date.fromisoformat(row['date'])
        print(f"  {date.strftime('%a %d %b').upper()}  {row['topic']:<{width}}  {what}")
    unproven = [row['lab'] for row in rows if row['written'] and not row['problems'] and row['proof'] != 'proven']
    if unproven:
        print('\n  ' + tint('sudo c3tctl lab prove --all', 'accent')
              + tint(f'   prove the {len(unproven)} that need it', 'muted'))


def main(args):
    labtools = tools()
    action = args.action or 'list'
    if action == 'list':
        return listing(args)
    if action == 'key':
        import admin
        who, roles, on_roster = admin.caller()
        if on_roster and not roles & admin.KEY_ROLES:
            raise ValueError("A lab's key is for the XO, the CIC and the coaches.")
        data = labtools.load(args.lab)
        # The sheet is headed with the night the calendar gives this lab, as it stands now,
        # so a lead reading it weeks ahead sees their own date and not today's.
        import reschedule
        night = next((row for row in reschedule.calendar()[0] if row.get('lab') == args.lab), None)
        if night:
            made = labtools.definition(args.lab, night['id'], dt.date.fromisoformat(night['date']),
                                       night['topic'], night.get('leader'), data=data)
        else:
            made = labtools.definition(args.lab, f'(not on the calendar) {args.lab}', dt.date.today(),
                                       data['title'], data=data)
        print(labtools.key_text(args.lab, data, made))
        return None
    if action == 'evidence':
        held = install_evidence(args.lab, args.file)
        print(f'  in place  {held}  ({held.stat().st_size // 1048576} MB). It is in every snapshot from now.')
        print(f'  next      sudo c3tctl lab prove {args.lab}')
        return None
    if action == 'build':
        wanted = labtools.names() if args.all else [args.lab]
        if not args.all and not args.lab:
            raise ValueError('Name a lab, or --all. `sudo c3tctl lab` lists them.')
        for lab in wanted:
            built = build(lab)
            print(f'  {lab}: ' + (', '.join(sorted(built)) if built else 'no target of its own; nothing to build'))
        return None
    if action == 'prove':
        global REHEARSING
        if getattr(args, 'source', None):
            checkout = Path(args.source).resolve()
            if not (checkout / 'labs').is_dir():
                raise ValueError(f'{checkout} has no labs/ directory')
            if args.all:
                raise ValueError('--from rehearses one lab; name it')
            REHEARSING = checkout
        if getattr(args, 'clean', None):
            clean(f'proof-{args.clean}', account(), False, True)
            print(f'  removed what the proof of {args.clean} left behind')
            return None
        if args.all:
            wanted = [lab for lab in labtools.names() if not labtools.problems(lab) and stale(lab)]
            if not wanted:
                print('  Every lab that holds up is already proven against the image that is running.')
        elif args.lab:
            wanted = [args.lab]
        else:
            raise ValueError('Name a lab, or --all. `sudo c3tctl lab` lists them.')
        failed = []
        for lab in wanted:
            print(f'  proving  {lab} ...')
            try:
                prove(lab, during_practice=args.during_practice, keep=args.keep,
                      wait=UNATTENDED_WAIT if getattr(args, 'all', False) else 0)
            except ProofFailed as exc:
                failed.append(lab)
                print(tint(f'  FAILED   {lab}: {exc}', 'fail'), file=sys.stderr)
        if failed:
            raise ValueError('not proven: ' + ', '.join(failed))
        return None
    raise ValueError(f'unknown lab action {action}')
