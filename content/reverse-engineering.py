LESSON = {
    "slug": "reverse-engineering",
    "topic": "Reverse Engineering",
    "tagline": "Take a binary you did not write and make it tell you the flag, the key, or the bug.",
    "objectives": [
        "Identify a file as ELF, PE, or a script and pick the right tool for it",
        "Pull fast wins from a binary using strings, ltrace, and strace",
        "Load a crackme into Ghidra, decompile main, and rename symbols into readable logic",
        "Read x86-64 assembly and drive gdb/pwndbg to patch or bypass a check at runtime",
    ],
    "key_terms": [
        ("Compiled binary", "Source translated to machine code ahead of time; no source shipped"),
        ("ELF", "Executable and Linkable Format: the Linux/BSD executable container"),
        ("PE", "Portable Executable: the Windows .exe/.dll container format"),
        ("Static analysis", "Reading the binary without running it: strings, disassembly, decompiler"),
        ("Dynamic analysis", "Watching the binary run: ltrace, strace, gdb breakpoints"),
        ("Calling convention", "Rules for where args, return values, and saved registers live"),
    ],
    "concepts": [
        {
            "title": "Compiled vs Interpreted: What Am I Holding?",
            "bullets": [
                "Interpreted code (Python, PHP, Bash) ships as source: just read it, no RE needed",
                "Compiled code (C, C++, Go, Rust) ships as machine code for one CPU and one OS",
                "Managed bytecode (Java .class, .NET .exe, Python .pyc) sits in between and decompiles cleanly",
                "Always run file and strings first; they tell you which of the three you have",
            ],
            "code": [
                "file ./crackme",
                "strings -n 8 ./crackme | less",
                "python3 -m pip install uncompyle6   # .pyc",
                "pyinstxtractor.py app.exe   # PyInstaller bundle",
            ],
            "depth": "Go binaries keep a pclntab table, so Ghidra's Golang analyzer recovers function names that 'stripped' suggests are gone.",
            "callout": "A 'compiled' CTF binary is often a PyInstaller bundle. Grep for MEIPASS before opening a disassembler.",
        },
        {
            "title": "ELF and PE: The Shape of an Executable",
            "bullets": [
                "A binary is not one blob: it is headers plus named sections the loader maps into memory",
                ".text holds code, .rodata holds string constants, .data and .bss hold globals",
                "Imports list the library functions the binary calls: strcmp, ptrace, VirtualAlloc",
                "Stripped means local symbol names were removed; imports and exports usually survive",
            ],
            "code": [
                "file ./bin; checksec --file=./bin",
                "readelf -h ./bin      # ELF header",
                "readelf -S ./bin      # section table",
                "nm -D ./bin           # dynamic symbols",
                "objdump -d -M intel ./bin | less",
            ],
            "depth": "Only program headers matter to the loader; section headers are optional, so a binary with a wrecked section table still runs.",
            "callout": "checksec output drives your exploit plan: NX, PIE, RELRO, and canary decide which technique is even possible.",
        },
        {
            "title": "Static vs Dynamic: Two Ways to See",
            "bullets": [
                "Static analysis reads the file at rest: safe, complete, but slow on obfuscated code",
                "Dynamic analysis runs the program and watches it: fast answers, but only on paths you trigger",
                "ltrace shows library calls (strcmp, malloc); strace shows kernel calls (open, read, ptrace)",
                "Real workflow alternates: skim statically, confirm dynamically, then go back with new names",
            ],
            "code": [
                "ltrace ./crackme AAAA",
                "strace -f -e trace=openat,read ./crackme",
                "ltrace -s 128 -e strcmp ./crackme",
                "LD_PRELOAD=./fake.so ./crackme",
            ],
            "depth": "ltrace only hooks PLT calls into shared libraries, so a static or inlined strcmp is invisible; break on the compare instead.",
            "callout": "Run unknown binaries in a throwaway VM or container. CTF binaries are usually safe; malware samples are not.",
        },
        {
            "title": "Ghidra Workflow: Import to Readable Code",
            "bullets": [
                "New Project, then drag the binary in and accept the auto-analyze prompt with defaults",
                "Use the Symbol Tree to find main or entry, then open the Decompiler window (Ctrl+E)",
                "Rename variables with L and retype with Ctrl+L until the pseudo-C reads like real code",
                "Follow the data: double-click a string to see every function that references it",
            ],
            "code": [
                "ghidra   # or ghidraRun on Kali",
                "# Search > For Strings > filter 'flag'",
                "# Right-click string > References > Show",
                "# In decompiler: L=rename  Ctrl+L=retype",
            ],
            "depth": "The decompiler is a translation, not truth: a wrong function signature silently drops arguments, so check the listing.",
            "callout": "Renaming is the work. A crackme goes from unreadable to obvious after ten renames; do not hold names in your head.",
        },
        {
            "title": "x86-64 Assembly You Actually Need",
            "bullets": [
                "Registers are named boxes: rax holds return values, rsp points at the top of the stack",
                "System V calling convention passes args in rdi, rsi, rdx, rcx, r8, r9, then the stack",
                "cmp sets flags, and the next jump (je, jne, jle) decides which branch runs",
                "Function prologue push rbp / mov rbp,rsp sets up locals; leave and ret tear it down",
            ],
            "code": [
                "mov  edi, 0x1        ; first arg = 1",
                "call strcmp          ; result in eax",
                "test eax, eax        ; eax == 0 ?",
                "jne  fail            ; not equal -> fail",
                "lea  rdi,[rip+0x2e1] ; load string addr",
            ],
            "depth": "test eax,eax is a zero check, chosen because it encodes shorter than cmp eax,0; likewise xor eax,eax just means 'set to 0'.",
            "callout": "Set Ghidra and objdump to Intel syntax. Mixing Intel and AT&T operand order is the single most common reading error.",
        },
        {
            "title": "gdb and pwndbg: Break, Look, Bypass",
            "bullets": [
                "Set a breakpoint on the comparison, run the program, and inspect memory when it stops",
                "pwndbg prints registers, stack, and disassembly at every stop so you see state at a glance",
                "x/s and x/16gx dump memory as strings or quadwords: this is where the expected key lives",
                "You can change the answer: set a register or flag so the failing branch is taken as success",
            ],
            "code": [
                "gdb -q ./crackme",
                "b *main+142",
                "run AAAA",
                "x/s $rsi        # what are we compared to",
                "set $eax = 0    # force strcmp success",
                "continue",
            ],
            "depth": "Under PIE, addresses settle only after the loader runs: break main, then use 'info proc mappings' or pwndbg's $rebase(offset).",
            "callout": "If the binary exits instantly, it likely calls ptrace(PTRACE_TRACEME). Break on ptrace and set the return to 0.",
        },
    ],
    "diagrams": [
        {
            "title": "Why decompiled code is not the source",
            "kind": "flow",
            "nodes": [
                "C source",
                "Compiler",
                "Machine code",
                "Disassembler",
                "Pseudocode",
            ],
            "edges": [
                "names + types",
                "opcodes",
                "instructions",
                "guessed types",
            ],
            "caption": "Compiling throws away names, comments, and types; the decompiler can only guess them back.",
            "notes": [
                "Symbols survive only if the binary is not stripped, which is why strip changes everything.",
                "Ghidra pseudocode is a reconstruction and can be wrong; the disassembly is ground truth.",
                "Optimization inlines and reorders code, so one C function may not map to one function.",
            ],
        },
    ],
    "demo": {
        "title": "Cracking a Password Check in 6 Minutes",
        "setup": "A stripped 64-bit ELF crackme on Kali that prints Denied for every password we try.",
        "steps": [
            "Run file and checksec to confirm a dynamically linked, stripped x86-64 ELF",
            "Run strings and note a suspicious constant that is not a libc symbol",
            "Run ltrace with the string and watch strcmp receive our input plus a second value",
            "Open the binary in Ghidra, auto-analyze, and jump to the Denied string reference",
            "Rename the check function and its locals until the comparison logic is obvious",
            "Confirm in gdb by breaking before the compare and reading $rsi",
            "Enter the recovered password, then repeat the win by patching eax instead",
        ],
        "code": [
            "file ./crackme && checksec --file=./crackme",
            "strings -n 6 ./crackme | grep -i -v lib",
            "ltrace -s 64 ./crackme hunter2",
            "ghidraRun   # import, analyze, Ctrl+E on main",
            "gdb -q ./crackme",
            "b *$rebase(0x1189)",
            "run hunter2",
            "x/s $rsi",
        ],
    },
    "cheatsheet": [
        ("file target", "Identify format: ELF, PE, script, or archive"),
        ("strings -n 8 target", "Print printable runs of 8+ chars"),
        ("checksec --file=target", "Show NX, PIE, RELRO, canary, and stripping"),
        ("readelf -S target", "List ELF sections and their sizes"),
        ("objdump -d -M intel target", "Disassemble in Intel syntax"),
        ("ltrace -s 128 ./target", "Trace library calls with long strings"),
        ("strace -f ./target", "Trace syscalls including child processes"),
        ("gdb -q ./target", "Start gdb quietly; pwndbg loads if installed"),
        ("b *main+42 ; run ; info reg", "Break at an offset and dump registers"),
        ("x/s $rsi", "Read the string a register points at"),
    ],
    # No section_target: no catalogue box hands out binaries, so these run on the cadet's
    # own workspace. Every graded answer is a property of the ELF format or of the x86-64
    # instruction set, measured on bytes and binaries the cadet builds themselves - never
    # a size, offset or count taken from a package in the rolling Kali image. The
    # workspace carries objdump, readelf, nm, radare2 and cc but no gdb, ltrace or Ghidra,
    # so the two drills that want a debugger or a decompiler stay manual.
    "section_drills": {
        "black": [
            {
                "text": "Zero e_shoff in a copy of a binary you built. It still runs. Name the header table the loader reads",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Disassemble 31 c0 next to 48 31 c0. What does the 48 prefix change the destination register to?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Beat a ptrace anti-debug check with an LD_PRELOAD stub, not by patching the file on disk",
                "verify": "manual",
            },
        ],
        "gold": [
            {
                "text": "Build the same C source with cc and again with cc -no-pie. What Type does readelf -h give the second?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Disassemble main of a program whose only call is puts. Which register holds the string at the call?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Reimplement a check you recovered as a Python solver and run it on inputs your SL chooses",
                "verify": "manual",
            },
        ],
        "grey": [
            {
                "text": "readelf -h prints an entry point address. Run nm and name the symbol that sits at it.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Disassemble 85 c0 75 05 c3. The 75 is jne. Which single byte value makes that same jump je?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Copy a binary you built, flip a single byte in the copy, then radiff2 the pair. How many differ?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "red": [
            {
                "text": "Run xxd -l 4 on any Linux binary. After byte 0x7f, which three ASCII letters open the file?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Disassemble the raw bytes 31 c0 c3 as x86-64 with objdump -b binary. Name the first instruction",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run readelf -h on a compiled Linux binary. What does it print on the Class line?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Four Crackmes, Rising Difficulty",
        "scenario": "You are handed four ELF crackmes from a CTF binary category. Each accepts a password on the command line. Nothing is documented and the last two are stripped and lightly obfuscated.",
        "tasks": [
            "Solve crackme1 using strings alone and record the exact command that printed the key",
            "Solve crackme2 with ltrace by reading the values passed to strcmp",
            "Solve crackme3 in Ghidra: decompile the check function and rename at least five symbols",
            "Solve crackme4 in gdb by breaking at the comparison and reading the expected buffer",
            "Bypass crackme4 a second way: force the success branch with a register or flag change",
            "Write a five-line note for your SL on which technique was fastest and why",
        ],
        "deliverable": "The four recovered passwords plus one annotated Ghidra decompiler screenshot with your renamed symbols.",
        "stretch": "Patch crackme4 on disk so any password is accepted, then verify with a diff of the original and patched bytes.",
    },
    "pitfalls": [
        "Opening Ghidra first. strings and ltrace answer most CTF crackmes in under a minute.",
        "Reading AT&T output while thinking in Intel order, then inverting every mov you read.",
        "Trusting decompiled pseudo-C blindly when a wrong signature silently hides arguments.",
        "Running unknown binaries on your host instead of a snapshot VM or throwaway container.",
    ],
    "resources": [
        ("TryHackMe: Intro to x86-64", "tryhackme.com + search: Intro to x86-64"),
        ("HTB Academy: Intro to Assembly", "academy.hackthebox.com + search: Assembly Language"),
        ("Ghidra official docs", "ghidra-sre.org"),
        ("pwndbg documentation", "pwndbg.re"),
        ("crackmes.one practice binaries", "crackmes.one"),
    ],
    "checks": [
        ("Which tool shows library calls and which shows syscalls?", "ltrace shows library calls; strace shows syscalls."),
        ("Where does the first integer argument go under System V x86-64?", "In rdi, then rsi, rdx, rcx, r8, r9, then the stack."),
        ("Why can addresses differ between gdb runs of a PIE binary?", "PIE relocates the image base each run; rebase offsets instead."),
    ],
}
