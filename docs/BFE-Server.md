# BFE-Server — Design and Build Specification

**BitsForEveryone · AY27 Fall · `bitsforeveryone` · 172.31.1.2**

Implementation clarifications confirmed on 5 September 2026:

- BFE-Server runs Ubuntu 22.04.5 LTS. The existing disk remains sufficient; no second volume is assumed.
- Sections are a cumulative skill ladder: Red → Grey → Gold → Black. `grey+` includes Grey,
  Gold and Black; `gold+` includes Gold and Black. Everyone trains across the full skill set.
- Only XO, CIC and platform-owner roles receive host shells. Section Leaders remain in Kali workspaces.
- Demo reserves index 26. An internal, same-host Docker service network uses `172.21.0.0/24`;
  it requires no EECSNet address assignment or VLAN change.
- The dashboard uses the private IP only and a self-signed TLS certificate. Gitea is served
  at `https://172.31.1.2/git/` through a small additional proxy container.
- Automated Gitea CI runs through a trusted controller and a separate local KVM worker,
  subject to host resource checks. Approved main commits promote the exact tested images.
- The persistent AD lab reserves `172.22.0.10` for its DC and `.11`/`.12` for Linux members.
  Its DNS domain and NetBIOS name remain explicit deployment inputs.

These clarifications take precedence over conflicting examples below. The executable
installation and remaining host acceptance checks are in [`deploy/README.md`](../deploy/README.md).

**How to read this, as of 1 December 2026.** This began as the design the platform was built
from, and the reasoning in it is the reason to keep it. Where it describes how the platform
works - identity, the workspace, the network, verification, the commands, the dashboard,
deployment - it was reconciled with the code on 1 DEC 2026 and is meant to be true. Sections
headed *September 2026 plan* are kept as they were written, because the reasoning still
holds, and their details may not. For what to type, the role manuals are the reference:
`c3t howto`, or `https://172.31.1.2/handbook`.

**The spring is different, and section 24 is where it is written down.** From 5 JAN 2027 a
practice is taught on the range, as one lab for the whole team, and not from a deck. The
calendar can be changed with one command, a lab is proven on this range before any cadet
sees it, and a lab has two tiers where the fall had four. Sections 1 to 23 describe the
platform those things run on and are still true of it.

This document plus the AY27 practice decks are sufficient to build the platform. The decks
supply the content of every exercise; this document supplies the schema, the architecture,
and the build order. Where the two overlap, the deck is authoritative for *what* cadets do
and this document is authoritative for *how the server runs it*.

---

## The platform at a glance

![BFE-Server architecture](architecture.svg)

Read it top to bottom: a person, what they are allowed to author, what that reaches, and
what it may touch. The diagram is drawn from the deployment source in
[`deploy/`](../deploy/), not from the prose below it, so where a detail here and a detail
there disagree, the diagram follows the code.

---

## 1. Purpose

One server that runs the 1750–1820 Practical Exercise block for every practice day of the
academic year, and in doing so produces two records automatically:

1. **Attendance** — who was present at practice.
2. **Completion** — who finished the day's tasks, which ones, and when.

Today both are a Section Leader's memory. The C3T concept of operations already requires
Section Leaders to report accountability to the XO at 1630 and to verify task completion.
This platform removes the clerical burden from both while leaving the Section Leader
accountable for the result.

### Design principles

1. **Terminal-first, no web CTF platform.** Cadets work from an SSH session on their team
   laptop. The interface is a command called `c3t`. There is no scoreboard website to log
   into and no second set of credentials: the browser pages that exist - a dashboard and,
   since December 2026, each cadet's own shell and desktop - open from a single-use link
   that command prints.
2. **The team laptop is the only machine that touches the range.** Ubuntu or Kali, SSH,
   done. The cadet-issued laptop is never required for the PE block. This is a deliberate
   reinforcement of the two-laptop rule briefed on 21 SEP.
3. **The exercise is data, not code.** A Section Leader writes a YAML file and a few shell
   scripts. They do not touch the platform to add a night's exercise.
4. **Every task has a machine-checkable definition where one is possible, and an honest
   human check where it is not.**
5. **Isolation by default.** No cadet can see another cadet's instance. No target can reach
   the campus network.
6. **Degrade gracefully.** If the server is down at 1750, practice still happens.

### Explicit non-goals

- This is not a graded academic system. It is a training log. Anti-cheat is proportionate,
  not absolute.
- It does not replace Hack The Box or TryHackMe. Those are externally hosted and remain an
  individual asynchronous requirement. Keeping that boundary clean prevents the server
  becoming a dumping ground.
- It is not a public service. Nothing here is reachable from the internet.

### Why not CTFd or a similar platform

A web CTF platform optimises for a two-day competition with hundreds of strangers. This is a
year-long training programme with roughly twenty-five known people, four skill tiers, and a
requirement to log attendance. The mismatch shows up in three places: attendance is not a
concept a CTF platform has; skill-tiered task gating fights its data model; and the browser
is the wrong place to be when the lesson is Linux CLI. What we give up is a polished
scoreboard, and section 17 covers how that is replaced.

---

## 2. Baseline — what the server already is

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

Verified state as of the current tryout season:

| Property | Value |
|---|---|
| Platform | VMware guest, Ubuntu, hostname `bitsforeveryone`, `172.31.1.2`. Competition name **BFE-Server**. |
| CPU | 32 vCPU, Intel Xeon Gold 5117 @ 2.00 GHz (Skylake-SP) |
| RAM | 128 GiB installed, ~126 GiB usable |
| Storage | Single 512 GB disk; `ubuntu-vg/ubuntu-lv` = 508.95 GB, filesystem 501 G, **VG free space 0** |
| Nested virtualisation | **Available** — `/dev/kvm` present, VMX exposed on all vCPUs |
| Already installed | Docker + containerd, libvirt/KVM, LXD (snap), OpenSSH |
| Starting state | The tryout stack and its `proxmox` VM are **torn down before this build begins**. Assume a clean host with Docker, libvirt and sshd, and nothing else listening. |
| GPU | None |

### Hardware asks

**Storage: no additional disk is required.** See section 3 for the full budget. With the
Windows/AD lab replaced by Samba (section 12), projected steady-state usage is around 200 GB
against 501 GB available, with a worst-case ceiling near 360 GB. The existing volume is
sufficient for the academic year.

The zero free extents in the volume group still mean there is no *quota isolation* between
services — one runaway image can fill `/` and take down every container and VM at once. That
is solved with ext4 quotas rather than hardware; section 3 covers it.

**Optional — a 250 GB second volume.** Only worth requesting if you build out a large
forensics image library beyond the four scenarios budgeted. Not on the critical path.

**Optional — one consumer GPU passed through.** Without it, hashcat is CPU-only and runs
roughly three orders of magnitude slower than a single modern GPU. That is adequate for
teaching modes, masks and rules on 20 NOV, and useless for real work. Worth asking for on
training-value grounds, but nothing in this design depends on it.

### Before anything else

The prior tryout stack is retired first, so the build starts from a clean host. Confirm that is
actually true rather than assuming it:

```bash
sudo docker ps -a            # expect empty
sudo virsh list --all        # expect empty; the old `proxmox` VM is reclaimed
sudo ss -tulpn               # expect sshd only
```

Reclaiming the tryout containers and the `proxmox` VM returns roughly 30 GB, which the budget
in section 3 does not count — treat it as extra headroom rather than spending it.

Two host-level items to fix once, before any service goes up:

- **`ufw` does not protect published Docker ports.** Docker writes its own iptables rules and
  a `0.0.0.0` publish goes straight through the host firewall. Filtering happens in the
  `DOCKER-USER` chain, or containers bind to `127.0.0.1` in their compose files. The only
  services that may publish beyond loopback are sshd and the dashboard.
- **`unattended-upgrades` stays on for the host and must be off in every target image.** A
  silently patched target breaks a lesson mid-practice and is a miserable thing to debug at
  1800.

---

## 3. Storage budget and quotas

### The numbers

**Measured, 1 DEC 2026, after a full semester:** 137 GB used of 501. Docker images are 55 GB
of that and its build cache 17. The things that hold records are small: every cadet home
together is 1 GB, the database 70 MB, Gitea 13 MB, the published decks 133 MB, and both
backup snapshots 17 MB.

The table below is the estimate this was planned against in September, for twenty-five
accounts and twenty exercise nights. It is kept because the reasoning under it still holds;
the range has since grown to 46 account slots, an 11 GiB quota and a desktop in every
workspace, and the measured line above is the one to plan from. "Ceiling" is every quota
simultaneously maxed; "steady state" is what was expected on `df`.

| Component | Ceiling | Steady state |
|---|---:|---:|
| Current usage (OS, Docker, tryout stack) | 33 GB | 33 GB |
| Container base + target images, 20 exercises | 25 GB | 25 GB |
| Running instance writable layers, 25 concurrent | 8 GB | 3 GB |
| Workspaces, 25 × 4 GB quota | 100 GB | 15 GB |
| Linux golden qcow2 images (3) | 25 GB | 25 GB |
| VM overlays | 20 GB | 10 GB |
| Samba AD lab (DC + 2 Linux members) | 15 GB | 15 GB |
| Forensics images and pcaps (4 scenarios) | 50 GB | 30 GB |
| Wordlists — rockyou + SecLists only | 10 GB | 5 GB |
| Gitea + PostgreSQL | 20 GB | 10 GB |
| Uploaded artifacts | 5 GB | 2 GB |
| Logs (auditd, sshd verbose, journald), rotated | 20 GB | 10 GB |
| On-host backups, two weekly snapshots | 2 GB | 1 GB |
| Docker build cache, pruned weekly | 20 GB | 10 GB |
| **Total** | **371 GB** | **203 GB** |

The per-user quota has since been raised to **11 GiB** (10 soft), because a cadet who hits
quota halfway through a forensics exercise is a real cost and the disk has the room. With 34
accounts on the roster the quotas alone could now ask for 374 GB, so the ceiling no longer
fits and is not meant to: the 15%-free guard, not the quota, is what protects the disk.

**The existing disk is enough.** A semester of real use took 137 GB of 501.

### The four things that actually blow this budget

Every one of these is a discipline problem, not a capacity problem:

1. **Binaries committed to git.** A 4 GB forensics image committed to the exercise repo is
   4 GB forever, in the history, in every clone, on every Section Leader's laptop. Large
   artifacts live in `/srv/c3t/artifacts/` and the repo references them by path and SHA-256.
   Enforce it with a pre-receive hook rejecting any blob over 10 MB.
2. **Per-cadet copies of large read-only files.** Forensics images and pcaps are stored once,
   mounted read-only into every workspace that needs them. Twenty-five copies of an 8 GB disk image
   is 200 GB and there is no reason for it to ever happen.
3. **Orphaned instances.** The reap timer is not optional. Test that it actually destroys
   overlays and container layers, not just the running container.
4. **Docker build cache.** `c3tctl prune` clears build cache older than a week and untags
   superseded workspace images, from `c3t-prune.timer` at 0430 on Sundays. Do not reach for
   `docker system prune -af` here: it also removes every image no container is using, which
   includes staged targets and the rollback workspace images.

### Quotas without new hardware

ext4 user quotas on `/` cap each account at 11 GiB (10 soft) and 500,000 inodes. This is the
single highest-value guard because cadet home directories are the most likely runaway.
Bootstrap enables the quota and roster sync sets each account's from `quota_soft_kib` and
`quota_hard_kib` in `config.yml`, which amounts to:

```bash
sudo setquota -u a.cadet 10485760 11534336 400000 500000 /   # 10 GiB soft, 11 GiB hard
```

