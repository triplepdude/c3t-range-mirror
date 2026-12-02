"""The four role manuals, as prose.

Rendered to Word by docs/manualgen.py. Kept as text and not as four .docx files so that a
change to what somebody has to do shows up in a diff as a change to the sentence that says
so. If you change the platform and not this file, you have made the manual wrong.

Markup: `# ## ###` headings, `- ` bullets, `1. ` numbers, `| a | b |` tables, ``` blocks,
`> ` callouts, `**bold**` and `inline code`. That is the whole vocabulary, on purpose.
"""

FOOTER = 'C3T AY27 - BFE-Server 172.31.1.2 - rebuild with: make manuals'

CADET = {
    'filename': 'C3T-Cadet-Handbook.docx',
    'eyebrow': 'Cyber Competition Team - AY27',
    'title': 'Cadet Handbook',
    'subtitle': 'Everything you need for a practice night, in the order you need it.',
    'accent': '2F5D50',
    'footer': FOOTER,
    'body': r"""
## The night, in one paragraph

Practice runs 1630 to 1820. You connect to the range, your Section Leader takes attendance,
the whole team gets the main lesson, your section gets its own block, and the last half hour
is the practical exercise you hand in before you leave. You do all of it from one SSH session
and one command: `c3t`.

> Attendance opens at **1620**, ten minutes before the night. Log in early and it counts.

## Getting on the range, the first time

1. Connect to the EECSNet VPN. Nothing below works without it.
2. Make an SSH key if you have not: `ssh-keygen -t ed25519`. The file ending `.pub` is the
   public half - that is the one you hand over. The other one never leaves your laptop.
3. Open a pull request adding your `.pub` file to the `c3t-roster` repository in Gitea.
4. Wait for it to merge. Within five minutes of the merge your account exists.
5. `ssh yourname@172.31.1.2`

Your username is your first initial, a dot, and your surname: `a.cadet`. If your key has not
merged yet, ask your Section Leader for the shared demo account so you can do the work
tonight - it just does not count toward your record.

### If the login fails

| What you see | What it means |
|---|---|
| Connection timed out | The VPN is down, or you are not on it |
| Permission denied (publickey) | Your key has not merged yet, or you are offering a different key |
| Account disabled or roster out of sync | Your row left the roster. Ask the XO |
| Range unavailable | The platform is down. Your Section Leader has the paper version |

## The one command

Type `c3t` and press Return. You get a menu. Move with the **arrow keys** or **h j k l**, or
just press the **number** beside the thing you want. Escape goes back, `q` quits.

Every menu item is a real command, and the menu prints the command before it runs it. After a
few weeks you will be typing them directly, which is the point.

| Command | What it does |
|---|---|
| `c3t welcome` | The card you get at login: tonight, where you are, and where to start |
| `c3t status` | Tonight at a glance: are you marked present, what is open, what is left |
| `c3t start` | Starts tonight's exercise and brings up your target if it has one |
| `c3t tasks` | The task list, and which ones you have finished |
| `c3t drills` | Tonight's Drill Board for your own section, and how to hand each one in |
| `c3t boards` | Every section's Drill Board tonight, and the number that opens each |
| `c3t decks` | The published slide decks and the link to each, to open on your laptop |
| `c3t decks --all` | Those, plus every night that has already gone by |
| `c3t submit 3 FLAG` | Hand in a flag or a one-line answer for task 3 |
| `c3t check 3` | Run the automated checker against your work on task 3 |
| `c3t upload 3 file` | Hand in a file for task 3 |
| `c3t notes` | Write the deliverable. Opens your editor |
| `c3t evidence` | A link to upload a screenshot from your laptop |
| `c3t extend` | Buy your target more time |
| `c3t reset` | Rebuild your workspace. Your files survive |
| `c3t history` | Every submission and every night you have trained |
| `c3t exercises` | Tonight and everything still ahead, and the short number that names each |
| `c3t exercises --all` | Those, plus the nights already behind you |
| `c3t --exercise 7 tasks` | Work a different night by its number |
| `c3t hint 2` | Take a hint on a task, recorded against your work |
| `c3t attest` | The no-AI affirmation, before an assessment night |
| `c3t async` | Everything asynchronous: HTB, TryHackMe, what is due |
| `c3t web` | A single-use link to your record in a browser, good for five minutes |
| `c3t desktop` | The same link, landing on your own Kali desktop in a browser tab |
| `c3t console` | The same link, landing on your shell in a browser tab, tonight's tasks under it |
| `c3t htb` | Where you are on your Hack The Box box |
| `c3t howto` | This handbook, in your terminal. `c3t howto sl` reads another role's. In a browser it is at `https://172.31.1.2/handbook`, and that page needs no login |
| `c3t help` | The whole list |

### Which command hands in which task

`c3t tasks` prints the right command under every task, so you never have to remember this.
It is here for when you want to type it straight.

| The task says | You hand it in with |
|---|---|
| a flag, or a one-line answer | `c3t submit 3 <your answer>` |
| there is a checker | `c3t check 3` - it runs against your work in place |
| a file, a capture, a screenshot | `c3t upload 3 report.txt` |
| **hand-checked by your Section Leader** | `c3t upload 3 notes.txt` - upload your evidence, and it goes into your SL's review queue |

That last row is the one people miss. "Hand-checked" does not mean there is nothing for you
to do: your Section Leader cannot sign off work they cannot see. Upload what you were asked
to hand in - the commands you ran and their output, in a plain text file is fine - and it is
filed for review. Nothing you do not upload can be marked.

If you are not sure what to put in the file, the task text says: everything after **Hand in:**
is the list.

## Your workspace

You do not get a shell on the server. You get your own container, on your own network, with
Kali tools, `sudo` without a password, and a home directory that is yours.

- **Your home directory survives everything.** `c3t reset`, the nightly rebuild at 0005, a
  crash. Anything in `/home/cadet` is kept.
- **Anything you install does not.** The container is rebuilt from the image every night, so
  a package you `apt install` is gone in the morning. Reinstall it, or script it.
- **What a slide shows is installed.** Every command in a lesson's code blocks and cheat
  sheet is checked against the image when it is built, `gdb`, `gcc`, `wg` and `vol` included.
  If one answers `command not found`, that is a fault in the range and not in you: tell your
  Section Leader.
- **/tmp is scratch.** 512 MB, in memory, gone at the rebuild. You can build and run things
  there.
- **You have 10 GB.** At 10 GB you get a warning; at 11 GB writes start failing. `du -sh *`
  in your home tells you what is big.
- **You cannot reach another cadet.** Not their workspace, not their target. That is enforced
  in the firewall, not by politeness.
- **scp and sftp are closed.** Use `c3t evidence` to get a file in, and
  `c3t review --download <hash> --output name` to get one back out.

### A desktop, when the night needs one

Most nights are the shell. Some are not: Burp on the web nights, Wireshark for packet
analysis, Ghidra for reversing, and a browser to drive them. For those your workspace has a
desktop, and you reach it from the browser you already have.

```
c3t desktop
```

prints a link. Open it on your laptop within five minutes and your Kali desktop is in the
tab: the same machine as your shell, the same files, the same account. There is nothing to
install and no second password. The link works once; the tab stays signed in for twelve
hours.

- **It fits the window.** Resize the browser and the desktop follows. **Fullscreen** also
  hands it the keys a browser normally keeps, such as Ctrl+W, in Chrome and Edge.
- **The tools are on the panel.** Terminal, Firefox, Burp, Wireshark and Ghidra are one
  click each across the top, and everything else is under the Kali menu at the left end.
- **Tonight's tasks** opens the task list beside the desktop, and it keeps itself current.
- **Copy and paste** between your laptop and the desktop goes through the clipboard panel
  in the handle on the left edge of the screen.
- **Its browser reaches the internet, not the range.** Hack The Box and documentation
  open in the desktop's Firefox. The dashboard and the slide decks do not, on purpose: keep
  those in your laptop's browser, beside this tab.
- **There is no screen lock**, because your account has no password to unlock one with.
  Close the tab when you are done. The desktop keeps running until the nightly rebuild.
- **Shell, Desktop and My record** are tabs across the top. `c3t console` lands on Shell:
  your terminal on top and tonight underneath, for a laptop with no SSH client.
- If the page says your workspace is not running, log in over SSH once and reload.
- If the desktop looks wrong or stops answering, `c3t reset` rebuilds the workspace under
  it. Your files are kept.

## Flags are yours alone

Every flag is computed from your account, the exercise and the task number. Two cadets
working the same task get different flags, and handing in somebody else's is rejected by the
platform before a human ever sees it. There is no version of copying a flag that works, so
the only thing it can do is put your name next to an attempt to cheat.

## Tiers: what you actually have to do

Tasks are labelled `all`, `grey+`, `gold+` or `black`. The sections are a ladder - red, then
grey, then gold, then black - and a higher section does everything below it too.

| Your section | The tasks you are required to finish |
|---|---|
| Red | every `all` task |
| Grey | `all` and `grey+` |
| Gold | `all`, `grey+` and `gold+` |
| Black | everything, including `black` |

Anyone may attempt anything above their tier and it counts. Nobody is stopped from trying.

## The practical exercise, inside your section block

The PE is mandatory and it is what your Section Leader signs off before you are released. Two
things get you through it:

- Hand in each task as you finish it, not all at the end. A crash at 1815 costs you nothing
  if the work is already in.
- `c3t notes` writes the deliverable. It opens **vim**. If that is not your editor, run
  `c3t profile --edit` once and change the `editor` line - the file lives in your home, so it
  survives every rebuild.

> Your draft is kept at `~/.c3t-draft.md`. If the submission fails, the writing is still
> there. Nothing you typed is ever thrown away because the network blinked.

## Between practices: HTB and TryHackMe

Each section has a Hack The Box machine per window and a TryHackMe path. It is asynchronous
work and it is graded.

```
c3t htb              where you are, and how many days are left
c3t htb start        you have begun
c3t htb user         you have the user flag
c3t htb root --notes root, and it opens the editor for your writeup
c3t evidence         a link to upload the screenshot from your laptop
c3t thm 55           you are 55% through your path
```

A claim is not a completion. Your Section Leader reads the writeup and confirms it. A root
claim without a writeup is refused by the platform - that is not a policy somebody enforces,
it is a thing the command will not do.

Whether AI is allowed on a given box is set per window and per section, and it is printed in
`c3t htb`. Read it before you start.

### Connecting to the Hack The Box VPN

Your workspace can run the Hack The Box VPN, so you can work the box from the same Kali you
use at practice. scp is closed, so the `.ovpn` comes in by pasting: download it from Hack The
Box on your laptop, open it in a text editor, copy all of it, and paste it into a file in your
home directory.

```
nano ~/htb.ovpn                                  paste, then Ctrl-O, Return, Ctrl-X
sudo openvpn --config ~/htb.ovpn --daemon --log ~/htb-vpn.log
ip -br addr show tun0                            a 10.10.x.x address means you are on
sudo pkill openvpn                               disconnect
```

The file is in your home, so it survives every rebuild. The connection does not: after
`c3t reset` or the nightly rebuild at 0005, run the `openvpn` line again. If it says
`Cannot open TUN/TAP dev /dev/net/tun`, your workspace was built before it had the VPN device;
`c3t reset` rebuilds it with one and keeps your home.

## No AI during practice

Between 1630 and 1820 there is no AI assistance, and DNS lookups to the well-known AI
platforms from range workspaces are logged and reported to the CIC. This is not a trap; it is
written here so nobody can say they did not know. Ask the person next to you instead - that is
what the room is for.

## Making it yours

`c3t profile --edit` writes `~/.config/c3t/profile`, where you set your editor, whether there
is colour, and whether the menus draw at all. It is plain text with the defaults commented,
it lives in your home directory, and it survives every rebuild.

## When something is wrong

| Symptom | Do this |
|---|---|
| The target will not come up | `c3t reset`, then `c3t start`. Then tell your Section Leader |
| A checker says no and you are sure | `c3t upload` the evidence and tell your SL. A human can override any verifier |
| You ran out of disk | `du -sh ~/*`, delete what is big, then `c3t reset` |
| You deleted something important | Your home is backed up on Sunday mornings, not continuously, and the two newest copies are kept. Files over 50 MB and anything under `.cache` are not in it. Tell the XO today, not next week |
| The whole range is down | Your Section Leader has the paper version of tonight's PE. The night goes ahead |
""",
}

