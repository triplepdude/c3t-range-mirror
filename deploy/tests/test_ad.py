"""AD provisioning inputs and generated isolation policy; no VM creation in unit tests."""
import importlib.util
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('ad_manage', ROOT / 'deploy/ad/manage.py')
ad = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ad)


class ADProvisioningTests(unittest.TestCase):
    def test_domain_and_netbios_are_explicit_validated_inputs(self):
        ad.domain_names('training.test', 'TRAINING')
        for domain, netbios in [('name;bad.test', 'TEST'), ('test', 'TEST'), ('training.test', 'name;bad')]:
            with self.assertRaises(ValueError):
                ad.domain_names(domain, netbios)

    def test_lab_rejects_forwarded_network(self):
        xml = (ROOT / 'deploy/host/range-network.xml').read_text()
        ad.network_check(xml)
        forwarded = xml.replace('</network>', '<forward mode="nat"/></network>')
        with self.assertRaises(ValueError):
            ad.network_check(forwarded)

    def test_seeds_have_no_password_and_vm_has_antispoofing(self):
        user, network = ad.cloud_config('dc1', 'training.test', '172.22.0.10', '52:54:00:c3:ad:10')
        self.assertNotIn('password', str(user))
        self.assertFalse(user['ssh_pwauth'])
        self.assertNotIn('routes', network['ethernets']['range'])
        xml = ET.fromstring(ad.domain_xml('dc', '172.22.0.10', '52:54:00:c3:ad:10'))
        self.assertEqual(xml.find('./devices/interface/filterref').get('filter'), 'clean-traffic')
        self.assertEqual(xml.find('./devices/interface/source').get('network'), 'c3t-range')
