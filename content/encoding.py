LESSON = {
    "slug": "encoding",
    "topic": "Encoding & Data Representation",
    "tagline": "Half of CTF is noticing that the scary blob is not encrypted, it is just wearing a costume.",
    "objectives": [
        "Convert between bits, bytes, hex and decimal without a calculator crutch",
        "Recognize base64, base32, hex and URL encoding on sight from their shape",
        "State the difference between encoding, encryption and hashing and why it matters",
        "Decode and re-encode data with xxd, base64 and python one-liners",
    ],
    "key_terms": [
        ("Byte", "Eight bits, 0 to 255, written as two hex digits like 0x41"),
        ("ASCII", "7-bit map of 128 characters; 0x41 is A, 0x61 is a, 0x20 is space"),
        ("UTF-8", "Variable width Unicode; ASCII is unchanged, other chars take 2-4 bytes"),
        ("Base64", "Binary as 64 text chars, 3 bytes to 4 chars, = padding"),
        ("Endianness", "Byte order of a multi-byte number; x86 is little endian"),
        ("Hash", "One way fixed length digest; you crack it, you never decode it"),
    ],
    "concepts": [
        {
            "title": "Bits, Bytes and Hex",
            "bullets": [
                "A bit is 0 or 1. Eight bits make a byte, which holds a value from 0 to 255",
                "Hex is base 16 using 0-9 and a-f. One hex digit is exactly four bits, so a byte is two digits",
                "Hex exists because it maps cleanly onto bytes; decimal does not, so binary tools speak hex",
                "0x prefix means hex, 0b means binary. 0xFF is 255 is 0b11111111",
            ],
            "code": [
                "printf 'A' | xxd",
                "echo -n 'Hi' | xxd -p        # 4869",
                "python3 -c \"print(hex(255), int('ff',16))\"",
                "python3 -c \"print(bin(65), chr(65))\"",
            ],
            "depth": "xxd -p -r turns a hex string back into raw bytes, which is how you rebuild a carved file from a hex dump in one pipe.",
            "callout": "echo adds a newline (0x0a) unless you use -n. That stray byte breaks hashes and comparisons.",
        },
        {
            "title": "ASCII, Unicode and UTF-8",
            "bullets": [
                "ASCII assigns 0-127 to characters. Digits start at 0x30, uppercase 0x41, lowercase 0x61",
                "Uppercase and lowercase differ by exactly 0x20, which is why case tricks are cheap",
                "Unicode names every character; UTF-8 is how those numbers become bytes on the wire",
                "UTF-8 keeps ASCII byte for byte, so plain English text is identical in both",
            ],
            "code": [
                "man ascii",
                "python3 -c \"print(ord('A'), chr(0x61))\"",
                "python3 -c \"print('ae'.encode('utf-8'))\"",
                "echo -n 'A' | xxd -b",
            ],
            "depth": "Unicode normalization collapses distinct chars, so a filter blocking < can still let U+FF1C reach a later NFKC step.",
            "callout": "A file that looks like garbage may just be UTF-16. Look for interleaved 0x00 bytes in the hex dump.",
            "video": [
                {
                    "id": "MijmeoH9LT4",
                    "title": "Why ASCII Made A Equal 65",
                    "channel": "Computerphile",
                    "start": "0:21",
                    "end": "2:03",
                    "watch_for": [
                        "ASCII is 7 bits, so its numbers only run from 0 to 127",
                        "A is 65, so knock off two digits to get its place in the alphabet",
                        "Lowercase starts 32 later, so lowercase a is 97",
                    ],
                    "ask": "Lowercase is 32 above uppercase. Which single bit is that, and why do case tricks work?",
                },
                {
                    "id": "MijmeoH9LT4",
                    "title": "How UTF-8 Hides the Extra Bytes",
                    "channel": "Computerphile",
                    "start": "6:06",
                    "end": "8:38",
                    "watch_for": [
                        "Under 128 it writes a 0 then plain ASCII: A is still 65",
                        "110 means a two-byte character; 10 means a continuation byte",
                        "UTF-8 never sends eight zeroes in a row",
                    ],
                    "ask": "A byte starts with 10. Is it a new character or the middle of one, and how can you tell?",
                },
            ],
        },
        {
            "title": "Base64, Base32, Hex and URL Encoding",
            "bullets": [
                "Base64 packs 3 bytes into 4 chars from A-Z a-z 0-9 + /, padding with = to a multiple of 4",
                "Base32 uses A-Z and 2-7, is longer, and shows up in onion addresses and TOTP secrets",
                "Hex encoding doubles length and only uses 0-9 a-f",
                "URL encoding replaces unsafe chars with %XX; %20 is space and %2f is a slash",
                "All four are reversible by anyone. They provide zero confidentiality",
            ],
            "code": [
                "echo -n 'admin' | base64          # YWRtaW4=",
                "echo 'YWRtaW4=' | base64 -d",
                "echo -n 'admin' | base32",
                "python3 -c \"import urllib.parse as u;\\",
                "print(u.quote('a b/c'))\"",
                "echo -n 'admin' | xxd -p",
            ],
            "depth": "base64 -d chokes on wrapped or URL-safe input. Use tr -d '\\n' and tr '_-' '/+' first, or python base64.urlsafe_b64decode.",
            "callout": "Base64 of a JSON object almost always starts with eyJ. Spot that prefix and you have found a token.",
        },
        {
            "title": "Endianness and Raw Structures",
            "bullets": [
                "A number bigger than one byte must be stored in some byte order",
                "Little endian stores the least significant byte first; x86 and ARM do this",
                "Big endian stores the most significant byte first; network protocols use it",
                "0x41424344 is 44 43 42 41 in memory on x86 but 41 42 43 44 on the wire",
            ],
            "code": [
                "python3 -c \"import struct;\\",
                "print(struct.pack('<I',0x41424344))\"",
                "python3 -c \"import struct;\\",
                "print(struct.pack('>I',0x41424344))\"",
                "xxd -l 16 /bin/ls",
            ],
            "depth": "Exploit payloads need addresses little endian; pwntools p32 and p64 pack them for you, far safer than doing it by hand.",
            "callout": "If a decoded value is wildly wrong but the digits look familiar reversed, you got the endianness backwards.",
        },
        {
            "title": "Encoding vs Encryption vs Hashing",
            "bullets": [
                "Encoding changes representation for transport. No key. Anyone reverses it. Base64, hex, URL",
                "Encryption protects confidentiality with a key. Reversible only if you hold the key. AES, RSA",
                "Hashing is one way and fixed length. You cannot decode it, only guess inputs. MD5, SHA-256, bcrypt",
                "Calling base64 encryption in a report is the fastest way to lose credibility with a judge",
            ],
            "code": [
                "echo -n 'pw' | base64            # encoding",
                "echo -n 'pw' | sha256sum        # hashing",
                "openssl enc -aes-256-cbc -pbkdf2 \\",
                "  -in f.txt -out f.enc         # encryption",
                "hashid '5f4dcc3b5aa765d61d8327deb882cf99'",
            ],
            "depth": "Length is the tell: MD5 is 32 hex, SHA-1 40, SHA-256 64. bcrypt starts $2b$ and carries its own salt and cost factor.",
            "callout": "Hashes are cracked, not decrypted. Any site claiming to decrypt MD5 is a lookup table of known inputs.",
        },
        {
            "title": "Recognizing and Decoding in the Field",
            "bullets": [
                "Judge by charset and length: only 0-9a-f is hex, trailing = is base64, %XX is URL encoding",
                "Base32 is all caps with 2-7; base64 mixes case and may contain + and /",
                "Layered encodings are common; decode one layer at a time and re-inspect after each",
                "CyberChef is the fast path for chained decodes; xxd and python are the reliable path in a shell",
            ],
            "code": [
                "file suspect.bin; xxd suspect.bin | head",
                "strings -n 8 suspect.bin | head",
                "echo 'BLOB' | base64 -d | xxd | head",
                "python3 -c \"import base64,sys;\\",
                "print(base64.b64decode(sys.argv[1]))\" BLOB",
            ],
            "depth": "CyberChef's Magic operation brute forces layered encodings and scores results by entropy, which beats guessing on a nested blob.",
            "callout": "Check the first bytes for a magic number: PK is a zip, %PDF a pdf, 7f454c46 an ELF binary.",
        },
    ],
    "diagrams": [
        {
            "title": "Same Value, Four Costumes",
            "kind": "stack",
            "nodes": [
                "Bits: 01000001",
                "Byte: 0x41, one value",
                "Hex text: 41, two chars",
                "Base64 text: QQ==",
                "The blob you paste in",
            ],
            "caption": "Nothing is added or hidden going up the stack; only the number of characters changes.",
            "notes": [
                "Encoding is reversible with no key, which is what separates it from encryption.",
                "Shape gives it away: hex is 0-9a-f in pairs, base64 ends in = and uses mixed case.",
            ],
        },
        {
            "title": "Round Trip Through Base64",
            "kind": "flow",
            "nodes": [
                "raw bytes",
                "base64 encode",
                "text on the wire",
                "base64 decode",
                "same raw bytes",
            ],
            "edges": [
                "3 bytes in",
                "4 chars out",
                "4 chars in",
                "3 bytes out",
            ],
            "caption": "Base64 trades size for safety: 3 bytes become 4 text characters that survive any channel.",
            "notes": [
                "Output grows about 33 percent; = padding exists because the input was not a multiple of 3.",
                "Decoding wrong data still produces bytes, so always pipe the result through file or xxd.",
            ],
        },
    ],
    "demo": {
        "title": "Peeling a Layered Blob",
        "setup": "Kali terminal plus CyberChef in a browser, working on one supplied blob file named blob.txt",
        "steps": [
            "Look at blob.txt with cat and describe its charset out loud before touching a tool",
            "Confirm the guess: charset and the trailing = say base64, so decode one layer",
            "Pipe the result to xxd instead of cat, because layer two may not be printable text",
            "Spot hex in layer two and reverse it with xxd -p -r, then inspect again",
            "Find a magic number in the output and use file to confirm the real type",
            "Repeat the same chain in CyberChef with Magic to show the fast path and compare",
            "Finish by hashing the recovered file so we can name it precisely in a report",
        ],
        "code": [
            "cat blob.txt",
            "base64 -d blob.txt | xxd | head",
            "base64 -d blob.txt | tr -d '\\n' > layer2.txt",
            "xxd -p -r layer2.txt > layer3.bin",
            "file layer3.bin; xxd layer3.bin | head -3",
            "strings -n 6 layer3.bin | head",
            "sha256sum layer3.bin",
        ],
    },
    "cheatsheet": [
        ("xxd file", "Hex dump with an ASCII column"),
        ("xxd -p file", "Plain hex, no offsets or ASCII"),
        ("xxd -p -r file", "Turn plain hex back into raw bytes"),
        ("echo -n s | base64", "Base64 encode without a trailing newline"),
        ("base64 -d f", "Decode base64 from a file or stdin"),
        ("base32 -d f", "Decode base32"),
        ("file f; strings -n 8 f", "Identify a type and pull printable text"),
        ("sha256sum f; md5sum f", "Compute digests to name or verify a file"),
        ("python3 -c \"print(ord('A'))\"", "Character to code point and back with chr"),
        ("gchq.github.io/CyberChef", "Chain decodes visually, Magic auto-detects"),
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
                "text": "Log stage lines until no new chain appears. How many distinct three-word chains are there?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Run xxd -p -r on a rot13,hex payload without undoing the rot13 first. What exit code do you get?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Walk the vault reader out of its own directory and hand in the flag from root's home",
                "verify": "flag",
                "where": "root-home",
            },
        ],
        "gold": [
            {
                "text": "Clear all eight stages with a client. Which directory does the reward reader call home?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "READ the vault policy file. What stage deadline does it claim the service enforces now?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Hand in the flag sitting in the vault itself, fetched by name with no trick at all",
                "verify": "flag",
                "where": "vault",
            },
        ],
        "grey": [
            {
                "text": "Connect to the token service and answer nothing. Time the miss. How long does a stage allow?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Undo four stage chains by hand. How many characters follow the last dash in every token?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Open three fresh connections. How many chain words do stage 1 and stage 2 name each time?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
        "red": [
            {
                "text": "Curl port 80 on the box and read the HTML comment. Name the file it sends you to.",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Read that file. Which TCP port does the issuing service listen on?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
            {
                "text": "Open the gauntlet with nc and undo stage 1's chain in order. What prefix does the token carry?",
                "verify": "answer",
                "answers": ["removed-from-mirror"],
            },
        ],
    },
    "pe": {
        "title": "PE: Identify, Decode, Report",
        "scenario": "Your SL hands you five artifacts pulled from a compromised host: a cookie, a config value, a log line, a small binary blob and a password field from a database dump. Nothing is labeled.",
        "tasks": [
            "For each artifact, name the encoding or hash type and give the evidence you used",
            "Decode every reversible artifact and record the plaintext",
            "Identify the hash by length and prefix, and say why it cannot simply be decoded",
            "Recover the binary blob to a real file and prove its type with file and its magic bytes",
            "Handle the one artifact with two stacked encodings and document each layer in order",
            "Write a five line summary a judge would accept, using encoding, encryption and hashing correctly",
        ],
        "deliverable": "A table of artifact, identified type, evidence, and decoded value or reason it cannot be decoded",
        "stretch": "Automate the whole triage in one python script that takes a string and prints its best decode chain",
    },
    "pitfalls": [
        "Saying encrypted when you mean encoded; it is wrong and it costs you points in a report",
        "Letting echo add a newline, which changes the base64 output and every hash you compute",
        "Trying to decode a hash; MD5 and SHA are one way, you crack candidates instead",
        "Stopping after one decode layer when the output is still a blob rather than readable data",
    ],
    "resources": [
        ("CyberChef", "gchq.github.io/CyberChef"),
        ("TryHackMe: Encryption Crypto 101", "tryhackme.com + search: Encryption Crypto 101"),
        ("HTB Academy: Intro to Encoding", "academy.hackthebox.com + search: encoding"),
        ("man ascii", "man 7 ascii"),
        ("Python base64 and struct docs", "docs.python.org/3/library/base64.html"),
    ],
    "checks": [
        ("You find aGVsbG8gd29ybGQ=. What encoding is it and how do you know?",
         "Base64: mixed case alphanumerics with trailing = padding, length a multiple of four"),
        ("Why can you not decode 5f4dcc3b5aa765d61d8327deb882cf99 back to its input?",
         "It is a 32 hex char MD5 hash; hashing is one way, so you crack guesses instead"),
        ("An x86 program holds 0x41424344. What byte order is it in memory?",
         "Little endian: 44 43 42 41, least significant byte stored first"),
    ],
}
