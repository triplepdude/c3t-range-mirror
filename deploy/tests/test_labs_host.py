"""Proving and staging a lab, with the runner, Docker and the API replaced at their edges."""
import argparse
import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'deploy'))
sys.path.insert(0, str(ROOT / 'deploy/host'))

import labtools                                                     # noqa: E402
from runner.service import flag_for                                 # noqa: E402


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


labs = module('host_labs_tests', ROOT / 'deploy/host/labs.py')

GUIDE = '## What this is\n\n' + 'A paragraph that teaches something worth an evening. ' * 9 + '\n'
LAB = {
    'title': 'A lab for the host tests', 'summary': 'Long enough to sit in a listing and say something.',
    'scenario': 'A box of your own is up and somebody wants to know what it is running tonight.',
    'objectives': ['Scan a box of your own', 'Take a flag from it', 'Save what you found'],
    'guide': GUIDE, 'tools': ['nmap'], 'target': {'profile': 'personal'},
    'tasks': [
        {'id': 1, 'title': 'Port', 'text': 'Name the port the service answers on.', 'tier': 'all', 'points': 10,
         'verify': 'answer', 'answers': ['4747'], 'solution': 'nmap -p- finds it'},
        {'id': 2, 'title': 'Flag', 'text': 'Fetch the flag the service hands out.', 'tier': 'all', 'points': 10,
         'verify': 'flag', 'flag_location': '/opt/lab/flag', 'solution': 'curl the flag page'},
        {'id': 3, 'title': 'Word', 'text': 'Hand in the word on the front page.', 'tier': 'all', 'points': 10,
         'verify': 'answer', 'answers': ['ironbridge'], 'solution': 'curl the front page'},
        {'id': 4, 'title': 'Keep', 'text': 'Save the scan where the checker reads it.', 'tier': 'stretch',
         'points': 20, 'verify': 'script', 'check': 'checks/scan.sh', 'solution': 'nmap into the file'},
    ],
}
IMAGE = 'c3t-exercise/lab-demo-lab-box:local'