Two service accounts are capped the same way, so neither can take the whole disk: hand-ins
at 24 GiB and Gitea at 10.

This works because each workspace container runs as the cadet's own host UID against a
bind-mounted home — one more reason to map UIDs that way rather than running every container
as the same user.

Then add two cheap guards:

- A monitoring timer that alerts the platform owner below 20% free.
- `c3t start` refuses to spawn below 15% free and tells the cadet to contact the platform
  owner; the reason is in the runner's log and in `c3tctl monitor`. Better to lose one
  night's PE than to fill the disk mid-practice and corrupt the database.

---

## 4. The shape of the platform

```
                     Practice room LAN  /  EECSNet VPN (remote)
                                     │
                                     ▼
                        ┌──────────────────────────┐
   team laptop  ssh ───▶│  sshd :22                │
   (Ubuntu/Kali)        │  cadet accounts,         │
                        │  ForceCommand c3t-shell  │
                        └────────────┬─────────────┘
                                     │ docker exec
                                     ▼
                        ┌──────────────────────────┐        ┌──────────────┐
                        │ per-cadet workspace       │◀──────▶│  c3t-api     │
                        │ container (persistent     │  HTTP  │  (FastAPI)   │
                        │ home, tools, `c3t` CLI)   │  +token└──────┬───────┘
                        └────────────┬──────────────┘               │
                                     │ isolated /24                 ▼
                                     ▼                        ┌──────────────┐
                        ┌──────────────────────────┐          │ PostgreSQL   │
                        │ tonight's target(s):     │          │ attendance,  │
                        │ personal container,      │          │ submissions, │
                        │ shared container, or     │          │ notes        │
                        │ libvirt VM from overlay  │          └──────────────┘
                        └──────────────────────────┘
                                     ▲
                                     │ deploys from
                        ┌──────────────────────────┐
                        │ Gitea: c3t-exercises repo│  ← runnable targets; XO approves
                        │ one directory per date   │    by merging. Section plans go to
                        │                          │    c3t-lessons, a separate queue.
                        └──────────────────────────┘
```

Four moving parts:

- **`c3t-shell`** — the login shell for cadet accounts. Records the session, then drops the
  cadet into their **Kali Linux** workspace container. They never get a shell on the host.
- **`c3t`** — the CLI inside the workspace. Everything a cadet or Section Leader does.
- **`c3t-api`** — the daemon holding all state. Postgres behind it.
- **`c3tctl`** — the admin CLI on the host, run by the XO or the server owner.

---

## 5. Identity and access

### Accounts

One Unix account per cadet on the host, named `firstinitial.lastname` (e.g. `l.sabetta`).
Section membership is a Unix group: `c3t-black`, `c3t-gold`, `c3t-grey`, `c3t-red`. Staff are
in `c3t-staff` and additionally in `c3t-sl` if they are a Section Leader.

Section assignment lives in `roster.yml`. Roster sync derives the Unix group, the database
row and a `section_history` entry from it, so the November reassessment is a roster pull
request and not a `gpasswd` run: a group changed by hand is put back within five minutes.

### SSH keys, managed in git

Password authentication is disabled outright. Public keys live in the `c3t-roster` repo:

```
c3t-roster/
  roster.yml
  keys/
    l.sabetta.pub
    a.leadera.pub
    ...
```

`roster.yml`:

```yaml
# Indices are permanent and drive network allocation (section 13). 1-20 and 27-46 are
# cadets, 21-25 the visitor slots, 26 the shared demo account.
# Never reuse an index within an academic year, even after someone departs.
cadets:
  - user: l.sabetta
    index: 1
    name: "SABETTA, Leonardo"
    section: black
    roles: [xo]
  - user: a.leadera
    index: 2
    name: "LEADERA, A."
    section: black
    roles: [section_leader]
  - user: r.leaderd
    index: 3
    name: "LEADERD, R."
    section: red
    roles: [section_leader]

visitors:
  - user: visitor01
    index: 21
    enabled: false
  - user: visitor02
    index: 22
    enabled: false
  # ... through visitor05 / index 25
```

A cadet submits a key by opening a pull request against this repo. The XO merges. A systemd
path unit watching the checkout re-renders `/etc/ssh/authorized_keys.d/<user>` and syncs
group membership. This is deliberate: it makes the 10 NOV Git lesson describe a workflow the
team is already living in, and it gives every roster change an audit trail with an approver.

sshd configuration:

```
Match Group c3t-users
    AuthorizedKeysFile /etc/ssh/authorized_keys.d/%u
    AllowTcpForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTunnel no
    PermitUserRC no

Match Group c3t-users,!c3t-admin
    ForceCommand /usr/local/bin/c3t-shell
    DisableForwarding yes
```

That is the heart of `deploy/host/sshd.conf`, which is the file to trust. Only members of
`c3t-admin` - the XO, the CIC and the platform owner - fall outside the forced command and get
a host shell. Section Leaders are force-shelled into their workspace like every cadet.

### The workspace shell is Kali, and so is the desktop

Since 1 DEC 2026 a workspace is a desktop as well as a shell. `c3t desktop` prints a sign-in
link and the cadet's own XFCE session opens in a browser tab, with Firefox, Burp, Wireshark
and Ghidra on the panel; `c3t console` does the same for the shell alone. TigerVNC serves the
session to the loopback inside the workspace, noVNC bridges it on the workspace address, and
the edge is the only thing the firewall lets open that port. A workspace gets 3 GB, two CPUs
and 2048 processes; an idle desktop measures about 310 MB.

Two contracts hold the image to the lessons. Every command a slide shows is listed in
`deploy/workspace/lesson-commands.txt`, generated from the lessons, and the image build stops
if one does not resolve. And the build refuses a desktop that would open on a dialog or a
black screen. Both exist because of what was found by looking: twenty-nine commands on slides
that the image did not have, `gdb` and `wg` among them.

Every cadet's workspace container runs **Kali Linux** (`kalilinux/kali-rolling` plus the
metapackage set the exercises need).

BFE-Server should not be a different environment from the one cadets compete in. Their team
laptops run Ubuntu or Kali; every HTB box, every CTF, and CPTC itself assume a Kali-shaped
toolbox. A bare base image would turn half of every practical exercise into `apt install`,
building muscle memory for a toolchain nobody uses again.

```dockerfile
FROM kalilinux/kali-rolling
RUN apt-get update && apt-get install -y --no-install-recommends \
      kali-linux-headless \
      python3 python3-pip golang-go \
      tmux vim nano git curl wget jq \
    && rm -rf /var/lib/apt/lists/*
```

Practical notes:

- `kali-linux-headless` is still the base metapackage. The desktop is added piece by piece
  (XFCE, TigerVNC, noVNC, Firefox, Burp, Wireshark, Ghidra) rather than through
  `kali-desktop-xfce`, which brings a screen locker that these passwordless accounts could
  never unlock. Every command a lesson shows is installed in this image, and the build fails
  if one is missing.
- **Pin the base image by digest and rebuild it deliberately**, on a schedule you control.
  Kali rolling moves fast, and an unannounced tool version change on a practice night is the
  same failure mode as patching a target mid-block.
- Cadets get a persistent home; the rest of the container is disposable. `c3t reset` rebuilds
  the container and keeps the home.
- One image, one container per account. The layers are shared, so the disk cost is the image
  once, each cadet's home, and whatever a cadet installs into their container's writable
  layer, which is capped at 10 GiB and discarded at 0005 every night.

### The demo account

One shared account, `demo`, exists permanently and is not tied to a person.

It solves a specific failure that would otherwise happen on the first night and again every time
someone joins: a cadet whose key has not been merged yet cannot log in, so they sit out the
practical exercise waiting on admin. That is the worst possible first impression of the
platform. `demo` means nobody is ever blocked on paperwork.

- Key: the platform's own keypair, made once in `/etc/c3t/demo-key` and reused. Its private
  half is published as `keys/demo-key` in `c3t-roster`, so a cadet fetches it themselves.
- Switch: `sudo c3tctl demo enable|disable|status`. It takes effect at once, and who turned
  it on is recorded and sits in the brief for as long as it is on.
- Workspace: same Kali image as everyone, wiped at 0005 every night by `c3t-demo-reset.timer`.
- Attendance: `demo` sessions are recorded but never count as anyone's attendance. A cadet on
  `demo` is marked present by their Section Leader by name.
- Submissions: accepted so the cadet can work, and attributed to `demo` rather than to a
  person. Nothing done on `demo` reaches anyone's record.
- `c3t status` on `demo` says so plainly, so nobody mistakes it for their own account.

It is also the account to demo from on a projector, which is why it is named that.

### Client machines

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

Cadets reach BFE-Server from one of two setups, and the platform must not care which:

**A cadet laptop running the team VM.** A Debian build published on the team's Teams page,
with EECSNet wired in: the VM only reaches the internet when the VPN is up. It allows split
usage — schoolwork on the host, C3T work in the VM — so a cadet needs to carry one machine.

**A dedicated team laptop** running Ubuntu or Kali directly.

Both are just an SSH client, so nothing in the design depends on the choice. The practical
consequence is only for onboarding: cadets on the VM should install it before 10 SEP, and
`ssh-keygen` runs inside the VM, not on the Windows host.

### Visitor accounts

Five slots — `visitor01` through `visitor05`, indices 21–25 — are created at build time and
left **disabled with no key installed**. Pre-creating them matters: a visiting cadet, a
prospective member sitting in, or an outside instructor who wants to follow along should cost
one command at 1625, not an account-provisioning exercise while thirty people wait.

```bash
c3tctl visitor enable visitor01 \
    --name "SMITH, J. (USNA exchange)" \
    --section gold \
    --generate \
    --expires 2026-10-15 \
    --approval immediate
```

`--generate` makes a key pair for a guest who has none; `--key FILE` and `--key-text` take
one they already have. Without `--approval immediate` the command follows `visitor_approval`
in `config.yml`, and this range is set to `pr`: it then only opens a roster pull request,
and the visitor cannot log in until somebody merges it.

Enabling assigns a section, so the visitor lands in a tier and sees a coherent task list
rather than an empty one. A timer disables the account and wipes its workspace on the expiry
date; `c3tctl visitor list` shows what is live.

Visitors carry the role `guest`, which has three effects that keep your data honest:

- Attendance is recorded but reported separately, so section headcounts stay accurate.
- They are excluded from section standings, award nominations, and the reassessment export.
- Their submissions are retained — a visitor's results are legitimately interesting, they
  just must not contaminate the baseline a cadet is measured against.

If the 23 NOV guest instructor wants a hands-on segment, this is the mechanism. That deck is
otherwise host-and-admin only.

**Spring upgrade path:** replace `authorized_keys` with an SSH certificate authority, signing
short-lived certs whose principals encode the section. It removes the key-distribution step
entirely and makes revocation instant. Not worth the complexity for the fall build.

### Remote access

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

BFE-Server sits inside EECSNet, which provides a supported Cisco VPN. Cadets working from the
barracks connect with that client and then reach `172.31.1.2` exactly as they would from the
practice room. Onboarding on 10 SEP is SSH keys only — there is no BFE-specific VPN setup for
a cadet to get wrong.

Confirm during the build that the VPN routes to `172.31.1.2`. If it does not, that is a
conversation with EECS rather than something to engineer around.

---

## 6. A practice night, end to end

This is the acceptance criterion for the whole build. From the cadet's team laptop:

