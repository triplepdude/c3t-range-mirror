"""Host provisioning policy checks that require no host mutations."""
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'deploy/host'))


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


roster = module('host_roster_tests', ROOT / 'deploy/host/roster.py')
quotas = module('host_quota_tests', ROOT / 'deploy/host/quotas.py')
admin = module('host_admin_tests', ROOT / 'deploy/host/admin.py')


class RosterAdmissionTests(unittest.TestCase):
    def cadet(self, **changes):
        return {'user': 'a.cadet', 'index': 1, 'name': 'CADET, A.', 'section': 'red', **changes}

    def test_indices_cannot_be_reused_or_moved(self):
        for row, ledger in ((self.cadet(), {'1': 'b.departed'}),
                            (self.cadet(index=2), {'1': 'a.cadet'})):
            with self.assertRaises(ValueError):
                roster.validate({'cadets': [row]}, ledger)

    def test_duplicate_accounts_or_indices_fail(self):
        for duplicate in (self.cadet(index=2), self.cadet(user='b.cadet')):
            with self.assertRaises(ValueError):
                roster.validate({'cadets': [self.cadet(), duplicate]})

    def test_enabled_account_requires_section_name_and_valid_roles(self):
        for changes in ({'section': 'web'}, {'name': ''}, {'roles': ['sudo']},
                        {'enabled': 'true'}, {'index': True}, {'user': '../escape'}):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    roster.validate({'cadets': [self.cadet(**changes)]})

    def test_visitors_reserve_indices_and_expire(self):
        expired = {'user': 'visitor01', 'index': 21, 'enabled': True, 'name': 'Visitor',
                   'section': 'grey', 'expires': (dt.date.today() - dt.timedelta(days=1)).isoformat()}
        record = roster.validate({'visitors': [expired]})[0]
        self.assertFalse(record['enabled'])
        self.assertEqual(record['roles'], ['guest'])
        with self.assertRaises(ValueError):
            roster.validate({'visitors': [{**expired, 'index': 22}]})
        self.assertFalse(roster.validate({'visitors': [{'user': 'visitor01', 'index': 21}]})[0]['enabled'])


class QuotaFstabTests(unittest.TestCase):
    def test_adds_quotas_idempotently_and_preserves_other_mounts(self):
        original = '# operator comment\nUUID=root / ext4 defaults 0 1 # root disk\nUUID=data /data ext4 defaults 0 2\n'
        revised = quotas.configure_fstab(original)
        self.assertIn('defaults,usrquota,grpquota', revised)
        self.assertIn('# root disk', revised)
        self.assertIn('UUID=data /data ext4 defaults 0 2\n', revised)
        self.assertEqual(quotas.configure_fstab(revised), revised)

    def test_rejects_missing_duplicate_wrong_fs_and_malformed_root(self):
        invalid = [
            'UUID=x /data ext4 defaults 0 2\n',
            'UUID=x / ext4 defaults 0 1\nUUID=y / ext4 defaults 0 1\n',
            'UUID=x / xfs defaults 0 1\n',
            'UUID=x / ext4\n',
            'UUID=x / ext4 defaults banana 1\n',
            'UUID=x / ext4 defaults 0 1 extra\n',
            'UUID=x / ext4 defaults,noquota 0 1\n',
            'UUID=x / ext4 defaults,usrjquota=aquota.user 0 1\n',
        ]
        for text in invalid:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    quotas.configure_fstab(text)


class ComposeBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compose = yaml.safe_load((ROOT / 'deploy/compose.yml').read_text())

    def test_only_edge_publishes_to_private_lan_address(self):
        for name, service in self.compose['services'].items():
            for port in service.get('ports', []):
                expected = '172.31.1.2:' if name == 'c3t-edge' else '127.0.0.1:'
                self.assertTrue(port.startswith(expected), f'{name} publishes {port}')
        self.assertTrue(self.compose['networks']['control']['internal'])
        self.assertFalse(self.compose['services']['c3t-db'].get('ports'))

    def test_web_cannot_read_write_api_or_host_secrets(self):
        web = self.compose['services']['c3t-web']
        mounted = '\n'.join(web['volumes'])
        for secret in ('host-token', 'runner-token', '/etc/c3t/secret:', 'api-db-password'):
            self.assertNotIn(secret, mounted)
        self.assertIn('postgresql://c3t_web:', web['environment']['DATABASE_URL'])
        self.assertTrue(web['read_only'])
        self.assertIn('ALL', web['cap_drop'])

    def test_only_runner_has_runtime_control_socket(self):
        for name, service in self.compose['services'].items():
            if name != 'c3t-runner':
                self.assertFalse(any('/var/run/docker.sock' in mount for mount in service.get('volumes', [])))


class SshdDropInTests(unittest.TestCase):
    """bootstrap.sh installs sshd.conf and then runs `sshd -t`, so a file OpenSSH will not
    parse aborts the installer with the bad drop-in already in /etc/ssh/sshd_config.d/ -
    and the host stops accepting logins at its next restart. That happened once: OpenSSH
    refuses PermitUserEnvironment inside a Match block, and it was inside one."""

    CONF = ROOT / 'deploy/host/sshd.conf'

    # Keywords OpenSSH rejects outright inside a Match block. Not the full list - just the
    # ones this file is plausibly tempted to set per-group.
    MATCH_FORBIDDEN = frozenset((
        'permituserenvironment', 'usedns', 'listenaddress', 'port', 'hostkey',
        'pidfile', 'strictmodes', 'subsystem', 'loglevel', 'compression',
        'kbdinteractiveauthentication', 'exposeauthinfo',
    ))

    def directives_by_block(self):
        """Yield (in_match, keyword) for every directive in the drop-in."""
        in_match = False
        for line in self.CONF.read_text().splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('#'):
                continue
            keyword = stripped.split()[0].lower()
            if keyword == 'match':
                in_match = stripped.lower() != 'match all'
                continue
            yield in_match, keyword

    def test_no_match_only_keyword_sits_inside_a_match_block(self):
        offenders = sorted({k for inside, k in self.directives_by_block()
                            if inside and k in self.MATCH_FORBIDDEN})
        self.assertEqual(offenders, [], 'OpenSSH rejects these inside Match: %s' % offenders)

    @unittest.skipUnless(shutil.which('sshd') or Path('/usr/sbin/sshd').exists(),
                         'sshd is not installed here')
    def test_openssh_itself_parses_the_drop_in(self):
        """The real check. Parsed standalone, so 'no hostkeys available' is the expected
        success case - it means OpenSSH got all the way past the directives."""
        sshd = shutil.which('sshd') or '/usr/sbin/sshd'
        result = subprocess.run([sshd, '-t', '-f', str(self.CONF)],
                                text=True, capture_output=True)
        combined = result.stdout + result.stderr
        self.assertNotIn('not allowed within a Match block', combined)
        self.assertNotIn('Bad configuration option', combined)
        if result.returncode not in (0, 1):
            self.fail('sshd -t rejected %s:\n%s' % (self.CONF, combined))


class AiWatchTests(unittest.TestCase):
    """dnswatch: the rules it writes and the log lines it reads back."""

    @classmethod
    def setUpClass(cls):
        import dnswatch
        cls.watch = dnswatch

    def test_needles_are_single_dns_labels(self):
        """A DNS question is not a dotted name.

        claude.ai travels as \\x06claude\\x02ai\\x00, so a needle containing a dot can
        never match a packet on port 53 and would silently watch nothing. Dotted needles
        are legal in the TLS chain, where the name is dotted, and are kept apart for it.
        """
        for label, needle in self.watch.PLATFORMS:
            self.assertNotIn('.', needle, f'{label} would never match a DNS packet')

    def test_log_prefixes_fit_what_iptables_accepts(self):
        """29 characters, and the kernel truncates silently rather than refusing."""
        import shlex
        prefixes = [shlex.split(rule)[shlex.split(rule).index('--log-prefix') + 1]
                    for rule in self.watch.dispatch() + self.watch.chain_rules() if '--log-prefix' in rule]
        self.assertTrue(prefixes)
        for prefix in prefixes:
            self.assertLessEqual(len(prefix), 29, prefix)

    def test_every_log_rule_is_rate_limited(self):
        """A LOG rule without a limit writes a kernel line per packet, and kern.log has no
        size cap. One workspace could fill the disk by talking to the wrong port."""
        for rule in self.watch.dispatch() + self.watch.chain_rules():
            if ' -j LOG ' in rule:
                self.assertIn('-m hashlimit', rule, rule)
                name = rule.split('--hashlimit-name ', 1)[1].split()[0]
                self.assertLessEqual(len(name), 15, rule)

    def test_watch_rules_only_log(self):
        """This watches; it must never be the reason a lookup fails."""
        for rule in self.watch.dispatch() + self.watch.chain_rules():
            target = rule.rsplit(' -j ', 1)[1].split()[0]
            self.assertIn(target, ('LOG', 'RETURN', *self.watch.CHAINS), rule)

    def test_the_firewall_reads_before_anything_can_accept(self):
        """The dispatch rules have to precede the jump to C3T-ACCESS: a packet the runner
        has already accepted never reaches the rest of the chain to be read."""
        import firewall
        seen = []
        clean = subprocess.CompletedProcess([], 0, '', '')
        with patch.object(firewall, 'ipt', return_value=clean), \
             patch.object(firewall.subprocess, 'run', return_value=clean) as run:
            firewall.install()
            for call in run.call_args_list:
                if call.kwargs.get('input'):
                    seen = call.kwargs['input'].splitlines()
        watch = [i for i, line in enumerate(seen) if '-j C3T-AI-DNS' in line]
        access = [i for i, line in enumerate(seen) if line.endswith('-j C3T-ACCESS')]
        self.assertTrue(watch and access)
        self.assertLess(max(watch), min(access))

    def test_a_real_kernel_line_becomes_a_record(self):
        """The exact shape iptables LOG writes, taken from this host."""
        line = ('C3T-AI dns claude: IN=c3t-u2 OUT=ens33 PHYSIN=veth87400b6 '
                'MAC=fa:16:db:f2:fc:a3 SRC=172.24.2.10 DST=1.1.1.1 LEN=55 TOS=0x00 '
                'PREC=0x00 TTL=63 ID=31809 DF PROTO=UDP SPT=57854 DPT=53 LEN=35')
        found = self.watch.LINE.search(line)
        self.assertIsNotNone(found)
        self.assertEqual(found.group('kind'), 'dns')
        self.assertEqual(found.group('platform'), 'claude')
        fields = self.watch._fields(found.group('rest'))
        self.assertEqual(fields['SRC'], '172.24.2.10')
        self.assertEqual(fields['DPT'], '53')
        # LEN appears twice, IP header then UDP header; the first one is the one meant.
        self.assertEqual(fields['LEN'], '55')

    def test_events_survives_a_ledger_that_is_not_there(self):
        """This feeds a login banner. It may return nothing; it may not raise."""
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(self.watch, 'EVENTS', Path(tmp) / 'missing.jsonl'), \
                 patch.object(self.watch, 'ROLLED', Path(tmp) / 'missing.jsonl.1'):
                self.assertEqual(self.watch.events(), [])

    def test_events_skips_a_half_written_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = Path(tmp) / 'events.jsonl'
            ledger.write_text('{"at":"2026-09-12T13:00:00-04:00","uid":"a.cadet"}\n'
                              '{"at":"2026-09-12T13:0\n')
            with patch.object(self.watch, 'EVENTS', ledger), \
                 patch.object(self.watch, 'ROLLED', Path(tmp) / 'nope'):
                rows = self.watch.events()
        self.assertEqual([row['uid'] for row in rows], ['a.cadet'])


TARGET_YAML = "targets:\n  x:\n    image: {image}\n    profile: personal\n{extra}"


class TargetCatalogueTests(unittest.TestCase):
    """The catalogue is the whole of a section plan's say in what machine it gets."""

    @classmethod
    def setUpClass(cls):
        import catalogue
        cls.catalogue = catalogue
        sys.path.insert(0, str(ROOT))
        import sectionplans
        cls.plans = sectionplans

    def test_the_shipped_catalogue_is_usable_as_written(self):
        entries = self.catalogue.load()
        self.assertTrue(entries)
        for key in entries:
            target = self.catalogue.manifest_target(key)
            self.assertEqual(target['catalogue'], key)
            self.assertIn(target['profile'], ('personal', 'shared'))
            self.assertNotIn('image', target)      # the image reaches the runner via compose
            self.assertIn('c3t-exercise/', self.catalogue.compose(key))
            self.assertTrue(self.catalogue.flag_location(key, 2).startswith('/'))

    def test_every_catalogue_entry_has_a_dockerfile_in_this_tree(self):
        for key, entry in self.catalogue.load().items():
            path = ROOT / 'deploy/targets' / entry.get('build', key) / 'Dockerfile'
            self.assertTrue(path.is_file(), f'{key} names {path} and it is not here')

    def test_a_name_outside_the_catalogue_is_refused(self):
        for bad in ('nope', '../../etc/passwd', 'Linux-Box', '', None):
            with self.assertRaises(ValueError):
                self.catalogue.manifest_target(bad)

    def test_an_entry_must_name_a_c3t_exercise_image(self):
        """The one image namespace the runner takes without a digest. Anything else here
        would be the catalogue pulling something nobody approved."""
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'c.yml'
            path.write_text(TARGET_YAML.format(image='docker.io/whatever:latest', extra=''))
            with self.assertRaises(ValueError):
                self.catalogue.manifest_target('x', path)

    def test_a_flag_directory_cannot_climb_out_of_the_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'c.yml'
            path.write_text(TARGET_YAML.format(image='c3t-exercise/x:local',
                                               extra='    flag_dir: /opt/../../etc\n'))
            with self.assertRaises(ValueError):
                self.catalogue.flag_location('x', 1, path)

    def test_a_missing_catalogue_is_empty_rather_than_an_exception(self):
        self.assertEqual(self.catalogue.load(Path('/nonexistent/catalogue.yml')), {})

    def test_the_published_listing_is_parseable_yaml(self):
        """The listing is generated, and a generator can generate something unreadable.

        Catalogue prose contains colons - "Working a JSON API by hand in Repeater: bearer
        tokens" - and a colon followed by a space ends a plain YAML scalar. Emitted unquoted,
        every one of those made this file unparseable, and the Section Leader who ran
        `python3 check.py` would have been told their plan was broken. Comparing the two files
        byte for byte does not catch it: both are wrong together.
        """
        import yaml
        data = yaml.safe_load(self.catalogue.published())
        self.assertEqual(set(data['targets']), set(self.catalogue.load()))
        for key, entry in data['targets'].items():
            self.assertTrue(entry['summary'], f'{key} publishes no summary')
            self.assertTrue(entry['good_for'], f'{key} publishes no good_for')

    def test_the_published_listing_never_carries_the_solve_route(self):
        """sections/TARGETS.yml ships in c3t-lessons, which every cadet can read. `route` is
        the sentence that says how to get a file off the box; publishing it hands them the
        answer to every drill written against that target."""
        published = self.catalogue.published()
        for key, entry in self.catalogue.load().items():
            route = entry.get('route')
            if route:
                self.assertNotIn(' '.join(str(route).split())[:40], ' '.join(published.split()),
                                 f'{key}: the solve route reached the published listing')

    def test_every_open_port_is_a_number_or_a_number_and_transport(self):
        """A Section Leader reads this list to tell their cadets what to scan. A bare number
        means TCP; a UDP service has to say so or a TCP scan silently never finds it."""
        for key, entry in self.catalogue.load().items():
            for port in entry.get('open_ports') or []:
                number, _, transport = str(port).partition('/')
                self.assertTrue(number.isdigit() and 1 <= int(number) <= 65535, f'{key}: {port!r}')
                self.assertIn(transport, ('', 'tcp', 'udp'), f'{key}: {port!r}')
            with self.assertRaises(ValueError):
                self.catalogue.entry(key, self._catalogue_with_port(key, '67/sctp'))

    def _catalogue_with_port(self, key, port):
        import yaml
        data = {'targets': {key: dict(self.catalogue.load()[key], open_ports=[port])}}
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / 'c.yml'
        path.write_text(yaml.safe_dump(data))
        return path

    def test_every_flag_place_is_an_absolute_path_a_flag_can_land_in(self):
        """A place that cannot hold a file is a drill that cannot be graded, and the runner
        plants as root into exactly this directory."""
        for key in self.catalogue.load():
            for place in self.catalogue.places(key):
                self.assertTrue(place['dir'].startswith('/'), f"{key}/{place['key']}")
                self.assertNotIn('..', place['dir'].split('/'), f"{key}/{place['key']}")
                self.assertTrue(place.get('label'), f"{key}/{place['key']} has no label")
                self.assertTrue(self.catalogue.flag_location(key, 1, place['key'])
                                .endswith('/drill1.txt'))

    def test_the_published_listing_matches_the_catalogue(self):
        """Two copies exist because a Section Leader running check.py has a bare
        c3t-lessons checkout. Drift means they are offered a target that is not there, or
        not offered one that is. Regenerate with: python3 deploy/host/catalogue.py --publish"""
        published = (ROOT / 'sections/TARGETS.yml').read_text()
        self.assertEqual(published, self.catalogue.published(),
                         'sections/TARGETS.yml is stale; run catalogue.py --publish')

    def test_the_template_only_uses_fields_the_validator_accepts(self):
        import yaml
        data = yaml.safe_load((ROOT / 'sections/TEMPLATE.yml').read_text())
        self.assertEqual(set(data) - set(self.plans.FIELDS), set())

    def test_a_plan_may_name_a_target_and_a_flag_drill(self):
        plan = self.plans._validate('x', {
            'target': 'linux-box',
            'drills': ['Scan it', 'Read the log', {'text': 'Hand in the flag', 'verify': 'flag'}]})
        self.assertEqual(plan['target'], 'linux-box')
        self.assertEqual(plan['drills'], ['Scan it', 'Read the log', 'Hand in the flag'])
        self.assertEqual([d['verify'] for d in plan['drill_specs']], ['manual', 'manual', 'flag'])

    def test_a_flag_drill_without_a_target_is_refused_with_a_reason(self):
        with self.assertRaises(self.plans.PlanError) as caught:
            self.plans._validate('x', {'drills': ['a', 'b', {'text': 'c', 'verify': 'flag'}]})
        self.assertIn('target', str(caught.exception))

    def test_a_plan_cannot_smuggle_a_verifier_into_a_drill(self):
        for bad in ({'text': 'a', 'verify': 'script'}, {'text': 'a', 'check': 'run.sh'}):
            with self.assertRaises(self.plans.PlanError):
                self.plans._validate('x', {'target': 'linux-box', 'drills': [bad, 'b', 'c']})


class InstalledUnitTests(unittest.TestCase):
    def test_teardown_removes_exactly_the_units_bootstrap_installs(self):
        # bootstrap.sh installs deploy/host/systemd/* wholesale; teardown.sh names each
        # unit, because removing systemd units by glob is how you delete somebody else's.
        installed = {path.name for path in (ROOT / 'deploy/host/systemd').iterdir()}
        script = (ROOT / 'teardown.sh').read_text()
        listed = set(script.split('UNITS="', 1)[1].split('"', 1)[0].split())
        self.assertEqual(installed, listed)


