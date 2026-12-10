#!/usr/bin/env python3
"""Read a lab, hold it to its contract, and turn it into the exercise the range stages.

A spring practice is a lab: one for the whole team, opened with `c3t start`, taught from
`c3t lab`, and graded by the range as each answer is handed in. A lab lives in this
repository as a directory:

    labs/<lab>/
      lab.yml       what it is: title, scenario, the guide a cadet reads, the tasks
      files/        the evidence every cadet gets, at ~/exercises/<practice id>/
      target/       a box of the cadet's own to work against, if the lab has one
      checks/       the checkers behind any task graded by a script
      solve.sh      the solver: works every graded task with the tools in the workspace
      break.sh      known-bad work, for the script checkers to refuse
      KEY.md        the lead's sheet: how the night runs, and how each task is done
      build.py      how files/ was made, so it can be made again

A piece of evidence too large for git - a memory image is half a gigabyte - is named in
lab.yml under `artifacts` by its SHA-256 and lives on the range under
/srv/c3t/artifacts/labs/<lab>/. The lab says how it was made, and the range refuses to stage
the lab without the exact file.

    python3 labtools.py            every lab night, and whether its lab holds up (make check)
    python3 labtools.py pcap-analysis          one lab, in full

WHY A LAB IS NOT IN GITEA. The fall's exercises are authored in c3t-exercises and tested by
running a pull request inside a sealed virtual machine, because anybody with write access
there can propose code. A lab here is the platform's own content, reviewed and merged like
the rest of this repository and installed by `c3tctl upgrade`, which is the route the
target catalogue already takes. What the sealed worker proved for a pull request, the range
proves for a lab itself: `c3tctl lab prove` stands the lab up on the real runner, works it
with solve.sh, and hands every answer to the same grader a cadet's answer meets. A lab with
no proof against the image that is running is not staged.

WHY IT CARRIES NO DATE. The calendar says which night a lab is on, and the calendar can
change: `sudo c3tctl reschedule move 07JAN 08JAN`. So a lab is bound to a date only when it
is staged, by definition() below, and moving the night never means editing the lab.

This module reads and decides. deploy/host/labs.py does: it builds images, runs proofs and
stages, because those need Docker, the runner and root.
"""
import datetime as dt
import hashlib
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parent
LABS = ROOT / 'labs'
NAME = re.compile(r'[a-z][a-z0-9-]{1,40}')
TIERS = ('all', 'stretch')
VERIFIERS = ('answer', 'flag', 'script', 'manual')
# What a guide types that no package installs. A lab's `tools` is checked against the
# workspace image one name at a time, with which(1), and these are not there to be found.
SHELL_WORDS = frozenset('''cd export source alias set unset read exit return history type jobs fg bg wait
exec eval local declare command break continue for do done if then else fi while in case esac function'''.split())
# Ten megabytes a file, because that is what the artifact store and a browser upload are
# held to everywhere else, and sixty for a whole lab so the repository stays one a laptop
# can clone on the VPN.
MAX_FILE, MAX_LAB = 10 * 1024 * 1024, 60 * 1024 * 1024
# Never part of what is staged or hashed: how the evidence was made, and what Python leaves.
NOT_STAGED = ('build.py', '__pycache__', '.gitkeep')
PLACEHOLDER = re.compile(r'\b(todo|lorem|fixme|tbd|xxx+)\b', re.I)
OPENS, CLOSES_AFTER = '16:30', 6
BOX_CPUS, BOX_MEMORY = 1.0, 1024       # what one cadet's whole box may reserve: compose_problems


class LabError(ValueError):
    """A lab does not meet its contract. The message lists every way it does not."""


def names():
    """Every lab in the tree, by directory name."""
    if not LABS.is_dir():
        return []
    return sorted(path.name for path in LABS.iterdir()
                  if path.is_dir() and (path / 'lab.yml').is_file())


def folder(lab):
    if not isinstance(lab, str) or not NAME.fullmatch(lab):
        raise LabError(f'{lab!r} is not a lab name: lowercase letters, digits and hyphens')
    return LABS / lab


def read(lab):
    """lab.yml as written, unchecked."""
    import yaml
    path = folder(lab) / 'lab.yml'
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise LabError(f'There is no lab called {lab}: {path} does not exist. '
                       'Labs that do: ' + (', '.join(names()) or 'none yet')) from None
    except (OSError, yaml.YAMLError) as exc:
        raise LabError(f'labs/{lab}/lab.yml could not be read: {exc}') from exc
    if not isinstance(data, dict):
        raise LabError(f'labs/{lab}/lab.yml must be a mapping')
    return data