class Range:
    """A range with one lab in it, and a runner that does what it is told to."""

    def __init__(self, test):
        self.test = test
        self.base = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, self.base, True)
        # labtools is one module for the whole test run, and tools() below points it at this
        # range's own tree. Put it back, or every test after this one looks for its labs in
        # a directory that has been deleted.
        test.addCleanup(setattr, labtools, 'LABS', labtools.LABS)
        self.tree, self.data, self.config = self.base / 'labs', self.base / 'srv', self.base / 'etc'
        lab = self.tree / 'demo-lab'
        (lab / 'files').mkdir(parents=True)
        (lab / 'checks').mkdir()
        (lab / 'target/box').mkdir(parents=True)
        (lab / 'files/note.txt').write_text('evidence\n')
        (lab / 'checks/scan.sh').write_text('exit 0\n')
        (lab / 'target/box/Dockerfile').write_text(
            'ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\nHEALTHCHECK CMD ["test", "-f", "/tmp/ready"]\n')
        (lab / 'target/docker-compose.yml').write_text(yaml.safe_dump(
            {'services': {'box': {'image': IMAGE, 'build': 'box'}}}))
        for name in ('solve.sh', 'break.sh', 'KEY.md'):
            (lab / name).write_text('# ' + name + '\n')
        (lab / 'lab.yml').write_text(yaml.safe_dump(LAB, sort_keys=False))
        (self.data / 'workspaces/demo').mkdir(parents=True)
        (self.data / 'workspaces/demo/notes-from-before.txt').write_text('a cadet left this here\n')
        self.config.mkdir()
        (self.config / 'secret').write_bytes(b's' * 64)
        (self.config / 'compose.env').write_text('PYTHON_IMAGE=python@sha256:' + 'a' * 64 + '\n')
        self.images = {labs.WORKSPACE_IMAGE: 'sha256:workspace-one', IMAGE: 'sha256:box-one'}
        self.calls, self.docker_calls = [], []
        self.solver = {1: '4747', 3: 'IronBridge'}       # what solve.sh "finds"; the flag is added
        self.finds_flag = True
        self.verify = iter([])                           # answers to /verify, in order
        self.refuse_start = None
        self.live = None
        self.calendar = [{'date': '2027-01-07', 'id': 'sp27-demo', 'kind': 'lab', 'topic': 'Demo Night',
                          'lab': 'demo-lab', 'leader': None}]

    def tools(self):
        labtools.LABS = self.tree
        return labtools

    def docker(self, *args, check=True, timeout=600, input_data=None):
        self.docker_calls.append([str(arg) for arg in args])
        out = ''
        if args[:2] == ('image', 'inspect'):
            found = self.images.get(str(args[-1]))
            return types.SimpleNamespace(returncode=0 if found else 1, stdout=(found or '') + '\n', stderr='')
        if args[0] == 'build':
            self.images[IMAGE] = self.images.get(IMAGE) or 'sha256:box-one'
        return types.SimpleNamespace(returncode=0, stdout=out, stderr='')

    def request(self, path, data=None, runner=False):
        self.calls.append((path, data))
        if path == '/start':
            if self.refuse_start:
                raise RuntimeError(self.refuse_start)
            return {'workspace': 'c3t-ws-demo', 'target_ip': '172.24.26.20'}
        if path == '/verify':
            return next(self.verify)
        return {}

    def in_workspace(self, workspace, who, script, environment, seconds):
        self.ran = getattr(self, 'ran', []) + [script.strip().splitlines()[0]]
        answers = self.data / 'workspaces/demo/.c3t-proof/answers'
        answers.mkdir(parents=True, exist_ok=True)
        if 'solve.sh' in script:
            # A checked task is solved by leaving work in the home directory.
            (self.data / 'workspaces/demo/range-check').mkdir(exist_ok=True)
            (self.data / 'workspaces/demo/range-check/scan.txt').write_text('80/tcp open\n')
            found = dict(self.solver)
            if self.finds_flag:
                found[2] = flag_for(b's' * 64, 'demo', environment['C3T_LAB'], 2)
            for number, value in found.items():
                (answers / str(number)).write_text(value + '\n')
        return 0, ''

    @contextlib.contextmanager
    def running(self):
        admin = types.SimpleNamespace(practice_in_progress=lambda: self.live, KEY_ROLES={'xo', 'cic'},
                                      caller=lambda: ('root', set(), False))
        reschedule = types.SimpleNamespace(calendar=lambda: (self.calendar, [], [], []))
        with contextlib.ExitStack() as stack:
            for name, value in (('tools', self.tools), ('docker', self.docker), ('request', self.request),
                                ('in_workspace', self.in_workspace), ('DATA', self.data),
                                ('STAGED', self.data / 'exercises/exercises'),
                                ('PROOFS', self.data / 'lab-proofs.json'), ('CONFIG_DIR', self.config),
                                ('SOURCE', ROOT), ('REHEARSING', None),
                                ('one_at_a_time', contextlib.nullcontext),
                                ('account', lambda: {'uid': 'demo', 'index': 26, 'unix_uid': 2026,
                                                     'unix_gid': 2026, 'section': 'red', 'active': True})):
                stack.enter_context(patch.object(labs, name, value))
            stack.enter_context(patch.dict(sys.modules, {'admin': admin, 'reschedule': reschedule}))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            yield

    def prove(self, **options):
        with self.running():
            return labs.prove('demo-lab', say=lambda line: None, **options)

    def paths(self, name=None):
        return [path for path, _ in self.calls if name is None or path == name]


