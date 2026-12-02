# Section Leader Guide: Submitting Your Training

This is the authoring guide for `c3t-lessons`. One file per section per practice date, in
this repository, merged by the XO. A merged plan prints your section's slide **and**
creates your Drill Board on the range.

---

## What you own

You own **1715–1820, your section, every practice day**: thirty-five minutes of your own
drills, then from 1750 the team PE, worked under you. Roughly five cadets, at one skill
level. Nobody else can write those drills, because nobody else knows where your people
actually are.

| Block | Who writes it |
|---|---|
| 1635–1715 main lesson | Champion or the assigned lesson lead |
| **1715–1750 section drills** | **You** |
| 1750–1820 practical exercise, still in your section | Champion / XO — one PE for the whole team, tiered by task |

A common misread of the practice decks: the section slide already has three drills on it, so
it looks like your training has been decided for you. It has not. **The deck is printed from
what you submitted.** The drills currently in there are defaults for the opening cycle —
replace them and the slide changes.

You do not write the PE. It is deliberately one exercise for the whole team so that a cadet
who moves sections in November is measured against a comparable thing. What you decide is how
your section attacks it, and what they need at 1715 to be ready for it at 1750.

---

## The weekly rhythm

1. **Watch your section during the PE.** Who finished, who stalled, who did it but could not
   explain it afterwards. That is your input; the scoreboard is not.
2. **Write next week's drills** — three of them, against the next lesson.
3. **Open a pull request.** The XO reviews and merges. Merged means approved.
4. **Deadline: merged before 1545 on the day.** Boards are created twice — at 0300 the day
   before, and again at 1545 on the day for anything merged since. A plan merged after 1545
   still prints on the slide, but the XO has to run one command to create its board, so do
   not make that the normal case. In practice, submit by the night before.

Your AAR, your award nomination, and your roster confirmation are separate obligations on the
same weekly cycle.

---

## What a good drill looks like

Three drills, thirty-five minutes. That is roughly ten minutes each with slop. The single
most common failure is writing four hours of work and running out of time in drill one.

**A drill is a task with an observable outcome.** "Practise nmap" is not a drill. "Scan the
target three ways and explain which scan the defender's logs would show" is.

Test each one against these:

- **Could a cadet finish it in about ten minutes?** If not, it is homework, not a drill.
- **Can you tell from across the room whether it worked?** You are the verifier. If you have
  to ask them whether they did it, it needs a sharper outcome.
- **Would it be wrong for another section?** This is the important one. If your drill would
  work unchanged for Red *and* for Black, it is pitched at nobody. Black should be chaining,
  automating, or going adversarial. Red should be running exact commands against a known-good
  target and building confidence. Grey builds independence, and Gold combines techniques.
- **Does it feed the PE at 1750?** Section training is the on-ramp. If your drills have
  nothing to do with the night's exercise, you have written a separate lesson.

**One drill per night should be uncomfortable.** If all three are inside what your section can
already do, nobody moved.

### Pitching to your own section

| | Level | Drills should |
|---|---|---|
| Black | Advanced | Chain techniques, automate them, or introduce the next layer entirely |
| Gold | Upper intermediate | Combine techniques, test decisions and handle an unfamiliar variation |
| Grey | Intermediate | Run core techniques independently and explain the evidence |
| Red | Developing | Exact commands, a named target, no ambiguity, build reps |

This is one cumulative ladder: **Red -> Grey -> Gold -> Black**. Everyone trains across the
full discipline, and each higher section meets all lower minimums. THM paths are assignment
labels, not specialties. Vary the technical angle without assigning a permanent specialty.

---

## Your plan file

One file, per section, per practice date:

```
sections/2026-10-14/black.yml
```

Separate files on purpose — four Section Leaders opening four pull requests in the same week
never touch the same file, so you never hit a merge conflict.

