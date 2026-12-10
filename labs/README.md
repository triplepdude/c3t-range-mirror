# Labs

A spring practice is a lab: **one for the whole team**, opened with `c3t start`, taught from
`c3t lab`, and graded by the range as each answer is handed in. There is no deck. This
directory is where the labs live, and this page is how to write one that holds up.

```
python3 labtools.py                         every lab night, and whether its lab holds up
python3 labtools.py pcap-analysis           one lab, held to its contract
sudo c3tctl lab prove pcap-analysis --from .   stand it up on the range and solve it
sudo c3tctl lab                             on the range: written, proven, staged
```

`labs/range-check/` is the worked example. Read it beside this page.

## What a cadet gets

| They type | They get |
|---|---|
| `c3t lab` | The guide: what tonight is, the scenario, and the commands worth knowing |
| `c3t start` | The evidence at `~/exercises/<practice id>/`, and a box of their own if the lab has one |
| `c3t tasks` | The tasks, easiest first: a **core** everybody finishes, then **stretch** |
| `c3t submit 3 <answer>` | An answer or a flag, graded on the spot |
| `c3t check 9` | A checker run against what they left in their home directory |
| `c3t hint 3` | The hint for task 3. Free, and recorded |

The projector shows the lab task by task: how many of the team have each one, and how many
took its hint.

## What a lab is, on disk

```
labs/<lab>/
  lab.yml       the lab: title, scenario, the guide, the tasks
  files/        evidence every cadet gets, read-only, at ~/exercises/<practice id>/
  target/       a box of the cadet's own: docker-compose.yml and one directory per image
  checks/       the checker behind each task graded by a script
  solve.sh      the solver: works every graded task with the tools in the workspace
  break.sh      known-bad work, which every checker has to refuse
  KEY.md        the lead's sheet: how the night runs, and where it sticks
  build.py      how files/ was made, so it can be made again
```

A lab carries **no date**. `schedule.py` says which night it is on, `c3tctl deploy` binds it
to that date when it stages it, and `c3tctl reschedule` can move the night without anybody
touching the lab.

## lab.yml

| Field | What it is |
|---|---|
| `title` | 8 to 70 characters. What the night is called on every screen |
| `summary` | One line, 20 to 160 characters |
| `syllabus` | Optional. The CIC's line for this lesson, kept so the lab can be held to it |
| `scenario` | One paragraph, 60 to 700 characters. Who the cadet is tonight and what they were handed |
| `objectives` | Three to five lines, each something a cadet can do afterwards |
| `guide` | The teaching, 400 to 12000 characters, in the manuals' markup. See below |
| `tools` | Every program the guide, the hints and the solver run. The image build refuses to finish without one |
| `target` | `profile: none`, or `profile: personal` for a box. Optional `ttl_minutes` (default 130), `hostname` (the service flags are planted in), `network: true` if its image needs the internet to build |
| `opens` | Clock time on the practice night. Default `16:30` |
| `closes_after_days` | Default 6: the lab stays open a week for whoever did not finish in the room |
| `solve_seconds` | How long the solver may take. Default 300, at most 1800 |
| `artifacts` | Optional. Evidence too large for git, each named by `name`, `sha256`, `bytes` and `made_by`. See Evidence |
| `deliverable` | Optional. One line on what a cadet leaves behind. Default: every core task handed in |
| `tasks` | Four to twenty. See below |

### A task

```yaml
- id: 4
  title: Scan your box
  text: >-
    Besides the web server on port 80, your box listens on two more TCP ports. Hand in the
    lower of the two.
  tier: all                 # all is core; stretch is required of nobody
  points: 10                # 5 to 100
  verify: answer            # answer | flag | script | manual
  answers: ['4747']
  hint: nmap scans a thousand ports unless you tell it otherwise. -p- scans every one.
  solution: nmap -p- <box> ; three ports are open, and the middle one is the answer.
```

| `verify` | Needs | How it is graded |
|---|---|---|
| `answer` | `answers`: one to eight accepted answers | Compared with capitals and spacing ignored, unless `answer_exact: true`. The same for every cadet |
| `flag` | `flag_location`: a path inside the box | The runner plants a flag that is different for every cadet. Needs a box |
| `script` | `check: checks/<name>` | The checker runs as the cadet with their home read-only at `/work`. Exit 0 accepts, 1 refuses with the message it printed, anything else is a fault |
| `manual` | nothing | A person signs it off with `c3t review`. Stretch only |

The rules `labtools.py` holds a lab to, and why:

- **The first task is core, and there are at least three core tasks.** "Finished the core"
  is what the board at the front of the room counts.
- **A core task is graded by the range.** A hand-in that waits for a person is how the
  fall's review queue went unread for eighty days.
- **Every graded task has a `solution`.** That line is the lead's key. It is never staged
  where a cadet can read it.
- **No accepted answer of six characters or more appears in the guide, the scenario, a
  task or a hint.** Every cadet reads those.
- **Everything a cadet reads is ASCII.** It is read in a terminal.

Order the tasks easiest first and give each a `title` a person can call across a room.
Write the `text` so it says what to hand in. Write the `hint` so it moves somebody who is
stuck one step, not to the answer.

## The guide

The guide is the lesson. It is what the fall put on forty slides, and a cadet reads it in a
terminal with `c3t lab` or in a browser from **Lab guide**. Write it for the cadet who has
never seen the tool and the one who has used it for a year: each section says what the thing
is and shows the exact command, and the last line of a section can be the detail an
experienced cadet did not know.

It uses the manuals' markup and nothing else:

```
## A heading            ### A smaller one
- a bullet              1. a numbered step
| a | table |           > a callout
`inline code`           **bold**
a fenced block of commands
```

- **A list begins after a blank line.** Prose is wrapped where the column runs out, and a
  wrapped line may begin with `200. `, `- ` or an option like `-Y` without becoming a list.
- **A table row begins and ends with a bar.** A cell too long for its column is wrapped in
  the terminal and a bar inside `code` stays in its cell, so write the explanation the cell
  needs. Three columns is the most an 80-column terminal reads comfortably.
- **A fenced block is printed exactly.** Keep its lines under 76 characters, because the
  terminal will not wrap a command for you.

Every command in it has to work on the range, typed as written. Use example addresses and
file names that are not the lab's answers.

## Evidence

- **Make it yourself.** Evidence is generated by `build.py`, from the standard library and
  `labs/labkit`. Nothing is downloaded and nothing is captured from a real network or a real
  person. A lab about malware ships files that look like malware to a triage tool and do
  nothing when run.
- **Make it again.** `build.py` writes the same bytes every time it runs: seeded random
  numbers, fixed timestamps. The answers in `lab.yml` are taken from what it writes, and the
  proof says so when the two disagree.
- **Invent everybody.** Hosts are in `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24` or
  private ranges; names end in `.example` or `.test`; people do not exist.
- **Keep it small.** A file is 10 MB at most and a lab 60 MB. The evidence is in git.
- **What cannot be small is an artifact.** A memory image is half a gigabyte. Name it in
  `lab.yml` under `artifacts` with its `sha256`, its size in `bytes` and `made_by`, the
  script in the lab that makes it. The range keeps the one copy under
  `/srv/c3t/artifacts/labs/<lab>/`, `sudo c3tctl lab evidence <lab> FILE` puts it there
  after checking it is that exact file, and every cadet's evidence directory gets a link to
  it. A lab whose artifact is not on the range is not proven, and says how to get it.
  `labs/memory-forensics` is the worked example.

`labkit/pcap.py` writes packet captures by hand: real frames, real checksums, a clock that
only moves forward. `tshark` reads everything it writes without a complaint, and a test pins
its output, so change it by adding to it.

## A box

A lab with `profile: personal` gives each cadet a box on their own network. Nobody else can
reach it, and it cannot reach the internet or another cadet.

```yaml
# target/docker-compose.yml
services:
  box:
    image: c3t-exercise/lab-<lab>-box:local     # this exact shape, or the lab is refused
    build: box                                  # target/box/Dockerfile
    hostname: intranet
    mem_limit: 256m
    cpus: 0.5
```

- **Built on the pinned Python image, with no network.** `ARG BASE_IMAGE` then
  `FROM ${BASE_IMAGE}`, and copy your files in. The image is Debian with Python 3.12 and
  nothing else, so write services in the standard library. If the box truly needs a package,
  say `network: true` under `target` and install it in the Dockerfile; that build needs the
  internet and the lab cannot be rebuilt without it.
- **A health check, or it is refused.** The runner waits for a healthy box before it tells a
  cadet theirs is ready. Bind every port, then `open('/tmp/ready', 'w')`, and let the image
  check for that file. Without it a scan begun in the first quarter second sees half the box.
- **Flags arrive after the box starts.** The runner writes each flag to its `flag_location`
  in the service named by `target.hostname` (the first service if you name none), as root,
  once the box is healthy. Read the file when it is asked for, never at start-up. A lab
  with several services plants every flag in that one service.
