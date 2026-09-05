"""Host provisioning policy checks that require no host mutations."""
import datetime as dt
import importlib.util
from pathlib import Path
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
