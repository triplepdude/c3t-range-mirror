# BFE-Server: where it stands

Written 13 SEP 2026, eight days before the first content practice. Every number in this
document was read off the live host, not remembered.

## The headline

**The machine is in better shape than the people are, and that gap is the whole risk.**

The platform is healthy: ten of ten health checks pass, all six containers are up, ten timers
are scheduled and none have failed, CI is testing commits on its two-minute cadence, disk is at
18 percent of 501 GB, and 199 tests pass. Twenty-four exercises are approved and out of draft,
the 21 SEP night is staged, and every practical exercise now carries a grading key that also
works on paper.

Against that: **twelve of twenty-seven rostered cadets cannot log in**, because they have never
submitted a key. Two of those twelve are Section Leaders - `a.leadera` for black and
`k.leaderd` for red - which means **half the team has no Section Leader account**, and the
1715 block, the attendance confirm and every PE sign-off for two sections currently have nobody
who can perform them. Nothing I can build moves that number. It is eight days of chasing
people, and it is the only thing on this page that will actually decide whether 21 SEP works.

The second risk is quieter and longer: one person understands this system end to end, and that
person graduates.

## The 21 SEP critical path

| # | Must be true by 1750 on 21 SEP | State |
|---|---|---|
| 1 | The exercise is approved, out of draft and staged | **Done.** Staged at 05:14 today |
| 2 | The Section Leader has the grading key | **Done.** `offline/README.md`, twelve tasks with expected answers |
| 3 | Cadets can log in | **12 of 27 cannot.** No key submitted |
| 4 | Black and red have a Section Leader account | **Neither does.** `a.leadera`, `k.leaderd` |
| 5 | The platform is up and isolated | **Up.** Run `doctor --network` once a workspace exists |
| 6 | Attendance opens at 1620 | **Done.** Window seeded, screen works |
| 7 | A cadet with no key can still work | **Done.** Demo account is on, one command |
| 8 | The night survives the range being down | **Done.** Paper version exists for all 24 nights |

Rows 3 and 4 are the whole risk. Rows 1, 2, 7 and 8 were the work of today.

## What is genuinely well built

Saying this plainly because the findings below are easier to act on if the baseline is clear.

- **The approval model.** Nothing reaches the range except by merge, the three repositories are
  ordered by blast radius, and self-approval is impossible at every privilege level. This is the
  single best decision in the system and everything else leans on it.
- **Isolation by construction.** Per-cadet networks, a firewall chain rebuilt from scratch on
  every reap so no permission outlives its instance, and the force-shell that makes every login
  attendance evidence. The properties are enforced in code rather than asserted in comments.
- **Per-account flags.** A flag is derived from uid, exercise and task, so a copied flag is
  refused before a human sees it. Cheating is not policed; it is made not to work.
- **The brief.** One computation behind the login banner, `c3tctl brief` and the menu, with
  every source optional so a slow Gitea still leaves a usable list at 1700.
- **Failure honesty throughout.** `deploy` refuses a commit without a green check rather than
  guessing. The runner refuses new instances below 15 percent disk. `demo disable` says what it
  did not do. The system consistently prefers a loud refusal to a quiet approximation.

## Findings, ranked by what they cost

### 1. Twelve cadets and two Section Leaders have no account - eight days out

The cost is the night. A section whose leader cannot log in cannot take attendance, cannot run a
Drill Board and cannot sign off a PE, and six black and five red cadets cannot start the
exercise at all.

The smallest fix is not technical. It is a name-by-name chase this week, with the demo account
as the fallback so nobody sits out on the night. The demo account is now one command, which is
why it was worth changing today.

### 2. One person holds the whole system

Everything else here is recoverable. This is not. If you are unavailable for two weeks in
October, the range keeps running on its timers until something needs a decision, and then it
stops.

The smallest fix is three habits, starting this week: the XO runs `c3tctl doctor` and merges at
least one pull request themselves every week; somebody other than you restores a backup once
this semester; and the four manuals stay true, because a manual describing last month's platform
is worse than none. `restore/RESTORE.md` in the public repository is now the rebuild procedure
and the platform rewrites it weekly so it cannot drift.

### 3. No backup has ever been restored

Four snapshots exist and the newest is from today. Nobody has proven one restores. A backup
nobody has restored is a belief.

The smallest fix is one afternoon: restore the newest dump into a scratch database and check the
row counts against `restore/summary.json`, which now records them every week for exactly this.

**Closed 1 DEC 2026, and it mattered.** Backups had been failing since 15 NOV: one `gitea
dump` died on a transient SQLite journal, left half a zip behind, and every later run refused
to start because the file existed. The brief showed `c3t-backup.service failed` for three
weeks. Fixing that led straight here. `sudo c3tctl restore --verify` now restores the
database and Gitea into scratch containers with no network, `c3tctl backup` does it to every
snapshot before calling it complete, and both surviving snapshots have been restored. The
written procedure was wrong in three places and has been rewritten around the commands the
rehearsal runs. Still open: nobody has rebuilt a whole host from `restore/RESTORE.md`.