```
$ ssh l.sabetta@172.31.1.2

  C3T RANGE — Mon 21 SEP 2026
  Networking · Lead: LeaderB · Section: BLACK

  Attendance window 1620-1820. Your login is on the draft roster (1631); your SL confirms it.
  Tonight's PE: Recon a Box From the Shell Out — 6 tasks, 0 complete.

  `c3t start` to spin up your target.   `c3t help` for everything else.

l.sabetta@ws-l.sabetta:~$ c3t start
  Starting your instance... ready.
  Target: 172.24.2.20   (yours alone; destroyed at 2000)
  Tier: BLACK — all 6 tasks required.

l.sabetta@ws-l.sabetta:~$ c3t tasks
  #  T      Task                                                    Status
  1  ALL    Report your user, groups, cwd and OS version             -
  2  ALL    List human accounts with awk on /etc/passwd              -
  3  GOLD+  Find every SUID binary and world-writable dir            -
  4  GOLD+  List listening sockets, mark loopback-only               -
  5  GREY+  Banner grab two services with curl and nc                -
  6  BLACK  Single script that runs all of the above                 -

l.sabetta@ws-l.sabetta:~$ c3t submit 1 flag{c3t_9f2a71c04b8ee3d1}
  Task 1 complete (1754). 1/6.

l.sabetta@ws-l.sabetta:~$ c3t check 4
  Running verifier against 172.24.2.20 ... PASS
  Task 4 complete (1806). 4/6.

l.sabetta@ws-l.sabetta:~$ c3t notes
  [opens $EDITOR; saved as your deliverable for tonight]

l.sabetta@ws-l.sabetta:~$ c3t status
  4/6 complete.
```

Meanwhile the Section Leader, at 1635:

```
$ c3t roster
  BLACK — 21 SEP 2026, window 1630-1820
  PRESENT (draft, from login records)
    a.leadera 1629   l.sabetta 1631   j.smith 1633   ...
  NOT SEEN
    d.cadet         e.cadet
  Confirm with: c3t roster confirm [--absent USER] [--excused USER "reason"]

$ c3t roster confirm --excused d.cadet "SAMI" --absent e.cadet
  BLACK roster confirmed by a.leadera at 1637. Reported to XO.
```

And at the end of the week:

```
$ c3t report --week
  ... attendance, per-task completion by cadet, who is behind,
      median time-to-first-task, ready to paste into the AAR
```

---

## 7. Attendance model

**A login is a draft, not a record.** `c3t-shell` writes an `attendance_event` on every
authenticated session inside the practice window on a scheduled practice date. That produces
the draft roster. It is not attendance until a Section Leader confirms it.

This matters and should not be optimised away. An automatic mark-present is trivially gamed
from the barracks and, worse, it quietly removes the Section Leader's actual responsibility.
The tool exists to delete the clerical work — writing names on paper — not the accountability.

Recorded per event: cadet, timestamp, source IP, SSH key fingerprint, session ID.

Source IP is recorded as evidence, not as a status. The network cannot tell you where a cadet
is sitting, and the record should not pretend otherwise. The Section Leader is in the room and
knows — which is the whole reason confirmation is a human act.

Final statuses: `present`, `late`, `absent`, `excused`. `excused` carries a reason string. The XO's
weekly report aggregates by section.

---

## 8. Completion and verification model

Five verification types. Every task in every exercise declares exactly one.

### `flag` — per-cadet, unshareable

The flag planted in a cadet's instance is derived, not fixed:

```
flag{c3t_<first 16 hex of HMAC-SHA256(server_secret, cadet_uid + ":" + exercise_id + ":" + task_id)>}
```

Cadet A's flag is rejected for cadet B, and the rejection is logged. This makes flag-sharing
fail silently and naturally rather than requiring a policy about it. The server secret lives
in `/etc/c3t/secret`, mode 0640 and owned `root:10001` so the API's own uid can read it,
inside a root-only `/etc/c3t`.

### `answer` — a typed answer

`c3t submit <n> <answer>`. The task lists the answers it accepts, and the platform compares
strings, ignoring case and spacing unless the task asks for an exact match. This is what a
Section Leader's drill uses when the answer is a word and not a flag on a box.

### `script` — server-side verifier

For tasks with no flag to find, especially defensive ones. A script in the exercise
directory runs in a disposable, unprivileged checker container that the runner starts on the
cadet's own /24 at `.30` - every capability dropped, a read-only root, the cadet's own uid,
and thirty seconds to finish:

```bash
#!/usr/bin/env bash
# tasks/04-listening-sockets/check.sh
# env: C3T_CADET, C3T_TASK, C3T_TARGET, C3T_WORKDIR
set -euo pipefail
# Cadet must have identified the loopback-only service and written it to their report
grep -qiE '3306.*(loopback|127\.0\.0\.1)' "$C3T_WORKDIR/report.txt" || {
    echo "report.txt does not identify the loopback-only MySQL listener"; exit 1; }
echo "loopback-only listener correctly identified"
```

Exit 0 passes; stdout is stored as evidence. Verifiers must be idempotent and must finish in
under 30 seconds.

### `artifact` — cadet submits a file

`c3t upload 6 recon.sh`. The file is hashed, stored under `/srv/c3t/artifacts/`, and
optionally passed to a checker script. Used for scripts, pcaps, and written reports.

### `manual` — Section Leader judgement

For anything genuinely subjective — "write a half page summary of your method as if handing
off to a teammate". `c3t review <cadet>` shows the SL the artifact and lets them mark it.
Roughly one task per exercise should be `manual`. Resist the temptation to automate these;
a task worth judging is worth a Section Leader reading.

### Tiering

Each task declares `tier`, one of `all`, `gold+`, `grey+`, `black`. A cadet's **tier minimum**
is the set of tasks required of their section. The decks already order PE tasks so task 1 is
achievable by a Red cadet and the last task stretches a Black cadet; the `tier` field simply
records that ordering so completion reporting is fair. Nothing prevents a Red cadet from
attempting and completing a Black task, and doing so should be visible in the report — it is
exactly the signal the November reassessment wants.

---

## 9. Asynchronous tracking: HTB and THM

The 1750–1820 block is only half of what the team owes. The other half is asynchronous: a
Hack The Box machine per section per window - five windows this season, the first six weeks
long and the rest one to two - and a TryHackMe path with a rising
target percentage. Both live on platforms C3T does not control, and today both are tracked by
a Section Leader asking people how they are getting on.

The range cannot verify HTB or THM directly — there is no API access to lean on, and building
scrapers against someone else's platform is a maintenance liability with a short half-life.
So the design is deliberately modest: **cadets self-report, the report is cheap to make and
visible to everyone, and the Section Leader spot-checks.**

That is worth doing anyway, because the value is not enforcement. It is that the XO and the
CIC can see, on one page, who is moving and who has quietly stalled — three weeks before the
reassessment rather than during it.

### What a cadet does

```
l.sabetta@ws-l.sabetta:~$ c3t htb
  Window 06SEP-19OCT   BLACK   Nimbus   Hard   AI: allowed
  Status: in progress (user flag 28SEP)     Notes: 1 entry

l.sabetta@ws-l.sabetta:~$ c3t htb user
  User flag recorded 1954. Nice.

l.sabetta@ws-l.sabetta:~$ c3t htb root --notes
  [opens $EDITOR for your writeup, then marks the box complete]
  Root recorded. Snapped complete in 9 days. BLACK: 4 of 5 done.

l.sabetta@ws-l.sabetta:~$ c3t thm 62
  THM path CPTC now 62%. Target for this window is 42%. You are ahead.
```

Four states per box: `not_started`, `in_progress`, `user`, `complete`. THM is a single
integer percentage, compared against the window's target from the assignment sheet.

### Setting THM progress on someone's behalf

Section Leaders and the XO can set a cadet's THM percentage directly:

```
leadera@ws-a.leadera:~$ c3t thm set j.smith 55
  THM CPTC for SMITH, J. set to 55% (was 40%, self-reported 12 days ago).
  Recorded as section_leader by a.leadera.
```

A Section Leader may only set cadets in their own section; `c3tctl thm set` has no such limit,
and `c3tctl thm import` takes a CSV for a whole section at once. Three situations make this
necessary rather than merely convenient:

- A Section Leader sitting with a cadet and checking the real THM profile together. The number
  that comes out of that conversation beats the one the cadet typed last week.
- The week before reassessment, when stale self-reports would distort placement.
- A cadet who has stopped reporting entirely, where a Section Leader's observation beats an
  empty field.

Every row records its `source` — `self`, `section_leader` or `admin` — and who set it. The
dashboard shows the distinction, because a number somebody else entered means something
different from one the cadet claimed, and both mean something different from silence.

### Verification, proportionate to the stakes

The point is a usable picture, not a court of law. Three cheap guards, in order:

1. **A writeup is required to mark a box complete.** `c3t htb root` will not accept the claim
   without notes attached. This is not primarily an anti-cheating measure — the writeup is
   the actual training artifact, and it is what makes the box worth something in March.
2. **Section Leader spot-check.** `c3t htb review <cadet>` shows the claim, the timestamps and
   the writeup. The Section Leader confirms it, exactly as with the roster. Confirmed and
   self-reported claims are stored and displayed distinctly.
3. **Optional screenshot.** `c3t htb evidence <file>` attaches the HTB profile page showing
   the box as owned. Useful before a reassessment; overkill weekly.

Do not build HTB scraping or ask cadets for their HTB API tokens. The first breaks whenever
HTB changes their site, and the second is asking cadets to hand over credentials to a
third-party account, which is a bad habit to teach a room full of future cyber officers.

### What it buys the leadership

The dashboard's `/async` view (section 18) becomes the honest picture of the asynchronous
half of the programme:

- HTB completion by section for the current window, and the trend across all five windows
- THM percentage against the window target, per cadet, with the gap highlighted
- Cadets whose box is `not_started` with fewer than four days left in the window
- Confirmed versus self-reported HTB claims, and the source of every THM number

The "stalled" list is the one that matters. A cadet who has not started their box with fewer
than four days left in the window is the cadet the Section Leader should be talking to, and today
nobody finds out until the window closes.

### Data

*The original sketch. `deploy/schema.sql` is authoritative: it has since gained columns on most of these tables, and tables not shown here.*

```sql
CREATE TABLE htb_windows (             -- from the biweekly assignment sheet
  id            TEXT PRIMARY KEY,      -- 06SEP-19OCT
  opens         DATE NOT NULL,
  closes        DATE NOT NULL
);

CREATE TABLE htb_assignments (
  window_id     TEXT REFERENCES htb_windows(id),
  section       TEXT NOT NULL,
  machine       TEXT NOT NULL,
  category      TEXT,
  difficulty    TEXT,
  ai_allowed    BOOLEAN NOT NULL,
  PRIMARY KEY (window_id, section)
);

CREATE TABLE htb_progress (
  window_id     TEXT,
  uid           TEXT REFERENCES cadets(uid),
  state         TEXT NOT NULL,         -- not_started|in_progress|user|complete
  user_at       TIMESTAMPTZ,
  root_at       TIMESTAMPTZ,
  writeup       TEXT,
  evidence_path TEXT,
  confirmed_by  TEXT REFERENCES cadets(uid),
  confirmed_at  TIMESTAMPTZ,
  PRIMARY KEY (window_id, uid)
);

CREATE TABLE thm_progress (
  uid           TEXT REFERENCES cadets(uid),
  path          TEXT NOT NULL,         -- CPTC|WEBEX|FORENSICS|NCL
  percent       INT NOT NULL CHECK (percent BETWEEN 0 AND 100),
  reported_at   TIMESTAMPTZ NOT NULL,
  source        TEXT NOT NULL,         -- self|section_leader|admin
  set_by        TEXT REFERENCES cadets(uid),   -- null when source = self
  note          TEXT,
  PRIMARY KEY (uid, reported_at)       -- keep the series, not just the latest
);
```

