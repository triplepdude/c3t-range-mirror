#!/usr/bin/env python3
"""Install owned chains without flushing Docker, libvirt or the host firewall."""
import subprocess


def ipt(*args, check=True):
    return subprocess.run(['iptables', '-w', '10', *args], check=check, capture_output=True, text=True)


def chain(name):
    ipt('-N', name, check=False)


def hook(parent, child):
    if ipt('-C', parent, '-j', child, check=False).returncode:
        ipt('-I', parent, '1', '-j', child)


def install():
    # Reject unsupported nftables Docker backend; iptables-nft frontend is supported.
    if ipt('-S', 'DOCKER-USER', check=False).returncode:
        raise SystemExit('Docker DOCKER-USER missing: configure Docker iptables firewall backend first')
    for name in ('C3T-FORWARD', 'C3T-INPUT', 'C3T-ACCESS'):
        chain(name)
    # Do not erase runner-owned C3T-ACCESS rules during a firewall refresh.
    # Build replacement chains then atomically restore our rules under xtables lock.
    forward = []
    def allow(*args):
        forward.append('-A C3T-FORWARD ' + ' '.join(args))
    allow('-j', 'C3T-ACCESS')
    # The persistent AD DC and its two joined members must communicate internally.
    allow('-m', 'iprange', '--src-range', '172.22.0.10-172.22.0.12', '--dst-range', '172.22.0.10-172.22.0.12', '-j', 'ACCEPT')
    for n in range(1, 47):  # every permanent roster index, cadet, visitor and demo
        net = f'172.24.{n}.0/24'
        ws = f'172.24.{n}.10/32'
        allow('-s', ws, '-d', '172.21.0.10', '-p', 'tcp', '--dport', '8000', '-j', 'ACCEPT')
        allow('-s', '172.21.0.10', '-d', ws, '-m', 'conntrack', '--ctstate', 'ESTABLISHED,RELATED', '-j', 'ACCEPT')
        allow('-s', net, '-d', net, '-j', 'ACCEPT')
    for net in ('172.24.0.0/16', '172.23.0.0/24', '172.22.0.0/24'):
        allow('-s', net, '-j', 'DROP')
        allow('-d', net, '-j', 'DROP')
    # c3t-publish is documented as ingress-only and was not. Masquerade is off on the bridge,
    # but nothing stopped a container on it originating a flow, so c3t-edge, c3t-api and
    # c3t-gitea could put unmasqueraded packets onto the campus LAN. Scoped to NEW and INVALID
    # rather than dropping the subnet outright: the reply leg of every published-port
    # connection is still -i c3t-pub -o ens33 with a 172.20.0.x source at this hook, because
    # the un-DNAT happens later at nat POSTROUTING. A blanket source drop here takes the
    # dashboard and Gitea offline for the whole team.
    allow('-i', 'c3t-pub', '!', '-o', 'c3t-pub', '-m', 'conntrack', '--ctstate', 'NEW,INVALID', '-j', 'DROP')
    allow('-j', 'RETURN')
    incoming = [
        '-A C3T-INPUT -s 172.21.0.10 -d 172.21.0.1 -p tcp --dport 8090 -j ACCEPT',
        '-A C3T-INPUT -i c3t-range -p udp --sport 68 --dport 67 -j ACCEPT',
        '-A C3T-INPUT -i lo -j RETURN',
        '-A C3T-INPUT -p tcp --dport 8090 -j DROP',
        # docker-proxy serves the loopback publishes from the host namespace, so their
        # replies arrive on c3t-pub from 172.20.0.0/24 and land in INPUT rather than on lo.
        # Admit host-initiated flows before the drop below; nothing the publish bridge
        # originates can be ESTABLISHED, so this opens no new path.
        '-A C3T-INPUT -s 172.20.0.0/24 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
    ]
    # 172.20.0.0/24 was absent from this list, so the three campus-facing containers could
    # reach every service bound on the host, including sshd.
    for net in ('172.24.0.0/16', '172.23.0.0/24', '172.22.0.0/24', '172.21.0.0/24', '172.20.0.0/24'):
        incoming.append(f'-A C3T-INPUT -s {net} -j DROP')
    incoming.append('-A C3T-INPUT -j RETURN')
    rules = '*filter\n-F C3T-FORWARD\n-F C3T-INPUT\n' + '\n'.join(forward + incoming) + '\nCOMMIT\n'
    subprocess.run(['iptables-restore', '--wait', '10', '--noflush'], input=rules, text=True, check=True)
    hook('DOCKER-USER', 'C3T-FORWARD')
    hook('FORWARD', 'C3T-FORWARD')
    hook('INPUT', 'C3T-INPUT')
    # No IPv6 service or allocation is part of this design. Block link-local IPv6 too.
    def ipv6(*args, check=True):
        return subprocess.run(['ip6tables', '-w', '10', *args], check=check, capture_output=True)
    ipv6('-N', 'C3T-IPV6', check=False)
    for interface_switch in ('-i', '-o'):
        rule = (interface_switch, 'c3t+', '-j', 'DROP')
        if ipv6('-C', 'C3T-IPV6', *rule, check=False).returncode:
            ipv6('-A', 'C3T-IPV6', *rule)
    for parent in ('INPUT', 'FORWARD'):
        if ipv6('-C', parent, '-j', 'C3T-IPV6', check=False).returncode:
            ipv6('-I', parent, '1', '-j', 'C3T-IPV6')
    print('C3T isolation installed; run c3tctl doctor --network for live probes.')


if __name__ == '__main__':
    install()
