LESSON = {
    "slug": "linux-cli",
    "topic": "Linux CLI",
    "tagline": "Every box you attack or defend answers to a shell first. This is the floor every later night stands on.",
    "objectives": [
        "Navigate the filesystem and read any permission string without guessing",
        "Chain commands with pipes and redirection to cut big output down to one answer",
        "Quote and escape arguments so a long one-liner does what you actually meant",
        "Audit users, SUID binaries and running processes from the shell alone",
    ],
    "key_terms": [
        ("Absolute path", "A location starting at / that means the same from any directory"),
        ("File descriptor", "Number for an open stream: 0 stdin, 1 stdout, 2 stderr"),
        ("SUID bit", "Runs a binary as its owner, not as you; classic privesc path"),
        ("Sticky bit", "On a dir, only the file owner may delete; see /tmp mode 1777"),
        ("Word splitting", "The shell cuts unquoted text at spaces before the command sees it"),
        ("Glob", "A * or ? the shell expands to filenames before the command runs"),
    ],
    "concepts": [
        {
            "title": "Filesystem Layout and Navigation",
            "bullets": [
                "One tree rooted at /. No drive letters. Everything, including devices, is a file path",
                "/etc config, /var logs and web data, /home users, /opt addons, /proc live kernel state",
                "pwd says where you are, cd moves, ls -la shows hidden files and permissions",
                "Absolute paths start with /; relative paths start from where you stand. Use . and ..",
                "man COMMAND and COMMAND --help are already on the box. Read them before guessing a flag",
            ],
            "code": [
                "pwd; cd /var/log; ls -la | head",
                "ls -la /home /opt /srv /var/backups",
                "cat /etc/os-release; cat /etc/passwd",
                "file /bin/ls; ls -la /proc/self/fd",
                "du -sh /var/log/* 2>/dev/null | sort -h | tail",
            ],
            "depth": "/proc/PID/environ and /proc/PID/cmdline leak secrets passed as args or env; readable for any process you own.",
            "callout": "On a target, /var/backups, /opt and /srv are underenumerated. Look there before /home.",
            "video": {
                "id": "A3G-3hp88mo",
                "title": "A Tour of / From the Terminal",
                "channel": "NetworkChuck",
                "start": "12:45",
                "end": "16:51",
                "watch_for": [
                    "/var: log files and web application files",
                    "The root user has no /home; his home is /root",
                    "Network settings live in a file under /etc/network",
                ],
                "ask": "He toured / with ls. Which of these directories would you read first on a box you just landed on?",
            },
        },
        {
            "title": "Permissions, SUID and Sticky",
            "bullets": [
                "Ten characters: type, then owner, group, other triads of r w x",
                "Numeric mode: r=4 w=2 x=1, so 755 is rwxr-xr-x and 600 is rw-------",
                "On a directory x means you may enter it and r means you may list it",
                "s in the owner slot is SUID: the program runs with the file owner's identity",
                "t on a directory is the sticky bit; /tmp is 1777 so users cannot delete each other's files",
            ],
            "code": [
                "ls -lad /usr/bin/passwd /tmp",
                "stat -c '%A %a %U:%G %n' /etc/shadow",
                "find / -perm -4000 -type f 2>/dev/null",
                "find / -type d -perm -0002 2>/dev/null",
                "chmod 600 id_rsa; chmod +x script.sh",
            ],
            "depth": "SUID is ignored on mounts with nosuid, and Linux drops it on write. Check capabilities too: getcap -r / 2>/dev/null.",
            "callout": "ssh refuses a private key that is group or world readable. chmod 600 the key first.",
        },
        {
            "title": "Pipes, Redirection and Filters",
            "bullets": [
                "A pipe sends the stdout of one command into the stdin of the next",
                "> overwrites a file, >> appends, < feeds a file in as input",
                "2> captures errors alone; 2>/dev/null hides the noise; &> captures both streams",
                "tee writes to a file and keeps the stream flowing, so the next stage still sees it",
                "Build a long chain one stage at a time so you can see what each stage produced",
            ],
            "code": [
                "grep bash /etc/passwd | wc -l",
                "cut -d: -f7 /etc/passwd | sort | uniq -c | sort -rn",
                "find / -name '*.conf' 2>/dev/null > confs.txt",
                "cut -d: -f1,3 /etc/passwd | column -t -s:",
                "ps aux | tee ps.txt | grep -c root",
            ],
            "depth": "Only the last stage sets $?. set -o pipefail fails the chain on any stage; bash has ${PIPESTATUS[@]}, zsh has $pipestatus.",
            "callout": "grep -r pass . dumps binaries too. Add -I to skip binary files and -n for line numbers.",
            "video": {
                "id": "bKzonnwoR2I",
                "title": "Kernighan on the Unix Pipeline",
                "channel": "Computerphile",
                "start": "0:00",
                "end": "3:24",
                "watch_for": [
                    "A vertical bar starts both programs and feeds one into the other",
                    "McIlroy 1964: screw programs together like garden hose",
                    "Why a pipeline never stores the whole intermediate output",
                ],
                "ask": "Our log pipeline has five stages. Which one would you have to write yourself without pipes?",
            },
        },
        {
            "title": "Quoting: Why One-Liners Break",
            "bullets": [
                "The shell rewrites your line before the command runs: it expands $ and * and splits on spaces",
                "Single quotes are literal. Double quotes still expand $var and $(command)",
                "An unquoted $var holding a space becomes two arguments, which is how scripts break",
                "A glob is expanded by the shell, not the program: ls *.txt hands ls the real filenames",
                "If the program needs the * itself, quote it: find . -name '*.conf', never -name *.conf",
            ],
            "code": [
                "echo $HOME; echo '$HOME'; echo \"$HOME\"",
                "f='two words.txt'; touch \"$f\"; ls -l \"$f\"",
                "grep 'root.*bash' /etc/passwd",
                "find /etc -name '*.conf' 2>/dev/null | head",
                "echo \"today is $(date +%F)\"",
            ],
            "depth": "Order is fixed: variables expand, then the result splits on IFS, then globs match. That order is why \"$@\" is safe and $* is not.",
            "callout": "Stuck on a one-liner? set -x prints each command after expansion, so you see what the program really got.",
        },
        {
            "title": "grep, find, awk and sed",
            "bullets": [
                "grep finds lines matching a pattern; -r recurse, -i ignore case, -n line number, -v invert",
                "find walks the tree by name, type, size, time or permission and can act on each hit",
                "awk splits each line into fields and prints or tests them; $1 is field one",
                "sed edits a stream: s/old/new/g substitutes, -i writes the change back to the file",
                "Chain them: find picks the files, grep picks the lines, awk picks the field you want",
            ],
            "code": [
                "grep -rIn 'password' /var/www 2>/dev/null",
                "find /home -name '*.txt' -mmin -60",
                "find / -name '*.bak' -exec ls -l {} \\; 2>/dev/null",
                "awk -F: '$3>=1000 {print $1, $6}' /etc/passwd",
                "sed -n '10,20p' ~/drill.log",
            ],
            "depth": "grep -P gives PCRE, so grep -Poh '[A-Za-z0-9+/]{20,}={0,2}' rips candidate base64 blobs straight out of a dump.",
            "callout": "grep -o prints only the match, not the line. It turns a wall of log text into a clean column.",
        },
        {
            "title": "Processes, Users and Job Control",
            "bullets": [
                "ps aux lists every process with its owner, so you can see what runs as root",
                "id and whoami tell you who you are; sudo -l lists what you may run as someone else",
                "/etc/passwd names accounts and shells; /etc/shadow holds hashes and is root only",
                "Ctrl-Z suspends a job, bg resumes it in the background, fg brings it back, jobs lists them",
                "kill PID sends TERM and lets a process clean up; kill -9 is the last resort",
            ],
            "code": [
                "id; whoami; sudo -l",
                "ps auxf | head -40",
                "ps -eo pid,user,etime,cmd --sort=-etime | head",
                "crontab -l; cat /etc/crontab",
                "sleep 60 & jobs; kill %1",
            ],
            "depth": "No tty: python3 -c 'import pty;pty.spawn(\"/bin/bash\")', Ctrl-Z, stty raw -echo, fg, then stty rows 50 cols 200; TERM=xterm.",
            "callout": "A process running as root from a world writable script or path is a privesc, not a curiosity.",
        },
    ],
    "diagrams": [
        {
            "title": "What the Shell Does to Your Line",
            "kind": "flow",
            "eyebrow": "Four stages between pressing Enter and the program starting",
            "nodes": [
                "you type the line",
                "$var and $(cmd) expand",
                "split on spaces and tabs",
                "* and ? become filenames",
                "program starts with argv",
            ],
            "edges": [
                "raw text",
                "values inserted",
                "word boundaries",
                "final argument list",
            ],
            "caption": "Quoting switches these stages off, which is why '*' reaches the program but a bare * does not.",
            "notes": [
                "Single quotes stop all of it. Double quotes stop splitting and globbing but still expand $var.",
                "A filename with a space becomes two arguments at stage three unless the variable is quoted.",
                "set -x prints the line after expansion, so you can see which stage broke your command.",
            ],
        },
        {
            "title": "A Pipeline, Stage by Stage",
            "kind": "flow",
            "eyebrow": "Turning a log with 200000 lines into one answer",
            "nodes": [
                "grep: keep the lines that matter",
                "awk: keep one field",
                "sort: group equal values",
                "uniq -c: count each group",
                "sort -rn | head: the answer",
            ],
            "edges": [
                "fewer lines",
                "one column",
                "grouped",
                "counted",
            ],
            "caption": "Every stage only reads stdin and writes stdout, so you can stop after any stage and look.",
            "notes": [
                "Build it left to right, running after each addition, instead of typing all five and debugging.",
                "uniq only collapses adjacent duplicates, so the sort before it is mandatory, not decoration.",
            ],
        },
    ],
    "demo": {
        "title": "Zero to a Box Inventory in Ten Minutes",
        "setup": "Kali terminal only. Every file used is already on the image; nothing is staged and nothing is downloaded.",
        "steps": [
            "Confirm identity and location with id, pwd and ls -la, then read one permission string aloud",
            "List only real login accounts and their home directories with awk on /etc/passwd",
            "Hunt SUID binaries with find and explain why 2>/dev/null belongs on the end",
            "In /etc, break find with an unquoted *.conf, then fix it with single quotes",
            "Turn on set -x, run the quoted version, and read the arguments find actually received",
            "Build the log pipeline one stage at a time: grep, then awk, then sort, uniq -c, sort -rn",
            "Background a long job with &, list it with jobs, then kill it by job number, not by PID",
        ],
        "code": [
            "id; pwd; ls -la",
            "awk -F: '$3>=1000 {print $1, $6}' /etc/passwd",
            "find / -perm -4000 -type f 2>/dev/null",
            "cd /etc; find . -name *.conf | head   # breaks",
            "set -x; find . -name '*.conf' | head",
            "awk '{print $3}' /var/log/dpkg.log \\",
            "  | sort | uniq -c | sort -rn | head -5",
            "sleep 300 & jobs; kill %1",
        ],
    },
    "cheatsheet": [
        ("ls -la", "Long listing with hidden files and permissions"),
        ("cd -", "Jump straight back to the previous directory"),
        ("find / -perm -4000 2>/dev/null", "Find every SUID binary on the box"),
        ("grep -rIn 'pat' dir", "Recursive text search, skip binaries, show lines"),
        ("awk -F: '{print $1}' file", "Print field one using : as the separator"),
        ("sed -i 's/a/b/g' file", "Replace in place, every occurrence"),
        ("sort f | uniq -c | sort -rn", "Count duplicate lines, most common first"),
        ("ps auxf", "All processes as a parent child tree"),
        ("sudo -l", "List commands you may run via sudo"),
        ("set -x ; cmd ; set +x", "Echo each command after the shell expands it"),
    ],
    # NO section_target on this night, deliberately. The PE scenario for 16 SEP is "built in
    # commands only: no scanners, and no network tools, which arrive on 21 SEP", so a box a
    # cadet can only reach with nmap and nc contradicts the lesson it is meant to support.
    # These run on the cadet's own workspace, with the commands this night teaches.
    #
    # Every answer is a fact the RUNNER or POSIX fixes, never a count of what is in the Kali
    # image: $HOME and the login shell are written into the container by the runner, and the
    # rest are properties of files the cadet makes. Counting packages or SUID binaries would
    # have been easier and would have rotted the next time that image was rebuilt - which
    # happened on 15 SEP and invalidated five numbers in this exercise's own grading key.
    "section_drills": {
        "black": [
            {
                "text": "Write 200 lines each holding only the letter a into ~/s.txt. What size in bytes does stat report?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run sleep 300 & then jobs -l. What one word does it print as that job's state?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Explain why find -print0 with xargs -0 survives a filename that find | xargs cannot",
                "verify": "manual",
            },
        ],
        "gold": [
            {
                "text": "Set umask 022, then touch a new file. What octal mode does stat -c %a report for it?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Copy /bin/true to ~/t and chmod 4755 it. Which letter has replaced x in the owner field?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run false | true, then echo the PIPESTATUS array. Give the two numbers in order.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "grey": [
            {
                "text": "Put x y x z x on five lines into ~/d.txt, then sort it and uniq -c. What is the highest count?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run ls -ld /tmp. Give the last character of the permission string it prints.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Echo $HOME bare, then quoted with ' and then with \". Which quoting printed it literally?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "red": [
            {
                "text": "Run echo $HOME in your workspace. Hand in the path it prints.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Find your own line in /etc/passwd. What login shell does it give your account?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read /etc/os-release. What is the value of its ID field?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Recon a Box From the Shell Out",
        "scenario": "You have a low privilege shell on a Linux host. Built in commands only: no scanners, and no network tools, which arrive on 21 SEP. Build a picture of who lives on this box and what runs as root.",
        "tasks": [
            "Report your user, groups, working directory and the OS version from /etc/os-release",
            "List every human account with awk on /etc/passwd and note which have a real login shell",
            "Find every SUID binary and every world writable directory outside /tmp, and record their owners",
            "Build one pipeline that prints the five most repeated values in /var/log/dpkg.log with counts",
            "Find the three largest files you can read under /var and say in one line what each one is for",
            "Write one script that runs all of the above, survives filenames with spaces, and prints a report",
        ],
        "deliverable": "Scrollback or a report file showing every command you ran and one sentence on what each finding means",
        "stretch": "Add a diff mode so a second run flags any new user, SUID binary or cron job since the first run",
    },
    "pitfalls": [
        "Using relative paths after a cd, then wondering why the script broke; anchor on absolute paths",
        "Forgetting 2>/dev/null on find, then losing real hits in a wall of permission denied errors",
        "Leaving a pattern unquoted so the shell expands it first and the command never sees the * at all",
        "Running chmod 777 to fix a permission error, which breaks ssh keys and flags you to the blue team",
    ],
    "resources": [
        ("TryHackMe: Linux Fundamentals", "tryhackme.com/module/linux-fundamentals"),
        ("OverTheWire: Bandit", "overthewire.org/wargames/bandit/"),
        ("HTB Academy: Linux Fundamentals", "academy.hackthebox.com + search: Linux Fundamentals"),
        ("GTFOBins", "gtfobins.github.io"),
        ("man pages: bash, find, grep", "man 1 bash / man 1 find / man 1 grep"),
    ],
    "checks": [
        ("A file is mode 4755 owned by root. What does the leading 4 change at runtime?",
         "SUID: it runs with root's privileges no matter which user launched it"),
        ("Why does find . -name *.conf work in one directory and fail in the next?",
         "The shell expands the glob first, so find gets many filenames instead of one pattern"),
        ("Why does 2>/dev/null appear on the end of most find commands run as a normal user?",
         "It discards stderr so permission denied noise does not bury the real matches"),
    ],
}