`thm_progress` keeps every report rather than overwriting, because the slope is more
informative than the number. A cadet at 40% who was at 15% last window is doing better than
one who has been at 55% for a month.

Seed `htb_windows` and `htb_assignments` from the biweekly assignment sheet at build time;
they are the same data the practice decks already print on the status slide.

### The nudge

There is no timer and no notification service. The login banner names the section's box and
its window, and `c3t status` and `c3t async` show a cadet's own claim state, the days left,
their THM percentage against target, and a STALLED marker when fewer than four days remain
and the box has not been started. They see it when they SSH in, which is the only place they
reliably look.

---

## 10. The exercise repository

Three git repositories in Gitea, split by what a writer can cause. `c3t-exercises` holds
runnable targets and verifiers, and a pull request against it executes that exact commit in
the sealed KVM worker. `c3t-lessons` holds section training plans - `sections/<date>/<section>.yml`,
three drills of at most 105 ASCII characters each - and a pull request against it causes a
YAML parse and nothing else; that is the repository Section Leaders are given write on.
`c3t-roster` holds who exists. All three post the same `c3t/exercise` status context, so a
repository can never end up with a required status nobody produces.

`c3t-exercises` has one directory per practice date, named `YYYY-MM-DD-<slug>` matching the
deck.

```
c3t-exercises/
  exercises/
    2026-09-21-networking/
      exercise.yml
      targets/
        docker-compose.yml
        Dockerfile
      tasks/
        01-identity/check.sh
        03-suid/check.sh
        04-sockets/check.sh
        06-script/check.sh
      files/                     # artifacts handed to the cadet at start
      offline/                   # fallback bundle, see section 20
      README.md                  # SL's notes: how it works, expected solve path
    2026-09-23-http-web/
    ...
  lib/                           # shared base images and helpers
  Makefile
```

### No AI during practice

From 1630 to 1820 there is no AI assistance: no chatbots, no coding copilots, no agentic
tools. The single exception is the AI overview that appears above the results of an ordinary
web search, because cadets cannot reasonably avoid it.

This is a rule about the synchronous block, not a position on AI. Competition floors have no
AI, so the reps that count have to be run without it. The AI-allowed HTB weeks marked on the
calendar are asynchronous and are where cadets practise directing a model.

The platform does not try to enforce this technically — an SSH session cannot tell what is on
a cadet's second monitor, and pretending otherwise would be theatre. What the platform does:

- `c3t start` prints the rule once at the top of every practical exercise.
- `mode: assessment` exercises require `c3t attest --agree` before starting (section 16).
- The host records, and never blocks, a workspace's DNS lookups of and TLS connections to the
  well-known AI platforms, and shows new records to the CIC (`sudo c3tctl aiwatch`). It is
  evidence about a workspace, not a verdict about a person.
- Section Leaders are in the room. That is the enforcement.

### `exercise.yml` schema

Fields marked **†** come straight off the Practical Exercise slide of that date's deck.

```yaml
id: 2026-09-21-networking
date: 2026-09-21
lesson: "Networking"        # deck title
lead: LeaderB                            # deck main-lesson lead
title: "PE: Recon a Box From the Shell Out"                              # †
scenario: >                                                              # †
  You have a low privilege shell on a Linux host at 10.10.10.5. Build a
  full picture of the box and its network exposure using only built in CLI
  tools. No automated scanners for tasks 1 through 4.
deliverable: >                                                           # †
  Terminal scrollback or a report file showing every command run and one
  sentence per finding
stretch: >                                                               # †
  Add a diff mode to your script so a second run flags any new port, user
  or SUID binary

mode: practice            # practice | review | assessment
opens: "2026-09-21T17:50:00-04:00"
closes: "2026-10-19T23:59:00-04:00"    # stays open until the HTB window closes

target:
  profile: personal       # none | shared | personal | vm
  compose: targets/docker-compose.yml
  hostname: target
  ttl_minutes: 130        # destroyed at 2000

tasks:
  - id: 1
    tier: all
    text: "Report your user, groups, working directory and the OS version from /etc/os-release"   # †
    verify: flag
    flag_location: /home/lowpriv/.task1     # where the planted flag is written at spawn
    points: 10

  - id: 2
    tier: all
    text: "List all human accounts with awk on /etc/passwd and note which have a real login shell" # †
    verify: flag
    flag_location: /home/lowpriv/.task2
    points: 10

  - id: 3
    tier: gold+
    text: "Find every SUID binary and every world writable directory outside /tmp"                 # †
    verify: script
    check: tasks/03-suid/check.sh
    points: 15

  - id: 4
    tier: gold+
    text: "List listening sockets with ss -tulpn and mark which are loopback only"                 # †
    verify: script
    check: tasks/04-sockets/check.sh
    points: 15

  - id: 5
    tier: grey+
    text: "Banner grab two of the reachable services with curl and nc, and name the product and version"  # †
    verify: artifact
    upload: banners.txt
    check: tasks/05-banners/check.sh
    points: 20

  - id: 6
    tier: black
    text: "Write a single script that runs all of the above and emits one tidy report to stdout"   # †
    verify: artifact
    upload: recon.sh
    check: tasks/06-script/check.sh
    points: 30

notes_required: true      # enforces the deck's "deliverable" line
hints:
  - after_minutes: 15
    text: "Task 3: find has a -perm flag. Send errors to /dev/null."
```

### How to build the others

Open the deck for the date. The **Practical Exercise** slide gives you `title`, `scenario`,
six `tasks`, `deliverable` and `stretch` verbatim. The **Section Training** slides give you
the tier boundaries — a task that appears in Red's drills is `tier: all`; one that only
appears in Black's is `tier: black`. The **cheat sheet** slide tells you what tools must be
present in the target image. That is the entire authoring loop, and it is why a Section
Leader can write an exercise in an evening without touching the platform.

### Who authors what, and why the deck is not the author

The practice deck for a date and the exercise definition for that date are **the same content
rendered twice**. They are not two competing sources.

| Block | Owner | Lives in | Appears on the deck as |
|---|---|---|---|
| Main lesson (1635-1715) | Champion / lesson author | `content/<slug>.py` in the decks repo | Concept slides, demo, cheat sheet |
| Section training (1715-1820) | **The Section Leader** | `sections/<date>/<section>.yml` in `c3t-lessons`, or `c3t plan`; `section_drills` in the lesson file is the default when no plan is merged | That section's slide and its Drill Board |
| Practical exercise (1750-1820) | Champion / XO, one per date for the whole team | `exercise.yml` here, mirrored in the lesson file | The PE slide |

So a Section Leader is not writing around a deck that has already decided their content. They
edit their own section's drills, the XO merges, and **the deck is rebuilt from what they
wrote**. The drills shipped in the first version are defaults for the opening cycle, not
instructions — replace them.

The PE is deliberately central rather than per-section. One exercise, tiered by task, means
the whole team can be scored against the same thing and a cadet who moves sections in November
is measured on a comparable instrument. Section Leaders shape *how their section attacks it*
during the 1715 block; they do not each write their own PE.

What a section plan *does* produce is a **Drill Board**: the same three drills, compiled by
the host into a practice for that section, open 1715 to 1820. Each drill is signed off by the
Section Leader, answered against a list the Section Leader wrote, or found as a per-cadet
flag. A section that filed no plan still gets a board, built from the lesson's own three
default drills.

A plan can name a box from the platform catalogue; the board is then staged from
`deploy/targets/catalogue.yml` and each cadet can `c3t start` their own copy on their own
/24. A plan that names none is a scoring record and is never staged. Either way a plan can
name a box and never describe one, so nothing a Section Leader wrote reaches bash, docker or
virsh.

If a Section Leader wants a different PE for their section on a given date, or a target that
is not in the catalogue, that is a pull request against `c3t-exercises` like
anything else: `c3t-exercises`, the sealed CI worker and an XO merge. The mechanism exists;
it is just not the default, and it is deliberately a different queue from the one that
carries slide text.

### The authoring and approval workflow

This deliberately rides on the approval chain the CONOPS already has:

1. The author creates a branch and writes `exercise.yml`, any checkers, and the two scripts
   CI needs: `ci/solve.sh`, which plays a correct solve, and `ci/break.sh`, which plays a
   wrong one.
2. The author opens a pull request. Within two minutes the host's CI controller tests that
   exact commit in a sealed, disposable KVM worker: it builds the target, starts an instance,
   runs `solve.sh` and expects every verifier to pass, then `break.sh` and expects them to
   fail. **CI must pass before a merge is possible.** A verifier that has never been run
   against a real solve will fail at 1755 in front of the whole team.
4. **"XO approves the section training plan" now means the XO merges the pull request.** Same
   authority, same decision, but it leaves a record and it is reviewable in advance.
5. A systemd timer runs `c3tctl deploy --date tomorrow` nightly; a manual
   `c3tctl deploy --date 2026-09-21` is available at 1700 on the day.

---

## 11. Target hosting profiles

Half the fall lessons need no running target at all. Choosing the cheapest profile that works
is the difference between a server that idles and one that falls over.

| Profile | What it is | Cost | Use for |
|---|---|---|---|
| `none` | Task runs in the cadet's own workspace | free | Encoding (29 SEP), Python (1 OCT), Bash (6 OCT), File Analysis (7 OCT), Rev (2 NOV), Packet Analysis (29 OCT), Forensics (24 NOV) |
| `shared` | One container, everyone reaches it | ~500 MB total | HTTP/Web (23 SEP), Burp (15 OCT), Web Vulns (20 OCT), Auth & Session (22 OCT), Nmap (14 OCT) |
| `personal` | Per-cadet container, spawned on `c3t start`, TTL-destroyed | ~1 GB × headcount | Linux CLI (16 SEP), Networking (21 SEP), Docker (8 OCT), Priv Esc (12 NOV), Password Cracking (20 NOV) |
| `vm` | libvirt domain from a golden qcow2 with a per-cadet overlay | ~2 GB overlay each | Defensive & Hardening (3 NOV), the Samba AD lab, anything needing a real kernel or a full init |

**Shared targets get broken.** A cadet who roots a shared box ruins it for everyone. Use
`shared` only where the intended solution does not include getting a shell — which is why
every web lesson above is fine and every privilege-escalation lesson is not.

**The overlay trick is what makes `vm` affordable.** Build one golden image per OS and give
each instance a copy-on-write overlay:

```bash
qemu-img create -f qcow2 -b /srv/c3t/golden/ubuntu-24.04.qcow2 \
    -F qcow2 /srv/c3t/overlays/l.sabetta-2026-11-03.qcow2
```

A cadet VM costs about 2 GB instead of 40. Four sections of identical hardening targets for
3 NOV is under 60 GB including the golden image.

**Still prefer containers where they will do.** At twenty-five accounts full VMs are
affordable, but they cost roughly ten times the disk of a container and take seconds rather
than milliseconds to spawn. Use `vm` when the exercise needs a real kernel, a full init, or
persistent state across a practice — otherwise use a container.

### Capacity plan

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

At twenty-five accounts, worst case (everyone on `personal` simultaneously):

| Component | vCPU | RAM |
|---|---:|---:|
| c3t-api + Postgres + Gitea | 2 | 4 GB |
| 25 workspace containers | 5 | 13 GB |
| 25 personal target containers | 5 | 13 GB |
| Shared targets | 2 | 4 GB |
| Samba AD lab (DC + 2 members), always on | 3 | 6 GB |
| Attack/defend VM range (3 NOV peak) | 8 | 24 GB |
| Host + headroom | 7 | 62 GB |

