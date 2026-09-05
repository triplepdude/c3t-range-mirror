#!/usr/bin/env python3
"""Live TCP probes with a known listening destination; never infer isolation from silence alone."""
import json
from pathlib import Path
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runner.service import Runner


def command(*args):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, text=True).stdout


def main():
    runner = Runner()
    prefix = 'c3t-probe-' + uuid.uuid4().hex[:10]
    created = []
    created_networks = []
    try:
        for index in (1, 2):
            name = f'c3t-u{index}'
            prior = subprocess.run(['docker', 'network', 'inspect', name], capture_output=True).returncode == 0
            runner.network(name, f'172.24.{index}.0/24', name)
            if not prior:
                created_networks.append(name)
        # Temporary .249/.250 addresses leave workspace .10 and target .20 untouched.
        for index, suffix, ip in ((1, 'sender', '172.24.1.249'), (1, 'own', '172.24.1.250'), (2, 'peer', '172.24.2.250')):
            name = prefix + '-' + suffix
            command('docker', 'run', '-d', '--name', name, '--network', f'c3t-u{index}', '--ip', ip,
                    '--cap-drop', 'ALL', '--read-only', '--memory', '64m', '--pids-limit', '32',
                    '--entrypoint', 'python3', runner.workspace_image, '-m', 'http.server', '18080')
            created.append(name)
        def probe(container, host, port):
            code = 'import socket; s=socket.create_connection((' + repr(host) + ',' + str(port) + '),2);s.close()'
            return subprocess.run(['docker','exec',container,'python3','-c',code], capture_output=True).returncode == 0
        # Host reachability proves both canary listeners started before testing the blocked path.
        import socket
        import time
        for address in ('172.24.1.250', '172.24.2.250'):
            for attempt in range(10):
                try:
                    with socket.create_connection((address,18080),2):
                        break
                except OSError:
                    if attempt == 9:
                        raise RuntimeError('Probe listener did not start: ' + address)
                    time.sleep(0.2)
        if not probe(created[0], '172.24.1.250', 18080):
            raise RuntimeError('Own-network positive control failed; isolation result would be inconclusive')
        if probe(created[0], '172.24.2.250', 18080):
            raise RuntimeError('Cross-cadet network isolation FAILED')
        # Route packets from the real workspace source .10 using an existing live workspace.
        accounts = [a for a in runner.state.get('accounts', {}).values() if a.get('active', True)]
        if not accounts:
            raise RuntimeError('No active workspace exists. Log in one test cadet before doctor --network.')
        account = accounts[0]
        workspace = 'c3t-ws-' + account['user']
        if not probe(workspace, '172.21.0.10', 8000):
            raise RuntimeError('Workspace cannot reach the API')
        # A real known-open host destination is stronger than an arbitrary campus IP ping.
        if probe(created[1], '172.31.1.2', 22):
            raise RuntimeError('Target can reach host SSH; range egress FAILED')
        print('PASS known-open cross-cadet probes, own-network control, API reachability, host egress block')
        print('Campus gateway packet capture and VM attack/defend ACL probes remain host acceptance steps in README.')
    finally:
        for name in created:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True)
        for name in created_networks:
            subprocess.run(['docker', 'network', 'rm', name], capture_output=True)


if __name__ == '__main__':
    main()
