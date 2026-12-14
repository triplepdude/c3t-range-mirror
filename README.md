# c3t-range (read-only mirror)

> **Read-only mirror, not in active development.** This is a cleaned snapshot of the C3T
> training platform, published for reference. It is not maintained, issues and pull requests are
> not monitored, and it does not track the private repository. To make it safe to share,
> teammates' names were replaced with placeholders (`LeaderA`-`LeaderD`), the lab answer
> sheets, solvers and accepted answers were removed, and the real server and range addresses
> were replaced with placeholder networks (`172.31.1.0/24` for the server, `172.20`-`172.24`
> for the range). The labs will not run end to end as published.

**BFE-Server and the AY27 training programme.** Everything behind C3T's training, in one
repository:

1. **The slide deck generator** — source for all 27 synchronous practice decks. The decks are
   build artifacts and are not tracked; edit the content here and rebuild.
2. **The whole of BFE-Server** (BitsForEveryone, `172.31.1.2`) — the attendance and
   practical-exercise platform: its design in [`docs/`](docs/) and every line that runs it in
   [`deploy/`](deploy/).
3. **The rebuild seed** in [`restore/`](restore/) — the pinned image digests, configuration
   shape and row counts of the live host, refreshed weekly.

A clone of this repository and one Ubuntu machine is a complete range. `sudo ./deploy.sh`
installs the host, provisions Gitea and its three repositories, seeds the calendar and runs
the live isolation probes. Nothing else is needed to get to a working, empty BFE-Server.

## The split: this repository holds the machine, Gitea holds the people

| Here, in public | In Gitea, on the range |
|---|---|
| Every line of the platform, and the installer | Who exists, their section, their public key (`c3t-roster`) |
| The lesson decks and the practice calendar | The runnable exercises and their targets (`c3t-exercises`) |
| The section-plan template and validator | The section training plans themselves (`c3t-lessons`) |
| The target catalogue a plan may name | Attendance, submissions, HTB and THM records |
| Pinned image digests and the restore procedure | Artifacts cadets handed in, and every secret |

The line is drawn where it is because a public repository that can rebuild the machine is
useful to everybody and dangerous to nobody, and a public repository holding a cadet's record
is neither. `sudo c3tctl offsite` maintains the public half; `sudo c3tctl backup` maintains
the private one. See [`restore/RESTORE.md`](restore/RESTORE.md) for the recovery procedure,
which that command rewrites every week so it cannot drift from the platform it describes.

The three Gitea repositories, in decreasing order of what a writer can cause: `c3t-exercises`
(runnable targets and verifiers; a pull request executes in a sealed KVM worker),
`c3t-lessons` (section training plans; a pull request causes a YAML parse), and `c3t-roster`
(who exists and their public keys). The `sections/` tree here is the source of what is seeded
into `c3t-lessons`; once tryouts are over, section plans are authored there and only there.

## Build

```bash
pip install -r requirements.txt
make                       # all 27 decks into out/
make one DATE=2026-09-21   # just one
make check                 # validate section plans, the calendar and every lesson file
make clean
```

Requires `python-pptx`, `PyYAML`, and timezone data. Deck builds need no network access.

**Nobody has to run this on a practice day.** BFE-Server builds and publishes the night's
deck itself, from the same merged plans that become the section **Drill Boards**:

| | When | Unit |
|---|---|---|
| Drill Boards | 1545 on the day, and 0300 the night before | `c3t-sections.timer`, and `c3t-deploy.timer` at 0300 |
| The decks, at **https://172.31.1.2/decks/** | 1550, and again at 1705 — every lesson in the next 7 days | `c3t-decks.timer` |

The second deck run is the one that matters: a Section Leader who merges at 1650 still gets
their drills on the projector before the 1715 block. Later than that,
`sudo c3tctl deck --date today` rebuilds it - allow a couple of minutes, because it renders
the browser slideshow too. That second run rebuilds decks only: a plan merged after 1545
also needs `sudo c3tctl sections --date today` to reach the range. `sudo c3tctl deck list`
says what is published. The deck carries the drill text and the Section Leader's name; the accepted
answers for a graded drill are never rendered into one.

Building here is the fallback — a projector with no network, or authoring a new lesson.
Section plans are authored in Gitea, not in this repository, so point the build at a clone
of that one or the projector shows the defaults:

```bash
C3T_PLAN_DIR=~/c3t-lessons/sections make one DATE=2026-10-14
```

`sections/` in this repository holds the template, the worked example and `TARGETS.yml`,
which are what `c3t-lessons` is seeded with.

## Layout