**Everything fits with room to spare** — 25 of 32 vCPU and 64 of 126 GB at absolute peak.
Three consequences worth taking advantage of:

- The Samba AD lab can run **persistently** rather than being spun up per exercise, so it is
  always there for cadets to poke at asynchronously.
- Per-cadet VMs are affordable anywhere you want them (25 × 2 GB overlay), not just
  per-section. Keep 3 NOV as section-vs-section because that is the pedagogy, not the budget.
- Simultaneous spawn of 25 instances is unremarkable, so the pre-warming in section 20 is
  belt-and-braces rather than load-bearing.

Neither RAM nor disk is the binding constraint at this headcount. Do not oversubscribe vCPU
beyond about 2:1 — the Xeon 5117 is a modest 2.0 GHz part
and per-core performance is unremarkable.

---

## 12. Active Directory without Windows licensing

Active Directory is not optional in the curriculum: the HTB assignment sheet lists "one
Active Directory module" as common to every section's TryHackMe path, Black section's 15 NOV
box is an AD credential-attack machine, and the 20 NOV Password Cracking lesson covers NTLM
and NTDS directly. The question is only where cadets meet it.

### The split: the server is Linux, HTB supplies Windows

This is already true in the assignment sheet and it is worth making deliberate. Look at the
HTB windows: Black draws Nimbus, Snapped, Garfield, Odyssey and DarkZeroReturns, and Grey
draws Checkpoint, Browsed, Overwatch, Logging and VariaType. **Cadets get their real Windows and
real AD exposure asynchronously through Hack The Box, which is licensed, maintained and free
to us.** The server does not need to duplicate it.

That leaves the server responsible for the things HTB cannot give you: a synchronous,
resettable, everyone-at-once environment for the 1750–1820 block. Those needs are met on
Linux.

### Samba 4 as the AD domain controller

For the AD-flavoured exercises that do need to run on the range, use **Samba 4 provisioned as
an AD Domain Controller** with two Linux domain members joined via `realmd`/`sssd`. It is
open source, ships in Ubuntu, and implements the protocols that matter: LDAP, Kerberos, SMB
and DNS, with NTLM authentication available.

What works against it, unchanged:

- `impacket` — `secretsdump`, `GetUserSPNs`, `GetNPUsers`, `psexec`, `smbclient`
- `NetExec` / CrackMapExec for enumeration, spraying and credential validation
- BloodHound via the Python collector against LDAP
- Responder for NTLM capture on the segment, feeding straight into the 20 NOV hashcat lesson
- Kerberoasting and AS-REP roasting, if you deliberately enable RC4 on the service accounts
  rather than leaving Samba's AES default

That is the substantial majority of the AD attack surface a CPTC or NCL competitor meets.

### What you give up, and where it gets taught instead

| Not available on Samba | Where cadets meet it instead |
|---|---|
| LSASS dumping, mimikatz | HTB Windows boxes; taught conceptually on 20 NOV |
| Windows-specific privesc (SeImpersonate, unquoted service paths, AlwaysInstallElevated) | HTB Windows boxes; the 12 NOV deck already covers all three |
| GPO abuse, ADCS attacks | HTB and HTB Academy modules |
| Real Windows client and endpoint behaviour | HTB |

The 12 NOV Privilege Escalation deck teaches both Linux and Windows privesc. Keep it that
way — teach the Windows half from the slides and let cadets execute it on their HTB box that
window. The PE that night runs Linux on the range.

### The escape hatch

If a specific exercise genuinely needs real Windows, **Microsoft Evaluation Center provides
180-day Windows Server and 90-day Windows Enterprise ISOs at no cost and with no procurement**
— they are time-limited, not unlicensed. That is a legitimate path if you later decide the
AD lab is worth 120 GB and the rebuild cadence. Budget for it separately; nothing in this
document assumes it.

---

## 13. Network design

```
172.24.<n>.0/24      per-user network, n = index from roster.yml
                    (1-20 and 27-46 cadets, 21-25 visitors, 26 demo)
                      .1  gateway (host)
                      .10 workspace container
                      .20 personal target
172.23.0.0/24        shared targets
172.22.0.0/24        libvirt VM range (attack/defend, AD lab)
                    (46 of 254 possible per-user /24s are allocated - room to grow)
192.168.122.0/24    existing libvirt default — leave alone
```

Rules, enforced in `DOCKER-USER` and the libvirt network filters, not in ufw:

1. A workspace (`.10`) may reach its own target, `c3t-api` on `172.21.0.10:8000`, and the
   public internet, masqueraded behind the server: that is how a cadet reaches Hack The Box
   and installs a package. It may reach no private address - not campus, not another cadet,
   not this host or its dashboard.
2. Cadet networks may not reach each other. **Verify this, do not assume it:** `sudo c3tctl
   canary` runs live probes for it every afternoon.
3. `172.23.0.0/24` is reachable only from the workspace of a cadet who has started that
   `shared` exercise, and only until their instance expires.
4. **No target has egress.** Nothing at `.20` and above, on `172.23.0.0/24` or on
   `172.22.0.0/24` reaches campus or the internet, and a target has no working resolver. Only
   the workspace address is let out. A vulnerable box that can reach the campus network is
   an incident.
5. `tcp/22`, and `tcp/80` and `tcp/443` on `172.31.1.2`, are the only ports reachable from off
   the host. The API and Gitea bind loopback. The runner, and each workspace's browser shell
   and desktop (`17000+index` and `18000+index`), bind the control gateway `172.21.0.1`, which
   nothing off the host and nothing on a cadet network can reach.
6. The host itself is not a target. Cadets have no shell on it and no route to any of its
   services but `c3t-api`.

For 3 NOV specifically, the attack/defend range needs Black section's network to reach the
other sections' VMs. Model that as an explicit, time-boxed exception in the exercise
definition — `network.attack_from: black` — rather than a permanent hole.

---

## 14. Data model

*The original sketch. `deploy/schema.sql` is authoritative: it has since gained columns on most of these tables, and tables not shown here.*

PostgreSQL. Enough to answer every question the XO and the reassessment will ask.

```sql
CREATE TABLE cadets (
  uid           TEXT PRIMARY KEY,           -- l.sabetta
  full_name     TEXT NOT NULL,
  section       TEXT NOT NULL,              -- black|gold|grey|red
  roles         TEXT[] DEFAULT '{}',        -- section_leader, xo, cic
  active        BOOLEAN DEFAULT TRUE,
  joined        DATE NOT NULL
);

CREATE TABLE section_history (               -- the reassessment moves people; keep the trail
  uid           TEXT REFERENCES cadets(uid),
  section       TEXT NOT NULL,
  effective     DATE NOT NULL,
  reason        TEXT                        -- 'initial', 'reassessment 18NOV', ...
);

CREATE TABLE practices (
  id            TEXT PRIMARY KEY,           -- 2026-09-21-networking
  date          DATE NOT NULL,
  lesson        TEXT NOT NULL,
  lead          TEXT,
  kind          TEXT NOT NULL,              -- intro|lesson|reassessment|review|workshop
  window_start  TIMESTAMPTZ NOT NULL,
  window_end    TIMESTAMPTZ NOT NULL
);

CREATE TABLE attendance_events (             -- raw, automatic
  id            BIGSERIAL PRIMARY KEY,
  practice_id   TEXT REFERENCES practices(id),
  uid           TEXT REFERENCES cadets(uid),
  seen_at       TIMESTAMPTZ NOT NULL,
  source_ip     INET,
  key_fp        TEXT,
  session_id    TEXT
);

CREATE TABLE attendance (                    -- confirmed by a human
  practice_id   TEXT REFERENCES practices(id),
  uid           TEXT REFERENCES cadets(uid),
  status        TEXT NOT NULL,              -- present|late|absent|excused
  reason        TEXT,
  confirmed_by  TEXT REFERENCES cadets(uid),
  confirmed_at  TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (practice_id, uid)
);

CREATE TABLE tasks (
  practice_id   TEXT REFERENCES practices(id),
  task_id       INT NOT NULL,
  tier          TEXT NOT NULL,              -- all|gold+|grey+|black
  text          TEXT NOT NULL,
  verify        TEXT NOT NULL,              -- flag|answer|script|artifact|manual
  points        INT NOT NULL DEFAULT 10,
  PRIMARY KEY (practice_id, task_id)
);

CREATE TABLE submissions (
  id            BIGSERIAL PRIMARY KEY,
  practice_id   TEXT,
  task_id       INT,
  uid           TEXT REFERENCES cadets(uid),
  submitted_at  TIMESTAMPTZ NOT NULL,
  accepted      BOOLEAN NOT NULL,
  evidence      TEXT,                       -- verifier stdout, or artifact hash
  reviewed_by   TEXT,                       -- for verify=manual
  FOREIGN KEY (practice_id, task_id) REFERENCES tasks(practice_id, task_id)
);

CREATE TABLE instances (
  id            BIGSERIAL PRIMARY KEY,
  practice_id   TEXT,
  uid           TEXT,
  profile       TEXT,                       -- personal|shared|vm
  target_ip     INET,
  started_at    TIMESTAMPTZ,
  destroyed_at  TIMESTAMPTZ
);

CREATE TABLE notes (                         -- the deck's "deliverable"
  practice_id   TEXT,
  uid           TEXT,
  body          TEXT,
  submitted_at  TIMESTAMPTZ,
  reviewed_by   TEXT,
  PRIMARY KEY (practice_id, uid)
);
```

Two things this schema buys that are easy to miss: `section_history` means the November
reassessment does not destroy the record of who was where in September, and the timestamps on
`submissions` give you **time-to-first-task** and **time-to-tier-minimum**, which are far
better progress metrics than solve counts and are the numbers to put in front of the XO.

---

## 15. Command reference

### Colour over SSH is a requirement

Every `c3t` and `c3tctl` command emits ANSI colour, and the terminal it renders in is an SSH
session. This is not decoration. A Section Leader scanning `c3t progress` at 1805 with eight
minutes left needs to find the cadet who has not started, and colour is what makes that a
glance instead of a read.

**Capability detection, in this order:**

1. `NO_COLOR` set, `TERM=dumb`, or stdout is not a TTY → monochrome. Piping to a file or
   `grep` must produce clean text with no escape sequences.
2. `COLORTERM` is `truecolor` or `24bit` → 24-bit colour.
3. Otherwise → 256-colour.
4. `--color=always|auto|never` overrides all of it, because someone will want colour through
   a pager.

**Semantic palette.** The deck hexes were chosen for slides on white and several are
unreadable on a dark terminal, so the terminal palette is a tuned analogue rather than a copy:

| Role | Truecolor | 256 | Used for |
|---|---|---|---|
| Brand accent | `#BF9A6A` | 137 | Prompts, headings, the `c3t` banner |
| Success | `#5FBF7F` | 78 | Task complete, flag accepted, roster confirmed |
| Failure | `#E05252` | 203 | Rejected flag, failed verifier, expired instance |
| Warning | `#D9A441` | 214 | Deadline near, stalled box, quota approaching |
| Muted | `#8A8A8A` | 245 | Timestamps, hints, secondary detail |
| Heading | bold default | — | Column headers, section titles |

**Section colours** map to the team's, with one deliberate departure:

| Section | Truecolor | 256 | Note |
|---|---|---|---|
| Black | bold bright white | 231 bold | `#1A1A1A` is invisible on a dark terminal. Black section reads as bold white, and the label still says BLACK |
| Gold | `#B8860B` | 178 | |
| Grey | `#8FA0B0` | 109 | Lightened from `#5A6570`, which is too close to muted grey |
| Red | `#D14B4B` | 160 | Lightened from `#9B1B1B`, which reads near-black on dark |