SECTION_LEADER = {
    'filename': 'C3T-Section-Leader-Field-Manual.docx',
    'eyebrow': 'Cyber Competition Team - AY27',
    'title': 'Section Leader Field Manual',
    'subtitle': 'You sign for your people, you teach your own block, and you grade what they hand you.',
    'accent': '8A5A2B',
    'footer': FOOTER,
    'body': r"""
## What you own

Four things, and nobody else does them for you:

1. **Attendance.** You are not confirming a screen. You are signing for your people.
2. **The 1715 block.** Sixty-five minutes, your section, at your section's level.
3. **Sign-offs.** The PE and the Hack The Box claims. A claim is not a completion until you
   say it is.
4. **The report to the XO at 1630** - roster, uniform and equipment, AAR status, plan status,
   award nomination.

> Your section is a rung on one ladder: red, grey, gold, black. Black must be able to do
> everything red can. Teach up from the floor, never sideways.

This manual is also a command: `c3t howto` prints it in whatever terminal you are sitting at,
and `c3t howto cadet` shows you what your cadets were told.

## The night

| Time | You |
|---|---|
| 1620 | Attendance opens. Logins from now on count |
| 1630 | `c3t roster`, then report to the XO |
| 1635-1715 | Main lesson, whole team. You are a cadet in the room |
| 1715-1820 | Your block, start to finish. Your Drill Board or your own three drills, then the PE |
| 1750-1820 | Conditional release. You grade, you sign off, you release |

## Attendance

`c3t roster` opens a screen. The rows are already filled in from who actually logged in -
that is evidence, not a guess - and you correct it.

| Key | What it does |
|---|---|
| arrows or `j` `k` | Move between cadets |
| `p` `l` `x` `a` | Present, late, excused, absent |
| left / right or `h` `l` | Cycle through the four |
| `e` | Write a note - required for excused, and read by the XO |
| a digit | Jump straight to that row |
| `u` | Undo a row back to what the platform had |
| `s` | Save |
| Escape | Leave without saving |

Then `c3t roster confirm`. Until you confirm, nothing is signed.

Typed, when you are in a hurry:

```
c3t roster confirm --present a.cadet --late s.smith \
                   --excused z.ning "ACFT retest"
```

Excused needs a reason. That is not bureaucracy: it is the thing the XO reads when somebody
has missed three nights and nobody remembers why.

## Your 1715 block

You have two ways to run it, and they are not equal.

### Just teach it

Show up and teach. The deck already has three default drills for your section, written for
your level. Nothing is required of you in advance. This is a perfectly good week.

### Write a plan

A plan replaces those three drills with your own, puts them on the projector, and becomes a
**Drill Board** on the range at 1715 - a real thing your cadets run `c3t` against, that you
sign off individually.

```
c3t plan
```

Merge it and then do nothing. Nobody rebuilds anything for you and you send nobody a file.
Every lesson in the next seven days has a deck on the web already, built from whatever is
merged at the time - so you can read ahead, and see what the main lesson will cover before
you write drills against it. Your board is compiled at 1545, and your slide is rebuilt at
1550 and **again at 1705**, so
merging at 1650 on the day still puts your drills on the projector before the block. Every
deck is published at **https://172.31.1.2/decks/** as it is built, which is where you open it
on the night and where a cadet who missed it goes afterwards. Your drills and your name are
on your section's slide; the accepted answers for a graded drill are never rendered into a
deck. If you merge later than 1705, ask the XO for `sudo c3tctl deck --date today`.

When you teach the main lesson, present from PowerPoint: the lesson slides build one bullet per
click, and the video slides play their clip in the slide (the laptop needs the internet; the
link under each clip opens it in a browser if not). The speaker notes say how many clicks each
slide takes.

That is the whole interface. It asks you questions - the date, your three drills, what each
one is checked by, whether you want a box - and writes the answer. It validates before it
stores, so you find out about a mistake while you are sitting there, not the night it runs.

`c3t plan --show` prints what you have written so far. Run `c3t plan` again for the same date
and it updates the same pull request.

### What "checked by" means

For each drill you pick one of three, and the difference is who does the checking:

| Grading | What the cadet does | Who decides |
|---|---|---|
| **You look at it** | Shows you the work | You, in the room |
| **A flag on the box** | Finds a string and hands it in | The platform, instantly |
| **An answer you name** | Types a short answer | The platform, against the answers you listed |

A flag is per-cadet: the platform computes a different one for every account and plants it,
so a copied flag is rejected before you ever hear about it. An answer is matched with
whitespace collapsed and case ignored, so `FIND` and `find` both pass, and you list every
form you would accept.

### Asking for a box

You do not write a machine. You name one:

```
target: api-box         bearer tokens, ids nobody checks, errors that say too much
target: capture-box     broadcast chatter to sniff and a saved capture to open
target: creds-box       an account export to crack, and the service it opens
target: crypto-box      a timed encoding gauntlet that needs a script, not typing
target: files-box       files that lie about what they are, and a parameter that reads paths
target: git-box         a site deployed with its .git attached, and a deleted credential
target: hardening-box   a host that publishes its own configuration, with real findings in it
target: linux-box       services to find, users to enumerate, a backup agent to abuse
target: service-box     raw line protocols on lying ports, and one only a UDP scan finds
target: web-box         a login, a search box, and an export that reads files
```

Your cadets each get their own copy, on their own network, for the block. Each box's entry in
`sections/TARGETS.yml` lists the places a flag can be hidden on it, and every one of those
places is somewhere a cadet can actually get a file out of over the network - your cadets
never get a shell on a box, so the label on each place tells you the route to write the drill
to. If you want
something the catalogue does not have, describe it in words - `c3t` has a box request that
goes to the CIC, who builds it. You never write a Dockerfile and you never name an image.
That is the line: we trust you with the training, and the platform keeps you away from the
parts where a typo takes the range down.

### What happens after you write one

1. You run `c3t plan`. It is stored.
2. Within five minutes the platform opens a pull request in `c3t-lessons`.
3. The XO reads it and merges it.
4. At 1545 the platform compiles it into your Drill Board.
5. At 1715 your cadets run `c3t --exercise board tasks`.

A plan that is not merged is not a board. If it is 1600 and yours has not merged, ask the XO
now, and teach it off the projector if it does not land - the block runs either way.

## Grading the PE

`c3t progress` shows your section, task by task. You never pass `--section`: the platform
already knows which one is yours.

```
c3t review                  pick a cadet, pick a task, accept, reject or part marks
c3t --exercise board review a.cadet --task 2 --accept --reason "explained the flags"
c3t --exercise board review a.cadet --task 8 --accept --score 12 --reason "no SUID section"
c3t report --week           your section's week, for the AAR you owe the XO
```

Say what you saw. The reason is the record, and in three months it is the only thing that
tells anybody why.

You can override any automated verifier in either direction. The machine is faster than you
and you are right more often than it is.

### The offline bundle

Every exercise has one, and it is also your answer key: what a correct answer looks like for
each task, the usual place cadets get stuck, and what to collect at the end. Read it before
1750. If the range is down, that sheet **is** the night - the block goes ahead on paper.

## Hack The Box

`c3t htb review` is the same shape as the PE review. A cadet claims, you read the writeup, you
confirm or reject.

- A root claim without a writeup is refused by the platform, not by you.
- Any new claim clears an existing sign-off, so a cadet cannot re-claim their way past you.
- Whether AI was allowed is set per window and per section. Check it before you confirm.

## The five things that go wrong

| It happens | You do |
|---|---|
| A cadet's key never merged | Shared demo account tonight, chase the pull request tomorrow |
| Your plan did not merge | Teach off the projector. The block does not depend on the range |
| A target will not start | `c3t reset` then `c3t start`. Then tell the XO |
| A verifier is wrong | `c3t review ... --accept --reason` and move on |
| The work is most of the way there | `--score N` awards part of the task's points; `accepted` still says whether they met the bar |
| The range is down entirely | The offline bundle. Collect names against tasks on paper, give it to the XO the same night |

> Nothing on this page requires the range to be up. That is deliberate. The range makes the
> night better; it is not what makes the night happen.
""",
}