class ProvingALab(unittest.TestCase):
    def setUp(self):
        self.range = Range(self)
        self.range.verify = iter([{'accepted': True, 'error': False, 'evidence': 'ok'},
                                  {'accepted': False, 'error': False, 'evidence': 'refused, as it should be'}])

    def test_a_lab_that_solves_gets_a_receipt_for_exactly_what_was_proven(self):
        receipt = self.range.prove()
        self.assertEqual(receipt['content'], self.range.tools().content_hash('demo-lab'))
        self.assertEqual(receipt['workspace_image'], 'sha256:workspace-one')
        self.assertEqual(receipt['images'], {IMAGE: 'sha256:box-one'})
        self.assertEqual([row['task'] for row in receipt['tasks']], [1, 2, 3, 4])
        saved = json.loads((self.range.data / 'lab-proofs.json').read_text())
        self.assertEqual(saved['demo-lab']['content'], receipt['content'])
        with self.range.running():
            self.assertIsNone(labs.stale('demo-lab'))

    def test_it_is_stood_up_the_way_a_cadet_gets_it_then_taken_down(self):
        self.range.prove()
        order = self.range.paths()
        self.assertEqual([path for path in order if path in ('/stage', '/start')], ['/stage', '/start'])
        start = next(data for path, data in self.range.calls if path == '/start')
        self.assertEqual((start['uid'], start['exercise']), ('demo', {'id': 'proof-demo-lab'}))
        self.assertEqual(self.range.ran, ['# solve.sh', '# break.sh'], 'solved, then shown work to refuse')
        self.assertEqual(order[-1], '/teardown')
        self.assertFalse((self.range.data / 'exercises/exercises/proof-demo-lab').exists())
        self.assertFalse((self.range.data / 'workspaces/demo/.c3t-proof').exists())
        # The next person handed the demo account must not find a finished task in it,
        # and must still find what was theirs before the proof began.
        self.assertEqual(sorted(path.name for path in (self.range.data / 'workspaces/demo').iterdir()),
                         ['notes-from-before.txt'])
        self.assertNotIn('/internal/exercises', order, 'a proof writes nothing to the database')

    def test_an_answer_is_judged_the_way_a_cadets_is(self):
        # Capitals and spacing do not matter, exactly as for `c3t submit`.
        self.range.solver = {1: ' 4747 ', 3: 'IRONBRIDGE'}
        self.range.prove()

    def failing(self, expected):
        with self.assertRaisesRegex(labs.ProofFailed, expected):
            self.range.prove()
        self.assertFalse((self.range.data / 'lab-proofs.json').exists(), 'no receipt for a lab that failed')
        self.assertEqual(self.range.paths()[-1], '/teardown', 'it is taken down whether or not it passed')

    def test_a_wrong_answer_from_the_solver_fails_and_says_what_it_found(self):
        self.range.solver = {1: '8080', 3: 'ironbridge'}
        self.failing(r"task 1: the solver found '8080', and the lab accepts 4747")

    def test_a_task_the_solver_did_not_reach_fails(self):
        self.range.solver = {1: '4747'}
        self.failing('task 3: solve.sh handed nothing in')

    def test_a_flag_that_is_not_this_accounts_fails(self):
        self.range.finds_flag = False
        answers = self.range.data / 'workspaces/demo/.c3t-proof/answers'
        answers.mkdir(parents=True)
        self.range.solver = {1: '4747', 2: flag_for(b's' * 64, 'somebody.else', 'proof-demo-lab', 2),
                             3: 'ironbridge'}
        self.failing('task 2: .* not the flag planted for this account')

    def test_a_checker_that_refuses_good_work_fails(self):
        self.range.verify = iter([{'accepted': False, 'error': False, 'evidence': 'no scan.txt'}])
        self.failing("task 4: its checker refused the solver's work: no scan.txt")

    def test_a_checker_that_accepts_bad_work_fails(self):
        self.range.verify = iter([{'accepted': True, 'error': False, 'evidence': 'ok'},
                                  {'accepted': True, 'error': False, 'evidence': 'ok'}])
        self.failing('task 4: its checker did not cleanly refuse known-bad work')

    def test_a_checker_that_errors_on_bad_work_is_not_a_refusal(self):
        self.range.verify = iter([{'accepted': True, 'error': False, 'evidence': 'ok'},
                                  {'accepted': False, 'error': True, 'evidence': 'exit 2'}])
        self.failing('did not cleanly refuse')

    def test_a_runner_that_will_not_stand_it_up_is_a_failed_proof(self):
        self.range.refuse_start = '/start: HTTP 400: One personal target per account can run at a time'
        self.failing('the runner would not stand it up: .*One personal target')

    def test_it_does_not_run_under_cadets_who_may_be_using_the_demo_account(self):
        self.range.live = {'id': 'sp27-demo', 'lesson': 'Demo Night'}
        with self.assertRaisesRegex(ValueError, 'A practice is in progress \\(Demo Night\\)'):
            self.range.prove()
        self.assertEqual(self.range.calls, [])
        self.range.prove(during_practice=True)

    def test_a_lab_that_breaks_its_contract_is_not_even_stood_up(self):
        broken = dict(LAB, tools=[])
        (self.range.tree / 'demo-lab/lab.yml').write_text(yaml.safe_dump(broken, sort_keys=False))
        with self.assertRaises(labs.ProofFailed):
            self.range.prove()
        self.assertEqual(self.range.calls, [])