def staged_files(lab):
    """Every file that belongs to the lab as staged, relative to its directory, sorted."""
    base = folder(lab)
    found = []
    for path in sorted(base.rglob('*')):
        relative = path.relative_to(base)
        if any(part in NOT_STAGED for part in relative.parts) or path.name.endswith('.pyc'):
            continue
        if path.is_symlink():
            raise LabError(f'labs/{lab}/{relative} is a symlink; a lab is regular files only')
        if path.is_file():
            found.append(relative)
    return found


def content_hash(lab):
    """One digest over everything a proof is a proof of.

    The manifest, the evidence, the target's sources, the checkers and the solver: change
    any of them and the lab that was proven is not the lab that would be staged.
    """
    digest = hashlib.sha256()
    base = folder(lab)
    for relative in staged_files(lab):
        digest.update(relative.as_posix().encode() + b'\0')
        digest.update(hashlib.sha256((base / relative).read_bytes()).digest())
    return digest.hexdigest()


def shape(value):
    """An answer the way the grader compares it: whitespace collapsed, case ignored."""
    return ' '.join(str(value).split()).casefold()


def problems(lab, data=None):
    """Every way a lab falls short of its contract, as a list of sentences. Empty is good."""
    found = []
    try:
        data = read(lab) if data is None else data
    except LabError as exc:
        return [str(exc)]
    base = folder(lab)

    def fail(where, message):
        found.append(f'{where}: {message}')

    def text(value, where, low, high, lines=False):
        if not isinstance(value, str) or len(value.strip()) < low:
            fail(where, f'needs at least {low} characters of text')
            return ''
        if len(value) > high:
            fail(where, f'{len(value)} characters is more than the {high} allowed')
        if not value.isascii():
            odd = sorted({c for c in value if not c.isascii()})[:6]
            fail(where, 'plain ASCII only, because it is read in a terminal: found '
                 + ' '.join(repr(c) for c in odd))
        if not lines and '\n' in value.strip():
            fail(where, 'one paragraph, no line breaks')
        hit = PLACEHOLDER.search(value)
        if hit:
            fail(where, f'placeholder text {hit.group(0)!r}; a draft line is read out loud')
        return value

    unknown = sorted(set(data) - {'title', 'summary', 'scenario', 'objectives', 'guide', 'tools',
                                  'target', 'opens', 'closes_after_days', 'tasks', 'deliverable',
                                  'solve_seconds', 'syllabus', 'artifacts'})
    if unknown:
        fail('lab.yml', 'unknown field(s): ' + ', '.join(unknown))
    text(data.get('title'), 'title', 8, 70)
    text(data.get('summary'), 'summary', 20, 160)
    text(data.get('scenario'), 'scenario', 60, 700)
    guide = text(data.get('guide'), 'guide', 400, 12000, lines=True)
    if data.get('syllabus') is not None:
        text(data.get('syllabus'), 'syllabus', 10, 300)
    objectives = data.get('objectives')
    if not isinstance(objectives, list) or not 3 <= len(objectives) <= 5:
        fail('objectives', 'three to five lines, each something a cadet can do afterwards')
    else:
        for index, line in enumerate(objectives, 1):
            text(line, f'objectives[{index}]', 10, 110)
    tools = data.get('tools')
    if not isinstance(tools, list) or not tools or not all(
            isinstance(tool, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,30}', tool) for tool in tools):
        fail('tools', 'list every program the guide and the hints tell a cadet to run, so the '
                      'image build can refuse to finish without one')
    else:
        for word in sorted(set(tools) & SHELL_WORDS):
            fail('tools', f'{word} is part of the shell, not a program on disk. The image build '
                          'looks every tool up on disk and would stop at this one')
    if 'opens' in data and not re.fullmatch(r'(1[6-9]|2[0-2]):[0-5]\d', str(data['opens'])):
        fail('opens', 'a clock time on the practice night, as 16:30')
    if 'closes_after_days' in data and not (isinstance(data['closes_after_days'], int)
                                            and 0 <= data['closes_after_days'] <= 30):
        fail('closes_after_days', 'a whole number of days, 0 to 30')
    if 'solve_seconds' in data and not (isinstance(data['solve_seconds'], int)
                                        and 30 <= data['solve_seconds'] <= 1800):
        fail('solve_seconds', 'how long the solver may take, 30 to 1800')

    for index, artifact in enumerate(data.get('artifacts') or [], 1):
        where = f'artifacts[{index}]'
        if not isinstance(artifact, dict) or set(artifact) != {'name', 'sha256', 'bytes', 'made_by'}:
            fail(where, 'needs exactly name, sha256, bytes and made_by')
            continue
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,60}', str(artifact['name'])):
            fail(where, 'name is a plain file name, as it will appear in the evidence directory')
        if not re.fullmatch(r'[0-9a-f]{64}', str(artifact['sha256'])):
            fail(where, 'sha256 is the 64 lowercase hex digits of the exact file')
        if not isinstance(artifact['bytes'], int) or not MAX_FILE < artifact['bytes'] <= 2 * 1024 ** 3:
            fail(where, 'bytes is its size; an artifact is larger than 10 MB (or it belongs in '
                        'files/) and no larger than 2 GB')
        made = str(artifact['made_by'])
        if not (base / made).is_file():
            fail(where, f'made_by names the script in this lab that makes it; {made} is not here')
        if (base / 'files' / str(artifact['name'])).exists():
            fail(where, f"files/{artifact['name']} is also in git; it is one or the other")
    if data.get('artifacts') is not None and not isinstance(data['artifacts'], list):
        fail('artifacts', 'a list')

    target = data.get('target') or {}
    profile = target.get('profile') if isinstance(target, dict) else None
    if profile not in ('none', 'personal'):
        fail('target.profile', 'none, or personal for a box of the cadet\'s own')
    if isinstance(target, dict) and set(target) - {'profile', 'ttl_minutes', 'hostname', 'network'}:
        fail('target', 'only profile, ttl_minutes, hostname and network; the box itself is '
                       'described by target/docker-compose.yml')
    if isinstance(target, dict) and target.get('network') not in (None, False, True):
        fail('target.network', 'true if the image needs the internet to build, and nothing else')
    compose = base / 'target/docker-compose.yml'
    if profile == 'personal':
        if not compose.is_file():
            fail('target', 'a personal target needs target/docker-compose.yml')
        else:
            found.extend(f'target/docker-compose.yml: {line}' for line in compose_problems(lab, compose))
    elif compose.exists():
        fail('target', 'target/docker-compose.yml is here and the profile is none')

    tasks = data.get('tasks')
    if not isinstance(tasks, list) or not 4 <= len(tasks) <= 20:
        fail('tasks', 'four to twenty of them')
        tasks = tasks if isinstance(tasks, list) else []
    accepted, graded, scripted = [], 0, 0
    for position, task in enumerate(tasks, 1):
        where = f'task {position}'
        if not isinstance(task, dict):
            fail(where, 'must be a mapping')
            continue
        if task.get('id') != position:
            fail(where, f'ids run 1, 2, 3 in order; this one says {task.get("id")!r}')
        extra = sorted(set(task) - {'id', 'title', 'text', 'tier', 'points', 'verify', 'answers',
                                    'answer_exact', 'flag_location', 'check', 'hint', 'solution'})
        if extra:
            fail(where, 'unknown field(s): ' + ', '.join(extra))
        text(task.get('title'), f'{where}.title', 3, 40)
        text(task.get('text'), f'{where}.text', 20, 300)
        if task.get('tier') not in TIERS:
            fail(where, 'tier is all for the core every cadet finishes, or stretch')
        if not isinstance(task.get('points'), int) or not 5 <= task['points'] <= 100:
            fail(where, 'points is a whole number from 5 to 100')
        verify = task.get('verify')
        if verify not in VERIFIERS:
            fail(where, 'verify is answer, flag, script or manual')
        if 'hint' in task:
            text(task['hint'], f'{where}.hint', 10, 320)
        if 'solution' in task:
            text(task['solution'], f'{where}.solution', 10, 600, lines=True)
        elif verify != 'manual':
            fail(where, 'say in `solution` how it is done; that line is the lead\'s key')
        if verify == 'answer':
            graded += 1
            answers = task.get('answers')
            if not isinstance(answers, list) or not 1 <= len(answers) <= 8 or not all(
                    isinstance(answer, (str, int)) and 1 <= len(str(answer)) <= 120 for answer in answers):
                fail(where, 'answers is one to eight accepted answers, each up to 120 characters')
            else:
                accepted += [(position, str(answer)) for answer in answers]
        elif 'answers' in task or 'answer_exact' in task:
            fail(where, 'answers belong to a task verified by answer')
        if verify == 'flag':
            graded += 1
            location = str(task.get('flag_location') or '')
            if profile != 'personal':
                fail(where, 'a flag is planted in a box of the cadet\'s own; this lab has none')
            if not location.startswith('/') or '..' in location.split('/') or '\n' in location:
                fail(where, 'flag_location is an absolute path inside the target')
        elif 'flag_location' in task:
            fail(where, 'flag_location belongs to a task verified by flag')
        if verify == 'script':
            graded += 1
            scripted += 1
            check = str(task.get('check') or '')
            if not re.fullmatch(r'checks/[A-Za-z0-9][A-Za-z0-9._-]{0,60}', check) or not (base / check).is_file():
                fail(where, 'check names a checker under checks/ that exists')
        elif 'check' in task:
            fail(where, 'check belongs to a task verified by script')
    core = [task for task in tasks if isinstance(task, dict) and task.get('tier') == 'all']
    if tasks and (not isinstance(tasks[0], dict) or tasks[0].get('tier') != 'all'):
        fail('tasks', 'the first task is core: it is the one everybody starts on')
    if len(core) < 3:
        fail('tasks', 'at least three core tasks, so "finished the core" means something')
    if any(isinstance(task, dict) and task.get('verify') == 'manual' and task.get('tier') == 'all'
           for task in tasks):
        fail('tasks', 'a core task is graded by the range, not signed off by hand: a hand-in '
                      'that waits for a person is how the fall\'s queue went unread')

    # What a cadet reads must not hand them an answer. Short answers and ordinary words are
    # let through, because "tcp" and "80" turn up in any honest paragraph about a network.
    shown = '\n'.join([guide] + [str(task.get(key, '')) for task in tasks if isinstance(task, dict)
                                 for key in ('text', 'hint', 'title')]
                      + [str(data.get(key, '')) for key in ('scenario', 'summary')])
    shown = shape(shown)
    for position, answer in accepted:
        wanted = shape(answer)
        if len(wanted) >= 6 and re.search(r'(?<![a-z0-9])' + re.escape(wanted) + r'(?![a-z0-9])', shown):
            fail(f'task {position}', f'the accepted answer {answer!r} is printed in the guide, the '
                                     'scenario or a task, where every cadet reads it')

    if graded and not (base / 'solve.sh').is_file():
        fail('solve.sh', 'missing. A lab is proven by solving it, so it ships with its solver')
    if scripted and not (base / 'break.sh').is_file():
        fail('break.sh', 'missing. A script checker has to be shown work it must refuse')
    if not (base / 'KEY.md').is_file():
        fail('KEY.md', 'missing. The lead needs one page: how the night runs and where it sticks')
    size = 0
    try:
        for relative in staged_files(lab):
            bytes_here = (base / relative).stat().st_size
            size += bytes_here
            if bytes_here > MAX_FILE:
                fail(str(relative), f'{bytes_here // 1048576} MB; a staged file is 10 MB at most')
    except LabError as exc:
        found.append(str(exc))
    if size > MAX_LAB:
        fail('files', f'{size // 1048576} MB in all; a lab is 60 MB at most')
    return found