| Path | What it is |
|---|---|
| `schedule.py` | The season as planned: every practice of both semesters, its lesson or lab, lead, HTB window and section assignments. Edit it with `practices.py` rather than by hand. |
| `practices.py` | Change the season plan safely: `list`, `move`, `swap`, `add`, `remove`, `lead`. Keeps the weekday and the HTB window index in step with the date and prints the commands that carry the change out to the range. A night that has to move is not this; it is `sudo c3tctl reschedule` on the range. |
| `calendarledger.py` | The changes the CIC and the XO have made on the range with `c3tctl reschedule`, read from `/etc/c3t/calendar.json` and applied on top of `schedule.py` whenever it is imported. A checkout has no ledger and sees the plan. |
| `content/<slug>.py` | One lesson's content — objectives, concepts, demo, cheat sheet, section drills, practical exercise. One file per topic. |
| `content/SCHEMA.md` | The contract every lesson file must satisfy, including the character limits that keep text inside the slides. Read before writing a new lesson. |
| `specials.py` | The non-lesson days: intro, review Saturdays, reassessment, and the guest RF workshop. |
| `sections/<date>/<section>.yml` | Section training plans, submitted by Section Leaders. Override the default drills in `content/` and become that section's 1715 Drill Board. |
| `sectionplans.py` | Loads, validates and overlays those plans. `make check` runs its strict mode; Gitea CI and the host run the same validator. |
| `slides.py` | Slide builders — one function per slide type. |
| `deckgen.py` | Drawing primitives, palette, and the West Point / C3T theme wiring. |
| `build.py` | Assembles decks from all of the above. |
| `base.pptx` | The C3T theme repackaged as a template. Derived from `C3T.thmx` with the seal downsampled; changes rarely. |
| `docs/BFE-Server.md` | Design and build specification for BFE-Server. |
| `docs/architecture.svg` | The whole platform in one picture: who authors what, what the campus can reach, and what the range may touch. |
| `docs/Section-Leader-Guide.md` | What a Section Leader submits each week, and the standard it is held to. |
| `deploy/` | Deployment scripts and compose files for BFE-Server. |
| `deploy.sh` | One command to stand the server up: the installer plus the follow-ups. |
| `teardown.sh` | Take it down, choosing explicitly whether the records survive. |
| `restore/` | The rebuild seed: pinned image digests, the configuration shape, row counts and the recovery procedure. Written by `c3tctl offsite`, never by hand. |
| `docs/MANUALS.md` | The four role manuals — cadet, Section Leader, XO, CIC — and where to find them. |
| `docs/IDEAS.md` | A working list of ways to improve the range. Things leave it by being built or by being struck out with a reason. |
| `docs/INFRASTRUCTURE-REVIEW.md` | An engineering read of the platform's state, dated. A snapshot, not a standing claim. |

## How a deck is assembled

Title, tonight's sequence, accountability, an equipment slide when the day needs one, a recap
of the previous lesson, objectives and vocabulary, 5–6 main-lesson slides each followed by
its video clips, any diagrams, live demo, cheat sheet and pitfalls, check on learning, section breakout board, one slide per
section, practical exercise, HTB/THM status, awards (only on the last practice of a week,
month or semester), closeout.

Two structural rules the content must honour:

- **The main lesson serves the whole team at once.** Each concept teaches from zero in its
  `bullets` and gives the experienced end of the room something new in its `depth` line.
- **Section drills progress by skill level.** Red → Grey → Gold → Black is cumulative;
  Black must be able to do everything below it. Every section trains across the full
  skill set. THM path assignments are an administrative convenience, not specialties.

## Deploy BFE-Server

[`docs/architecture.svg`](docs/architecture.svg) draws the whole thing on one page — the
authoring repositories and their approval gates, the three ports the campus can reach, the
control plane, the one privileged component, and the isolated range beneath it. Read that
first if you have not run this before.

On the server, from a checkout of this repository:

```sh
sudo ./deploy.sh --dry-run   # print every command, run none of them
sudo ./deploy.sh             # install, provision Gitea, seed the schedule, run doctor
```

`deploy.sh` is a driver over `deploy/host/bootstrap.sh` and the three follow-ups the
runbook lists. It stops after the installer to make you confirm a second SSH session still
works, because the installer has just rewritten sshd's configuration. It does not sync the
roster (`c3t-roster.timer` does that within five minutes of the XO merging one) and it does
not invent the operator inputs — Gitea approvers, real cadet keys, golden image digests —
that it prints at the end.

Taking it down is a separate, explicit decision:

```sh
sudo ./teardown.sh --instances      # tonight's containers and VMs only
sudo ./teardown.sh --keep-data      # remove the platform, keep every record
sudo ./teardown.sh --destroy-data   # remove the records too (types a phrase to confirm)
```

