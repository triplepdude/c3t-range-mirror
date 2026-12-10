"""A lab's contract, and what the range stages from it."""
import copy
import datetime as dt
import hashlib
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'deploy'))
sys.path.insert(0, str(ROOT / 'labs'))

import labtools                                                     # noqa: E402
import schedule                                                     # noqa: E402

GUIDE = ('## What this is\n\n' + 'A paragraph that teaches something about reading a capture. ' * 8
         + '\n\n```\ntshark -r capture.pcap\n```\n')
LAB = {
    'title': 'A lab for the tests', 'summary': 'Short enough to sit in a listing, long enough to say something.',
    'scenario': 'Somebody has handed you a capture and wants to know what happened on the wire that night.',
    'objectives': ['Read a capture one packet to a line', 'Find the one name it asks for', 'Hand in what you found'],
    'guide': GUIDE, 'tools': ['tshark'], 'target': {'profile': 'none'},
    'tasks': [
        {'id': 1, 'title': 'First', 'text': 'Find the name the capture asks DNS for.', 'tier': 'all', 'points': 10,
         'verify': 'answer', 'answers': ['intranet.example'], 'hint': 'Look at the DNS packets only.',
         'solution': 'tshark -r capture.pcap -Y dns'},
        {'id': 2, 'title': 'Second', 'text': 'Count the packets in the capture.', 'tier': 'all', 'points': 10,
         'verify': 'answer', 'answers': ['16'], 'solution': 'capinfos -c'},
        {'id': 3, 'title': 'Third', 'text': 'Name the port the server answers on.', 'tier': 'all', 'points': 10,
         'verify': 'answer', 'answers': ['80'], 'solution': 'the SYN goes there'},
        {'id': 4, 'title': 'Fourth', 'text': 'Write the one-liner that prints every host.', 'tier': 'stretch',
         'points': 20, 'verify': 'script', 'check': 'checks/hosts.sh', 'solution': 'tshark -T fields'},
    ],
}


class ALabInATemporaryTree(unittest.TestCase):
    """A lab that holds up, somewhere the tests may break it."""

    def setUp(self):
        self.tree = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tree, True)
        patcher = patch.object(labtools, 'LABS', self.tree)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lab = self.tree / 'demo-lab'
        (self.lab / 'files').mkdir(parents=True)
        (self.lab / 'checks').mkdir()
        (self.lab / 'files/capture.pcap').write_bytes(b'\xd4\xc3\xb2\xa1' + b'\0' * 60)
        (self.lab / 'checks/hosts.sh').write_text('exit 0\n')
        for name in ('solve.sh', 'break.sh', 'KEY.md', 'build.py'):
            (self.lab / name).write_text('# ' + name + '\n')
        self.write(LAB)

    def write(self, data):
        (self.lab / 'lab.yml').write_text(yaml.safe_dump(data, sort_keys=False))

    def changed(self, **fields):
        data = copy.deepcopy(LAB)
        data.update(fields)
        return data

    def task(self, number, **fields):
        data = copy.deepcopy(LAB)
        data['tasks'][number - 1].update(fields)
        return data

    def problems(self, data):
        self.write(data)
        return labtools.problems('demo-lab')