**Never let colour carry meaning alone.** Every coloured state is also a word or an ASCII
marker — `[OK]`, `[FAIL]`, `[--]`, `done`, `stalled`. Output gets piped into reports, pasted
into Discord, and read by colourblind cadets, and any of those strips the only signal if
colour is doing the work by itself.

Two places it earns the most: `c3t tasks` and `c3t progress`, where complete / attempted /
not-started want to be distinguishable without reading; and `c3t async`, where a THM bar
under target should be visibly under target.

```
  #  T      Task                                          Status
  1  ALL    Report user, groups, cwd and OS version        [OK]   complete
  2  ALL    List human accounts with awk on /etc/passwd    [OK]   complete
  3  GOLD+  Find SUID binaries and world-writable dirs     [..]   attempted
  4  GOLD+  List listening sockets, mark loopback-only     [--]   not started

  THM CPTC  [############--------]  62%   target 42%   ahead
```

The login banner is the other place: section standings and the HTB/THM nudge are the first
thing a cadet sees, and they should be readable in under two seconds.

Implementation note: keep the escape sequences in one small module with a `supports_colour()`
check and named styles. Colour codes scattered through command implementations is how a
codebase ends up emitting raw escapes into a logfile.

### `c3t` with no arguments is the menu

Nobody memorises a command list. `c3t` on its own prints where you stand tonight and then
opens a menu, driven by the arrow keys or a number: My exercise, Hack The Box and TryHackMe,
My record, Rebuild my workspace, Help, with the Section Leader and platform branches added
for the people who have them. New cadets are told exactly one thing on the first night: type
`c3t`.

Rules that keep it useful:

- **State first.** The lines above the menu answer "where am I" before it offers verbs.
- **Every item is a real command,** and the menu prints the command before it runs it, so
  the menu teaches the command line and does not replace it.
- **Role-aware.** A cadet's menu has no Section Leader branch. `c3t help` lists every command
  to everyone, grouped by when you need it.
- **Piped, or with `--plain`,** it prints that grouped list and draws nothing, and it is the
  same text with `NO_COLOR` set.

### Cadet

| Command | Effect |
|---|---|
| `c3t status` | Tonight's exercise, your tier and your progress |
| `c3t start` | Records attendance event, spawns your instance, prints target IP |
| `c3t tasks` | Task list with tier and completion state |
| `c3t submit <n> <flag>` | Submit a flag |
| `c3t check <n>` | Run the server-side verifier against your instance |
| `c3t upload <n> <file>` | Submit an artifact |
| `c3t notes` | Open `$EDITOR` for tonight's written deliverable |
| `c3t hint <n>` | Release a hint if the exercise allows and enough time has passed |
| `c3t reset` | Rebuild your workspace from the image, any night: your home is kept, anything installed outside it is lost. A running target is destroyed and respawned too, which counts and is visible to your SL |
| `c3t extend` | Extend TTL by 60 min, up to the exercise close time |
| `c3t history` | Everything you have completed this semester |
| `c3t htb` | Your window's box, its state, and days remaining |
| `c3t htb user` / `c3t htb root --notes` | Record a flag; root requires a writeup |
| `c3t htb evidence <file>` | Attach a profile screenshot to the claim |
| `c3t thm <percent>` | Report your path percentage against the window target |
| `c3t web` | A single-use sign-in link to your record in a browser |
| `c3t desktop` | The same link, landing on your own Kali desktop in a browser tab |
| `c3t console` | The same link, landing on your shell in a browser tab, tonight's tasks under it |
| `c3t howto` | The handbook for your role, in the terminal. Also at `/handbook` in a browser |

### Section Leader (`c3t-sl` group)

| Command | Effect |
|---|---|
| `c3t roster` | Draft attendance for your section tonight |
| `c3t roster confirm [--absent U] [--excused U "reason"]` | Confirm and report to XO |
| `c3t progress` | Live per-cadet task state for your section |
| `c3t review <cadet>` | Read notes and artifacts; mark `manual` tasks |
| `c3t htb review <cadet>` | Read the writeup and confirm or reject the box claim |
| `c3t thm set <cadet> <percent>` | Set a cadet's THM percentage on their behalf (own section only) |
| `c3t async` | Your section's HTB and THM standing, and who has stalled |
| `c3t report [--week|--date D]` | AAR-ready summary for your section |

### Admin — `c3tctl`, on the host

| Command | Effect |
|---|---|
| `c3tctl deploy --date D` | Stage the approved, CI-tested exercise for date D. It loads the tested images and never builds |
| `c3tctl teardown --date D` | Destroy all instances for D |
| `c3tctl roster sync` | Re-render authorized_keys and group membership from the roster repo |
| `c3tctl report --week` | Whole-team report for the XO |
| `c3tctl export --semester fall26` | Every record as JSON on stdout. The semester is a label stamped into the file, not a filter |
| `c3tctl schedule sync` | Load the practice calendar, HTB windows and section assignments from `schedule.py` |
| `c3tctl htb load <file.json>` | Load windows, assignments and THM targets from a reviewed JSON export |
| `c3tctl thm set <cadet> <percent> --path NCL` | Set any cadet's THM percentage, any section. The path is required |
| `c3tctl thm import <csv>` | Bulk-set THM percentages, e.g. after a review session |
| `c3tctl backup` | A snapshot: Postgres, Gitea, artifacts, secrets and every cadet's home, restored in scratch containers before it is called complete |
| `c3tctl restore --verify` | Rehearse restoring a snapshot. Touches nothing live |
| `c3tctl doctor` | Pre-flight: services, disk, quotas, firewall, units, the next lab and the next deck, backups, the last canary |
| `c3tctl reschedule` | The calendar from today. `move`, `swap`, `undo`, `lead`, `cancel` and `restore` change it; see section 24 |
| `c3tctl lab` | Every lab night from today and whether its lab is written, proven and staged. `prove`, `key` and `evidence`; see section 24 |
| `c3tctl canary` | Log in as the demo account, use the shell and the desktop, run the isolation probes |
| `c3tctl upgrade --from DIR` | Move the range to the commit checked out in DIR: build, refuse during practice, install, restart, check |
| `c3tctl brief` | Everything waiting on the XO and the CIC. Also on the dashboard's Range page |

**Run `c3tctl doctor` at 1700 on every practice day.** It is the difference between finding a
dead service, a full disk, a timer that stopped or a login that does not work at 1700 and
finding it at 1755. `sudo c3tctl --help` lists every command; this table is the ones you
will use most.

---

## 16. Reassessment mode (17–18 NOV)

The same platform with `mode: assessment` in `exercise.yml`, which changes four behaviours:

- Hints disabled.
- Other cadets' progress hidden.
- Per-task timing recorded and reported.
- `c3t attest` required before starting — the cadet affirms no AI and no assistance, and the
  attestation is logged with a timestamp. This is not enforcement; it is a record, and
  cadets should be told exactly that.

The decks for 17 and 18 NOV assume you supply the assessment instrument. Build it as an
exercise directory like any other. Two design notes drawn from those decks:

- **Score method, not just completion.** The decks tell cadets that a clean, well-reasoned
  partial answer beats a lucky flag with no explanation. Weight `notes` and `artifact` tasks
  accordingly, and make at least a third of the available points `manual`.
- **Reuse the September instrument.** The single most valuable output of reassessment is each
  cadet's *delta* from their baseline, which only exists if the instrument and the environment
  are the same. Version the assessment exercise and never edit it in place — copy it forward.

Section re-sort on 18 NOV is then `c3tctl roster sync` after the XO edits `roster.yml`, plus a
row in `section_history`. Cadets whose section changed see their new THM path and new tier the
next time they log in.

---

## 17. Reporting — replacing the scoreboard

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

What a web CTF platform gave you was a leaderboard. Replace it with three terminal-first things, plus a read-only dashboard:

**`c3t progress`** — live during practice, for Section Leaders. Who has started, who is
stuck, who finished the tier minimum. This is the thing an SL actually needs at 1800, and it
is better than a leaderboard because it surfaces the cadet who has not started at all.

**`c3t report`** — the AAR generator. The CONOPS requires Section Leaders to submit AARs to
the XO weekly for any practice or competition since the last week. `c3t report --week` emits
that skeleton pre-filled: attendance by night, completion by cadet and task, median
time-to-tier-minimum, and a "behind" list. The Section Leader adds judgement and sends it.
This one command probably saves more Section Leader time than everything else combined.

**Section standings on the projector.** Review days and the informal PT competition both
score by section. The four section tiles on the dashboard's `/` page carry them. The login
banner carries none: it is built without the database, so a login can never hang on it.

The fourth is the **web dashboard** (section 18), which turns `c3t progress` into something
the whole room can see on the projector during the PE block. It is display-only and changes
nothing about how cadets work.

---

## 18. The web dashboard

Served at **`https://172.31.1.2`**. The one page that needs no sign-in, `/`, is also served
over plain HTTP for the projector. One rule governs the whole design:

> **The dashboard displays. The CLI acts.**

The dashboard process never writes: it connects with `SELECT`-only credentials and has no
route that changes a record. It exists so that Section Leaders, the XO and the CIC can see
state at a glance, and so the room has something to look at on the projector during the PE
block. Roster confirmation stays in the CLI.

A browser is nonetheless a way on to the range now. `/console` and `/desktop` are a cadet's
own shell and desktop, proxied by the edge to their workspace, so `c3t submit` can be typed
in a browser tab; and `/drop`, the link `c3t evidence` prints, hands a file in against a task
through the API. What has not come back is a web CTF platform: the work is still done with
the same commands, on the same machine.

### Two zones, and why

| | Port | Auth | Shows |
|---|---|---|---|
| **Projector / team view** | 80 | none | Tonight's exercise, section aggregates, section standings, range health. No individual completion detail, no attendance status. |
| **Detail view** | 443 | token | Per-cadet task grids, attendance, notes and artifacts, season history, exports. |

Plaintext HTTP on a shared LAN is exactly what the 22 OCT Auth & Session lesson teaches
cadets to attack, and a session token sent over port 80 is a session token somebody in the
room can lift. Splitting the zones resolves that honestly: **the unauthenticated view has no
session to steal**, so serving it on :80 as requested costs nothing. Anything showing an
individual's performance or attendance lives behind TLS on :443, with a self-signed cert or
one from an internal CA distributed to team laptops on 10 SEP.

Redirect `:80/detail/*` to `:443`. Do not add a "log in" box to the port 80 view.

### Authentication without a second credential set

Cadets already prove who they are with an SSH key. Reuse it rather than building a password
store:

```
l.sabetta@ws-l.sabetta:~$ c3t web
  Open this within 5 minutes, single use:
  https://172.31.1.2/auth/9f2a71c04b8ee3d1a7...
  Session lasts 12 hours and is bound to your account.
```

The CLI mints a short-lived single-use token bound to the caller's UID; the browser exchanges
it for a session cookie. The dashboard holds no password of its own, and revoking dashboard
access is removing an SSH key.

Gitea is the exception, and the only one. It authenticates with a password issued when the
account is created, and roster sync never touches it: taking somebody off the roster closes
their shell and their dashboard and leaves their Gitea login working. Deleting the Gitea
account is a deliberate manual step, because deleting it destroys that person's pull requests
and reviews and there is no unattended job that should be making that decision at 0300.