XO = {
    'filename': 'C3T-Executive-Officer-Manual.docx',
    'eyebrow': 'Cyber Competition Team - AY27',
    'title': 'Executive Officer Manual',
    'subtitle': 'You own the machine that runs the programme. Five minutes at 1700 prevents most of what goes wrong.',
    'accent': '2C4A6E',
    'footer': FOOTER,
    'body': r"""
## Start here, every time

```
sudo c3tctl brief
```

`c3t howto` prints this manual in your terminal, and `c3t howto cic` or `c3t howto sl` shows
you what the other roles were told.

One list, from Gitea, the platform and systemd together, sorted into what to do before you
leave the terminal, what to do before tonight, and what can wait. The same list is in your
login banner and in the `c3t` menu - one computation behind all three, so they cannot tell
you different things.

An item goes away when the thing it describes does. For the ones you have read and are not
acting on yet:

```
sudo c3tctl brief --clear 3       acknowledge item 3 for a week
sudo c3tctl brief --clear         acknowledge everything shown
sudo c3tctl brief --restore       bring it all back
```

An acknowledgement is keyed to what the item says, so a renamed pull request or a disk warning
crossing the next threshold comes back on its own.

## The 1700 check

```
sudo c3tctl doctor
```

Services, this host, tonight. It checks the compose project, the API, the runner, free disk,
sshd, user quotas, the firewall hook, the workspace image, whether any C3T unit has failed,
how old the newest backup is and whether it has been restored, and how the last canary went.
It takes about five seconds and it is the single highest value thing on this page.

The canary is the one check that uses the range and does not merely ask after it:

```
sudo c3tctl canary
```

It logs in as the demo account the way a cadet does - ssh, the login card, a sign-in link, the
browser shell, the browser desktop - types a command into the shell and reads the answer. Then
it runs the live isolation probes, so "two cadets cannot reach each other" is proven daily
and not only when somebody remembers `doctor --network`. It runs by itself at 1500 every
day, eighty minutes before the first cadet tries the same thing.
If it stops at any step, that step is in the brief and on the dashboard as action required
now, in words that say where a cadet would be stopped. With the demo account switched off it
has nobody to log in as, says so, and is not a failure.

After changing anything a browser draws, run `sudo c3tctl canary --browser`. It opens the
shell and the desktop in headless Chromium, types into one and looks at the other, and fails
on anything the browser itself objects to. It takes about half a minute.

Everything else that needs you is on the dashboard as well as in the terminal. Sign in with
`c3t web` and the **Range** page carries the same list as `sudo c3tctl brief`, with a red
banner on every page while something needs action now.

All of that waits to be looked at. To be told instead, give the range a Discord or Slack
incoming webhook:

```
sudo nano /etc/c3t/config.yml          alert_webhook: https://discord.com/api/webhooks/...
sudo c3tctl brief --test-alert         one message that says it is a test
```

It is one-way and it says very little: when the platform itself starts needing somebody - a
failed unit, a stale backup, a full disk, a canary that could not log in - it posts that
item's one-line summary, once, and posts again when everything is clear. Nothing about a
cadet is ever sent. The URL is a credential, so it stays in `/etc/c3t` and is never written
into the public rebuild seed. Set it to `disabled` if you would rather not be told, and the
brief stops asking.

`sudo c3tctl doctor --network` additionally proves the isolation properties live: that two
cadets cannot reach each other, that a workspace reaches the API and nothing else, and that a
target has no route off the host. It needs at least one cadet workspace to exist.

## Your week

| When | What |
|---|---|
| Daily 1630 | Take the four confirmed rosters from the Section Leaders |
| Daily 1700 | `sudo c3tctl doctor`, then stage tonight if the brief says it is not staged |
| Weekly | Merge each section's training plan in `c3t-lessons` |
| Weekly | Collect AARs; produce the consolidated report for the CIC |
| Weekly | Collect award nominations from Section Leaders |
| Per practice | Deploy tonight's exercise if the 0300 timer has not |

## Two queues, and they are not the same queue

| Repository | A pull request causes | Who reads it |
|---|---|---|
| `c3t-lessons` | A YAML parse, and a Drill Board at 1715 | You, weekly |
| `c3t-exercises` | Code running in a sealed KVM worker | You, before it can ever be staged |
| `c3t-roster` | An account existing | You, whenever one arrives |

Merging a plan is low-risk and frequent. Merging an exercise is the gate on everything the
range will execute. Do not let the frequency of the first make the second feel routine.

### Merging without leaving the host

```
sudo c3tctl approve --list              what is open, and whether CI is green
sudo c3tctl approve c3t-roster 3        approve it and merge it
```

It is a real review under your own account, recorded on the pull request, and CI must still be
green. It needs your own Gitea token in `/etc/c3t/gitea-approver-token`, made once. Run it
with no arguments and it tells you how.

> You cannot approve your own work, at any privilege level. That is Gitea's rule and it is not
> one the platform can or should route around. Your own changes go to the CIC or a coach.

## Is tonight ready?

One screen, before anything else:

```
sudo c3tctl range                      tonight
sudo c3tctl range --date tomorrow       the next practice, before it matters
sudo c3tctl range --json                the same facts, for a script
```

It shows the Practice Exercise, the four Drill Boards, the deck, and what is actually running
right now - read from the database, from Docker and from libvirt rather than from any one of
them, because they disagree and the disagreement is the thing worth seeing. Anything missing
is printed as the command that would fix it. It reads and never writes.

It is in the menu too, first under **Tonight's range**.

## Presenting the deck

The lesson slides build as you click: each bullet on its own, then the terminal, then the notes
at the bottom. Diagrams arrive one step at a time, and check questions one at a time. Ask the
room before you click; the speaker notes on every such slide say how many clicks it takes.

A video slide plays its clip inside PowerPoint when you click the frame, and stops on its own at
the end of the clip. The presenting laptop needs the internet for that. If a clip will not play,
the link under it opens the same clip in a browser. Present from PowerPoint: other viewers may
show every build at once and the video as a still picture.

## Replacing tonight's deck

The deck is built from the plans the XO merged, and that is almost always what you want -
merge and do nothing. When it is not (a guest instructor's slides, a rebuild you cannot wait
for), Section Leaders and above can put a .pptx on the web themselves:

Run `c3t web`, open the link, and choose **Replace a deck**.

Three things worth knowing before you do:

- **One deck covers the whole night, including every section's slide.** Replacing it replaces
  all four sections. It is the team's deck, not yours.
- **It is checked before it goes up.** It must be a real .pptx, and it may not print the
  accepted answer to any graded drill for that night - `/decks/` has no login in front of it,
  so a deck that gives an answer away gives it to everybody. A refusal names what leaked.
- **The deck you replaced is kept**, and an uploaded deck is not overwritten by the 1550 or
  1705 rebuild. To go back to the built version: `sudo c3tctl deck --date 21SEP2026 --force`.

## Staging a night

A merge is not a deployment. `c3t-deploy.timer` stages tomorrow at 0300; anything merged after
that is yours to stage:

```
sudo c3tctl sections --date 21SEP      compile merged plans into Drill Boards
sudo c3tctl deploy --date 21SEP2026    stage the approved exercise
```

`sudo c3tctl archive` folds nights that have gone by out of the published decks page.
`c3t-archive.timer` runs it daily at 0345 and you should not need to. The listings and the
menus archive themselves against today every time somebody looks; the decks page is a static
file with no script allowed, so its "earlier nights" fold is only right when something
rewrites it.

`deploy` refuses unless the exact merged commit carries a green `c3t/exercise` status posted by
the platform account. It never rebuilds a Dockerfile or pulls a tag after approval. If it
refuses, the answer is to fix the exercise, not to work around the refusal.

## People

```
sudo c3tctl roster show                              who is on it, and who can log in
sudo c3tctl roster sync                              apply the merged roster now
sudo c3tctl visitor enable visitor01 --name 'A Guest' --section gold \
     --expires 2026-10-15 --generate     they have no key; this makes one
sudo c3tctl visitor list
sudo c3tctl demo status                              the shared demo account
```

The roster syncs itself within five minutes of a merge; that command is for when you do not
want to wait. Visitor slots are indices 21 to 25 and they expire on the date you set - the
reaper wipes the home. A guest usually has no key on this range, so `--generate` makes a pair
and prints the private half for you to hand them. `--key-text 'ssh-ed25519 AAAA... them'`
takes a line they pasted to you, and `--key FILE` reads one off disk. All three end at the
same place: a bare public key, validated by the roster's own checker. The shared demo account takes effect at once: who turned it on is
written to `/etc/c3t/demo-account.json` and to the journal, and it sits in your brief for as
long as it is on.

## The reports

```
sudo c3tctl report --week          the consolidated report for the CIC
sudo c3tctl report --date 21SEP    one night
sudo c3tctl export --semester fall26 > fall26.json
sudo c3tctl plans                  carry section plans to Gitea now
sudo c3tctl key                    tonight's answers, for whoever is marking
sudo c3tctl deck --date today      rebuild tonight's slides from the merged plans
sudo c3tctl deck list              what is published at /decks/, and when it was built
sudo c3tctl backup                 a snapshot now, rather than waiting for Sunday
sudo c3tctl restore --verify       rehearse restoring the newest snapshot; touches nothing live
sudo c3tctl monitor                take a health reading for the dashboard
sudo c3tctl canary                 log in as the demo account and use the shell and desktop
sudo c3tctl upgrade --from DIR     move the range to the commit checked out in DIR
sudo c3tctl prune                  old build cache and superseded workspace images
sudo c3tctl htb load FILE          load a reviewed Hack The Box export
sudo c3tctl thm set a.cadet 55 --path NCL     record a TryHackMe percentage
sudo c3tctl schedule sync          teach the range a changed calendar
sudo c3tctl retire --exercise ID   drop a staged exercise the calendar dropped
```

### When the calendar changes

Dates move. Use `practices.py` in the platform repository rather than editing `schedule.py` by
hand - it keeps the weekday and the HTB window index in step with the new date and prints the
four commands that carry the change outward, in the order they have to happen.

```
python3 practices.py list                 every date, its lesson, lead and HTB window
python3 practices.py move 21SEP 22SEP     one practice to another date
python3 practices.py swap 21SEP 23SEP     exchange two
python3 practices.py lead 21SEP LeaderC      change who teaches it
```

Then `make check`, `make export`, `make`, a pull request, and `sudo c3tctl schedule sync`.

A practice that already holds attendance is history and should not move. If a night was staged
before the lesson changed, `sudo c3tctl retire --exercise <id>` removes the old one - it
refuses the moment anybody's work is attached, and names what it holds.

Sections are replayed from the section a cadet was in on the night in question, not the one
they are in today, so an old report does not change when the roster does.

## Updating the range

The platform is a git repository and the range runs a copy of one commit of it, installed
under `/opt/c3t`. To move the range to a newer commit:

```
cd ~/ay27-practical-lessons && git pull
sudo c3tctl upgrade --from ~/ay27-practical-lessons --dry-run     what differs, and what it means
sudo c3tctl upgrade --from ~/ay27-practical-lessons               do it
```

It works out what each changed file means - an image to rebuild, a service to restart, the
proxy to reload - and then builds every image that would change from your checkout before it
touches anything, so a commit that does not build costs you nothing. It will not restart the
API or the runner while a practice is in progress or about to start. When it has finished it
runs `doctor` and `canary` and tells you if the range it left behind does not pass.

Three things it will not do, each on purpose. It refuses a checkout with uncommitted changes,
because the range is stamped with the commit it runs. It stops, having changed nothing, if the
commit alters what only bootstrap applies: the compose file, the database schema, sshd,
sudoers. And it does not push the rebuild seed; run `sudo c3tctl offsite --push` afterwards
so the seed names the commit you are now on.

Do not copy files into `/opt/c3t` by hand. That is how the handbook `c3t howto` prints came to
be three commits behind the one in the repository.

## Backups, and what they are for

| What | When | Kept |
|---|---|---|
| Full snapshot | Sunday 0200 | The newest two always, and anything under two weeks |
| Public rebuild seed | Sunday 0300 | Forever, in git history |
| Off-host copy | Sunday 0400, if configured | As long as the destination keeps it |

The snapshot is a Postgres dump, Gitea's own dump, the artifacts, the checkouts, the secrets,
and one archive per cadet of their home directory. It holds every cadet's record, their work
and the secret their flags derive from. Protect the destination accordingly.

A home archive is a cadet's work, not their downloads: files over 50 MB and anything under
`.cache` are left out, and a home with more than 2 GB of the rest is skipped and named in the
run's output. To give a cadet a file back:

```
sudo tar -tzf /var/lib/c3t/backups/NAME/homes/a.cadet.tar.gz | less      what is in it
sudo tar -xzf /var/lib/c3t/backups/NAME/homes/a.cadet.tar.gz -C /srv/c3t/workspaces/a.cadet ./notes/week3.md
```

The rebuild seed is the other half, written by `sudo c3tctl offsite --push`: pinned image
digests, the configuration shape with the name-bearing keys blanked, row counts and the commit
this host was running, committed to the public `c3t-range` repository on GitHub. GitHub holds
the machine, Gitea holds the people. `restore/RESTORE.md` in that repository is the recovery
procedure, and `offsite` rewrites it every run so it cannot drift from the platform it
describes. `c3t-offsite.timer` does this at 0300 on Sundays using the deploy key in
`/etc/c3t/github-key`.

A backup nobody has restored is a belief, not a backup, so the platform restores every one.
Before `c3tctl backup` will call a snapshot complete it puts the database back into a scratch
PostgreSQL and counts every table against the counts taken beside the dump, lays the Gitea dump
out and has Gitea itself read it, and has git check every repository. Both run in containers
with no network and none of the range's storage, so it is safe on a practice night. A snapshot
that does not restore is thrown away and the backup fails, which shows in the brief.

```
sudo c3tctl restore                which snapshot is newest, and when it was last rehearsed
sudo c3tctl restore --verify       rehearse it again now; about forty seconds
sudo c3tctl restore --compare      has the live database moved since that snapshot?
```

`sudo c3tctl doctor` fails if the newest snapshot is more than nine days old, no longer
matches its checksums, or has no rehearsal on record.

> The rehearsal covers the data. It does not cover rebuilding a whole host from
> `restore/RESTORE.md`, which nobody has run end to end. Do that once, on a machine that does
> not matter, before the day it does.

## When something is wrong

```
systemctl --failed                     which unit is unhappy
journalctl -u c3t-roster -n 50         and why
sudo c3tctl doctor                     the host checks
sudo c3tctl reap --recycle-workspaces  rebuild every workspace from the image
sudo c3tctl teardown --date 21SEP2026  destroy tonight's targets; records untouched
```

Nothing in that list destroys a record. `teardown` takes down what is running; submissions,
attendance and notes all survive it.

### If the disk is filling

The range looks after itself first. Below 15% free the monitor clears Docker's build cache
and resets any workspace holding more than 1 GiB outside its home; homes are never touched,
so a cadet loses what they installed and nothing they wrote. Below 10% free, uploads are
refused with a message telling the cadet to come to you. Hand-ins and Gitea each have their
own disk quota, so neither can take the whole disk.

If it is still filling, `sudo du -xsh /srv/c3t/* /var/lib/docker /tmp | sort -h` shows
where, and `sudo c3tctl prune` clears old workspace images without waiting for Sunday.

## What is not yours

Merging your own work, section-level teaching decisions, and the programme. The CIC owns what
the next block of lessons has to fix. You own whether the machine is ready for it.
""",
}