def compose_problems(lab, path):
    """What is wrong with a lab's target description, beyond what the runner itself refuses."""
    import yaml
    out = []
    try:
        compose = yaml.safe_load(path.read_text())
        services = compose['services']
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        return [f'not a compose file with services: {exc}']
    for name, service in services.items():
        image = str((service or {}).get('image') or '')
        # The one namespace the runner takes without a digest, and inside it a prefix no
        # catalogue box uses, so a lab can never be handed another lab's image by a typo.
        if not image.startswith(f'c3t-exercise/lab-{lab}-') or not image.endswith(':local'):
            out.append(f'{name}: image must be c3t-exercise/lab-{lab}-<service>:local, not {image!r}')
        build = (service or {}).get('build')
        if not isinstance(build, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,30}', build):
            out.append(f'{name}: build names the directory under target/ its Dockerfile is in')
        elif not (path.parent / build / 'Dockerfile').is_file():
            out.append(f'{name}: target/{build}/Dockerfile does not exist')
        elif 'HEALTHCHECK' not in (path.parent / build / 'Dockerfile').read_text():
            # The runner waits for a healthy box before it says one is ready. Without a
            # check "ready" means the process started, not that anything is listening, and
            # a cadet's first scan - or the proof's - sees half the box.
            out.append(f'{name}: target/{build}/Dockerfile needs a HEALTHCHECK that passes only once '
                       'every port is listening')

    # One lab for everyone means everyone's box at once. The runner reserves what a box asks
    # for, for every box that is up, against a ceiling for the whole range (32 CPUs, 32 GB),
    # and refuses the start that would cross it: the thirtieth person in the room is told the
    # range is full. What a service does not say, the runner takes as 1 CPU and 512 MB.
    def megabytes(text):
        size = re.fullmatch(r'(\d+)([mg])', str(text).strip().lower())
        return int(size.group(1)) * (1024 if size.group(2) == 'g' else 1) if size else 512
    try:
        cpus = sum(float((service or {}).get('cpus', 1)) for service in services.values())
    except (TypeError, ValueError):
        cpus = 0.0                                          # the runner refuses that itself
    memory = sum(megabytes((service or {}).get('mem_limit', '512m')) for service in services.values())
    if cpus > BOX_CPUS + 1e-9 or memory > BOX_MEMORY:
        out.append(f'the box asks for {cpus:g} CPUs and {memory} MB across its services. Thirty people '
                   f'start one in the same minute, and the range has room for {BOX_CPUS:g} CPU and '
                   f'{BOX_MEMORY} MB each: set cpus and mem_limit on every service to fit')
    return out


