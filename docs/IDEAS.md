# Ideas for the range

A working list, roughly ranked within each section by value for the effort. Written 13 SEP
2026 against the platform as it stands: 26 practices seeded, 24 exercises approved, every
night manual-verified with no target, and `restore/`, the four manuals and the offline
bundles all in place.

Nothing here is committed to. It is a list to argue with, and things should leave it by being
built or by being struck out with a reason.

## Unfinished, and ready to pick up

### 0. Video clips for the seven lessons that still have none

Fourteen of twenty-one lessons carry YouTube clips; these seven do not: burp-suite,
digital-forensics, file-analysis, networking, priv-esc, reverse-engineering, vpn-config.
Only two of them teach again this semester, digital-forensics on 24 NOV and vpn-config on
01 DEC, so the other five are archived decks and can wait.

They were left bare on purpose on 14 NOV. YouTube's bot check began refusing this host at
01:20 that morning: watch pages returned the check page rather than video metadata, so
`embed=true` could not be confirmed, and caption downloads returned "Sign in to confirm
you're not a bot". The rule that produced these decks is that no clip is written whose
captions nobody has read, and a clip that cannot be confirmed playable is worse than none,
so the work stopped rather than guess. Do not reach for cookies, a proxy, a mirror front end
or yt-dlp impersonation to get around it; wait for the block to lift and try once.

To finish: follow the Videos section of `content/SCHEMA.md` and copy the shape of the entries
in `content/rf-basics.py`. Two or three clips a lesson, each at most six minutes, every id
verified `embed=true` in that same run, every cut read in the captions and starting and
ending on a sentence. Then `make posters`, commit the cached frames, and rebuild.

Three candidates are already verified as embeddable and need only captions, cuts and the
write: `8v4moossLXo` (Tib3rius, Base64) and `NU4YXPA41uw` (dist67, CyberChef) for the two
encoding concepts still bare, and `TWEXCYQKyDc` (Computerphile, steganography) for
file-analysis. The helpers in the session scratchpad serialise YouTube calls twelve seconds
apart, which is what kept the first blocking incident from recurring all night; whatever
replaces them should do the same.

## The single cheapest big win

### 1. Machine-verified flags with no target at all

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

### 5. One night with a real target

Every exercise is `profile: none`, so the disposable-KVM CI worker, the image lock and the
solve-and-break harness are all built, tested, and exercised by nothing. Build one exercise with
a real box before December, while it is nobody's emergency. 14 OCT nmap or 12 NOV privesc are
the natural candidates.

### 6. A writeup template in `c3t htb root --notes`

Open the editor pre-filled with the four headings a good writeup has - recon, foothold,
escalation, what I would do differently. Costs one string. Raises the floor of every writeup a
Section Leader has to read.

## The night itself

### 7. A canary login

One account that logs in every evening at 1500 from a timer, runs `c3t status`, and fails loudly
if anything in the chain is broken - sshd, the force-shell, the API, the runner, the workspace
image. Every component the first cadet touches at 1620, exercised three hours earlier by a
machine. This is the cheapest insurance on the list.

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

### 12. Prove a restore, from a command

`c3tctl restore --verify <snapshot>` restores into a scratch database, diffs the row counts
against the snapshot's own manifest, and throws it away. A backup nobody has restored is a
belief, and the thing that stops people rehearsing a restore is that it feels dangerous. Make it
one command that cannot touch production.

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

- **A web UI for cadets.** They should live in a terminal; that is the training.
- **Two-way chat integration.** The range should not take instructions from a chat client.
- **Automatic grading of writeups.** A Section Leader reading a writeup is the point, not a
  cost to optimise away.
- **More target profiles.** The VM and AD paths are already built and unused. Finish or remove
  those before adding a third.
