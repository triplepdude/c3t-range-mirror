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
        # Both canary listeners have to be confirmed up before a silence downstream can mean
        # anything. That confirmation is made from inside the range and not from this host.
        #
        # It used to be made from here, and it could never succeed: C3T-INPUT drops every
        # packet a 172.24.0.0/16 address sends this host, which is one of the properties being
        # tested forty lines below. The canary's SYN-ACK was dropped at the host's own INPUT
        # chain, the connection timed out, and the probe reported "Probe listener did not
        # start" - so `doctor --network` failed on every correctly firewalled range and
        # blamed the container. Nothing was wrong with the canary; the check was being made
        # from the one place on the network that is not allowed to make it.
        import time
        for container, address in ((created[0], '172.24.1.250'), (created[2], '172.24.2.250')):
            for attempt in range(15):
                if probe(container, address, 18080):
                    break
                if attempt == 14:
                    raise RuntimeError('Probe listener did not start: ' + address)
                time.sleep(0.2)
        if not probe(created[0], '172.24.1.250', 18080):
            raise RuntimeError('Own-network positive control failed; isolation result would be inconclusive')
        if probe(created[0], '172.24.2.250', 18080):
            raise RuntimeError('Cross-cadet network isolation FAILED')
        # Route packets from the real workspace source .10 using an existing live workspace.
        #
        # Asked of Docker rather than of the roster, because a roster account is not a running
        # container: an account that has never logged in, or whose workspace has been reaped,
        # has no c3t-ws-<user> to exec into, and `docker exec` against a name that is not there
        # fails exactly the way a blocked connection does. Taking the first active account on
        # the roster therefore turned a missing container into "Workspace cannot reach the
        # API", which sends an operator to look at the firewall for a problem that is not there.
        #
        # A real workspace when one is running, and one of our own when none is. The rule
        # being tested is `-s 172.24.n.10/32 -d 172.21.0.10 --dport 8000` - a /32 on the
        # workspace address - so the three probe containers above cannot stand in for it:
        # they sit at .249 and .250, the rule does not cover them, and a refusal from there
        # would be correct rather than a finding.
        #
        # Requiring a live workspace made this check depend on somebody being logged in. The
        # nightly recycle removes every workspace container, so between 0005 and the first
        # login of the next practice there are none, and an operator checking the range
        # BEFORE the night - which is the useful time to check it - got a hard FAIL naming a
        # firewall that was fine. The daily 1700 doctor in the manual sat in that window.
        workspace = command('docker', 'ps', '--filter', 'label=c3t.kind=workspace',
                            '--format', '{{.Names}}').split()
        if workspace:
            workspace = workspace[0]
        else:
            # A spare index: the firewall writes the .10 rule for 1..46 unconditionally, so
            # an index above the roster has a working rule and no cadet who could collide
            # with it. Picked from the top down, skipping any network that already exists.
            taken = set(command('docker', 'network', 'ls', '--format', '{{.Name}}').split())
            spare = next((n for n in range(46, 0, -1) if f'c3t-u{n}' not in taken), None)
            if spare is None:
                raise RuntimeError('No spare cadet index to stand a probe workspace on; '
                                   'have one cadet log in and run doctor --network again.')
            name = f'c3t-u{spare}'
            runner.network(name, f'172.24.{spare}.0/24', name)
            created_networks.append(name)
            workspace = prefix + '-workspace'
            command('docker', 'run', '-d', '--name', workspace, '--network', name,
                    '--ip', f'172.24.{spare}.10', '--cap-drop', 'ALL', '--read-only',
                    '--memory', '64m', '--pids-limit', '32', '--entrypoint', 'sleep',
                    runner.workspace_image, 'infinity')
            created.append(workspace)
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
