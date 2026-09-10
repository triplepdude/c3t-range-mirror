# c3t-roster

Who exists on the range, and the public key each of them logs in with.

## The three repositories

BFE-Server reads these three and nothing else. They are ordered by what somebody with write
access to them can cause.

| Repository | Holds | A push runs | A merge changes |
|---|---|---|---|
| `c3t-roster` | who exists, and their public keys | a YAML parse and `ssh-keygen -l` | who can log in to the range at all |
| `c3t-lessons` | section training plans | a YAML parse, and nothing else | tonight's slides and tonight's Drill Boards |
| `c3t-exercises` | runnable targets and verifiers | a full build and solve/break run inside a sealed, disposable VM | what cadets attack, once the XO deploys it |

Nothing reaches the range without the XO merging it. `main` is protected in all three: no
direct push, no force push, one approval from a named merge authority, and CI must pass on
that exact commit. Administrator override is switched off, so there is no way round it.

Sign in at **https://172.31.1.2/git/** from the EECSNet VPN. The certificate is self-signed
for 172.31.1.2, so expect the browser warning unless your laptop has been given
`/etc/c3t/tls/server.crt`.

## What this repository does to the system

This file is the only thing that grants anybody access. Within five minutes of the XO
merging, `c3tctl roster sync` makes the host match it:

- creates the Unix account, home directory and disk quota
- writes `/etc/ssh/authorized_keys.d/<user>` from the approved public key, and nothing else
  is read when you log in
- sets the `c3t-*` group membership that decides who gets a shell and who is force-shelled
  straight into the range CLI
- records the section that sets a cadet's tier minimum, and the roles that decide who may
  confirm a roster or sign off a task

It also takes things away. Remove somebody and their account is expired and their key file
emptied. Change a key, a role, a section or the `enabled` flag and every outstanding token is
revoked and their workspace destroyed, on the next sync.

**Nothing here executes.** A push causes a YAML parse and an `ssh-keygen -l` on each key
inside a temporary directory. No key material is ever run, and a key carrying
`authorized_keys` options rather than a bare public key is rejected.

An entry with `enabled: false` still gets its permanent index, its account and its quota, and
an empty `authorized_keys` file. It grants nobody anything. That is the normal state for
somebody who has not sent a key yet.

## Adding your public key

Generate a key pair on the machine you will actually sit at, and never put the private half
anywhere near this repository:

```sh
ssh-keygen -t ed25519 -C "your.name@westpoint.edu"
cat ~/.ssh/id_ed25519.pub          # this is the half that goes in
```

Then:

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

Open the pull request against `main`. CI parses the roster and reads every key within two
minutes. Once the XO merges, you can log in within five more:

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

## Where to look when something is wrong

| Symptom | Where |
|---|---|
| the pull request will not go green | the `c3t/exercise` check on the pull request itself |
| merged, but you still cannot log in | give it five minutes, then ask for `journalctl -u c3t-roster -n 50` |
| `Permission denied (publickey)` | the key in `keys/<user>.pub` is not the one your client is offering |
| you land somewhere unexpected | only `xo`, `cic` and `platform_owner` get a host shell. Everyone else, Section Leaders included, gets the workspace |
