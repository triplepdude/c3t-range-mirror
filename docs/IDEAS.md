# Ideas for the range

A working list, roughly ranked within each section by value for the effort. Written 13 SEP
2026 and revised since, most recently on 10 DEC 2026, when the spring's labs were built.

Nothing here is committed to. It is a list to argue with, and things should leave it by being
built or by being struck out with a reason.

## The single cheapest big win

### 1. ~~Machine-verified flags with no target at all~~ - built 10 DEC 2026, as the spring's labs

Every core task of every spring lab is graded by the range the moment it is handed in: an
exact answer, a flag planted for that cadet alone, or a checker. `docs/BFE-Server.md`
section 24 is how. What follows is the idea as it was written.


A task may be `verify: flag` with `target.profile: none` as long as `flag_location` is under
`/home/cadet`. The runner plants a per-account flag in the cadet's own workspace; the platform
computes it from uid, exercise and task, so a copied one is refused. **No container, no
Dockerfile, no image, no CI target build.**

Every one of the 24 exercises is currently all-manual, which means a cadet finds out whether
they were right when a Section Leader gets to them - sometimes twenty minutes later, sometimes
next practice. Instant feedback on the floor-tier tasks changes the shape of the whole night:
the SL stops being a bottleneck on "is this right?" and spends the time on the cadets who are
actually stuck.

Start with three or four `tier: all` tasks on one night. The cost is `ci/solve.sh`, which for a
workspace flag is two lines.

## Training

### 2. A warm-up that grades itself

Open each night with three questions from the previous practice, auto-graded by the `answer`
verifier that already exists. Two minutes, spaced repetition, and it gives the CIC a weekly
number for whether the last lesson actually landed - which is currently unmeasurable.

### 3. A gap ledger

At both review nights and the reassessment, every cadet writes two gaps as testable tasks. That
is already the best artifact the season produces and it currently lives on paper and dies there.
Store them, and surface a cadet's own gaps in `c3t status` and the Section Leader's
`c3t progress`. A gap that resurfaces every night until it is closed is worth ten that were
written down once.

### 4. Suggest the next tier

The platform knows exactly which tiers a cadet clears. A red cadet who has finished every
`all` task for four nights running should be told to try a `grey+` one, and their SL should see
it. Section placement at reassessment then has four months of evidence behind it rather than one
assessment night.

### 5. ~~One night with a real target~~ - built 10 DEC 2026, for most nights of the spring

Most of the spring's labs give every cadet a box of their own, built on this host and
proven before the night.


Every exercise is `profile: none`, so the disposable-KVM CI worker, the image lock and the
solve-and-break harness are all built, tested, and exercised by nothing. Build one exercise with
a real box before December, while it is nobody's emergency. 14 OCT nmap or 12 NOV privesc are
the natural candidates.

### 6. A writeup template in `c3t htb root --notes`

Open the editor pre-filled with the four headings a good writeup has - recon, foothold,
escalation, what I would do differently. Costs one string. Raises the floor of every writeup a
Section Leader has to read.

## The night itself

### 7. ~~A canary login~~ - built 1 DEC 2026

`sudo c3tctl canary` logs in as the demo account at 1500 every day: ssh, the forced command,
the login card, a sign-in link, the browser shell's websocket with a command typed into it,
and the desktop's. A step that fails goes into the brief and onto the dashboard.

It was built the day the browser shell turned out to have been broken for two weeks behind a
page of green checks, each of which asked one component whether it was well. Nothing had used
them in the order a cadet does. This was the cheapest insurance on the list and it was
bought late.

### 8. Attendance reconciliation

A night nobody confirmed currently leaves cadets simply unrecorded, which is not the same as
absent and will read as a gap in November when somebody asks how many nights a cadet missed.
Close the practice at 2359 and mark the unnamed absent, reversibly, with a note saying it was
the platform and not a person.

### 9. `c3t offline`

Print tonight's paper version to the cadet's own terminal. The offline bundles exist for the
Section Leader; the cadet has no way to see one. On a night the API is wobbly but SSH works,
this is the difference between a block and a shrug.

### 10. A help queue