def load(lab):
    """A lab that meets its contract, or LabError saying every way it does not."""
    data = read(lab)
    found = problems(lab, data)
    if found:
        raise LabError(f'labs/{lab} does not hold up:\n  ' + '\n  '.join(found))
    return data


def artifact_path(lab, name):
    """Where a lab's large evidence lives, relative to the range's artifact store."""
    return f'labs/{lab}/{name}'


def window(day, data, zone=None):
    """(opens, closes) for a lab on one practice date, as timestamps with their offset."""
    from zoneinfo import ZoneInfo
    zone = zone or ZoneInfo(os.environ.get('C3T_TIMEZONE', 'America/New_York'))
    hour, minute = (int(part) for part in str(data.get('opens', OPENS)).split(':'))
    opens = dt.datetime.combine(day, dt.time(hour, minute), zone)
    closes = dt.datetime.combine(day + dt.timedelta(days=int(data.get('closes_after_days', CLOSES_AFTER))),
                                 dt.time(23, 59), zone)
    return opens.isoformat(), closes.isoformat()


def definition(lab, practice_id, day, lesson, lead=None, data=None, source_commit=None, opens=None,
               closes=None):
    """The exercise the range stages: this lab, bound to one practice on one date.

    `opens` and `closes` override the calendar's own, which is how a proof opens a lab right
    now without pretending tonight is its night.
    """
    data = load(lab) if data is None else data
    if isinstance(day, str):
        day = dt.date.fromisoformat(day)
    bound = window(day, data)
    target = {'profile': data['target']['profile'],
              'ttl_minutes': int(data['target'].get('ttl_minutes', 130))}
    if target['profile'] == 'personal':
        target['compose'] = 'targets/docker-compose.yml'
        if data['target'].get('hostname'):
            target['hostname'] = data['target']['hostname']
    tasks = []
    for task in data['tasks']:
        staged = {key: task[key] for key in ('id', 'title', 'text', 'tier', 'verify', 'points')}
        for key in ('answers', 'answer_exact', 'flag_location', 'check', 'hint'):
            if key in task:
                staged[key] = [str(answer) for answer in task[key]] if key == 'answers' else task[key]
        tasks.append(staged)
    made = {
        'id': practice_id, 'date': day.isoformat(), 'lesson': lesson, 'lead': lead,
        'title': data['title'], 'summary': data['summary'], 'scenario': ' '.join(data['scenario'].split()),
        'deliverable': data.get('deliverable') or 'Every core task handed in with c3t submit before you leave.',
        'objectives': list(data['objectives']), 'guide': data['guide'], 'tools': list(data['tools']),
        'mode': 'practice', 'opens': opens or bound[0], 'closes': closes or bound[1], 'draft': False,
        'target': target, 'tasks': tasks, 'origin': 'lab', 'lab': lab, 'content': content_hash(lab),
        'has_files': bool(data.get('artifacts')) or (
            any((folder(lab) / 'files').glob('*')) if (folder(lab) / 'files').is_dir() else False),
    }
    if data.get('artifacts'):
        # The runner's own word for evidence held outside the exercise tree: it checks the
        # digest and links the one copy into every cadet's evidence directory.
        made['files'] = [{'name': artifact['name'], 'path': artifact_path(lab, artifact['name']),
                          'sha256': artifact['sha256']} for artifact in data['artifacts']]
    if source_commit:
        made['source_commit'] = source_commit
    return made


