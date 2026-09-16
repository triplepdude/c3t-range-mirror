LESSON = {
    "slug": "python-scripting",
    "topic": "Python Scripting",
    "tagline": "The team that can write a 20 line script mid-round beats the team still clicking through a GUI.",
    "objectives": [
        "Send and inspect HTTP traffic with requests, keeping state in a Session",
        "Handle str versus bytes correctly when talking to sockets and files",
        "Build a reusable tool with argparse, file input and a loop over candidates",
        "Drive other tools with subprocess and orient yourself in pwntools",
    ],
    "key_terms": [
        ("Session", "requests object that persists cookies and headers across calls"),
        ("bytes", "Raw byte string, b'...'; what sockets and files actually move"),
        ("argparse", "Stdlib parser turning command line flags into script options"),
        ("Socket", "Low level endpoint for raw TCP or UDP when HTTP is not enough"),
        ("subprocess", "Stdlib module to run external commands and capture output"),
        ("pwntools", "CTF library for remote IO, packing and exploit scaffolding"),
    ],
    "concepts": [
        {
            "title": "requests and Sessions",
            "bullets": [
                "requests.get and requests.post return a response with status_code, headers, text and json()",
                "A Session keeps cookies and default headers, so a login carries into later calls",
                "params= builds the query string, data= sends a form, json= sends a JSON body",
                "allow_redirects=False lets you see the 302 itself instead of the page it points at",
            ],
            "code": [
                "import requests",
                "s = requests.Session()",
                "s.headers.update({'User-Agent': 'c3t'})",
                "r = s.post(url+'/login',",
                "           data={'u':'admin','p':'admin'})",
                "print(r.status_code, len(r.text))",
                "print(s.cookies.get_dict())",
            ],
            "depth": "Session reuses one TCP connection via urllib3 pooling, so fuzzing with a Session is far faster than looping requests.get.",
            "callout": "verify=False on an internal HTTPS target silences cert errors; add urllib3.disable_warnings() to stop the spam.",
        },
        {
            "title": "str vs bytes, the Number One Bug",
            "bullets": [
                "str is text; bytes is raw data. Sockets, files opened 'rb' and subprocess output are bytes",
                "Convert with s.encode() for str to bytes and b.decode() for bytes to str",
                "You cannot concatenate str and bytes; that TypeError is the most common script crash",
                "b'A'*100 builds a payload; 'A'*100 builds a string a socket will refuse to send",
            ],
            "code": [
                "data = 'GET / HTTP/1.0\\r\\n\\r\\n'.encode()",
                "sock.send(data)",
                "resp = sock.recv(4096).decode(errors='replace')",
                "payload = b'A'*64 + b'\\xef\\xbe\\xad\\xde'",
            ],
            "depth": "decode(errors='replace') keeps a banner grab alive on invalid UTF-8 instead of throwing, which matters on binary protocols.",
            "callout": "f-strings do not work on bytes. Build the str first, then call encode once at the send.",
        },
        {
            "title": "Raw Sockets",
            "bullets": [
                "When the service is not HTTP, open a socket yourself and speak its protocol",
                "socket.socket(AF_INET, SOCK_STREAM) is TCP; SOCK_DGRAM is UDP",
                "connect, send bytes, recv bytes, close. Always set a timeout or your script hangs forever",
                "This is how you banner grab, port scan, or talk to a custom CTF service",
            ],
            "code": [
                "import socket",
                "s = socket.socket()",
                "s.settimeout(3)",
                "s.connect(('10.10.10.5', 22))",
                "print(s.recv(1024).decode(errors='replace'))",
                "s.close()",
            ],
            "depth": "recv returns whatever arrived, not the whole message. Loop until b'' or your delimiter, or you will parse half a banner.",
            "callout": "No settimeout means a filtered port blocks your loop indefinitely. Set 2 or 3 seconds on every socket.",
        },
        {
            "title": "argparse, Files and Loops",
            "bullets": [
                "argparse turns your script into a real tool with flags, defaults and generated help",
                "Read a wordlist with a for loop over the open file; strip() each line before using it",
                "Loop over candidates, test each, and print only the hits so output stays readable",
                "Wrap the body in try/except so one bad candidate does not kill the whole run",
            ],
            "code": [
                "import argparse",
                "p = argparse.ArgumentParser()",
                "p.add_argument('-u', '--url', required=True)",
                "p.add_argument('-w', '--wordlist', required=True)",
                "a = p.parse_args()",
                "for line in open(a.wordlist):",
                "    word = line.strip()",
            ],
            "depth": "Use concurrent.futures.ThreadPoolExecutor to run 20 requests in parallel; it turns a ten minute fuzz into under a minute.",
            "callout": "Filter by response length as well as status code. Soft 404 pages return 200 and hide every real hit.",
        },
        {
            "title": "subprocess: Driving Other Tools",
            "bullets": [
                "subprocess.run executes a command and can capture its stdout and stderr",
                "Pass a list of arguments, not one string, so you never depend on a shell to split them",
                "capture_output=True plus text=True gives you a str you can parse right away",
                "Use it to glue nmap, ffuf or hashcat into a workflow that feeds results onward",
            ],
            "code": [
                "import subprocess",
                "r = subprocess.run(['nmap','-p-','10.10.10.5'],",
                "                   capture_output=True, text=True)",
                "print(r.returncode)",
                "for ln in r.stdout.splitlines():",
                "    if '/tcp' in ln: print(ln)",
            ],
            "depth": "shell=True with any attacker controlled string is a command injection in your own tool; keep the list form and pass a timeout.",
            "callout": "Long scans need timeout=; without it subprocess.run blocks your script until the tool decides to exit.",
        },
        {
            "title": "pwntools Orientation",
            "bullets": [
                "pwntools wraps the boring parts of remote IO and binary exploitation into short calls",
                "remote(host, port) connects; sendline, recvline and recvuntil handle framing for you",
                "p32 and p64 pack integers little endian; u32 and u64 unpack them back",
                "context.log_level and interactive() give you a shell once an exploit lands",
            ],
            "code": [
                "from pwn import *",
                "io = remote('10.10.10.5', 1337)",
                "print(io.recvuntil(b'> '))",
                "io.sendline(b'A'*64 + p64(0xdeadbeef))",
                "io.interactive()",
            ],
            "depth": "cyclic(200) then cyclic_find(leaked) gives the exact offset to a saved return address in one step, no manual counting.",
            "callout": "pip install pwntools inside a venv on Kali; recent Kali blocks system-wide pip with an externally managed error.",
        },
    ],
    "diagrams": [
        {
            "title": "How Your Script Reaches a Target",
            "kind": "flow",
            "eyebrow": "Where str stops and bytes start",
            "nodes": [
                "your script",
                "requests or socket",
                "OS TCP stack",
                "target service",
                "response object",
            ],
            "edges": [
                "str objects",
                "bytes",
                "packets",
                "raw reply",
            ],
            "caption": "requests hides the bytes boundary for you; a raw socket hands it back, and that is the bug.",
            "notes": [
                "sock.send needs bytes, so encode(); sock.recv returns bytes, so decode() before comparing.",
                "A Session keeps cookies and TLS connections alive across calls, which is faster and stateful.",
                "Everything above the OS is yours to forge: headers, order, timing, malformed input.",
            ],
        },
    ],
    "demo": {
        "title": "From One-Liner to Real Tool",
        "setup": "Kali with python3 and requests against a local web app at http://target.local plus one wordlist",
        "steps": [
            "Start in the python3 REPL: import requests, GET the root, print status_code and headers",
            "Switch to a Session, log in with post, and show the cookie jar filling up",
            "Move the working code into fuzz.py and add argparse flags for url and wordlist",
            "Loop the wordlist, request each path, and print status and content length for non-404s",
            "Add try/except and a timeout so a dead host does not hang the run",
            "Show the same idea against a non-HTTP port using a raw socket banner grab",
        ],
        "code": [
            "python3 -c \"import requests;\\",
            "print(requests.get('http://target.local').status_code)\"",
            "python3 fuzz.py -u http://target.local \\",
            "  -w /usr/share/wordlists/dirb/common.txt",
            "python3 -c \"import socket;s=socket.socket();\\",
            "s.settimeout(3);s.connect(('10.10.10.5',22));\\",
            "print(s.recv(256))\"",
        ],
    },
    "cheatsheet": [
        ("python3 -m venv v; . v/bin/act", "Make and enter a venv for pip installs"),
        ("pip install requests pwntools", "Install the two libraries used all season"),
        ("r = requests.get(u, timeout=5)", "Fetch a URL with a timeout that always applies"),
        ("s = requests.Session()", "Persist cookies and headers across requests"),
        ("r.status_code, len(r.text)", "The two values you filter fuzz results on"),
        ("'a'.encode(); b'a'.decode()", "Convert between str and bytes"),
        ("sock.settimeout(3)", "Stop a socket from hanging on a filtered port"),
        ("subprocess.run(lst, text=True)", "Run a tool and get its output as a string"),
        ("p64(addr); cyclic(200)", "pwntools packing and offset pattern"),
        ("python3 -m http.server 8000", "Serve the current directory for file transfer"),
    ],
    # The box a section gets when nobody filed a plan, and the drills that run on it.
    # Written as questions about crypto-box, not about the cadet's own workspace: the box
    # is a pinned image, so the answers below stay true, while anything counted in a Kali
    # workspace changes the next time that rolling image is rebuilt. Every answer here was
    # measured on the box - the note on 80, the timed gauntlet on 7731, and the vault
    # reader it pays out - and the ones that are not questions are flags the platform
    # plants and checks itself.
    "section_target": "crypto-box",
    "section_drills": {
        "black": [
            {
                "text": "Answer a stage with the token from the stage before it. How many of the next eight clear?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Send 5000 bytes and never terminate the line. What does the box do to your connection?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Turn the vault reader onto root's home directory and hand in the flag you find there",
                "verify": "flag",
                "where": "root-home",
            },
        ],
        "gold": [
            {
                "text": "Dribble a correct token a byte at a time across eight seconds. Is the clock per packet or per line?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Clear four stages, drop the socket, reconnect. Which stage number does the box hand you?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read the flag out of the service state directory /var/lib/keymaster, beside issued.log",
                "verify": "flag",
                "where": "keymaster-state",
            },
        ],
        "grey": [
            {
                "text": "Script an answer to the first stage only. What does the box print back when your token matches?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Hand sock.send a str instead of bytes. Name the exception Python raises at that call.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Clear all eight stages with your client, then hand in the flag the vault holds by name",
                "verify": "flag",
                "where": "vault",
            },
        ],
        "red": [
            {
                "text": "Point the demo socket banner grab at port 7731. Which version does the service claim for itself?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Print the bytes recv hands back. Which escape ends every line inside that repr?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Connect, answer nothing, keep reading. Which single word does the box print after every miss?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Build a Recon Tool You Keep",
        "scenario": "Write one python tool you will reuse this season. It takes a target and a wordlist and reports what is reachable and interesting, using only requests, socket, argparse and the standard library.",
        "tasks": [
            "Make the script take -t TARGET and -w WORDLIST with argparse and print useful help text",
            "Banner grab a list of common ports with sockets, with a timeout, and print what answered",
            "Request every path in the wordlist and print status code and content length for each hit",
            "Filter out soft 404s by comparing against the length of a known bogus path",
            "Handle errors so a dead host, a timeout or a bad line never crashes the run",
            "Add threading and a -o flag that writes clean JSON another script can consume",
        ],
        "deliverable": "The working script plus one live run against the class target showing real output",
        "stretch": "Add a subprocess mode that shells out to nmap and merges its open ports into your JSON",
    },
    "pitfalls": [
        "Mixing str and bytes on a socket; encode before send and decode after recv, every time",
        "Omitting timeout on requests and sockets, so one dead host freezes the whole loop",
        "Judging fuzz hits on status code alone and missing every soft 404 that returns 200",
        "Using shell=True with input you do not control, which injects commands into your own tool",
    ],
    "resources": [
        ("Requests documentation", "requests.readthedocs.io"),
        ("Python argparse tutorial", "docs.python.org/3/howto/argparse.html"),
        ("pwntools docs", "docs.pwntools.com"),
        ("TryHackMe: Python for Pentesters", "tryhackme.com + search: Python for Pentesters"),
        ("Python socket library docs", "docs.python.org/3/library/socket.html"),
    ],
    "checks": [
        ("Your script crashes with TypeError joining str and bytes before a send. What is the fix?",
         "Build the whole message as str then call .encode(), or keep everything as bytes literals"),
        ("Why use requests.Session instead of calling requests.get each time?",
         "It persists cookies and headers and reuses the TCP connection: auth holds and it is faster"),
        ("Your fuzzer reports every path as 200. What check are you missing?",
         "A soft 404 baseline: compare content length against a request for a path you know is bogus"),
    ],
}
