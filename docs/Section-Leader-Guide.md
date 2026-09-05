# Section Leader Guide: Submitting Your Training

The section plan format below is validated by `make check`. The separate BFE-Server
exercise format covers the team PE. Section Leaders own the drills that prepare their people.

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
4. **Deadline: the XO needs it before 1715 on the day.** In practice, submit by the night
   before. An unapproved plan does not run, and you will be teaching something improvised in
   front of five people who deserve better.

Your AAR, your award nomination, and your roster confirmation are separate obligations on the
same weekly cycle — see the playbook in the repository README.

---

## What a good drill looks like

Three drills, thirty-five minutes. That is roughly ten minutes each with slop. The single
most common failure is writing four hours of work and running out of time in drill one.

**A drill is a task with an observable outcome.** "Practise nmap" is not a drill. "Scan the
target three ways and explain which scan the defender's logs would show" is.

Test each one against these:

- **Could a cadet finish it in about ten minutes?** If not, it is homework, not a drill.
- **Can you tell from across the room whether it worked?** If you have to ask them, it needs
  a sharper outcome.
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

## Your plan file

One file, per section, per practice date:

```
sections/2026-10-14/black.yml
```

Separate files on purpose — four Section Leaders opening four pull requests in the same week
never touch the same file, so you never hit a merge conflict.

Copy `sections/TEMPLATE.yml` and fill it in:

`sections/EXAMPLE-black.yml` is a worked example outside the live date directories. It never
counts as a submitted plan until a Section Leader copies and submits it for a practice date.

```yaml
drills:
  - "Scan the target three ways and say which scan the defender's logs would show"
  - "Write an nmap wrapper that saves -oA output and diffs it against last week"
  - "Find one service nmap fingerprints wrongly, then prove the real version by hand"

focus: "Nmap - what the defender sees"          # optional

notes: "Everyone runs their own scans. Split anyone sharing a screen."   # optional

submitted_by: LeaderA                            # optional
```

Three drills, each one line, at most 105 characters, plain ASCII. `focus` replaces the topic
in your slide heading when your angle differs from the main lesson's title. `notes` replaces
the standing reminder in the Section leader box on your slide — use it for something specific
to that night. Everything except `drills` is optional. `focus` allows 70 characters, `notes`
180, and `submitted_by` 60. Every field uses plain ASCII. A duplicate field, unknown field,
duplicate plan file, or a date without section training fails validation.

**Check it before you open the PR:**

```
make check                     # validates every plan and tells you exactly what is wrong
make one DATE=2026-10-14       # build that date's deck and look at your slide
```

`make check` catches the things that would otherwise be found at 1700 on the day: wrong number
of drills, a line too long for the slide, smart quotes pasted from a document, a date that is
not a practice day, a filename that is not one of `black gold grey red`.

### What happens on the day

The XO runs `git pull` and rebuilds. Your slide is generated from your file — it is not
retyped by anyone, and there is no separate step where your plan gets copied into the deck.

Two things follow from that:

- **Submitted plans are marked.** Your slide says `SUBMITTED PLAN` when it came from your
  file, and `DEFAULT - NOT YET SUBMITTED` when it did not. The XO can see who has submitted
  without asking.
- **A missing plan never breaks the build.** The deck falls back to the default drills for
  that section. So does a malformed file — the build warns loudly and carries on rather than
  taking down the whole run at 1700. That is a safety net, not a plan: an unsubmitted section
  is a section teaching last term's defaults.

### This will grow

Right now a plan is three drills and two optional lines, because that is what the slide can
show. When BFE-Server can host section-specific targets, plans will likely gain a target and a
completion check.

**Do not wait for that.** A drill written as one clear sentence today survives the format
change. If you want something the current format cannot express — your own target, a file to
hand out, a scored check — write it in the pull request description and talk to the XO. That is
how the format learns what it needs to support.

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

---

## What is not decided yet

Deliberately open, so nobody builds around a guess:

- Whether section drills eventually get their own targets on BFE-Server, or stay as tasks run
  against the team PE environment.
- Whether drill completion is tracked at all, or stays a Section Leader's judgement.
- Whether a section can substitute its own PE. The mechanism will exist; whether it is used is
  the XO's call.
- What the reassessment does to a section's drill history when cadets move in November.

Raise these with the XO as they come up in practice. The format follows what the training
actually needs.