class SectionBoardTests(unittest.TestCase):
    """c3tctl sections: merged plans become database rows and nothing on disk."""

    PLAN = ('drills:\n'
            '  - "Scan the target three ways and say what the defender would see"\n'
            '  - "Write a wrapper that saves -oA output and diffs it against last week"\n'
            '  - "Find a service nmap fingerprints wrongly and prove the version by hand"\n'
            'submitted_by: LeaderA\n')

    def checkout(self, plans):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        data = Path(directory.name)
        (data / 'lesson-source/.git').mkdir(parents=True)
        for name, body in plans.items():
            path = data / 'lesson-source/sections' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        return data

    def boards(self, data, day):
        calls = []
        def record(path, payload=None, runner=False):
            calls.append((path, payload, runner))
            return {}
        with patch.object(admin, 'DATA', data), patch.object(admin, 'SOURCE', ROOT), \
             patch.object(admin, 'approved_checkout', return_value='a' * 40), \
             patch.object(admin, 'read_config',
                          return_value={'lesson_branch': 'main', 'timezone': 'America/New_York'}), \
             patch.object(admin, 'request', side_effect=record):
            made = admin.section_boards(day)
        return made, calls

    def test_a_merged_plan_becomes_one_database_only_board(self):
        data = self.checkout({'2026-09-21/black.yml': self.PLAN})
        made, calls = self.boards(data, dt.date(2026, 9, 21))
        # Black filed a plan; the other three get the lesson's defaults behind it. This test
        # is about the shape of the one that was filed.
        self.assertIn('section-2026-09-21-black', made)
        path, payload, runner = calls[0]
        # /stage is what puts an exercise where the runner can resolve and execute it.
        self.assertEqual(path, '/internal/exercises')
        self.assertFalse(runner)
        definition = payload['definition']
        self.assertEqual(definition['target'], {'profile': 'none'})
        self.assertEqual(definition['section'], 'black')
        self.assertEqual(definition['origin'], 'section-plan')
        # A filed plan is never marked as the fallback, whatever else is on the night.
        self.assertNotIn('source', definition)
        self.assertEqual([t['verify'] for t in definition['tasks']], ['manual'] * 3)
        self.assertEqual([t['tier'] for t in definition['tasks']], ['all'] * 3)
        self.assertTrue(all('check' not in t for t in definition['tasks']))
        self.assertTrue(definition['opens'].startswith('2026-09-21T17:15:00'))
        self.assertTrue(definition['closes'].startswith('2026-09-21T18:20:00'))
        self.assertRegex(definition['opens'], r'[+-]\d\d:\d\d$', 'a window with no offset is a guess')
        # A plan that names no target stages nothing, so the runner cannot resolve its board
        # and `c3t start` refuses. Checked against this board's own directory rather than the
        # whole tree: the other three sections are on the lesson's defaults tonight, that
        # lesson does name a box, and their staging is correct and beside the point here.
        self.assertFalse((data / 'exercises' / 'section-2026-09-21-black').exists())

    def test_range_false_produces_a_slide_and_no_board(self):
        """range: false is a decision, and a decision outranks the safety net.

        Every other section on this date gets the lesson's own drills compiled into a board.
        Gold asked not to be on the range tonight, so gold gets nothing, and the default must
        not quietly put them back on it.
        """
        data = self.checkout({'2026-09-21/gold.yml': self.PLAN + 'range: false\n'})
        made, _ = self.boards(data, dt.date(2026, 9, 21))
        self.assertNotIn('section-2026-09-21-gold', made)
        self.assertEqual(sorted(made), ['section-2026-09-21-black', 'section-2026-09-21-grey',
                                        'section-2026-09-21-red'])

    def test_one_bad_plan_never_costs_the_other_sections_their_board(self):
        data = self.checkout({'2026-09-21/black.yml': self.PLAN,
                              '2026-09-21/red.yml': 'drills: [1, 2\n',
                              '2026-09-21/grey.yml': self.PLAN})
        made, _ = self.boards(data, dt.date(2026, 9, 21))
        self.assertIn('section-2026-09-21-black', made)
        self.assertIn('section-2026-09-21-grey', made)
        # Red's plan is unparseable, so red is a gap and gets the lesson's own drills rather
        # than nothing. A broken plan should cost a Section Leader their words, not their block.
        self.assertIn('section-2026-09-21-red', made)

    def test_a_plan_for_another_date_is_not_deployed_tonight(self):
        data = self.checkout({'2026-09-21/black.yml': self.PLAN,
                              '2026-09-28/black.yml': self.PLAN})
        made, _ = self.boards(data, dt.date(2026, 9, 21))
        self.assertTrue(all(board.startswith('section-2026-09-21-') for board in made), made)

    def test_a_section_with_no_plan_gets_the_lesson_s_own_drills(self):
        """The safety net. A Section Leader who ran out of week used to leave their cadets a
        projector and thirty-five minutes; the lesson has always shipped three drills for
        exactly that case, and now they reach the range."""
        data = self.checkout({})
        made, calls = self.boards(data, dt.date(2026, 9, 16))
        self.assertEqual(sorted(made), ['section-2026-09-16-black', 'section-2026-09-16-gold',
                                        'section-2026-09-16-grey', 'section-2026-09-16-red'])
        definitions = {c[1]['definition']['section']: c[1]['definition'] for c in calls}
        # The board agrees with whatever the lesson declares, rather than with a box named
        # here: a lesson may name a target or deliberately name none, and this test should
        # not have to be edited when one of them changes its mind.
        import sys as _sys
        _sys.path.insert(0, str(ROOT))
        import lessondata
        lesson = lessondata.load_lesson('linux-cli')
        wanted = lesson.get('section_target')
        for section, definition in definitions.items():
            self.assertEqual(definition['source'], 'lesson-default', section)
            self.assertEqual(len(definition['tasks']), 3, section)
            if wanted:
                self.assertEqual(definition['target']['catalogue'], wanted, section)
            else:
                self.assertEqual(definition['target'], {'profile': 'none'}, section)

    def test_most_of_the_shipped_defaults_are_graded_by_the_platform(self):
        """The point of writing them as specs. A fallback nobody signs off is a fallback that
        still works when the Section Leader who would have signed it is the one who is absent -
        which is the case in two of four sections tonight.

        Most, not all. A drill that can only be judged by somebody watching - explain why,
        defend this finding - is legitimately hand-signed and some of those are the best drills
        of the night. The rule is that hand-signing is the exception it has to earn.
        """
        data = self.checkout({})
        _, calls = self.boards(data, dt.date(2026, 9, 16))
        verifiers = [task['verify'] for c in calls for task in c[1]['definition']['tasks']]
        self.assertEqual(len(verifiers), 12)
        manual = [v for v in verifiers if v == 'manual']
        self.assertLessEqual(len(manual), 4, 'a third of the fallback is hand-graded')
        for call in calls:
            tasks = call[1]['definition']['tasks']
            graded = [t for t in tasks if t['verify'] != 'manual']
            self.assertGreaterEqual(len(graded), 2,
                                    f"{call[1]['definition']['section']} leans on hand-signing")
        for call in calls:
            for task in call[1]['definition']['tasks']:
                if task['verify'] == 'answer':
                    self.assertTrue(task['answers'], task['text'])
                if task['verify'] == 'flag':
                    self.assertTrue(task['flag_location'].startswith('/'), task['text'])

    def test_a_filed_plan_replaces_the_default_under_the_same_name(self):
        """Same board id either way, so the 1545 default is overwritten by a plan merged at
        1650 rather than sitting beside it as a second board for the same section."""
        data = self.checkout({'2026-09-16/grey.yml': self.PLAN})
        _, calls = self.boards(data, dt.date(2026, 9, 16))
        grey = [c[1]['definition'] for c in calls
                if c[1]['definition']['id'] == 'section-2026-09-16-grey']
        self.assertEqual(len(grey), 1)
        self.assertNotIn('source', grey[0])
        self.assertEqual(grey[0]['lead'], 'LeaderA')

    def test_a_night_that_is_not_a_lesson_has_nothing_to_fall_back_to(self):
        """Review nights, the workshop and the reassessments ship no section drills. Those
        are run off the projector by design and must not invent a board."""
        data = self.checkout({})
        made, calls = self.boards(data, dt.date(2026, 10, 10))
        self.assertEqual((made, calls), ([], []))

    def test_a_missing_lesson_checkout_is_not_an_error_on_a_practice_night(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        made, calls = self.boards(Path(directory.name), dt.date(2026, 9, 21))
        self.assertEqual((made, calls), ([], []))


class OneBriefThreeSurfacesTests(unittest.TestCase):
    """The login banner, `c3tctl brief` and the menu must never disagree.

    The whole reason attention.py exists is that these three used to be three computations,
    so a banner could say tonight was staged while the menu said it was not. One computation
    fixed that - and then acknowledgements reintroduced the split by a different route: the
    stored payload holds every item, the filter is applied when it is read, and the banner
    was reading the raw list. It hid an item in `c3tctl brief` and went on printing it at
    login, which is the same defect wearing a different hat.

    So this asserts the property rather than the implementation: whatever is visible to one
    surface is visible to all of them.
    """

    def setUp(self):
        self.attention = module('attention', ROOT / 'deploy/host/attention.py')
        # motd does `import attention` itself. Without this the test would hold one module
        # object and motd another, so the fixture below would patch a store nobody reads.
        sys.modules['attention'] = self.attention
        self.addCleanup(sys.modules.pop, 'attention', None)
        self.motd = module('motd', ROOT / 'deploy/host/motd.py')
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.attention.ACKNOWLEDGED = Path(self.directory.name) / 'acknowledged.json'
        self.payload = {
            'at': '2026-09-14T10:00:00',
            'items': [
                self.attention.item('now', 'merge', 'c3t-roster #7 waits on you'),
                self.attention.item('soon', 'range', 'Linux CLI on 2026-09-16 is not staged'),
                self.attention.item('later', 'watch', '2 AI lookups this week'),
            ],
        }

    def banner_summaries(self, payload):
        """What the login banner would actually print, stripped of colour."""
        import json as _json
        import re
        real_read = Path.read_text

        def read(self, *args, **kwargs):
            if str(self) == '/srv/c3t/attention.json':
                return _json.dumps(payload)
            return real_read(self, *args, **kwargs)

        with patch.object(Path, 'read_text', read), patch.dict('os.environ', {'NO_COLOR': '1'}):
            lines = self.motd.waiting_on_you({'cic'})
        return [re.sub(r'\x1b\[[0-9;]*m', '', line).strip() for line in lines]

    def test_an_acknowledged_item_disappears_from_the_banner_too(self):
        shown, _ = self.attention.visible(self.payload)
        self.assertEqual(len(shown), 3)
        printed = ' '.join(self.banner_summaries(self.payload))
        self.assertIn('not staged', printed)

        self.attention.acknowledge([self.payload['items'][1]], days=7, by='tester')

        shown, hidden = self.attention.visible(self.payload)
        self.assertEqual((len(shown), hidden), (2, 1))
        printed = ' '.join(self.banner_summaries(self.payload))
        self.assertNotIn('not staged', printed,
                         'the banner printed an item `c3tctl brief` is hiding')

    def test_clearing_everything_empties_the_banner(self):
        self.attention.acknowledge(self.payload['items'], days=7, by='tester')
        self.assertEqual(self.attention.visible(self.payload)[0], [])
        self.assertEqual(self.banner_summaries(self.payload), [],
                         'the banner still had something to say when the brief did not')

    def test_restoring_brings_it_back_to_both(self):
        self.attention.acknowledge(self.payload['items'], days=7, by='tester')
        self.assertEqual(self.attention.restore(), 3)
        self.assertEqual(len(self.attention.visible(self.payload)[0]), 3)
        printed = ' '.join(self.banner_summaries(self.payload))
        for row in self.payload['items']:
            self.assertIn(row['summary'][:28], printed)


class AnswerKeyAccessTests(unittest.TestCase):
    """Who may read tonight's answers.

    The sudoers rule already restricts c3tctl to the c3t-admin group, which the roster fills
    from xo, cic and platform_owner. This is the second check, in the command itself, because
    a sudoers file is edited by somebody thinking about sudo and not about who should see
    tonight's answers - and the two must not drift apart in silence.
    """

    ROSTER = [{'uid': 'c.cic', 'roles': ['cic']}, {'uid': 'x.xo', 'roles': ['xo']},
              {'uid': 'p.coach', 'roles': ['platform_owner']},
              {'uid': 's.leader', 'roles': ['section_leader']}, {'uid': 'a.cadet', 'roles': []}]

    def stopped_by(self, uid):
        """What `c3tctl key` says to this account on a night that has no practice."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'roster-state.json').write_text(json.dumps(self.ROSTER))
            with patch.object(admin, 'DATA', Path(tmp)), patch.object(admin, 'sql_rows', lambda statement: []), \
                 patch.dict(os.environ, {'SUDO_USER': uid}), self.assertRaises(ValueError) as caught:
                admin.answer_key(type('Args', (), {'date': dt.date(2026, 9, 21)})())
        return str(caught.exception)

    def test_who_gets_past_the_gate(self):
        # Past the gate, the next thing that stops it is there being no practice that night.
        for uid, allowed, who in (
                ('c.cic', True, 'the CIC'), ('x.xo', True, 'the XO'), ('p.coach', True, 'a coach'),
                # A Section Leader is a cadet being graded on the same exercise, and this prints
                # every section's answers. They sign their own drills off from the plan they wrote.
                ('s.leader', False, 'a Section Leader'), ('a.cadet', False, 'a cadet'),
                # The unix account that owns the machine is not on the roster. Sudoers has
                # already let them run this, and they can read the written key with cat either
                # way, so refusing them protects nothing and teaches the person who most needs
                # the tool to stop reaching for it.
                ('operator', True, 'the host operator, who is not on the roster')):
            with self.subTest(who=who):
                said = self.stopped_by(uid)
                self.assertEqual('No practice on' in said, allowed, said)
                self.assertEqual('is not the XO, the CIC or a coach' in said, not allowed, said)


class RangeViewTests(unittest.TestCase):
    """`c3tctl range`: is this night ready, and what is actually running."""

    ROWS = [
        {'id': '2026-09-21-networking', 'date': '2026-09-21', 'lesson': 'Networking',
         'kind': 'lesson', 'staged': True, 'origin': '', 'profile': 'none', 'section': '',
         'window_start': '2026-09-21 20:20:00+00', 'window_end': '2026-09-21 22:20:00+00'},
    ] + [
        {'id': f'section-2026-09-21-{s}', 'date': '2026-09-21', 'lesson': 'Networking',
         'kind': 'practice', 'staged': True, 'origin': 'section-plan', 'profile': 'personal',
         'section': s, 'window_start': None, 'window_end': None}
        for s in ('black', 'gold', 'grey')
    ]

    def state(self, rows, plans=(), tasks=()):
        import datetime as dt
        def fake_sql(statement):
            if 'FROM practices' in statement and 'count(*)' not in statement:
                return list(rows)
            if 'section_plans' in statement:
                return list(plans)
            if 'FROM tasks' in statement:
                return list(tasks)
            if 'FROM instances' in statement:
                return []
            return []
        with patch.object(admin, 'sql_rows', fake_sql), \
             patch.object(admin, 'live_range', lambda: {'workspaces': [], 'targets': [],
                                                        'domains': [], 'instances': [],
                                                        'expired': []}):
            return admin.range_state(dt.date(2026, 9, 21))

    def test_a_missing_drill_board_is_reported_as_missing(self):
        # Red filed nothing and nothing built a default for it. Four sections train every
        # night, so three staged boards is a gap, not a complete night.
        state = self.state(self.ROWS)
        by_section = {b['section']: b for b in state['boards']}
        self.assertEqual(sorted(s for s, b in by_section.items() if b['row']),
                         ['black', 'gold', 'grey'])
        self.assertIsNone(by_section['red']['row'], 'red has no board and must say so')
        self.assertEqual(len(state['boards']), 4, 'every section is always listed')

    def test_the_practice_exercise_is_told_apart_from_the_boards(self):
        state = self.state(self.ROWS)
        self.assertEqual(state['exercise']['id'], '2026-09-21-networking')
        self.assertTrue(all(b['row'] is None or b['row']['origin'] == 'section-plan'
                            for b in state['boards']))

    def test_a_merged_plan_and_a_default_board_are_not_the_same_thing(self):
        merged = self.state(self.ROWS, plans=[{'section': 'black', 'state': 'merged',
                                               'pull_number': 12}])
        by_section = {b['section']: b for b in merged['boards']}
        self.assertEqual(by_section['black']['source'], 'section plan')
        self.assertEqual(by_section['gold']['source'], 'default drills',
                         'a section that filed nothing still gets a board, and it is not '
                         'the same claim as one that did')

    def test_a_night_with_nothing_on_the_calendar_is_not_a_crash(self):
        state = self.state([])
        self.assertIsNone(state['exercise'])
        self.assertEqual([b['row'] for b in state['boards']], [None] * 4)

    def test_a_stored_utc_window_is_read_back_in_local_time(self):
        # Postgres renders timestamptz with a two-digit offset and Python 3.10's
        # fromisoformat refuses it. An operator reading 20:20 for a block that starts at
        # 1620 has been misled about the only number here they might act on.
        with patch.object(admin, 'SOURCE', ROOT):          # this checkout's parser, not /opt/c3t's
            self.assertEqual(admin.local_window('2026-09-21 20:20:00+00',
                                                '2026-09-21 22:20:00+00'), '1620-1820')
            # and something unreadable says so and does not guess
            self.assertEqual(admin.local_window('not a time', None), '?-?')

    def test_the_command_it_prints_is_one_c3tctl_takes_back(self):
        import datetime as dt
        stamped = admin.stamp(dt.date(2026, 9, 7))
        self.assertEqual(stamped, '07SEP2026')
        self.assertEqual(admin.date_arg(stamped), dt.date(2026, 9, 7),
                         'a printed command that does not parse is worse than no command')

    def printed(self, rows):
        import datetime as dt, io
        from contextlib import redirect_stdout
        # Built before range_state is patched. Building it inside the patch makes the stub
        # call the function it is standing in for, which recurses until Python gives up.
        state = self.state(rows)
        args = type('Args', (), {'date': dt.date(2026, 9, 21), 'json': False})()
        out = io.StringIO()
        with patch.object(admin, 'range_state', lambda day: state), redirect_stdout(out):
            admin.range_view(args)
        return out.getvalue()

    def test_a_night_with_no_practice_does_not_read_as_four_failures(self):
        # Sunday. Four sections listed as "no board" on a night nothing is scheduled is a
        # status screen crying wolf on the quiet days, which is how it stops being read on
        # the loud ones.
        printed = self.printed([])
        self.assertIn('no practice tonight', printed)
        self.assertNotIn('no board', printed)
        self.assertNotIn('TO BRING IT UP', printed,
                         'there is nothing to bring up on a night with no lesson')

    def test_a_night_that_is_scheduled_but_unstaged_names_the_command(self):
        rows = [{'id': '2026-09-21-networking', 'date': '2026-09-21', 'lesson': 'Networking',
                 'kind': 'lesson', 'staged': False, 'origin': '', 'profile': '', 'section': '',
                 'window_start': None, 'window_end': None}]
        printed = self.printed(rows)
        self.assertIn('not staged', printed)
        self.assertIn('no board', printed, 'a scheduled night with no boards is a real gap')
        self.assertIn('c3tctl deploy --date 21SEP2026', printed)


class UploadedDeckGateTests(unittest.TestCase):
    """The checks root runs before a Section Leader's slides reach an unauthenticated URL."""

    ANSWERS = [{'definition': {'answers': ['svc_backup', 'svc backup']}},
               {'definition': {'answers': ['9001']}},
               {'definition': {'answers': ['no']}}]

    def leaked(self, text, rows=None):
        with patch.object(admin, 'sql_rows', lambda statement: list(
                self.ANSWERS if rows is None else rows)):
            return admin.leaked_answers('2026-09-21', text)

    def test_what_counts_as_an_answer_printed_on_a_slide(self):
        for text, found, why in (
                ('The duty account is svc_backup, which cannot log in.', ['svc_backup'], 'printed outright'),
                ('Look for SVC_BACKUP on the box.', ['svc_backup'], 'case is ignored, as grading ignores it'),
                ('The   svc \n backup  account.', ['svc backup'], 'and so is spacing'),
                # "9001" inside "19001" is a different number, and flagging it refuses honest decks.
                ('Port 19001 and host 9001x are not the answer.', [], 'inside a longer word'),
                # 'no' appears in ordinary prose. Matching it would refuse every deck ever written.
                ('There is no shell on that box.', [], 'too short to be given away'),
                ('Enumerate the service and report what you find.', [], 'a clean deck')):
            with self.subTest(why=why):
                self.assertEqual(self.leaked(text), found)

    def test_answers_arriving_as_json_text_are_still_read(self):
        # sql_rows goes through json_agg, and a jsonb column can come back either way.
        import json as _json
        rows = [{'definition': _json.dumps({'answers': ['svc_backup']})}]
        self.assertEqual(self.leaked('the account is svc_backup', rows=rows), ['svc_backup'])

    def test_the_published_name_matches_what_a_rebuild_would_produce(self):
        # Two names for one night puts two decks on the public index, each claiming to be
        # that lesson. The upload must land on the name build_deck would have used.
        import types
        fake = types.SimpleNamespace(DAYS=[{'date': '2026-09-21', 'topic': 'Networking'}])
        with patch.dict('sys.modules', {'schedule': fake}):
            self.assertEqual(admin.deck_name_for('2026-09-21'), '2026-09-21-networking.pptx')

    def test_a_date_with_no_lesson_is_refused_rather_than_guessed(self):
        import types
        fake = types.SimpleNamespace(DAYS=[{'date': '2026-09-21', 'topic': 'Networking'}])
        with patch.dict('sys.modules', {'schedule': fake}):
            with self.assertRaises(ValueError):
                admin.deck_name_for('2026-09-22')


class BriefNoticesAnUnusedRange(unittest.TestCase):
    """A brief that only reports what the platform owes you cannot say the range went quiet."""

    QUIET = [{'date': '2026-10-06', 'lesson': 'Bash', 'confirmed': 0, 'started': 0, 'handed_in': 0},
             {'date': '2026-10-07', 'lesson': 'Files', 'confirmed': 0, 'started': 0, 'handed_in': 0},
             {'date': '2026-10-08', 'lesson': 'Docker', 'confirmed': 0, 'started': 0, 'handed_in': 0}]
    HELD = [{'uid': 'b.cadet', 'task_id': 1, 'practice_id': '2026-09-21-networking', 'days': 20}]

    def brief(self, waiting, nights):
        attention = module('attention_tests', ROOT / 'deploy/host/attention.py')
        fake = type(sys)('admin')
        # The nights query counts submissions in a subselect, so it contains "FROM
        # submissions" too. Discriminate on the outer FROM, not on any mention of it.
        fake.sql_rows = lambda statement: (
            list(nights) if 'FROM practices p' in statement else list(waiting))
        with patch.dict('sys.modules', {'admin': fake}):
            return attention.unused()

    def kinds(self, rows):
        return {row['kind'] for row in rows}

    def test_a_hand_in_nobody_has_looked_at_is_action_now(self):
        rows = self.brief(self.HELD, [])
        held = next(r for r in rows if r['kind'] == 'review')
        self.assertEqual(held['urgency'], 'now', 'work waiting 20 days is not a "when time allows"')
        self.assertIn('20 days', held['summary'])
        self.assertIn('b.cadet', held['detail'])

    def test_nights_with_no_attendance_confirmed_are_named(self):
        rows = self.brief([], self.QUIET)
        missing = next(r for r in rows if r['kind'] == 'attendance')
        for date in ('2026-10-06', '2026-10-08'):
            self.assertIn(date, missing['detail'])

    def test_one_quiet_night_is_not_yet_a_pattern(self):
        # Half the calendar is not a practice night and a single blank evening happens.
        # Two in a row is the signal; one is noise that would train somebody to ignore this.
        rows = self.brief([], self.QUIET[:1])
        self.assertNotIn('engagement', self.kinds(rows))
        self.assertIn('attendance', self.kinds(rows))

    def test_a_healthy_range_produces_no_items_at_all(self):
        busy = [{'date': '2026-10-06', 'lesson': 'Bash', 'confirmed': 19, 'started': 14,
                 'handed_in': 31}]
        self.assertEqual(self.brief([], busy), [],
                         'a brief that nags on a good night is a brief nobody reads')

    def test_every_item_carries_a_command_somebody_can_run(self):
        for row in self.brief(self.HELD, self.QUIET):
            with self.subTest(kind=row['kind']):
                self.assertTrue(row['do'], 'an item with no action is a complaint')


class ApproveSaysWhatGiteaSaid(unittest.TestCase):
    """A refusal has a reason, and 405 is not it.

    Gitea answers a refused merge with 405 and the reason in the body. urllib raises
    HTTPError, which stringifies as "HTTP Error 405: Method Not Allowed" and discards the
    body, so the operator was handed a sentence about an HTTP verb when what Gitea had
    actually said was "The head branch is behind the base branch". That happened twice on
    16 SEP and cost an evening.
    """

    BEHIND = 'The head branch is behind the base branch'

    def refuse(self, message, code=405):
        import io, urllib.error
        return urllib.error.HTTPError(
            'https://172.31.1.2/git/api/v1/x', code, 'Method Not Allowed', {},
            io.BytesIO(json.dumps({'message': message}).encode()))

    def run_approve(self, merge_raises, update_raises=None, head='a' * 40):
        calls = []
        def fake(path, data=None, method=None, token_file='gitea-token'):
            calls.append(path)
            if path.endswith('/merge'):
                if merge_raises:
                    raise merge_raises
                return {}
            if path.endswith('/update'):
                if update_raises:
                    raise update_raises
                return {}
            if path == '/user':
                return {'login': 'x.officer'}
            if path.endswith('/reviews'):
                return {}
            return {'state': 'open', 'head': {'ref': 'topic', 'sha': head,
                                              'repo': {'name': 'c3t-exercises'}}}
        with patch.object(admin, 'gitea_api', fake), \
             patch.object(admin, 'platform_status',
                          lambda repo, sha: {'status': 'success'}), \
             patch.dict(os.environ, {'SUDO_USER': 'x.officer'}, clear=False), \
             patch.object(admin, 'CONFIG_DIR', self.config):
            with self.assertRaises(ValueError) as caught:
                admin.approve('c3t-exercises', 8)
        return str(caught.exception), calls

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Path(self.tmp.name)
        (self.config / 'gitea-approver-token').write_text('a' * 48)
        self.addCleanup(self.tmp.cleanup)

    def test_an_unexplained_refusal_quotes_gitea_rather_than_the_status_line(self):
        message, _ = self.run_approve(self.refuse('Pull request has merge conflicts'))
        self.assertIn('merge conflicts', message)
        self.assertNotIn('Method Not Allowed', message,
                         'the operator was told the HTTP verb again instead of the reason')

    def test_a_branch_behind_main_is_updated_and_the_next_step_is_named(self):
        message, calls = self.run_approve(self.refuse(self.BEHIND))
        self.assertTrue(any(c.endswith('/update') for c in calls),
                        'a branch behind main has an obvious remedy and it was not taken')
        self.assertIn('sudo c3tctl approve c3t-exercises 8', message,
                      'it updated the branch and did not say what to do next')
        self.assertIn('sealed worker', message,
                      'a new head commit needs CI again, and that must not be a surprise')

    def test_an_update_that_itself_fails_says_so_and_does_not_claim_success(self):
        message, _ = self.run_approve(self.refuse(self.BEHIND),
                                      update_raises=self.refuse('Not allowed', code=403))
        self.assertIn('could not be updated', message)
        self.assertIn('Not allowed', message)


class ReapTellsTheDatabaseWhatItDestroyed(unittest.TestCase):
    """The runner tears the box down; the database has to be told, or it keeps claiming it.

    This posted only for the demo account, and only on --wipe-demo. So an expired cadet box
    was destroyed every ten minutes and its instances row kept destroyed_at IS NULL for the
    rest of the year. `c3tctl range` reads the database and Docker precisely to show that
    disagreement, and it was being fed a stale answer.
    """

    def reap(self, reaped, wipe_demo=False):
        posted = []
        def fake(path, body=None, runner=False):
            posted.append((path, body))
            return {'reaped': list(reaped), 'recycled': [], 'oversize': [], 'remaining': 0} \
                if path == '/reap' else {}
        args = type('Args', (), {'command': 'reap', 'wipe_demo': wipe_demo,
                                 'recycle_workspaces': False})()
        roster = type(sys)('roster')
        roster.sync = lambda: None
        with patch.object(admin, 'request', fake), \
             patch.object(admin, 'read_config', lambda: {}), \
             patch.dict('sys.modules', {'roster': roster}), \
             patch('builtins.print', lambda *a, **k: None):
            admin.reap_and_report(args)
        return posted

    def test_every_reaped_instance_is_reported_with_both_halves_of_its_key(self):
        posted = self.reap(['a.cadet:2026-10-14-nmap', 'b.cadet:2026-10-14-nmap'])
        destroyed = [body for path, body in posted if path == '/internal/instances-destroyed']
        self.assertEqual(len(destroyed), 2, f'reaped two boxes, reported {len(destroyed)}')
        self.assertEqual({d['uid'] for d in destroyed}, {'a.cadet', 'b.cadet'})
        for d in destroyed:
            self.assertEqual(d['exercise_id'], '2026-10-14-nmap',
                             'without the exercise this would clear unrelated rows')

    def test_reaping_nothing_reports_nothing(self):
        posted = self.reap([])
        self.assertEqual([p for p, _ in posted if p == '/internal/instances-destroyed'], [])

    def test_a_malformed_key_is_skipped_rather_than_posted_half_empty(self):
        # A key with no exercise would post uid-only, which clears that cadet's rows on
        # every practice they have ever started.
        posted = self.reap(['a.cadet', '', ':2026-10-14-nmap'])
        self.assertEqual([p for p, _ in posted if p == '/internal/instances-destroyed'], [])


class DoctorNoticesAUnitThatIsNotScheduled(unittest.TestCase):
    """Counting what is there can never notice what is not.

    check_units counted `systemctl list-timers c3t-*` and reported "N timers scheduled, none
    failed". A timer somebody disabled, or that an upgrade never enabled, is not failed - it
    is absent, the count silently drops by one, and the check stays green. That is exactly
    the failure its own docstring calls the quietest this platform has.
    """

    def doctor(self, states, config=None):
        def fake_run(argv, **kwargs):
            out = states.get(argv[2], 'enabled') if argv[:2] == ['systemctl', 'is-enabled'] else ''
            return type('R', (), {'stdout': out, 'returncode': 0})()
        # The units are the ones this checkout ships. Left alone, SOURCE is /opt/c3t, and these
        # tests described whatever happened to be installed on the machine running them.
        with patch.object(admin, 'SOURCE', ROOT), patch.object(admin, 'run', fake_run), \
             patch.object(admin, 'read_config', lambda: config or {}):
            return admin.check_units()

    def test_a_disabled_timer_fails_the_check_and_is_named(self):
        with self.assertRaises(ValueError) as caught:
            self.doctor({'c3t-backup.timer': 'disabled'})
        message = str(caught.exception)
        self.assertIn('c3t-backup.timer', message)
        self.assertIn('disabled', message)
        self.assertIn('systemctl enable', message, 'a failure with no remedy is a complaint')

    def test_a_unit_that_was_never_installed_is_caught_too(self):
        with self.assertRaises(ValueError) as caught:
            self.doctor({'c3t-deck-upload.path': ''})
        self.assertIn('absent', str(caught.exception))

    def test_everything_enabled_passes_and_counts_what_it_checked(self):
        result = self.doctor({})
        self.assertIn('units scheduled', result)
        self.assertIn('none failed', result)

    # bootstrap disables two units on one three-state rule - a destination, the word
    # "disabled", or nothing - and this check once knew only one of them.
    EXCUSABLE = (('c3t-offsite.timer', 'offsite_repo'), ('c3t-offhost-backup.timer', 'offhost_backup'))

    def test_a_unit_turned_off_by_config_is_not_a_failure(self):
        # With no destination the off-host copy fails every week by design, so bootstrap
        # disables it when config says so. Flagging an operator's decision is how a check
        # gets ignored.
        for unit, key in self.EXCUSABLE:
            with self.subTest(unit=unit):
                self.assertIn(f'{unit} disabled by config',
                              self.doctor({unit: 'disabled'}, {key: 'disabled'}))
        both = self.doctor({unit: 'disabled' for unit, _ in self.EXCUSABLE},
                           {key: 'disabled' for _, key in self.EXCUSABLE})
        self.assertIn('offsite', both)
        self.assertIn('offhost', both)

    def test_but_neither_is_excused_without_the_setting(self):
        for unit, key in self.EXCUSABLE:
            with self.subTest(unit=unit):
                with self.assertRaises(ValueError):
                    self.doctor({unit: 'disabled'}, {})
                # and a destination configured is not permission to be off either
                with self.assertRaises(ValueError):
                    self.doctor({unit: 'disabled'}, {key: '/srv/elsewhere'})


class TheAnswerGateFailsClosed(unittest.TestCase):
    """"Nothing leaked" and "I could not check" must not be the same answer.

    sql_rows returns [] for no rows and [] for could-not-ask. For every other caller that is
    harmless; for this one it is the only gate between an unauthenticated /decks/ page and a
    published answer key, so an outage used to publish the deck.
    """

    def test_an_unreachable_database_raises_rather_than_reporting_no_leak(self):
        with patch.object(admin, 'sql_rows', lambda statement: []):
            with self.assertRaises(admin.LeakCheckUnavailable):
                admin.leaked_answers('2026-10-14', 'any slide text at all')

    def test_a_reachable_database_with_no_answers_is_a_clean_pass(self):
        def rows(statement):
            return [{'reachable': 1}] if 'reachable' in statement else []
        with patch.object(admin, 'sql_rows', rows):
            self.assertEqual(admin.leaked_answers('2026-10-14', 'clean slides'), [])


class ServiceQuotaTests(unittest.TestCase):
    """The uids given a ceiling have to be the uids the services actually run as."""

    def test_the_api_and_gitea_uids_both_have_a_quota(self):
        import quotas
        root = Path(__file__).resolve().parents[1]
        api = re.search(r'^USER (\d+):', (root / 'app/Dockerfile').read_text(), re.M)
        gitea = re.search(r"USER_UID: '(\d+)'", (root / 'compose.yml').read_text())
        self.assertEqual({int(api.group(1)), int(gitea.group(1))}, set(quotas.SERVICE_QUOTAS))
        for soft, hard, soft_inodes, hard_inodes in quotas.SERVICE_QUOTAS.values():
            self.assertLess(soft, hard)
            self.assertLess(soft_inodes, hard_inodes)


class DiskReclaimTests(unittest.TestCase):
    """What the host does about its own disk, which nobody watches at 0430 on a Sunday."""

    IMAGES = [('sha256:new', '2026-10-18', ['hint', 'local']),
              ('sha256:b', '2026-10-12', ['rollback-20261017']),
              ('sha256:c', '2026-09-20', ['rollback-20261012']),
              ('sha256:d', '2026-09-18', ['rollback-20260920', 'thm']),
              ('sha256:e', '2026-09-13', ['rollback-20260913'])]

    def test_prune_keeps_the_live_image_and_the_two_before_it(self):
        removed = []
        def fake(args, **_):
            removed.append(args[-1])
            return subprocess.CompletedProcess(args, 1 if args[-1].endswith('thm') else 0, '', '')
        with patch.object(admin, 'workspace_images', return_value=self.IMAGES), \
             patch.object(admin, 'run', side_effect=fake):
            gone, held = admin.prune_workspace_images()
        self.assertEqual(removed, ['c3t-workspace:rollback-20260920', 'c3t-workspace:thm',
                                   'c3t-workspace:rollback-20260913'])
        self.assertEqual(held, ['thm'])
        self.assertNotIn('local', ' '.join(removed))

    def test_prune_never_removes_with_force(self):
        calls = []
        with patch.object(admin, 'workspace_images', return_value=self.IMAGES), \
             patch.object(admin, 'run', side_effect=lambda args, **_: calls.append(args)
                          or subprocess.CompletedProcess(args, 0, '', '')):
            admin.prune_workspace_images()
        self.assertTrue(calls)
        self.assertFalse([args for args in calls if '-f' in args or '--force' in args])

    def _monitor(self, free_percent, after_percent=None):
        usage = lambda percent: type('u', (), {'total': 1000, 'free': percent * 10})
        readings = [usage(free_percent), usage(after_percent or free_percent)]
        with patch.object(admin.shutil, 'disk_usage', side_effect=lambda _: readings.pop(0)
                          if len(readings) > 1 else readings[0]), \
             patch.object(admin, 'request', return_value={'ok': True, 'instances': 0}), \
             patch.object(admin, 'run'), \
             patch.object(admin, 'read_config', return_value={'owner': 'the owner'}), \
             patch.object(admin, 'reclaim', return_value='reclaimed') as reclaim, \
             patch('builtins.print'):
            try:
                admin.monitor(as_json=True)
                failed = False
            except ValueError:
                failed = True
        return reclaim.called, failed

    def test_the_monitor_takes_space_back_before_it_complains(self):
        for free, after, reclaimed, complained, why in (
                (40, None, False, False, 'a healthy disk is left alone'),
                (12, 30, True, False, 'below the line it takes space back first'),
                (12, 13, True, True, 'and still complains when that was not enough')):
            with self.subTest(why=why):
                self.assertEqual(self._monitor(free, after_percent=after), (reclaimed, complained))

    def test_reclaim_resets_only_the_fat_workspaces_and_never_the_demo(self):
        seen = {}
        def reap(args, workspace_bytes=None):
            seen.update(vars(args), workspace_bytes=workspace_bytes)
            return {'oversize': [{'workspace': 'c3t-ws-a.cadet', 'bytes': 3 * 2 ** 30}]}
        with patch.object(admin, 'reap_and_report', side_effect=reap), \
             patch.object(admin, 'run'), \
             patch.object(admin.shutil, 'disk_usage', return_value=type('u', (), {'free': 0})):
            said = admin.reclaim()
        self.assertEqual(seen, {'wipe_demo': False, 'recycle_workspaces': False,
                                'workspace_bytes': 2 ** 30})
        self.assertIn('c3t-ws-a.cadet', said)


class PlatformStampTests(unittest.TestCase):
    """The stamp check must notice installed code moving on, and nothing else."""

    def _tree(self, root, newer):
        stamp = root / '.platform-commit'
        stamp.write_text('0' * 40 + '\n')
        os.utime(stamp, (1_000_000, 1_000_000))
        path = root / newer
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('x')
        os.utime(path, (2_000_000, 2_000_000))

    def test_build_output_is_not_an_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(Path(tmp), 'out/range/exercises/2026-11-16-rf-basics/exercise.yml')
            with patch.object(admin, 'SOURCE', Path(tmp)):
                self.assertIn('matches', admin.check_platform_stamp())

    def test_an_installed_file_newer_than_the_stamp_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._tree(Path(tmp), 'deploy/host/admin.py')
            with patch.object(admin, 'SOURCE', Path(tmp)):
                with self.assertRaises(ValueError):
                    admin.check_platform_stamp()


class ConsoleFirewallTests(unittest.TestCase):
    """The browser console is reachable by the edge and by nothing else.

    ttyd serves a cadet's own shell on their workspace address. Two rules are the whole of
    its protection, and the order between them is the point: the exercise target shares that
    /24 and would otherwise ride the intra-subnet accept straight into the shell of the cadet
    attacking it.
    """

    def rules(self):
        import firewall
        clean = subprocess.CompletedProcess([], 0, '', '')
        written = []
        with patch.object(firewall, 'ipt', return_value=clean), \
             patch.object(firewall.subprocess, 'run', return_value=clean) as run:
            firewall.install()
            for call in run.call_args_list:
                if call.kwargs.get('input'):
                    written = call.kwargs['input'].splitlines()
        return written, firewall.CONSOLE_PORT

    def test_only_the_edge_may_open_a_console(self):
        written, port = self.rules()
        opens = [r for r in written if f'--dport {port}' in r and r.endswith('-j ACCEPT')]
        self.assertTrue(opens)
        for rule in opens:
            self.assertIn('-s 172.21.0.50', rule, rule)

    def test_a_target_cannot_reach_the_shell_of_the_cadet_attacking_it(self):
        written, port = self.rules()
        for index in (1, 20, 46):
            workspace = f'172.24.{index}.10/32'
            drop = next((i for i, r in enumerate(written)
                         if f'-s 172.24.{index}.0/24' in r and workspace in r
                         and f'--dport {port}' in r and r.endswith('-j DROP')), None)
            allow = next((i for i, r in enumerate(written)
                          if r == f'-A C3T-FORWARD -s 172.24.{index}.0/24 -d 172.24.{index}.0/24 -j ACCEPT'), None)
            with self.subTest(index=index):
                self.assertIsNotNone(drop, 'no console DROP for the target subnet')
                self.assertIsNotNone(allow)
                self.assertLess(drop, allow, 'the DROP must precede the intra-subnet ACCEPT')

    SERVED_AS = 'CONSOLE_PORT'

    def test_the_port_is_the_one_the_workspace_serves_it_on(self):
        written, port = self.rules()
        self.assertIn(f'--dport {port}', '\n'.join(written))
        sys.path.insert(0, str(ROOT / 'deploy'))
        from runner import service
        self.assertEqual(port, getattr(service, self.SERVED_AS),
                         'the firewall guards one port and the runner serves another')


def write_gitea_zip(path, database=b'CREATE TABLE user (id INTEGER);\n'):
    import zipfile
    with zipfile.ZipFile(path, 'w') as archive:
        if database is not None:
            archive.writestr('gitea-db.sql', database)
        archive.writestr('app.ini', '[server]\n')
        archive.writestr('repos/c3t/plans.git/HEAD', 'ref: refs/heads/main\n')


class Completed:
    def __init__(self, returncode=0, stdout='', stderr=''):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class GiteaDumpSurvivesItsOwnWreckage(unittest.TestCase):
    """One bad night must not become every night.

    On 15 NOV 2026 `gitea dump` died on a SQLite journal that vanished while it was being
    packed, and left half a zip at /data/c3t-backup.zip. `gitea dump` refuses to start when
    its output file exists, and the only line that removed the file ran after a successful
    copy. Every run from then on failed in two seconds on "Dump file exists", and the range
    went three weeks without a snapshot.
    """

    JOURNAL = ('2026/11/15 07:00:33 cmd/dump.go:102:fatal() [F] Failed to include data '
               'directory: stat /data/gitea/gitea.db-journal: no such file or directory')

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dump = self.tmp / 'c3t-backup.zip'
        self.destination = self.tmp / 'gitea.zip'
        self.calls = 0

    def run_dump(self, behaviour, **kwargs):
        def fake_compose(*args, **options):
            self.assertIn('dump', args)
            self.calls += 1
            # What Gitea itself does: it will not overwrite.
            if self.dump.exists():
                return Completed(1, stderr='cmd/dump.go:102:fatal() [F] Dump file "/data/c3t-backup.zip" exists')
            return behaviour(self.calls)
        with patch.object(admin, 'GITEA_DUMP', self.dump), \
             patch.object(admin, 'compose', fake_compose), \
             patch.object(admin.time, 'sleep', lambda seconds: None):
            return admin.gitea_dump(self.destination, **kwargs)

    def good(self, _call):
        write_gitea_zip(self.dump)
        return Completed(0)

    def test_a_leftover_dump_does_not_stop_the_next_run(self):
        self.dump.write_bytes(b'PK\x03\x04 half a zip from a run that died')
        self.assertEqual(self.run_dump(self.good), 1)
        self.assertTrue(self.destination.is_file())
        self.assertFalse(self.dump.exists(), 'the dump is copied out, not left in Gitea\'s volume')

    def test_the_journal_race_is_retried_and_the_second_attempt_stands(self):
        def racy(call):
            if call == 1:
                self.dump.write_bytes(b'PK\x03\x04 truncated')
                return Completed(1, stderr=self.JOURNAL)
            return self.good(call)
        self.assertEqual(self.run_dump(racy), 2)
        self.assertEqual(self.calls, 2)
        self.assertTrue(self.destination.is_file())

    def test_a_dump_that_never_works_says_why_in_giteas_words_and_leaves_nothing(self):
        def broken(_call):
            self.dump.write_bytes(b'PK\x03\x04 truncated')
            return Completed(1, stderr='[I] Dumping database...\n' + self.JOURNAL)
        with self.assertRaises(ValueError) as caught:
            self.run_dump(broken, attempts=3)
        self.assertEqual(self.calls, 3)
        self.assertIn('gitea.db-journal', str(caught.exception))
        self.assertIn('3 times', str(caught.exception))
        self.assertFalse(self.dump.exists(), 'this is the file that broke every later run')
        self.assertFalse(self.destination.exists())

    def test_a_zip_that_cannot_be_read_is_not_a_backup(self):
        def garbage(_call):
            self.dump.write_bytes(b'this is not a zip at all')
            return Completed(0)
        with self.assertRaises(ValueError) as caught:
            self.run_dump(garbage, attempts=2)
        self.assertIn('not a readable zip', str(caught.exception))
        self.assertFalse(self.destination.exists())

    def test_a_zip_with_no_database_in_it_is_not_a_backup(self):
        def hollow(_call):
            write_gitea_zip(self.dump, database=None)
            return Completed(0)
        with self.assertRaises(ValueError) as caught:
            self.run_dump(hollow, attempts=1)
        self.assertIn('no database', str(caught.exception))


class PostgresDumpIsChecked(unittest.TestCase):
    """A snapshot is only called complete once its database dump has been read back."""

    LISTING = '\n'.join(f'{3400 + i}; 0 {16400 + i} TABLE DATA public {name} postgres'
                        for i, name in enumerate(admin.BACKUP_TABLES + ('notes',)))

    def check(self, body, listing=None, returncode=0, stderr=''):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        path = tmp / 'c3t.dump'
        path.write_bytes(body)
        seen = {}

        def fake_compose(*args, **options):
            # The child must be handed the file from its first byte.
            seen['offset'] = os.lseek(options['stdin'].fileno(), 0, os.SEEK_CUR)
            return Completed(returncode, self.LISTING if listing is None else listing, stderr)
        with patch.object(admin, 'compose', fake_compose):
            admin.check_postgres_dump(path)
        return seen

    def test_a_real_dump_passes_and_is_read_from_the_start(self):
        seen = self.check(b'PGDMP' + b'\x01' * 20000)
        self.assertEqual(seen['offset'], 0)

    def test_something_that_is_not_a_dump_is_refused_without_asking_postgres(self):
        with self.assertRaises(ValueError) as caught:
            self.check(b'')
        self.assertIn('not a PostgreSQL custom-format dump', str(caught.exception))

    def test_a_truncated_dump_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.check(b'PGDMP' + b'\x01' * 10, listing='', returncode=1,
                       stderr='pg_restore: error: could not read from input file: end of file')
        self.assertIn('end of file', str(caught.exception))

    def test_a_dump_of_the_wrong_database_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.check(b'PGDMP' + b'\x01' * 10,
                       listing='3401; 0 16401 TABLE DATA public notes postgres')
        self.assertIn('cadets', str(caught.exception))


class SnapshotsAreKeptOrRemovedDeliberately(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)

    def snapshot(self, days_old, suffix=''):
        taken = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_old, minutes=5)
        folder = self.base / (taken.strftime('%Y%m%dT%H%M%SZ') + suffix)
        folder.mkdir()
        (folder / 'c3t.dump').write_bytes(b'PGDMP')
        return folder

    def test_after_a_long_outage_the_last_good_snapshot_outlives_the_new_one(self):
        # Exactly the state on 1 DEC 2026: two snapshots, both past 14 days, and a new one.
        oldest, last_good, fresh = self.snapshot(30), self.snapshot(23), self.snapshot(0)
        removed = admin.prune_snapshots(self.base, days=14)
        self.assertEqual(removed, [oldest.name])
        self.assertTrue(last_good.is_dir(), 'age alone must not leave a single untested snapshot')
        self.assertTrue(fresh.is_dir())

    def test_a_normal_week_still_keeps_two(self):
        gone, kept, fresh = self.snapshot(14), self.snapshot(7), self.snapshot(0)
        admin.prune_snapshots(self.base, days=14)
        self.assertFalse(gone.exists())
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), sorted([kept.name, fresh.name]))

    def test_snapshots_inside_retention_are_all_kept(self):
        for age in (10, 6, 3, 0):
            self.snapshot(age)
        self.assertEqual(admin.prune_snapshots(self.base, days=14), [])
        self.assertEqual(len(list(self.base.iterdir())), 4)

    def test_only_finished_snapshots_are_ever_candidates(self):
        self.snapshot(40), self.snapshot(30), self.snapshot(0)
        partial = self.snapshot(50, '.partial')
        keepsake = self.base / 'audit-noop-20261012.jsonl.gz'
        keepsake.write_bytes(b'x')
        admin.prune_snapshots(self.base, days=14)
        self.assertTrue(partial.is_dir(), 'pruning is by name; clearing wreckage is take_snapshot\'s job')
        self.assertTrue(keepsake.is_file())

    def test_a_symlink_named_like_a_snapshot_is_not_followed(self):
        elsewhere = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, elsewhere, True)
        (elsewhere / 'precious').write_text('x')
        taken = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=60)
        (self.base / taken.strftime('%Y%m%dT%H%M%SZ')).symlink_to(elsewhere)
        self.snapshot(3), self.snapshot(0)
        admin.prune_snapshots(self.base, days=14)
        self.assertTrue((elsewhere / 'precious').is_file())


class TakingASnapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.base = self.tmp / 'backups'
        self.base.mkdir()
        self.data = self.tmp / 'srv'
        (self.data / 'gitea').mkdir(parents=True)
        (self.data / 'identity-ledger.json').write_text('{}')
        self.gitea_fails = False
        self.rehearsal_fails = False
        self.rehearsed = []

    def take(self):
        dump = self.data / 'gitea/c3t-backup.zip'
        looks = iter([{'cadets': 34, 'audit_log': 369}, {'cadets': 34, 'audit_log': 370}])

        def fake_prove(folder, name=None):
            # Called on the folder while it is still .partial, and told the name it will get.
            self.rehearsed.append((Path(folder).name, name, sorted(p.name for p in Path(folder).iterdir())))
            if self.rehearsal_fails:
                raise ValueError(f'snapshot {name} does not restore: cadets came back with 0 row(s), not 34')
            return {'snapshot': name, 'ok': True, 'seconds': 1.0,
                    'postgres': {'tables': 2, 'rows': 403, 'compared': 'exact'},
                    'gitea': {'users': 29, 'repositories': 3, 'commits': 276}}

        def fake_homes(destination):
            destination.mkdir()
            (destination / 'a.cadet.tar.gz').write_bytes(b'archive')
            return {'included': {'a.cadet': {'bytes': 10, 'files': 2, 'unreadable': 0}},
                    'skipped': {}, 'bytes': 10, 'file_limit_mb': 50}

        def fake_compose(*args, **options):
            if 'pg_dump' in args:
                options['stdout'].write(b'PGDMP' + b'\x00' * 64)
                return Completed(0)
            if 'pg_restore' in args:
                return Completed(0, PostgresDumpIsChecked.LISTING)
            if self.gitea_fails:
                dump.write_bytes(b'PK half')
                return Completed(1, stderr='[F] Failed to include data directory')
            write_gitea_zip(dump)
            return Completed(0)

        def fake_run(argv, **options):
            argv = [str(a) for a in argv]
            if argv[0] == 'rsync':
                Path(argv[-1]).mkdir(parents=True, exist_ok=True)
            elif argv[0] == 'tar':
                Path(argv[2]).write_bytes(b'secrets')
            return Completed(0)
        with patch.object(admin, 'DATA', self.data), patch.object(admin, 'GITEA_DUMP', dump), \
             patch.object(admin, 'compose', fake_compose), patch.object(admin, 'run', fake_run), \
             patch.object(admin.time, 'sleep', lambda seconds: None), \
             patch.object(admin.restorecheck, 'live_counts', lambda: next(looks)), \
             patch.object(admin.restorecheck, 'prove', fake_prove), \
             patch.object(admin, 'archive_homes', fake_homes), \
             patch.object(admin, 'atomic_write', lambda path, body, mode=0o600: Path(path).write_text(body)):
            return admin.take_snapshot(self.base, {'backup_retention_days': 14})

    def test_a_finished_snapshot_holds_both_dumps_and_a_manifest_that_matches(self):
        complete = self.take()
        self.assertRegex(complete.name, r'^\d{8}T\d{6}Z$')
        manifest = json.loads((complete / 'SHA256.json').read_text())
        for name in ('c3t.dump', 'gitea.zip', 'secrets.tar.gz', 'identity-ledger.json'):
            self.assertIn(name, manifest)
        self.assertEqual(admin.snapshot_damage(complete), '')

    def test_row_counts_are_written_down_and_a_table_in_use_is_marked_as_such(self):
        complete = self.take()
        rows = json.loads((complete / 'rows.json').read_text())
        self.assertEqual(rows['tables'], {'cadets': 34})
        self.assertEqual(rows['moved'], {'audit_log': [369, 370]})
        self.assertIn('rows.json', json.loads((complete / 'SHA256.json').read_text()))

    def test_home_archives_are_in_the_manifest_so_the_doctor_checks_them_too(self):
        complete = self.take()
        manifest = json.loads((complete / 'SHA256.json').read_text())
        self.assertIn('homes/a.cadet.tar.gz', manifest)
        self.assertIn('homes.json', manifest)
        self.assertEqual(admin.snapshot_damage(complete), '')
        (complete / 'homes/a.cadet.tar.gz').write_bytes(b'changed')
        self.assertIn('homes/a.cadet.tar.gz', admin.snapshot_damage(complete))

    def test_the_snapshot_is_restored_before_it_is_called_complete(self):
        complete = self.take()
        (folder, name, files), = self.rehearsed
        self.assertTrue(folder.endswith('.partial'), 'rehearse first, name it afterwards')
        self.assertEqual(name, complete.name)
        self.assertIn('SHA256.json', files, 'the rehearsal is of the finished article')

    def test_a_snapshot_that_does_not_restore_is_never_labelled_complete(self):
        self.rehearsal_fails = True
        with self.assertRaises(ValueError) as caught:
            self.take()
        self.assertIn('does not restore', str(caught.exception))
        self.assertEqual(list(self.base.iterdir()), [])

    def test_a_run_that_fails_leaves_no_half_snapshot_and_no_dump_file(self):
        self.gitea_fails = True
        with self.assertRaises(ValueError):
            self.take()
        self.assertEqual(list(self.base.iterdir()), [],
                         'three of these, each a full database dump, were found on 1 DEC 2026')
        self.assertFalse((self.data / 'gitea/c3t-backup.zip').exists())

    def test_wreckage_from_runs_that_died_is_cleared_first(self):
        for name in ('20261115T070032Z.partial', '20261122T070032Z.partial'):
            (self.base / name).mkdir()
            (self.base / name / 'c3t.dump').write_bytes(b'PGDMP')
        complete = self.take()
        self.assertEqual([p.name for p in self.base.iterdir()], [complete.name])

    def test_two_backups_cannot_run_at_once(self):
        lock = self.tmp / 'backup.lock'
        with patch.object(admin, 'BACKUP_LOCK', lock):
            held = admin.backup_lock()
            try:
                with self.assertRaises(ValueError) as caught:
                    admin.backup_lock()
                self.assertIn('already running', str(caught.exception))
            finally:
                held.close()
            admin.backup_lock().close()