Copy `sections/TEMPLATE.yml` and fill it in. `sections/EXAMPLE-black.yml` is a worked example
outside the live date directories; it never counts as a submitted plan until a Section Leader
copies it to a practice date.

```yaml
drills:
  - "Scan the target three ways and say which scan the defender's logs would show"
  - "Write an nmap wrapper that saves -oA output and diffs it against last week"
  - "Find one service nmap fingerprints wrongly, then prove the real version by hand"

focus: "Nmap - what the defender sees"          # optional

notes: "Everyone runs their own scans. Split anyone sharing a screen."   # optional

submitted_by: LeaderA                            # optional

range: true                                     # optional, default true
```

Three drills, each one line, at most 105 characters, plain ASCII. `focus` replaces the topic
in your slide heading when your angle differs from the main lesson's title. `notes` replaces
the standing reminder in the Section leader box on your slide — use it for something specific
to that night. `range` is covered below. Everything except `drills` is optional. `focus`
allows 70 characters, `notes` 180, and `submitted_by` 60. Every field uses plain ASCII. A
duplicate field, unknown field, duplicate plan file, or a date without section training fails
validation.

**Check it before you open the PR:**

```
python3 check.py
```

That is the same validator the pull request runs, so if it passes locally it passes CI -
with one exception: only CI knows the calendar, so a plan filed under a date that is not a
practice night passes here and fails there. It
catches the things that would otherwise be found at 1700 on the day: wrong number of drills,
a line too long for the slide, smart quotes pasted from a document, a filename that is not
one of `black gold grey red`. It also prints the board id each plan will create.

If CI fails on your pull request, the reason is written on the status itself — the field and
what is wrong with it. You do not need the XO to read a log for you.

---

## Submitting it

### The short way: `c3t plan`

You are already logged in to the range every practice night. From your workspace:

```
c3t plan
```

It asks which night, whether you want a box, your three drills and how each one is graded,
a focus line, and a note for the XO. It reads the plan back to you in words, and you confirm.
That is the whole of it: no clone, no branch, no YAML, no git.

Your workspace cannot reach Gitea, and that is deliberate — nothing on a cadet network gets
a route back to the server. So the platform holds what you wrote and opens the pull request
for you from the host, within five minutes. `c3t plan --show` tells you where it got to and
gives you the link.

Writing the plan again before it merges is the ordinary thing to do. It updates the same
pull request rather than opening a second one, so change your mind as often as you like.

**It still goes to the XO.** Nothing here merges anything. Merge is the approval, exactly as
it was.

### The long way, which still works

If you would rather write the file yourself, the pull request workflow you used to submit
your SSH key is unchanged:

```
git checkout -b black-2026-10-14
# edit your section's drills for that date
git commit -am "Black drills for 14OCT Nmap"
git push -u origin black-2026-10-14
```

Open the PR against `main`. The XO reviews and merges. **Merge is the approval** — there is no
separate email. `c3t plan --file plan.yml --date 2026-10-14` is the middle road: your own
YAML, carried over by the platform. It carries your drills, box, focus and notes. It does not
carry `range: false`; for a night off the range, open the pull request yourself.

Notes on the pull request itself:

- One PR per practice date. Do not batch three weeks into one.
- Title it `<section> drills for <date> <topic>`. The XO is reviewing four of these a week.
- If you change your mind after merge, open another PR. Do not edit `main` directly.
- Review a teammate's PR occasionally. Section Leaders catching each other's problems before
  the XO does is the point of doing this in the open.

---

## Your Drill Board

Unless your plan says `range: false`, a merged plan also creates a **Drill Board** on
BFE-Server: an exercise whose three tasks are your three drills, scoped to your section,
open 1715–1820. Its id is on your section slide, and it is always:

```
section-<date>-<your section>          e.g. section-2026-10-14-black
```

Your cadets see the drills with:

```
c3t --exercise board tasks
```