`c3t ask "stuck on task 5, ss shows nothing"` puts the cadet in a queue the Section Leader sees
on their own screen, oldest first. In a room of ten, the quiet cadet who needs help most is the
one least likely to raise a hand.

### 11. Discord, one way

The team already lives there. A bot that posts the brief at 1600, the night's board at 1715 and
the "who is not here" list at 1640 costs a webhook. Do not make it two-way; the range should not
take instructions from a chat client.

## Operations

### 12. ~~Prove a restore, from a command~~ - built 1 DEC 2026

`sudo c3tctl restore --verify` restores the database into a scratch PostgreSQL and counts
every table against counts taken beside the dump, lays the Gitea dump out and has Gitea read
it, and has git check every repository. Both run in containers with no network. `c3tctl
backup` now does it to every snapshot before calling it complete, and `doctor` fails if the
newest has no rehearsal on record.

It was built the day a three-week backup outage was found, and the first thing it did was
show that the written restore procedure named a Gitea command that restores a different kind
of archive. What is left is the part a command cannot do: rebuilding a whole host from
`restore/RESTORE.md` on a spare machine, once.

### 13. `c3tctl runbook`

Print the exact procedure for the five failures that actually happen: the database will not
start, a cadet cannot log in, a target will not come up, disk is full, a plan did not become a
board. It is all in the maintainer's head and some of it is in the XO manual; a command that
prints it at 1700 is worth more than a document nobody opens first.

### 14. Automatic `doctor --network` on the first workspace

The live isolation probes need a cadet workspace to exist, which is why they have never run on
this host outside acceptance. Trigger them once, automatically, when the first workspace of the
evening appears, and put the result in the brief.

### 15. A second pair of eyes on merge authority

Changing `merge_authorities` in `config.yml` is the one change that changes who can change
anything. Make the platform notice when it differs from the last recorded value and put it in
the brief until somebody acknowledges it.

### 16. Rotate the flag secret each semester

`/etc/c3t/secret` derives every flag. It has never been rotated. Rotating between semesters
costs nothing - no live exercise spans the break - and it turns a permanent secret into a
seasonal one.

## The cadet's experience

### 17. Shell completion

`c3t <tab>` should complete commands, and `c3t --exercise <tab>` the numbered exercises. Cheap,
and it is the difference between the CLI feeling like a tool and feeling like a quiz.

### 18. `c3t journal`

A per-cadet notebook in the workspace home that survives every rebuild, with the night's date
and exercise pre-filled. Half of what cadets lose between practices is what they learned and
did not write down.

### 19. Section versus section, visibly

Points already exist per task and per tier. A `c3t leaderboard` showing section totals for the
block - never individual rankings - turns the ladder into something the room can see. The XO
already runs PT that way.

## The content pipeline

### 20. Make the bundle check permanent

Every offline bundle was checked once, by hand, for covering every task id, matching tier
headings, correct point values and ASCII-only. That check should be `make check` and CI, so the
25th exercise cannot merge with a bundle that skips task 9.

### 21. Version the target catalogue

A plan naming `linux-box` gets whatever `linux-box` means today. Pin the catalogue version a
plan was validated against, so changing a box does not silently change a drill somebody wrote
three weeks ago.

### 22. Generate the PE slide from the manifest everywhere

`build.py` already renders the slide from the manifest's `tier: all` tasks when
`C3T_EXERCISE_DIR` points at a checkout. Make that the only path. Two sources for the same text
is a drift that only shows up on the projector, in front of everybody.

## Things deliberately not on this list

- ~~**A web UI for cadets.** They should live in a terminal; that is the training.~~ Decided
  otherwise by the CIC, and built: a browser shell on 14 NOV and a browser desktop on 1 DEC.
  The terminal is still where the work is handed in. Both are views of the same workspace,
  and the desktop exists for the nights the lesson is a GUI.
- **Two-way chat integration.** The range should not take instructions from a chat client.
- **Automatic grading of writeups.** A Section Leader reading a writeup is the point, not a
  cost to optimise away.
- **More target profiles.** The VM and AD paths are already built and unused. Finish or remove
  those before adding a third.
