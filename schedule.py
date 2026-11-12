# Master practice-day schedule for AY27 Fall C3T decks.
# Derived from AY27_Master_Calendar.xlsx (Lesson Schedule tab + month tabs),
# HTB Boxes Biweekly sheet, and the C3T concept of operations.

SECTIONS = [
    # key, team#, color name, section leader, THM path
    ("black", 1, "Black", "LeaderA", "CPTC"),
    ("gold",  2, "Gold",  "LeaderB", "WEBEX"),
    ("grey",  3, "Grey",  "LeaderC",    "FORENSICS"),
    ("red",   4, "Red",   "LeaderD", "NCL"),
]

# HTB biweekly windows: window label -> {section_key: (machine, category, difficulty, ai_allowed)}
HTB_WINDOWS = [
    # Five windows, not six. Box 1 runs six weeks rather than two: accounts only existed
    # from the 11SEP intro meeting, the first content lesson is 16SEP, and a fortnight that
    # started before anybody could log in is not a fortnight. The four after it divide what
    # is left of the season, and the sixth set - TrustFall, Abducted, Pterodactyl and the
    # Responder/Three Starting Point pair - is not run this year.
    ("06SEP-19OCT", {
        "black": ("Nimbus", "Linux CLI & Network Pivoting", "Hard", "Yes"),
        "gold":  ("Bedside", "Linux CLI & Networking", "Medium", "No"),
        "grey":  ("Checkpoint", "Linux CLI & Networking", "Medium", "No"),
        "red":   ("Starting Point Tier 0 (Meow -> Synced)", "Linux CLI & Service Enum", "Very Easy", "No"),
    }),
    ("20OCT-31OCT", {
        "black": ("Snapped", "Web Foothold & Scripting", "Hard", "Yes"),
        "gold":  ("SmartHire", "HTTP Requests & Web App Logic", "Medium", "Yes"),
        "grey":  ("Browsed", "HTTP Requests & Encoding", "Medium", "Yes"),
        "red":   ("Starting Point Tier 1 (Appointment, Crocodile, Ignition, Bike)", "HTTP, Web & Encoding", "Very Easy", "Yes"),
    }),
    ("01NOV-14NOV", {
        "black": ("Garfield", "Recon, Enumeration & Proxying", "Hard", "Yes"),
        "gold":  ("DevHub", "Git/Source Exposure & Burp", "Medium", "No"),
        "grey":  ("Overwatch", "File Analysis, Nmap & Burp", "Medium", "No"),
        "red":   ("Reactor", "Nmap Scanning & Burp Proxying", "Easy", "No"),
    }),
    ("15NOV-24NOV", {
        "black": ("Odyssey", "Web Vulns & Auth Abuse Chain", "Insane", "Yes"),
        "gold":  ("Fireflow", "Web Vulns, Auth & Session", "Medium", "Yes"),
        "grey":  ("Logging", "Packet Analysis & Digital Forensics", "Medium", "Yes"),
        "red":   ("Silentium", "Web Vulns, Auth & Session", "Easy", "Yes"),
    }),
    ("25NOV-01DEC", {
        "black": ("DarkZeroReturns", "Reversing & Privilege Escalation", "Hard", "Yes"),
        "gold":  ("Ghostlink", "Reversing & Privilege Escalation", "Hard", "No"),
        "grey":  ("VariaType", "Reversing & Privilege Escalation", "Medium", "No"),
        "red":   ("Orion", "Privilege Escalation", "Easy", "No"),
    }),
]

