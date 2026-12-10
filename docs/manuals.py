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
the lead gives a short brief, and then the whole team works one lab: the same tasks for
everybody, graded by the range as you hand each one in. There is no deck this semester. You
do all of it from one SSH session and one command: `c3t`.

> Attendance opens at **1620**, ten minutes before the night. Log in early and it counts.

## Getting on the range, the first time

You do this once. It takes about ten minutes, and the last step waits on a person. Your
username is your first initial, a dot, and your surname: `a.cadet`.

1. Connect to the EECSNet VPN. Nothing below works without it.
2. Make an SSH key on the laptop you bring to practice: `ssh-keygen -t ed25519`, and press
   Return at each question. It writes two files. `~/.ssh/id_ed25519.pub` is the public half
   and the one you hand over. The other never leaves your laptop.
3. Open `https://172.31.1.2/git/` in a browser and sign in with the account on your handout.
   The browser warns about the certificate, which is expected on this address, and Gitea has
   you choose a new password the first time.
4. In the `c3t-roster` repository, open the `keys` folder and choose **Add File**, then
   **New File**. Name it after your username, `a.cadet.pub`, and paste in the one line from
   your `.pub` file. Underneath, choose **Create a new branch for this commit and start a
   pull request**, press **Propose file change**, then **Create Pull Request**.
5. Go back to the repository, switch to your new branch with the branch menu above the file
   list, open `roster.yml`, press the pencil, and change `enabled: false` to `enabled: true`
   on your own line. Commit it **directly to your branch**, not to a new one.
6. Tell your Section Leader it is there. A person has to read it and press Merge; nothing
   does that for you.
7. Within five minutes of the merge: `ssh a.cadet@172.31.1.2`

> Step 5 is the one people miss. A key with `enabled: false` beside it lets nobody in, and
> the pull request still looks finished.

If your key has not merged by practice, ask your Section Leader for the shared demo account.
You can do the whole night on it; it just does not count toward your record. If you would
rather use git than the web page, the README in `c3t-roster` has the same steps for the
command line.

### If the login fails

| What you see | What it means |
|---|---|
| Connection timed out | The VPN is down, or you are not on it |
| Permission denied (publickey) | Your key has not merged yet, or you are offering a different key |
| Account disabled or roster out of sync | Your row left the roster. Ask the XO |
| Range unavailable | The platform is down. Your Section Leader has the paper version |

## A lab night, step by step

1. By **1620**, `ssh a.cadet@172.31.1.2`. Logging in is what records that you were there.
2. Read the card that appears. It says what tonight is and how much of it you have done.
3. `c3t lab` is tonight's lab: what it is about, and the commands you will need. Read it
   while the lead is briefing.
4. `c3t start` opens the lab. It prints where your evidence is, and the address of your own
   box if the lab has one.
5. `c3t tasks` lists the tasks. Under each one is the exact command that hands it in.
6. Do a task and hand it in. Then the next. Hand each one in as you finish it, not all at
   the end.
7. Stuck on task 3? `c3t hint 3`. It is free, and it is recorded that you took it.
8. Before you leave, `c3t status` shows what is still open.

That is the whole night. Everything below is detail.

> The lab stays open for six days after its night. What you did not finish in the room you
> can finish from the barracks: `c3t exercises` lists every lab and the number that names
> it, and `c3t --exercise 29 tasks` works one by its number.

## The one command

Type `c3t` and press Return. You get a menu. Move with the **arrow keys** or **j** and **k**
and press Return, or just press the **number** beside the thing you want. Escape or `q` goes
back a level, and leaves the menu from the top.

Every menu item is a real command, and the menu prints the command before it runs it. After a
few weeks you will be typing them directly, which is the point. `c3t help` prints all of
them; these are the same commands, in the order you will meet them.

### Tonight

