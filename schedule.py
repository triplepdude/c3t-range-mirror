# Master practice-day schedule for AY27: the fall decks and the spring labs.
# Fall is derived from AY27_Master_Calendar.xlsx (Lesson Schedule tab + month tabs), the
# HTB Boxes Biweekly sheet, and the C3T concept of operations. Spring is the CIC's lesson
# list of 10 DEC 2026, rows 25 to 52.
#
# This file is the season as planned. A practice moved on the range with
# `sudo c3tctl reschedule` is recorded in /etc/c3t/calendar.json and applied at the bottom
# of this file, so DAYS is always the calendar as it stands tonight and BASELINE is the plan.
import re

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
#
# AY27 Spring is labs, not decks, and adds two kinds:
#   lab      the night is a lab under labs/<lab>/, staged for whatever date it has tonight
#            and opened with `c3t start`. No deck is built for it.
#   session  a whole-team session its lead runs without the range: a hotwash, a huddle,
#            live competition work in squads. Logging in is still what records attendance.
# A spring practice carries an id. It is permanent and has no date in it, so a practice that
# moves is still the same practice: its records, its number and its lab go with it. leader
# is None until the CIC or the XO names one: sudo c3tctl reschedule lead 07JAN Surname
#
# The two RF nights are the fall's RF class and workshop, which were already on the
# calendar. Their decks are the ones published for 16 NOV and 23 NOV.
#
# Nothing but dict(...) lines between the brackets: practices.py rewrites this list in date
# order and keeps only those.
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
    dict(date="2027-01-05", id="sp27-kickoff", kind="lab", day="Tue", topic="Spring Kickoff + PC8 Prep", leader=None, lab="range-check"),
    dict(date="2027-01-07", id="sp27-pcap-analysis", kind="lab", day="Thu", topic="PCAP Analysis", leader=None, lab="pcap-analysis"),
    dict(date="2027-01-12", id="sp27-log-analysis", kind="lab", day="Tue", topic="Log Analysis", leader=None, lab="log-analysis"),
    dict(date="2027-01-14", id="sp27-rf-basics", kind="session", day="Thu", topic="RF Basics Class", leader=None),
    dict(date="2027-01-15", id="sp27-pc8-r1-hotwash", kind="session", day="Fri", topic="PC8 R1 Hotwash + Team Squads", leader=None),
    dict(date="2027-01-19", id="sp27-rf-workshop", kind="session", day="Tue", topic="RF Workshop", leader=None),
    dict(date="2027-01-21", id="sp27-pc8-team-r1-a", kind="session", day="Thu", topic="PC8 Team R1 Work Session", leader=None),
    dict(date="2027-01-26", id="sp27-pc8-team-r1-b", kind="session", day="Tue", topic="PC8 Team R1 Work Session", leader=None),
    dict(date="2027-01-28", id="sp27-windows-forensics", kind="lab", day="Thu", topic="Windows Forensics", leader=None, lab="windows-forensics"),
    dict(date="2027-02-02", id="sp27-memory-forensics", kind="lab", day="Tue", topic="Memory Forensics", leader=None, lab="memory-forensics"),
    dict(date="2027-02-04", id="sp27-web-exploitation-2", kind="lab", day="Thu", topic="Web Exploitation II", leader=None, lab="web-exploitation-2"),
    dict(date="2027-02-09", id="sp27-malware-triage", kind="lab", day="Tue", topic="Malware Triage", leader=None, lab="malware-triage"),
    dict(date="2027-02-11", id="sp27-ir-capstone", kind="lab", day="Thu", topic="IR Capstone", leader=None, lab="ir-capstone"),
    dict(date="2027-02-16", id="sp27-pivoting-tunneling", kind="lab", day="Tue", topic="Pivoting & Tunneling", leader=None, lab="pivoting-tunneling"),
    dict(date="2027-02-18", id="sp27-pc8-team-r2-a", kind="session", day="Thu", topic="PC8 Team R2 Work Session", leader=None),
    dict(date="2027-02-23", id="sp27-pc8-team-r2-b", kind="session", day="Tue", topic="PC8 Team R2 Work Session", leader=None),
    dict(date="2027-02-25", id="sp27-cryptography-1", kind="lab", day="Thu", topic="Cryptography I", leader=None, lab="cryptography-1"),
    dict(date="2027-03-02", id="sp27-rev-2", kind="lab", day="Tue", topic="Rev II (Ghidra + Firmware)", leader=None, lab="rev-2"),
    dict(date="2027-03-04", id="sp27-osint", kind="lab", day="Thu", topic="OSINT", leader=None, lab="osint"),
    dict(date="2027-03-09", id="sp27-binary-exploitation-1", kind="lab", day="Tue", topic="Binary Exploitation I", leader=None, lab="binary-exploitation-1"),
    dict(date="2027-03-11", id="sp27-cryptography-2", kind="lab", day="Thu", topic="Cryptography II", leader=None, lab="cryptography-2"),
    dict(date="2027-03-16", id="sp27-active-directory", kind="lab", day="Tue", topic="Active Directory Attacks", leader=None, lab="active-directory"),
    dict(date="2027-03-18", id="sp27-attack-defend", kind="lab", day="Thu", topic="Attack/Defend Scrimmage", leader=None, lab="attack-defend"),
    dict(date="2027-03-23", id="sp27-ncl-mock-game", kind="lab", day="Tue", topic="NCL Mock Game", leader=None, lab="ncl-mock-game"),
    dict(date="2027-04-07", id="sp27-ncl-practice-review", kind="session", day="Wed", topic="NCL Practice Game Review", leader=None),
    dict(date="2027-04-22", id="sp27-ncl-team-huddle", kind="session", day="Thu", topic="NCL Team Game Huddle", leader=None),
    dict(date="2027-04-27", id="sp27-spring-comp-aar", kind="session", day="Tue", topic="Spring Comp AAR", leader=None),
    dict(date="2027-05-04", id="sp27-ay28-handoff", kind="session", day="Tue", topic="AY28 Handoff + Party", leader=None),
]

