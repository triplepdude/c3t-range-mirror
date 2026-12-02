# c3t-roster

Who exists on the range, and the public key each of them logs in with.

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
every change. Repository admin, which is the power to rewrite this rule, is held by the same
five: the CIC, the XO and the three coaches. Nobody else has it, and a cadet cannot get it by
being added as a collaborator - write access and admin are separate grants here.

Sign in at **https://172.31.1.2/git/** from the EECSNet VPN. Two things stop a first clone
before you reach any of this, and both are dealt with in
[Before your first clone](#before-your-first-clone) below.

## What this repository does to the system

This file is the only thing that grants anybody access. Within five minutes of a merge, `c3tctl roster sync` makes the host match it:

- creates the Unix account, home directory and disk quota
- writes `/etc/ssh/authorized_keys.d/<user>` from the approved public key, and nothing else
  is read when you log in
- sets the `c3t-*` group membership that decides who gets a shell and who is force-shelled
  straight into the range CLI
- records the section that sets a cadet's tier minimum, and the roles that decide who may
  confirm a roster or sign off a task

It also takes things away, on this host. Remove somebody and their Unix account is expired,
their key file emptied and their `c3t-*` group membership dropped. Change a key, a role, a
section or the `enabled` flag and every outstanding token is revoked and their workspace
destroyed, on the next sync.

**It does not touch Gitea.** Nothing in the sync reaches the account you sign in to this
repository with, so taking somebody off the roster still leaves them a working Gitea login and
write access to it. Closing that is a separate manual step: the platform owner deletes the
Gitea account and drops its row from the credential list on the host. Removing a person is not
finished until both have happened.

**Nothing here executes.** A push causes a YAML parse and an `ssh-keygen -l` on each key
inside a temporary directory. No key material is ever run, and a key carrying
`authorized_keys` options rather than a bare public key is rejected.

An entry with `enabled: false` still gets its permanent index, its account and its quota, and
an empty `authorized_keys` file. It grants nobody anything. That is the normal state for
somebody who has not sent a key yet.

## What is automatic, and what is not

Nothing opens a pull request in this repository for you, and nothing merges one. Those are the two steps
people sit and wait on, so they are the two worth stating outright.

| Step | Who does it | When |
|---|---|---|
| clone, commit, push | **you**, on your laptop | when you sit down to it |
| open the pull request | **you**, in the web interface | it never happens by itself |
| run the check | the platform | within two minutes of the push |
| merge | **a merge authority**: CIC, XO or a coach | never automatic |
| apply the merged roster to the host | the platform | within five minutes of the merge |

The platform's share is the two rows in plain type. It validates what you pushed, and it
applies what somebody merged. Everything in bold is a person pressing something.

### What the CIC has to do by hand

Nothing will do these for you:

- **Merge other people's pull requests.** You, the XO and the three coaches are the merge
  authorities; nobody else can land anything, so one of you reading it is the only review a
  change gets. No approval is recorded: Gitea refuses to let anybody approve their own pull
  request at any privilege level, so the count was set to none and the merge is the decision.
- **Delete a Gitea account when somebody leaves.** Roster sync closes their shell and their
  dashboard and never touches Gitea. Removal is not finished until you have deleted the account
  and dropped its row from the credential list on the host.
- **Stage an approved exercise.** A merge is not a deployment. `sudo c3tctl deploy --date
  <date>` puts it on the range, and the nightly timer only ever does tomorrow.
- **Enable a visitor slot.** `sudo c3tctl visitor enable` commits and opens the pull request for
  you and then stops. Access is unchanged until somebody reviews and merges it.
- **Rebuild a Drill Board for a plan merged after 1545.** `sudo c3tctl sections --date today`.

### What runs without you

| Job | Cadence | What it does |
|---|---|---|
| CI check | every 2 minutes | validates open pull requests and posts pass or fail |
| roster sync | every 5 minutes | makes host accounts, keys and groups match merged `main` |
| section plans | every 5 minutes | opens the pull request for a plan a Section Leader wrote with `c3t plan` |
| Drill Boards | 1545 daily | compiles merged section plans into that night's boards |
| decks | 1550 and 1705 daily | builds the next week's slides from merged plans and publishes them |
| exercise staging | 0300 daily | stages tomorrow's approved exercise and compiles its boards |
| canary | 1500 daily | logs in as a test account and walks the path a cadet takes |
| reap | every 10 minutes | destroys expired instances and expired visitor slots |
| monitor | every 5 minutes | records platform health |
| demo reset | 0005 daily | wipes the shared demo account and rebuilds every workspace from the image |
| archive | 0345 daily | folds nights that have passed into "earlier nights" on the decks page |
| backup | Sundays, 0200 | snapshots the database, Gitea, the identity files and cadet homes, and proves the snapshot restores; two kept |
| offsite | Sundays, 0300 | refreshes the rebuild seed in the public repository |
| prune | Sundays, 0430 | clears build cache older than a week and superseded workspace images |

One of them opens a pull request, and only ever with a Section Leader's own plan in it. None
of them merges one. None of them grants anybody access.


## Before your first clone

### Trust the range certificate

Nothing on your laptop trusts BFE-Server yet. Its certificate is self-signed, so git gives up
before it even asks for a password:

```
fatal: unable to access 'https://172.31.1.2/git/c3t/c3t-roster.git/':
SSL certificate verification failed: certificate signer not trusted.
```

Install it once and every clone, fetch and push afterwards works normally. On Linux, or inside
WSL on a Windows laptop:

```sh
sudo tee /usr/local/share/ca-certificates/c3t-bfe.crt >/dev/null <<'CERT'
-----BEGIN CERTIFICATE-----
MIIEGjCCAoKgAwIBAgIUdBuNurC5rROkcne2q/cYAvihxu0wDQYJKoZIhvcNAQEL
BQAwFDESMBAGA1UEAwwJMTAuMTguMS4yMB4XDTI2MDkxMDAyNDQwOFoXDTI3MDkx
MDAyNDQwOFowFDESMBAGA1UEAwwJMTAuMTguMS4yMIIBojANBgkqhkiG9w0BAQEF
AAOCAY8AMIIBigKCAYEAt9di6vagVzYCqahVdV8HBX7hPJfzPz98Mo8Tg3afsREI
onlrtN+uZSE8Z/hwrT1JqBwbjHTlx1gzBvcxTJRVv703mBPxW/+qfUCLGnOgh2yN
mYA94/Fr2nLHjqHsSZeUy3nYv/eoOlTfzg27jUDigf7FfbOZwpL0UpT78/oz1Gr8
wdsMc2mlk3z3kYilsPqi1puIct+udZjrm55BKfNSpyQb943KzW9Pxhbm+WKB/8Ll
SjRn/c0P4jrbieS9nbLrycDEw/sTaTbVHE+UeMoMLvEgsy0HV+OG0WTWlPN8jhlI
8J/Hbotb9zABRwxsPDlbiyPPN/ir0wHDY8KZ6DfJIlcWJ+SAsRNsMwtgs/peC+4z
Lsj456K7b9LRhtTvFecUOM80h/2NSh9mz19B1ddfxy4oADukW8ge/hh4Ev7HyD4A
2laQwHtrxr+lyY0HJTZrHi8GV29h6ZjvzksF+6Zyj4QwnUqM5poNj+IterJUNlmX
+rUWokgecmD7vmSZ4I89AgMBAAGjZDBiMB0GA1UdDgQWBBQk00po+/y+JxKAsMn2
xFVNbOWsiDAfBgNVHSMEGDAWgBQk00po+/y+JxKAsMn2xFVNbOWsiDAPBgNVHRMB
Af8EBTADAQH/MA8GA1UdEQQIMAaHBAoSAQIwDQYJKoZIhvcNAQELBQADggGBAGQE
w8zqfprKWFgn+gynayHVvMJ/jBAgWfgXLEOkTPMKM1UEsMYEEc8A8IsWaTvNrXAP
/qtuaGerVFDEpc+BGt/xApH/TdBy8nL79728sYYfVXiGhFCqQ8rlDixM8ouws3e2
QwzBluRpnmujP+DJqQMX6aCG8VItqFFTqJzrNKIUgCAVOr0+6Qzt9iXX5hB9CZAj
t16hKI1HoceFyzW4KMmGLKwzSOJEeHKYNDQZj2hIGaB+6u2V7Xn/9oJvkd203/ZI
l0OucE3S0rdL+ZjqR7U0PycEwAOxAWG8P2J612YgwBbK5oID82E5Vqcbn5YFcUCs
6mCbGgEVGRV7Nbq1t8Ht0jGrsY5lRr3WXDm77TCZLaP5eJpvVgGLDU2yAUvMP2tC
6GnI8hTEAUSdndyjZDop7CjScgnO21fI5Ee/yGTz76lr+Q9oLqgQAUbf5Of8nqPp
Ho+NyPN2MZej4rpe8XOZ6ZGE+h36+4u4kxvu4pUO1Ey7LvHu8L5N1WUw1g3t0A==
-----END CERTIFICATE-----
CERT
sudo update-ca-certificates
```

Check you installed the real one before you rely on it. This has to print the fingerprint
underneath, which is the certificate BFE-Server actually serves:

```sh
openssl x509 -in /usr/local/share/ca-certificates/c3t-bfe.crt -noout -fingerprint -sha256
```

```
D7:75:CA:B4:E6:81:56:2D:E7:C9:B7:A8:4B:29:9D:E8:78:86:97:EE:9D:23:EB:F6:1B:0E:FE:2D:AD:60:0B:CF
```

**Do not reach for `GIT_SSL_NO_VERIFY`.** It gets you past this in one command and then
silently accepts any certificate at all, for good, on a VPN where this certificate is the only
thing proving you reached the range rather than something sitting in front of it. If the
fingerprint does not match, stop and tell the platform owner.

WSL and Windows keep separate trust stores and the steps above only fix git inside WSL. To
stop the browser warning as well, copy the same file out to your Windows user directory,
double-click it, choose Local Machine, and place it in Trusted Root Certification Authorities.

The certificate expires 10 September 2027.

### The password git asks for

Git prompts for a username and password on every clone. That is your Gitea account, not your
West Point credential, and it is **not** the first-login password from your handout: Gitea made
you replace that the first time you opened the web interface. Typing the old one gives you

```
remote: Failed to authenticate user
fatal: Authentication failed for 'https://172.31.1.2/git/c3t/c3t-roster.git/'
```

Use the password you set. Better, keep your account password out of git altogether. Open
**Settings, Applications** in the web interface, generate a token with read and write on
repositories, and give git the token where it asks for a password. A token can be revoked on
its own; revoking a password means locking yourself out of everything.

```sh
git config --global credential.helper 'cache --timeout=86400'
```

caches whichever you use for a day, so you type it once rather than once per push.

### Tell git who you are

A laptop that has never used git has no identity configured, and commits on your behalf as
`Your Name <you@example.com>`. Gitea cannot link a commit like that to your account, and the
roster is a record of who asked for access. Set it once per machine, before your first commit:

```sh
git config --global user.name "Alan Cadet"
git config --global user.email a.cadet@westpoint.edu
```

## Adding your public key

**Pushing a branch submits nothing.** The push in step 2 uploads your work and stops there.
Opening the pull request in step 3 is what puts it in front of a merge authority, and nothing on the
platform does that step for you. It is where people stop without realising they have stopped.

**1. Generate a key pair** on the machine you will actually sit at, and never put the private
half anywhere near this repository.

```sh
ssh-keygen -t ed25519 -C "your.name@westpoint.edu"
cat ~/.ssh/id_ed25519.pub          # this is the half that goes in
```

**2. Commit the key and enable yourself,** both on the same branch.

```sh
git clone https://172.31.1.2/git/c3t/c3t-roster.git ~/c3t-roster
cd ~/c3t-roster
git switch -c key-a.cadet

cp ~/.ssh/id_ed25519.pub keys/a.cadet.pub    # your own username
$EDITOR roster.yml                            # set enabled: true on your line

git add keys/a.cadet.pub roster.yml
git commit -m "Add public key for a.cadet"
git push -u origin key-a.cadet
```

If you already had a clone, run `git switch main && git pull` before you branch. A branch
built on a stale `main` is refused as out of date.

**3. Open the pull request.** Follow the link git prints when it creates the branch, or go
straight to the compare page and press New Pull Request:

```
https://172.31.1.2/git/c3t/c3t-roster/compare/main...key-a.cadet
```

**4. Wait for the check, then ask a merge authority to merge.** CI parses the roster and reads every key
within two minutes, and reports `c3t/exercise` on the pull request. Nothing after that is
automatic: no job opens pull requests and no job merges them. Somebody on the approvals
authority has to read it and press Merge.

Once it is merged you can log in within five more minutes:

```sh
ssh a.cadet@172.31.1.2
```

That drops you straight into your Kali workspace. Only the XO, CIC and platform owner get a
shell on the host; everyone else, Section Leaders included, lands in the workspace. There is
no password either way: the key is the whole credential, and logging in during a practice
window is what records that you were there.

## Permanent indices

Each account holds a permanent index for the whole academic year, and an index is a network:
yours is `172.24.<index>.0/24`. Cadets hold 1-20 and 27-46, the five visitor slots hold 21-25,
and the shared demo account holds 26.

**An index is never reused.** If somebody leaves, their index goes with them; the next person
takes a free one. The identity ledger on the host enforces this and a pull request that
recycles one is refused.

## Visitors

The five visitor slots are slots, not people. An operator enables one for a named guest until
a date with `c3tctl visitor enable`, and it expires on its own, wiping the home and any
running instance while leaving the training history intact. Visitors are always guests and
hold no staff authority whatever a roster entry claims.

## The shared demo account

`demo` is one account, on index 26, that everybody on the team may use. It is for the evening
when a cadet's own pull request has not merged yet and the choice is between them doing the
work and them watching.

Its private key is in this repository, at `keys/demo-key`. That is deliberate, and it is the
only private key that will ever be here. It is not a secret: the account it opens is shared by
design, its home is wiped every night at 0005, and nothing done on it reaches anybody's record
- no attendance, no task credit, no HTB or THM progress, no section history. Treat it as the
spare set of keys on a hook by the door.

```
git clone https://172.31.1.2/git/c3t/c3t-roster.git
install -m 600 c3t-roster/keys/demo-key ~/.ssh/c3t-demo
ssh -i ~/.ssh/c3t-demo demo@172.31.1.2
```

The `600` is not decoration. OpenSSH refuses a private key that anybody else can read, and a
fresh clone does not have those permissions, so `install -m 600` rather than `cp` is the
difference between logging in and reading a permissions error.

Two things follow from the key being here. Anybody who can read this repository can log in as
`demo`, which is every cadet on the team, and that is the point. And a key committed to git
stays in git: rotating it means the CIC generating a new pair and replacing both halves, not
deleting the file.

The account still has to be switched on. `sudo c3tctl demo status` says whether it is, and the
CIC or the XO turns it on and off with `sudo c3tctl demo enable` and `sudo c3tctl demo
disable`. While it is on it sits in their brief at every login, so nobody forgets it is there.

## Where to look when something is wrong

| Symptom | Where |
|---|---|
| you pushed and nothing happened | a push is not a submission. Open the pull request, step 3 above |
| the pull request will not go green | the `c3t/exercise` check on the pull request itself |
| `SSL certificate verification failed` | the range certificate is not installed. [Before your first clone](#before-your-first-clone) |
| `Failed to authenticate user` | the handout password is stale. Use the one you set at first login, or a token |
| merged, but you still cannot log in | give it five minutes, then ask for `journalctl -u c3t-roster -n 50` |
| `Permission denied (publickey)` | the key in `keys/<user>.pub` is not the one your client is offering |
| you land somewhere unexpected | only `xo`, `cic` and `platform_owner` get a host shell. Everyone else, Section Leaders included, gets the workspace |

## Where to look when something is wrong

| Symptom | Where |
|---|---|
| you pushed and nothing happened | a push is not a submission. Open the pull request, step 3 above |
| the pull request will not go green | the `c3t/exercise` check on the pull request itself |
| `SSL certificate verification failed` | the range certificate is not installed. [Before your first clone](#before-your-first-clone) |
| `Failed to authenticate user` | the handout password is stale. Use the one you set at first login, or a token |
| merged, but you still cannot log in | give it five minutes, then ask for `journalctl -u c3t-roster -n 50` |
| `Permission denied (publickey)` | the key in `keys/<user>.pub` is not the one your client is offering |
| you land somewhere unexpected | only `xo`, `cic` and `platform_owner` get a host shell. Everyone else, Section Leaders included, gets the workspace |