class DoctorSaysWhyThereIsNoBackup(unittest.TestCase):
    """The check said "the weekly timer is not running" for every cause.

    From 15 NOV 2026 the timer ran on time each Sunday and the service failed. The one
    sentence on offer pointed at the unit that was working.
    """

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)

    def snapshot(self, days_old):
        taken = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_old, minutes=5)
        folder = self.base / taken.strftime('%Y%m%dT%H%M%SZ')
        folder.mkdir()
        (folder / 'c3t.dump').write_bytes(b'PGDMP and the rest')
        (folder / 'SHA256.json').write_text(json.dumps(
            {'c3t.dump': admin.file_hash(folder / 'c3t.dump')}))
        return folder

    def check(self, service='inactive', timer='active', proof='rehearsed'):
        def fake_run(argv, **kwargs):
            if argv[:2] == ['systemctl', 'is-failed']:
                return Completed(0, service + '\n')
            if argv[:2] == ['systemctl', 'is-active']:
                return Completed(0, timer + '\n')
            raise AssertionError(argv)

        def fake_proof(name):
            if proof == 'rehearsed':
                return {'snapshot': name, 'ok': True}
            if proof == 'failed':
                return {'snapshot': name, 'ok': False, 'error': 'cadets came back with 0 row(s), not 34'}
            return None
        with patch.object(admin, 'BACKUPS', self.base), patch.object(admin, 'run', fake_run), \
             patch.object(admin.restorecheck, 'proof_of', fake_proof):
            return admin.check_backup()

    def test_a_failing_service_is_named_as_the_service(self):
        self.snapshot(23)
        with self.assertRaises(ValueError) as caught:
            self.check(service='failed')
        message = str(caught.exception)
        self.assertIn('23 days old', message)
        self.assertIn('c3t-backup.service is failing', message)
        self.assertNotIn('timer is not running', message)
        self.assertIn('sudo c3tctl backup', message, 'a failure with no remedy is a complaint')

    def test_a_stopped_timer_is_named_as_the_timer(self):
        self.snapshot(12)
        with self.assertRaises(ValueError) as caught:
            self.check(timer='inactive')
        self.assertIn('c3t-backup.timer is not running', str(caught.exception))

    def test_a_recent_snapshot_passes_and_says_it_was_read_back(self):
        self.snapshot(8), self.snapshot(1)
        said = self.check()
        self.assertIn('2 kept', said)
        self.assertIn('restore rehearsed', said)

    def test_a_snapshot_nobody_has_restored_is_not_counted_as_a_backup(self):
        self.snapshot(1)
        with self.assertRaises(ValueError) as caught:
            self.check(proof=None)
        self.assertIn('never been restored', str(caught.exception))
        self.assertIn('sudo c3tctl restore --verify', str(caught.exception))

    def test_a_snapshot_that_failed_its_rehearsal_says_what_did_not_come_back(self):
        self.snapshot(1)
        with self.assertRaises(ValueError) as caught:
            self.check(proof='failed')
        self.assertIn('failed its restore rehearsal', str(caught.exception))
        self.assertIn('cadets came back with 0', str(caught.exception))

    def test_a_recent_snapshot_that_has_changed_since_fails(self):
        folder = self.snapshot(1)
        (folder / 'c3t.dump').write_bytes(b'PGDMP and something else')
        with self.assertRaises(ValueError) as caught:
            self.check()
        self.assertIn('no longer matches its manifest: c3t.dump', str(caught.exception))

    def test_a_recent_snapshot_that_lost_a_file_fails(self):
        folder = self.snapshot(1)
        (folder / 'c3t.dump').unlink()
        with self.assertRaises(ValueError) as caught:
            self.check()
        self.assertIn('has lost c3t.dump', str(caught.exception))

    def test_no_snapshot_at_all_says_how_to_take_one(self):
        with self.assertRaises(ValueError) as caught:
            self.check()
        self.assertIn('sudo c3tctl backup', str(caught.exception))


restorecheck = admin.restorecheck


class RehearsalHoldsTheRestoreToRecordedCounts(unittest.TestCase):
    def test_psql_output_becomes_counts_and_noise_is_ignored(self):
        self.assertEqual(restorecheck.parse_counts('cadets|34\n\naudit_log|369\nnot a row\nx|y\n'),
                         {'cadets': 34, 'audit_log': 369})

    def test_two_looks_that_agree_are_recorded_as_exact(self):
        recorded = restorecheck.recorded_counts({'cadets': 34, 'tasks': 526}, {'cadets': 34, 'tasks': 526})
        self.assertEqual(recorded, {'tables': {'cadets': 34, 'tasks': 526}, 'moved': {}})

    def test_a_table_that_moved_during_the_dump_is_not_given_a_single_number(self):
        recorded = restorecheck.recorded_counts({'cadets': 34, 'audit_log': 369},
                                                {'cadets': 34, 'audit_log': 371})
        self.assertEqual(recorded['tables'], {'cadets': 34})
        self.assertEqual(recorded['moved'], {'audit_log': [369, 371]})

    def test_a_restore_that_matches_has_nothing_to_report(self):
        expected = {'tables': {'cadets': 34}, 'moved': {'audit_log': [369, 371]}}
        for audit in (369, 370, 371):
            self.assertEqual(restorecheck.compare_counts({'cadets': 34, 'audit_log': audit}, expected), [])

    def test_a_short_table_a_missing_table_and_an_impossible_count_are_each_named(self):
        expected = {'tables': {'cadets': 34, 'tasks': 526}, 'moved': {'audit_log': [369, 371]}}
        wrong = restorecheck.compare_counts({'cadets': 33, 'audit_log': 400}, expected)
        self.assertEqual(len(wrong), 3)
        self.assertIn('cadets came back with 33 row(s), not 34', wrong)
        self.assertIn('tasks did not come back at all', wrong)
        self.assertTrue(any('audit_log' in line and '369-371' in line for line in wrong))


class GiteaDumpIsLaidOutTheWayARestoreNeeds(unittest.TestCase):
    """`gitea dump` has no restore command. This is the restore, and it is the code the
    weekly rehearsal runs, so the written procedure can point at something that works.

    The procedure it replaces told the reader to run `gitea restore-repo`, which restores a
    different kind of archive altogether. Nobody had tried it.
    """

    SQL = ('CREATE TABLE `user` (`id` INTEGER PRIMARY KEY, `name` TEXT, `type` INTEGER);\n'
           # Two people and an organisation, which Gitea keeps in the same table.
           "INSERT INTO `user` VALUES (1, 'c3t-platform', 0), (2, 'a.cadet', 0), (3, 'c3t', 1);\n"
           'CREATE TABLE `repository` (`id` INTEGER PRIMARY KEY, `owner_name` TEXT, '
           '`lower_name` TEXT, `is_empty` INTEGER);\n'
           "INSERT INTO `repository` VALUES (1, 'c3t', 'c3t-roster', 0);\n")

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def archive(self, sql=None, extra=None):
        import zipfile
        path = self.tmp / 'gitea.zip'
        with zipfile.ZipFile(path, 'w') as bundle:
            bundle.writestr('gitea-db.sql', self.SQL if sql is None else sql)
            bundle.writestr('app.ini', '[database]\nDB_TYPE = sqlite3\n')
            bundle.writestr('data/gitea.db', b'a copy of a live sqlite file, not to be trusted')
            bundle.writestr('data/avatars/1', b'png')
            bundle.writestr('repos/c3t/c3t-roster.git/HEAD', 'ref: refs/heads/main\n')
            for name, body in (extra or {}).items():
                bundle.writestr(name, body)
        return path

    def test_every_part_lands_where_gitea_looks_for_it(self):
        data = self.tmp / 'data'
        laid_out = restorecheck.lay_out_gitea(self.archive(), data)
        self.assertEqual((data / 'gitea/conf/app.ini').read_text(), '[database]\nDB_TYPE = sqlite3\n')
        self.assertTrue((data / 'gitea/avatars/1').is_file())
        self.assertTrue((data / 'git/repositories/c3t/c3t-roster.git/HEAD').is_file())
        self.assertTrue((data / 'gitea/log').is_dir(), 'Gitea will not start without its log directory')
        self.assertEqual(laid_out, {'users': 2, 'repositories': [('c3t', 'c3t-roster', False)]})
        self.assertFalse((self.tmp / 'data.unpacked').exists(), 'the unpacked dump holds every repository')

    def test_the_database_is_rebuilt_from_the_sql_not_taken_from_the_live_copy(self):
        import sqlite3
        data = self.tmp / 'data'
        restorecheck.lay_out_gitea(self.archive(), data)
        rebuilt = sqlite3.connect(data / 'gitea/gitea.db')
        self.addCleanup(rebuilt.close)
        self.assertEqual(rebuilt.execute('select name from user order by id').fetchall(),
                         [('c3t-platform',), ('a.cadet',), ('c3t',)])

    def test_sql_that_does_not_load_is_a_dump_that_does_not_restore(self):
        with self.assertRaises(ValueError) as caught:
            restorecheck.lay_out_gitea(self.archive(sql='CREATE TABLE user (;\n'), self.tmp / 'data')
        self.assertIn('does not load', str(caught.exception))

    def test_a_dump_that_names_a_path_outside_itself_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            restorecheck.lay_out_gitea(self.archive(extra={'../../etc/cron.d/x': 'boom'}), self.tmp / 'data')
        self.assertIn('outside itself', str(caught.exception))
        self.assertFalse((self.tmp / 'data').exists() and any((self.tmp / 'data').iterdir()))

    def test_gitea_into_will_not_write_over_a_gitea_that_is_there(self):
        occupied = self.tmp / 'gitea'
        (occupied / 'gitea').mkdir(parents=True)
        (occupied / 'gitea/gitea.db').write_bytes(b'the real one')
        snapshot = self.tmp / 'backups/20261201T224141Z'
        snapshot.mkdir(parents=True)
        with patch.object(admin, 'BACKUPS', self.tmp / 'backups'):
            with self.assertRaises(ValueError) as caught:
                admin.restore(gitea_into=str(occupied))
        self.assertIn('not empty', str(caught.exception))
        self.assertEqual((occupied / 'gitea/gitea.db').read_bytes(), b'the real one')

    def test_an_unknown_snapshot_name_lists_the_ones_there_are(self):
        (self.tmp / 'backups/20261201T224141Z').mkdir(parents=True)
        with patch.object(admin, 'BACKUPS', self.tmp / 'backups'):
            with self.assertRaises(ValueError) as caught:
                admin.restore(verify=True, snapshot='20260101T000000Z')
        self.assertIn('20261201T224141Z', str(caught.exception))