| Command | What it does |
|---|---|
| `c3t status` | Tonight at a glance: are you marked present, what is open, what is left |
| `c3t lab` | Tonight's lab: what it is, where the evidence is, and how to work it. `c3t web` then **Lab guide** is the same page in a browser |
| `c3t start` | Opens tonight's lab. Prints where the evidence is and the address of your box |
| `c3t tasks` | The task list, which ones you have finished, and how to hand each one in |
| `c3t submit 3 FLAG` | Hand in a flag or a one-line answer for task 3 |
| `c3t check 3` | Run the automated checker against your work on task 3 |
| `c3t upload 3 file` | Hand in a file for task 3 |
| `c3t notes` | Write the deliverable. Opens your editor |
| `c3t hint 3` | The hint for task 3. Free, and it is recorded that you took it, which is how your lead learns where the room is stuck |
| `c3t extend` | Buy your target more time |
| `c3t reset` | Rebuild your workspace. Your files survive |
| `c3t attest --agree` | Records the no-AI affirmation an assessment night asks for before `c3t start`. `c3t attest` alone only prints it |

### Your section's own drills

A Section Leader may add three drills of their own to a night. When they have:

| Command | What it does |
|---|---|
| `c3t drills` | Tonight's Drill Board for your own section, and how to hand each one in |
| `c3t boards` | Every section's Drill Board tonight, and the id that opens each |

### In a browser

| Command | What it does |
|---|---|
| `c3t desktop` | A link to your own Kali desktop in a browser tab |
| `c3t console` | A link to your shell in a browser tab, with tonight's tasks under it |
| `c3t web` | A link to your record. Each of these links works once, for five minutes |
| `c3t evidence` | A link to upload a screenshot from your laptop |

### Your record, and other nights

| Command | What it does |
|---|---|
| `c3t history` | Every submission and every night you have trained |
| `c3t async` | Everything asynchronous: HTB, TryHackMe, what is due |
| `c3t htb` | Where you are on your Hack The Box box |
| `c3t exercises` | Tonight and everything still ahead, and the short number that names each |
| `c3t exercises --all` | Those, plus the nights already behind you |
| `c3t --exercise 7 tasks` | Work a different night by its number |
| `c3t decks` | The published slide decks and the link to each, to open on your laptop |
| `c3t decks --all` | Those, plus every night that has already gone by |

### Reading

| Command | What it does |
|---|---|
| `c3t welcome` | The card you get at login, again |
| `c3t howto` | This handbook, in your terminal. `c3t howto sl` reads another role's |
| `c3t help` | Every command, in one list |

This handbook is also at `https://172.31.1.2/handbook` in a browser, and that page needs no
login.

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
- **scp and sftp are closed.** To get a file from your laptop onto the range, `c3t evidence`
  gives you a page to drop it on, and `c3t review --download <hash> --output name` then
  copies it into your workspace. To get your work off the range, hand it in with
  `c3t upload` and download it from **My record** in a browser.

## Your desktop and your shell, in a browser

Most nights are the shell. Some are not: Burp on the web nights, Wireshark for packet
analysis, Ghidra for reversing. For those your workspace has a desktop, and it opens in the
browser you already have. There is nothing to install and no second password.

1. In your SSH session, run `c3t desktop`. It prints a link.
2. Open the link on your laptop within five minutes. It works once.
3. Your Kali desktop is in the tab: the same machine as your shell, with the same files. The
   tab stays signed in for twelve hours.

`c3t console` does the same for the shell alone, with tonight's tasks underneath it, for a
laptop with no SSH client. **Shell**, **Desktop** and **My record** are tabs across the top
of both pages.

| On the desktop | How it works |
|---|---|
| The tools | Terminal, Firefox, Burp, Wireshark and Ghidra are one click each on the panel. Everything else is under the Kali menu at its left end |
| Tonight's tasks | The button at the top opens the task list beside the desktop, and it keeps itself current |
| Size | It follows the browser window. **Fullscreen** also hands it the keys a browser keeps, such as Ctrl+W, in Chrome and Edge |
| Copy and paste | Through the clipboard panel, in the handle on the left edge of the screen |
| Its browser | Reaches the internet, not the range. Keep the dashboard and the slide decks in your laptop's browser, beside this tab |
| No screen lock | Your account has no password to unlock one with. Close the tab when you are done; the desktop runs until the nightly rebuild |

If the page says your workspace is not running, log in over SSH once and reload. If the
desktop looks wrong or stops answering, `c3t reset` rebuilds the workspace under it and
keeps your files.

## Flags are yours alone