# The kinds that have a deck built for them. A lab night and a session do not: the lab is the
# lesson, and `c3t lab` is where its teaching lives.
DECK_KINDS = ("intro", "lesson", "reassessment", "review", "workshop")
# What each spring session is for, in the CIC's words. Printed by `c3tctl reschedule list`
# and on the login card, because a calendar line that says only "PC8 Team R1 Work Session"
# does not say what to bring.
NOTES = {
    "sp27-kickoff": "Spring comp calendar and roles; PC8 format, tracks and scoring; account and tool check before Indiv R1 opens 6 JAN",
    "sp27-rf-basics": "Existing session, already on the calendar",
    "sp27-pc8-r1-hotwash": "R1 results and lessons by track; set Team R1 squads, roles, comms and the shared-notes plan",
    "sp27-rf-workshop": "Existing session, already on the calendar",
    "sp27-pc8-team-r1-a": "Live Team R1 challenges split by specialty; track flags and blockers in shared notes",
    "sp27-pc8-team-r1-b": "Final Team R1 push before the 27 JAN close: triage unsolved challenges, verify submissions",
    "sp27-pc8-team-r2-a": "Live Team R2 challenges; reassign by specialty using the R1 lessons",
    "sp27-pc8-team-r2-b": "Final Team R2 push before the 24 FEB close: triage unsolved challenges, verify submissions",
    "sp27-ncl-practice-review": "Walk through Practice Game misses by category; individual focus plan for 9-11 APR (cadets not at CWC)",
    "sp27-ncl-team-huddle": "Assign NCL categories by strength, set up comms and the shared document, scoring strategy",
    "sp27-spring-comp-aar": "AAR across PC8, CWC, NCL, NCX, SANS and Vanderbilt: sustains and improves; update the writeups repository and playbooks",
    "sp27-ay28-handoff": "Leadership handoff, roster and continuity documents, summer self-study plan, fall tryout plan",
}


def practice_id(day):
    """The id a practice keeps all season, whichever date it lands on.

    A spring practice carries one. A fall practice is named after the date and lesson it
    was planned for, which is what its records in the database are already filed under.
    """
    if day.get("id"):
        return day["id"]
    slug = day.get("slug") or re.sub(r"[^a-z0-9]+", "-", day["topic"].lower()).strip("-")
    return f"{day['date']}-{slug}"


def has_deck(day):
    """Whether a deck is built for this practice."""
    return day["kind"] in DECK_KINDS


# The season as planned, and then the calendar as it stands tonight. Everything that asks
# "what is on 07 JAN" imports DAYS and so gets the second; `c3tctl reschedule list` shows
# both. A tree with no ledger module - the c3t-lessons checkout carries schedule-free copies
# of the plan checker - and a laptop with no ledger file both see the plan unchanged.
BASELINE = [dict(day) for day in DAYS]
try:
    import calendarledger
    DAYS = calendarledger.apply(BASELINE, ids=practice_id)
except ImportError:
    DAYS = [dict(day, id=practice_id(day)) for day in BASELINE]