`--destroy-data` takes per-dataset `--keep-*` flags, prints what it will keep and destroy
before asking, and backs up first unless told not to. Both scripts support `--dry-run`.

Start with the [deployment runbook](deploy/README.md) for what the scripts are doing and
for everything they deliberately leave to you. The platform includes the API, CLI,
read-only dashboard, PostgreSQL, Gitea, isolated target runner, Kali workspaces, host
provisioning, KVM/AD tooling and a separate CI worker. Installation targets the confirmed
Ubuntu 22.04 host at `172.31.1.2`.

`make export` produces the calendar/HTB seed and **authoring drafts** that start from each
deck's PE text. It does not invent executable challenges or passing verifiers.
Those still belong in the private Gitea exercise repository. See the
[exercise authoring contract](deploy/gitea/exercise-guide.md).

Run `python -m pytest tests deploy/tests` after installing the app requirements and
pytest. The PostgreSQL integration tests are skipped unless `C3T_TEST_DATABASE_URL` points
to a disposable database; they create isolated schemas. A throwaway one is enough:
`docker run -d --rm -e POSTGRES_PASSWORD=x -p 127.0.0.1:55432:5432 postgres:16`, then
`C3T_TEST_DATABASE_URL=postgresql://postgres:x@127.0.0.1:55432/postgres`. Live Docker/KVM and network acceptance require
the Ubuntu host and are listed in the deployment runbook.

## Changing things

**A night has to move** — on the range, as the CIC or the XO, with no checkout and no pull
request:

```bash
sudo c3tctl reschedule                       the calendar from today, and what has moved
sudo c3tctl reschedule move 07JAN 08JAN --reason "post closed for weather"
sudo c3tctl reschedule swap 07JAN 12JAN      two practices exchange dates
sudo c3tctl reschedule lead 07JAN Surname    who leads it
```

The practice keeps its id, its lab and its number in `c3t exercises`; its attendance window
and the window its lab opens in move with it. It refuses to move a night anybody has a record
on. The change is written to `/etc/c3t/calendar.json`, which `schedule.py` applies on import,
so nothing in this repository needs editing. `c3t howto xo` has the whole procedure.

**The season plan itself changes** — a lesson added, the order redrawn for good. Use
`practices.py`, then rebuild:

```bash
python3 practices.py list                 every date, its lesson, lead and HTB window
python3 practices.py move 21SEP 22SEP     one practice to a different date
python3 practices.py swap 21SEP 23SEP     exchange two
python3 practices.py lead 21SEP LeaderC      change who teaches it
python3 practices.py add 16SEP --topic "Linux CLI" --lead LeaderB --slug linux-cli
python3 practices.py add 30MAR --topic "Cloud" --kind lab --id sp27-cloud --lab cloud
python3 practices.py remove 16SEP
```

It edits `schedule.py` in place, keeps `day` and the HTB window index in step with the new
date, keeps the file in date order, and prints the commands that carry the change outward —
`make check`, `make export`, `make`, and `sudo c3tctl upgrade`, which reloads the calendar
itself — in the order they have to happen. Awards slides and "next practice" links recompute
themselves.

A practice that already holds attendance is history and should not move. `practices.py` cannot
see the database, so it warns and names the check rather than refusing; the range itself
refuses to move or retire a practice that holds records.

**A lesson's content** — edit `content/<slug>.py` against `SCHEMA.md`, rebuild that one date.

**Your section's drills, as a Section Leader** — add `sections/<date>/<section>.yml` and open a
pull request against `c3t-lessons`. See
[`docs/Section-Leader-Guide.md`](docs/Section-Leader-Guide.md), which is seeded into that
repository as its `AUTHORING.md`. A submitted plan overrides the defaults, the slide is
marked as submitted, and the same three drills become the section's Drill Board; a missing or
malformed one falls back to the defaults on the slide and on the range - the lesson's own
three drills become that section's board - and never breaks the build.

**A new lesson** — add the file to `content/`, add a `DAYS` entry in `schedule.py` with its
`slug`, rebuild.

**A lesson's video clips** — add a `video` key to a concept in `content/<slug>.py`; see the
"Videos" section of `SCHEMA.md`. Each clip becomes its own slide after that concept and plays
inside PowerPoint from its start to its end. Verify the id, read the captions for the exact
segment you cut, then `make posters` to cache its poster frame and commit the result: the range
builds decks from its installed tree and never reaches the network.

**How a slide builds on click** — `slides.py` calls `d.reveal(...)`, and `deckgen.py` turns those
into PowerPoint entrance animations at save time. `d.reveal(s, shape)` holds a shape back for one
click; `by_paragraph=True` gives each line of a text box its own click. Admin slides deliberately
have none: nobody wants to click through accountability.