Every flag is computed from your account, the exercise and the task number. Two cadets
working the same task get different flags, and handing in somebody else's is rejected by the
platform before a human ever sees it. There is no version of copying a flag that works, so
the only thing it can do is put your name next to an attempt to cheat.

## Core and stretch: what you actually have to do

A lab is one list of tasks for the whole team, easiest first.

| The task is marked | Which means |
|---|---|
| `CORE` | Everybody finishes these, whatever section you are in. They are what "done" means on the board at the front of the room |
| `STRETCH` | Worth more, and there for whoever gets to them. Required of nobody |

Every task scores, and the board counts your section's points as well as who has finished
the core. Nobody is stopped from trying anything.

The fall's exercises are still on the range and are marked the old way: `all`, `grey+`,
`gold+` and `black`, where each section was required to finish its own rung and those below
it. `c3t tasks` prints whichever a night uses.

## Two habits that save an evening

- Hand in each task as you finish it, not all at the end. A crash at 1815 costs you nothing
  if the work is already in.
- Work on copies. The evidence directory is read-only and the same for everybody; your home
  directory is yours and survives every rebuild of your workspace.

A night that asks for something written uses `c3t notes`. It opens **vim**. If that is not
your editor, run `c3t profile --edit` once and change the `editor` line - the file lives in
your home, so it survives every rebuild.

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

This semester a practice is a lab: one for the whole team, graded by the range as each task
is handed in.

| Time | You |
|---|---|
| 1620 | Attendance opens. Logins from now on count |
| 1630 | `c3t roster`, then report to the XO |
| 1635 | The lead's brief. You are a cadet in the room |
| 1645-1820 | The lab. You work it, and you walk your section through it |
| 1750-1820 | Conditional release, for whoever has finished the core |

## A lab night

1. Before the night, read it: `c3t lab`. It is staged at 0300 the night before, so the guide
   and the tasks are readable from then.
2. At 1645 get every one of your cadets to `c3t start`. A cadet who has not started cannot
   hand anything in.
3. Keep your section's page open: `c3t web`, then **Section**. Each cadet is a row and each
   task a column, and it updates itself every fifteen seconds without losing your place.
4. Go to whoever is behind on the **core**. Those are the tasks everybody finishes; the
   stretch tasks are for whoever gets to them and are required of nobody.
5. At 1750 release whoever has finished the core. `c3t progress` says who has.

What you do **not** do on a lab night is grade. The range marks every core task itself. A
stretch task that asks for a person - a written report, usually - lands in `c3t review`.

| You want to know | Look at |
|---|---|
| Who has started, and who is stuck | `c3t progress`, or **Section** in the browser |
| Which task the room cannot do | The projector page, `https://172.31.1.2/?projector=1`: it counts who has solved each task and who took its hint |
| What a task's hint says | `c3t hint 3`. Taking it is recorded against you too, and that is fine |
| The answers | You do not hold them, because you are working the same lab. The XO does: see **The offline bundle** below |

Three drills of your own are still yours to add to any lab night, and the next section says
how. Nothing requires them: a section that works the lab has had its night.

## Attendance

`c3t roster` opens a screen. The rows are already filled in from who actually logged in -
that is evidence, not a guess - and you correct it.

| Key | What it does |
|---|---|
| arrows or `j` `k` | Move between cadets |
| `p` `x` `a` | Present, excused, absent |
| left / right or `h` `l` | Step through present, late, excused, absent. From present, one press of `l` is late |
| `e` | Write a note - required for excused, and read by the XO |
| a digit | Jump straight to that row |
| `u` | Undo a row back to what the platform had |
| `s` | Save and confirm. This is your signature |
| Escape | Leave without saving |

Until you press `s`, nothing is signed. Rows you did not touch are confirmed as the platform
had them, from who logged in.

Typed, when you are in a hurry, `c3t roster confirm` does the same without the screen:

```
c3t roster confirm --present a.cadet --late s.smith \
                   --excused z.ning "ACFT retest"
```

Excused needs a reason. That is not bureaucracy: it is the thing the XO reads when somebody
has missed three nights and nobody remembers why.

## Drills of your own