**`board` means your own section's board, today.** There is exactly one per section per
night and it is always the one you want, so nobody types a date. The full id still works,
and so does a number from `c3t exercises` for the team practice.

**You sign off every drill you did not ask the platform to grade.** A drill graded by an
answer or a flag is marked the moment the cadet runs `c3t submit`; the rest wait for you. On
a board with no box, `c3t start` is refused, because there is nothing to start. For the
drills that are yours, the verifier is you, standing in the room:

```
c3t --exercise board progress
c3t --exercise board review
```

`--exercise` goes **before** the command, not after it. `c3t --exercise board review` with
nothing else opens the sign-off screen: pick a cadet, pick a drill, accept or reject, say
what you saw. Every row on every screen has a number, so pressing 2 picks the second one.
Arrows and `j`/`k` move; on the attendance screen `h` and `l` change the status, and from
the default of present one press of `l` is late.

Typed out, for a script or a hurry:

```
c3t --exercise board review a.cadet --task 2 --accept --reason "explained the flags"
```

If you type `c3t review ...` with no `--exercise` on a night that has boards, it is refused
and told to name one. `--exercise board` is the answer, every time. That refusal exists because task ids start at 1 on every instrument,
so an unqualified review would have silently recorded your drill sign-off against the team
PE — accepted, no warning, and wrong.

### Putting a real box on your drills

Name a target in your plan and your board becomes something a cadet can **start**:

```yaml
target: linux-box
drills:
  - "Name every listening port and the version each one claims to be"
  - text: "One of those four banners is not the service behind it. Name what is really on 9001."
    verify: answer
    answers: ["backup agent", "drill-backup-agent", "backup"]
  - text: "Make that service hand you the flag out of root's home directory"
    verify: flag
    where: root-home
```

**Your cadets never get a shell on the box.** They reach it over the network from their own
workspace and nothing else, so a drill is only solvable if some service on the box will hand
the file over. That is why every place in a box's `flag_places` list is one a service can
actually reach, and why the label for each one says how. Write the drill to the route in the
label - "make the backup agent read it for you" - and not to a foothold nobody has.

`sections/TARGETS.yml` in this repository lists every target you may name, what each one is
good for, and where a flag can be hidden on it. At 1715 your cadets run:

```
c3t --exercise board start
c3t --exercise board tasks
```

and get their own copy of that box on their own network, at `172.24.<their index>.20`. It
runs for the length of the block and is cleaned up on its own. One cadet's box is not
another's: they cannot break each other's, and nothing they do to it reaches the range.

### Three ways a drill can be graded

**You sign it off.** The default, and still the right instrument for "explain what you
saw". Nothing beats standing there.

**They answer a question.** You type what a correct answer looks like, and `c3t submit`
compares what the cadet types against it. Up to five accepted answers, capitalisation
ignored unless you ask for exact; extra spaces never matter. This is the one that changes what a board can do:
"name the SUID binary that is not stock" is machine-graded by you typing the answer, and it
needs no box at all. It is also not a pattern or a script — you write the answers, the
platform compares strings — which is exactly why you are allowed to write it.

**They find a flag.** The platform hides a flag that differs for every cadet in whichever
place you chose, and grades `c3t submit` on its own. You pick the place by name from that
box's list: the drill directory where a cadet is told to look, root's home, a user's home,
among the logs. Each one carries a label saying how a cadet reaches it, and every one of them
is reachable - read the label before you choose, and write the drill to what it says. You
never write a path. `c3t plan` then shows
you the exact path it will use and offers to put it in the drill text.

Mix them. A good night is often one you sign off, one answered, one flag.

### When the catalogue has nothing that fits

Say so, in `c3t plan`: the last entry in the box list is **ask for a different box**. Put in
a line about what it should be and any detail that matters, and it goes straight into the
CIC's login banner and stays there until somebody answers it. You will see the answer, and
any note they left, in `c3t plan --show`.