**Slide layout** — `slides.py`. After any layout change, render and look at the result:

```bash
soffice --headless --convert-to pdf out/*.pptx && pdftoppm -jpeg -r 100 <file>.pdf slide
```

Overflowing text is the defect to check for first, and it is always at the bottom edge of a
card.

## The playbook

Who does what, and where it lives. `c3t` commands run on BFE-Server (`ssh you@172.31.1.2`);
`c3tctl` runs on the server host. The full platform design is in
[`docs/BFE-Server.md`](docs/BFE-Server.md).

### CIC — owns the programme

| When | What |
|---|---|
| Daily, 1630 | Agenda update to the team: changes to tonight, upcoming competitions, admin |
| Daily | Introduce the lesson and close the night. On a guest night, host the visitor |
| Weekly | Read the XO's consolidated report. Decide what the next block of lessons has to fix |
| Monthly | With the XO, select the Cyber Excellence Coin — **or withhold it.** It is not a participation award |
| Per event | Approve CTF participation, submit ETPs early, own the competition calendar |
| Semesterly | Own the reassessment: the instrument, the placement decisions, and the spring lesson plan that follows from them |

The CIC's real job is the `/season` dashboard view: which lessons landed, which sections are
drifting, and what next term should look like. Nobody else is looking at that.

### XO — owns the machine that runs the programme

| When | What |
|---|---|
| Daily, 1630 | Take the confirmed rosters from the four Section Leaders |
| Weekly | Approve or deny each section's training plan — **this means merging the pull request** in `c3t-lessons`, which is a separate queue from the exercise repository |
| Weekly | Collect AARs; produce the consolidated report for the CIC |
| Weekly | Collect award nominations from Section Leaders |
| Weekly | Submit the PT practice schedule NLT recall, built around section-vs-section competition |
| Monthly | With the CIC, select the coin |
| Per practice day | `sudo c3tctl doctor` at 1700, and stage tonight's exercise only if the 0300 timer has not. This is five minutes that prevents the most common failure |

The XO is the approval authority for both queues, and they are not the same queue. A section
plan in `c3t-lessons` causes a YAML parse and becomes a Drill Board; an exercise in
`c3t-exercises` runs code in a sealed KVM worker before it can be staged. An exercise that has
not passed CI and been merged does not run — no exceptions on the night, because a broken verifier at 1755 costs the
whole block.

### Section Leader — owns their section's training and their section's record

| When | What |
|---|---|
| Daily, 1630 | `c3t roster`, correct it, and press `s` to confirm — with absences and excusals by name. **You are not confirming a screen, you are signing for your people** |
| Daily, 1630 | Report to the XO: roster, uniform and equipment, AAR status, plan status, award nomination |
| Daily, 1715–1820 | Your block, start to finish: teach your own section at your own section's level, then the PE. Everyone works, nobody watches |
| Daily, 1750–1820 | Conditional release. `c3t progress` shows who has not started — that cadet is your job tonight |
| Daily, before release | `c3t --exercise N review <cadet>` for anything needing judgement (N is the night's number in `c3t exercises`; `--exercise board` for a drill). Mark `manual` tasks honestly |
| Weekly | Write next week's section drills and open the pull request — see [`docs/Section-Leader-Guide.md`](docs/Section-Leader-Guide.md) |
| Weekly | AAR to the XO for any practice or competition since last week |
| Weekly | `c3t htb review <cadet>` — read the writeups, confirm or reject the claims |
| Weekly | Award nomination to the XO before release |
| Per window | Watch `c3t async` for stalled cadets. A cadet who has not started by day ten is a conversation, not a statistic |

Two things a Section Leader should not delegate to the system: **confirming the roster**, and
**judging a `manual` task**. Everything else the range will do for you.

### The cadence, at a glance

- **Daily** — log in (that is the roll), lesson, section training, practical exercise, release NLT 1820
- **Weekly** — HTB box worked individually, alternating AI-allowed and not; AARs, section plans and nominations to the XO; Goldie awarded at the last practice of the week
- **Monthly** — MVP selected; the coin awarded at the last practice of the month, or withheld
- **Semesterly** — skill assessment re-sorts the sections; superlatives at the final practice

## Why the decks are not tracked

Each deck is ~1.15 MB and every rebuild rewrites the whole binary, so tracking them adds
~30 MB to history per regeneration. The generator is a few hundred kilobytes of text that
diffs cleanly. Build the decks, publish them, don't commit them — and on the range they are
published rather than handed out, at `/decks/`, so there is no copy to be the wrong one.