Role gating follows the roster: a cadet sees themselves; a Section Leader sees their own
section; the XO, CIC and platform owner see everything; a `guest` sees only themselves.

### Views

**`/` — Tonight** (default, projector-safe)

- Date, lesson title, lead, and the HTB window, straight from the deck
- The 1630–1820 timeline with the current block highlighted and a countdown to the next
- Per-section progress: proportion of the section that has started, and that has reached
  tier minimum
- Section standings, four rows in section colours
- A range-health strip: disk free, running instances, API and database status

**`/section/<name>`** — the task grid for one section. Rows are cadets, columns are tonight's
tasks, cells are not-started / attempted / complete. This is what a Section Leader watches at
1800, and its real value is surfacing the cadet who has not started at all — a leaderboard
never shows you that.

**`/cadet/<uid>`** — one person's semester: attendance history, completion by lesson,
time-to-tier-minimum trend, notes and artifacts, tasks attempted above their tier. This page
is the input to the November reassessment conversation.

**`/async`** — the asynchronous half of the programme (section 9). HTB completion by section
for the current window and the trend across all six; THM percentage against the window target
per cadet with the gap highlighted; and the stalled list — anyone `not_started` with under
four days left. Every claim shows its source — self, Section Leader or admin — so nobody
reads one as another. Behind auth on `:443`; the `:80` view shows section aggregates only.

**`/season`** — the after-action report for every practice date, one after another: who was
there, what each section finished, what was signed off. This is the page that tells the CIC
what to change in the spring lesson plan.

**`/range`** — the platform owner's ops view: the brief, then disk free, running instances
and when each expires, and the last deployment. Whoever owns the server should have this
open on practice days.

**`/exercises`** — what is deployed, what is open, and close dates. Deployment surprises
belong here, not at 1755.

### Projector mode

`/?projector=1` drops all chrome, sets large type, and auto-refreshes every 15 seconds. Put
it on the room screen at 1750. It satisfies the competitive instinct a scoreboard served —
sections can see each other move — without the scoreboard becoming the thing cadets work in.

Use the deck palette so the dashboard and the slides read as one system:

```
navy   #0B2545     gold accent  #BF9A6A     ink  #1A1A1A     paper #F4F2EE
Black section #1A1A1A   Gold #B8860B   Grey #5A6570   Red #9B1B1B
```

### Implementation constraints

These are not stylistic preferences. This platform will be handed to a new cadet every year.

- **Server-rendered HTML from the existing FastAPI app.** Jinja2 templates, no SPA, no npm,
  no build step. A React pipeline is a maintenance burden a team with annual turnover will
  not carry, and the first owner who cannot run `npm install` behind the network is the owner
  who lets the dashboard rot.
- **No external CDN.** Assume no egress. All CSS and any JavaScript are served locally.
  Roughly 200 lines of hand-written CSS is enough for every view above.
- **Refresh by `<meta http-equiv="refresh">` or a small SSE endpoint.** Polling every 15
  seconds against Postgres at this headcount is free.
- **Read-only database user.** The dashboard connects with `SELECT`-only credentials. It
  cannot corrupt the record even if it is compromised.
- **Every page must render correctly with the API down**, showing last-known state and a
  clear stale-data banner. A dashboard that shows a stack trace during practice is worse
  than no dashboard.

**`/console` and `/desktop`** (any signed-in account)

- The cadet's own shell with tonight's tasks under it, and their own Kali desktop with the
  tasks in a drawer beside it. Both are frames onto the workspace, proxied by the edge after
  a subrequest to the dashboard that reads the session cookie and names the workspace

**`/handbook`** (the cadet handbook is public; the staff manuals take any account)

- The four role manuals, rendered from `docs/manuals.py`: the same text as `c3t howto`

**`/range`** (command staff) now opens with the brief: everything waiting on the XO and the
CIC, the same list as `sudo c3tctl brief`, with a banner on every page while something needs
action now.

### Deliberately not in the dashboard

Roster confirmation stays in the CLI. It is the one act in this system that carries real
accountability — a Section Leader affirming who was present — and it belongs in a deliberate
command from an authenticated session, not behind a browser button that is one accidental
click away. Revisit in the spring if Section Leaders ask for it, and not before.

---

## 19. Deployment

### Filesystem layout

Uses `/srv/c3t` on the existing root filesystem; a second volume is not required.

```
/opt/c3t/               platform source, compose.yml
/srv/c3t/
  exercises/            staged, immutable exercise trees
  exercise-source/      root-owned checkout of approved c3t-exercises main
  lesson-source/        root-owned checkout of approved c3t-lessons main
  roster/               root-owned checkout of approved c3t-roster main
  workspaces/<uid>/     persistent cadet home, bind-mounted
  golden/               golden qcow2 images
  overlays/             per-cadet VM overlays
  artifacts/            uploaded files, content-addressed
  offline/              fallback bundles
/etc/c3t/
  config.yml
  secret                0600
/var/lib/c3t/backups/
```

### Services

Docker Compose project `c3t`, six services:

- `c3t-db` — PostgreSQL, volume on `/srv/c3t`
- `c3t-api` — the daemon; reachable from workspaces only on its internal address
- `c3t-web` — the dashboard (section 18). Same image as `c3t-api`, different entrypoint,
  a `SELECT`-only database role. Publishes nothing.
- `c3t-edge` — nginx. Publishes `172.31.1.2:80` and `:443`, the only ports in the project on
  the campus address, and proxies the dashboard, Gitea at `/git/`, the decks, the drop page
  and each cadet's browser shell and desktop.
- `c3t-gitea` — the exercise, lesson and roster repositories
- `c3t-runner` — host network, `NET_ADMIN`, and the Docker and libvirt sockets. It creates
  workspaces, targets and VMs and owns the per-instance firewall rules. Not privileged.

Host-side systemd:

```ini
# /etc/systemd/system/c3t-deploy.timer  — stage tomorrow's exercise nightly
[Timer]
OnCalendar=*-*-* 03:00:00
Persistent=true

# /etc/systemd/system/c3t-reap.timer    — destroy expired instances
[Timer]
OnCalendar=*:0/10

# /etc/systemd/system/c3t-backup.timer  — the weekly snapshot, restored before it counts
[Timer]
OnCalendar=Sun *-*-* 02:00:00

# /etc/systemd/system/c3t-canary.timer  — log in as a cadet would, every afternoon
[Timer]
OnCalendar=*-*-* 15:00:00
```

That is four of the seventeen scheduled units: fifteen timers and two path units,
`c3t-roster.path` and `c3t-deck-upload.path`. `deploy/host/systemd/` holds them all, and
`sudo c3tctl doctor` fails if one that should be enabled is not.

### Backups

Weekly, at 0200 on Sunday, into `/var/lib/c3t/backups`: a Postgres dump, Gitea's own dump,
the artifacts, the exercise and roster checkouts, `/etc/c3t`, and one archive per cadet of
their home directory. The newest two are always kept. The database is the attendance and
completion record for the year — losing it in April costs you the evidence for every
reassessment decision you made.

A snapshot is not called complete until it has been restored. `c3tctl backup` puts the
database back into a scratch PostgreSQL and counts every table against counts taken beside
the dump, lays the Gitea dump out and has Gitea read it, has git check every repository, and
reads every home archive to its last byte, all in containers with no network. This was added
on 1 DEC 2026, the day backups were found to have been failing for three weeks behind one
half-written file, and the first rehearsal showed the written restore procedure was wrong in
three places. `restore/RESTORE.md` in the public repository is the procedure now, rewritten
around the commands the rehearsal runs.

The off-host copy is a decision recorded in `config.yml` and is currently `disabled`: every
snapshot of this range is on the disk the range runs on. That is the largest remaining gap.

---

## 20. Failure modes to design for

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

**The server is down at 1750.** Twenty cadets, no exercise, thirty minutes. Every exercise
directory carries an `offline/` bundle — a tarball with the task list, any needed files, and
a plain README — that Section Leaders keep a current copy of on their own laptops. The PE
task list is already printed on the deck, so the fallback is degraded, not absent. Test the
fallback once, in October, deliberately.

**A verifier is broken.** Caught by CI, which runs every verifier against the exercise's
known-good and deliberately broken solves before a merge is possible. If one slips through,
`c3t check` failing must not block the cadet: it records an attempt with the verifier error,
and the Section Leader can mark the task manually. **Never let platform failure look like
cadet failure.**

**A cadet destroys their instance.** `c3t reset` exists and is cheap. It is logged, because a
cadet resetting six times is a signal worth seeing, not a violation.

**Everyone starts at 1750:01.** Twenty-five simultaneous container spawns. Pre-pull images at
deploy time and pre-warm the target image on the host; spawn should be under five seconds.
For the `vm` profile, pre-create the overlays at 1700 rather than on demand.

---

## 21. Build order against the AY27 calendar

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

The platform does not have to be finished on 21 SEP. It has to be *useful* on 21 SEP and grow
along the lesson plan. This ordering is chosen so each new capability lands the week before
the lesson that needs it.

| By | Deliverable | Notes |
|---|---|---|
| **Now** | Tear down the tryout stack and the `proxmox` VM; enable ext4 user quotas; build the Kali workspace image; create the roster and exercise repos; confirm the EECSNet VPN routes to 172.31.1.2 | Nothing here is blocked on anyone outside the team |
| **10 SEP** (intro) | Accounts + SSH keys + login banner. `c3t status` only. | The intro deck's "Get Connected" PE becomes: generate a keypair, submit the public key, first successful login. Do this live — key collection for twenty-five accounts is the single biggest schedule risk in this whole plan |
| **21 SEP** | **MVP: `c3t start/tasks/submit/check/notes`, attendance draft + SL confirm, `personal` profile, flag + script verification, coloured output.** First real exercise. | The Linux CLI PE is nearly ideal for the shakeout — the workspace container *is* the lesson |
| **23 SEP – 1 OCT** | `shared` profile + `artifact` verification | Covers HTTP/Web, and Python scripting produces uploadable artifacts |
| **6 – 8 OCT** | `c3t report`, hints, `manual` review; `c3t htb` / `c3t thm` self-reporting and `c3t thm set`; dashboard `/` and `/range` | The 8 OCT Docker lesson can legitimately study the platform's own compose files |
| **10 OCT review** | Multi-exercise mode, section standings and the HTB/THM nudge in the MOTD, **dashboard projector view live on :80** | First test of the platform under a full-team scored event, and the first night the room watches itself compete |
| **14 – 22 OCT** | Harden isolation; nmap-verify cadet separation; dashboard `/section` and `/async`, token auth on :443; verify remote access over the VPN | The Nmap lesson will find your network mistakes for you. Plan for that, and treat anything a cadet finds as a bug report rather than a problem |
| **29 OCT – 2 NOV** | `vm` profile, golden images, overlay workflow; provision the Samba AD DC and two Linux domain members | Feeds both 3 NOV and the AD-flavoured half of 20 NOV |
| **3 NOV** | Attack/defend range: four identical section VMs, `network.attack_from` exception, snapshot reset | Highest-value night of the semester and the one most worth rehearsing |
| **10 NOV** | Migrate any remaining exercise authoring into Gitea PRs | The Git lesson teaches the workflow the team is already using |
| **17 – 18 NOV** | `mode: assessment`, `c3t attest`, timing reports, `c3tctl export`; dashboard `/cadet` and `/season` | The `/cadet` page is what the placement conversation is held over |
| **21 NOV review** | Second scored event; compare against 10 OCT | |
| **1 DEC** | Nothing platform-side. The lesson runs *on* the range as a lab | Cadets build a wg0.conf between two range containers; C3T operates no tunnel of its own |

