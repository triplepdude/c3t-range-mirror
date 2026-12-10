# AY27 Spring — the plan

> **Superseded in part, 10 DEC 2026.** The CIC set the spring's calendar on 10 DEC: twenty-
> eight practices from 5 JAN to 4 MAY, seventeen of them lab nights taught on the range and
> not from a deck. That calendar is `schedule.py`, the labs are under `labs/`, and how it
> all runs is section 24 of [`BFE-Server.md`](BFE-Server.md). What follows is the plan of
> 14 NOV as it was written. Its diagnosis in section 1 is the reason the spring is built
> the way it is; where its calendar or its content differ from `schedule.py`, the calendar
> is right.

Written 14 NOV 2026, against the fall semester as it actually ran rather than as it was
drawn up. Three things drive it: the range is barely used, the spring is CCDC season, and
this host turns out to have room for a desktop per cadet.

Calendar dates come from the USMA academic calendar for AY 2026-2027, which states that
events and dates are subject to change. Re-check before anything is promised to cadets.

---

## 1. The problem the spring has to fix

The fall platform works. Isolation is verified by probe, quotas hold, backups run, the
doctor passes, and a full rebuild from the public seed works. None of that is the problem.

| | |
|---|---|
| Active cadets | 20 |
| Submissions, whole semester | **6** |
| Cadets who ever submitted | **1** (a Section Leader) |
| Most recent submission | **21 SEP** |
| Cadets with any recorded action in the last 30 days | **0** |
| Best attended night | 6 of 20 logged in |

All six submissions are still unreviewed. The one cadet who did the work got no answer, and
nobody has submitted since. Any spring plan that does not start here is decoration.

**The rule for spring: every practice ends with something handed in, and every hand-in is
signed off that night.** Not next week. That night, in the room. A night where nothing is
handed in is a night that did not happen, and the brief should say so in those words.

---

## 2. Term shape

Classes run **5 JAN - 10 MAY 2027**. Term End Examinations are 11-15 MAY; graduation for the
Class of 2027 is 22 MAY.

Blocked out: 18 JAN (MLK), 15 FEB (Presidents Day), 26 MAR - 2 APR (spring break, with
Plebe-Parent Weekend 26-28 MAR), 5 APR, 23-25 APR (Sandhurst), 29 APR (Projects Day).

That leaves **33 Tuesday/Thursday slots**, against 27 practice dates in the fall. Tuesday and
Thursday are a proposal, not a given — the fall mixed Mon/Tue/Wed/Thu and two Saturdays. If
the team's spring commitments force different days, the shape below survives; only the dates
move.

Practice hours stay as they are: 1630-1635 admin, 1635-1715 main lesson, 1715-1820 Section
Leader's time, conditional release from 1750.

---

## 3. The arc

Eight of the thirty-three nights are team against team. Competition is the spine of the
semester, not a treat at the end of it.

### Block 0 — Reset and range habits (5-21 JAN, 6 nights)

| Date | Night | Point |
|---|---|---|
| 05 JAN | Spring kickoff | Everyone logs in and hands something in before they leave |
| 07 JAN | Your Kali desktop | The browser desktop goes live; no key, no client, no excuse |
| 12 JAN | Linux and the shell | First dynamic lab: every cadet gets different values |
| 14 JAN | Networking and services | Dynamic lab |
| 19 JAN | Recon and enumeration | Dynamic lab |
| 21 JAN | **Skirmish 1** | First team against team, deliberately small |

### Block 1 — Blue and red fundamentals (26 JAN - 25 FEB, 8 nights)

Hardening, logging and detection on the blue side; web and credential attack on the red.
Sections alternate roles so nobody spends the semester on one side.

26 JAN service hardening · 28 JAN logging and detection · 02 FEB web attack · 04 FEB
credential attack · **09 FEB Skirmish 2** · 11 FEB Windows and AD · 16 FEB AD attack paths ·
18 FEB persistence and hunting · 23 FEB **Skirmish 3** · 25 FEB injects and reporting

### Block 2 — CCDC season (2-25 MAR, 8 nights)

Regionals land here. Four scored engagements with business injects, each followed by an AAR
night where the teams fix what broke.

02 MAR **Engagement 1** · 04 MAR AAR and repair · 09 MAR **Engagement 2** · 11 MAR forensics
and IR under pressure · 16 MAR **Engagement 3** · 18 MAR network defence · 23 MAR
**Engagement 4** · 25 MAR pre-break AAR

### Block 3 — Depth and the championship (6-22 APR, 6 nights)

06 APR advanced exploitation · 08 APR **Skirmish 4** · 13 APR cloud and container attack and
defence · 15 APR **semifinal** · 20 APR final preparation · 22 APR **CHAMPIONSHIP**

### Block 4 — Wrap and handover (27 APR - 6 MAY, 3 nights)

27 APR awards and semester AAR · 04 MAY handover to AY28 leadership · 06 MAY final range
night

---

## 4. Dynamic labs

A static lab is solved once and then passed around. Every lab from 12 JAN onward is generated
from a seed:

    seed = HMAC(platform_secret, cadet_uid + exercise_id + task_id)

From that seed come the flag, the credentials, the port a service listens on, the user whose
hash cracks, the file that has to be carved. Two cadets working the same task see different
values, so an answer is worth nothing to anybody else and the Section Leader can grade a
number instead of a story. The flag derivation already works this way; the spring extends it
to the whole target.

