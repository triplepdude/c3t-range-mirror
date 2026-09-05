# C3T lesson content schema

Each lesson is a Python file `content/<slug>.py` defining ONE top-level dict named `LESSON`.
It is consumed by a python-pptx generator, so obey the length limits strictly (over-long text
overflows the slide). Plain ASCII strings only — no markdown, no bullet characters, no emoji,
no smart quotes.

## Audience and structure (read carefully — this drives everything)

USMA West Point Cyber Competition Team (C3T). Practice runs 1630-1820:

- **1635-1715 — Main lesson, WHOLE TEAM.** This is the `objectives` / `key_terms` / `concepts` /
  `demo` / `cheatsheet` content. The room contains cadets who have never opened a terminal AND
  cadets who compete at CPTC/CCDC level. **Every concept block must work at both ends**: the
  `bullets` teach the idea from zero assuming no prior exposure, and the `depth` line gives the
  experienced cadets something they did not already know (an edge case, an internals detail, a
  competition-grade trick, a "why it actually works" note). Never write a concept that is only
  remedial, and never write one that loses a beginner in the first sentence.
- **1715-1750 — Section lesson, each Section Leader teaches their OWN section.** This is
  `section_drills`. These are level-matched and must NOT be interchangeable:
  - `black` — Team 1, SL LeaderA, THM path CPTC. **Very experienced.** Assume total fluency with
    the main lesson. Drills should be adversarial, chained, automated, or introduce the next
    layer entirely (evasion, tooling they write themselves, real engagement tradecraft).
  - `gold` — Team 2, SL LeaderB, THM path WEBEX. **Solid intermediate, web-leaning.** Drills
    apply the lesson to realistic web targets and add one new technique.
  - `grey` — Team 3, SL LeaderC, THM path FORENSICS. **Solid intermediate, defense/forensics-leaning.**
    Drills flip the lesson to the blue side: detect it, log it, reconstruct it from artifacts.
  - `red` — Team 4, SL LeaderD, THM path NCL. **Mostly new.** Guided, concrete reps with exact
    commands and a known-good target. Build muscle memory and confidence. No ambiguity.
- **1750-1820 — Mandatory Practical Exercise (`pe`), worked within sections.** Tasks are ordered
  so task 1 is achievable by a Red cadet and the last task stretches a Black cadet.

Tone: direct, practical, competition-focused. Assume Kali Linux.

## Schema

```python
LESSON = {
    "slug": "linux-cli-networking",           # matches filename
    "topic": "Networking & Linux CLI",        # <= 40 chars
    "tagline": "one sentence, <= 110 chars, why this matters in a CTF/competition",
    "objectives": [                           # exactly 4, each <= 95 chars, start with a verb.
        "...", "...", "...", "...",           # order them easiest -> hardest
    ],
    "key_terms": [                            # exactly 6: (term <= 22 chars, definition <= 80 chars)
        ("term", "definition"), ...
    ],
    "concepts": [                             # 5 or 6 blocks. Each is one slide of the main lesson.
        {
            "title": "...",                   # <= 45 chars
            "bullets": ["...", ...],          # 3 to 5 items, each <= 100 chars. Zero-knowledge floor.
            "code": ["...", ...],             # OPTIONAL, 2 to 7 lines, each <= 60 chars (monospace)
            "depth": "...",                   # REQUIRED, <= 130 chars. The ceiling: an edge case,
                                              # internals detail, or competition trick that a
                                              # very experienced cadet would not already know.
            "callout": "..."                  # OPTIONAL, <= 120 chars: gotcha / CTF tip
        }, ...
    ],
    "demo": {                                 # live walkthrough by the Champion
        "title": "...",                       # <= 45 chars
        "setup": "...",                       # <= 110 chars: what is on screen / target used
        "steps": ["...", ...],                # 5 to 7 items, each <= 95 chars
        "code": ["...", ...],                 # 4 to 8 lines, each <= 60 chars
    },
    "cheatsheet": [                           # 9 or 10: (command/pattern <= 34 chars, what it does <= 55 chars)
        ("cmd", "desc"), ...
    ],
    "section_drills": {                       # 1715-1750. Exactly 3 per section, each <= 105 chars.
        "black": ["...", "...", "..."],       # very experienced - see audience notes above
        "gold":  ["...", "...", "..."],       # intermediate, web
        "grey":  ["...", "...", "..."],       # intermediate, forensics/defense
        "red":   ["...", "...", "..."],       # mostly new - exact commands, known-good target
    },
    "pe": {                                   # 1750-1820 mandatory Practical Exercise
        "title": "...",                       # <= 45 chars
        "scenario": "...",                    # <= 200 chars
        "tasks": ["...", ...],                # 5 or 6, each <= 105 chars. Task 1 = a Red cadet can
                                              # do it; last task = stretches a Black cadet.
        "deliverable": "...",                 # <= 120 chars: what each cadet shows their SL before release
        "stretch": "...",                     # <= 120 chars: for cadets who finish early
    },
    "pitfalls": ["...", ...],                 # exactly 4, each <= 100 chars: common mistakes
    "resources": [                            # 4 or 5: (name <= 40 chars, url or pointer <= 70 chars)
        ("TryHackMe: Linux Fundamentals", "tryhackme.com/module/linux-fundamentals"), ...
    ],
    "checks": [                               # exactly 3: (question <= 90 chars, answer <= 90 chars)
        ("q", "a"), ...                       # end-of-lesson comprehension check
    ],
}
```

## Rules

- Only cite real, well-known resources (TryHackMe rooms/modules, HTB Academy modules,
  PortSwigger Web Security Academy, OverTheWire, man pages, official docs). If you are not
  certain of an exact URL, write the site plus a search phrase instead of inventing a path.
- Commands must be correct and runnable on Kali. No placeholders (no TODO, no lorem, no xxx).
- Count characters. Every string must be within its limit.
- The file contains nothing but `LESSON = {...}` (comments are fine).