A lab night needs nothing from you in advance. If you want your section to do something the
lab does not - three drills at your section's level - you write a plan.

### On a fall night

The fall's lessons each shipped three default drills per section, and with no plan filed
those were the section's Drill Board: cadets ran `c3t drills` and handed them in. A lab has
no default drills, so on a lab night there is a board only when you write one.

### Write a plan

A plan replaces those three drills with your own, on the projector and on the **Drill
Board** your cadets run `c3t drills` against at 1715. You choose, drill by drill, whether you
sign it off or the platform grades it.

```
c3t plan
```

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
`sections/TARGETS.yml` lists the places a flag can be hidden on it. Every one of those
places is somewhere a cadet can get a file out of over the network. Your cadets never get a
shell on a box, so the label on each place tells you the route to write the drill to.

If you want something the catalogue does not have, describe it in words: `c3t plan` offers a
box request that goes to the CIC, who builds it. You never write a Dockerfile and you never
name an image. That is the line: we trust you with the training, and the platform keeps you
away from the parts where a typo takes the range down.

### What happens after you write one

1. You run `c3t plan`. It is stored.
2. Within five minutes the platform opens a pull request in `c3t-lessons`.
3. The XO reads it and merges it. After that you do nothing: nobody rebuilds anything for
   you and you send nobody a file.
4. At 1545 the platform compiles it into your Drill Board.
5. At 1550, and **again at 1705**, your section's slide is rebuilt with your drills and your
   name on it. Merging at 1650 on the day still gets them on the projector.
6. At 1715 your cadets run `c3t drills`.

A plan that is not merged is not your board: at 1545 your section gets the lesson's three
default drills instead, on the slide and on the range. If it is 1500 and yours has not
merged, ask the XO now. A plan that merges late needs the XO to type something:

| Your plan merged | Ask the XO for |
|---|---|
| After 1545 | `sudo c3tctl sections --date today`. Without it the range still has the default drills while the slide has yours |
| After 1705 | That, and `sudo c3tctl deck --date today` for the slide |

The accepted answers for a graded drill are never rendered into a deck.

## The decks

Every lesson in the next seven days already has a deck at **https://172.31.1.2/decks/**, built
from whatever is merged at the time. Read ahead there to see what the main lesson will cover
before you write drills against it. It is also where a cadet who missed a night goes
afterwards.

Each night on that page opens to three choices:

- **Watch the slideshow** presents it in the browser. Click or press space to advance, F for
  fullscreen. Bullets build one per click and video slides play their clip, the same as
  PowerPoint, and there is nothing to download.
- **Download .pptx** is the same deck for PowerPoint.
- **PDF, all at once** is for reading afterwards, not presenting: it shows every build at once.

The presenting laptop needs the internet for the video clips. The speaker notes say how many
clicks each slide takes.

## Grading the PE

`c3t progress` shows your section, task by task. You never pass `--section`: the platform
already knows which one is yours.

```
c3t --exercise 7 review     the team PE, by its number in c3t exercises: pick a cadet, pick a task
c3t --exercise board review your own section's Drill Board, on the same screen
c3t --exercise board review a.cadet --task 2 --accept --reason "explained the flags"
c3t --exercise board review a.cadet --task 3 --accept --score 6 --reason "found it, could not explain it"
c3t report --week           your section's week, for the AAR you owe the XO
```

Name the exercise every time. Task numbers start at 1 on the PE and on every board, so on a
night with boards a sign-off with no `--exercise` is refused and told to name one.

Say what you saw. The reason is the record, and in three months it is the only thing that
tells anybody why.

You can override any automated verifier in either direction. The machine is faster than you
and you are right more often than it is.

### The offline bundle

Every exercise has one: the tasks on paper, what a correct answer looks like for each, the
usual place cadets get stuck, and what to collect at the end. It is the answer key, so you
do not hold it - you are graded on the same exercise. The XO, the CIC and the coaches do.
If the range is down, one of them hands you that sheet and it **is** the night: the block
goes ahead on paper.

## Hack The Box

`c3t htb review` is the same shape as the PE review. A cadet claims, you read the writeup, you
confirm or reject.