class AProofStandsUntilSomethingChanges(unittest.TestCase):
    def setUp(self):
        self.range = Range(self)
        self.range.verify = iter([{'accepted': True, 'error': False}, {'accepted': False, 'error': False}])
        with self.range.running():
            self.assertEqual(labs.stale('demo-lab'), 'it has never been proven on this range')
        self.range.prove()

    def why(self):
        with self.range.running():
            return labs.stale('demo-lab')

    def test_the_lab_changing(self):
        (self.range.tree / 'demo-lab/files/note.txt').write_text('different evidence\n')
        self.assertEqual(self.why(), 'the lab has changed since it was proven')

    def test_the_workspace_image_being_rebuilt(self):
        self.range.images[labs.WORKSPACE_IMAGE] = 'sha256:workspace-two'
        self.assertEqual(self.why(), 'the workspace image has been rebuilt since it was proven')

    def test_its_own_box_being_rebuilt_or_lost(self):
        self.range.images[IMAGE] = 'sha256:box-two'
        self.assertIn('is not the one that was proven', self.why())
        del self.range.images[IMAGE]
        self.assertIn('is not the one that was proven', self.why())


class StagingALabNight(unittest.TestCase):
    def setUp(self):
        self.range = Range(self)
        self.range.verify = iter([{'accepted': True, 'error': False}, {'accepted': False, 'error': False}] * 4)
        self.staged = self.range.data / 'exercises/exercises/sp27-demo'

    def stage(self, day='2027-01-07'):
        with self.range.running():
            return labs.stage(dt.date.fromisoformat(day), say=lambda line: None)

    def test_an_unproven_lab_is_proven_first_and_then_staged_for_its_night(self):
        self.assertEqual(self.stage(), ['sp27-demo'])
        order = [path for path in self.range.paths() if path != '/verify']
        self.assertEqual(order, ['/teardown', '/stage', '/start', '/teardown',      # the proof
                                 '/internal/exercises', '/stage'])                   # then the night
        manifest = yaml.safe_load((self.staged / 'exercise.yml').read_text())
        self.assertEqual((manifest['id'], manifest['date'], manifest['lesson']),
                         ('sp27-demo', '2027-01-07', 'Demo Night'))
        self.assertEqual(manifest['opens'], '2027-01-07T16:30:00-05:00')
        self.assertTrue((self.staged / 'targets/docker-compose.yml').is_file())
        self.assertTrue((self.staged / 'files/note.txt').is_file())
        self.assertIn('Accepted: 4747', (self.staged / 'offline/README.md').read_text())
        bundle = self.range.data / 'offline/sp27-demo.tar.gz'
        self.assertEqual(bundle.stat().st_mode & 0o777, 0o600, 'it holds every accepted answer')

    def test_a_lab_already_proven_is_staged_without_being_proven_again(self):
        self.stage()
        self.range.calls.clear()
        self.stage()
        self.assertEqual(self.range.paths(), ['/internal/exercises', '/stage'])

    def test_the_api_is_asked_before_a_file_moves(self):
        self.stage()
        before = (self.staged / 'exercise.yml').read_text()
        (self.range.tree / 'demo-lab/files/note.txt').write_text('changed after cadets started\n')

        answer = self.range.request

        def refusing(path, data=None, runner=False):
            if path == '/internal/exercises':
                raise RuntimeError('HTTP 409: A used or assessment exercise is immutable.')
            return answer(path, data, runner)
        with patch.object(self.range, 'request', refusing), self.assertRaisesRegex(ValueError, 'immutable'):
            self.stage()
        self.assertEqual((self.staged / 'exercise.yml').read_text(), before)
        self.assertEqual((self.staged / 'files/note.txt').read_text(), 'evidence\n')

    def test_a_lab_that_cannot_be_proven_is_not_staged_and_says_why(self):
        self.range.solver = {1: 'wrong', 3: 'ironbridge'}
        with self.assertRaisesRegex(ValueError, 'not staged for 2027-01-07:\n  Demo Night \\(demo-lab\\): task 1'):
            self.stage()
        self.assertFalse(self.staged.exists())
        self.assertNotIn('/internal/exercises', self.range.paths())

    def test_a_night_that_is_not_a_lab_night_stages_nothing(self):
        self.assertEqual(self.stage('2027-01-08'), [])
        self.assertEqual(self.range.calls, [])

    def test_a_moved_night_is_staged_for_the_date_the_calendar_has_now(self):
        self.range.calendar[0]['date'] = '2027-01-08'
        self.assertEqual(self.stage('2027-01-07'), [])
        self.assertEqual(self.stage('2027-01-08'), ['sp27-demo'])
        self.assertEqual(yaml.safe_load((self.staged / 'exercise.yml').read_text())['date'], '2027-01-08')