class TheContract(ALabInATemporaryTree):
    def test_the_lab_the_others_break_holds_up(self):
        self.assertEqual(labtools.problems('demo-lab'), [])

    def test_each_thing_that_is_wrong_is_named(self):
        dropped = copy.deepcopy(LAB)
        dropped['tasks'][1]['id'] = 5
        for data, expected in (
                (self.changed(title='Tiny'), 'title'),
                (self.changed(guide='Too short to teach anything.'), 'guide'),
                (self.changed(guide=GUIDE + '\nSee the café notes.'), 'plain ASCII'),
                (self.changed(objectives=['one']), 'objectives'),
                (self.changed(tools=[]), 'tools'),
                (self.changed(tools=['tshark', 'cd']), 'cd is part of the shell'),
                (self.changed(extra='field'), 'unknown field'),
                (self.changed(opens='09:00'), 'opens'),
                (self.changed(summary='This summary still says TODO at the end of it.'), 'placeholder'),
                (dropped, 'ids run 1, 2, 3'),
                (self.task(1, tier='grey+'), 'tier is all'),
                (self.task(1, tier='stretch'), 'the first task is core'),
                (self.task(2, verify='manual'), 'a core task is graded by the range'),
                (self.task(2, answers=[]), 'answers is one to eight'),
                (self.task(2, verify='flag', flag_location='/opt/lab/flag'), 'this lab has none'),
                (self.task(4, check='checks/missing.sh'), 'check names a checker'),
                (self.task(4, check='../solve.sh'), 'check names a checker'),
                (self.task(3, points=0), 'points'),
                (self.task(3, text='Short.'), 'text'),
                (self.task(3, weight=3), 'unknown field'),
                (self.changed(target={'profile': 'shared'}), 'target.profile'),
                (self.changed(target={'profile': 'none', 'image': 'ubuntu'}), 'only profile'),
        ):
            with self.subTest(expected=expected):
                found = self.problems(data)
                self.assertTrue(any(expected in line for line in found), found)

    def test_a_graded_task_says_how_it_is_done(self):
        data = copy.deepcopy(LAB)
        del data['tasks'][0]['solution']
        self.assertTrue(any("lead's key" in line for line in self.problems(data)))

    def test_an_answer_printed_where_a_cadet_reads_is_refused(self):
        for where in ('guide', 'scenario'):
            with self.subTest(where=where):
                data = self.changed(**{where: LAB[where] + ' The server is INTRANET.example today.'})
                self.assertTrue(any("'intranet.example' is printed" in line for line in self.problems(data)))
        hinted = self.task(2, hint='It is the same place: intranet.example again.')
        self.assertTrue(any('is printed' in line for line in self.problems(hinted)))
        # A short answer is an ordinary word in an honest paragraph about a network.
        self.assertEqual(self.problems(self.changed(guide=GUIDE + '\nPort 80 is where web servers listen.')), [])

    def test_what_a_lab_has_to_ship_with(self):
        for name, expected in (('solve.sh', 'ships with its solver'), ('break.sh', 'must refuse'),
                               ('KEY.md', 'The lead needs one page')):
            with self.subTest(name=name):
                kept = (self.lab / name).read_text()
                (self.lab / name).unlink()
                self.assertTrue(any(expected in line for line in labtools.problems('demo-lab')))
                (self.lab / name).write_text(kept)

    def test_a_file_too_big_to_stage_and_a_symlink_are_refused(self):
        with patch.object(labtools, 'MAX_FILE', 32):
            self.assertTrue(any('capture.pcap' in line and '10 MB' in line for line in labtools.problems('demo-lab')))
        (self.lab / 'files/shortcut').symlink_to('/etc/passwd')
        self.assertTrue(any('symlink' in line for line in labtools.problems('demo-lab')))

    def test_a_box_is_named_for_its_lab_and_built_from_its_own_directory(self):
        data = self.changed(target={'profile': 'personal'})
        data['tasks'][1] = {'id': 2, 'title': 'Second', 'text': 'Take the flag from your own box.', 'tier': 'all',
                            'points': 10, 'verify': 'flag', 'flag_location': '/opt/lab/flag',
                            'solution': 'curl the flag page on the box'}
        self.assertTrue(any('needs target/docker-compose.yml' in line for line in self.problems(data)))
        (self.lab / 'target/box').mkdir(parents=True)
        (self.lab / 'target/box/Dockerfile').write_text(
            'ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\nHEALTHCHECK CMD ["test", "-f", "/tmp/ready"]\n')
        compose = self.lab / 'target/docker-compose.yml'
        for image, build, expected in (
                ('c3t-exercise/section-web-box:local', 'box', 'image must be c3t-exercise/lab-demo-lab-'),
                ('c3t-exercise/lab-demo-lab-box:latest', 'box', 'image must be'),
                ('c3t-exercise/lab-demo-lab-box:local', '../../other', 'build names the directory'),
                ('c3t-exercise/lab-demo-lab-box:local', 'absent', 'Dockerfile does not exist')):
            with self.subTest(image=image, build=build):
                compose.write_text(yaml.safe_dump({'services': {'box': {'image': image, 'build': build}}}))
                self.assertTrue(any(expected in line for line in labtools.problems('demo-lab')))
        compose.write_text(yaml.safe_dump({'services': {'box': {
            'image': 'c3t-exercise/lab-demo-lab-box:local', 'build': 'box'}}}))
        self.assertEqual(labtools.problems('demo-lab'), [])
        # Everybody's box is up at once, and the runner's ceiling is for the whole room.
        service = {'image': 'c3t-exercise/lab-demo-lab-box:local', 'build': 'box'}
        for services, expected in (
                ({'box': dict(service, cpus=0.75), 'two': dict(service, cpus=0.75, mem_limit='128m')}, '1.5 CPUs'),
                ({'box': dict(service, cpus=0.2), 'two': dict(service, cpus=0.2), 'three': dict(service, cpus=0.2)},
                 '1536 MB'),
                ({'box': dict(service, cpus=0.5, mem_limit='2g')}, '2048 MB')):
            with self.subTest(expected=expected):
                compose.write_text(yaml.safe_dump({'services': services}))
                self.assertTrue(any(expected in line and 'in the same minute' in line
                                    for line in labtools.problems('demo-lab')), labtools.problems('demo-lab'))
        compose.write_text(yaml.safe_dump({'services': {
            'box': dict(service, cpus=0.5, mem_limit='512m'), 'two': dict(service, cpus=0.5, mem_limit='512m')}}))
        self.assertEqual(labtools.problems('demo-lab'), [])
        # A box that says it is up before it is listening fails a proof one time in five.
        (self.lab / 'target/box/Dockerfile').write_text('ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\n')
        self.assertTrue(any('needs a HEALTHCHECK' in line for line in labtools.problems('demo-lab')))