- A root claim without a writeup is refused by the platform, not by you.
- Any new claim clears an existing sign-off, so a cadet cannot re-claim their way past you.
- Whether AI was allowed is set per window and per section. Check it before you confirm.

## When something goes wrong

| It happens | You do |
|---|---|
| A cadet's key never merged | Shared demo account tonight, chase the pull request tomorrow |
| Your plan did not merge | The slide and the board carry the lesson's default drills. Run those. The block does not depend on your plan |
| A target will not start | `c3t reset` then `c3t start`. Then tell the XO |
| A verifier is wrong | `c3t --exercise N review ... --accept --reason` and move on |
| The work is most of the way there | `--score N` awards part of the task's points; `accepted` still says whether they met the bar |
| The range is down entirely | Ask the XO for the offline bundle. Collect names against tasks on paper, and give it back to the XO the same night |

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

### The same list, in a browser

Sign in with `c3t web` and open **Range**. It carries the same list, and every page you open
shows a red banner while something needs action now.

### Being told, instead of looking

Everything above waits to be looked at. To be told, give the range a Discord or Slack
incoming webhook:

```
sudo nano /etc/c3t/config.yml          alert_webhook: https://discord.com/api/webhooks/...
sudo c3tctl brief --test-alert         one message that says it is a test
```

When the platform itself starts needing somebody - a failed unit, a stale backup, a full
disk, a canary that could not log in - it posts that item's one-line summary, once, and
posts again when everything is clear. It is one-way, and nothing about a cadet is ever sent.
The URL is a credential: it stays in `/etc/c3t` and is never written into the public rebuild
seed. Set it to `disabled` if you would rather not be told, and the brief stops asking.

## The 1700 check

```
sudo c3tctl doctor
```

Services, this host, tonight, in about a second. It asks each part whether it is well - the
containers, the API, the runner, disk, sshd, quotas, the firewall, whether what is installed
still matches its commit, the workspace image, the timers, the next deck - and reads two
results that come from using the range and not from asking after it: whether the newest
backup has been restored, and how the last canary went.

### The canary

```
sudo c3tctl canary
```

It logs in as the demo account the way a cadet does: ssh, the login card, a sign-in link, the
browser shell, the browser desktop. It types a command into the shell and reads the answer,
then proves that two cadets cannot reach each other. It runs by itself at 1500 every day,
eighty minutes before the first cadet tries the same thing.

If it stops anywhere, that step goes into the brief as action required now, in words that say
where a cadet would be stopped. With the demo account switched off it has nobody to log in
as, says so, and is not a failure.

| Also | When |
|---|---|
| `sudo c3tctl canary --browser` | After changing anything a browser draws. It opens the shell and the desktop in headless Chromium and fails on anything the browser objects to. Half a minute |
| `sudo c3tctl doctor --network` | The isolation probes on their own, without the login. It needs nobody logged in |

## Your week

| When | What |
|---|---|
| Daily 1630 | Take the four confirmed rosters from the Section Leaders |
| Daily 1700 | `sudo c3tctl doctor`, then stage tonight if the brief says it is not staged |
| Weekly | Merge each section's training plan in `c3t-lessons` |
| Weekly | Collect AARs; produce the consolidated report for the CIC |
| Weekly | Collect award nominations from Section Leaders |
| Per practice | Deploy tonight's exercise if the 0300 timer has not |

## Three queues, and they are not the same queue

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

> Gitea never lets anybody approve their own pull request. On this range a merge authority
> needs no approval to merge, so `approve` will still merge your own once CI is green, and
> nobody else will have read it. For anything that matters, ask the CIC or a coach to read
> it first.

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

The spring's lab nights have no deck; `c3t lab` is their teaching and the projector shows
the live board. This section is for a night that has one: the fall's, and any deck a Section
Leader uploads.

The lesson slides build as you click: each bullet on its own, then the terminal, then the notes
at the bottom. Diagrams arrive one step at a time, and check questions one at a time. Ask the
room before you click; the speaker notes on every such slide say how many clicks it takes.

A video slide plays its clip when you click the frame, and stops on its own at the end of the
clip. The presenting laptop needs the internet for that. If a clip will not play, the link
under it opens the same clip in a browser.

There are two ways to present, and they behave the same:

- **In a browser.** Open `https://172.31.1.2/decks/`, find tonight, and choose **Watch the
  slideshow**. Click or press space to advance and F for fullscreen. Nothing to download.
- **In PowerPoint.** Choose **Download .pptx** on the same page and present it.

**PDF, all at once** on that page is for reading afterwards. It shows every build at once and
each video as a still picture, so do not present from it.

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

## Lab nights

A spring practice is a lab: one exercise for the whole team, graded by the range. A lab is
part of the platform. It lives under `labs/` in the platform repository, arrives with
`sudo c3tctl upgrade`, and is staged for whatever date the calendar gives its night.

```
sudo c3tctl lab                        every lab night: written, proven, staged
sudo c3tctl lab prove pcap-analysis    stand it up on this range and solve it, now
sudo c3tctl lab prove --all            every lab whose proof is missing or out of date
sudo c3tctl lab key pcap-analysis      the lead's sheet and the answers, any time
```

**No lab reaches cadets until this range has solved it.** `prove` starts the lab on the real
runner for the shared demo account, runs the lab's own solver inside that workspace with the
tools a cadet has, and hands every answer to the grader a cadet's answer meets. Then it
shows each checker work it must refuse. It writes nothing to anybody's record.

A proof stands until one of three things changes: the lab, the workspace image, or the
lab's own box. Then it is proven again before it is staged, and you do not have to remember
to: `c3t-deploy.timer` does it at 0300 the night before, and `c3tctl upgrade` does it for
any lab the upgrade touched and any lab night inside a week.

| The doctor or the brief says | It means | Do this |
|---|---|---|
| `next lab ... proven on this range` | Ready. It is staged at 0300 the night before | Nothing |
| `... is not proven: the workspace image has been rebuilt` | The image changed under it | `sudo c3tctl lab prove --all` |
| `... is not proven`, and `prove` fails | The lab cannot be solved as shipped. It names the task | Tell the platform owner tonight. The lab will not be staged until it is fixed |
| `labs/<name> is not written` | The night is on the calendar and its lab is not in this commit | The same |
| `it is not staged`, on the day | The 0300 run did not happen or failed | `sudo c3tctl deploy --date today` |
| `its evidence file ... is not on this range` | The lab needs a file too large for the repository | See below |

**Two labs need a file that is not in the repository.** Memory Forensics and the IR
Capstone each read a memory image of half a gigabyte. The range keeps one copy of each
under `/srv/c3t/artifacts/labs/`, and both are in every snapshot. If the range is ever
rebuilt from GitHub alone they are the one thing that does not come back by itself:

1. Copy them out of the newest snapshot:
   `sudo rsync -a /var/lib/c3t/backups/NAME/artifacts/labs/ /srv/c3t/artifacts/labs/`
2. Prove both labs: `sudo c3tctl lab prove memory-forensics`, then `ir-capstone`.

With no snapshot to copy from, each lab's `image/make.sh` stages its incident again. What
comes out is a different image with different answers, so that is a job for the platform
owner and not for the night before.

For the lead: `sudo c3tctl lab key <lab>` prints how the night runs, where it sticks, and
every answer. It works weeks ahead; `sudo c3tctl key` prints the same for tonight once the
lab is staged.

On the night, put `https://172.31.1.2/?projector=1` on the projector. It shows the lab task
by task - how many of the team have each one, and how many took its hint - and updates
itself every fifteen seconds.

## Staging a night

A merge is not a deployment. `c3t-deploy.timer` stages tomorrow's lab, exercise and boards
at 0300, and `c3t-sections.timer` compiles today's merged plans again at 1545. A lab that
arrived after 0300, or a plan merged after 1545, is yours to stage:

```
sudo c3tctl sections --date 21SEP      compile merged plans into Drill Boards
sudo c3tctl deploy --date 21SEP2026    stage the lab or the approved exercise
```

A lab is proven before it is staged, and `deploy` does that itself when the proof does not
stand. A lab that fails its proof is not staged, the command fails, and the brief says so.

`sudo c3tctl archive` folds nights that have gone by out of the published decks page.
`c3t-archive.timer` runs it daily at 0345 and you should not need to. The listings and the
menus archive themselves against today every time somebody looks; the decks page is a static
file with no script allowed, so its "earlier nights" fold is only right when something
rewrites it.