class WhatTheDoctorIsTold(unittest.TestCase):
    def setUp(self):
        self.range = Range(self)
        self.range.verify = iter([{'accepted': True, 'error': False}, {'accepted': False, 'error': False}] * 2)

    def ready(self, today):
        with self.range.running():
            return labs.readiness(dt.date.fromisoformat(today))

    def test_a_lab_weeks_away_is_a_note_and_a_lab_this_week_is_a_failure(self):
        self.assertIn('it has never been proven', self.ready('2026-12-10'))
        with self.assertRaisesRegex(ValueError, 'in 3 days.*sudo c3tctl lab prove demo-lab'):
            self.ready('2027-01-04')

    def test_a_proven_lab_says_so_and_says_when_it_is_staged(self):
        self.range.prove()
        self.assertRegex(self.ready('2027-01-04'), 'proven on this range, staged at 0300 the night before')
        with self.assertRaisesRegex(ValueError, 'tonight.*it is not staged; sudo c3tctl deploy --date 2027-01-07'):
            self.ready('2027-01-07')
        with self.range.running():
            labs.stage(dt.date(2027, 1, 7), say=lambda line: None)
        self.assertRegex(self.ready('2027-01-07'), 'tonight\\): proven on this range, staged')

    def test_a_lab_that_is_not_written_is_named(self):
        self.range.calendar[0]['lab'] = 'not-written-yet'
        with self.assertRaisesRegex(ValueError, 'labs/not-written-yet is not written'):
            self.ready('2027-01-04')

    def test_after_the_last_lab_night_there_is_nothing_to_check(self):
        self.assertEqual(self.ready('2027-06-01'), 'no lab night left this season')


class EvidenceTheRangeHolds(unittest.TestCase):
    """A lab that names a large evidence file is not ready until this range has that file."""

    def setUp(self):
        self.range = Range(self)
        self.image = self.range.base / 'server.mem'
        self.image.write_bytes(b'memory ' * 2000)
        import hashlib
        self.artifact = {'name': 'server.mem', 'sha256': hashlib.sha256(self.image.read_bytes()).hexdigest(),
                         'bytes': 500 * 1024 * 1024, 'made_by': 'solve.sh'}
        (self.range.tree / 'demo-lab/lab.yml').write_text(yaml.safe_dump(
            dict(LAB, artifacts=[self.artifact]), sort_keys=False))
        self.held = self.range.data / 'artifacts/labs/demo-lab/server.mem'

    def test_without_the_file_the_lab_is_not_proven_and_says_how_to_get_it(self):
        with self.range.running():
            why = labs.stale('demo-lab')
        self.assertIn('server.mem is not on this range', why)
        self.assertIn('sudo c3tctl lab evidence demo-lab FILE', why)
        with self.assertRaisesRegex(labs.ProofFailed, 'is not on this range'):
            self.range.prove()
        self.assertNotIn('/start', self.range.paths(), 'nothing is stood up for a lab with no evidence')

    def test_only_the_exact_file_is_put_in_place(self):
        wrong = self.range.base / 'other' / 'server.mem'
        wrong.parent.mkdir()
        wrong.write_bytes(b'a different image')
        with self.range.running():
            with self.assertRaisesRegex(ValueError, 'is not the file the lab was written against'):
                labs.install_evidence('demo-lab', wrong)
            with self.assertRaisesRegex(ValueError, 'names no evidence file called notes.txt'):
                labs.install_evidence('demo-lab', self.range.base / 'notes.txt')
            self.assertFalse(self.held.exists())
            labs.install_evidence('demo-lab', self.image)
        self.assertEqual(self.held.read_bytes(), self.image.read_bytes())
        self.assertEqual(self.held.stat().st_mode & 0o777, 0o644, 'a workspace runs as the cadet')

    def test_a_file_of_the_wrong_size_is_said_to_be_the_wrong_size(self):
        with self.range.running():
            labs.install_evidence('demo-lab', self.image)
            self.assertIn('bytes here and the lab expects', labs.stale('demo-lab'))