# Practice days. kind: intro | lesson | reassessment | review | workshop
# special names the specials.py entry for a non-lesson day; review and workshop derive it
# from kind alone. Set it wherever kind is ambiguous, so a date can move without editing code.
# date is ISO. htb_window indexes HTB_WINDOWS. lesson_slug maps to content/<slug>.py for kind==lesson.
DAYS = [
    dict(date="2026-09-11", kind="intro", day="Fri", topic="Intro Meeting", leader=None, htb=0, special="INTRO"),
    dict(date="2026-09-16", kind="lesson", day="Wed", topic="Linux CLI", leader="LeaderB", slug="linux-cli", htb=0, equipment=True),
    dict(date="2026-09-21", kind="lesson", day="Mon", topic="Networking", leader="LeaderB", slug="networking", htb=0),
    dict(date="2026-09-23", kind="lesson", day="Wed", topic="HTTP Requests & Web", leader="LeaderD", slug="http-web", htb=0),
    dict(date="2026-09-29", kind="lesson", day="Tue", topic="Encoding & Data Representation", leader="LeaderC", slug="encoding", htb=0),
    dict(date="2026-10-01", kind="lesson", day="Thu", topic="Python Scripting", leader="LeaderA", slug="python-scripting", htb=0),
    dict(date="2026-10-06", kind="lesson", day="Tue", topic="Bash Scripting & One-Liners", leader="LeaderB", slug="bash-scripting", htb=0),
    dict(date="2026-10-07", kind="lesson", day="Wed", topic="File Analysis & Magic Bytes", leader="LeaderD", slug="file-analysis", htb=0),
    dict(date="2026-10-08", kind="lesson", day="Thu", topic="Docker", leader="LeaderD", slug="docker", htb=0),
    dict(date="2026-10-10", kind="review", day="Sat", topic="Review & Team CTF", leader=None, htb=0),
    dict(date="2026-10-14", kind="lesson", day="Wed", topic="Nmap", leader="LeaderA", slug="nmap", htb=0),
    dict(date="2026-10-15", kind="lesson", day="Thu", topic="Burp Suite", leader="LeaderB", slug="burp-suite", htb=0),
    dict(date="2026-10-20", kind="lesson", day="Tue", topic="Basic Web Vulns", leader="LeaderD", slug="web-vulns", htb=1),
    dict(date="2026-10-22", kind="lesson", day="Thu", topic="Auth & Session", leader="LeaderC", slug="auth-session", htb=1),
    dict(date="2026-10-29", kind="lesson", day="Thu", topic="Packet Analysis", leader="LeaderA", slug="packet-analysis", htb=1),
    dict(date="2026-11-02", kind="lesson", day="Mon", topic="Reverse Engineering", leader="LeaderD", slug="reverse-engineering", htb=2),
    dict(date="2026-11-03", kind="lesson", day="Tue", topic="Defensive & Hardening", leader="LeaderC", slug="defensive-hardening", htb=2),
    dict(date="2026-11-10", kind="lesson", day="Tue", topic="Git & Version Control", leader="LeaderC", slug="git-version-control", htb=2),
    dict(date="2026-11-12", kind="lesson", day="Thu", topic="Privilege Escalation", leader="LeaderA", slug="priv-esc", htb=2),
    dict(date="2026-11-16", kind="lesson", day="Mon", topic="RF Basics", leader="Sabetta", slug="rf-basics", htb=3),
    dict(date="2026-11-17", kind="reassessment", day="Tue", topic="Skill Reassessment - Day 1", leader=None, htb=3, special="REASSESS1"),
    dict(date="2026-11-18", kind="reassessment", day="Wed", topic="Skill Reassessment - Day 2", leader=None, htb=3, special="REASSESS2"),
    dict(date="2026-11-20", kind="lesson", day="Fri", topic="Password Cracking", leader="LeaderB", slug="password-cracking", htb=3),
    dict(date="2026-11-21", kind="review", day="Sat", topic="Review & Team CTF", leader=None, htb=3),
    dict(date="2026-11-23", kind="workshop", day="Mon", topic="RF / SDR Workshop", leader=None, htb=3),
    dict(date="2026-11-24", kind="lesson", day="Tue", topic="Digital Forensics", leader="LeaderB", slug="digital-forensics", htb=3),
    dict(date="2026-12-01", kind="lesson", day="Tue", topic="WireGuard / OpenVPN Config", leader="LeaderA", slug="vpn-config", htb=4),
]
