# c3t-lessons

Section training plans for the 1715-1820 block. This is the Section Leaders' repository.

## The three repositories

BFE-Server reads these three and nothing else. They are ordered by what somebody with write
access to them can cause.

| Repository | Holds | A push runs | A merge changes |
|---|---|---|---|
| `c3t-roster` | who exists, and their public keys | a YAML parse and `ssh-keygen -l` | who can log in to the range at all |
| `c3t-lessons` | section training plans | a YAML parse, and nothing else | tonight's slides and tonight's Drill Boards |
| `c3t-exercises` | runnable targets and verifiers | a full build and solve/break run inside a sealed, disposable VM | what cadets attack, once an operator deploys it |

Nothing reaches the range without a merge authority merging it. `main` is protected in all
three: no direct push, no force push, and CI must pass on that exact commit. Administrator
override is switched off, so there is no way round it.

The merge authorities are the CIC, the XO and the three coaches. No approval is recorded;
the merge is the decision. Everybody else, every cadet, can open a pull request here and
cannot land it, so one of those five reading it and merging it is the second pair of eyes on
every change. Repository admin, which is the power to rewrite this rule, is narrower still:
the CIC and the coaches.

Sign in at **https://172.31.1.2/git/** from the EECSNet VPN. Your laptop has to trust the range
certificate before git will clone anything, and the password git asks for is your Gitea one
rather than the first-login password from your handout. Both are covered once, under **Before
your first clone** in
[c3t-roster's README](https://172.31.1.2/git/c3t/c3t-roster#before-your-first-clone). Everybody
clones that repository first to submit a public key, so deal with it there.

## What this repository does to the system

One file, `sections/<date>/<section>.yml`, holds three drills. Once it is merged, those
same three strings are used twice:

- **On the projector.** The deck build prints them on your section's slide and stamps it
  `SUBMITTED PLAN`. With no merged plan the slide falls back to the default drills from that
  night's lesson and is stamped `DEFAULT - NOT YET SUBMITTED`.
- **On the range.** `c3tctl sections` compiles them into your section's Drill Board: one
  practice row and its drills, open 1715 to 1750 rather than the team's 1630 to 1820. A plan
  that names no `target:` is database-only and every drill is signed off by you; a plan that
  names one from `sections/TARGETS.yml` is staged, your cadets get that box on their own /24,
  and a drill may be `verify: answer` or `verify: flag` instead. Your cadets read them with
  `c3t --exercise section-<date>-<section> tasks`, and you sign each one off yourself with
  `c3t --exercise section-<date>-<section> review <uid> --task N --accept --reason "..."`.
  Both flags are required; a decision without a reason is refused before it is sent.

**Nothing you write here executes.** A push causes a YAML parse and no more: no build, no
container, no virtual machine. A merged plan that names a `target:` does start a container,
but not one you described - you chose a name from `sections/TARGETS.yml` and every byte of the
image, the limits and the flag path comes from the platform's own catalogue. You pick from a
list; you never describe a machine. That is exactly why every Section Leader has write access
here and nobody has it on `c3t-exercises`.

Two things worth knowing before you rely on a change:

- A malformed plan does not break the build. That section falls back to its defaults, a
  warning goes to stderr, and the other three sections are unaffected.
- A Drill Board that already carries a signed-off drill is frozen. Merging a changed plan
  will not rewrite it. Version the instrument instead.

## What is automatic, and what is not

Nothing on this platform opens a pull request, and nothing merges one.

| Step | Who does it | When |
|---|---|---|
| write the plan, commit, push | **you** | when you sit down to it |
| open the pull request | **you**, in the web interface | it never happens by itself |
| run the check | the platform | within two minutes of the push |
| merge | **a merge authority**: CIC, XO or a coach | never automatic |
| compile the merged plan into that night's board | the platform | 1545 |
| put the drills on your section's slide | the deck build | when somebody builds the deck |

If a plan is merged after 1545 the board is not built, and an operator has to run
`sudo c3tctl sections --date today`. The full timer list is in
[c3t-roster's README](https://172.31.1.2/git/c3t/c3t-roster#what-runs-without-you).

## Submitting a plan

Clone it once:

```sh
git clone https://172.31.1.2/git/c3t/c3t-lessons.git ~/c3t-lessons
```

Then, for each week:

```sh
cd ~/c3t-lessons
git switch main && git pull
git switch -c black-2026-10-14

mkdir -p sections/2026-10-14
cp sections/TEMPLATE.yml sections/2026-10-14/black.yml
$EDITOR sections/2026-10-14/black.yml

python3 check.py                      # the same validator CI and the host run
git add sections/2026-10-14/black.yml
git commit -m "Black section drills for 14 OCT"
git push -u origin black-2026-10-14
```

**Then open the pull request.** The push above uploads your branch and stops there; opening
the pull request is what puts the plan in front of a merge authority, and nothing does it
for you. Follow the link git prints, or go straight to the compare page and press New Pull
Request:

```
https://172.31.1.2/git/c3t/c3t-lessons/compare/main...black-2026-10-14
```

CI parses it within two minutes and reports `c3t/exercise`. Nothing after that is automatic:
no job opens pull requests and no job merges them. A merge authority reviews and merges, and from that
moment the plan is tonight's slide and tonight's board.

`check.py` is the validator itself, copied in here so you can fail fast rather than wait on
CI. It enforces exactly three drills, at most 105 printable ASCII characters each, a `focus`
of at most 70, `notes` of at most 180, and rejects placeholder text such as TODO or TBD. A
draft line that reaches the deck is read aloud to the whole team before anyone notices it.

Set `range: false` in the plan for a whiteboard-only night. The slide is unaffected; only the
board is skipped.

## Where your plan shows up, and when

Merge it and then do nothing. The range and the projector both come off the same merged
`main`, on their own, and you do not build anything or send anybody a file.

| | When | Where it comes from |
|---|---|---|
| Your Drill Board | 1545, and 0300 the night before | `c3t-sections.timer` |
| Your slide | 1550, and again at 1705 | `c3t-decks.timer` |

**The slides are on the web.** Every practice deck is published at
**<https://172.31.1.2/decks/>** as soon as it is built, so the projector, your phone and a
cadet who missed the night all read the same file. Your drills and your name are on your
section's slide; the accepted answers for a graded drill are **not** in the deck and never
leave the range.

The second deck run at 1705 is the one that saves you. Merge at 1650 on the day and your
slide is still rebuilt before the 1715 block. Merge later than that and ask an operator for
`sudo c3tctl deck --date today`, which takes a few seconds.

If you want the file on your own machine anyway - a projector with no network, say - download
it from `/decks/`. Building it yourself needs the programme repository and is a fallback, not
the route:

```sh
git -C ~/c3t-range pull                                 # generator, lesson content, calendar
git -C ~/c3t-lessons pull                               # every plan merged since the last build
cd ~/c3t-range
C3T_PLAN_DIR=~/c3t-lessons/sections make one DATE=2026-10-14
```

Both pulls matter, and they are different remotes. The first is the programme repository on
GitHub and brings the lesson content and any schedule change. The second is this repository
and brings the merged plans. `sections/` on the GitHub side holds only `TEMPLATE.yml`,
`EXAMPLE-black.yml` and `TARGETS.yml`, which are the files this repository was seeded from; a
real plan does not go there.

## Where to look when something is wrong

| Symptom | Where |
|---|---|
| you pushed and nothing happened | a push is not a submission. Open the pull request |
| the pull request will not go green | the `c3t/exercise` check on the pull request itself |
| the slide shows defaults | was it merged before 1550? Ask an operator for `sudo c3tctl deck --date today` |
| `c3t start` on the board is a 409 | your plan names no `target:`, so there is nothing to start. Use `c3t --exercise <id> tasks` |
| the board is missing entirely | `sudo c3tctl sections --date <date>` on the host, and read what it says |
| `/decks/` times out from a cadet workspace | it will. A workspace reaches the internet and nothing on this campus, this host included. Open it from your own laptop on the VPN |
