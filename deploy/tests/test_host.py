"""Host provisioning policy checks that require no host mutations."""
import datetime as dt
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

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


if __name__ == '__main__':
    unittest.main()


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