### Minimum viable for 21 SEP

Cut everything else. You need: Unix accounts, SSH key auth, `c3t-shell`, workspace
containers, `c3t start/tasks/submit/status`, the attendance draft, `c3t roster confirm`, and
one exercise directory with flag and script verification. Postgres and the API. No Gitea, no
hints, no VM profile, no reporting, no dashboard — those all have later deadlines above.

---

## 22. Acceptance tests

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

Run these before declaring any milestone done.

1. A cadet with only a team laptop and their submitted key can SSH in from the practice room
   and complete task 1 within three minutes of first login, with no verbal instruction beyond
   the login banner.
2. Cadet A's flag for task 1 is rejected for cadet B, and the rejection appears in the log.
3. From cadet A's workspace, `nmap` of cadet B's `/24` finds nothing.
4. From inside a target container, no packet reaches the campus gateway.
5. Killing `c3t-api` mid-practice loses no already-recorded completion; cadets see a clear
   error rather than a hang.
6. `c3t roster confirm` produces a section roster the Section Leader would be willing to sign.
7. `c3t report --week` output can be pasted into an AAR with only judgement added.
8. `c3tctl teardown` followed by `c3tctl deploy` for the same date completes in under five
   minutes and leaves no orphaned containers, networks or overlays.
9. Twenty-five simultaneous `c3t start` calls all return a ready instance within ten seconds.
10. The `offline/` bundle for one exercise is sufficient to run that night's PE with the
    server switched off.
11. `http://172.31.1.2/` loads with no credentials, shows tonight's section aggregates, and
    exposes no individual attendance or completion data.
12. `c3t web` produces a link that logs the browser in once, cannot be reused, and expires.
13. With `c3t-api` stopped, every dashboard page still renders last-known state with a stale
    banner and no stack trace.
14. `c3t htb root` is refused without a writeup attached, and the refusal says why.
15. A self-reported box claim and a Section-Leader-confirmed one are visibly different on
    `/async`.
16. The workspace shell is Kali and every tool named in the current exercise's cheat sheet is
    present without a cadet installing anything.
17. `c3t tasks` renders in colour over SSH, and `c3t tasks | cat` renders clean text with no
    escape sequences.
18. `NO_COLOR=1 c3t progress` is monochrome and still legible — every state readable from its
    word or marker alone.
19. A Section Leader can set a THM percentage for a cadet in their own section and is refused
    for a cadet in another section.

---

## 23. Decisions of record and what remains

*September 2026 plan, kept as written. The reasoning holds; where a detail differs from the running platform, the platform is right.*

### Settled

| Question | Answer |
|---|---|
| Ownership of the tryout stack | The CIC owns it. It may be reshaped or retired after 10 SEP at his discretion. |
| Approval authority for hosting vulnerable targets | The CIC is the approval authority. Approval is granted. |
| Remote access | The supported EECSNet Cisco VPN (section 5). |
| Network authority | C3T does not own the network but holds express permission to do what the mission requires within it. Isolation controls in section 13 are therefore self-imposed engineering discipline, not an external compliance gate — and they should be held to just as firmly. |
| Second virtual disk | Not required. The existing 501 GB is sufficient (section 3). Optional 250 GB only if the forensics library grows past four scenarios. |
| Workspace shell | Kali Linux, matching what cadets compete in (section 5). |
| HTB / THM tracking | Cadet self-report through `c3t`, Section Leader spot-check, surfaced on the dashboard. No scraping, no cadet API tokens (section 9). |
| Challenge hosting | Exercise definitions and challenge sources live in the BFE Gitea instance. |
| Terminal output | Colour over SSH is a requirement, with monochrome and non-TTY fallbacks (section 15). |
| Windows licensing | Avoided entirely. Samba 4 AD DC plus Linux domain members on the range; Windows and real AD exposure comes from Hack The Box, which every section is already assigned (section 12). |

C3T holds both the approval authority and general network permission, so the constraint on
this build is discipline rather than permission. Nobody outside the team will stop a target
from reaching the campus network, which makes the egress rules in section 13 and acceptance
test 4 load-bearing. Test them; do not assume them.

### Still open

1. **Who is the platform owner after the current CIC and XO graduate?** Write the runbook as
   you build, not after. This server has already outlived one team's institutional memory —
   the abandoned `proxmox` VM was the evidence. Name a successor
   before the spring assessment and have them do a full teardown-and-redeploy once while the
   current owner is still available to watch.
2. **GPU for 20 NOV.** Optional. Decide by late October if you want it in place for the
   Password Cracking lesson.

---

## 24. The spring: lab nights

*Added 10 December 2026, from the code as it runs.*

The fall taught from a deck and exercised on the range afterwards, and the range was barely
used: six hand-ins in a semester. The spring turns that round. For each skills night on the
CIC's calendar there is one **lab**, the same for every cadet, worked on the range from the
first minute, and the guide inside the lab is the lesson. A night with nothing to build (the
RF sessions, the competition work sessions, the hotwashes and reviews) is on the calendar
as a `session` and needs nothing from this machine but a login.

### What a lab is

A directory, `labs/<name>/`, in the platform repository, installed with the platform:

| File | What it is |
|---|---|
| `lab.yml` | The scenario, the objectives, the guide, the tools it uses, and the tasks with what each accepts |
| `files/` | Evidence every cadet gets, read-only, at `~/exercises/<practice id>/` |
| `target/` | A box of the cadet's own, if the lab has one: a compose file and an image built on this host |
| `checks/` | The checker behind each task that is graded by a script |
| `solve.sh`, `break.sh` | The solver that works every task with a cadet's tools, and the known-bad work every checker must refuse |
| `KEY.md` | The sheet for the cadet who leads the night: the timing, the brief, where it sticks |

[`labs/README.md`](../labs/README.md) is the authoring guide and `labtools.py` is the
contract, enforced: `make check` runs it, and a lab that fails it is never staged.

**Two tiers, not four.** A lab's tasks are `all`, the core that everybody finishes and the
range grades, or `stretch`, which is required of nobody and is where an experienced cadet
spends the second hour. `grey+`, `gold+` and `black` still mean what they meant for the
fall's exercises and for a section's Drill Board. "Finished the core" is what the dashboard
counts.

**Four ways to grade.** An exact `answer`; a `flag` that is different for every cadet and is
planted in that cadet's own box; a `script` that inspects what the cadet left in their home
directory; and `manual`, for stretch tasks only, because a hand-in that waits for a person
is how the fall's review queue went unread.

**What a cadet types.** `c3t lab` is the guide (and **Lab guide** in the browser is the same
text). `c3t start` gives them the evidence and their box. `c3t tasks`, `c3t submit 3
<answer>`, `c3t check 9`, `c3t hint 3`.

| Night | Lab | Box | Evidence |
|---|---|---|---|
| Tue 5 JAN | `range-check` | personal | small files |
| Thu 7 JAN | `pcap-analysis` | none | two captures |
| Tue 12 JAN | `log-analysis` | none | five logs from two machines |
| Thu 28 JAN | `windows-forensics` | | |
| Tue 2 FEB | `memory-forensics` | none | a memory image, held as an artifact |
| Thu 4 FEB | `web-exploitation-2` | personal | |
| Tue 9 FEB | `malware-triage` | | |
| Thu 11 FEB | `ir-capstone` | none | logs, a capture, a memory image (artifact), files from a disk |
| Tue 16 FEB | `pivoting-tunneling` | personal, three hosts | |
| Thu 25 FEB | `cryptography-1` | personal | ciphertexts and hashes |
| Tue 2 MAR | `rev-2` | none | programs and a firmware image |
| Thu 4 MAR | `osint` | personal | |
| Tue 9 MAR | `binary-exploitation-1` | | |
| Thu 11 MAR | `cryptography-2` | personal | intercepts |
| Tue 16 MAR | `active-directory` | | |
| Thu 18 MAR | `attack-defend` | | |
| Tue 23 MAR | `ncl-mock-game` | | |

`sudo c3tctl lab` prints this list from the live calendar, with each lab's state. A row
with nothing after the lab's name is a lab that was still being written on the day this
section was.

### Proven before it is staged

A lab reaches cadets only after this range has solved it. `sudo c3tctl lab prove LAB`
stages the lab under a name of its own, starts it on the real runner for the demo account,
runs `solve.sh` inside that real workspace, hands every answer to the grader a cadet's
answer meets, and then shows every checker the work in `break.sh`, which it must refuse.
The receipt, in `/srv/c3t/lab-proofs.json`, names three things: the lab's content, the
workspace image and the lab's own box images. Change any of them and the proof no longer
stands.

- `sudo c3tctl deploy --date DATE` stages a lab for its night, and proves it first if its
  proof does not stand. `c3t-deploy.timer` does that at 0300 the night before.
- `sudo c3tctl upgrade` proves again every lab the new commit changed. A rebuilt workspace
  image unproves all of them at once; of those, only the lab nights inside a week are
  proven on the spot and the rest wait for their own 0300.
- `sudo c3tctl doctor` has a check for it, **next lab**, and fails when the next lab night
  is close and its lab is not written, not proven or not staged. `c3tctl brief` lists the
  nights ahead that are not ready.
- A proof works as the demo account. It will not start during a practice, and two cannot
  run at once.

**Evidence too large for git.** A memory image is half a gigabyte. A lab names such a file
in `lab.yml` by its SHA-256, the range keeps the one copy under
`/srv/c3t/artifacts/labs/<lab>/`, and `sudo c3tctl lab evidence LAB FILE` puts it there
after checking it is that exact file. Two labs have one: `memory-forensics` and
`ir-capstone`. Those two files are in every backup snapshot and are **not** in the
repository or the offsite seed, so a range rebuilt from GitHub alone has to get them back
from a snapshot (`/var/lib/c3t/backups/NAME/artifacts/`). Failing that, each lab's
`image/make.sh` stages its incident again, and the answers have to be taken again from
what comes out: the lab's proof says which ones moved.

### A calendar that moves

`schedule.py` is the season as it was planned and stays that way. What actually happens to
it is recorded on the range, in `/etc/c3t/calendar.json`, by one command:

```
sudo c3tctl reschedule                          the calendar from today, and every change
sudo c3tctl reschedule move 7jan 8jan --reason "post-wide formation"
sudo c3tctl reschedule swap 2feb 4feb
sudo c3tctl reschedule undo 8jan
sudo c3tctl reschedule lead 12jan a.cadet
sudo c3tctl reschedule cancel 26jan --reason "snow"       and restore, to put it back
```

A practice keeps its id, its lab and its lead when it moves; a lab carries no date of its
own, so nobody edits one to move a night. The command refuses, and changes nothing, when
anybody already has a record against the practice, when either date is in the past, when
the new date is taken (`swap` exchanges two), or when a Drill Board for the old date has
been worked on. Section plans are filed for a date and stay with it; the command names the
ones that were filed so their Section Leaders can refile. The CIC, the XO and the coaches
can run it, from a shell or from **The calendar** in the `c3t` menu, and every change
records who made it and why.

### The room's screen

On a lab night the dashboard's first page is laid out for a projector: the four section
tiles beside **The lab, task by task**, which shows for each task how many have solved it
and how many took the hint. The page refreshes itself every fifteen seconds without
reloading, so it can stay up from 1630 to 1820 untouched. It shows counts, never who.

### Who may merge

Merge authority in Gitea follows the roster's roles and nothing else: the CIC and the
coaches administer and merge, the XO writes and merges, and whoever no longer holds a role
drops to what a cadet has the next time the roster syncs. The XO changed on 10 DEC 2026
and nothing was edited by hand but the roster.

