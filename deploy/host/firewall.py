#!/usr/bin/env python3
"""Install owned chains without flushing Docker, libvirt or the host firewall."""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dnswatch


def ipt(*args, check=True):
    return subprocess.run(['iptables', '-w', '10', *args], check=check, capture_output=True, text=True)


def chain(name):
    ipt('-N', name, check=False)


def hook(parent, child):
    if ipt('-C', parent, '-j', child, check=False).returncode:
        ipt('-I', parent, '1', '-j', child)


# ttyd inside each workspace, reachable only by the edge. Kept here beside the rules that
# are the whole of its protection.
CONSOLE_PORT = 7681
# websockify inside each workspace, in front of that cadet's desktop. Same exposure, same
# two rules, and the same reason the DROP comes first.
DESKTOP_PORT = 6080


def install():
    # Reject unsupported nftables Docker backend; iptables-nft frontend is supported.
    if ipt('-S', 'DOCKER-USER', check=False).returncode:
        raise SystemExit('Docker DOCKER-USER missing: configure Docker iptables firewall backend first')
    for name in ('C3T-FORWARD', 'C3T-INPUT', 'C3T-ACCESS', *dnswatch.CHAINS):
        chain(name)
    # Do not erase runner-owned C3T-ACCESS rules during a firewall refresh.
    # Build replacement chains then atomically restore our rules under xtables lock.
    forward = []
    def allow(*args):
        forward.append('-A C3T-FORWARD ' + ' '.join(args))
    # Read before anything can accept. These rules only LOG and fall through, so they change
    # no packet's fate, but they have to come before C3T-ACCESS: a packet the runner has
    # already accepted never reaches the rest of this chain to be read.
    forward.extend(dnswatch.dispatch())
    allow('-j', 'C3T-ACCESS')
    # The persistent AD DC and its two joined members must communicate internally.
    allow('-m', 'iprange', '--src-range', '172.22.0.10-172.22.0.12', '--dst-range', '172.22.0.10-172.22.0.12', '-j', 'ACCEPT')
    for n in range(1, 47):  # every permanent roster index, cadet, visitor and demo
        net = f'172.24.{n}.0/24'
        ws = f'172.24.{n}.10/32'
        allow('-s', ws, '-d', '172.21.0.10', '-p', 'tcp', '--dport', '8000', '-j', 'ACCEPT')
        allow('-s', '172.21.0.10', '-d', ws, '-m', 'conntrack', '--ctstate', 'ESTABLISHED,RELATED', '-j', 'ACCEPT')
        # The browser console. ttyd serves this cadet's own shell on .10:7681, so the two
        # rules below are the whole of its exposure: the edge may open it, and the exercise
        # target on this same /24 may not. The DROP comes first because the intra-subnet
        # ACCEPT underneath is what a target would otherwise ride back into the shell of the
        # cadet attacking it.
        #
        # The desktop is the same case with more at stake: a target that could open 6080
        # would be looking at the screen of the cadet attacking it, and typing on it.
        for port in (CONSOLE_PORT, DESKTOP_PORT):
            allow('-s', f'172.24.{n}.0/24', '-d', ws, '-p', 'tcp', '--dport', str(port),
                  '-m', 'conntrack', '--ctstate', 'NEW', '-j', 'DROP')
            allow('-s', '172.21.0.50', '-d', ws, '-p', 'tcp', '--dport', str(port), '-j', 'ACCEPT')
        allow('-s', ws, '-d', '172.21.0.50', '-m', 'conntrack', '--ctstate', 'ESTABLISHED,RELATED', '-j', 'ACCEPT')
        allow('-s', net, '-d', net, '-j', 'ACCEPT')
    # The workspace reaches the internet; nothing else on the range does.
    #
    # A cadet needs to install a package, read documentation and reach Hack The Box, and a
    # lab where none of that works is a lab people leave. The exercise targets on the same
    # /24 must stay exactly as sealed as they were, so this is scoped to the workspace
    # address .10 and never the target range .20 upwards.
    #
    # Private space is refused first and the accept comes after, which is what keeps this
    # from being a hole rather than a door: a workspace can reach the public internet and
    # cannot reach the campus network, another cadet, the control plane, the VM range or
    # this host. Return traffic is masqueraded at POSTROUTING below, so what leaves looks
    # like the server and nothing on the far side learns the range's addressing.
    for n in range(1, 47):
        ws = f'172.24.{n}.10/32'
        for private in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16'):
            allow('-s', ws, '-d', private, '-j', 'DROP')
        allow('-s', ws, '-o', 'ens33', '-j', 'ACCEPT')
        allow('-d', ws, '-i', 'ens33', '-m', 'conntrack', '--ctstate', 'ESTABLISHED,RELATED', '-j', 'ACCEPT')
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
    flush = ''.join(f'-F {name}\n' for name in ('C3T-FORWARD', 'C3T-INPUT', *dnswatch.CHAINS))
    rules = ('*filter\n' + flush
             + '\n'.join(forward + incoming + dnswatch.chain_rules()) + '\nCOMMIT\n')
    subprocess.run(['iptables-restore', '--wait', '10', '--noflush'], input=rules, text=True, check=True)
    hook('DOCKER-USER', 'C3T-FORWARD')
    hook('FORWARD', 'C3T-FORWARD')
    hook('INPUT', 'C3T-INPUT')
    # Two NAT rules, and this is the first.
    #
    # Workspace traffic leaving for the internet is masqueraded to the server's own address.
    # Without it the far side would be answering 172.24.<n>.10, which nothing outside this
    # host can route, so every connection would hang. Scoped to the workspace addresses
    # rather than the whole /16 so an exercise target can never be the thing that reaches
    # out, and only on the campus interface; the filter rules above have already refused
    # every private destination by the time a packet gets here.
    for index in range(1, 47):
        egress = ('-s', f'172.24.{index}.10/32', '-o', 'ens33', '-j', 'MASQUERADE')
        if subprocess.run(['iptables', '-w', '10', '-t', 'nat', '-C', 'POSTROUTING', *egress],
                          capture_output=True).returncode:
            subprocess.run(['iptables', '-w', '10', '-t', 'nat', '-A', 'POSTROUTING', *egress],
                           check=True, capture_output=True)
    # The second, and without it no cadet can use `c3t` at all.
    #
    # A workspace reaches the API at 172.21.0.10:8000 and the filter rules above permit it, so
    # the request arrives. The reply never comes. c3t-control is an internal Docker network,
    # which means Docker installs no default gateway through it, so the API container's only
    # route back to 172.24.0.0/16 is its default route out the campus-facing publish bridge,
    # and the reply to a request that arrived on the control interface is never emitted.
    # Verified with tcpdump: the SYN is delivered inside the container's namespace and no
    # SYN-ACK leaves on either interface.
    #
    # Rewriting the source to the control gateway makes the reply's destination an address on
    # the API's own connected subnet, so it answers over the interface the request came in on
    # and the path is symmetric. Chosen over the alternatives because it is one rule in the
    # file that already owns this host's packet policy: giving the container a static route
    # needs NET_ADMIN inside it, and making c3t-control routable would let the control plane
    # reach the campus network, which is the property that network exists to remove.
    #
    # The API attributes a request to the bearer token rather than to its source address, and
    # login source IPs are recorded by login.py on the host, so nothing loses attribution.
    snat = ('-s', '172.24.0.0/16', '-d', '172.21.0.10', '-p', 'tcp', '--dport', '8000',
            '-j', 'SNAT', '--to-source', '172.21.0.1')
    if subprocess.run(['iptables', '-w', '10', '-t', 'nat', '-C', 'POSTROUTING', *snat],
                      capture_output=True).returncode:
        subprocess.run(['iptables', '-w', '10', '-t', 'nat', '-I', 'POSTROUTING', '1', *snat],
                       check=True, capture_output=True)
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