An exercise authored in `c3t-exercises`, which is how the fall's were made, is a different
gate: `deploy` refuses unless the exact merged commit carries a green `c3t/exercise` status
posted by the platform account. It never rebuilds a Dockerfile or pulls a tag after
approval. If it refuses, the answer is to fix the exercise, not to work around the refusal.

## People

```
sudo c3tctl roster show                              who is on it, and who can log in
sudo c3tctl roster sync                              apply the merged roster now
sudo c3tctl visitor enable visitor01 --name 'A Guest' --section gold \
     --expires 2026-10-15 --generate     they have no key; this makes one
sudo c3tctl visitor list
sudo c3tctl demo status                              the shared demo account
```

- **The roster** syncs itself within five minutes of a merge. `roster sync` is for when you
  do not want to wait.
- **Visitor slots** are indices 21 to 25, and each expires on the date you set, when the
  reaper wipes its home. A guest usually has no key on this range, so `--generate` makes a
  pair and prints the private half for you to hand over. `--key-text 'ssh-ed25519 AAAA...'`
  takes a line they pasted to you, and `--key FILE` reads one off disk.
- **The shared demo account** takes effect at once. Who turned it on is written to
  `/etc/c3t/demo-account.json` and to the journal, and it sits in your brief for as long as
  it is on.

## The reports

```
sudo c3tctl report --week          the consolidated report for the CIC
sudo c3tctl report --date 21SEP    one night
sudo c3tctl export --semester fall26 > fall26.json
sudo c3tctl key                    tonight's answers, for whoever is marking
```

The paper version of a night is `/srv/c3t/offline/<exercise id>.tar.gz`, written when the
exercise was staged: the tasks, their files and the answer key. Section Leaders do not hold
it, because they are graded on the same exercise, so on a night the range is down they come
to you. It lives on this host, and a host that is down cannot hand it over: copy tonight's
to your laptop at the 1700 check.

## Everything else, by what you are trying to do

```
Tonight's content
sudo c3tctl plans                  carry section plans to Gitea now
sudo c3tctl deck --date today      rebuild tonight's slides from the merged plans
sudo c3tctl deck list              what is published at /decks/, and when it was built

Asynchronous training
sudo c3tctl htb load FILE          load a reviewed Hack The Box export
sudo c3tctl thm set a.cadet 55 --path NCL     record a TryHackMe percentage

The calendar
sudo c3tctl reschedule             the calendar from today, and what has moved
sudo c3tctl schedule sync          load the calendar into the database again
sudo c3tctl retire --exercise ID   drop a staged exercise the calendar dropped

The machine
sudo c3tctl backup                 a snapshot now, rather than waiting for Sunday
sudo c3tctl restore --verify       rehearse restoring the newest snapshot; touches nothing live
sudo c3tctl upgrade --from DIR     move the range to the commit checked out in DIR
sudo c3tctl monitor                take a health reading for the dashboard
sudo c3tctl prune                  old build cache and superseded workspace images
```

Sections are replayed from the section a cadet was in on the night in question, not the one
they are in today, so an old report does not change when the roster does.

## Moving a practice

Post closes for weather, a parade lands on a Tuesday, a competition round runs long. One
command moves the night, on the range. You do not need the repository and nothing has to be
merged.

1. Look at the calendar: `sudo c3tctl reschedule`
2. Ask what the move would do. Nothing changes:
   `sudo c3tctl reschedule move 07JAN 08JAN --dry-run`
3. Move it, and say why. The reason is kept:
   `sudo c3tctl reschedule move 07JAN 08JAN --reason "post closed for weather"`
4. Tell the team. Nothing on the range does that for you.

The practice keeps its lab, its lead and the number cadets type after `--exercise`. The login
card, `c3t exercises` and the dashboard show the new date at once, and the lab is staged for
the new date at 0300 the night before, or immediately if that is already tonight or tomorrow.

