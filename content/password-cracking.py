LESSON = {
    "slug": "password-cracking",
    "topic": "Password Cracking",
    "tagline": "Hashes are not passwords. Turn a captured hash into a working credential faster than the clock.",
    "objectives": [
        "Distinguish hashing from encryption and explain why one is reversible and one is not",
        "Identify an unknown hash and pick the right hashcat mode or john format",
        "Run straight, rule, mask, and hybrid attacks and choose between them under time pressure",
        "Capture NTLM with Responder and crack archive or document hashes using the 2john tools",
    ],
    "key_terms": [
        ("Hash", "One-way fixed-length digest of input; you cannot reverse it, only guess"),
        ("Salt", "Random per-password value mixed in so identical passwords hash differently"),
        ("NTLM", "Windows password hash: MD4 of UTF-16LE password, unsalted, hashcat mode 1000"),
        ("NTDS.dit", "Active Directory database holding every domain account hash"),
        ("Mask attack", "Brute force over a defined character pattern, e.g. ?u?l?l?l?d?d"),
        ("Rule", "Transformation applied to each wordlist entry, e.g. append 2024, capitalize"),
    ],
    "concepts": [
        {
            "title": "Hashing vs Encryption vs Encoding",
            "bullets": [
                "Encoding (base64, hex) is reversible by anyone: it is formatting, never protection",
                "Encryption is reversible with a key: same input plus key gives back the plaintext",
                "Hashing is one-way: you guess a candidate, hash it, and compare to the target",
                "So cracking is guessing at scale, and speed comes from the GPU and the algorithm's cost",
            ],
            "code": [
                "echo -n 'password' | md5sum",
                "echo -n 'password' | sha256sum",
                "echo 'cGFzc3dvcmQ=' | base64 -d",
                "mkpasswd -m sha-512 password",
            ],
            "depth": "Cost is the whole game: MD5 does billions of guesses per second on a GPU; bcrypt cost 12 does thousands. That gap is the defense.",
            "callout": "If it decodes instantly with base64 -d, it was never a hash. Check encoding before you burn GPU time.",
            "video": [
                {
                    "id": "8ZtInClXe1Q",
                    "title": "Why Encrypting Passwords Still Fails",
                    "channel": "Computerphile",
                    "start": "2:42",
                    "end": "4:15",
                    "watch_for": [
                        "Encryption is two-way: a key locks it and unlocks it again",
                        "Once the key is available the passwords are readable again",
                        "Everyone with the same password gets the same stored value",
                    ],
                    "ask": "Why can an insider holding the key undo encryption but not a hash?",
                },
                {
                    "id": "8ZtInClXe1Q",
                    "title": "Why Plain Hashes Fall in Seconds",
                    "channel": "Computerphile",
                    "start": "5:23",
                    "end": "7:00",
                    "watch_for": [
                        "A hash is a one-way summary of the data you put in",
                        "A common md5 or sha1 hash typed into Google returns the password",
                        "Rainbow tables trade computation time for hard drive space",
                    ],
                    "ask": "Plain md5 falls in seconds here. What exactly does a salt cost the attacker?",
                },
            ],
        },
        {
            "title": "Identify the Hash Before You Attack",
            "bullets": [
                "Length and character set narrow it fast: 32 hex is MD4/MD5/NTLM, 64 hex is SHA-256",
                "Prefixes tell you outright: $1$ md5crypt, $6$ sha512crypt, $2y$ bcrypt, $y$ yescrypt",
                "hashid and hash-identifier suggest candidates; hashcat --example-hashes confirms format",
                "Getting the mode wrong means zero cracks even with the right password in your wordlist",
            ],
            "code": [
                "hashid -m '5f4dcc3b5aa765d61d8327deb882cf99'",
                "hashcat --example-hashes | grep -i -A2 ntlm",
                "hashcat --identify hashes.txt",
                "john --list=formats | tr ',' '\\n' | grep -i krb",
            ],
            "depth": "32 hex is ambiguous: context decides. Out of a SAM or secretsdump it is NTLM (mode 1000), not MD5, and a wrong mode cracks zero.",
            "callout": "Strip usernames and colons before feeding hashcat, or use --username so it parses pwdump format.",
        },
        {
            "title": "Where Hashes Live: shadow, SAM, NTDS",
            "bullets": [
                "Linux stores hashes in /etc/shadow, root-readable, in $id$salt$hash crypt format",
                "unshadow merges passwd and shadow into the single file john expects",
                "Windows local accounts live in the SAM hive; NTLM is unsalted so identical passwords match",
                "Domain hashes live in NTDS.dit on a DC and are dumped with secretsdump or ntdsutil",
            ],
            "code": [
                "unshadow /etc/passwd /etc/shadow > hashes.txt",
                "john --wordlist=/usr/share/wordlists/rockyou.txt \\",
                "  hashes.txt",
                "secretsdump.py DOM/user:pass@10.10.10.5",
                "hashcat -m 1000 ntlm.txt rockyou.txt",
            ],
            "depth": "Because NTLM is unsalted, counting duplicate hashes across NTDS gives you a free password-reuse map of the whole domain.",
            "callout": "You often do not need the plaintext. A cracked hash is nice; a passable hash is enough for lateral movement.",
        },
        {
            "title": "hashcat Attack Modes That Matter",
            "bullets": [
                "-a 0 straight: wordlist as-is, optionally with -r rules to mutate every candidate",
                "-a 3 mask: brute force a known shape, e.g. ?u?l?l?l?l?d?d?d for Summer2024",
                "-a 6/-a 7 hybrid: wordlist plus mask, or mask plus wordlist, for word-then-digits",
                "Order of operations: rockyou straight, then best64 rules, then targeted masks",
            ],
            "code": [
                "hashcat -m 1000 -a 0 h.txt rockyou.txt",
                "hashcat -m 1000 -a 0 h.txt rockyou.txt \\",
                "  -r /usr/share/hashcat/rules/best64.rule",
                "hashcat -m 1000 -a 3 h.txt '?u?l?l?l?l?d?d?d'",
                "hashcat -m 1000 -a 6 h.txt words.txt '?d?d?d?d'",
                "hashcat -m 1000 h.txt --show",
            ],
            "depth": "Rules expand keyspace on the GPU itself, so rockyou plus OneRuleToRuleThemAll beats a raw billion-line list on time and on hits.",
            "callout": "hashcat stores cracks in ~/.local/share/hashcat/hashcat.potfile. Use --show to reprint; delete it to re-test honestly.",
            "video": {
                "id": "EfqJCKWtGiU",
                "title": "Mask Attacks in hashcat",
                "channel": "13Cubed",
                "start": "10:48",
                "end": "14:02",
                "watch_for": [
                    "-a 3 needs a mask, not a wordlist",
                    "?d a digit, ?l lower, ?u upper, ?s special, ?a all sets",
                    "-i increments length; seven characters is the practical wall",
                ],
                "ask": "He recovers five characters in seconds but nine would take years. Why the cliff?",
            },
        },
        {
            "title": "Wordlists, Rules, and Targeting",
            "bullets": [
                "rockyou.txt is the default first pass: real leaked passwords, about 14 million lines",
                "On Kali it ships gzipped, so gunzip it once before you need it under time pressure",
                "Build target-specific lists with cewl from the org's website and add seasons and years",
                "Rules encode human habits: capitalize, append year, swap a for @, add trailing !",
            ],
            "code": [
                "sudo gunzip /usr/share/wordlists/rockyou.txt.gz",
                "cewl -d 2 -m 5 -w custom.txt http://target/",
                "hashcat --stdout words.txt -r rules/best64.rule",
                "ls /usr/share/hashcat/rules/",
            ],
            "depth": "hashcat --stdout prints what a rule set expands to, so you can pipe those candidates into a spray tool when the target is a login.",
            "callout": "In competition, a wordlist made from the target's own website often beats rockyou on the accounts that matter.",
            "video": {
                "id": "EfqJCKWtGiU",
                "title": "best64 Rules Against rockyou",
                "channel": "13Cubed",
                "start": "6:29",
                "end": "9:14",
                "watch_for": [
                    "-r best64.rule applies permutations to every wordlist line",
                    "Two more hashes fall that the plain rockyou run missed",
                    "grep shows the list had the word but not the capital or the 4",
                ],
                "ask": "Which human habits does best64 encode, and which rule would you add here?",
            },
        },
        {
            "title": "Capturing Hashes and 2john Tools",
            "bullets": [
                "You cannot crack what you did not capture: Responder poisons LLMNR/NBT-NS to collect NetNTLMv2",
                "NetNTLMv2 (hashcat 5600) is crackable offline but cannot be passed like an NTLM hash",
                "If it will not crack, relay it instead with ntlmrelayx to a host without SMB signing",
                "The 2john family converts files to crackable hashes: zip, rar, office, pdf, ssh keys",
            ],
            "code": [
                "sudo responder -I eth0 -wv",
                "hashcat -m 5600 netntlm.txt rockyou.txt",
                "zip2john secret.zip > zip.hash",
                "office2john report.docx > doc.hash",
                "ssh2john id_rsa > key.hash",
                "john --wordlist=rockyou.txt zip.hash",
            ],
            "depth": "NetNTLMv2 mixes in a per-session challenge, so two captures of the same password differ and neither can be replayed as a hash.",
            "callout": "Only run Responder on networks you are authorized to touch. It is loud, and it poisons real users' traffic.",
        },
    ],
    "diagrams": [
        {
            "title": "Hashing is one way; cracking guesses",
            "kind": "flow",
            "nodes": [
                "Password",
                "Hash function",
                "Stored hash",
                "Guess from list",
                "Match found",
            ],
            "edges": [
                "plaintext",
                "digest",
                "compare to",
                "same digest",
            ],
            "caption": "Nobody reverses a hash; you hash guesses the same way and look for an identical digest.",
            "notes": [
                "Salt makes each stored hash unique, so one precomputed table cannot cover every user.",
                "Slow hashes like bcrypt cut guesses per second; MD5 and NTLM fall by the billions.",
                "Rules mutate the wordlist, so one list becomes millions of realistic guesses.",
            ],
        },
    ],
    "demo": {
        "title": "From Captured Hash to Valid Login",
        "setup": "Kali with rockyou unzipped, a dumped SAM from a lab Windows host, and a password-protected zip.",
        "steps": [
            "Look at the raw dump and separate usernames from the NTLM hash field",
            "Confirm the type with hashcat --identify rather than guessing from the length",
            "Run a straight rockyou pass and note how many fall in the first thirty seconds",
            "Add best64 rules to the same list and compare the new crack count",
            "Mask-attack the survivors using the org's observed Season+Year pattern",
            "Convert the protected zip with zip2john and crack it with john",
            "Verify one cracked credential actually authenticates against the target service",
        ],
        "code": [
            "cut -d: -f4 sam.txt > ntlm.txt",
            "hashcat --identify ntlm.txt",
            "hashcat -m 1000 -a 0 ntlm.txt rockyou.txt",
            "hashcat -m 1000 ntlm.txt rockyou.txt -r best64.rule",
            "hashcat -m 1000 -a 3 ntlm.txt '?u?l?l?l?l?l?d?d?d?d'",
            "zip2john loot.zip > zip.hash",
            "john --wordlist=rockyou.txt zip.hash",
            "crackmapexec smb 10.10.10.5 -u bob -p 'Summer2024!'",
        ],
    },
    "cheatsheet": [
        ("hashid -m 'HASH'", "Guess hash type and print hashcat modes"),
        ("hashcat --identify hashes.txt", "Let hashcat suggest the mode for a file"),
        ("hashcat -m 0 h.txt rockyou.txt", "Straight MD5 wordlist attack"),
        ("hashcat -m 1000 h.txt rockyou.txt", "Crack NTLM from SAM or NTDS"),
        ("-r rules/best64.rule", "Apply the standard rule set to every word"),
        ("-a 3 '?u?l?l?l?d?d?d?d'", "Mask attack over a known password shape"),
        ("hashcat h.txt --show", "Reprint cracks already in the potfile"),
        ("unshadow passwd shadow > h.txt", "Merge Linux files into john input"),
        ("zip2john f.zip > f.hash", "Convert an archive into a crackable hash"),
        ("sudo responder -I eth0 -wv", "Poison LLMNR/NBT-NS to capture NetNTLMv2"),
    ],
    # The box a section gets when nobody filed a plan, and the drills that run on it.
    # Every answer below was measured on creds-box itself, never in the Kali workspace: the
    # box is a pinned image, so a hash, a config line or a daemon reply stays true, while a
    # workspace count changes the next time that rolling image is rebuilt. All four hashes
    # crack out of rockyou in seconds, so the whole chain fits inside the 1715-1750 block.
    # Nothing here asks for a directory count - a planted flag lands in the profile directory
    # and would change one. All twelve are graded by the platform.
    "section_target": "creds-box",
    "section_drills": {
        "black": [
            {
                "text": "Load the slower of the two crypt hashes in shadow.bak into john. What iteration count does it print?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read the box's live /etc/shadow through the daemon. How many accounts carry a crackable hash?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Walk GET out of the profile directory, pull the flag from root's home, and hand it in",
                "verify": "flag",
                "where": "root-home",
            },
        ],
        "gold": [
            {
                "text": "Point john at the whole shadow.bak. Its warning names a second hash type it did not load.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Force that second type against rockyou. What is svc_sync's password?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Authenticate to 8140 with a cracked account and read the flag out of the box's own backups",
                "verify": "flag",
                "where": "backups",
            },
        ],
        "grey": [
            {
                "text": "The jhicks line in shadow.bak starts with $1$. Which hashcat mode number matches that format?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Crack that jhicks hash with john against rockyou. What password comes out?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Log into 8140 as jhicks and fetch the flag the daemon serves from its profile directory",
                "verify": "flag",
                "where": "profiles",
            },
        ],
        "red": [
            {
                "text": "Read the box's robots.txt. Name the disallowed directory holding the nightly account export.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "That export lists svc_backup with a raw sha1. Crack it with hashcat -m 100 and rockyou.txt.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "AUTH to 8140 as svc_backup with that password, then GET baseline.conf. What shell does it set?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Crack the Loot Pile",
        "scenario": "Your section receives a loot folder from a simulated engagement: a Linux shadow file, an NTLM dump, an encrypted zip, a protected docx, and one NetNTLMv2 capture. You have 30 minutes of GPU time.",
        "tasks": [
            "Identify every hash type in the loot folder and record the hashcat mode for each",
            "Crack at least three Linux hashes from the shadow file using rockyou and john",
            "Crack the NTLM dump with a straight pass, then a rules pass, and report the delta",
            "Recover the zip and docx passwords using zip2john and office2john",
            "Build a cewl wordlist from the target's website and crack a hash rockyou missed",
            "Write the password policy that would have defeated your entire attack chain",
        ],
        "deliverable": "A table of hash, type, mode, attack used, time to crack, and plaintext for every hash you recovered.",
        "stretch": "Crack the NetNTLMv2 capture, then explain in three lines why that hash cannot be passed like an NTLM hash.",
    },
    "pitfalls": [
        "Attacking with the wrong -m value, getting zero cracks, and blaming the wordlist.",
        "Forgetting rockyou.txt ships gzipped on Kali and losing minutes to gunzip mid-event.",
        "Trusting --show output from a stale potfile and reporting cracks from last week's target.",
        "Brute forcing an unknown-length password when a rules pass would have hit in seconds.",
    ],
    "resources": [
        ("hashcat wiki and mode list", "hashcat.net/wiki"),
        ("TryHackMe: Crack the Hash", "tryhackme.com + search: Crack the Hash"),
        ("HTB Academy: Password Attacks", "academy.hackthebox.com + search: Password Attacks"),
        ("john the ripper docs", "openwall.com/john/doc"),
        ("SecLists wordlists", "github.com/danielmiessler/SecLists"),
    ],
    "checks": [
        ("Why does a salt defeat precomputed rainbow tables?", "Each password hashes uniquely, so one table cannot cover all users."),
        ("Which hashcat mode cracks NTLM from a SAM dump?", "Mode 1000. Mode 0 is raw MD5 and will not match."),
        ("Why can NetNTLMv2 not be passed like an NTLM hash?", "It is a per-session challenge response, not the stored credential."),
    ],
}