- **Up to eight services.** They sit at `.20`, `.21` and so on in the cadet's `/24` and
  reach each other by service name. No privileged containers, no host mounts, no published
  ports, no extra capabilities.
- **1 CPU and 1024 MB for the whole box**, across all its services. Everybody's box is up
  at once and the runner's ceiling, 32 CPUs and 32 GB, is for the room. Set `cpus` and
  `mem_limit` on every service: one that says nothing is counted as 1 CPU and 512 MB.
- **`read_only: true` is worth saying.** That service's root filesystem is then read-only
  and it has 128 MB at `/tmp` to write in, so nothing a cadet does to the box outlives a
  restart. A flag is planted wherever its `flag_location` says, so on a read-only service
  put that under `/tmp`, or make it a link there.
- **A box that keeps connections open** sets `disable_nagle_algorithm = True` on its
  handler. Without it every answer on a kept-alive connection waits forty milliseconds,
  and a task that needs three thousand requests takes four minutes instead of fourteen
  seconds.
- **Expect to be scanned.** Twenty cadets run `nmap -p-` at once. Cap sessions and line
  lengths, and time idle connections out.

## A checker

A task with `verify: script` is graded by `checks/<name>`, run with bash when the cadet
types `c3t check N`. It gets thirty seconds, no more than their own network, and:

| | |
|---|---|
| `/work` | the cadet's home directory, read-only. It runs as the cadet |
| `/exercise/checks/` | its own directory, so data it compares against goes beside it |
| `/exercise/files/` | the lab's evidence, as the cadet has it |
| `$C3T_TARGET` | the cadet's box, or empty |
| `/tmp` | 64 MB to work in. Nothing there can be executed |

Exit 0 accepts, exit 1 refuses with whatever it printed, and anything else is reported as
a fault of the range. Three habits:

- **Say what is wrong, in a sentence a cadet can act on.** "The scan does not show every
  open port. -p- scans all 65535." is a refusal. "FAIL" is a trip to the front of the room.
- **Never print back what a cadet's file contains.** Compare, count, and report in your own
  words. A checker that echoes its input can be handed a link to a file the cadet may not
  read.
- **Take a regular file or nothing.** `[ -f "$f" ] && [ ! -L "$f" ]` before you read it.

The manifest and the key are not in the checker's view at all, so a checker cannot leak an
answer it was never shown. Keep it that way: an expected value a checker needs is a digest
in `checks/`, not the value.

## The solver, and the proof

`solve.sh` works the lab the way a cadet does. It is run inside a real workspace as an
ordinary account, with:

| | |
|---|---|
| `$C3T_FILES` | the evidence directory |
| `$C3T_TARGET` | the box's address, or empty |
| `answer N VALUE` | hand in VALUE for task N |
| `$HOME` | where a checked task's work goes, exactly where the checker will look |

Its standard input is empty, so a command in it that reads standard input (ssh does) reads
nothing and not the rest of the solver.

It has to **find** every answer with the tools in the workspace. A solver that echoes the
answers proves nothing and will be found the first time the evidence is rebuilt.
`break.sh` runs after it and leaves the mistake each checked task is about, which every
checker then has to refuse cleanly.

```
sudo c3tctl lab prove <lab> --from .       rehearse from your checkout; nothing is recorded
sudo c3tctl lab prove <lab> --from . --keep    leave a failed proof standing to look at
sudo c3tctl lab prove --clean <lab>        and take it down again
```

A proof stages the lab under a name of its own, starts it on the real runner for the demo
account, runs `solve.sh`, and hands each answer to the grader a cadet's answer meets. It
writes nothing to the database. It will not run during a practice. Run it three times
before you call a lab done: a box that is ready one time in five is not ready.

## Shipping one

1. `python3 labtools.py <lab>` says it holds up.
2. `sudo c3tctl lab prove <lab> --from .` solves it, three times.
3. `python3 deploy/workspace/lessontools.py --write` if the lab names a tool no lab or
   lesson named before. If the image does not have it, add its package to
   `deploy/workspace/Dockerfile`.
4. `make test`, commit, push.
5. `sudo c3tctl upgrade --from .` installs it, builds its box and proves it on the range.
   From then `sudo c3tctl lab` shows it as proven, and it is staged at 0300 the night before.

A lab night that is not on the calendar yet:
`python3 practices.py add 30MAR --topic "Cloud" --kind lab --id sp27-cloud --lab cloud`.