### 4. `doctor --network` has never been able to run

The live isolation probes need at least one cadet workspace to exist, and no cadet has logged in
since the last teardown. So the isolation properties are proven by design and by unit tests, but
have not been proven live on this host since the acceptance pass.

The smallest fix: after the first cadet logs in on 21 SEP, run `sudo c3tctl doctor --network`
once. Do it before 1750, not after.

**Closed 1 DEC 2026.** The probes no longer need a cadet to be logged in, they pass on this
host, and `c3tctl canary` runs them at 1500 every day as its last step. A failure is in the
brief and on the dashboard as "Cadets are not provably separated from each other".

### 5. Two exercise nights carry a prerequisite that cannot be improvised

20 OCT needs the DVWA image pulled in advance; 24 NOV needs a disk image and a memory capture
prepared days ahead. Both now say so in their own README, and both offline bundles say which
tasks to declare deferred rather than faking. But a Section Leader who reads it at 1745 on the
night has already lost.

The smallest fix: put both on the calendar now, a week ahead of each date.

### 6. The exercise CI path is heavier than the exercises need

Every exercise currently uses `target.profile: none` with manual verification, which CI
short-circuits. The disposable-KVM worker, the image lock and the solve-and-break harness are
all built and tested and none of them is exercised by a single real exercise. That is not waste
- it is what makes adding a real target safe later - but it means the most complex subsystem in
the tree is the least proven in practice.

The smallest fix: build one exercise with a real target and a flag before the end of the
semester, so that path has been walked once while it is nobody's emergency.

### 7. The public rebuild seed cannot push yet

`c3tctl offsite` writes and commits the seed, and the timer is installed but deliberately not
enabled, because it would fail every Sunday until GitHub has the deploy key. The public half of
the key is at `/etc/c3t/github-key.pub`.

The smallest fix: add it as a deploy key with write access, then
`sudo systemctl enable --now c3t-offsite.timer`.

## Complexity: is this over-built?

About 21,800 lines of Python: 3,800 host, 3,600 application, 1,200 runner, 1,200 Gitea tooling,
7,200 content and decks, 2,600 tests. For forty cadets and one semester that is a lot, and the
honest answer is **mostly no, with three exceptions.**

Most of the volume is buying a property that is genuinely wanted and that has no cheaper
implementation. Per-cadet networks are not complexity for its own sake; they are the reason a
cadet cannot reach another cadet's box. The three-repository split is not ceremony; it is the
difference between a training plan causing a YAML parse and an exercise running code.

**The three things most worth deleting:**

1. **The AD lab and VM tooling** (`deploy/ad/`, the libvirt range, the golden-image path). No
   exercise on the 25-date calendar uses a VM. Deleting it removes a whole class of failure -
   an earlier audit found the libvirt range isolated such that guests have no route back to the
   cadet networks, and the runner reports a shut-off VM as live. Cost of deleting: the AD night
   becomes impossible without rebuilding it, and 20 NOV and 12 NOV would both be better with a
   Windows target. **Recommendation: keep, but fix or disable the two known defects before any
   exercise depends on it.**
2. **The read-only dashboard** (`deploy/app/web.py`, its templates and its second database
   role). Cadets work in a terminal all night. The dashboard's real user is you, for `/season`.
   Cost of deleting: the CIC loses the one view built for the CIC's actual job.
   **Recommendation: keep. It is small and it serves the role with the least other tooling.**
3. **The THM percentage tracking.** A number a cadet types in about a third-party platform,
   with no verification possible. It costs a command, a table, a report column and a menu entry
   to record something nobody can check. Cost of deleting: you lose a rough pacing signal.
   **Recommendation: this is the one I would actually cut.**

**What looks complicated and is the minimum for what it buys:** the firewall rebuild-from-scratch
on every reap; the identity ledger with permanent indices; the refusal to deploy a commit without
a green check from the platform account specifically; the `atomic_write`-everywhere discipline.
Each of those is two or three times longer than the naive version and each one is the reason a
specific class of failure cannot happen.

**Where it is too simple and will break under a real semester:** attendance has no reconciliation
for a night nobody confirmed - unnamed cadets simply stay unrecorded rather than being marked
absent. That will bite in November when somebody asks how many nights a cadet missed.

## The bus problem

If you are unavailable for two weeks:

- The timers keep everything running: roster syncs, backups, reaping, staging tomorrow at 0300.
- Practices keep happening. Every night has a paper version now, and that was not true this
  morning.
- What stops: merges. No plan becomes a Drill Board, no new cadet gets an account, no exercise
  changes. Within one week the range is a read-only museum of the last thing you merged.

The smallest set of changes that fixes it, in order of value:

1. The XO merges something every week, starting now, so the first time is not the emergency.
2. One other person - a coach - on the merge allowlist actually uses it once.
3. A restore is proven by somebody who is not you.
4. The four manuals stay current. They are prose in the repository and `make manuals` rebuilds
   them, so a change to what somebody must do shows up in a diff as a change to the sentence
   that says so.

Items 1 to 3 are three hours of somebody else's time, total. They are worth more than anything
else on this page.
