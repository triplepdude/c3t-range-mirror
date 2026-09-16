LESSON = {
    "slug": "networking",
    "topic": "Networking",
    "tagline": "A target you cannot reach is not a target. Networking is how you prove reach, then use it.",
    "objectives": [
        "Read your own address, mask and default route with ip -br a and ip r",
        "Enumerate listening sockets with ss and separate loopback from every interface",
        "Distinguish a dead host, a closed port and a filtered port from the reply you get",
        "Resolve a name with dig and drive a service by hand over nc and curl",
    ],
    "key_terms": [
        ("CIDR", "Address plus prefix length: /24 means the first 24 bits are the network"),
        ("Default route", "Where a packet goes when no more specific prefix matches it"),
        ("Socket", "Protocol plus address plus port; the endpoint one process owns"),
        ("Three-way handshake", "SYN, SYN-ACK, ACK: how every TCP connection opens"),
        ("RST", "TCP reset: nothing is listening, but the host is alive and answering"),
        ("Resolver", "The client library and servers that turn a name into an address"),
    ],
    "concepts": [
        {
            "title": "Addresses, Interfaces and What They Say",
            "bullets": [
                "An interface is a NIC with a name: lo is loopback, eth0 is wired, tun0 is a VPN",
                "ip -br a prints one line each: name, state UP or DOWN, and the addresses on it",
                "10.10.10.5/24 means the first 24 bits are the network: .0 through .255 are local",
                "Your own /24 is your first target list; anything outside it has to cross a router",
                "169.254.x.x means DHCP failed, and no address at all means the link never came up",
            ],
            "code": [
                "ip -br a",
                "ip -br l",
                "ip -4 -br a | grep -v '^lo'",
                "ip a show dev tun0",
            ],
            "depth": "tun0 reads state UNKNOWN, not UP: tunnel drivers have no carrier to report. Trust the UP flag in ip l and the routes in ip r.",
            "callout": "HTB and CCDC VPNs add tun0 and leave eth0 up. Check which interface a target routes over before blaming the box.",
        },
        {
            "title": "Routing: Can the Packet Get There",
            "bullets": [
                "A route maps a destination prefix to an interface and, if not local, a next hop",
                "ip r prints the table; the line starting default catches everything else",
                "The kernel picks the most specific prefix that matches, not the first line listed",
                "ip route get 10.10.10.5 shows the decision for one address, including source IP",
                "ping proves ICMP got there and back. It proves nothing about any TCP port",
            ],
            "code": [
                "ip r",
                "ip route get 10.10.10.5",
                "ping -c 3 -W 1 10.10.10.5",
                "traceroute -n 10.10.10.5",
            ],
            "depth": "A tunnel often carries an MTU below 1500: the handshake works and a big transfer hangs. Find the ceiling with ping -M do -s 1472.",
            "callout": "A ping timeout is not a dead host. Test a TCP port before you write any address off as down.",
        },
        {
            "title": "Ports, Sockets and Who Is Listening",
            "bullets": [
                "A socket is protocol plus address plus port, and one process owns it exclusively",
                "LISTEN means a service is waiting. ESTAB is a live connection with a real peer",
                "0.0.0.0 or * means every interface; 127.0.0.1 means this host only, never remote",
                "ss -tulpn: t TCP, u UDP, l listening, p process, n numeric so nothing resolves",
                "22 ssh, 53 dns, 80 http, 443 https by convention; under 1024 needs root, so spare apps sit on 8080",
            ],
            "code": [
                "ss -tulpn",
                "sudo ss -tulpn",
                "ss -tn state established",
                "ss -tlpn 'sport = :22'",
                "ssh -L 3307:127.0.0.1:3306 user@10.10.10.5",
            ],
            "depth": "ss asks the kernel over netlink, not the wire, so it sees this host only. Whoever closes first holds a port in TIME-WAIT for 60s.",
            "callout": "Without sudo the -p column is blank for sockets you do not own, so a root service looks like it has no owner.",
        },
        {
            "title": "TCP, UDP and What a Reply Means",
            "bullets": [
                "TCP opens with SYN, SYN-ACK, ACK, numbers every byte and resends what is lost",
                "UDP has no handshake and no state: you send a datagram and may hear nothing back",
                "SYN-ACK means open. RST means closed but alive. Silence means something dropped it",
                "A UDP probe to a closed port draws ICMP port unreachable, which is rate limited",
                "So UDP silence is both a working service and a dropped probe: open|filtered",
            ],
            "code": [
                "sudo nmap -sS -p22,80,443 10.10.10.5",
                "sudo nmap -sU --top-ports 20 10.10.10.5",
                "nc -zv 10.10.10.5 22",
                "nc -zvu 10.10.10.5 53",
                "sudo tcpdump -ni eth0 host 10.10.10.5",
            ],
            "depth": "Linux answers one ICMP unreachable per second (icmp_ratelimit), so a fast UDP sweep mislabels closed ports as open|filtered.",
            "callout": "One empty UDP probe proves nothing. Send a protocol-correct payload with nmap -sUV before calling a UDP port open.",
        },
        {
            "title": "DNS: From a Name to an Address",
            "bullets": [
                "The name is resolved before a single packet moves. If that fails, nothing is sent",
                "Order is /etc/hosts then DNS, decided by the hosts line in /etc/nsswitch.conf",
                "/etc/resolv.conf names the servers; dig @server asks one directly and skips them",
                "dig +short name A gives the answer alone; MX, TXT, NS and AXFR give the rest",
                "A name resolving proves a record exists, not that the host is up or reachable",
            ],
            "code": [
                "dig +short example.com A",
                "dig @1.1.1.1 example.com MX +short",
                "dig axfr lab.local @10.10.10.5",
                "getent hosts target.local",
                "cat /etc/hosts /etc/resolv.conf",
            ],
            "depth": "With systemd-resolved, resolv.conf only points at a 127.0.0.53 stub. resolvectl status names the per-link servers dig @ bypasses.",
            "callout": "Add the target name to /etc/hosts. Many lab web apps serve a default page until the Host header matches a real vhost.",
        },
        {
            "title": "Talking to a Service by Hand",
            "bullets": [
                "Once TCP is open a protocol is just text you type and text you read back",
                "nc opens the raw socket. Many services greet first, and that banner names the build",
                "curl -sSI sends a HEAD and prints headers only: status, Server, Location",
                "Typing HTTP by hand proves a port speaks HTTP whatever its number suggests",
                "If nc connects but nothing arrives, speak first; if the port is TLS, swap nc for openssl s_client",
            ],
            "code": [
                "nc -nv 10.10.10.5 22",
                "nc -nv 10.10.10.5 25",
                "curl -sSI http://10.10.10.5/",
                "printf 'GET / HTTP/1.0\\r\\n\\r\\n' | nc -nv 10.10.10.5 80",
                "openssl s_client -connect 10.10.10.5:443",
            ],
            "depth": "s_client sends no SNI unless you add -servername, so you get the default vhost cert; its SAN list leaks internal hostnames.",
            "callout": "HTTP/1.0 needs no Host and the server hangs up for you. HTTP/1.1 needs Host and holds the socket open until timeout.",
        },
    ],
    "diagrams": [
        {
            "title": "One Packet From You to the Service",
            "kind": "flow",
            "eyebrow": "Four decisions happen before a byte reaches the port",
            "nodes": [
                "your command: curl or nc",
                "resolver: name to address",
                "route table: iface and src",
                "the wire: SYN goes out",
                "listening socket answers",
            ],
            "edges": [
                "hostname",
                "A record",
                "chosen path",
                "SYN-ACK",
            ],
            "caption": "Each stage fails in its own way, so where it stops tells you what to fix next.",
            "notes": [
                "DNS failure means no packet was ever sent; retry against a raw IP to rule it out.",
                "No route errors instantly; a dropped packet times out. The delay names the layer.",
                "ss shows the last box from the inside: which process is holding which port.",
            ],
        },
        {
            "title": "Four Answers to One SYN",
            "kind": "split",
            "nodes": [
                "SYN-ACK: open, service there",
                "RST: closed, host alive",
                "no reply: filtered by policy",
                "ICMP unreachable: blocked",
            ],
            "caption": "The reply to a single SYN is most of the diagnosis. Learn to read all four.",
            "notes": [
                "A RST means a device chose to answer you. Silence means policy denies you an answer.",
                "UDP has no SYN-ACK, so silence there covers both a live service and a dropped probe.",
                "Consistent RSTs from every closed port means nothing is filtering in front of the host.",
            ],
        },
    ],
    "demo": {
        "title": "From No Address to a Live Banner",
        "setup": "Kali on the lab VLAN, a target VM at 10.10.10.5, and one local service bound to 127.0.0.1",
        "steps": [
            "Read ip -br a aloud and name the interface and the /24 we are sitting inside",
            "Run ip r, then ip route get 10.10.10.5, and name the iface, gateway and source IP",
            "Ping the target, then ping a host that is up but filtered, and compare the results",
            "Run ss -tulpn and point out a loopback service no outside scan can ever reach",
            "Probe three ports with nc -zv and read the open, closed and timed out results",
            "Resolve with dig +short, break resolv.conf on purpose, and show the failure mode",
            "Open port 80 with nc, type an HTTP/1.0 request by hand, and read the status line",
        ],
        "code": [
            "ip -br a; ip r",
            "ip route get 10.10.10.5",
            "ping -c 2 -W 1 10.10.10.5",
            "ss -tulpn | head",
            "nc -zv 10.10.10.5 22 80 8081",
            "dig +short target.local A",
            "printf 'GET / HTTP/1.0\\r\\n\\r\\n' | nc -nv 10.10.10.5 80",
        ],
    },
    "cheatsheet": [
        ("ip -br a", "One line per interface: state and addresses"),
        ("ip r", "Routing table; the default line is your way out"),
        ("ip route get 10.10.10.5", "Exact route and source IP for one destination"),
        ("ss -tulpn", "Listening TCP and UDP sockets with the process"),
        ("ss -tn state established", "Live TCP connections and the peer on each"),
        ("ping -c 3 -W 1 host", "Three ICMP probes with a one second timeout"),
        ("nc -zv host 22 80 443", "Test several TCP ports without sending data"),
        ("nc -nv host 25", "Open a raw socket and read the banner"),
        ("curl -sSI http://host/", "Response headers only: status and Server"),
        ("dig +short name A", "Just the A records, with no ceremony"),
    ],
    # The box a section gets when nobody filed a plan, and the drills that run on it.
    # Written as questions about the BOX rather than about the cadet's own Kali: service-box
    # is built from a pinned image, so every banner, account and count below was measured on
    # it once and stays true, while anything counted in a workspace changes when that image
    # is rebuilt. Eleven of the twelve are graded by the platform.
    "section_target": "service-box",
    "section_drills": {
        "black": [
            {
                "text": "udp/69 names a roster. Read it through 67: how many of its six accounts does 79 still answer for?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Turn the LOG argument on 67 into a path: read /root/drill2.txt with it and hand in the flag.",
                "verify": "flag",
                "where": "root-home",
            },
            # A program is the deliverable, so a Section Leader watches it run. There is no
            # one string a board could match that would tell a working client from a lucky one.
            {
                "text": "Script the chain: read the roster off 67 and report which of its names 79 still answers for.",
                "verify": "manual",
            },
        ],
        "gold": [
            {
                "text": "WHO on 67 names two accounts on duty. Ask 79 about both: which of the two cannot log in at all?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read auth.log through 67: one username fails over and over and 79 has no account for it. Name it.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Ask 79 where jhicks lives, then read drill3.txt out of that home directory through LOG on 67.",
                "verify": "flag",
                "where": "user-home",
            },
        ],
        "grey": [
            {
                "text": "One TCP listener never answers. Send it a line, then read the spool on 67: which log did it reach?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Send 67 a verb it does not have. Which numeric code does the refusal come back with?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "udp/69 names a file in /etc/drill. Walk LOG out of the spool to /etc/drill/drill3.txt and hand it in.",
                "verify": "flag",
                "where": "service-config",
            },
        ],
        "red": [
            {
                "text": "Connect to TCP 67 with nc. What service name and version does the banner give before you type?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "No TCP scan sees it. Run nc -u to port 69 and read the reply: which TCP port does it call intake?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Send LOGS to TCP 67 to list the spool, then LOG drill3.txt and hand in what comes back.",
                "verify": "flag",
                "where": "logs",
            },
        ],
    },
    "pe": {
        "title": "PE: Prove What Is Reachable, and What Is Not",
        "scenario": "You are put on the lab VLAN with a Kali shell and one target at 10.10.10.5. Nothing is documented. Build a reachability picture your section could hand to an exploitation team without a follow-up.",
        "tasks": [
            "State your own address, mask, default gateway and the interface you will reach the target on",
            "Use ip route get to prove whether 10.10.10.5 is on your subnet or behind the gateway",
            "List every listening socket on your own Kali and mark which ones are loopback only",
            "Classify three target ports as open, closed or filtered and give the evidence for each",
            "Banner two reachable services by hand with nc or curl and name the product and version",
            "Reach a service that is bound to loopback on the target, and prove the access from your host",
        ],
        "deliverable": "A one page table: your address and route, three port states with the evidence, and two banners with versions",
        "stretch": "Repeat the port classification through a SOCKS proxy from ssh -D and say which techniques stop working",
    },
    "pitfalls": [
        "Writing a host off because ping timed out, when ICMP is filtered and 443 answers instantly",
        "Treating closed and filtered as one result; RST means alive and bare, silence means policy",
        "Scanning a name instead of an address, so one stale DNS record sends every probe elsewhere",
        "Reporting your own ss output as the target attack surface; ss only ever sees this host",
    ],
    "resources": [
        ("TryHackMe: What is Networking", "tryhackme.com + search: What is Networking"),
        ("HTB Academy: Intro to Networking", "academy.hackthebox.com + search: Introduction to Networking"),
        ("Nmap: port states explained", "nmap.org/book/man-port-scanning-basics.html"),
        ("iproute2 man pages", "man 8 ip / man 8 ip-route / man 8 ss"),
        ("dig, resolv.conf, resolvectl", "man 1 dig / man 5 resolv.conf / man 1 resolvectl"),
    ],
    "checks": [
        ("One port replies RST and another replies nothing at all. What is the difference?",
         "RST means alive with nothing listening; silence means a firewall dropped the probe"),
        ("The name resolves fine but every connection times out. What have you proved?",
         "Only that a DNS record exists; that says nothing about the host being up or routable"),
        ("Why does an nmap UDP scan report so many ports as open|filtered?",
         "UDP has no handshake, so no reply is both a live service and a silently dropped probe"),
    ],
}