| You want to | Type |
|---|---|
| Move one night | `sudo c3tctl reschedule move 07JAN 08JAN` |
| Exchange two nights | `sudo c3tctl reschedule swap 07JAN 12JAN` |
| Put one back where it was | `sudo c3tctl reschedule undo 08JAN` |
| Name who leads a night | `sudo c3tctl reschedule lead 07JAN Surname` |
| Take a night off the calendar | `sudo c3tctl reschedule cancel 21JAN --reason "..."` |
| Put a cancelled night back | `sudo c3tctl reschedule restore sp27-osint` |

A date is written the way every other command takes it: `07JAN`, `7jan27`, `2027-01-07`,
`tomorrow`. With no year it means the nearest such date, so `07JAN` typed in December is next
month. From the `c3t` menu all of this is under **The calendar**, and it shows you the dry
run before it asks.

It refuses, and changes nothing, when:

- **Somebody has a record on that night.** A login inside its window, a confirmed attendance,
  a hand-in, a started box. That night happened, and a night that happened does not move.
- **The new date already has a practice.** Use `swap`, or move that one first.
- **Either date is in the past.**
- **A Drill Board for the old date has been worked on.** One nobody has touched is retired
  with the move.

> Section plans do not follow the practice. A plan is filed for a date and stays with it,
> so the command names any plan filed for the old date. Tell that Section Leader to file it
> again for the new one with `c3t plan`.

Every change is written to `/etc/c3t/calendar.json`: who, when, from where, and why. That
file is in every snapshot, and `sudo c3tctl reschedule` prints the last few entries.

### Changing the season itself

`reschedule` is for a night that has to move. Redrawing the plan - a lesson added, the order
changed for good - is an edit to `schedule.py` in the platform repository, and `practices.py`
there makes it without anybody editing the file by hand:

```
python3 practices.py list                 every date, its lesson, lead and HTB window
python3 practices.py move 21SEP 22SEP     one practice to another date, in the plan
python3 practices.py add 30MAR --topic "Cloud" --kind lab --id sp27-cloud --lab cloud
```

Then `make check`, commit, push and `sudo c3tctl upgrade`, which loads the changed plan
itself. A move made with `reschedule` stays in force over the plan until it is undone.

If a fall night was staged before its lesson changed, `sudo c3tctl retire --exercise <id>`
removes the old one - it refuses the moment anybody's work is attached, and names what it
holds.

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
refused with a message telling the cadet to tell their Section Leader. Hand-ins and Gitea each have their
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
| When a night has to move | `sudo c3tctl reschedule move 07JAN 08JAN`, then tell the team. The XO manual has the whole of it: `c3t howto xo` |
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
| The calendar | Move a practice, swap two, name who leads a night, cancel one |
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
rule - is held by the same five.

Gitea refuses self-approval at every privilege level, and this range asks for no approval:
`merge_approvals: 0` in `/etc/c3t/config.yml`. So the merge allowlist is the whole gate.
Anybody not on it needs one of the five to read and merge their work, and each of the five
can merge their own unread. Set it to 1 and every change needs a second person, the five
included. When you change a rule, change it in `/etc/c3t/config.yml` so a re-bootstrap
cannot revert it, and say in the comment when and on whose decision.

## The thing most likely to hurt you

One person understands this platform end to end. Everything else on this page is recoverable;
that is not.

- The four manuals, the brief and every `--help` exist so the system explains itself. Keep them
  true: a manual that describes last month's platform is worse than none.
- `restore/RESTORE.md` in the public repository is the rebuild procedure, rewritten weekly by
  the platform so it cannot drift. Read it once while nothing is wrong.
- Make the XO run `c3tctl doctor` and a merge themselves, every week, from the beginning. The
  first time somebody does either should not be the week you are unavailable.
- Two settings in `/etc/c3t/config.yml` are decisions only you can make, and the range runs
  without either. `alert_webhook` is where it says so when the platform breaks; unset, a
  failure waits for somebody to look. `offhost_backup` is where a copy of each snapshot goes;
  set to `disabled`, every backup is on the same disk as the thing it backs up.

> The range is not the programme. It makes a good night better and it makes a bad night
> survivable. Every role manual here can run a practice with the range switched off, and that
> is the property to protect above all the others.
""",
}

MANUALS = {'cadet': CADET, 'sl': SECTION_LEADER, 'xo': XO, 'cic': CIC}