class EvidenceTooLargeForGit(ALabInATemporaryTree):
    """A memory image is half a gigabyte. The lab names it by hash; the range holds the file."""

    ARTIFACT = {'name': 'server.mem', 'sha256': 'ab' * 32, 'bytes': 500 * 1024 * 1024,
                'made_by': 'image/make.sh'}

    def setUp(self):
        super().setUp()
        (self.lab / 'image').mkdir()
        (self.lab / 'image/make.sh').write_text('# how the image is made\n')

    def test_a_lab_may_name_one_and_the_runner_is_told_where_it_is(self):
        self.assertEqual(self.problems(self.changed(artifacts=[self.ARTIFACT])), [])
        made = labtools.definition('demo-lab', 'sp27-demo', '2027-02-02', 'Demo Night')
        self.assertEqual(made['files'], [{'name': 'server.mem', 'path': 'labs/demo-lab/server.mem',
                                          'sha256': 'ab' * 32}])
        self.assertTrue(made['has_files'])

    def test_it_has_to_say_exactly_which_file_and_how_it_was_made(self):
        for change, expected in (({'sha256': 'not-a-digest'}, 'sha256 is the 64'),
                                 ({'bytes': 1024}, 'larger than 10 MB'),
                                 ({'made_by': 'image/absent.sh'}, 'is not here'),
                                 ({'name': '../server.mem'}, 'plain file name')):
            with self.subTest(change=change):
                found = self.problems(self.changed(artifacts=[dict(self.ARTIFACT, **change)]))
                self.assertTrue(any(expected in line for line in found), found)
        found = self.problems(self.changed(artifacts=[{'name': 'server.mem'}]))
        self.assertTrue(any('needs exactly name, sha256, bytes and made_by' in line for line in found))

    def test_the_same_file_is_not_in_git_as_well(self):
        (self.lab / 'files/server.mem').write_bytes(b'x')
        found = self.problems(self.changed(artifacts=[self.ARTIFACT]))
        self.assertTrue(any('one or the other' in line for line in found), found)

    def test_changing_which_file_it_is_changes_what_a_proof_is_a_proof_of(self):
        self.write(self.changed(artifacts=[self.ARTIFACT]))
        before = labtools.content_hash('demo-lab')
        self.write(self.changed(artifacts=[dict(self.ARTIFACT, sha256='cd' * 32)]))
        self.assertNotEqual(labtools.content_hash('demo-lab'), before)