For team against team, the seed keys on the team rather than the cadet: everyone on Gold sees
the same range, and Gold's range is not Black's.

---

## 5. Proving a lab works, end to end

The rule: **no lab reaches cadets until CI has solved it.**

Every exercise ships with a solver — a script that plays the cadet, start to finish, with no
human in the loop. CI stands the target up in the sealed worker, runs the solver, and the lab
is accepted only if the solver earns the points. It also runs the solver against a
deliberately wrong input and requires it to fail, so a checker that accepts anything is
caught.

This is what "end-to-end testability" has to mean in practice:

1. The target builds from the manifest, with no manual step.
2. The solver reaches the flag from a clean workspace.
3. The checker accepts the solver's answer and rejects a wrong one.
4. Teardown leaves nothing behind.
5. The whole run is repeatable from a different seed.

A lab that cannot be solved by a script cannot be graded fairly by a human either. The
existing CI already stands up targets in a sealed KVM worker and posts a status; it needs the
solver stage added to it.

---

## 6. Team against team

The fall had one attack/defend night. The spring has eight.

**Skirmish** (90 minutes, inside a normal practice). Two sections, one small service each.
Defend yours, reach theirs. Scored on uptime and on flags taken.

**Engagement** (a whole night). All four sections, each on an identical stack, scored on
service uptime, flags defended, flags captured, and injects answered. Injects are written in
advance and delivered on a timer — a change request, an incident report, a brief to
"management" — because CCDC scores those and cadets are always caught out by them.

**Championship** (22 APR). Bracket from the season's standings.

Scoring must be visible while it runs. A scoreboard on the projector is the single strongest
engagement lever available, and it costs one page on the existing dashboard.

---

## 7. A desktop for every cadet — measured, not estimated

> **Built and live, 1 DEC 2026.** `c3t desktop` prints a link and the desktop opens in a
> browser tab; `c3t console` does the same for the shell. Both were driven end to end in a
> real browser on this host before being called done. What the finished thing measures,
> against the estimates below:
>
> | | Estimated here | Measured live |
> |---|---|---|
> | Image | 10.9 GB | 13.8 GB, with Burp, Wireshark and Ghidra in it |
> | One desktop, nothing open | 114 MB | 309 MB |
> | With Firefox and a terminal | 458 MB | 762 MB |
> | With Burp, Wireshark and a terminal | - | 720 MB |
> | Ceiling per workspace | 2 GB proposed | 3 GB, 2 CPUs, 2048 processes |
>
> Twenty idle desktops are therefore about 6 GB, and twenty with a browser about 15 GB, on a
> host with 125. The rest of this section is the plan as written on 14 NOV.

The goal asked whether this host has the RAM. It does, with room to spare. Measured on
bitsforeveryone on 14 NOV:

| What | Result |
|---|---|
| Host | 125 GB RAM, 32 cores, 373 GB free disk |
| Image: Kali + XFCE + TigerVNC + noVNC + Firefox | 10.9 GB, against 10.2 GB for the shell-only image |
| One idle desktop | 114 MB |
| One desktop with Firefox and a terminal open | 458 MB |
| **20 desktops running at once** | **20 of 20 live, 2.1 GB total, ~105 MB each** |
| Memory still free with all 20 up | 121 GB |

Twenty desktops cost about **2 GB idle**, and roughly **9 GB** with everyone running a
browser. Budgeting a generous 2 GB ceiling each gives a 40 GB worst case against 121 GB
available. Containers from one image share their read-only pages, which is why the real cost
is far below twenty times one desktop.

**Recommendation: build it.** Raise the per-workspace ceiling from 768 MB to 2 GB and add the
desktop to the existing workspace image.

Architecture, keeping everything that already works:

- **The shell stays the default.** `c3t-shell` over SSH is unchanged. The desktop is
  additive, for the nights that need Burp, Wireshark, Ghidra or a browser.
- **The desktop is reached from a browser.** noVNC over the existing nginx edge, behind the
  same authenticated single-use link `c3t web` already issues. No VNC client to install and
  no second password: VNC listens on localhost inside the container only, and the proxy is
  the only way in.
- **One session per workspace**, started on demand rather than at boot, so a cadet who never
  opens the desktop costs nothing.
- **The home directory is the same bind mount**, so shell and desktop see one filesystem and
  nothing a cadet writes depends on which one they used.

Risks worth naming: the image grows by 700 MB, so the nightly recycle pulls more; Firefox
inside the workspace gives a route to the internet that the shell made awkward, so the
AI-watch rules need thought before it ships; and a desktop invites heavier tools, so the
1 GB-outside-home reset threshold will need raising.

---

## 8. What to do first

1. **Clear the review queue.** Six submissions, eight weeks cold. Tonight.
2. **Put engagement on the front of the brief**: submissions this practice, cadets who logged
   in and typed nothing, days since the last hand-in.
3. ~~**Build the desktop** behind the existing authenticated link~~ - built 1 DEC; it is
   ready for 07 JAN and needs only to be shown to the room.
4. **Add the solver stage to CI**, so no spring lab ships unproven.
5. **Write the generator for dynamic labs**, seeded per cadet and per team.
6. **Build the scoreboard page** before the first skirmish on 21 JAN.

Open questions for the CIC, which the plan deliberately does not assume:

- Tuesday/Thursday, or different days in the spring?
- Who leads each section after the Class of 2027 graduates?
- Which CCDC regional, and on what date, so the season points at it?
