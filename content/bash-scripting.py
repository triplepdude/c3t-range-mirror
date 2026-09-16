LESSON = {
    "slug": "bash-scripting",
    "topic": "Bash Scripting & One-Liners",
    "tagline": "Every competition has a task nobody has a tool for. Bash is how you build one in 30 seconds.",
    "objectives": [
        "Write and run a bash script with a shebang, arguments, and a correct exit code",
        "Quote variables correctly and explain what word splitting does to unquoted data",
        "Build loops, conditionals, and command substitution into working recon one-liners",
        "Chain grep, cut, sort, and xargs into a parallel pipeline over a target list",
    ],
    "key_terms": [
        ("Shebang", "First line #!/bin/bash telling the kernel which interpreter to use"),
        ("Word splitting", "Shell cutting an unquoted expansion into fields on spaces and tabs"),
        ("Command substitution", "$(cmd) replaces itself with that command's standard output"),
        ("Exit code", "0 to 255 status a command returns; 0 means success, nonzero is failure"),
        ("Test", "[ ] or [[ ]] evaluates a condition and sets an exit code for if/while"),
        ("xargs", "Turns lines of stdin into arguments for another command, optionally parallel"),
    ],
    "concepts": [
        {
            "title": "Shell vs Script: same language, two modes",
            "bullets": [
                "An interactive shell and a script run the exact same bash language",
                "A script is just your commands in a file, in order, so you can repeat them",
                "Line 1 is the shebang: #!/bin/bash. Then chmod +x to make it runnable",
                "Run it as ./scan.sh (needs +x) or bash scan.sh (works without +x)",
                "$1 $2 are arguments, $0 is the script name, $# is the argument count",
            ],
            "code": [
                "#!/bin/bash",
                "target=\"$1\"",
                "[ -z \"$target\" ] && { echo \"usage: $0 HOST\"; exit 1; }",
                "echo \"scanning $target\"",
            ],
            "depth": "sh is not bash. #!/bin/sh on Kali is dash: no [[ ]], no arrays, no $'...'. Scripts silently break when copied to a target.",
            "callout": "set -euo pipefail at the top makes the script stop on the first error instead of charging on with bad data.",
        },
        {
            "title": "Variables and the quoting rules",
            "bullets": [
                "Assign with name=value and NO spaces around the equals sign",
                "Read it back with $name or, safer, ${name}",
                "Double quotes expand variables; single quotes are literal, nothing expands",
                "Always wrap expansions in double quotes: \"$var\" not $var",
                "Unquoted $var with a space or * in it becomes multiple arguments, or a glob",
            ],
            "code": [
                "f='my file.txt'",
                "rm $f       # tries rm 'my' and rm 'file.txt'",
                "rm \"$f\"     # correct, one argument",
                "echo '$HOME' # literal $HOME",
                "echo \"$HOME\" # /home/kali",
            ],
            "depth": "\"$@\" preserves each argument intact; $* joins them into one string. Arrays need \"${arr[@]}\" for the same reason.",
            "callout": "shellcheck script.sh catches unquoted variables and 90 percent of the bugs before you run anything.",
        },
        {
            "title": "Tests, conditionals, and exit codes",
            "bullets": [
                "Every command returns an exit code; $? holds the last one",
                "0 means success. if runs the then-branch when the exit code is 0",
                "[ ] is the test command: -f file, -d dir, -z empty, -n nonempty, -eq numbers",
                "[[ ]] is a bash builtin: safer with empty vars, adds =~ regex and && ||",
                "cmd && ok runs ok only on success; cmd || fail runs fail only on failure",
            ],
            "code": [
                "if ping -c1 -W1 \"$ip\" >/dev/null 2>&1; then",
                "  echo \"$ip up\"",
                "fi",
                "[[ \"$host\" =~ ^10\\.10\\. ]] && echo in-scope",
                "grep -q root /etc/passwd; echo $?",
            ],
            "depth": "Test the command itself, not $?. And grep exits 1 on no-match, so under set -e a harmless empty grep kills your script.",
            "callout": "exit 0 on success, exit 1 on failure, from your own scripts too. Other tools will branch on it.",
        },
        {
            "title": "Loops and command substitution",
            "bullets": [
                "for x in a b c; do ...; done iterates over a list of words",
                "Brace expansion {1..254} generates a range without any external command",
                "while read -r line; do ...; done < file.txt walks a file one line at a time",
                "$(command) runs the command and substitutes its output into your line",
                "Backticks do the same but do not nest, so use $( ) everywhere",
            ],
            "code": [
                "for i in {1..254}; do",
                "  (ping -c1 -W1 10.10.10.$i | grep 'bytes from' &)",
                "done",
                "count=$(wc -l < hosts.txt)",
                "while read -r h; do host \"$h\"; done < hosts.txt",
            ],
            "depth": "for f in $(ls) breaks on spaces and is the classic bug. Use for f in *; do or find -print0 with read -d ''.",
            "callout": "read -r stops backslashes being eaten. There is almost never a reason to use read without -r.",
        },
        {
            "title": "Functions, xargs, and parallelism",
            "bullets": [
                "A function is a named block: name() { ...; } then call it as name arg",
                "Inside, $1 is the function's first argument, not the script's",
                "local var=... keeps a variable inside the function instead of global",
                "xargs turns each line of stdin into an argument for another command",
                "xargs -P 20 -I{} runs 20 copies at once: the cheapest parallelism you have",
            ],
            "code": [
                "check() { local u=\"$1\"; curl -s -o /dev/null \\",
                "  -w \"%{http_code} $u\\n\" \"$u\"; }",
                "cat urls.txt | xargs -P 20 -I{} \\",
                "  curl -s -o /dev/null -w \"%{http_code} {}\\n\" {}",
                "find . -name '*.log' -print0 | xargs -0 grep -l pass",
            ],
            "depth": "xargs -0 with find -print0 is the only whitespace-safe pairing. -P with -I{} keeps ordering nondeterministic, so sort after.",
            "callout": "Functions return exit codes, not values. Echo the value and capture it with v=$(myfunc).",
        },
        {
            "title": "The classic recon and CTF one-liners",
            "bullets": [
                "Most competition bash is: generate a list, filter it, feed it to a tool",
                "cut -d: -f1 splits on a delimiter; awk '{print $2}' splits on whitespace",
                "sort -u dedupes; tr replaces or deletes characters; grep -oP extracts matches",
                "/dev/tcp/host/port is a bash builtin socket, so you can port scan with no tools",
                "Save every output to a file. You will need it three hours later",
            ],
            "code": [
                "for p in {1..1024}; do",
                "  (echo >/dev/tcp/10.10.10.5/$p) 2>/dev/null \\",
                "   && echo \"$p open\"",
                "done",
                "grep -oP '(?<=href=\")[^\"]+' page.html | sort -u",
                "awk -F: '$3>=1000{print $1}' /etc/passwd",
            ],
            "depth": "/dev/tcp works only in bash, not dash or busybox sh, and it is a shell feature so it survives a stripped box with no nc.",
            "callout": "Bash one-liners are for glue and speed. If you are writing 40 lines of parsing, switch to python3.",
        },
    ],
    "diagrams": [
        {
            "title": "Where a Pipeline's Bytes Really Go",
            "kind": "flow",
            "eyebrow": "Three streams, one of them skips the pipe",
            "nodes": [
                "command",
                "stdout, fd 1",
                "the pipe",
                "filter command",
                "terminal or file",
            ],
            "edges": [
                "text lines",
                "fd 1 bytes",
                "stdin, fd 0",
                "filtered text",
            ],
            "caption": "A pipe carries fd 1 only; stderr on fd 2 goes straight to your screen and never gets filtered.",
            "notes": [
                "That is why grep misses errors: send them in with 2>&1 first, or drop them with 2>/dev/null.",
                "All stages run at once, so a slow filter throttles the pipeline instead of waiting for it.",
                "Exit status of the pipeline is the last command's unless you set pipefail.",
            ],
        },
    ],
    "demo": {
        "title": "Build a live-host and port sweeper live",
        "setup": "Kali terminal against 10.10.10.0/24 lab range, building sweep.sh one line at a time on screen",
        "steps": [
            "Start with a bare loop echoing each IP to prove the brace expansion works",
            "Add ping -c1 -W1 and discard output, keeping only the exit code",
            "Wrap it in if and background each ping with & so 254 hosts take seconds",
            "Add wait so the script does not exit before the children finish",
            "Feed the resulting live.txt into a /dev/tcp port loop with a function",
            "Add argument handling and set -euo pipefail, then run shellcheck on it",
            "Re-run with tee so every result lands in a timestamped file",
        ],
        "code": [
            "#!/bin/bash",
            "set -uo pipefail",
            "net=\"${1:-10.10.10}\"",
            "for i in {1..254}; do",
            "  (ping -c1 -W1 \"$net.$i\" >/dev/null 2>&1 \\",
            "    && echo \"$net.$i\") &",
            "done; wait",
        ],
    },
    "cheatsheet": [
        ("#!/bin/bash", "Shebang line, always first line of a script"),
        ("set -euo pipefail", "Exit on error, unset var, or failed pipe stage"),
        ("\"$var\" and \"$@\"", "Quoted expansion: the default, prevents splitting"),
        ("$(cmd)", "Command substitution, nestable, replaces backticks"),
        ("for i in {1..254}", "Numeric range loop with no external command"),
        ("while read -r l; do", "Iterate a file safely, line by line"),
        ("[[ \"$a\" =~ regex ]]", "Bash regex test, sets exit code 0 on match"),
        ("xargs -P 20 -I{} cmd {}", "Run 20 parallel copies, one per input line"),
        ("cmd 2>&1 | tee out.txt", "Show output and save both streams to a file"),
        ("echo >/dev/tcp/host/port", "Bash builtin TCP connect, no nc needed"),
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
                "text": "Fire thirty connections at once with xargs -P. How many does the box serve before it says busy?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Decode a chain in the wrong order. Which set -o option makes the pipeline notice base64 -d failed?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Point the vault reader at root's home, one directory the join was never meant to reach",
                "verify": "flag",
                "where": "root-home",
            },
        ],
        "gold": [
            {
                "text": "Run your finished client under dash instead of bash. Which feature does dash refuse outright?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Sit on one connection and answer nothing at all. After how many seconds does the box hang up?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read the flag out of the drill directory at /opt/drill/flags and hand it in",
                "verify": "flag",
                "where": "drill-dir",
            },
        ],
        "grey": [
            {
                "text": "Parse a stage line in bash. Which single character separates the words inside chain=?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Clear a full run and watch the chains. From stage 3 on, how many words does each one name?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Win the gauntlet from a bash script and hand in the flag the vault holds by name",
                "verify": "flag",
                "where": "vault",
            },
        ],
        "red": [
            {
                "text": "Which coreutils tool, in one pipe stage, undoes the rot13 word on a stage payload?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Which two xxd flags turn the hex word on a stage payload back into text?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Open the box on fd 3 with bash alone. Which redirection operator makes that fd read-write?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: sweep.sh, one script, four levels",
        "scenario": "You have a target range and 30 minutes. Build one script that discovers live hosts, finds their open ports, and writes clean output another cadet could feed straight into nmap without editing it.",
        "tasks": [
            "Create sweep.sh with a shebang, make it executable, and have it print its own usage line",
            "Accept the network prefix as $1 and default to 10.10.10 when no argument is given",
            "Loop 1 to 254, ping each host once with a 1 second timeout, and write live hosts to live.txt",
            "Background the pings and add wait so the whole sweep finishes in under 15 seconds",
            "For every live host, use /dev/tcp to test the top 20 ports and log host:port lines",
            "Add set -euo pipefail, pass shellcheck with zero warnings, and handle a host with a space in its name",
        ],
        "deliverable": "Show your SL the script running end to end plus live.txt and ports.txt, and read your shellcheck output",
        "stretch": "Add -p for a custom port list and -o for an output prefix using getopts instead of positional args",
    },
    "pitfalls": [
        "Spaces around = in an assignment. name = value runs a command called name",
        "Unquoted $var: one filename with a space becomes two broken arguments",
        "for f in $(ls) instead of for f in *, which breaks on any unusual filename",
        "set -e plus a grep that finds nothing exits your script in the middle of the run",
    ],
    "resources": [
        ("GNU Bash Reference Manual", "gnu.org/software/bash/manual/bash.html"),
        ("ShellCheck online linter", "shellcheck.net"),
        ("OverTheWire: Bandit", "overthewire.org/wargames/bandit/"),
        ("TryHackMe: Bash Scripting", "tryhackme.com + search: Bash Scripting"),
        ("Greg's Bash Pitfalls", "mywiki.wooledge.org/BashPitfalls"),
    ],
    "checks": [
        ("Why does rm $f fail on a file named my file.txt but rm \"$f\" work?", "Unquoted expansion is word split into two arguments; quoting keeps it one"),
        ("What exit code means success, and how do you read the last one?", "0 means success; read it with $? right after the command"),
        ("What does xargs -P 20 -I{} give you that a plain for loop does not?", "Twenty commands running in parallel instead of one at a time"),
    ],
}
