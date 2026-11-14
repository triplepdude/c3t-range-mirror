LESSON = {
    "slug": "vpn-config",
    "topic": "WireGuard / OpenVPN Config",
    "tagline": "If the VPN is wrong you cannot reach the target, and scoring starts without you. Fix it in two minutes.",
    "objectives": [
        "Explain what a competition VPN profile actually does to your routing table",
        "Connect to an HTB or CTF lab with a .ovpn file and confirm you have the tunnel IP",
        "Build a WireGuard peer with keys, AllowedIPs, and wg-quick and bring it up",
        "Diagnose no-route, DNS leak, and MTU failures without guessing",
    ],
    "key_terms": [
        ("Tunnel interface", "Virtual NIC (tun0, wg0) carrying encapsulated traffic"),
        ("Full tunnel", "Default route goes through the VPN; all traffic leaves there"),
        ("Split tunnel", "Only listed subnets route through the VPN"),
        ("AllowedIPs", "WireGuard: crypto key routing plus route creation, per peer"),
        ("MTU", "Largest frame that fits; encapsulation shrinks the usable payload"),
        ("DNS leak", "Name lookups going to your local resolver, not the lab's"),
    ],
    "concepts": [
        {
            "title": "Why competitions hand you a VPN profile",
            "bullets": [
                "Lab targets use private RFC1918 addresses that are not reachable from the internet",
                "The profile puts your machine logically inside the lab network as another host",
                "It also isolates and monitors: the organizer sees who touched what, and can cut you off",
                "Your tunnel IP is your identity for scoring, so note it the moment you connect",
                "Nothing about a lab VPN makes you anonymous; it is access, not privacy",
            ],
            "code": [
                "ip addr show tun0",
                "ip addr show wg0",
                "ip route get 10.10.10.10",
            ],
            "depth": "Most labs put all competitors in one broadcast domain, so your host is a target too: firewall your tun IP before scanning.",
            "callout": "Screenshot or write down your tunnel IP. Half of all 'my box is broken' tickets are a changed IP.",
        },
        {
            "title": "Tunneling and routing fundamentals",
            "bullets": [
                "A tunnel wraps your packet in another packet, so it can cross a network that would drop it",
                "The kernel picks an interface by the most specific matching route, not by the VPN being up",
                "ip route shows your table; the default via line is where unmatched traffic goes",
                "0.0.0.0/1 plus 128.0.0.0/1 is the classic trick to beat the real default route",
                "If a target subnet has no route, packets never enter the tunnel at all",
            ],
            "code": [
                "ip route",
                "ip route get 10.129.0.5",
                "ip -br addr",
                "sudo ip route add 10.129.0.0/16 dev tun0",
            ],
            "depth": "VPN clients rarely replace the default route; two /1 routes beat it while the old default still carries the tunnel's own packets.",
            "callout": "ip route get <target> is the fastest answer to 'is my VPN even being used for this?'",
        },
        {
            "title": "OpenVPN: anatomy and running a .ovpn",
            "bullets": [
                "One .ovpn file usually inlines the CA, client cert, and key between XML-like tags",
                "remote sets the server and port; proto udp is default, tcp is the fallback on filtered nets",
                "dev tun is routed IP; dev tap is bridged Ethernet and is rare in labs",
                "Run it with sudo so it can make the interface and routes; wait for Initialization Sequence Completed",
                "Leave it running in its own terminal or tmux pane; killing it drops every session",
            ],
            "code": [
                "sudo openvpn --config lab.ovpn",
                "sudo openvpn --config lab.ovpn --daemon --log vpn.log",
                "grep -E 'remote|proto|dev|cipher' lab.ovpn",
                "sudo openvpn --config lab.ovpn --proto-force tcp",
            ],
            "depth": "auth-user-pass with a file argument kills the interactive prompt, which is what lets you script a reconnect after a lab drop.",
            "callout": "HTB offers UDP and TCP profiles. On a filtered campus network, the TCP 443 profile is the one that connects.",
        },
        {
            "title": "WireGuard: keys, peers, AllowedIPs",
            "bullets": [
                "Each side has a private key and a public key; you never send the private key anywhere",
                "The [Interface] block is you: PrivateKey, Address, optional DNS and ListenPort",
                "Each [Peer] block is someone else: their PublicKey, Endpoint, and AllowedIPs",
                "AllowedIPs does double duty: which source IPs that peer may use, and what routes get added",
                "wg-quick up reads /etc/wireguard/wg0.conf and does interface, keys, and routes in one step",
            ],
            "code": [
                "wg genkey | tee priv.key | wg pubkey > pub.key",
                "sudo cp lab.conf /etc/wireguard/wg0.conf",
                "sudo chmod 600 /etc/wireguard/wg0.conf",
                "sudo wg-quick up wg0",
                "sudo wg show",
                "sudo wg-quick down wg0",
            ],
            "depth": "WireGuard is silent by design: no handshake until you send traffic, so a fresh peer looks dead until you ping through it.",
            "callout": "AllowedIPs = 0.0.0.0/0 makes it a full tunnel. In a lab you almost always want just the lab subnets.",
        },
        {
            "title": "Split vs full tunnel and route conflicts",
            "bullets": [
                "Full tunnel sends everything through the lab, including your web searches and updates",
                "Split tunnel routes only the target subnets and keeps your normal internet local",
                "Conflicts happen when the lab uses a subnet your home or campus LAN already uses",
                "Symptom: the VPN connects but you lose SSH to your own VM, or DNS stops resolving",
                "Fix by narrowing AllowedIPs, or by re-addressing your local net away from 10.0.0.0/24",
            ],
            "code": [
                "# split tunnel",
                "AllowedIPs = 10.129.0.0/16, 10.10.10.0/24",
                "# full tunnel",
                "AllowedIPs = 0.0.0.0/0, ::/0",
                "ip route show table all | grep -c default",
            ],
            "depth": "For 0.0.0.0/0 wg-quick uses fwmark plus a suppress_prefixlength rule; that is why a full tunnel does not loop its own packets.",
            "callout": "Two VPNs at once is the number one cause of a broken lab connection. Bring one down before the other comes up.",
        },
        {
            "title": "Troubleshooting: route, DNS, MTU",
            "bullets": [
                "No route: ip route get <target>; if it does not name tun0 or wg0, add or fix the route",
                "Connected but nothing responds: many labs block ICMP, so test a real port with nc, not ping",
                "DNS leak: resolvectl status or cat /etc/resolv.conf; lab hostnames need the lab resolver",
                "MTU: small requests work, big pages hang. Encapsulation ate your headroom",
                "Drop MTU to 1420 for WireGuard or 1300 for OpenVPN and retest before blaming the target",
            ],
            "code": [
                "ip route get 10.129.0.5",
                "nc -vz 10.129.0.5 22",
                "ping -M do -s 1400 10.129.0.5",
                "sudo ip link set dev wg0 mtu 1420",
                "resolvectl status | grep -A2 'Link.*wg0'",
            ],
            "depth": "ping -M do -s N finds the real path MTU: the largest N that succeeds plus 28 bytes of IP and ICMP header is your working link MTU.",
            "callout": "If the target only answers on some ports, that is a firewall, not your VPN. Prove routing first, then move on.",
        },
    ],
    "diagrams": [
        {
            "title": "What adding a VPN route really does",
            "kind": "flow",
            "nodes": [
                "App packet",
                "Routing table",
                "tun0 interface",
                "Encrypted UDP",
                "Lab network",
            ],
            "edges": [
                "dst 10.10.x",
                "matched route",
                "encapsulate",
                "peer decrypts",
            ],
            "caption": "The route decides which packets enter the tunnel; the tunnel only wraps what routing sends it.",
            "notes": [
                "A full tunnel adds a default route, so even your normal internet traffic goes through it.",
                "Overlapping subnets break it: a local 10.0.0.0/8 route can swallow the lab range.",
                "If ping fails while tun0 is up, read the route table before blaming the config file.",
            ],
        },
        {
            "title": "AllowedIPs Does Two Jobs",
            "kind": "split",
            "eyebrow": "One line in the peer block is both a route you create and a filter on what you accept",
            "nodes": [
                "Out, dst in AllowedIPs: encrypt",
                "Out, dst in no peer: ENOKEY",
                "In, src inside AllowedIPs: kept",
                "In, src outside it: dropped",
            ],
            "caption": "WireGuard routes by key, not by interface: the same list picks the peer and vets what it may send you.",
            "notes": [
                "wg-quick turns every AllowedIPs entry into a route on wg0, which is why one line can hijack your whole table.",
                "Send to an address no peer claims and the socket fails: ping prints sendmsg: Required key not available.",
                "The inbound check is what stops one lab peer spoofing another's tunnel IP. It is a filter, not just a route.",
                "A full-tunnel peer claims every address, so it may source any IP and all of your traffic leaves through it.",
            ],
        },
    ],
    "demo": {
        "title": "Connect, verify, then build your own peer",
        "setup": "Kali with an HTB-style .ovpn file and a blank /etc/wireguard directory on screen",
        "steps": [
            "Inspect the .ovpn: show the remote line, the proto, and the inlined certificate blocks",
            "Start OpenVPN in a tmux pane and wait for Initialization Sequence Completed",
            "Show tun0 with ip addr, then read the tunnel IP out loud as the identity for scoring",
            "Run ip route get on a lab target to prove traffic will actually use the tunnel",
            "Confirm reachability with nc -vz on a real port instead of relying on ping",
            "Tear it down, then generate a WireGuard keypair and write a minimal wg0.conf",
            "wg-quick up wg0, ping through it once, and show wg show reporting a handshake",
        ],
        "code": [
            "grep -E 'remote|proto|dev' lab.ovpn",
            "sudo openvpn --config lab.ovpn",
            "ip addr show tun0",
            "ip route get 10.129.0.5",
            "nc -vz 10.129.0.5 22",
            "wg genkey | tee priv.key | wg pubkey > pub.key",
            "sudo wg-quick up wg0 && sudo wg show",
        ],
    },
    "cheatsheet": [
        ("sudo openvpn --config lab.ovpn", "Connect to a lab with an OpenVPN profile"),
        ("ip addr show tun0", "Show your OpenVPN tunnel IP"),
        ("ip route get 10.129.0.5", "Prove which interface a target will use"),
        ("wg genkey | wg pubkey", "Generate a WireGuard keypair"),
        ("sudo wg-quick up wg0", "Bring up WireGuard from wg0.conf"),
        ("sudo wg show", "Peers, endpoints, last handshake, transfer"),
        ("AllowedIPs = 10.10.10.0/24", "Split tunnel: route only the lab subnet"),
        ("ping -M do -s 1400 host", "Find the path MTU without fragmenting"),
        ("nc -vz host 22", "Test reachability when ICMP is blocked"),
        ("resolvectl status", "See which resolver each interface uses"),
    ],
    # No section_target: no catalogue box terminates a tunnel, so these run on the cadet's
    # own workspace against dummy interfaces they create. Every graded answer is a routing
    # or policy-routing behaviour of the kernel, or MTU arithmetic - nothing a rebuild of
    # the rolling Kali image can move, and nothing that needs a peer to answer. They do
    # need NET_ADMIN in the workspace, which is how the board starts it. The image ships
    # openvpn but no wg tools, so the drills wanting a live peer or a judged tradeoff
    # stay manual. Each drill names its own dummy so no slide prints another's answer.
    "section_drills": {
        "black": [
            {
                "text": "Recreate wg-quick's full-tunnel rules. Which main-table route does suppress_prefixlength 0 hide?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Add an ip rule with no pref to the stock three. Which priority does the kernel hand it?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "From your own ip rule output, defend why wg-quick needs both rules and what breaks with one",
                "verify": "manual",
            },
        ],
        "gold": [
            {
                "text": "Add 0.0.0.0/1 and 128.0.0.0/1 via lab4 and delete nothing. Which dev does ip route get 8.8.8.8 use?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Add 0.0.0.0/1 via lab6 metric 50 and via lab7 metric 10. Which dev does ip route get 8.8.8.8 name?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Capture port 53 while you resolve a name, then explain to your SL which resolver answered",
                "verify": "manual",
            },
        ],
        "grey": [
            {
                "text": "Route 10.129.0.0/16 via lab0 and 10.129.4.0/24 via lab1. Which dev does ip route get 10.129.4.7 use?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "On a link with mtu 1420, what is the largest ping -M do -s value that still leaves your machine?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Add one route, then add the identical route again. What does the kernel answer the second time?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "red": [
            {
                "text": "Make a dummy called tun9, up, with 10.66.0.2/24. What dev does ip route get 10.66.0.9 name?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run ip link show on the dummy you just made. What MTU does the kernel give it by default?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Set that dummy to mtu 1420, then run ping -M do -s 1600 10.66.0.9. What does ping refuse with?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Get the whole section on the lab net",
        "scenario": "Your section must be connected, verified, and scanning a lab target within thirty minutes, with every cadet able to prove routing works and explain what their VPN did to their routing table.",
        "tasks": [
            "Connect with the provided .ovpn profile and record your tunnel IP address",
            "Run ip route get against the assigned target and state which interface it names",
            "Reach a service on the target with nc -vz and note the port that answered",
            "Write a minimal wg0.conf from a keypair you generate, and bring it up with wg-quick",
            "Convert your WireGuard config from full tunnel to split tunnel and prove the change with ip route",
            "Break your own connection on purpose (bad MTU or route), then diagnose and fix it in under five minutes",
        ],
        "deliverable": "Show your SL: tunnel IP, ip route get output, a successful nc, and your working wg0.conf",
        "stretch": "Script a reconnect watchdog that detects a dropped tunnel and brings the profile back up",
    },
    "pitfalls": [
        "Running two VPNs at once, so the second one silently loses the route fight",
        "Using ping to test a lab target when the lab blocks ICMP, then declaring the VPN broken",
        "Setting AllowedIPs = 0.0.0.0/0 by habit and cutting yourself off from your own network",
        "Blaming the target for hung pages when it is really an MTU problem inside the tunnel",
    ],
    "resources": [
        ("HTB: Connecting to labs (VPN)", "help.hackthebox.com + search: connection pack VPN"),
        ("WireGuard quickstart and man pages", "wireguard.com/quickstart/"),
        ("man wg-quick / man wg", "run: man 8 wg-quick; man 8 wg"),
        ("OpenVPN 2.x reference manual", "openvpn.net/community-resources/reference-manual-for-openvpn-2-6/"),
        ("TryHackMe: What is Networking / Intro", "tryhackme.com + search: What is Networking"),
    ],
    "checks": [
        ("What is the fastest single command to prove a target will use the tunnel?", "ip route get <target>: it names the interface the kernel will actually use."),
        ("What two jobs does AllowedIPs do in a WireGuard peer block?", "Restricts allowed source IPs from that peer, and creates the routes to it."),
        ("Small requests work but large pages hang over the VPN. First suspect?", "MTU: encapsulation overhead is fragmenting or dropping full-size packets."),
    ],
}