class DatabaseRehearsal(unittest.TestCase):
    COUNTS = 'cadets|34\npractices|111\n'

    def rehearse(self, restore_status=0, grants='t|f|t\n', counts=None, expected=None, ready_after=2):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        dump = tmp / 'c3t.dump'
        dump.write_bytes(b'PGDMP')
        self.argvs, polls = [], {'n': 0}

        def fake_run(argv, **options):
            argv = [str(a) for a in argv]
            self.argvs.append(argv)
            if argv[:2] == ['docker', 'run']:
                return Completed(0, 'container-id\n')
            if 'pg_isready' in argv:
                polls['n'] += 1
                return Completed(0 if polls['n'] >= ready_after else 2)
            if 'pg_restore' in argv:
                return Completed(restore_status, stderr='pg_restore: error: could not execute query: '
                                 'ERROR:  role "c3t_api" does not exist' if restore_status else '')
            if 'psql' in argv and 'has_table_privilege' in argv[-1]:
                return Completed(0, grants)
            if 'psql' in argv:
                return Completed(0, self.COUNTS if counts is None else counts)
            return Completed(0)
        with patch.object(restorecheck, 'run', fake_run), \
             patch.object(restorecheck, 'pinned_image', lambda key: 'postgres@sha256:pinned'), \
             patch.object(restorecheck.time, 'sleep', lambda seconds: None):
            return restorecheck.postgres(dump, tmp, expected)

    def started(self):
        return next(argv for argv in self.argvs if argv[:2] == ['docker', 'run'])

    def removed(self):
        return [argv for argv in self.argvs if argv[:3] == ['docker', 'rm', '-f']]

    def test_a_good_restore_reports_what_came_back(self):
        result = self.rehearse(expected={'tables': {'cadets': 34, 'practices': 111}, 'moved': {}})
        self.assertEqual(result, {'tables': 2, 'rows': 145, 'compared': 'exact'})

    def test_the_command_rehearsed_is_the_one_the_restore_document_gives(self):
        # A procedure nobody runs drifts. This is the command a person will type on the day,
        # and it is the one run against every snapshot.
        self.rehearse()
        argv = next(argv for argv in self.argvs if 'pg_restore' in argv)
        self.assertIn(' '.join(argv[argv.index('pg_restore'):]), admin.RESTORE_GUIDE)

    def test_the_scratch_database_has_no_network_and_none_of_the_ranges_storage(self):
        self.rehearse()
        argv = self.started()
        self.assertEqual(argv[argv.index('--network') + 1], 'none')
        mounts = [argv[i + 1] for i, word in enumerate(argv) if word == '-v']
        self.assertTrue(mounts)
        for mount in mounts:
            self.assertNotIn('/srv/c3t', mount)
            self.assertNotIn('/etc/c3t', mount, 'the rehearsal uses throwaway passwords, not the real ones')
            self.assertTrue(mount.endswith(':ro'), mount)
        self.assertIn('postgres@sha256:pinned', argv)

    def test_it_is_initialised_by_the_same_script_as_the_real_database(self):
        self.rehearse()
        self.assertTrue(any('db-init.sh:/docker-entrypoint-initdb.d/10-init.sh:ro' in word
                            for word in self.started()))

    def test_readiness_is_asked_over_tcp_so_the_init_scripts_have_finished(self):
        self.rehearse(ready_after=3)
        polls = [argv for argv in self.argvs if 'pg_isready' in argv]
        self.assertEqual(len(polls), 3)
        self.assertIn('127.0.0.1', polls[0])

    def test_the_container_is_removed_whether_or_not_the_restore_worked(self):
        self.rehearse()
        self.assertTrue(self.removed())
        with self.assertRaises(ValueError) as caught:
            self.rehearse(restore_status=1)
        self.assertIn('role "c3t_api" does not exist', str(caught.exception))
        self.assertTrue(self.removed())

    def test_a_restore_that_loses_rows_fails_and_names_the_table(self):
        with self.assertRaises(ValueError) as caught:
            self.rehearse(counts='cadets|33\npractices|111\n',
                          expected={'tables': {'cadets': 34, 'practices': 111}, 'moved': {}})
        self.assertIn('cadets came back with 33 row(s), not 34', str(caught.exception))

    def test_a_restore_that_widens_the_read_only_role_fails(self):
        with self.assertRaises(ValueError) as caught:
            self.rehearse(grants='t|t|t\n')
        self.assertIn('privileges did not survive', str(caught.exception))

    def test_an_old_snapshot_with_no_recorded_counts_still_restores_and_says_so(self):
        self.assertEqual(self.rehearse()['compared'], 'not recorded')


class RehearsalsAreRecordedBySnapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = self.tmp / 'backups/20261201T224141Z'
        self.folder.mkdir(parents=True)
        (self.tmp / 'scratch').mkdir()

    def prove(self, folder=None, gitea_error=None, **kwargs):
        def fake_gitea(archive, scratch):
            if gitea_error:
                raise ValueError(gitea_error)
            return {'users': 29, 'repositories': 3, 'commits': 276}
        with patch.object(restorecheck, 'PROOF', self.tmp / 'restore-proof.json'), \
             patch.object(restorecheck, 'SCRATCH', self.tmp / 'scratch'), \
             patch.object(restorecheck, 'postgres',
                          lambda dump, scratch, expected=None: {'tables': 22, 'rows': 1400, 'compared': 'exact'}), \
             patch.object(restorecheck, 'gitea', fake_gitea), \
             patch.object(restorecheck, 'secrets_archive', lambda path: {'files': 30}):
            try:
                return restorecheck.prove(folder or self.folder, **kwargs)
            finally:
                self.recorded = restorecheck.proofs()

    def test_a_rehearsal_that_works_is_recorded_under_the_snapshots_name(self):
        proof = self.prove()
        self.assertTrue(proof['ok'])
        self.assertEqual(list(self.recorded), ['20261201T224141Z'])
        self.assertIn('22 tables and 1400 rows', restorecheck.describe(proof))
        self.assertIn('3 repositories, 276 commits', restorecheck.describe(proof))

    def test_a_rehearsal_that_fails_is_recorded_too_and_then_raised(self):
        with self.assertRaises(ValueError) as caught:
            self.prove(gitea_error='repositories came back with no history: c3t/c3t-roster')
        self.assertIn('does not restore', str(caught.exception))
        self.assertFalse(self.recorded['20261201T224141Z']['ok'])
        self.assertIn('no history', self.recorded['20261201T224141Z']['error'])

    def test_rehearsing_an_older_snapshot_does_not_unprove_the_newest(self):
        older = self.tmp / 'backups/20261108T070032Z'
        older.mkdir()
        self.prove()
        self.prove(folder=older)
        self.assertEqual(sorted(self.recorded), ['20261108T070032Z', '20261201T224141Z'])
        self.assertTrue(all(row['ok'] for row in self.recorded.values()))

    def test_a_snapshot_still_being_written_is_recorded_under_the_name_it_will_have(self):
        partial = self.tmp / 'backups/20261208T070030Z.partial'
        partial.mkdir()
        self.prove(folder=partial, name='20261208T070030Z')
        self.assertIn('20261208T070030Z', self.recorded)

    def test_nothing_readable_is_left_in_the_scratch_directory(self):
        self.prove()
        self.assertEqual(list((self.tmp / 'scratch').iterdir()), [])


class RestoreRehearsalCannotReachProduction(unittest.TestCase):
    """The property that makes this safe on a practice night is structural. Keep it so."""

    def test_the_gitea_container_has_no_network_and_only_the_scratch_copy(self):
        # The database container is held to the same thing in DatabaseRehearsal.
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        started = []

        def fake_run(argv, **options):
            if list(argv[:2]) == ['docker', 'run']:
                started.append([str(word) for word in argv])
            return subprocess.CompletedProcess(argv, 0, '0\n', '')
        with patch.object(restorecheck, 'lay_out_gitea',
                          lambda archive, data, owner=None: {'users': 0, 'repositories': []}), \
             patch.object(restorecheck, 'run', fake_run), \
             patch.object(restorecheck, 'pinned_image', lambda key: 'gitea@sha256:pinned'):
            restorecheck.gitea(tmp / 'gitea.zip', tmp)
        (argv,) = started
        self.assertEqual(argv[argv.index('--network') + 1], 'none')
        self.assertEqual([argv[i + 1] for i, word in enumerate(argv) if word == '-v'],
                         [f"{tmp / 'gitea-data'}:/data"], 'the scratch copy, and nothing of the range')
        self.assertIn('gitea@sha256:pinned', argv)

    def test_the_only_thing_asked_of_the_live_database_is_a_count(self):
        asked = []

        def fake_compose(*args, **options):
            asked.append(args)
            return subprocess.CompletedProcess(args, 0, 'cadets|34\n', '')
        with patch.object(restorecheck, 'compose', fake_compose):
            restorecheck.live_counts()
        (args,) = asked
        self.assertEqual(args[:4], ('exec', '-T', 'c3t-db', 'psql'))
        self.assertEqual(args[-2:], ('-c', restorecheck.COUNT_ROWS))
        self.assertTrue(restorecheck.COUNT_ROWS.upper().startswith('SELECT'))

    def test_production_gitea_uid_matches_compose(self):
        compose_file = yaml.safe_load((ROOT / 'deploy/compose.yml').read_text())
        self.assertEqual(str(restorecheck.GITEA_UID),
                         compose_file['services']['c3t-gitea']['environment']['USER_UID'])
        self.assertNotEqual(restorecheck.GITEA_UID, restorecheck.GITEA_IMAGE_UID)


class TheRestoreDocumentSaysWhatTheRehearsalDoes(unittest.TestCase):
    """A procedure nobody runs drifts. This one named a Gitea command that restores a
    different kind of archive, a path inside a container that does not exist there, and put
    the secrets back in the one position that locks the API out of its database."""

    GUIDE = admin.RESTORE_GUIDE

    def test_the_dump_is_read_by_root_not_by_the_shell_that_called_sudo(self):
        line = next(l for l in self.GUIDE.splitlines() if 'pg_restore' in l)
        self.assertRegex(line, r'sudo sh -c ".*< /var/lib/c3t/backups/NAME/c3t\.dump"')

    def test_gitea_is_put_back_by_the_command_that_is_rehearsed(self):
        self.assertIn('sudo c3tctl restore --gitea-into /srv/c3t/gitea --snapshot NAME', self.GUIDE)
        self.assertNotIn('gitea restore-repo --repo_dir', self.GUIDE)

    def test_secrets_go_back_before_the_range_is_built(self):
        first = self.GUIDE.index('secrets.tar.gz -C /etc')
        self.assertLess(first, self.GUIDE.index('### 3. The database'))
        self.assertIn('only then: sudo ./deploy.sh', self.GUIDE)

    def test_every_restore_command_it_gives_is_one_the_tool_takes(self):
        # Through the real parser, whole: a pattern over the text saw only the first flag on
        # each line, so --snapshot was never checked.
        import shlex
        commands = [line.split('c3tctl ', 1)[1] for line in self.GUIDE.splitlines()
                    if 'sudo c3tctl restore' in line]
        self.assertGreaterEqual(len(commands), 3)
        for command in commands:
            with self.subTest(command=command):
                taken = []
                with patch.object(sys, 'argv', ['c3tctl', *shlex.split(command)]), \
                     patch.object(admin.os, 'geteuid', lambda: 0), \
                     patch.object(admin, 'restore', lambda *given: taken.append(given)):
                    admin.main()
                self.assertEqual(len(taken), 1)


attention = module('host_attention_tests', ROOT / 'deploy/host/attention.py')


class TheBriefReachesTheDashboard(unittest.TestCase):
    """It said a backup had failed for three weeks, in three places, all of them terminals."""

    PAYLOAD = {'at': '2026-12-01T17:41:00-05:00', 'items': [
        {'urgency': 'now', 'kind': 'platform', 'summary': 'c3t-backup.service failed', 'detail': '', 'do': ''},
        {'urgency': 'later', 'kind': 'platform', 'summary': 'Shared demo account is enabled', 'detail': '', 'do': ''}]}

    def publish(self, acknowledged=(), fails=False):
        sent = []

        def fake_request(path, data=None, runner=False):
            if fails:
                raise RuntimeError(path + ': service unavailable')
            sent.append((path, data))
            return {'recorded': True}
        live = {attention.key(row): {'until': None} for row in self.PAYLOAD['items']
                if row['summary'] in acknowledged}
        with patch.object(attention, 'request', fake_request), \
             patch.object(attention, 'acknowledged', lambda now=None: live):
            return attention.publish(self.PAYLOAD), sent

    def test_the_list_is_posted_where_the_dashboard_reads_it(self):
        ok, sent = self.publish()
        self.assertTrue(ok)
        (path, body), = sent
        self.assertEqual(path, '/internal/health-state')
        self.assertEqual(body['name'], 'brief')
        self.assertEqual([row['summary'] for row in body['data']['items']],
                         ['c3t-backup.service failed', 'Shared demo account is enabled'])

    def test_an_item_somebody_cleared_is_cleared_on_the_dashboard_too(self):
        _, sent = self.publish(acknowledged=('Shared demo account is enabled',))
        data = sent[0][1]['data']
        self.assertEqual([row['summary'] for row in data['items']], ['c3t-backup.service failed'])
        self.assertEqual(data['hidden'], 1)

    def test_an_api_that_is_down_does_not_break_the_brief(self):
        ok, _ = self.publish(fails=True)
        self.assertFalse(ok)


class TheBriefNoticesABackupThatIsNotHappening(unittest.TestCase):
    """A failed unit was already reported. A timer that never fires fails nothing."""

    def platform(self, ages):
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        for age in ages:
            taken = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=age, minutes=5)
            (base / taken.strftime('%Y%m%dT%H%M%SZ')).mkdir()
        (base / '20261129T070026Z.partial').mkdir()
        quiet = type('R', (), {'stdout': '', 'returncode': 0})()
        with patch.object(attention, 'BACKUPS', base), \
             patch.object(attention.subprocess, 'run', lambda *a, **k: quiet):
            return [(row['urgency'], row['summary']) for row in attention.platform()
                    if 'backup' in row['summary']]

    def test_what_the_brief_says_about_the_newest_snapshot(self):
        for ages, said, why in (
                ([30, 2], [], 'a recent one says nothing'),
                ([30, 23], [('now', 'The newest backup is 23 days old')], 'a stale one is action required'),
                ([], [('now', 'There is no backup of this range')], 'a half-written one is not a backup')):
            with self.subTest(why=why):
                self.assertEqual(self.platform(ages), said)


class TheEdgeServesAWorkspaceTheWayABrowserNeeds(unittest.TestCase):
    """curl was happy with all of this. A browser refused every part of it.

    The first console block passed "/" upstream for every request, so the websocket arrived
    at ttyd as a request for its front page; it inherited frame-ancestors 'none', which
    forbids putting it in the frame /console puts it in; and it inherited a policy with no
    inline script, for a page that is one file of inline script.
    """

    NGINX = (ROOT / 'deploy/nginx.conf').read_text()

    def block(self, location):
        return self.NGINX.split(f'location {location} {{', 1)[1].split('\n    }', 1)[0]

    def policy(self, location):
        return re.search(r'add_header Content-Security-Policy "([^"]+)"', self.block(location)).group(1)

    def test_the_path_after_the_prefix_reaches_the_workspace(self):
        for prefix, variable in (('/console/term/', '$console_upstream'), ('/desktop/vnc/', '$desktop_upstream')):
            block = self.block(prefix)
            with self.subTest(prefix=prefix):
                self.assertIn(f'rewrite ^{prefix}(.*)$ /$1 break;', block)
                # No URI on proxy_pass: with a variable, one given here replaces the request's.
                self.assertIn(f'proxy_pass http://{variable};', block)
                self.assertNotIn(f'proxy_pass http://{variable}/;', block)

    def test_both_may_be_framed_by_this_origin_and_by_nothing_else(self):
        for prefix in ('/console/term/', '/desktop/vnc/', '= /workspace-down.html'):
            with self.subTest(prefix=prefix):
                self.assertIn("frame-ancestors 'self'", self.policy(prefix))
                self.assertNotIn("frame-ancestors 'none'", self.policy(prefix))

    def test_neither_may_talk_to_anything_but_this_origin(self):
        for prefix in ('/console/term/', '/desktop/vnc/'):
            policy = self.policy(prefix)
            with self.subTest(prefix=prefix):
                self.assertIn("default-src 'self'", policy)
                self.assertIn("connect-src 'self'", policy)
                self.assertNotIn('http', policy)
                self.assertNotIn('*', policy)
                self.assertNotIn("'unsafe-eval'", policy)

    def test_the_desktop_runs_no_inline_script_and_the_shell_is_allowed_its_own(self):
        self.assertIn("script-src 'self';", self.policy('/desktop/vnc/'))
        self.assertIn("script-src 'self' 'unsafe-inline'", self.policy('/console/term/'))

    def test_a_policy_from_inside_the_workspace_cannot_replace_the_edges(self):
        for prefix in ('/console/term/', '/desktop/vnc/'):
            with self.subTest(prefix=prefix):
                self.assertIn('proxy_hide_header Content-Security-Policy;', self.block(prefix))
                self.assertIn('proxy_hide_header X-Frame-Options;', self.block(prefix))

    def test_each_is_authorised_by_its_own_subrequest_which_the_outside_cannot_call(self):
        for prefix, check, endpoint in (('/console/term/', '/console-authorize', '/console/auth'),
                                        ('/desktop/vnc/', '/desktop-authorize', '/desktop/auth')):
            with self.subTest(prefix=prefix):
                self.assertIn(f'auth_request {check};', self.block(prefix))
                inner = self.block(f'= {check}')
                self.assertIn('internal;', inner)
                self.assertIn(f'proxy_pass http://c3t-web:8000{endpoint};', inner)

    def test_a_workspace_that_is_not_running_gets_an_explanation_not_a_502(self):
        for prefix in ('/console/term/', '/desktop/vnc/'):
            self.assertIn('error_page 502 503 504 /workspace-down.html;', self.block(prefix))
        self.assertIn('internal;', self.block('= /workspace-down.html'))

    def test_the_image_builds_the_entry_page_the_desktop_frame_asks_for(self):
        dockerfile = (ROOT / 'deploy/workspace/Dockerfile').read_text()
        self.assertIn('c3t-novnc-entry.py /usr/share/novnc', dockerfile)


class NoVncGetsAnEntryPageWithNoInlineScript(unittest.TestCase):
    PAGE = ('<html><head><link rel="stylesheet" href="app/styles/base.css">\n'
            '<script type="module" crossorigin="anonymous" src="app/error-handler.js"></script>\n'
            '<script type="module">\n  import UI from "./app/ui.js";\n  UI.start();\n</script>\n'
            '</head><body></body></html>')

    def build(self, page):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / 'vnc.html').write_text(page)
        result = subprocess.run([sys.executable, str(ROOT / 'deploy/workspace/novnc-entry.py'), str(root)],
                                capture_output=True, text=True)
        return root, result

    def test_the_inline_module_moves_to_a_file_and_the_page_points_at_it(self):
        root, result = self.build(self.PAGE)
        self.assertEqual(result.returncode, 0, result.stderr)
        entry = (root / 'c3t.html').read_text()
        self.assertIn('<script type="module" crossorigin="anonymous" src="c3t-start.js"></script>', entry)
        self.assertNotIn('UI.start()', entry)
        self.assertIn('import UI from "./app/ui.js";', (root / 'c3t-start.js').read_text())
        self.assertEqual((root / 'vnc.html').read_text(), self.PAGE, 'the packaged page is left alone')

    def test_a_page_that_changed_shape_fails_the_build_rather_than_shipping(self):
        for page in (self.PAGE.replace('<script type="module">', '<script type="module" src="x.js">'),
                     self.PAGE + '<script type="module">second()</script>'):
            _, result = self.build(page)
            self.assertNotEqual(result.returncode, 0)

    def test_noVNC_is_left_to_find_its_own_socket(self):
        # It resolves the path against its own page, which is already under /desktop/vnc/.
        # A path here would be joined onto that and miss.
        defaults = json.loads((ROOT / 'deploy/workspace/novnc-defaults.json').read_text())
        self.assertNotIn('path', defaults)
        self.assertTrue(defaults['autoconnect'])
        self.assertEqual(defaults['resize'], 'remote')


