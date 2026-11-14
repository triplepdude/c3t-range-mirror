LESSON = {
    "slug": "nmap",
    "topic": "Nmap",
    "tagline": "Every engagement starts with what is listening. Nmap answers that, and the answer decides your whole plan.",
    "objectives": [
        "Find live hosts on a range and explain why a host may answer nothing",
        "Choose between SYN and connect scans and read every port state correctly",
        "Run service, version, OS, and NSE script scans against a discovered host",
        "Save output with -oA and route a scan through a SOCKS pivot with proxychains",
    ],
    "key_terms": [
        ("Host discovery", "Deciding which addresses are alive before scanning their ports"),
        ("SYN scan", "-sS: sends SYN, reads the reply, never completes the handshake"),
        ("Connect scan", "-sT: full TCP handshake via the OS, needed without root"),
        ("Filtered", "No usable reply came back; a firewall dropped the probe"),
        ("NSE", "Nmap Scripting Engine: Lua scripts for enumeration and vuln checks"),
        ("Timing template", "-T0 to -T5: preset speed and parallelism, not a magic switch"),
    ],
    "concepts": [
        {
            "title": "Host discovery: who is actually there",
            "bullets": [
                "By default nmap pings a range first and only port-scans what replies",
                "The ping is not just ICMP: it also probes TCP 80 and 443 and ARP on a local LAN",
                "-sn does discovery only and skips ports, which is your fast first sweep",
                "-Pn skips discovery and scans everything as if it were up: slow but honest",
                "Windows firewalls drop ICMP by default, so a live host can look dead",
            ],
            "code": [
                "nmap -sn 10.10.10.0/24",
                "nmap -Pn -p22,80,443 10.10.10.5",
                "nmap -sn -PS22,80,443 10.10.10.0/24",
                "nmap -iL hosts.txt -sn -oA sweep",
            ],
            "depth": "On the same LAN nmap uses ARP regardless of -P flags because ARP cannot be firewalled. Off-subnet, that free reliability is gone.",
            "callout": "In competition, if a host you were told exists shows down, re-run with -Pn before you report anything.",
        },
        {
            "title": "SYN vs connect, and what a scan really does",
            "bullets": [
                "TCP opens with SYN, then SYN-ACK from an open port, then ACK from you",
                "-sS sends the SYN and stops after the reply, so the app never logs a connection",
                "-sS needs raw sockets, which means root. Without root nmap silently uses -sT",
                "-sT asks the kernel to fully connect, which is slower and lands in app logs",
                "-sU scans UDP: no handshake exists, so it is slow and full of open|filtered",
            ],
            "code": [
                "sudo nmap -sS -p- 10.10.10.5",
                "nmap -sT -p 1-1000 10.10.10.5",
                "sudo nmap -sU --top-ports 20 10.10.10.5",
                "sudo nmap -sS -p- --min-rate 2000 10.10.10.5",
            ],
            "depth": "-sS is stealthy only against the application, not an IDS: anything watching the wire sees a flood of unmatched SYNs.",
            "callout": "Through proxychains only -sT works. Raw-socket scans cannot traverse a SOCKS proxy at all.",
            "video": {
                "id": "RxoQTV74s1c",
                "title": "Stealth Scan vs Connect Scan on the Wire",
                "channel": "Chris Greer",
                "start": "1:05",
                "end": "7:02",
                "watch_for": [
                    "sudo nmap -sS against port 80, captured live in Wireshark",
                    "The SYN scan sends a RST back instead of the final ACK",
                    "The -sS SYN carries only MSS 1460 and a 1024-byte window",
                ],
                "ask": "He says a full connect scan can be logged. Which scan would you run on a scored box, and why?",
            },
        },
        {
            "title": "Port states: read them precisely",
            "bullets": [
                "open: something replied SYN-ACK and is accepting connections",
                "closed: the host replied RST. The host is up but nothing is listening there",
                "filtered: no reply or an ICMP error. A firewall ate the probe",
                "open|filtered: nmap cannot tell. Standard for UDP and for FIN or NULL scans",
                "All ports filtered means firewall; all closed means host up and bare",
            ],
            "code": [
                "nmap -p 22,80,445 10.10.10.5",
                "nmap --reason -p- 10.10.10.5",
                "nmap -p- --open 10.10.10.5",
                "sudo nmap -sA -p 80 10.10.10.5",
            ],
            "depth": "--reason prints the packet behind each state. An ACK scan (-sA) tells you if a firewall is stateful, not if a port is open.",
            "callout": "closed and filtered mean very different things. Confusing them wastes hours on a host that is not filtering at all.",
            "video": {
                "id": "F2PXe_o7KqM",
                "title": "Open vs Closed, Packet by Packet",
                "channel": "David Bombal",
                "start": "8:55",
                "end": "9:38",
                "watch_for": [
                    "An open port answers the SYN with a SYN/ACK",
                    "Port 80 is closed, so the answer is a reset, not silence",
                    "Talk to the hand: a closed port resets you straight away",
                ],
                "ask": "A third port sends back nothing at all. Why does nmap call that filtered and not closed?",
            },
        },
        {
            "title": "Service, version, and OS detection",
            "bullets": [
                "A port number is a convention, not a promise. 8080 might be SSH",
                "-sV connects and matches banners against nmap-service-probes to name the software",
                "Version strings feed straight into searchsploit and your exploit choice",
                "-O guesses the OS from TCP/IP stack fingerprints and needs root",
                "-A bundles -sV -O --script=default --traceroute: loud, but one command",
            ],
            "code": [
                "sudo nmap -sV -sC -p- -oA full 10.10.10.5",
                "nmap -sV --version-intensity 9 -p 8080 10.10.10.5",
                "sudo nmap -O 10.10.10.5",
                "sudo nmap -A -p22,80 10.10.10.5",
            ],
            "depth": "-sV listens first, so a service that speaks on connect is fingerprinted free. --version-intensity 0-9 sets probe effort.",
            "callout": "-O against a VM or a container is unreliable. Trust the service versions over the OS guess every time.",
        },
        {
            "title": "NSE scripts and timing",
            "bullets": [
                "NSE is Lua scripts shipped in /usr/share/nmap/scripts for deeper enumeration",
                "-sC runs the default safe set; --script=name,category runs what you pick",
                "Useful categories: default, safe, discovery, auth, vuln (vuln is intrusive)",
                "-T3 is the default. -T4 is normal for a lab; -T5 loses packets and lies to you",
                "--min-rate and --max-retries give you real speed control, unlike -T alone",
            ],
            "code": [
                "nmap --script=http-title,http-enum -p80 10.10.10.5",
                "nmap --script=smb-enum-shares -p445 10.10.10.5",
                "nmap --script-help=ftp-anon",
                "sudo nmap -p- --min-rate 5000 -T4 10.10.10.5",
                "ls /usr/share/nmap/scripts | grep smb",
            ],
            "depth": "The vuln category actually attacks and can crash old services. Read --script-help before running one in a scored environment.",
            "callout": "Rate is what breaks scans, not the T number. Drop --min-rate before you drop timing when results look flaky.",
        },
        {
            "title": "Output files and scanning through a pivot",
            "bullets": [
                "-oA base writes base.nmap, base.gnmap, and base.xml at once. Always use it",
                "You will need the raw scan hours later for your report and your teammates",
                ".gnmap greps cleanly for open ports; .xml feeds Metasploit and other tools",
                "To reach an internal subnet, tunnel through a foothold with SSH -D or chisel",
                "proxychains nmap -sT -Pn is the only combination that works over SOCKS",
            ],
            "code": [
                "sudo nmap -sS -sV -p- -oA scans/target 10.10.10.5",
                "grep ' open ' scans/target.gnmap",
                "ssh -D 1080 -N user@10.10.10.5",
                "proxychains nmap -sT -Pn -p22,80,445 172.16.5.10",
                "nmap --resume scans/target.nmap",
            ],
            "depth": "--resume picks a killed scan back up from the .nmap or .gnmap file, which saves a two-hour -p- you accidentally Ctrl-C'd.",
            "callout": "Set the SOCKS port in /etc/proxychains4.conf and use proxychains4 -q, or the noise buries your actual results.",
        },
    ],
    "diagrams": [
        {
            "title": "Why -sS Never Finishes the Shake",
            "kind": "flow",
            "eyebrow": "A half-open scan, packet by packet",
            "nodes": [
                "nmap sends SYN",
                "port answers",
                "nmap sends RST",
                "state: open",
            ],
            "edges": [
                "SYN",
                "SYN/ACK",
                "RST, no ACK",
            ],
            "caption": "The reply alone proves the port is open, so nmap tears down before the app ever sees a session.",
            "notes": [
                "No handshake completes, so many application logs stay empty; firewall logs still record it.",
                "-sS needs raw sockets and therefore root; without root you fall back to -sT and a full connect.",
                "RST back means closed, and no reply at all means filtered, not closed.",
            ],
        },
        {
            "title": "Narrowing a Range to Findings",
            "kind": "flow",
            "nodes": [
                "target range",
                "host discovery",
                "live hosts",
                "port scan",
                "service versions",
            ],
            "edges": [
                "-sn sweep",
                "ARP or ICMP",
                "-sS probes",
                "-sV banners",
            ],
            "caption": "Each stage throws away most of the address space so the expensive scans run on almost nothing.",
            "notes": [
                "Hosts that block ping vanish at stage one; use -Pn when you already know a target is up.",
                "-sV actually connects and talks, so it is loud and slow compared with the SYN sweep before it.",
            ],
        },
    ],
    "demo": {
        "title": "Full workflow on one host, start to finish",
        "setup": "Kali against a single lab host on 10.10.10.0/24, scans/ directory open beside the terminal",
        "steps": [
            "Sweep the range with -sn and pick the one host that answers",
            "Kick off a full -p- SYN scan with --min-rate in one pane and let it run",
            "In a second pane, scan the top ports so you have something to work while waiting",
            "Take the open ports from the fast scan and re-scan just those with -sV -sC",
            "Read --reason output on a filtered port and explain why it is not closed",
            "Show the three -oA files and grep the .gnmap for a clean port list",
            "Set up ssh -D 1080 and re-scan an internal host with proxychains nmap -sT -Pn",
        ],
        "code": [
            "nmap -sn 10.10.10.0/24 -oA scans/sweep",
            "sudo nmap -sS -p- --min-rate 2000 \\",
            "  -oA scans/all 10.10.10.5",
            "grep ' open ' scans/all.gnmap",
            "sudo nmap -sV -sC -p22,80,445 \\",
            "  -oA scans/deep 10.10.10.5",
            "proxychains nmap -sT -Pn -p80 172.16.5.10",
        ],
    },
    "cheatsheet": [
        ("nmap -sn 10.10.10.0/24", "Host discovery only, no port scan"),
        ("nmap -Pn host", "Skip discovery, scan as if the host is up"),
        ("sudo nmap -sS -p- host", "SYN scan of all 65535 TCP ports"),
        ("nmap -sT host", "Full-connect scan; works without root and over SOCKS"),
        ("sudo nmap -sU --top-ports 20", "UDP scan of the 20 most common ports"),
        ("nmap -sV -sC host", "Version detection plus default NSE scripts"),
        ("nmap --reason -p- host", "Show the packet that decided each port state"),
        ("nmap --script=smb-enum-shares", "Run a specific NSE script by name"),
        ("nmap -oA scans/target host", "Save normal, grepable, and XML output at once"),
        ("proxychains nmap -sT -Pn h", "Scan through a SOCKS pivot to an internal host"),
    ],
    # The box a section gets when nobody filed a plan, and the drills that run on it.
    # service-box is the scan report that lies: 67 reads as dhcps, 69/udp as tftp, and the
    # default top-1000 sweep finds only one of the four listeners. Every number below was
    # measured against the pinned image, not against a cadet's own Kali, which is rebuilt
    # from a rolling distribution. Eleven of the twelve are graded by the platform.
    "section_target": "service-box",
    "section_drills": {
        "black": [
            {
                "text": "Open sockets to 67 until it refuses with 421. How many clients does this node serve at once?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "The scan found the port; 67 reads files. Walk its LOG argument to /root/drill2.txt and hand it in.",
                "verify": "flag",
                "where": "root-home",
            },
            # The deliverable is a script somebody reads, so it is signed off in the room.
            # No accepted string separates a working NSE script from a lucky one.
            {
                "text": "Write an NSE script that names drillctl off the 67 banner, run it on the box, show your SL the output.",
                "verify": "manual",
            },
        ],
        "gold": [
            {
                "text": "Only udp/69 describes this box in one piece. Which directory does its reply call the spool?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "-sV on 5140 gets no reply but is recorded. In intake.log on 67, name the .bak file nmap asked for.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Nothing on the box names it: walk LOG on 67 out to /opt/drill/flags/drill3.txt and hand in the flag.",
                "verify": "flag",
                "where": "drill-dir",
            },
        ],
        "grey": [
            {
                "text": "-sV names none of 67, 79 or 5140. Which of them tells you its own name and version unasked?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run sudo nmap -sU -p69 --reason. It says open, not open|filtered. What reason does nmap print?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "A scan finds ports, not files. Ask 67 for LOGS, then LOG drill3.txt, and hand in the flag.",
                "verify": "flag",
                "where": "logs",
            },
        ],
        "red": [
            {
                "text": "Run sudo nmap -sS -p- against the box. How many TCP ports come back open?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Now run nmap with no port flags at all. Only one of those ports shows up: which number?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run sudo nmap -sU -p69 against the box. What name does nmap print in the SERVICE column?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: enumerate and document one host",
        "scenario": "Your section is given a lab host and 30 minutes. Produce a port and service inventory another cadet could hand to an exploitation team without asking you a single follow-up question.",
        "tasks": [
            "Sweep the range with -sn, identify your target, and save the sweep with -oA",
            "Run a full TCP -p- scan with -oA and list every open port from the .gnmap file",
            "Re-scan only the open ports with -sV -sC and record exact service versions",
            "Run --reason on a filtered port and explain in one sentence why it is filtered, not closed",
            "Pick one service, run a relevant NSE script against it, and state what the output means",
            "Scan a second host through a SOCKS pivot with proxychains and explain why -sS cannot work there",
        ],
        "deliverable": "Show your SL your scans/ directory with all -oA files plus a written port, service, version table",
        "stretch": "Rerun the full scan tuned for speed, document the settings, and prove you lost no open ports",
    },
    "pitfalls": [
        "Scanning only the default top 1000 ports and missing the service the challenge is built around",
        "Running -sS without sudo: nmap quietly downgrades to -sT and your results change",
        "Reporting a host as down when ICMP is simply filtered; always retry with -Pn",
        "Not using -oA, then losing a two-hour full scan and having nothing for the writeup",
    ],
    "resources": [
        ("Nmap Reference Guide", "nmap.org/book/man.html"),
        ("NSE script documentation", "nmap.org/nsedoc/"),
        ("TryHackMe: Nmap", "tryhackme.com + search: Nmap"),
        ("HTB Academy: Network Enumeration", "academy.hackthebox.com + search: Network Enumeration"),
        ("man page", "man 1 nmap"),
    ],
    "checks": [
        ("What is the difference between a closed port and a filtered port?", "Closed replied RST; filtered gave no usable reply, so a firewall dropped it"),
        ("Why must you use -sT -Pn through proxychains instead of -sS?", "SOCKS carries only full TCP connections; raw-socket SYN scans cannot traverse it"),
        ("What three files does -oA scans/target produce and why does it matter?", ".nmap, .gnmap, .xml; you keep grepable and tool-readable results for later"),
    ],
}
