# c3t-exercises

Runnable targets and the verifiers that grade them. This repository is for things that run.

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

**The spring's team labs are not in this repository.** From 5 JAN 2027 the lab the whole
team works on a practice night is part of the platform itself. It is installed with the
platform by the CIC or the XO, and the range solves it from end to end before any cadet
sees it. What belongs here is unchanged: a runnable target a Section Leader builds for
their own section's Drill Board, and the fall's exercises.

Sign in at **https://172.31.1.2/git/** from the EECSNet VPN. Your laptop has to trust the range
certificate before git will clone anything, and the password git asks for is your Gitea one
rather than the first-login password from your handout. Both are covered once, under **Before
your first clone** in
[c3t-roster's README](https://172.31.1.2/git/c3t/c3t-roster#before-your-first-clone). Everybody
clones that repository first to submit a public key, so deal with it there.

## What this repository does to the system

**A pull request here is executed.** That is the whole difference between this repository and
the other two, and it is why write access is a real capability rather than a convenience.

Opening one ships your exact commit into a disposable KVM worker: a fresh overlay over a
read-only sealed base, boxed by a network filter that permits DHCP and host-initiated SSH and
drops everything else. Inside it the platform builds your target, runs `ci/solve.sh` and
checks that the verifier accepts the result, then runs `ci/break.sh` and checks that it
rejects that one. The worker holds no credential and cannot reach Gitea, the API, the campus
network or the internet. What leaves it is a result file and, for an exercise that builds
images, an archive of the exact images it tested. Nothing else.

The harness comes from the installed platform, never from your pull request, so a changed
checker cannot redefine what passing means. Builds run with no network and the build context
must sit inside the exercise directory.

A merge is still not a deployment. `c3tctl deploy --date <date>` fetches the merged commit,
refuses unless that exact commit carries a success status posted by the platform account,
re-reads the local CI receipt, re-hashes the tested image archive and loads those exact image
IDs. It never rebuilds a Dockerfile or pulls a tag after approval. Files are staged read-only,
and reusing an exercise id with different files is refused.

## What is automatic, and what is not

Nothing on this platform opens a pull request, nothing merges one, and a merge is not a
deployment.

| Step | Who does it | When |
|---|---|---|
| author the exercise, commit, push | **you** | when you sit down to it |
| open the pull request | **you**, in the web interface | it never happens by itself |
| build and solve it in a sealed worker | the platform | picked up within two minutes, minutes to run |
| merge | **a merge authority**: CIC, XO or a coach | never automatic |
| stage it on the range | **an operator**, `sudo c3tctl deploy --date <date>` | the nightly timer only does tomorrow |

That last row is the one that catches people. A merged exercise is approved, not deployed, and
cadets cannot start it until somebody stages it. The full timer list is in
[c3t-roster's README](https://172.31.1.2/git/c3t/c3t-roster#what-runs-without-you).

## Starting an exercise

Export the authoritative task text rather than retyping it, so the deck and the range cannot
drift:

```sh
cd ~/c3t-range
make export                                     # writes out/range/exercises/<date-slug>/
cp -r "out/range/exercises/2026-10-14-nmap" ~/c3t-exercises/exercises/
```

Those exports start `draft: true` and deliberately cannot deploy. Supply what the platform
will not invent: the target, the verifier, `ci/solve.sh`, `ci/break.sh` for anything with an
automated checker, and the offline assets needed to run the night without BFE-Server. Then
set `draft: false`.

```sh
cd ~/c3t-exercises
git switch -c nmap-2026-10-14
git add exercises/2026-10-14-nmap ci/images.lock
git commit -m "Nmap practical exercise for 14 OCT"
git push -u origin nmap-2026-10-14
```

**Then open the pull request.** The push above uploads your branch and stops there; opening
the pull request is what sends the commit to the worker, and nothing on the platform does it
for you. Follow the link git prints, or go straight to the compare page and press New Pull
Request:

```
https://172.31.1.2/git/c3t/c3t-exercises/compare/main...nmap-2026-10-14
```

The worker picks it up within two minutes; a run takes several, since it ships the workspace
image in. Read the result on the pull request. Nothing after that is automatic: no job opens
pull requests and no job merges them, and a merge is still not a deployment.

## The rules that will actually bite you

- **A root `ci/images.lock` is required** - at the top of the repository beside `exercises/`,
  not inside your exercise's own `ci/` directory, which is where `solve.sh` and `break.sh` go.
  One immutable `image@sha256:...` per line. An exercise with no prebuilt image still needs
  the file, empty. Every digest in it must already be in
  `/etc/c3t/ci-images.lock`, which only an operator can add to; CI never pulls a reference a
  pull request chose.
- **Built target images must use the `c3t-exercise/` namespace.** Imported ones use digests.
- **A failure message on the pull request is deliberately opaque.** A worker log can contain
  the intended solve path, so the detail stays on the host. Ask the platform owner for
  `journalctl -u c3t-ci` and the job's `worker.log`.
- **Blobs over 10 MB are rejected at push time.** Keep large artifacts outside git and
  reference them by SHA-256.
- **Manual tasks stay human judgements.** CI never claims to have graded one.
- **VM targets** need an operator-supplied golden image named with its verified digest, and
  the same golden has to exist inside the CI worker. Ask before writing one.
- Do not add Actions workflows or a runner to this repository. They are not part of the trust
  boundary, and the host ignores them.

Keep the task text in step with the deck:

```sh
cd ~/c3t-range
python3 export_lessons.py --verify ~/c3t-exercises/exercises
```

It checks every practical exercise in the deck, so expect a FAIL line for each date nobody
has authored yet. Only the lines naming your own exercise matter.

## Section plans are not exercises

Three drills, a slide and a Drill Board belong in `c3t-lessons`, whose CI is a YAML parse and
whose write access every Section Leader already has. Nothing in this repository is needed for
the 1715 block, and that includes a block with a box on it: a plan may name a target by key
from `sections/TARGETS.yml`, and everything about that box - the image, the limits, where a
flag is planted - comes from the platform's own catalogue rather than from anything a Section
Leader wrote. Adding a box to that catalogue is a change to the platform repository, not a
pull request here.

What belongs here is the other thing: the night's Practice Exercise, with its own tasks,
tiers, points and verifiers, built and solved inside a sealed disposable VM before anybody
can deploy it.

## Where to look when something is wrong

| Symptom | Where |
|---|---|
| you pushed and nothing happened | a push is not a submission. Open the pull request |
| CI says "Validation failed" and no more | by design. Ask for `journalctl -u c3t-ci -n 50` on the host |
| the check never appears | `systemctl list-timers c3t-ci.timer`; the broker runs every two minutes |
| merged, but cadets cannot start it | it still needs `sudo c3tctl deploy --date <date>` |
| deploy refuses the commit | the status must be on that exact SHA and posted by the platform account |
