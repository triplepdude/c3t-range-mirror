LESSON = {
    "slug": "packet-analysis",
    "topic": "Packet Analysis",
    "tagline": "A capture file is a confession: creds, files, and C2 are all sitting in plaintext until you look.",
    "objectives": [
        "Capture traffic with tcpdump and dumpcap without running everything as root",
        "Separate capture filters from display filters and write both correctly",
        "Reconstruct a session with Follow Stream and export files from a capture",
        "Automate extraction with tshark and decrypt TLS using an SSLKEYLOGFILE",
    ],
    "key_terms": [
        ("pcap / pcapng", "Capture file formats; pcapng adds per-packet metadata"),
        ("Capture filter", "BPF applied before writing; discarded packets are gone"),
        ("Display filter", "Wireshark syntax applied after load; non-destructive"),
        ("Promiscuous mode", "NIC keeps frames not addressed to it"),
        ("Three-way handshake", "SYN, SYN-ACK, ACK: how every TCP session opens"),
        ("SSLKEYLOGFILE", "Env var making a browser log TLS secrets for decryption"),
    ],
    "concepts": [
        {
            "title": "Capturing: tcpdump, dumpcap, permissions",
            "bullets": [
                "Sniffing needs raw socket access, so a bare tcpdump run fails as a normal user",
                "On Kali, dpkg-reconfigure wireshark-common plus group wireshark avoids sudo GUI use",
                "Always write to a file with -w; never analyze from a scrolling terminal",
                "-s 0 keeps full packets; a short snaplen silently truncates payloads you need",
                "Ring buffers (-b) keep long captures from filling the disk during an exercise",
            ],
            "code": [
                "sudo tcpdump -i eth0 -s 0 -w cap.pcap",
                "sudo dumpcap -i eth0 -b filesize:100000 -w r.pcapng",
                "sudo usermod -aG wireshark $USER  # then re-login",
                "tcpdump -r cap.pcap -n -c 20",
            ],
            "depth": "dumpcap is the only piece Wireshark actually needs privileged; running tshark as root is a needless RCE surface in dissectors.",
            "callout": "Capture on the quietest interface that still sees the target. A busy uplink buries the one flow you want.",
        },
        {
            "title": "Wireshark: the three panes and time",
            "bullets": [
                "Top pane lists packets, middle decodes layers, bottom shows raw hex and ASCII",
                "Click a field in the middle pane to highlight the exact bytes below it",
                "View > Time Display Format > Seconds Since Beginning of Capture for deltas",
                "Right-click a field and Apply as Column to make an ad hoc dashboard",
                "Coloring rules flag bad TCP; black rows usually mean retransmits or resets",
            ],
            "code": [
                "wireshark -r cap.pcap",
                "wireshark -r cap.pcap -Y 'http.request'",
                "# View > Time Display Format > UTC Date and Time",
            ],
            "depth": "Frame timestamps come from the capturing host's clock, not the wire; comparing two captures needs an NTP-anchored offset first.",
            "callout": "Set time to UTC before you write any report timestamp into a forensics answer.",
        },
        {
            "title": "Capture filters vs display filters",
            "bullets": [
                "Capture filters use BPF syntax (host, port, net) and drop packets permanently",
                "Display filters use Wireshark syntax (ip.addr ==, tcp.port ==) and hide, not delete",
                "Beginners mix them: 'port 80' in the display bar is a syntax error, not a filter",
                "Green bar means valid, red means invalid, yellow means it may not do what you think",
                "Prefer capturing broadly and filtering on display unless disk or volume forces BPF",
            ],
            "code": [
                "# capture filter (BPF)",
                "tcp port 80 and host 10.10.10.5",
                "# display filters (Wireshark)",
                "http.request.method == \"POST\"",
                "ip.addr == 10.10.10.5 && tcp.flags.syn == 1",
                "frame contains \"password\"",
            ],
            "depth": "ip.addr != x is a trap: it is true if either address differs. Use !(ip.addr == x) to actually exclude a host.",
            "callout": "tcp.port covers both directions; tcp.srcport and tcp.dstport when direction matters.",
        },
        {
            "title": "Follow Stream and statistics",
            "bullets": [
                "Right-click a packet > Follow > TCP Stream to rebuild both sides as readable text",
                "Follow HTTP Stream ungzips bodies; Follow TLS Stream is useful only after decryption",
                "Statistics > Protocol Hierarchy shows what is in a capture in about five seconds",
                "Statistics > Conversations sorts by bytes to find the exfil or the beacon",
                "Following a stream auto-applies tcp.stream eq N, which you can edit and reuse",
            ],
            "code": [
                "tcp.stream eq 4",
                "http.request or http.response",
                "# Statistics > Protocol Hierarchy",
                "# Statistics > Conversations > TCP > sort Bytes",
            ],
            "depth": "Beacons look like tiny, near-identical conversations on a fixed interval; sort by duration, not bytes, to surface low-and-slow C2.",
            "callout": "Protocol Hierarchy showing lots of 'Data' usually means a non-standard port. Decode As to fix it.",
        },
        {
            "title": "Extracting files and reading the handshake",
            "bullets": [
                "File > Export Objects > HTTP (or SMB, TFTP, IMF) dumps transferred files to disk",
                "SYN, then SYN-ACK, then ACK: if you never see the third packet the session failed",
                "RST means refused or torn down; repeated SYN with no reply means filtered or down",
                "Relative sequence numbers are on by default and make handshakes readable",
                "Hash exported files and compare against known-good before you call one malware",
            ],
            "code": [
                "tcp.flags.syn == 1 && tcp.flags.ack == 0",
                "tcp.flags.reset == 1",
                "tcp.analysis.retransmission",
                "# File > Export Objects > HTTP > Save All",
            ],
            "depth": "A file spanning a segment the capture missed is truncated silently by Export Objects, so check tcp.analysis.lost_segment first.",
            "callout": "A carved file with the wrong size is a lost-segment artifact, not a corrupt sample.",
        },
        {
            "title": "tshark scripting and TLS decryption",
            "bullets": [
                "tshark is Wireshark's CLI: same dissectors, same display filters, pipeable output",
                "-T fields with -e prints selected fields as columns for grep, sort, and uniq",
                "TLS cannot be broken, but a client can log its session secrets to a key log file",
                "Set SSLKEYLOGFILE before launching the browser or curl, then point Wireshark at it",
                "Preferences > Protocols > TLS > (Pre)-Master-Secret log filename loads the keys",
            ],
            "code": [
                "tshark -r cap.pcap -Y http.request \\",
                "  -T fields -e ip.src -e http.host -e http.request.uri",
                "export SSLKEYLOGFILE=/tmp/keys.log",
                "firefox &",
                "tshark -r tls.pcap -o tls.keylog_file:/tmp/keys.log \\",
                "  -Y http2 -T fields -e http2.headers.path",
            ],
            "depth": "An RSA server key decrypts only non-forward-secret suites; any modern ECDHE handshake needs the key log instead.",
            "callout": "Keys are per-session. A key log captured after the traffic will not decrypt earlier packets.",
        },
    ],
    "diagrams": [
        {
            "title": "From wire bytes to a readable stream",
            "kind": "flow",
            "nodes": [
                "NIC in promisc",
                "pcap frames",
                "Display filter",
                "Stream reassembly",
                "Creds in plaintext",
            ],
            "edges": [
                "raw frames",
                "packet list",
                "matching pkts",
                "tcp payload",
            ],
            "caption": "Wireshark shows packets; Follow Stream stitches them back into the conversation the app sent.",
            "notes": [
                "Capture filters drop traffic forever; display filters only hide it, so capture wide.",
                "Reassembly follows TCP sequence numbers, so out-of-order packets still read cleanly.",
                "Anything not encrypted at layer 7 is recoverable: creds, files, and C2 commands.",
            ],
        },
    ],
    "demo": {
        "title": "From raw capture to recovered credentials",
        "setup": "Kali with eth0 on the lab net; capture of an HTTP login plus a file download on screen",
        "steps": [
            "Capture 30 seconds of lab traffic to a file with dumpcap, then stop cleanly",
            "Open in Wireshark and run Statistics > Protocol Hierarchy to see what is present",
            "Filter http.request.method == POST and find the login submission",
            "Follow HTTP Stream to read the username and password in the request body",
            "Filter for the download, then Export Objects > HTTP and save the file",
            "Repeat the credential hunt headlessly with tshark -T fields to show automation",
            "Load a key log file and re-open a TLS capture to show the same data decrypted",
        ],
        "code": [
            "sudo dumpcap -i eth0 -w /tmp/demo.pcapng",
            "wireshark -r /tmp/demo.pcapng",
            "http.request.method == \"POST\"",
            "tcp.stream eq 3",
            "tshark -r /tmp/demo.pcapng -Y http.request \\",
            "  -T fields -e http.request.uri -e http.file_data",
            "tshark -r tls.pcapng -o tls.keylog_file:/tmp/keys.log",
        ],
    },
    "cheatsheet": [
        ("tcpdump -i eth0 -w f.pcap", "Capture everything on eth0 to a file"),
        ("tcpdump -r f.pcap -n -A", "Replay a file, no DNS, print ASCII payload"),
        ("dumpcap -D", "List interfaces available for capture"),
        ("ip.addr == 10.10.10.5", "All traffic to or from one host"),
        ("tcp.port == 445", "Both directions of one TCP service"),
        ("http.request.method == \"POST\"", "Form submissions and uploads"),
        ("frame contains \"flag\"", "Raw byte search across every packet"),
        ("tcp.stream eq 0", "Isolate one full TCP conversation"),
        ("tshark -r f.pcap -q -z io,phs", "Protocol hierarchy from the CLI"),
        ("editcap -A/-B time in out", "Slice a capture down to a time window"),
    ],
    # The box a section gets when nobody filed a plan, and the drills that run on it.
    # Every answer below was measured on capture-box itself, not in a Kali workspace: the
    # box is pinned, so its heartbeat rotation and its saved capture stay what they were,
    # while a count taken on the rolling workspace image is wrong the next time it builds.
    # The ladder is the box's own chain - read the wire, name where the credential sits,
    # decode and replay it, then walk the fetch parameter out of the spool. Only one flag
    # place on this box is reachable by the packet work alone, and gold has it; the flag
    # black hands in needs the traversal, and its text says so. Eleven of twelve are graded.
    "section_target": "capture-box",
    "section_drills": {
        "black": [
            {
                "text": "Five heartbeat forms rotate and only one carries the credential. How many seq apart does it repeat?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Send udp/9930 a datagram that does not start with BKP/1. Give the last word of the unicast reply.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Chain it: credential off the wire, then walk the fetch name out of the spool. Flag from root's home.",
                "verify": "flag",
                "where": "root-home",
            },
        ],
        "gold": [
            {
                "text": "Recover the Basic credential from the chatter and decode it. Type the password exactly.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
                "exact": True,
            },
            {
                "text": "Use that credential on the log spool. agent.err names a peer that stopped answering. Give its IP.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "The spool index lists a file that is not a log. Fetch it by name, no traversal, and hand it in.",
                "verify": "flag",
                "where": "logs",
            },
        ],
        "grey": [
            {
                "text": "Capture udp/9930 to a file, then read frame times with tshark -T fields. Seconds between beacons?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run the protocol hierarchy on the box's saved capture. How many of its frames are UDP?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Follow the TCP stream in that capture. Name the request header that carries the credential.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "red": [
            {
                "text": "Run sudo tcpdump -i eth0 -n -A udp port 9930. Which node name does the HELLO line announce?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "The box serves a saved capture under /captures/. Download it and open it. How many packets?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "In that capture, follow the one TCP stream. Which log file name does the GET ask for?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Reconstruct the intrusion from one pcap",
        "scenario": "You are handed a single capture from a compromised lab host. Leadership wants to know who talked to whom, what credentials leaked, what file was taken, and whether any of it was encrypted.",
        "tasks": [
            "Open the capture and report the top three protocols from Statistics > Protocol Hierarchy",
            "List every host in the capture and name the two endpoints that moved the most bytes",
            "Recover one set of plaintext credentials and record the stream number that held them",
            "Export the transferred file, hash it with sha256sum, and record the name and hash",
            "Reproduce the credential find headlessly with a single tshark -T fields command",
            "Given the key log file, decrypt the TLS flow and report what was sent over it",
        ],
        "deliverable": "A short text file with the two endpoints, the credentials, the file hash, and your tshark one-liner",
        "stretch": "Write a script that takes any pcap and prints every HTTP POST body it contains, one per line",
    },
    "pitfalls": [
        "Typing BPF syntax into the display filter bar, or Wireshark syntax into tcpdump",
        "Capturing with a small snaplen, so payloads and credentials are truncated away",
        "Using ip.addr != x to exclude a host; it matches almost everything instead",
        "Trusting Export Objects output without checking for lost or retransmitted segments",
    ],
    "resources": [
        ("TryHackMe: Wireshark Basics", "tryhackme.com + search: Wireshark Basics"),
        ("Wireshark Display Filter Reference", "wireshark.org/docs/dfref/"),
        ("Wireshark User Guide", "wireshark.org/docs/wsug_html_chunked/"),
        ("man tcpdump / pcap-filter(7)", "run: man 7 pcap-filter"),
        ("HTB Academy: Intro to Network Traffic", "academy.hackthebox.com + search: network traffic"),
    ],
    "checks": [
        ("Why can a capture filter lose evidence when a display filter cannot?", "Capture filters drop packets before writing; display filters only hide them."),
        ("You see SYN and SYN-ACK but no ACK. What happened?", "The handshake never completed, so no session data was exchanged."),
        ("What does an SSLKEYLOGFILE give you that a server private key may not?", "Session secrets for forward-secret ECDHE suites, which the RSA key cannot decrypt."),
    ],
}