class WhatIsStaged(ALabInATemporaryTree):
    def made(self, day='2027-01-07', **more):
        return labtools.definition('demo-lab', 'sp27-demo', day, 'Demo Night', lead='Surname', **more)

    def test_a_lab_is_bound_to_its_night_when_it_is_staged_and_not_before(self):
        self.assertNotIn('date', LAB)
        made = self.made()
        self.assertEqual((made['id'], made['date'], made['lesson'], made['lead']),
                         ('sp27-demo', '2027-01-07', 'Demo Night', 'Surname'))
        self.assertEqual(made['opens'], '2027-01-07T16:30:00-05:00')
        self.assertEqual(made['closes'], '2027-01-13T23:59:00-05:00')
        self.assertEqual((made['mode'], made['origin'], made['lab'], made['draft']),
                         ('practice', 'lab', 'demo-lab', False))

    def test_the_lab_opens_at_1630_on_the_wall_on_either_side_of_the_clocks_changing(self):
        self.assertEqual(self.made('2027-03-11')['opens'], '2027-03-11T16:30:00-05:00')
        self.assertEqual(self.made('2027-03-16')['opens'], '2027-03-16T16:30:00-04:00')

    def test_what_a_task_accepts_is_staged_and_how_it_is_solved_is_not(self):
        first = self.made()['tasks'][0]
        self.assertEqual((first['answers'], first['hint']), (['intranet.example'], 'Look at the DNS packets only.'))
        self.assertNotIn('solution', first)
        self.assertNotIn('solution', yaml.safe_dump(self.made()))

    def test_the_hash_follows_what_is_staged_and_nothing_else(self):
        before = labtools.content_hash('demo-lab')
        (self.lab / 'build.py').write_text('# how the evidence is made is not the evidence\n')
        self.assertEqual(labtools.content_hash('demo-lab'), before)
        for name in ('files/capture.pcap', 'checks/hosts.sh', 'solve.sh', 'lab.yml', 'KEY.md'):
            with self.subTest(name=name):
                kept = (self.lab / name).read_bytes()
                (self.lab / name).write_bytes(kept + b'\n# changed\n')
                self.assertNotEqual(labtools.content_hash('demo-lab'), before)
                (self.lab / name).write_bytes(kept)
        self.assertEqual(self.made()['content'], before)

    def test_the_tree_is_one_the_runner_and_the_api_both_accept(self):
        try:
            from app.api import validate_definition
        except ImportError as exc:                     # a laptop with no FastAPI installed
            self.skipTest(f'the API is not importable here: {exc}')
        from runner.service import validate_exercise
        made = self.made()
        staged = labtools.write_tree('demo-lab', made, self.tree / 'staged')
        validate_definition(made)
        self.assertEqual(validate_exercise(staged)['id'], 'sp27-demo')
        self.assertEqual(sorted(path.name for path in staged.iterdir()),
                         ['checks', 'exercise.yml', 'files', 'offline'])
        self.assertTrue((staged / 'files/capture.pcap').is_file() and (staged / 'checks/hosts.sh').is_file())
        self.assertFalse((staged / 'solve.sh').exists(), 'the solver is never staged where the runner mounts')
        key = (staged / 'offline/README.md').read_text()
        self.assertIn('Accepted: intranet.example', key)
        self.assertIn('How: tshark -r capture.pcap -Y dns', key)
        self.assertNotIn('intranet.example', made['guide'])

    def test_a_proof_can_open_a_lab_now_without_it_being_its_night(self):
        made = self.made(opens='2026-12-10T12:00:00-05:00', closes='2026-12-10T14:00:00-05:00')
        self.assertEqual((made['opens'][:16], made['closes'][:16]), ('2026-12-10T12:00', '2026-12-10T14:00'))


