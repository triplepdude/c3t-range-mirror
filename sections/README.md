# Section training plans

One file per section per practice date:

    sections/2026-10-14/black.yml

Separate files on purpose — four Section Leaders opening four pull requests in the same week
never touch the same file, so they never conflict.

Start from `TEMPLATE.yml`. Full instructions: `AUTHORING.md`.

A plan may also name a **target** from `TARGETS.yml`, and a drill may ask for a **flag**:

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

Three gradings, and none of them is code. You sign it off; or you type what a correct
answer looks like and the platform compares it; or the platform hides a per-cadet flag in
one of the places `TARGETS.yml` lists for that box. An answered drill needs no box at all.

Easiest by far: run `c3t plan` in your workspace and answer the questions. It reads the
plan back to you, writes this file, and the platform opens the pull request.

You pick a target by name. You never name an image, write a Dockerfile or ship a script,
and there is no way to do any of those from here - which is exactly why naming one needs
nobody's review. `TARGETS.yml` is published from the platform and says what each box is
good for.

A merged plan does two things with the same three drills:

* it prints your section's slide for the 1715 block, and
* unless the plan says `range: false`, it creates your **Drill Board** on BFE-Server —
  the exercise id `section-<date>-<section>`, open 1715–1820, each of its three tasks
  signed off by you or graded by an answer or a flag, whichever the drill asked for.

That is why there is one list and not two: the board and the projector cannot disagree.

    python3 check.py            # validate every plan — do this before you open the PR

The range builds the deck itself from the merged `main` of this repository, at 1550 and again
at 1705, and compiles the boards from it at 1545, so the slide and the board come from the
same merged commit. To see a slide before you open the pull request, from a checkout of the
deck generator:

    C3T_PLAN_DIR=~/c3t-lessons/sections make one DATE=2026-10-14

A plan overrides the default drills for that section. A date with no submitted plan still
builds — the slide falls back to the defaults and is marked `DEFAULT - NOT YET SUBMITTED`
so the XO can see at a glance who has not submitted, and those defaults become the board.