class DesktopFirewallTests(ConsoleFirewallTests):
    """The same two rules for the desktop, where more is at stake: a target that could open
    6080 would be looking at the screen of the cadet attacking it, and typing on it."""

    def rules(self):
        import firewall
        written, _ = super().rules()
        return written, firewall.DESKTOP_PORT

    SERVED_AS = 'DESKTOP_PORT'


class CadetHomesAreInTheBackup(unittest.TestCase):
    """The handbook told every cadet "your home is backed up weekly". No snapshot held one.

    The find and tar here are the real ones, run against a real directory. Only the change
    of user is taken out, since a test is not root.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.homes = self.tmp / 'workspaces'
        self.homes.mkdir()
        self.owners = {}

    def home(self, user, files=None):
        folder = self.homes / user
        folder.mkdir()
        for name, body in (files or {}).items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        self.owners[user] = (os.getuid(), os.getgid())
        return folder

    def archive(self, **limits):
        def unprivileged(script, home, owner, **kwargs):
            return subprocess.run(['sh', '-c', script], cwd=home, stdin=subprocess.DEVNULL, **kwargs)
        patches = [patch.object(admin, 'HOMES', self.homes),
                   patch.object(admin, 'home_owners', lambda: dict(self.owners)),
                   patch.object(admin, 'as_owner', unprivileged)]
        patches += [patch.object(admin, name, value) for name, value in limits.items()]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.out = self.tmp / 'homes'
        return admin.archive_homes(self.out)

    def names(self, user):
        import tarfile
        with tarfile.open(self.out / f'{user}.tar.gz') as bundle:
            return {member.name: member for member in bundle}

    def test_work_is_kept_and_downloads_and_caches_are_not(self):
        self.home('a.cadet', {'notes/week1.md': b'# recon\n', 'exploit.py': b'print(1)\n',
                              '.cache/mozilla/blob': b'x' * 2000, 'rockyou.txt': b'x' * 3000})
        result = self.archive(HOME_SELECT=admin.HOME_SELECT.replace(f'-{admin.HOME_FILE_LIMIT_KB}k', '-2k'))
        held = self.names('a.cadet')
        self.assertIn('./notes/week1.md', held)
        self.assertIn('./exploit.py', held)
        self.assertNotIn('./rockyou.txt', held, 'over the per-file limit')
        self.assertFalse(any('.cache' in name for name in held))
        self.assertEqual(result['included']['a.cadet']['files'], 2)
        self.assertEqual(result['skipped'], {})

    def test_a_symlink_is_kept_as_a_link_and_never_followed(self):
        secret = self.tmp / 'secret'
        secret.write_text('flag derivation key')
        folder = self.home('a.cadet', {'notes.md': b'x'})
        (folder / 'sneaky').symlink_to(secret)
        self.archive()
        member = self.names('a.cadet')['./sneaky']
        self.assertTrue(member.issym())
        self.assertEqual(member.size, 0, 'the link, not what it points at')

    def test_a_file_the_owner_cannot_read_costs_them_that_file_and_nothing_else(self):
        # Two of the first seventeen real homes had one: sudo is theirs in the workspace.
        folder = self.home('a.cadet', {'notes.md': b'kept', 'recon.sh': b'root wrote this'})
        (folder / 'recon.sh').chmod(0)
        self.addCleanup((folder / 'recon.sh').chmod, 0o600)
        if os.access(folder / 'recon.sh', os.R_OK):
            self.skipTest('running as a user that can read anything')
        result = self.archive()
        self.assertEqual(result['included']['a.cadet']['unreadable'], 1)
        self.assertIn('./notes.md', self.names('a.cadet'))

    def test_the_archives_are_private_and_the_demo_account_is_left_out(self):
        self.home('a.cadet', {'notes.md': b'x'})
        self.home('demo', {'scratch': b'wiped nightly'})
        result = self.archive()
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ['a.cadet.tar.gz'])
        self.assertEqual((self.out / 'a.cadet.tar.gz').stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.out).stat().st_mode & 0o777, 0o700)
        self.assertNotIn('demo', result['included'])
        self.assertNotIn('demo', result['skipped'])

    def test_a_home_too_large_to_hold_is_named_and_the_rest_still_go_in(self):
        self.home('a.hoarder', {'big.bin': b'x' * 4000})
        self.home('b.cadet', {'notes.md': b'x' * 10})
        result = self.archive(HOME_LIMIT_BYTES=1000)
        self.assertIn('b.cadet', result['included'])
        self.assertIn('the limit is', result['skipped']['a.hoarder'])
        self.assertFalse((self.out / 'a.hoarder.tar.gz').exists())

    def test_when_the_total_is_reached_the_smallest_homes_were_taken_first(self):
        self.home('a.small', {'n': b'x' * 100})
        self.home('b.medium', {'n': b'x' * 400})
        self.home('c.large', {'n': b'x' * 900})
        result = self.archive(HOMES_LIMIT_BYTES=600)
        self.assertEqual(sorted(result['included']), ['a.small', 'b.medium'])
        self.assertIn('c.large', result['skipped'])

    def test_a_home_nobody_on_the_roster_owns_is_named_unless_it_is_empty(self):
        self.home('a.cadet', {'notes.md': b'x'})
        (self.homes / 'visitor03').mkdir()
        stray = self.homes / 'l.unknown'
        stray.mkdir()
        (stray / 'file').write_text('x')
        result = self.archive()
        self.assertEqual(list(result['skipped']), ['l.unknown'])

    def test_departed_accounts_are_owners_too(self):
        state = [{'uid': 'a.cadet', 'active': True, 'unix_uid': 2001, 'unix_gid': 2001},
                 {'uid': 'b.departed', 'active': False, 'unix_uid': 2002, 'unix_gid': 2002},
                 {'uid': 'c.never', 'active': False}]
        (self.tmp / 'roster-state.json').write_text(json.dumps(state))
        with patch.object(admin, 'DATA', self.tmp):
            self.assertEqual(admin.home_owners(), {'a.cadet': (2001, 2001), 'b.departed': (2002, 2002)})

    def test_each_home_is_read_as_its_owner_from_inside_it(self):
        seen = {}

        def fake_run(argv, **kwargs):
            seen.update(kwargs, argv=argv)
            return Completed(0)
        with patch.object(admin.subprocess, 'run', fake_run):
            admin.as_owner('true', '/srv/c3t/workspaces/a.cadet', (2001, 2001))
        self.assertEqual((seen['user'], seen['group'], seen['extra_groups']), (2001, 2001, []))
        self.assertEqual(seen['cwd'], '/srv/c3t/workspaces/a.cadet',
                         'entered as root: the parent directory is closed to the cadet')

    def test_the_rehearsal_reads_every_home_archive_to_the_end(self):
        self.home('a.cadet', {'notes.md': b'x', 'tool.py': b'y'})
        result = self.archive()
        snapshot = self.tmp
        (snapshot / 'homes.json').write_text(json.dumps(result))
        self.assertEqual(restorecheck.homes(snapshot),
                         {'accounts': 1, 'files': 2, 'recorded': True, 'skipped': 0})
        whole = (self.out / 'a.cadet.tar.gz').read_bytes()
        (self.out / 'a.cadet.tar.gz').write_bytes(whole[:len(whole) // 2])
        with self.assertRaises(ValueError) as caught:
            restorecheck.homes(snapshot)
        self.assertIn('the home of a.cadet does not open', str(caught.exception))

    def test_an_older_snapshot_without_homes_is_reported_not_failed(self):
        self.assertEqual(restorecheck.homes(self.tmp), {'accounts': 0, 'files': 0, 'recorded': False})
        self.assertIn('predates', restorecheck.describe({'homes': restorecheck.homes(self.tmp)}))

    def test_the_handbook_says_what_is_actually_kept(self):
        # The cadet's own handbook, and the limit the archive really applies: the old needle
        # was lower-case and matched a sentence in the XO manual.
        sys.path.insert(0, str(ROOT / 'docs'))
        import manuals
        handbook = manuals.MANUALS['cadet']['body']
        self.assertNotIn('Your home is backed up weekly, not continuously.', handbook)
        self.assertIn(f'Files over {admin.HOME_FILE_LIMIT_KB // 1024} MB', handbook)


class TheDesktopDoesNotGreetACadetWithADialog(unittest.TestCase):
    """The first real desktop opened on "Plugin cpugraph could not be loaded", over black.

    Kali's own panel names five plugins the lean image does not carry, and its wallpaper
    settings are for an older xfdesktop. Neither shows until somebody looks at a desktop,
    so the image build looks: it runs desktop-defaults.py and stops if anything is missing.
    """

    SCRIPT = ROOT / 'deploy/workspace/desktop-defaults.py'
    PANEL = (ROOT / 'deploy/workspace/panel.xml').read_text()
    DOCKERFILE = (ROOT / 'deploy/workspace/Dockerfile').read_text()

    def kinds(self):
        return set(re.findall(r'<property name="plugin-\d+" type="string" value="([a-z0-9-]+)"', self.PANEL))

    def launchers(self):
        return set(re.findall(r'<value type="string" value="([^"]+\.desktop)"', self.PANEL))

    def check(self, without_plugin=None, without_application=None, backdrop=True):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / 'xdg/panel').mkdir(parents=True)
        (root / 'xdg/panel/default.xml').write_text(self.PANEL)
        for folder, names, skip in (('plugins', self.kinds(), without_plugin),
                                    ('applications', {n[:-8] for n in self.launchers()}, without_application)):
            (root / folder).mkdir()
            for name in names - {skip}:
                (root / folder / f'{name}.desktop').write_text('[Desktop Entry]\n')
        if backdrop:
            (root / 'default').write_bytes(b'\xff\xd8' + b'j' * 20000)
        return subprocess.run([sys.executable, str(self.SCRIPT), str(root / 'xdg'), str(root / 'plugins'),
                               str(root / 'applications'), str(root / 'default')],
                              capture_output=True, text=True)

    def test_a_complete_image_passes(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('all present', result.stdout)

    def test_a_plugin_that_is_not_installed_stops_the_build_and_is_named(self):
        result = self.check(without_plugin='cpugraph')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('cpugraph', result.stderr)

    def test_a_launcher_for_something_not_installed_stops_the_build(self):
        result = self.check(without_application='kali-ghidra')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('kali-ghidra.desktop', result.stderr)

    def test_no_wallpaper_stops_the_build(self):
        result = self.check(backdrop=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('black', result.stderr)

    def test_the_panel_offers_nothing_that_cannot_work_in_a_workspace(self):
        # No power manager to manage, no sound, and no lock button: these accounts have no
        # password, so a locked screen stays locked.
        self.assertFalse(self.kinds() & {'power-manager-plugin', 'pulseaudio', 'actions'})
        self.assertNotIn('+lock-screen', self.PANEL)

    def test_what_the_lessons_use_is_one_click_away(self):
        for launcher in ('xfce4-terminal-emulator.desktop', 'firefox-esr.desktop', 'kali-burpsuite.desktop',
                         'org.wireshark.Wireshark.desktop', 'kali-ghidra.desktop'):
            self.assertIn(launcher, self.launchers())

    def test_the_image_installs_what_the_panel_names_and_then_checks(self):
        for package in ('xfce4-cpugraph-plugin', 'xfce4-genmon-plugin', 'xfce4-notifyd', 'kali-desktop-base'):
            self.assertIn(package, self.DOCKERFILE)
        self.assertIn('ln -sf desktop-background /usr/share/images/desktop-base/default', self.DOCKERFILE)
        self.assertIn('COPY deploy/workspace/panel.xml /etc/xdg/xfce4/panel/default.xml', self.DOCKERFILE)
        self.assertLess(self.DOCKERFILE.index('COPY deploy/workspace/panel.xml'),
                        self.DOCKERFILE.index('RUN python3 /usr/local/lib/c3t-desktop-defaults.py'))

    def test_a_terminal_on_the_desktop_opens_on_the_same_card_as_ssh(self):
        import xml.etree.ElementTree as ET
        settings = {p.get('name'): p.get('value') for p in
                    ET.parse(ROOT / 'deploy/workspace/terminal.xml').getroot().iter('property')}
        self.assertEqual(settings['command-login-shell'], 'true')
        self.assertIn('COPY deploy/workspace/terminal.xml '
                      '/etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-terminal.xml', self.DOCKERFILE)

    def test_the_panel_is_well_formed(self):
        import xml.etree.ElementTree as ET
        root = ET.parse(ROOT / 'deploy/workspace/panel.xml').getroot()
        ids = [v.get('value') for v in root.iter('value') if v.get('type') == 'int'][1:]
        defined = [p.get('name')[7:] for p in root.iter('property') if (p.get('name') or '').startswith('plugin-')
                   and p.get('name') != 'plugin-ids']
        self.assertEqual(sorted(ids, key=int), sorted(defined, key=int), 'every id on the panel is defined, and only those')


canary = module('host_canary_tests', ROOT / 'deploy/host/canary.py')


class FakeStream:
    """The far end of a websocket: bytes to hand out, and a record of what was sent."""

    def __init__(self, incoming=b''):
        self.incoming, self.sent, self.closed = incoming, b'', False

    def recv(self, count):
        chunk, self.incoming = self.incoming[:count], self.incoming[count:]
        return chunk

    def sendall(self, data):
        self.sent += data

    def close(self):
        self.closed = True


def server_frame(payload, opcode=0x2, final=True):
    head = bytes([(0x80 if final else 0) | opcode])
    if len(payload) < 126:
        return head + bytes([len(payload)]) + payload
    return head + bytes([126]) + len(payload).to_bytes(2, 'big') + payload


class CanarySpeaksWebsocketLikeABrowser(unittest.TestCase):
    def unmask(self, frame):
        length = frame[1] & 0x7f
        offset = 2
        if length == 126:
            length, offset = int.from_bytes(frame[2:4], 'big'), 4
        elif length == 127:
            length, offset = int.from_bytes(frame[2:10], 'big'), 10
        mask, body = frame[offset:offset + 4], frame[offset + 4:]
        return bytes(b ^ mask[i % 4] for i, b in enumerate(body)), length, frame[1] & 0x80

    def test_what_it_sends_is_masked_and_survives_the_round_trip(self):
        for size in (0, 5, 125, 126, 4000, 70000):
            payload = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
            body, length, masked = self.unmask(canary.encode_frame(payload))
            with self.subTest(size=size):
                self.assertTrue(masked, 'a client that does not mask is refused by every server')
                self.assertEqual((body, length), (payload, size))

    def test_a_message_in_pieces_arrives_whole(self):
        stream = FakeStream(server_frame(b'RFB ', final=False) + server_frame(b'003.008\n', opcode=0x0))
        self.assertEqual(canary.WebSocket(stream).receive(), b'RFB 003.008\n')

    def test_a_ping_is_answered_and_is_not_mistaken_for_the_message(self):
        stream = FakeStream(server_frame(b'are you there', opcode=0x9) + server_frame(b'0hello'))
        self.assertEqual(canary.WebSocket(stream).receive(), b'0hello')
        answer, _, _ = self.unmask(stream.sent)
        self.assertEqual((stream.sent[0] & 0x0f, answer), (0xA, b'are you there'))

    def test_a_socket_that_closes_is_a_failure_not_an_empty_message(self):
        for incoming in (server_frame(b'', opcode=0x8), b'', server_frame(b'0abc')[:3]):
            with self.assertRaises(canary.Failed):
                canary.WebSocket(FakeStream(incoming)).receive()


class CanaryWalksTheWholePath(unittest.TestCase):
    """The browser shell was broken for two weeks while every health check was green.

    Each check asked one component whether it was well. Nothing used them in the order a
    cadet does.
    """

    CARD = 'C3T BFE-Server\n  START HERE\n    c3t  the menu\ndemo@ws-demo:~$ c3t console\n'
    LINK = 'https://172.31.1.2/auth/' + 'a' * 43 + '?next=console'

    def walk(self, printed=None, enabled=True, exchange=(303, 'c3t_session=signed; Path=/'),
             shell_says=None, greeting=b'RFB 003.008\n', pages=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / 'demo-key').write_text('key')
        (tmp / 'demo-account.json').write_text(json.dumps({'enabled': enabled}))
        self.opened = []
        answers = {'/console': (200, b'<iframe src="/console/term/">'),
                   '/console/term/token': (200, b'{"token": ""}'),
                   '/desktop': (200, b'<iframe src="/desktop/vnc/c3t.html">'),
                   '/desktop/vnc/c3t.html': (200, b'<script src="c3t-start.js">'), **(pages or {})}

        def fake_get(address, path, context, cookie=None, timeout=15):
            if path.startswith('/auth/'):
                return exchange[0], {'set-cookie': exchange[1]}, b''
            status, body = answers[path]
            return status, {'content-type': 'application/json' if path.endswith('token') else 'text/html'}, body

        def fake_socket(address, path, cookie, protocol, context, timeout=15):
            self.opened.append((path, protocol, cookie))
            if protocol == 'tty':
                echo = shell_says if shell_says is not None else [b'0echo canary', b'0-1-$((6*7))\r\n',
                                                                   f'0canary-{os.getpid()}'.encode(), b'0-42\r\n']
                return canary.WebSocket(FakeStream(b''.join(server_frame(part) for part in echo)))
            return canary.WebSocket(FakeStream(server_frame(greeting)))
        with patch.object(canary, 'KEY', tmp / 'demo-key'), patch.object(canary, 'DECISION', tmp / 'demo-account.json'), \
             patch.object(canary, 'log_in', lambda address: self.CARD + self.LINK + '\n' if printed is None else printed), \
             patch.object(canary, 'get', fake_get), patch.object(canary, 'open_websocket', fake_socket), \
             patch.object(canary, 'trust', lambda: None), patch.object(canary.time, 'sleep', lambda s: None), \
             patch.object(canary, 'read_config', lambda: {'server_ip': '172.31.1.2'}):
            return canary.run()

    def steps(self, result):
        return [(name, ok) for name, ok, _ in result['steps']]

    def test_a_working_range_passes_every_step_in_the_order_a_cadet_takes_them(self):
        result = self.walk()
        self.assertTrue(result['ok'])
        self.assertEqual(self.steps(result), [('log in', True), ('sign in', True),
                                              ('the shell', True), ('the desktop', True)])
        self.assertEqual([(path, protocol) for path, protocol, _ in self.opened],
                         [('/console/term/ws', 'tty'), ('/desktop/vnc/websockify', 'binary')])
        self.assertTrue(all(cookie == 'c3t_session=signed' for _, _, cookie in self.opened))

    def test_a_login_with_no_card_stops_there_and_says_what_came_back(self):
        result = self.walk(printed='Account disabled or roster out of sync; contact the XO.\n')
        self.assertFalse(result['ok'])
        self.assertEqual(self.steps(result), [('log in', False)])
        self.assertIn('Account disabled', canary.failure(result)[1])
        self.assertEqual(self.opened, [], 'nothing further is attempted on a login that failed')

    def test_a_login_that_prints_no_link_is_a_failure_of_the_login(self):
        result = self.walk(printed=self.CARD + 'c3t: C3T API unavailable\n')
        self.assertEqual(canary.failure(result)[0], 'log in')
        self.assertIn('no sign-in link', canary.failure(result)[1])

    def test_a_link_that_was_already_used_fails_at_sign_in(self):
        result = self.walk(exchange=(401, ''))
        self.assertEqual(self.steps(result), [('log in', True), ('sign in', False)])

    def test_an_echo_of_the_keystrokes_is_not_proof_the_shell_ran_them(self):
        # The terminal echoes what is typed. Only the arithmetic proves bash evaluated it.
        typed = f'0echo canary-{os.getpid()}-$((6*7))\r\n'.encode()
        result = self.walk(shell_says=[typed])
        self.assertEqual(canary.failure(result)[0], 'the shell')
        self.assertTrue(dict(self.steps(result))['the desktop'], 'the desktop is still tried')

    def test_the_edge_dropping_the_path_is_caught_at_the_token(self):
        # What the first console did: every request under /console/term/ reached ttyd as "/".
        result = self.walk(pages={'/console/term/token': (200, b'<!doctype html>')})
        self.assertEqual(canary.failure(result)[0], 'the shell')

    def test_a_desktop_page_from_an_image_without_one_is_named(self):
        result = self.walk(pages={'/desktop/vnc/c3t.html': (502, b'workspace not running')})
        self.assertEqual(canary.failure(result)[0], 'the desktop')
        self.assertIn('workspace image', canary.failure(result)[1])

    def test_something_other_than_a_vnc_server_behind_the_socket_fails(self):
        result = self.walk(greeting=b'HTTP/1.1 400 Bad Request')
        self.assertEqual(canary.failure(result)[0], 'the desktop')

    def test_with_the_demo_account_off_there_is_nobody_to_log_in_as_and_that_is_not_a_fault(self):
        result = self.walk(enabled=False)
        self.assertTrue(result['ok'])
        self.assertIn('demo account is off', result['skipped'])
        self.assertEqual(result['steps'], [])

    def test_a_network_error_is_a_failed_step_and_never_a_traceback(self):
        def unreachable(address):
            raise OSError('Network is unreachable')
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / 'demo-key').write_text('key')
        (tmp / 'demo-account.json').write_text('{"enabled": true}')
        with patch.object(canary, 'KEY', tmp / 'demo-key'), patch.object(canary, 'DECISION', tmp / 'demo-account.json'), \
             patch.object(canary, 'log_in', unreachable), patch.object(canary, 'trust', lambda: None), \
             patch.object(canary, 'read_config', lambda: {}):
            result = canary.run()
        self.assertFalse(result['ok'])
        self.assertIn('Network is unreachable', canary.failure(result)[1])


class CanaryTrustsOnlyThisRange(unittest.TestCase):
    def test_ssh_is_strict_about_this_hosts_own_keys(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / 'ssh_host_ed25519_key.pub').write_text('ssh-ed25519 AAAAC3Nza root@bitsforeveryone\n')
        (tmp / 'ssh_host_ed25519_key').write_text('PRIVATE')
        asked = {}

        def fake_ssh(argv, **options):
            asked['argv'] = [str(word) for word in argv]
            return Completed(0, 'a login card\n')
        with patch.object(canary, 'HOST_KEYS', tmp):
            known = canary.known_hosts('172.31.1.2', tmp).read_text()
            with patch.object(canary.subprocess, 'run', fake_ssh):
                canary.log_in('172.31.1.2')
        self.assertEqual(known, '172.31.1.2 ssh-ed25519 AAAAC3Nza\n')
        options = [asked['argv'][i + 1] for i, word in enumerate(asked['argv']) if word == '-o']
        self.assertIn('StrictHostKeyChecking=yes', options)
        self.assertIn('BatchMode=yes', options, 'it must fail, not wait at a prompt nobody is at')
        self.assertTrue(any(option.startswith('UserKnownHostsFile=') for option in options))

    def test_tls_trusts_the_ranges_certificate_and_does_verify_it(self):
        made = {}
        system_store = canary.ssl.create_default_context

        def recording(cafile=None, **rest):
            made['cafile'] = cafile
            return system_store()        # the range's own certificate is not on a test machine
        with patch.object(canary.ssl, 'create_default_context', recording):
            context = canary.trust()
        self.assertEqual(made['cafile'], str(canary.CERTIFICATE))
        self.assertEqual(context.verify_mode, canary.ssl.CERT_REQUIRED)

    def test_it_sends_the_origin_a_browser_would(self):
        # ttyd refuses a websocket from another origin; the canary has to be this one.
        stream = FakeStream(b'HTTP/1.1 101 Switching Protocols\r\n\r\n')
        context = type('Context', (), {'wrap_socket': lambda self, raw, server_hostname=None: stream})()
        with patch.object(canary.socket, 'create_connection', lambda address, timeout=None: object()):
            canary.open_websocket('172.31.1.2', '/console/term/ws', 'session=x', 'tty', context)
        self.assertIn(b'\r\nOrigin: https://172.31.1.2\r\n', stream.sent)
        self.assertIn(b'\r\nCookie: session=x\r\n', stream.sent)

    def test_it_leaves_a_workspace_somebody_is_using_alone(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            return Completed(0, self.running)
        for self.running, removes in (('abc123\n', False), ('', True)):
            calls.clear()
            with patch.object(canary.subprocess, 'run', fake_run), \
                 patch.object(canary, 'run', lambda: {'ok': True, 'skipped': None, 'steps': []}):
                canary.walk()
            self.assertEqual(any(argv[:3] == ['docker', 'rm', '-f'] for argv in calls), removes)


class DoctorAndBriefReportTheCanary(unittest.TestCase):
    def result(self, hours_ago=1, **changes):
        at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_ago)
        return {'at': at.isoformat(timespec='seconds'), 'account': 'demo', 'ok': True, 'skipped': None,
                'steps': [['log in', True, ''], ['sign in', True, ''], ['the shell', True, ''],
                          ['the desktop', True, '']], **changes}

    def doctor(self, result):
        import canary as installed
        with patch.object(installed, 'last', lambda: result):
            return admin.check_canary()

    def test_a_good_walk_today_is_reported_with_the_time_it_happened(self):
        self.assertRegex(self.doctor(self.result()), r'demo at \d\d:\d\d')

    def test_a_failed_step_fails_the_check_and_says_which_and_why(self):
        broken = self.result(ok=False, steps=[['log in', True, ''], ['sign in', True, ''],
                                             ['the shell', False, 'the edge is not passing the path through']])
        with self.assertRaises(ValueError) as caught:
            self.doctor(broken)
        self.assertIn('the shell failed', str(caught.exception))
        self.assertIn('not passing the path through', str(caught.exception))

    def test_a_canary_that_has_stopped_running_fails_the_check(self):
        with self.assertRaises(ValueError) as caught:
            self.doctor(self.result(hours_ago=50))
        self.assertIn('c3t-canary.timer', str(caught.exception))
        with self.assertRaises(ValueError):
            self.doctor(None)

    def test_a_failure_goes_in_the_brief_as_action_required_now(self):
        broken = self.result(ok=False, steps=[['log in', False, 'Account disabled or roster out of sync']])
        import canary as installed
        quiet = type('R', (), {'stdout': '', 'returncode': 0})()
        with patch.object(installed, 'last', lambda: broken), \
             patch.object(attention.subprocess, 'run', lambda *a, **k: quiet), \
             patch.object(attention, 'BACKUPS', Path('/nonexistent')):
            rows = [row for row in attention.platform() if 'stopped at' in row['summary']]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['urgency'], 'now')
        self.assertEqual(rows[0]['kind'], 'platform', 'so the projector page counts it')
        self.assertIn('log in', rows[0]['summary'])

    def test_it_runs_every_afternoon_before_practice_and_bootstrap_enables_it(self):
        timer = (ROOT / 'deploy/host/systemd/c3t-canary.timer').read_text()
        service = (ROOT / 'deploy/host/systemd/c3t-canary.service').read_text()
        self.assertIn('OnCalendar=*-*-* 15:00:00', timer)
        self.assertIn('/usr/local/sbin/c3tctl canary', service)
        self.assertIn('c3t-canary.timer', (ROOT / 'deploy/host/bootstrap.sh').read_text())


class TheCanaryAlsoProvesCadetsAreSeparated(unittest.TestCase):
    """`doctor --network` proves the isolation properties live, and ran when somebody asked.

    In the first three months that was never. It rides along with the daily login now.
    """

    def walk(self, base, action):
        with patch.object(canary, 'run', lambda: dict(base, steps=list(base['steps']))), \
             patch.object(canary, 'workspace_running', lambda: True):
            return canary.walk(also=(('isolation', action),))

    GOOD = {'ok': True, 'skipped': None, 'steps': [('log in', True, ''), ('the shell', True, '')]}

    def test_a_passing_probe_is_one_more_step(self):
        result = self.walk(self.GOOD, lambda: 'cadets separated, targets have no route off host')
        self.assertTrue(result['ok'])
        self.assertEqual(result['steps'][-1], ('isolation', True, 'cadets separated, targets have no route off host'))

    def test_a_failing_probe_fails_the_walk_with_the_probes_own_sentence(self):
        def broken():
            raise ValueError('Cross-cadet network isolation FAILED')
        result = self.walk(self.GOOD, broken)
        self.assertFalse(result['ok'])
        self.assertEqual(canary.failure(result), ('isolation', 'Cross-cadet network isolation FAILED'))

    def test_it_runs_even_when_there_was_nobody_to_log_in_as(self):
        skipped = {'ok': True, 'skipped': 'the demo account is off', 'steps': []}
        result = self.walk(skipped, lambda: 'cadets separated')
        self.assertEqual([name for name, _, _ in result['steps']], ['isolation'])
        self.assertTrue(result['ok'])

    def test_the_daily_run_asks_for_it(self):
        import canary as installed
        asked = {}

        def walk(also=()):
            asked['also'] = also
            return {'ok': True, 'skipped': None, 'steps': [['isolation', True, 'cadets separated']]}
        with patch.object(installed, 'walk', walk), patch.object(installed, 'record', lambda result: None), \
             patch('builtins.print', lambda *a, **k: None):
            admin.run_canary()
        self.assertIn(('isolation', admin.check_isolation), asked['also'])

    def stored(self, steps, skipped=None):
        at = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
        return {'at': at.isoformat(timespec='seconds'), 'account': 'demo', 'skipped': skipped,
                'ok': all(ok for _, ok, _ in steps), 'steps': steps}

    def doctor(self, result):
        import canary as installed
        with patch.object(installed, 'last', lambda: result):
            return admin.check_canary()

    def test_the_doctor_says_so_when_it_was_proven(self):
        line = self.doctor(self.stored([['log in', True, ''], ['isolation', True, '']]))
        self.assertIn('cadets proven separated', line)
        line = self.doctor(self.stored([['isolation', True, '']], skipped='the demo account is off'))
        self.assertIn('login skipped', line)
        self.assertIn('cadets proven separated', line)

    def test_the_brief_puts_it_in_words_nobody_can_skim_past(self):
        import canary as installed
        quiet = type('R', (), {'stdout': '', 'returncode': 0})()
        broken = self.stored([['log in', True, ''], ['isolation', False, 'Cross-cadet network isolation FAILED']])
        with patch.object(installed, 'last', lambda: broken), \
             patch.object(attention.subprocess, 'run', lambda *a, **k: quiet), \
             patch.object(attention, 'BACKUPS', Path('/nonexistent')):
            rows = [row for row in attention.platform() if 'separated' in row['summary']]
        self.assertEqual([row['urgency'] for row in rows], ['now'])


upgrade = module('upgrade', ROOT / 'deploy/host/upgrade.py')
sys.modules['upgrade'] = upgrade


class AnUpgradeKnowsWhatEachChangeMeans(unittest.TestCase):
    def test_a_file_means_what_has_to_happen_for_it_to_take_effect(self):
        actions = upgrade.plan(['deploy/app/web.py', 'deploy/nginx.conf', 'deploy/runner/service.py',
                                'deploy/host/systemd/c3t-canary.timer', 'deploy/host/firewall.py',
                                'deploy/workspace/Dockerfile', 'docs/IDEAS.md', 'deploy/host/admin.py'])
        self.assertEqual(sorted(actions), ['edge', 'files', 'firewall', 'platform', 'runner', 'units', 'workspace'])
        self.assertEqual(actions['files'], ['docs/IDEAS.md', 'deploy/host/admin.py'])

    def test_one_file_at_a_time(self):
        for name, actions in (
                ('deploy/app/cli.py', ['platform', 'workspace']),       # baked into both images
                # Installing deploy/ alone left `c3t howto` serving a handbook three commits old.
                ('docs/manuals.py', ['platform']),
                # What only bootstrap applies is named as such, and is never half-applied here.
                ('deploy/compose.yml', ['system']), ('deploy/schema.sql', ['system']),
                ('deploy/host/sshd.conf', ['system']), ('deploy/host/sudoers', ['system']),
                # A season plan that is installed and not loaded is a login card announcing
                # a practice the API has never heard of.
                ('schedule.py', ['calendar']), ('calendarledger.py', ['calendar']),
                ('labs/pcap-analysis/lab.yml', ['labs']), ('labs/labkit/pcap.py', ['labs']),
                # The module that reads a lab is not a lab; installing it proves nothing stale.
                ('labtools.py', ['files'])):
            with self.subTest(name=name):
                self.assertEqual(sorted(upgrade.plan([name])), actions)

    def test_the_plan_reads_in_the_order_it_will_happen(self):
        lines = upgrade.describe(upgrade.plan(['deploy/nginx.conf', 'deploy/app/web.py', 'README.md']))
        self.assertIn('platform image', lines[0])
        self.assertIn('deploy/app/web.py', lines[1])
        self.assertIn('nginx', lines[2])
        self.assertIn('1 other file', lines[-1])


class AnUpgradeInstallsFilesTheWayRootNeedsThem(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.checkout, self.installed = self.tmp / 'checkout', self.tmp / 'opt'
        self.checkout.mkdir()
        self.installed.mkdir()
        self.git('init', '-q')
        self.git('config', 'user.email', 't@example.invalid')
        self.git('config', 'user.name', 'T')

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.checkout), *args], check=True, capture_output=True)

    def commit(self, files, executable=()):
        for name, body in files.items():
            path = self.checkout / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            path.chmod(0o775 if name in executable else 0o664)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'x')

    def test_it_finds_what_differs_and_what_is_missing_and_nothing_else(self):
        self.commit({'deploy/nginx.conf': 'new', 'deploy/host/admin.py': 'same', 'docs/new.md': 'x',
                     'restore/summary.json': '{}'})
        (self.installed / 'deploy/host').mkdir(parents=True)
        (self.installed / 'deploy/nginx.conf').write_text('old')
        (self.installed / 'deploy/host/admin.py').write_text('same')
        self.assertEqual(sorted(upgrade.changed(self.checkout, self.installed)),
                         ['deploy/nginx.conf', 'docs/new.md'])

    def test_an_existing_file_is_written_in_place_and_keeps_its_mode(self):
        # nginx.conf is bind-mounted into the edge by inode. admin.py is 755 on disk and 644
        # in git, and the mode on disk is the one sudoers depends on.
        self.commit({'deploy/nginx.conf': 'new config\n', 'deploy/host/admin.py': 'new tool\n'})
        (self.installed / 'deploy/host').mkdir(parents=True)
        proxy, tool = self.installed / 'deploy/nginx.conf', self.installed / 'deploy/host/admin.py'
        proxy.write_text('old config that is longer than the new one\n')
        tool.write_text('old\n')
        tool.chmod(0o755)
        inode = proxy.stat().st_ino
        upgrade.install(self.checkout, ['deploy/nginx.conf', 'deploy/host/admin.py'], self.installed)
        self.assertEqual(proxy.read_text(), 'new config\n')
        self.assertEqual(proxy.stat().st_ino, inode)
        self.assertEqual(tool.stat().st_mode & 0o777, 0o755)

    def test_a_new_file_is_never_writable_by_anybody_but_its_owner(self):
        self.commit({'deploy/workspace/desktop.sh': '#!/bin/sh\n', 'deploy/workspace/panel.xml': '<x/>\n'},
                    executable=('deploy/workspace/desktop.sh',))
        upgrade.install(self.checkout, ['deploy/workspace/desktop.sh', 'deploy/workspace/panel.xml'], self.installed)
        self.assertEqual((self.installed / 'deploy/workspace/desktop.sh').stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.installed / 'deploy/workspace/panel.xml').stat().st_mode & 0o777, 0o644)

    def test_it_will_not_write_through_a_symlink_or_install_one(self):
        self.commit({'deploy/host/admin.py': 'tool\n'})
        elsewhere = self.tmp / 'elsewhere'
        elsewhere.write_text('precious')
        (self.installed / 'deploy/host').mkdir(parents=True)
        (self.installed / 'deploy/host/admin.py').symlink_to(elsewhere)
        with self.assertRaises(ValueError):
            upgrade.install(self.checkout, ['deploy/host/admin.py'], self.installed)
        self.assertEqual(elsewhere.read_text(), 'precious')

    def test_a_checkout_with_uncommitted_changes_is_noticed(self):
        self.commit({'deploy/host/admin.py': 'tool\n'})
        self.assertEqual(upgrade.uncommitted(self.checkout), [])
        (self.checkout / 'deploy/host/admin.py').write_text('edited and not committed\n')
        self.assertEqual(upgrade.uncommitted(self.checkout), ['deploy/host/admin.py'])


class AnUpgradeChangesNothingUntilItHasProvenItCan(unittest.TestCase):
    """The order is the point: prove, refuse, apply, check."""

    def run_upgrade(self, names, *, dirty=(), live=None, build_fails=None, checks_fail=False,
                    failed=((), ()), **flags):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / 'checkout/.git').mkdir(parents=True)
        (tmp / 'checkout/deploy').mkdir()
        (tmp / 'checkout/deploy/nginx.conf').write_text('server {}')
        self.events = []
        note = self.events.append

        def fake_build(action, checkout):
            note(f'build {action}')
            if action == build_fails:
                raise ValueError(f'c3t-{action} does not build from this commit, so nothing was changed.')

        def fake_checks():
            note('doctor')
            if checks_fail:
                raise ValueError('Failed checks: API')
        quiet = type('R', (), {'stdout': 'edge-id\n', 'stderr': '', 'returncode': 0})()
        with patch.object(upgrade, 'uncommitted', lambda c: list(dirty)), \
             patch.object(upgrade, 'commit_of', lambda c: 'c' * 40), \
             patch.object(upgrade, 'changed', lambda c, i: list(names)), \
             patch.object(upgrade, 'install', lambda c, n, i: note('install')), \
             patch.object(admin, 'SOURCE', tmp / 'opt'), \
             patch.object(admin, 'build_candidate', fake_build), \
             patch.object(admin, 'test_proxy', lambda candidate: note('test proxy') or 'edge-id'), \
             patch.object(admin, 'place_units', lambda units: note('place ' + ' '.join(units))), \
             patch.object(admin, 'reprove_labs', lambda names: note('prove labs ' + ' '.join(names))), \
             patch.object(admin, 'practice_in_progress', lambda: live), \
             patch.object(admin, 'failed_units', lambda held=iter(failed): set(next(held, failed[-1]))), \
             patch.object(admin, 'compose', lambda *a, **k: note('compose ' + ' '.join(a)) or quiet), \
             patch.object(admin, 'run', lambda argv, **k: note(' '.join(str(a) for a in argv)) or quiet), \
             patch.object(admin, 'wait_until', lambda what, probe, **k: note(f'wait {what}')), \
             patch.object(admin, 'atomic_write', lambda path, body, mode=0o600: note('stamp')), \
             patch.object(admin, 'doctor', fake_checks), \
             patch.object(admin, 'run_canary', lambda: note('canary')), \
             patch.object(admin, 'read_config', lambda: {'server_ip': '172.31.1.2'}), \
             patch('builtins.print', lambda *a, **k: None):
            return admin.upgrade_range(tmp / 'checkout', **flags)

    def changed_the_range(self):
        return [event for event in self.events
                if event.startswith(('install', 'compose up', 'docker tag', 'stamp', 'systemctl', 'docker exec'))]

    def test_everything_is_built_and_tested_before_anything_is_installed(self):
        self.run_upgrade(['deploy/app/web.py', 'deploy/runner/service.py', 'deploy/nginx.conf'])
        order = self.events
        for proof in ('build platform', 'build runner', 'test proxy'):
            self.assertLess(order.index(proof), order.index('install'), proof)
        self.assertLess(order.index('install'), order.index('compose up -d c3t-api c3t-web'))
        self.assertLess(order.index('wait the API'), order.index('compose up -d c3t-runner'),
                        'the API is waited for before the next thing is restarted')
        self.assertEqual(order[-2:], ['doctor', 'canary'])
        self.assertLess(order.index('stamp'), order.index('doctor'))

    def test_a_changed_season_plan_is_loaded_once_the_api_is_back_to_load_it(self):
        import types
        loader = types.SimpleNamespace(
            sync=lambda: (self.events.append('load calendar') or {'seeded': 55}, {}))
        with patch.dict(sys.modules, {'reschedule': loader}):
            self.run_upgrade(['schedule.py', 'deploy/app/api.py'])
        order = [event for event in self.events if event in ('wait the API', 'load calendar', 'stamp')]
        self.assertEqual(order, ['wait the API', 'load calendar', 'stamp'])
        # and an upgrade that did not touch the plan does not reload it
        with patch.dict(sys.modules, {'reschedule': loader}):
            self.run_upgrade(['deploy/app/api.py'])
        self.assertNotIn('load calendar', self.events)

    def test_a_lab_or_a_workspace_image_that_changed_is_what_gets_labs_proven_again(self):
        # A proof is of the lab and of the image it was solved on. Either one moving under
        # it is found now, while whoever changed it is still here, and after the stamp: a lab
        # that cannot be proven is not staged, which is no reason to call the upgrade failed.
        self.run_upgrade(['labs/pcap-analysis/lab.yml', 'labs/pcap-analysis/files/night.pcap'])
        self.assertIn('prove labs labs/pcap-analysis/lab.yml labs/pcap-analysis/files/night.pcap', self.events)
        self.assertLess(self.events.index('stamp'), self.events.index(
            'prove labs labs/pcap-analysis/lab.yml labs/pcap-analysis/files/night.pcap'))
        self.assertFalse(any(event.startswith('compose up') for event in self.events),
                         'a lab is copied; nothing cadets are using is restarted for one')
        self.run_upgrade(['deploy/workspace/Dockerfile'])
        self.assertIn('prove labs ', self.events)
        self.run_upgrade(['deploy/app/api.py', 'docs/IDEAS.md'])
        self.assertFalse(any(event.startswith('prove labs') for event in self.events))

    def test_a_commit_that_does_not_build_leaves_the_range_exactly_as_it_was(self):
        with self.assertRaises(ValueError) as caught:
            self.run_upgrade(['deploy/app/web.py', 'deploy/workspace/Dockerfile'], build_fails='platform')
        self.assertIn('nothing was changed', str(caught.exception))
        self.assertEqual(self.changed_the_range(), [])

    def test_it_will_not_restart_the_api_under_cadets_who_are_working(self):
        practice = {'id': '2026-12-01-vpn-config', 'lesson': 'WireGuard / OpenVPN Config'}
        # Only the API and the runner are something a cadet in the middle of a task would notice.
        for name in ('deploy/app/web.py', 'deploy/runner/service.py'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError) as caught:
                    self.run_upgrade([name], live=practice)
                self.assertIn('a practice is in progress', str(caught.exception))
                self.assertIn('WireGuard', str(caught.exception))
                self.assertEqual(self.events, [], 'refused before a single build')

    def test_during_a_practice_it_still_does_what_interrupts_nobody(self):
        self.run_upgrade(['deploy/nginx.conf', 'docs/IDEAS.md', 'deploy/workspace/panel.xml'],
                         live={'id': 'p', 'lesson': 'Nmap'})
        self.assertIn('install', self.events)
        self.assertFalse(any(event.startswith('compose up') for event in self.events))

    def test_it_can_be_told_to_go_ahead_and_then_it_does(self):
        self.run_upgrade(['deploy/app/web.py'], live={'id': 'p', 'lesson': 'Nmap'}, during_practice=True)
        self.assertIn('compose up -d c3t-api c3t-web', self.events)

    def test_a_dry_run_builds_installs_and_restarts_nothing(self):
        self.run_upgrade(['deploy/app/web.py', 'deploy/nginx.conf'], dry_run=True)
        self.assertEqual(self.events, [])

    def test_uncommitted_work_is_refused_because_the_stamp_names_a_commit(self):
        with self.assertRaises(ValueError) as caught:
            self.run_upgrade(['deploy/app/web.py'], dirty=['deploy/app/web.py'])
        self.assertIn('uncommitted', str(caught.exception))
        self.assertEqual(self.events, [])

    def test_what_only_bootstrap_applies_stops_it_before_anything_is_touched(self):
        with self.assertRaises(ValueError) as caught:
            self.run_upgrade(['deploy/app/web.py', 'deploy/host/sshd.conf'])
        self.assertIn('deploy/host/sshd.conf', str(caught.exception))
        self.assertIn('Nothing was changed', str(caught.exception))
        self.assertEqual(self.events, [])

    def test_new_timers_are_enabled_but_not_the_ones_config_decides(self):
        self.run_upgrade(['deploy/host/systemd/c3t-canary.timer', 'deploy/host/systemd/c3t-canary.service',
                          'deploy/host/systemd/c3t-offsite.timer'])
        enabled = [event for event in self.events if event.startswith('systemctl enable')]
        self.assertEqual(enabled, ['systemctl enable --now c3t-canary.timer'],
                         'c3t-offsite.timer is on or off by config, and bootstrap decides it')
        self.assertIn('systemctl daemon-reload', self.events)

    def test_a_job_the_restart_knocked_over_is_run_again_and_an_older_failure_is_left_alone(self):
        # The monitor fired while the API was restarting. The backup had failed hours before.
        self.run_upgrade(['deploy/app/web.py'],
                         failed=({'c3t-backup.service'}, {'c3t-backup.service', 'c3t-monitor.service'}))
        again = [event for event in self.events if event.startswith('systemctl start')]
        self.assertEqual(again, ['systemctl start c3t-monitor.service'])
        self.assertLess(self.events.index(again[0]), self.events.index('doctor'),
                        'before the check that would otherwise fail on it')

    def test_a_second_upgrade_in_a_day_does_not_take_the_first_ones_rollback_tag(self):
        # The workspace image is the one that takes an hour to rebuild, so it is the one whose
        # earlier copies are each kept under a name of their own.
        self.run_upgrade(['deploy/workspace/panel.xml'])
        kept = [event for event in self.events if event.startswith('docker tag c3t-workspace:local')]
        self.assertEqual(len(kept), 1, self.events)
        self.assertRegex(kept[0], r'rollback-\d{8}-\d{4}$', 'stamped to the minute, not to the day')

    def test_an_upgrade_that_fails_its_own_checks_says_how_to_go_back(self):
        with self.assertRaises(ValueError) as caught:
            self.run_upgrade(['docs/IDEAS.md'], checks_fail=True)
        self.assertIn('does not pass its own checks', str(caught.exception))
        self.assertIn('rollback', str(caught.exception))

    def test_nothing_to_do_is_said_plainly_and_restamps(self):
        self.run_upgrade([])
        self.assertEqual(self.events, ['stamp'])


class ThePublicSeedPublishesOnlyWhatSomebodyChoseTo(unittest.TestCase):
    """It hid three keys and published the rest as written. Then a key was added that is a
    credential: the alert webhook, which lets whoever holds it post to the team's channel."""

    CONFIG = {'server_ip': '172.31.1.2', 'timezone': 'America/New_York', 'owner': 'CDT Somebody',
              'backup_retention_days': 14, 'offhost_backup': 'backup@vault.example:/srv/bfe',
              'offsite_repo': '/opt/c3t-public', 'alert_webhook': 'https://discord.com/api/webhooks/1/SECRET',
              'platform_admins': ['c.incharge'], 'merge_authorities': ['x.officer'], 'visitor_approval': 'pr',
              'a_key_added_next_year': 'something nobody has reviewed'}

    def test_a_webhook_url_never_reaches_the_public_repository(self):
        published = yaml.safe_dump(admin.seed_config(self.CONFIG))
        self.assertNotIn('SECRET', published)
        self.assertNotIn('discord.com', published)
        self.assertIn('alert_webhook', published, 'the key is there so a rebuild knows to set it')

    def test_names_hosts_and_paths_are_not_published(self):
        published = yaml.safe_dump(admin.seed_config(self.CONFIG))
        for private in ('Somebody', 'c.incharge', 'x.officer', 'vault.example', '/opt/c3t-public'):
            self.assertNotIn(private, published)

    def test_a_key_nobody_has_thought_about_is_hidden_until_somebody_does(self):
        published = admin.seed_config(self.CONFIG)
        self.assertTrue(published['a_key_added_next_year'].startswith('SET THIS'))
        self.assertNotIn('nobody has reviewed', yaml.safe_dump(published))

    def test_the_shape_a_rebuild_needs_is_still_there(self):
        published = admin.seed_config(self.CONFIG)
        self.assertEqual(published['server_ip'], '172.31.1.2')
        self.assertEqual(published['backup_retention_days'], 14)
        self.assertEqual(published['visitor_approval'], 'pr')
        self.assertEqual(published['platform_admins'], [])

    def test_a_decision_is_published_as_a_decision(self):
        decided = admin.seed_config({'offhost_backup': 'disabled', 'alert_webhook': None, 'offsite_repo': 'disabled'})
        self.assertEqual(decided['offhost_backup'], 'disabled')
        self.assertIsNone(decided['alert_webhook'])
        self.assertEqual(decided['offsite_repo'], 'disabled')
        self.assertIn('owner', decided, 'a rebuild is told to set it even when the old config had none')