def key_text(lab, data, made):
    """offline/README.md: the lead's sheet, then the key, task by task.

    This is what `sudo c3tctl key` prints. It carries every accepted answer, so it is staged
    where only root reads it and is never mounted in a workspace.
    """
    lines = [f"# {data['title']}", '', f"Lab: {lab}   Practice: {made['id']}   Date: {made['date']}", '']
    sheet = folder(lab) / 'KEY.md'
    lines += [sheet.read_text(encoding='utf-8').rstrip('\n'), '', '## The key, task by task', '']
    for task in data['tasks']:
        lines.append(f"### {task['id']}. {task['title']}   ({'core' if task['tier'] == 'all' else 'stretch'}, "
                     f"{task['points']} points, {task['verify']})")
        lines.append('')
        lines.append(' '.join(task['text'].split()))
        lines.append('')
        if task['verify'] == 'answer':
            lines.append('Accepted: ' + ' | '.join(str(answer) for answer in task['answers'])
                         + ('   (compared exactly)' if task.get('answer_exact') else ''))
        elif task['verify'] == 'flag':
            lines.append(f"A flag of the cadet's own, planted at {task['flag_location']} in their box. "
                         'The range computes it; nobody is handed it.')
        elif task['verify'] == 'script':
            lines.append(f"Checked by {task['check']}: c3t check {task['id']}")
        else:
            lines.append('Signed off by a person: c3t review')
        if task.get('solution'):
            lines += ['', 'How: ' + task['solution'].strip()]
        if task.get('hint'):
            lines += ['', 'The hint a cadet can take: ' + task['hint']]
        lines.append('')
    return '\n'.join(lines).rstrip('\n') + '\n'