class TheLabsInThisTree(unittest.TestCase):
    def test_every_lab_holds_to_its_contract(self):
        self.assertTrue(labtools.names(), 'there is at least one lab')
        for lab in labtools.names():
            with self.subTest(lab=lab):
                self.assertEqual(labtools.problems(lab), [])

    def test_every_lab_night_names_a_lab_by_a_name_a_lab_can_have(self):
        nights = [day for day in schedule.BASELINE if day['kind'] == 'lab']
        self.assertEqual(len(nights), 17)
        for day in nights:
            with self.subTest(date=day['date']):
                self.assertRegex(day['lab'], labtools.NAME)

    def test_a_lab_nobody_schedules_is_a_lab_somebody_forgot(self):
        scheduled = {day['lab'] for day in schedule.BASELINE if day['kind'] == 'lab'}
        self.assertEqual(sorted(set(labtools.names()) - scheduled), [])

    def test_every_guide_renders_with_none_of_its_markup_left_showing(self):
        from app import handbook
        for lab in labtools.names():
            with self.subTest(lab=lab):
                article, contents = handbook.to_html(labtools.load(lab)['guide'])
                self.assertGreaterEqual(len(contents), 3, 'a guide has sections a reader can jump to')
                text = re.sub(r'<pre>.*?</pre>', '', article, flags=re.S)
                text = re.sub(r'<code>.*?</code>', '', text, flags=re.S)
                text = re.sub(r'<[^>]+>', '', text)
                for leftover in ('**', '`', '\n## ', '\n| '):
                    self.assertNotIn(leftover, text)

    def test_every_tool_a_lab_names_is_one_the_image_is_held_to(self):
        listed = {line.split('#', 1)[0].strip()
                  for line in (ROOT / 'deploy/workspace/lesson-commands.txt').read_text().splitlines()}
        for lab in labtools.names():
            for tool in labtools.load(lab)['tools']:
                with self.subTest(lab=lab, tool=tool):
                    self.assertIn(tool, listed, 'python3 deploy/workspace/lessontools.py --write')


class ThePacketWriter(unittest.TestCase):
    """labkit.pcap is what the evidence is made with. The same input is the same bytes."""

    def capture(self):
        from labkit import pcap
        cap = pcap.Capture(start=1799166600.0)
        lan = pcap.Lan('10.20.30.0/24', gateway='10.20.30.1')
        laptop, resolver, site = pcap.Host('10.20.30.57'), pcap.Host('10.20.30.2'), pcap.Host('198.51.100.27')
        rng = pcap.seeded(505)
        lan.who_has(cap, laptop, resolver)
        lan.dns(cap, laptop, resolver, 'www.example.test', [site.ip], rng)
        talk = lan.tcp(cap, laptop, site, 51834, 80, rng)
        talk.open()
        talk.client(pcap.http_request('GET', '/', 'www.example.test'))
        talk.server(pcap.http_response(200, b'x' * 3000))
        talk.close()
        return cap

    def test_the_same_seed_is_the_same_capture(self):
        self.assertEqual(self.capture().bytes(), self.capture().bytes())
        self.assertEqual(hashlib.sha256(self.capture().bytes()).hexdigest()[:16], '16e66c631a560cc1')

    def test_every_ip_header_checksums_to_zero_and_time_only_moves_forward(self):
        from labkit import pcap
        cap = self.capture()
        times = [moment for moment, _ in cap.frames]
        self.assertEqual(times, sorted(times))
        for _, frame in cap.frames:
            if frame[12:14] == b'\x08\x00':
                self.assertEqual(pcap.checksum(frame[14:34]), 0)

    def test_a_tcp_conversation_acknowledges_every_byte_it_carries(self):
        import struct
        sent = {}
        for _, frame in self.capture().frames:
            if frame[12:14] != b'\x08\x00' or frame[23] != 6:
                continue
            source, total = frame[26:30], struct.unpack('!H', frame[16:18])[0]
            offset = (frame[46] >> 4) * 4
            payload = total - 20 - offset
            sequence, acknowledged = struct.unpack('!II', frame[38:46])
            flags = frame[47]
            sent[source] = max(sent.get(source, 0), sequence + payload + (1 if flags & 0x03 else 0))
            last = (source, acknowledged, flags)
        # The last frame is the client's ACK of the server's FIN: it acknowledges everything.
        client = last[0]
        server = next(address for address in sent if address != client)
        self.assertEqual(last[1], sent[server])


if __name__ == '__main__':
    unittest.main()