class TheRangeSaysSoWhenItNeedsSomebody(unittest.TestCase):
    """Every other surface the brief has waits to be looked at. A failed backup sat on all of
    them for three weeks."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.sent = []

    def payload(self, *rows):
        return {'at': 'now', 'items': [dict(urgency=u, kind=k, summary=s, detail=d, do='')
                                       for u, k, s, d in rows]}

    BACKUP = ('now', 'platform', 'c3t-backup.service failed', 'The unit will not retry.')
    REVIEW = ('now', 'review', '1 hand-in(s) waiting for a sign-off', 'b.cadet task 1')
    DEMO = ('later', 'platform', 'Shared demo account is enabled', 'Enabled by lettucec')

    def notify(self, payload, url='https://discord.com/api/webhooks/1/x', fails=False, hidden=()):
        def send(target, text):
            if fails:
                raise OSError('Name or service not known')
            self.sent.append((target, text))
        live = {attention.key(row): {'until': None} for row in payload['items'] if row['summary'] in hidden}
        with patch.object(attention, 'ALERTED', self.tmp / 'alerted.json'), \
             patch.object(attention, 'read_config', lambda: {'alert_webhook': url}), \
             patch.object(attention, 'acknowledged', lambda now=None: live):
            return attention.notify(payload, send=send)

    def test_a_platform_problem_is_said_once_and_not_again_five_minutes_later(self):
        self.assertTrue(self.notify(self.payload(self.BACKUP)))
        self.assertFalse(self.notify(self.payload(self.BACKUP)))
        self.assertEqual(len(self.sent), 1)
        self.assertIn('c3t-backup.service failed', self.sent[0][1])
        self.assertIn('sudo c3tctl brief', self.sent[0][1])

    def test_nothing_about_a_person_ever_leaves_the_host(self):
        self.notify(self.payload(self.BACKUP, self.REVIEW, self.DEMO))
        text = self.sent[0][1]
        self.assertNotIn('leaderb', text)
        self.assertNotIn('hand-in', text, 'only platform items')
        self.assertNotIn('demo account', text, 'only what needs action now')
        self.assertNotIn('will not retry', text, 'only the summary line, never the detail')
        self.assertNotIn('lettucec', text)

    def test_a_second_problem_is_said_without_repeating_the_first(self):
        self.notify(self.payload(self.BACKUP))
        self.notify(self.payload(self.BACKUP, ('now', 'platform', 'Disk at 12.0% free', '')))
        self.assertIn('Disk at 12.0% free', self.sent[1][1])
        self.assertNotIn('backup', self.sent[1][1])

    def test_it_says_when_everything_is_clear_again_and_then_is_quiet(self):
        self.notify(self.payload(self.BACKUP))
        self.notify(self.payload())
        self.notify(self.payload())
        self.assertEqual(len(self.sent), 2)
        self.assertIn('all clear', self.sent[1][1])

    def test_a_problem_that_comes_back_is_said_again(self):
        for payload in (self.payload(self.BACKUP), self.payload(), self.payload(self.BACKUP)):
            self.notify(payload)
        self.assertEqual(len(self.sent), 3)

    def test_an_item_somebody_cleared_is_not_announced(self):
        self.assertFalse(self.notify(self.payload(self.BACKUP), hidden=('c3t-backup.service failed',)))
        self.assertEqual(self.sent, [])

    def test_unset_or_disabled_sends_nothing_at_all(self):
        for url in (None, 'disabled', ''):
            self.assertIsNone(self.notify(self.payload(self.BACKUP), url=url))
        self.assertEqual(self.sent, [])

    def test_a_webhook_that_refuses_is_retried_and_is_itself_reported(self):
        self.assertFalse(self.notify(self.payload(self.BACKUP), fails=True))
        with patch.object(attention, 'ALERTED', self.tmp / 'alerted.json'), \
             patch.object(attention, 'read_config', lambda: {'alert_webhook': 'https://hooks.slack.com/x'}):
            rows = attention.alert_health()
        self.assertEqual([(row['urgency'], row['kind']) for row in rows], [('soon', 'platform')])
        self.assertTrue(self.notify(self.payload(self.BACKUP)), 'the next refresh tries again')
        self.assertEqual(len(self.sent), 1)

    def test_with_no_decision_made_the_brief_asks_for_one(self):
        with patch.object(attention, 'read_config', lambda: {}):
            rows = attention.alert_health()
        self.assertEqual(rows[0]['urgency'], 'later')
        self.assertIn('alert_webhook', rows[0]['do'])
        with patch.object(attention, 'read_config', lambda: {'alert_webhook': 'disabled'}):
            self.assertEqual(attention.alert_health(), [])

    def test_each_service_is_spoken_to_in_its_own_dialect_over_tls_only(self):
        seen = []

        class Answer:
            status = 204
            def __enter__(self): return self
            def __exit__(self, *args): return False

        def fake_open(request_, timeout=0):
            seen.append((request_.full_url, json.loads(request_.data)))
            return Answer()
        import urllib.request
        with patch.object(urllib.request, 'urlopen', fake_open):
            attention.post_webhook('https://discord.com/api/webhooks/1/x', 'hello')
            attention.post_webhook('https://hooks.slack.com/services/T/B/x', 'hello')
            with self.assertRaises(ValueError):
                attention.post_webhook('http://discord.com/api/webhooks/1/x', 'hello')
        self.assertEqual(seen[0][1], {'content': 'hello'})
        self.assertEqual(seen[1][1], {'text': 'hello'})

    def test_a_test_message_says_it_is_one(self):
        with patch.object(attention, 'ALERTED', self.tmp / 'alerted.json'), \
             patch.object(attention, 'read_config', lambda: {'alert_webhook': 'https://discord.com/api/webhooks/1/x'}):
            attention.test_alert(send=lambda url, text: self.sent.append(text))
        self.assertIn('this is a test', self.sent[0])
        with patch.object(attention, 'read_config', lambda: {}):
            with self.assertRaises(ValueError):
                attention.test_alert(send=lambda url, text: None)

    def test_every_refresh_publishes_and_notifies_and_cannot_be_broken_by_the_notifier(self):
        item = {'urgency': 'now', 'kind': 'platform', 'summary': 'c3t-backup.service failed', 'detail': '', 'do': ''}
        published, notified = [], []

        def broken(payload):
            raise RuntimeError('the webhook is down')
        for notifier in (notified.append, broken):
            with patch.object(attention, 'gather', lambda today=None: [item]), \
                 patch.object(attention, 'STATE', self.tmp / 'attention.json'), \
                 patch.object(attention, 'publish', published.append), \
                 patch.object(attention, 'notify', notifier):
                payload = attention.refresh()
            self.assertEqual(payload['items'], [item])
            self.assertEqual(json.loads((self.tmp / 'attention.json').read_text())['items'], [item],
                             'the login banner reads this file')
        self.assertEqual(len(published), 2, 'the dashboard is told on every refresh')
        self.assertEqual(len(notified), 1)


class AnUpgradeSaysWhatItFoundThatDoesNotBelong(unittest.TestCase):
    """Nothing removes a file from /opt/c3t when the repository drops it."""

    def test_a_file_the_commit_no_longer_has_is_reported_and_left_alone(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        checkout, installed = tmp / 'checkout', tmp / 'opt'
        (checkout / 'content').mkdir(parents=True)
        (checkout / 'content/nmap.py').write_text('LESSON = {}\n')
        for args in (('init', '-q'), ('config', 'user.email', 't@example.invalid'), ('config', 'user.name', 'T'),
                     ('add', '-A'), ('commit', '-q', '-m', 'x')):
            subprocess.run(['git', '-C', str(checkout), *args], check=True, capture_output=True)
        for name in ('content/nmap.py', 'content/linux-cli-networking.py', '.venv/bin/python',
                     'restore/summary.json', 'deploy/host/__pycache__/admin.cpython-310.pyc', '.platform-commit'):
            path = installed / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('x')
        self.assertEqual(upgrade.leftover(checkout, installed), ['content/linux-cli-networking.py'])
        self.assertTrue((installed / 'content/linux-cli-networking.py').is_file())


sys.modules.setdefault('canary', canary)
browsercheck = module('browsercheck', ROOT / 'deploy/host/browsercheck.py')


class FakeTab:
    """A browser that answers script the way a page in a given state would."""

    def __init__(self, answers, events=()):
        self.answers, self.events, self.typed = answers, list(events), []

    def go(self, url, settle=0):
        self.url = url

    def wait(self, seconds):
        pass

    def js(self, expression):
        if '.term.input(' in expression:
            self.typed.append(expression)
            return None
        for needle, value in self.answers:
            if needle in expression:
                return value
        return None

    def until(self, expression, seconds=0):
        return self.js(expression)


class ARealBrowserIsAskedWhatItThinks(unittest.TestCase):
    """curl was happy with the first browser shell. A browser dropped its styles and script,
    drew it 150 pixels high, and refused to frame the terminal at all."""

    GOOD_SHELL = [('location.pathname', '/console'), ('styleSheets', 38), ('getBoundingClientRect', 411),
                  ('buffer.active.length > 0', 1), ('includes("browser-', 1)]
    GOOD_DESKTOP = [('location.pathname', '/desktop'), ('noVNC_connected', 1), ('.width + "x"', '1440x716'),
                    ('getImageData', 321)]

    def policy_violation(self):
        return {'method': 'Log.entryAdded', 'params': {'entry': {
            'level': 'error', 'source': 'security',
            'text': "Refused to apply inline style because it violates the following Content Security "
                    "Policy directive: \"default-src 'self'\"."}}}

    def test_a_working_shell_page_passes_and_a_command_was_really_typed(self):
        tab = FakeTab(self.GOOD_SHELL)
        self.assertIn('typed command ran', browsercheck.shell_page(tab, 'https://172.31.1.2/auth/x?next=console'))
        self.assertEqual(len(tab.typed), 1)
        self.assertIn('$((6*7))', tab.typed[0])

    def test_a_shell_drawn_a_hundred_and_fifty_pixels_high_fails(self):
        answers = [(n, 150 if n == 'getBoundingClientRect' else v) for n, v in self.GOOD_SHELL]
        with self.assertRaises(ValueError) as caught:
            browsercheck.shell_page(FakeTab(answers), 'link')
        self.assertIn('150 pixels high', str(caught.exception))

    def test_a_policy_violation_fails_a_page_that_otherwise_works(self):
        with self.assertRaises(ValueError) as caught:
            browsercheck.shell_page(FakeTab(self.GOOD_SHELL, [self.policy_violation()]), 'link')
        self.assertIn('Content Security Policy', str(caught.exception))

    def test_a_terminal_that_echoes_and_does_not_run_fails(self):
        answers = [pair for pair in self.GOOD_SHELL if pair[0] != 'includes("browser-']
        with self.assertRaises(ValueError) as caught:
            browsercheck.shell_page(FakeTab(answers), 'link')
        self.assertIn('produced nothing', str(caught.exception))

    def test_a_desktop_that_connects_to_a_black_screen_fails(self):
        self.assertIn('1440x716', browsercheck.desktop_page(FakeTab(self.GOOD_DESKTOP), 'link'))
        black = [(n, 1 if n == 'getImageData' else v) for n, v in self.GOOD_DESKTOP]
        with self.assertRaises(ValueError) as caught:
            browsercheck.desktop_page(FakeTab(black), 'link')
        self.assertIn('blank screen', str(caught.exception))

    def test_a_desktop_that_never_connects_says_what_novnc_said(self):
        answers = [('location.pathname', '/desktop'), ('noVNC_status', 'Failed to connect to server')]
        with self.assertRaises(ValueError) as caught:
            browsercheck.desktop_page(FakeTab(answers), 'link')
        self.assertIn('Failed to connect to server', str(caught.exception))

    def test_what_a_headless_container_grumbles_about_is_not_our_fault(self):
        noise = [{'method': 'Log.entryAdded', 'params': {'entry': {'level': 'warning', 'source': 'rendering',
                  'text': 'GL Driver Message (OpenGL, Performance): GPU stall due to ReadPixels'}}},
                 {'method': 'Network.responseReceived', 'params': {'response': {'status': 404,
                  'url': 'https://172.31.1.2/favicon.ico'}}}]
        self.assertEqual(browsercheck.objections(noise), [])
        real = browsercheck.objections(noise + [self.policy_violation(),
                                                {'method': 'Network.responseReceived', 'params': {
                                                    'response': {'status': 502, 'url': 'https://172.31.1.2/console/term/'}}}])
        self.assertEqual(len(real), 2)

    def test_the_browser_is_stopped_even_when_a_page_fails(self):
        stopped = []
        with patch.object(browsercheck, 'ensure_image', lambda: False), patch.object(browsercheck, 'start', lambda: None), \
             patch.object(browsercheck, 'Tab', lambda: FakeTab([])), patch.object(browsercheck, 'stop', lambda: stopped.append(1)), \
             patch.object(browsercheck, 'read_config', lambda: {'server_ip': '172.31.1.2'}), \
             patch.object(browsercheck.canary, 'log_in', lambda address, command: 'https://172.31.1.2/auth/' + 'a' * 43 + '?next=' + command):
            (_, shell), (_, desktop) = browsercheck.steps()
            with self.assertRaises(ValueError):
                shell()
            with self.assertRaises(ValueError):
                desktop()
        self.assertEqual(stopped, [1])


if __name__ == '__main__':
    unittest.main()