def write_tree(lab, made, destination, data=None):
    """Lay a lab out as the exercise tree the runner reads. `destination` must not exist."""
    import yaml
    data = load(lab) if data is None else data
    base, destination = folder(lab), Path(destination)
    destination.mkdir(parents=True)
    (destination / 'exercise.yml').write_text(
        '# Staged from labs/%s by the platform. Edit the lab, not this file.\n' % lab
        + yaml.safe_dump(made, sort_keys=False, allow_unicode=False, width=110), encoding='utf-8')
    for part, name in (('files', 'files'), ('target', 'targets'), ('checks', 'checks')):
        if (base / part).is_dir():
            shutil.copytree(base / part, destination / name, symlinks=False,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.gitkeep'))
    (destination / 'offline').mkdir()
    (destination / 'offline/README.md').write_text(key_text(lab, data, made), encoding='utf-8')
    return destination


def nights():
    """Every lab night on the calendar as it stands, with the lab it names."""
    import schedule
    return [day for day in schedule.DAYS if day.get('kind') == 'lab']


def describe(lab):
    data = load(lab)
    core = sum(1 for task in data['tasks'] if task['tier'] == 'all')
    points = sum(task['points'] for task in data['tasks'])
    by = {}
    for task in data['tasks']:
        by[task['verify']] = by.get(task['verify'], 0) + 1
    return (f"{len(data['tasks'])} tasks ({core} core), {points} points, "
            + ', '.join(f'{count} by {verify}' for verify, count in sorted(by.items()))
            + f"; target {data['target']['profile']}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        bad = 0
        for lab in argv:
            found = problems(lab)
            for line in found:
                print(f'  FAIL  labs/{lab}: {line}')
            if not found:
                print(f'  ok    labs/{lab}: {describe(lab)}')
            bad += bool(found)
        return int(bool(bad))
    planned, failures, waiting = nights(), 0, 0
    wanted = {day['lab'] for day in planned}
    for day in planned:
        lab = day['lab']
        if lab not in names():
            waiting += 1
            print(f"  --    {day['date']}  {day['topic']:<28} labs/{lab} is not written yet")
            continue
        found = problems(lab)
        if found:
            failures += 1
            print(f"  FAIL  {day['date']}  {day['topic']:<28} labs/{lab}")
            for line in found:
                print(f'          {line}')
        else:
            print(f"  ok    {day['date']}  {day['topic']:<28} {describe(lab)}")
    for lab in names():
        if lab not in wanted:
            found = problems(lab)
            failures += bool(found)
            print(f"  {'FAIL' if found else 'ok  '}  (no night)  labs/{lab}" + ''.join(f'\n          {l}' for l in found))
    print(f'\n{len(planned)} lab night(s): {len(planned) - waiting - failures} ready, '
          f'{waiting} not written yet, {failures} failing.')
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