CIC = {
    'filename': 'C3T-Cadet-In-Charge-Manual.docx',
    'eyebrow': 'Cyber Competition Team - AY27',
    'title': 'Cadet in Charge Manual',
    'subtitle': 'You own the programme. The platform exists so you can see it clearly and change it cheaply.',
    'accent': '6B2D3C',
    'footer': FOOTER,
    'body': r"""
## What only you do

The XO owns the machine. The Section Leaders own their sections. You own the **programme**:
what is taught, in what order, to whom, and whether it is working. Nobody else is looking at
that, and the platform is built to make it visible.

| When | What |
|---|---|
| Daily 1630 | Agenda to the team: changes to tonight, competitions, admin |
| Daily | Introduce the lesson and close the night. Host the guest on a guest night |
| Weekly | Read the XO's consolidated report. Decide what the next block has to fix |
| Monthly | With the XO, select the Cyber Excellence Coin - **or withhold it** |
| Per event | Approve CTF participation, submit ETPs early, own the competition calendar |
| Semesterly | Own the reassessment and the spring plan that follows from it |

## One prompt

On the host, type `c3t`. The menu opens with **The platform**, and under it every
administrative action grouped the way you would look for it. It shells out to the same
commands you would type and prints each one first, so the menu teaches the command line
rather than hiding it.

| Group | What is in it |
|---|---|
| What is waiting on you | The brief, from Gitea, the platform and systemd together |
| Merge a pull request | All three repositories, with CI state shown |
| Tonight's range | Stage, build the boards, check the range, tear it down |
| People | The roster and who can log in, roster sync, visitor slots, the shared demo account |
| Plans and boxes | Carry plans to Gitea, answer a box request |
| Records | Reports and exports |
| The machine | Timers, disk, the units underneath |

Menus are nine entries or fewer, so a single digit always acts immediately.

`c3t howto` prints this manual wherever you are, and `c3t howto xo`, `c3t howto sl` and
`c3t howto cadet` show you exactly what everybody else was told.

## Adding somebody who is not a cadet

### A visitor

A guest, a coach, a cadet from another team. Five slots, indices 21 to 25, each with an expiry
you set. The menu walks you through slot, name, section, key and date; the reaper wipes the
home when it expires. On the key the menu offers three routes: generate one here
and print the private half to hand over, paste the line they sent you, or read a file on this
host. Generating is first because a guest from another team usually has no key on this range.

```
sudo c3tctl visitor enable visitor01 --name 'A Guest' --section gold \
     --expires 2026-10-15 --generate     they have no key; this makes one
sudo c3tctl visitor list
sudo c3tctl visitor disable visitor01
```

### The shared demo account

One key everybody shares, for the cadet whose own key has not merged yet. They can do the
night's work; none of it counts toward anybody's record.

It is one menu item that reads its own state and offers the other one, and it takes effect at
once. It used to open a pull request, which put a review in front of a decision no reviewer was
ever going to refuse - the alternative is a cadet sitting out - and spent the ten minutes that
mattered. Who turned it on is still written down and written down better: the decision goes to
`/etc/c3t/demo-account.json` with a name and a time, every flip goes to the journal, and while
it is on it appears in your brief and the XO's at every login. The key is the platform's own,
made once and kept in `/etc/c3t/demo-key`, and its private half is published in `c3t-roster`
as `keys/demo-key`. Every cadet can read that, so there is nothing for you to send: they clone,
`install -m 600` it, and log in. The switch is still yours.

## Reading the season

The `/season` view on the dashboard is the thing built for your job: which lessons landed,
which sections are drifting, and what next term should look like.

```
sudo c3tctl report --week              the week
sudo c3tctl export --semester fall26   everything, as JSON
```

Sections are replayed from the section a cadet was in on the night in question. An old report
does not change when the roster does, which is what makes a semester's worth of them
comparable.

Three questions worth asking it every week:

- **Which tier is the floor failing?** If `all` tasks are being missed, the main lesson is
  pitched wrong, not the section block.
- **Which section is drifting?** A section whose `grey+` completion falls while the others
  hold is a teaching problem, not a cadet problem.
- **Who has stopped showing up?** Attendance with excusal notes is the early warning. Three
  nights is a conversation; six is a decision.

## Boxes Section Leaders ask for

A Section Leader cannot write a machine, and that is deliberate. What they can do is describe
one in words, which arrives in your brief:

```
sudo c3tctl targets              what has been asked for
```

You answer it: build it into the catalogue, offer an existing box instead, or say no and say
why. A box in `deploy/targets/catalogue.yml` becomes a name any plan may use from then on, so
one build serves every section for the rest of the season.

## The AI rule

There is no AI assistance between 1630 and 1820. DNS lookups to the well-known AI platforms
from range workspaces are logged, and the week's count is in your brief at every login.

```
sudo c3tctl aiwatch --days 7
```

It is a signal, not a verdict: a lookup is a machine resolving a name, which is not the same as
a cadet asking a question. Use it to start a conversation, never to end one.

## Merge authority

Five accounts may merge: you, the XO, and the three coaches. Everybody else opens a pull
request one of those five has to read. Repository administration - the power to rewrite that
rule - stays with you and the coaches.

Gitea refuses self-approval at every privilege level, which means the merge allowlist is the
whole gate and there is no configuration in which somebody merges their own work. When you
change a rule, change it in `/etc/c3t/config.yml` so a re-bootstrap cannot revert it, and say
in the comment when and on whose decision.

## The thing most likely to hurt you

One person understands this platform end to end. Everything else on this page is recoverable;
that is not.

- The four manuals, the brief and every `--help` exist so the system explains itself. Keep them
  true: a manual that describes last month's platform is worse than none.
- `restore/RESTORE.md` in the public repository is the rebuild procedure, rewritten weekly by
  the platform so it cannot drift. Read it once while nothing is wrong.
- Make the XO run `c3tctl doctor` and a merge themselves, every week, from the beginning. The
  first time somebody does either should not be the week you are unavailable.

> The range is not the programme. It makes a good night better and it makes a bad night
> survivable. Every role manual here can run a practice with the range switched off, and that
> is the property to protect above all the others.
""",
}

MANUALS = {'cadet': CADET, 'sl': SECTION_LEADER, 'xo': XO, 'cic': CIC}
