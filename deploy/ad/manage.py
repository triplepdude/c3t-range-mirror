#!/usr/bin/env python3
"""Provision only the persistent Samba DC and two Linux members in the isolated range."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import time
import xml.etree.ElementTree as ET

import yaml

ROOT = Path('/srv/c3t/ad')
SECRET = Path('/etc/c3t/ad-admin-password')
NODES = [('dc', 'dc1', '172.22.0.10', '52:54:00:c3:ad:10'),
         ('member1', 'member1', '172.22.0.11', '52:54:00:c3:ad:11'),
         ('member2', 'member2', '172.22.0.12', '52:54:00:c3:ad:12')]


def run(*args, **kwargs):
    return subprocess.run([str(arg) for arg in args], check=True, capture_output=True, text=True, **kwargs).stdout


def virsh(*args):
    return run('virsh', '-c', 'qemu:///system', *args)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def domain_names(domain, netbios):
    if not re.fullmatch(r'[a-z][a-z0-9-]*(?:\.[a-z][a-z0-9-]*)+', domain) or len(domain) > 253:
        raise ValueError('domain must be an explicit lowercase DNS domain')
    if any(label.endswith('-') or len(label) > 63 for label in domain.split('.')):
        raise ValueError('invalid DNS label')
    if not re.fullmatch(r'[A-Z][A-Z0-9-]{0,14}', netbios):
        raise ValueError('netbios must be an explicit uppercase name of at most 15 characters')


def network_check(xml):
    network = ET.fromstring(xml)
    if network.find('forward') is not None:
        raise ValueError('c3t-range must be an isolated libvirt network without forwarding')
    if network.findtext('name') != 'c3t-range':
        raise ValueError('unexpected libvirt range name')
    ip = network.find('ip')
    bridge = network.find('bridge')
    if ip is None or ip.get('address') != '172.22.0.1' or bridge is None or bridge.get('name') != 'c3t-range':
        raise ValueError('expected c3t-range bridge at 172.22.0.1/24')
    if ip.get('netmask') not in (None, '255.255.255.0') or ip.get('prefix') not in (None, '24'):
        raise ValueError('unexpected range prefix')


def agent(name, command):
    try:
        return json.loads(virsh('qemu-agent-command', name, json.dumps(command)))['return']
    except subprocess.CalledProcessError:
        raise ValueError(f'{name}: guest-agent operation failed; request contents were not logged') from None


def guest_script(name, script, timeout=180):
    response = agent(name, {'execute': 'guest-exec', 'arguments': {
        'path': '/bin/bash', 'arg': ['-se'], 'input-data': base64.b64encode(script.encode()).decode(),
        'capture-output': True}})
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = agent(name, {'execute': 'guest-exec-status', 'arguments': {'pid': response['pid']}})
        if result.get('exited'):
            if result.get('exitcode') != 0:
                # Keep guest output private: provision/join output can contain credential material.
                raise ValueError(f'{name}: configuration failed; inspect via qemu guest agent or console')
            return base64.b64decode(result.get('out-data', '')).decode(errors='replace')
        time.sleep(1)
    raise ValueError(f'{name}: guest configuration timed out')


def cloud_config(hostname, domain, address, mac):
    userdata = {'hostname': hostname, 'fqdn': hostname + '.' + domain, 'manage_etc_hosts': True,
                'ssh_pwauth': False, 'disable_root': True, 'package_update': False,
                'package_upgrade': False, 'runcmd': [
                    ['systemctl', 'enable', '--now', 'qemu-guest-agent']]}
    network = {'version': 2, 'ethernets': {'range': {'match': {'macaddress': mac}, 'set-name': 'eth0',
               'dhcp4': False, 'dhcp6': False, 'addresses': [address + '/24'],
               'nameservers': {'addresses': ['172.22.0.10'], 'search': [domain]}}}}
    return userdata, network


def domain_xml(key, address, mac):
    root = ET.Element('domain', {'type': 'kvm'})
    ET.SubElement(root, 'name').text = 'c3t-ad-' + key
    ET.SubElement(root, 'memory', {'unit': 'MiB'}).text = '2048'
    ET.SubElement(root, 'vcpu').text = '1'
    osnode = ET.SubElement(root, 'os')
    ET.SubElement(osnode, 'type', {'arch': 'x86_64', 'machine': 'q35'}).text = 'hvm'
    ET.SubElement(osnode, 'boot', {'dev': 'hd'})
    features = ET.SubElement(root, 'features')
    ET.SubElement(features, 'acpi')
    ET.SubElement(features, 'apic')
    ET.SubElement(root, 'cpu', {'mode': 'host-passthrough'})
    devices = ET.SubElement(root, 'devices')
    for device, filename, target, bus, form in (
            ('disk', key + '.qcow2', 'vda', 'virtio', 'qcow2'),
            ('cdrom', key + '.iso', 'sda', 'sata', 'raw')):
        disk = ET.SubElement(devices, 'disk', {'type': 'file', 'device': device})
        ET.SubElement(disk, 'driver', {'name': 'qemu', 'type': form})
        ET.SubElement(disk, 'source', {'file': str(ROOT / filename)})
        ET.SubElement(disk, 'target', {'dev': target, 'bus': bus})
        if device == 'cdrom':
            ET.SubElement(disk, 'readonly')
    nic = ET.SubElement(devices, 'interface', {'type': 'network'})
    ET.SubElement(nic, 'mac', {'address': mac})
    ET.SubElement(nic, 'source', {'network': 'c3t-range'})
    ET.SubElement(nic, 'model', {'type': 'virtio'})
    clean = ET.SubElement(nic, 'filterref', {'filter': 'clean-traffic'})
    ET.SubElement(clean, 'parameter', {'name': 'IP', 'value': address})
    channel = ET.SubElement(devices, 'channel', {'type': 'unix'})
    ET.SubElement(channel, 'target', {'type': 'virtio', 'name': 'org.qemu.guest_agent.0'})
    ET.SubElement(devices, 'console', {'type': 'pty'})
    return ET.tostring(root, encoding='unicode')


def configure_dc(domain, netbios, password):
    # Parameters are restricted DNS/NetBIOS names; password is generated hex only.
    return f'''test -f /var/lib/c3t-ad-golden
test ! -f /var/lib/samba/private/sam.ldb
systemctl disable --now smbd nmbd winbind systemd-resolved || true
rm -f /etc/samba/smb.conf /etc/resolv.conf
printf 'nameserver 127.0.0.1\nsearch {domain}\n' >/etc/resolv.conf
samba-tool domain provision --realm='{domain.upper()}' --domain='{netbios}' --server-role=dc --dns-backend=SAMBA_INTERNAL --use-rfc2307 --host-ip=172.22.0.10 --adminpass='{password}' >/var/log/c3t-ad-provision.log 2>&1
chmod 600 /var/log/c3t-ad-provision.log
cp /var/lib/samba/private/krb5.conf /etc/krb5.conf
systemctl unmask samba-ad-dc
systemctl enable --now samba-ad-dc
samba-tool dbcheck --cross-ncs >/dev/null
touch /var/lib/c3t-ad-ready
'''


def configure_member(domain, password):
    return f'''test -f /var/lib/c3t-ad-golden
systemctl disable --now smbd nmbd winbind samba-ad-dc systemd-resolved || true
rm -f /etc/resolv.conf
printf 'nameserver 172.22.0.10\nsearch {domain}\n' >/etc/resolv.conf
for attempt in $(seq 1 60); do realm discover '{domain}' >/dev/null 2>&1 && break; sleep 2; done
realm discover '{domain}' >/dev/null
printf '%s\n' '{password}' | realm join --client-software=sssd --membership-software=adcli --user=Administrator '{domain}' >/var/log/c3t-ad-join.log 2>&1
chmod 600 /var/log/c3t-ad-join.log
pam-auth-update --enable mkhomedir
systemctl enable --now sssd
adcli testjoin --domain='{domain}'
id 'Administrator@{domain}' >/dev/null
touch /var/lib/c3t-ad-ready
'''


def provision(args):
    import pwd
    domain_names(args.domain, args.netbios)
    if args.golden.is_symlink():
        raise ValueError('golden must be a regular image, not a symlink')
    golden = args.golden.resolve()
    if not re.fullmatch(r'[0-9a-f]{64}', args.sha256) or not golden.is_file() or golden.is_symlink():
        raise ValueError('supply a regular prepared golden image and explicit SHA-256')
    if sha256(golden) != args.sha256:
        raise ValueError('AD golden image digest mismatch')
    info = json.loads(run('qemu-img', 'info', '--output=json', golden))
    if info.get('format') != 'qcow2' or info.get('backing-filename'):
        raise ValueError('prepared golden must be standalone qcow2')
    network_check(virsh('net-dumpxml', 'c3t-range'))
    known = set(virsh('list', '--all', '--name').split())
    if any('c3t-ad-' + key in known for key, _, _, _ in NODES) or (ROOT.exists() and any(ROOT.iterdir())):
        raise ValueError('AD deployment or partial state exists; inspect it, then use explicit teardown before reprovisioning')
    if not SECRET.exists():
        SECRET.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        SECRET.write_text(secrets.token_hex(24) + 'aA1!\n')
        SECRET.chmod(0o600)
    password = SECRET.read_text().strip()
    if not re.fullmatch(r'[0-9a-f]{48}aA1!', password):
        raise ValueError('ad-admin-password must be the root-generated bootstrap credential')
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    qemu = pwd.getpwnam('libvirt-qemu')
    os.chown(ROOT, 0, qemu.pw_gid)
    os.chmod(ROOT, 0o710)  # QEMU traverses to its disks; only root can enumerate state and seeds.
    state = {'domain': args.domain, 'netbios': args.netbios, 'golden': str(golden),
             'golden_sha256': args.sha256, 'nodes': [], 'status': 'provisioning'}
    (ROOT / 'deployment.json').write_text(json.dumps(state, indent=2))
    for key, hostname, address, mac in NODES:
        userdata, network = cloud_config(hostname, args.domain, address, mac)
        (ROOT / (key + '-user-data')).write_text('#cloud-config\n' + yaml.safe_dump(userdata))
        (ROOT / (key + '-network')).write_text(yaml.safe_dump(network))
        (ROOT / (key + '-meta-data')).write_text(yaml.safe_dump({'instance-id': 'c3t-ad-' + key, 'local-hostname': hostname}))
        run('cloud-localds', '--network-config=' + str(ROOT / (key + '-network')), ROOT / (key + '.iso'),
            ROOT / (key + '-user-data'), ROOT / (key + '-meta-data'))
        run('qemu-img', 'create', '-f', 'qcow2', '-F', 'qcow2', '-b', golden, ROOT / (key + '.qcow2'))
        for filename, mode in ((key + '.iso', 0o640), (key + '.qcow2', 0o660)):
            os.chown(ROOT / filename, 0, qemu.pw_gid)
            os.chmod(ROOT / filename, mode)
        xml = ROOT / (key + '.xml')
        xml.write_text(domain_xml(key, address, mac))
        name = 'c3t-ad-' + key
        virsh('define', xml)
        state['nodes'].append(name)
        (ROOT / 'deployment.json').write_text(json.dumps(state, indent=2))
        virsh('start', name)
        deadline = time.monotonic() + 180
        while True:
            try:
                agent(name, {'execute': 'guest-ping'})
                break
            except (ValueError, KeyError, json.JSONDecodeError):
                if time.monotonic() >= deadline:
                    raise ValueError(f'{name}: guest agent unavailable')
                time.sleep(2)
        agent(name, {'execute': 'guest-set-time'})
        guest_script(name, 'for attempt in $(seq 1 90); do test -f /var/lib/cloud/instance/boot-finished && exit 0; sleep 2; done; exit 1', timeout=190)
        guest_script(name, configure_dc(args.domain, args.netbios, password) if key == 'dc'
                     else configure_member(args.domain, password), timeout=300)
        virsh('autostart', name)
    state['status'] = 'ready'
    (ROOT / 'deployment.json').write_text(json.dumps(state, indent=2))
    print('Samba DC and two SSSD members are ready on isolated 172.22.0.10-12; 6 GiB RAM and 3 vCPU total.')


def teardown():
    if ROOT.is_symlink() or ROOT.resolve() != Path('/srv/c3t/ad'):
        raise ValueError('AD state root must be the expected regular directory')
    state_path = ROOT / 'deployment.json'
    if not state_path.is_file():
        raise ValueError('No owned AD deployment record exists; nothing was removed')
    state = json.loads(state_path.read_text())
    owned = {'c3t-ad-' + key for key, _, _, _ in NODES}
    if not set(state['nodes']) <= owned:
        raise ValueError('deployment record contains an unexpected VM name')
    known = set(virsh('list', '--all', '--name').split())
    for name in state['nodes']:
        if name not in known:
            continue
        document = ET.fromstring(virsh('dumpxml', name))
        disks = [source.get('file') for source in document.findall('./devices/disk/source')]
        if not all(Path(path).parent == ROOT for path in disks if path):
            raise ValueError(f'{name}: disks no longer belong to this deployment')
        if virsh('domstate', name).strip() != 'shut off':
            virsh('destroy', name)
        virsh('undefine', name)
    # Delete only exact generated files, never a recursive/wildcard target or the golden image.
    files = ['deployment.json'] + [key + suffix for key, _, _, _ in NODES
            for suffix in ('.qcow2', '.iso', '.xml', '-user-data', '-network', '-meta-data')]
    for filename in files:
        path = ROOT / filename
        if path.is_symlink():
            raise ValueError(f'refusing symlink state file: {path}')
        if path.exists():
            path.unlink()
    print('Removed only the recorded AD domains and their generated overlays/seeds. Golden and admin credential retained.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    create = sub.add_parser('provision')
    create.add_argument('--domain', required=True)
    create.add_argument('--netbios', required=True)
    create.add_argument('--golden', required=True, type=Path)
    create.add_argument('--sha256', required=True)
    sub.add_parser('teardown')
    args = parser.parse_args()
    if os.name != 'posix' or os.geteuid() != 0:
        parser.error('run as root on BFE-Server')
    os.umask(0o077)
    provision(args) if args.action == 'provision' else teardown()


if __name__ == '__main__':
    main()