That is better than the two things people do otherwise, which are writing a drill that does
not fit the box they were given, or dropping the idea. Both of those are invisible to the
person who could have built it.

**What you cannot do, and why it is not an oversight.** You pick a target from the list and
a hiding place from that target's list. You cannot name an image, write a Dockerfile, ship
a script, or write a filesystem path. That boundary is the reason none of this needs
anybody's approval: a plan is data all the way down, so there is no version of a bad plan
that runs code on the range.

Three things a board deliberately is not:

- **It is not private.** Task text is not access-controlled anywhere on the platform: any
  cadet who names your board id can read your three drills. What is enforced is grading —
  you can only sign off your own cadets, and only on your own section's board.
- **It is not a machine you designed.** You get one of the boxes in `TARGETS.yml`, as it
  is. Something purpose-built for one night is still a real exercise in `c3t-exercises`,
  an XO merge and a CI cycle. Ask.
- **It is not editable once used.** After the first sign-off the board is frozen; a merged
  change to a plan is refused rather than moving the instrument under a cadet. Fix it before
  1715 or run it the way it is.

Set `range: false` for a whiteboard-only or off-range night. The slide is unchanged either
way, and it needs no XO action.

---

## What happens on the day

Your slide is generated from your file — it is not retyped by anyone, and there is no
separate step where your plan gets copied into the deck. The range builds the deck itself
from the merged `main` of this repository, at 1550 and again at 1705, and publishes it at
`https://172.31.1.2/decks/`. The board is compiled from the same `main` at 1545. So a plan
merged by 1545 is on the slide and on the range; one merged between 1545 and 1705 is on the
slide only, until the XO runs `sudo c3tctl sections --date today`.

Three things follow from that:

- **Submitted plans are marked.** Your slide says `SUBMITTED PLAN` when it came from your
  file, and `DEFAULT - NOT YET SUBMITTED` when it did not. The XO can see who has submitted
  without asking.
- **A missing plan never breaks anything.** The deck falls back to the default drills for
  that section, and those same defaults become its board. So does a malformed file — the build warns loudly and
  carries on rather than taking down the whole run at 1700. That is a safety net, not a plan:
  an unsubmitted section is a section teaching last term's defaults.
- **One bad plan never costs the other three sections their board.** Each is loaded, reported
  and skipped on its own.

If the platform is down entirely at 1715, the block runs off the projector exactly as it
would have before boards existed. Nothing about your night depends on the range being up.

## Where Section Leaders go wrong

- **Writing for the whole team instead of your section.** If it would suit any section, it
  suits none.
- **Three drills that are the same drill.** Vary what is being exercised, not just the target.
- **Overrunning drill one.** Time yourself. Thirty-five minutes goes faster than you think.
- **Submitting late.** An unapproved plan does not run, and improvising in front of your
  section is how a section stops taking the block seriously.
- **Teaching instead of running drills.** The main lesson was the teaching. Your block is
  reps, correction, and pitching to level.
- **Watching instead of circulating.** The cadet who has not started is your job that night,
  and you will only find them by walking around.
- **Signing off the whole section at 1748.** A sign-off you did not watch is worth nothing to
  the reassessment, and the record is the thing that follows a cadet into November.

---

## What is not decided yet

Deliberately open, so nobody builds around a guess:

- What else belongs in the target catalogue. Ten boxes is a start, not an answer; the
  gap you hit while writing a drill is the one worth reporting.
- Whether a drill should be able to check work that is not a flag - a file in the right
  place, a port closed that was open. The mechanism would be a named check with arguments,
  never a script, for the same reason targets are named rather than described.
- Whether a section can substitute its own PE. The mechanism exists; whether it is used is
  the XO's call.
- Whether drill sign-offs feed the reassessment directly, or stay context for your
  nomination.
- What the reassessment does to a section's drill history when cadets move in November.

Raise these with the XO as they come up in practice. The format follows what the training
actually needs.
