# Section Leader Guide: Submitting Your Training

This is the authoring guide for `c3t-lessons`. One file per section per practice date, in
this repository, merged by the XO. A merged plan prints your section's slide **and**
creates your Drill Board on the range.

---

## What you own

You own **1715–1750, your section, every practice day**. That is thirty-five minutes, roughly
five cadets, at one skill level. Nobody else can write it, because nobody else knows where
your people actually are.

| Block | Who writes it |
|---|---|
| 1635–1715 main lesson | Champion or the assigned lesson lead |
| **1715–1750 section training** | **You** |
| 1750–1820 practical exercise | Champion / XO — one PE for the whole team, tiered by task |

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

That is the same validator the pull request runs, so if it passes locally it passes CI. It
catches the things that would otherwise be found at 1700 on the day: wrong number of drills,
a line too long for the slide, smart quotes pasted from a document, a filename that is not
one of `black gold grey red`. It also prints the board id each plan will create.

If CI fails on your pull request, the reason is written on the status itself — the field and
what is wrong with it. You do not need the XO to read a log for you.

---

## Submitting it

Same pull request workflow you used to submit your SSH key. If that worked, this works.

```
git checkout -b black-2026-10-14
# edit your section's drills for that date
git commit -am "Black drills for 14OCT Nmap"
git push -u origin black-2026-10-14
```

Open the PR against `main`. The XO reviews and merges. **Merge is the approval** — there is no
separate email.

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
open 1715–1750. Its id is on your section slide, and it is always:

```
section-<date>-<your section>          e.g. section-2026-10-14-black
```

Your cadets see the drills with:

```
c3t --exercise section-2026-10-14-black tasks
```

**You sign each drill off.** Nothing on a board is machine-graded — there is no target to
start, no flag to submit and no checker to run. `c3t start` on a board is refused, and that
is the design, not a gap. The verifier is you, standing in the room:

```
c3t --exercise section-2026-10-14-black progress --section black
c3t --exercise section-2026-10-14-black review c25smith --task 2 --accept --reason "explained the flags"
```

`--exercise` goes **before** the command, not after it. Set a shell variable at 1714 and stop
thinking about it:

```
B=section-2026-10-14-black
c3t --exercise $B review c25smith --task 2 --accept --reason "explained the flags"
```

If you type `c3t review ...` with no `--exercise` on a night that has boards, it is refused
and told to name one. That refusal exists because task ids start at 1 on every instrument,
so an unqualified review would have silently recorded your drill sign-off against the team
PE — accepted, no warning, and wrong.

Three things a board deliberately is not:

- **It is not private.** Task text is not access-controlled anywhere on the platform: any
  cadet who names your board id can read your three drills. What is enforced is grading —
  you can only sign off your own cadets, and only on your own section's board.
- **It is not a target.** Your section does not get its own box at 1715 this way. If you need
  one, that is a real exercise in `c3t-exercises`, an XO merge and a CI cycle. Ask.
- **It is not editable once used.** After the first sign-off the board is frozen; a merged
  change to a plan is refused rather than moving the instrument under a cadet. Fix it before
  1715 or run it the way it is.

Set `range: false` for a whiteboard-only or off-range night. The slide is unchanged either
way, and it needs no XO action.

---

## What happens on the day

Your slide is generated from your file — it is not retyped by anyone, and there is no
separate step where your plan gets copied into the deck. The XO builds the deck against a
clone of this repository (`C3T_PLAN_DIR=.../c3t-lessons/sections make ...`), so the slide
and the board come from the same merged commit.

Three things follow from that:

- **Submitted plans are marked.** Your slide says `SUBMITTED PLAN` when it came from your
  file, and `DEFAULT - NOT YET SUBMITTED` when it did not. The XO can see who has submitted
  without asking.
- **A missing plan never breaks anything.** The deck falls back to the default drills for
  that section and no board is created. So does a malformed file — the build warns loudly and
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

- Whether a drill can name its own target, so a board becomes something a cadet can start.
  This is the next thing to ask for if you want it, and it is a real piece of work.
- Whether a section can substitute its own PE. The mechanism exists; whether it is used is
  the XO's call.
- Whether drill sign-offs feed the reassessment directly, or stay context for your
  nomination.
- What the reassessment does to a section's drill history when cadets move in November.

Raise these with the XO as they come up in practice. The format follows what the training
actually needs.