class TheLeadsSheet(unittest.TestCase):
    """`lab key` weeks ahead: headed with the night the calendar gives the lab."""

    def printed(self, range_, lab='demo-lab'):
        out = io.StringIO()
        with range_.running(), contextlib.redirect_stdout(out):
            labs.main(argparse.Namespace(action='key', lab=lab))
        return out.getvalue()

    def test_it_names_the_labs_own_night_and_follows_it_when_the_night_moves(self):
        range_ = Range(self)
        sheet = self.printed(range_)
        self.assertIn('Practice: sp27-demo   Date: 2027-01-07', sheet)
        self.assertIn('## The key, task by task', sheet)
        range_.calendar[0]['date'] = '2027-01-08'               # the CIC moved the night
        self.assertIn('Practice: sp27-demo   Date: 2027-01-08', self.printed(range_))
        range_.calendar[0]['lab'] = 'another-lab'               # a lab no night uses yet
        self.assertIn('(not on the calendar) demo-lab', self.printed(range_))


class OneProofAtATime(unittest.TestCase):
    """Proofs share the demo account. A person is told the range is busy; a timer waits."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.lock = scratch.name + '/proof.lock'
        for name, value in (('LOCK', self.lock),):
            patcher = patch.object(labs, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_person_is_told_at_once_and_a_timer_stands_in_line(self):
        import threading
        import time
        nap = time.sleep                 # labs.time is this module: the stand-in must not call itself
        with labs.one_at_a_time():
            with self.assertRaisesRegex(ValueError, 'Another lab is being proven right now'):
                with labs.one_at_a_time():
                    self.fail('two proofs at once')
            # The same again with a moment to wait: still busy when the wait runs out.
            with patch.object(labs.time, 'sleep', lambda seconds: nap(0.01)):
                with self.assertRaisesRegex(ValueError, 'Another lab is being proven'):
                    with labs.one_at_a_time(wait=0.05):
                        self.fail('two proofs at once')
        held = labs.one_at_a_time()
        held.__enter__()
        threading.Timer(0.1, lambda: held.__exit__(None, None, None)).start()
        with patch.object(labs.time, 'sleep', lambda seconds: nap(0.02)):
            with labs.one_at_a_time(wait=5):
                pass                                    # the first one finished, and this one went

    def test_an_upgrade_and_the_night_before_wait_and_a_typed_proof_does_not(self):
        source = (ROOT / 'deploy/host/labs.py').read_text() + (ROOT / 'deploy/host/admin.py').read_text()
        self.assertIn("prove(lab, say=say, wait=UNATTENDED_WAIT)", source)                 # staging, at 0300
        self.assertIn("wait=labs.UNATTENDED_WAIT)", source)                                # an upgrade
        self.assertIn("wait=UNATTENDED_WAIT if getattr(args, 'all', False) else 0)", source)


class ASolverThatReadsItsStandardInput(unittest.TestCase):
    """ssh reads standard input without being asked. A solver must still run to its last line."""

    def test_it_is_not_handed_the_rest_of_itself_to_read(self):
        import subprocess
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)

        def docker(*args, check=True, timeout=600, input_data=None):
            command = list(args[args.index('/bin/bash'):])        # what the workspace is asked to run
            done = subprocess.run(command, input=input_data, capture_output=True, text=True, timeout=30,
                                  env={'PATH': os.environ['PATH'], 'TMPDIR': scratch.name,
                                       'C3T_ANSWERS': scratch.name + '/answers', 'C3T_WORK': scratch.name + '/work'})
            return types.SimpleNamespace(returncode=done.returncode, stdout=done.stdout, stderr=done.stderr)

        with patch.object(labs, 'docker', docker):
            status, output = labs.in_workspace('c3t-ws-demo', {'unix_uid': 2026, 'unix_gid': 2026},
                                               'cat > /dev/null\nanswer 1 "reached the end"\n', {}, 30)
        self.assertEqual(status, 0, output)
        self.assertIn('task 1: reached the end', output)
        self.assertEqual(Path(scratch.name, 'answers/1').read_text(), 'reached the end\n')


class ARehearsalFromACheckout(unittest.TestCase):
    def test_it_proves_the_working_copy_and_records_nothing(self):
        area = Range(self)
        area.verify = iter([{'accepted': True, 'error': False}, {'accepted': False, 'error': False}])
        said = []
        with area.running(), patch.object(labs, 'REHEARSING', area.base):
            labs.prove('demo-lab', say=said.append)
        self.assertFalse((area.data / 'lab-proofs.json').exists())
        self.assertIn('Not recorded', said[0])


if __name__ == '__main__':
    unittest.main()
