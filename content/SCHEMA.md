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
- **1715-1820 — Section Leader's time, each Section Leader with their OWN section.** The
  first thirty-five minutes are `section_drills`. A Section Leader who files a plan replaces
  them for their section; with no plan, these are what goes on the slide and on that
  section's Drill Board. These are level-matched and must NOT be interchangeable:
  - `black` — Team 1, SL LeaderA, THM path CPTC. **Very experienced.** Assume total fluency with
    the main lesson. Drills should be adversarial, chained, automated, or introduce the next
    layer entirely (evasion, tooling they write themselves, real engagement tradecraft).
  - `gold` — Team 2, SL LeaderB, THM path WEBEX. **Upper intermediate.** Drills combine
    techniques, add ambiguity, and require cadets to explain and test their decisions.
  - `grey` — Team 3, SL LeaderC, THM path FORENSICS. **Intermediate.** Drills build independent
    execution of the lesson's core techniques, with evidence and a clear expected outcome.
  - `red` — Team 4, SL LeaderD, THM path NCL. **Mostly new.** Guided, concrete reps with exact
    commands and a known-good target. Build muscle memory and confidence. No ambiguity.
- **1750-1820 — Mandatory Practical Exercise (`pe`), worked within sections, inside that same
  block.** Tasks are ordered
  so task 1 is achievable by a Red cadet and the last task stretches a Black cadet.

Sections form one cumulative skill ladder: **Red -> Grey -> Gold -> Black**. A higher section
must meet every lower section's minimum. Every cadet trains across the full discipline. THM
path names make asynchronous assignments easier to manage; they do not define specialties.
Vary drill topics across sections and dates while keeping the difficulty appropriate.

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
            "callout": "...",                 # OPTIONAL, <= 120 chars: gotcha / CTF tip
            "video": {...}                    # OPTIONAL: a YouTube clip shown right after this
                                              # concept, or a list of two. See "Videos" below.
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
    "section_target": "linux-box",            # OPTIONAL: the catalogue box under the default drills
    "section_drills": {                       # From 1715. Exactly 3 per section, each <= 105 chars.
        "black": ["...", "...", "..."],       # very experienced - see audience notes above
        "gold":  ["...", "...", "..."],       # upper intermediate, combined techniques
        "grey":  ["...", "...", "..."],       # intermediate, independent execution
        "red":   ["...", "...", "..."],       # mostly new - exact commands, known-good target
        # A drill is a string, which the Section Leader signs off, or a mapping that says
        # how the range grades it:
        #   {"text": "...", "verify": "answer", "answers": ["...", ...], "exact": False}
        #       1 to 5 accepted answers, each <= 80 chars
        #   {"text": "...", "verify": "flag", "where": "<a flag place on section_target>"}
        #       needs section_target
        # No accepted answer may appear in another drill's text: every section reads every
        # slide.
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

## Every command you show has to work on the range

A cadet types what the slide says. Every program that starts a line in a `code` block or on
the cheat sheet is checked against the workspace image:

- `python3 deploy/workspace/lessontools.py --write` regenerates
  `deploy/workspace/lesson-commands.txt` from the lessons. Run it after adding or changing a
  command, and commit the result. `make test` fails until you do.
- The image build then refuses to finish unless every command in that file resolves inside
  the image. If yours does not, add its package to `deploy/workspace/Dockerfile`.
- If the line is not a shell command at all - a Wireshark filter, a line of Python, a Windows
  command, sample output - add its first word to `NOT_ON_THE_RANGE` in `lessontools.py` with
  the reason. That list is for things a workspace should not have, never for a tool that is
  merely missing.

This exists because for the whole of the fall the decks showed twenty-nine commands the image
did not carry, `gdb` on the reversing night and `wg` on the WireGuard night among them.

## Videos

A concept may be followed by one or two YouTube clips. Each becomes its own slide that plays
the clip inside PowerPoint from `start` to `end` (the presenting machine needs the internet)
and carries a link that opens the same clip in a browser when it cannot.

```python
"video": {
    "id": "XnoHXyb7dkY",            # the 11-character YouTube id
    "title": "...",                 # <= 45 chars, the slide title
    "channel": "...",               # <= 30 chars, credited on the slide
    "start": "5:17", "end": "7:12", # m:ss; a clip, at most 6 minutes
    "watch_for": ["...", "..."],    # 2 to 3 items, each <= 70 chars: read out before playing
    "ask": "...",                   # <= 100 chars: the question to the room afterwards
}
```

Choose clips from channels you can name, check the video exists and allows embedding, and
read its captions for the stretch you cut so the slide says what the clip actually says.
`make posters` caches each clip's thumbnail in `content/posters/`; commit them, because the
range builds decks from its installed tree and never fetches anything.

`make check` validates this contract. Code examples may contain blank lines, for example
the required separator between HTTP headers and a body. Optional `diagrams` entries follow
the existing editable diagram format: `title`, `nodes` (2-6), optional `kind` (`flow`, `stack`,
`split`), `eyebrow`, `edges`, `notes`, and `caption`. At most 6 diagrams a lesson; `title`
<= 45 chars, `eyebrow` <= 110, `caption` <= 120, each node <= 40, at most one edge fewer than
there are nodes and each <= 22, at most 4 notes and each <= 120.

`make export` writes PE authoring drafts and the platform calendar seed to `out/range/`.
Drafts preserve this source's exact task text and are not deployable. Supply targets,
verifiers, task tiers and an offline bundle in the Gitea exercise repository. Before release,
run `python export_lessons.py --verify /path/to/c3t-exercises/exercises`: it checks that each
exercise still carries this file's title, scenario, deliverable and stretch, and has at
least one `tier: all` task. Task text is not compared; the authored exercise tiers its own.
