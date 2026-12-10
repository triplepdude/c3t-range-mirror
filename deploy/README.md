# BFE-Server deployment and handover

This implements the [design](../docs/BFE-Server.md) for **Ubuntu 22.04.5**, private IP
**172.31.1.2**, with Docker, KVM/libvirt and OpenSSH already installed. Run installation
on BFE-Server. These scripts have not been executed against the live remote server.
The installer refuses an occupied first-install host; it never deletes the tryout stack.

## Confirmed decisions and operator inputs

- Red → Grey → Gold → Black is cumulative. THM paths are assignments, not specialties.
- Only XO/CIC/platform-owner roles get host shells; Section Leaders use workspaces.
- Demo uses index 26; visitors hold 21–25; cadets hold 1–20 and 27–46. No index is reused
  within an academic year, so added cadets take slots above the demo index, not free ones.
- `172.21.0.0/24` is a Docker bridge on this host only. No EECSNet/VLAN changes are made.
- Gitea uses `https://172.31.1.2/git/`; detail pages use a self-signed IP certificate.
- A separate local KVM CI worker tests PR/main commits; XO merge approval and trusted
  successful CI are required before deployment. Production loads the tested images.
- Samba DC/member addresses are `172.22.0.10`, `.11`, `.12`, inside the isolated range.

Supply the real roster/keys, named Gitea approvers, challenge definitions and verifier
fixtures, AD DNS domain and NetBIOS names, approved golden images/digests and off-host
backup destination. Those values are not invented here. Visitor approval is an explicit
operator choice (`immediate` or `pr`) recorded in config or selected at command invocation.

## Install

`../deploy.sh` runs steps 2, 5 and the two `c3tctl` commands in step 7 in order, pausing
after the installer until you confirm a second SSH session works. Use `--dry-run` first.
The numbered steps below are what it does and what it deliberately leaves to you; read
them before running it. `../teardown.sh` reverses it, with `--keep-data` or
`--destroy-data` naming the data decision explicitly.

1. Confirm the clean baseline with `docker ps -a`, `virsh list --all`, and `ss -tulpn`.
   Verify that the supported EECSNet VPN routes to `172.31.1.2`. Keep an administrative
   SSH session open while testing the new key-only configuration.
2. Check out this repository on BFE-Server. Ensure Docker Compose v2 or later is available.
   Run `sudo ./deploy/host/bootstrap.sh`.
3. The installer copies source to `/opt/c3t`, installs host dependencies, creates protected
   local config/secrets, enables ext4 root quotas, resolves base tags to image digests,
   builds Kali/application/runner images, validates sshd/sudoers, installs timers and starts
   services. A non-ext4 root or separate data mount stops for explicit quota configuration.
   No second disk is required. The existing administrator's authorized keys are preserved.
4. Edit `/etc/c3t/config.yml` for the owner, visitor policy and off-host backup destination.
   IP, timezone and documented paths are deployment constants; changing descriptive config
   labels alone does not relocate services.
5. Run `sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/bootstrap.py`. Read the initial
   admin credential locally in `/etc/c3t/gitea-initial-admin.txt`, create named XO/CIC users,
   then rerun with `--approver USER` for each merge authority. Give SLs repository write
   access. See [Gitea setup](gitea/README.md).
6. Trust `/etc/c3t/tls/server.crt` on team laptops/VMs. Renew before its one-year expiry;
   restart `c3t-edge` after replacing it.
7. Submit real roster entries/public keys through Gitea PRs. Roster CI validates data without
   executing it and does not need the VM worker. After the XO merges, run:

   ```sh
   sudo c3tctl roster sync
   sudo c3tctl schedule sync
   ```

   Five disabled visitors and demo are provisioned without inventing cadets. Demo is enabled
   only when the approved roster has `keys/demo.pub`. Existing unmanaged Unix accounts are
   refused, not repurposed. Cadet UIDs own their quota-limited homes. No cadet joins Docker,
   sudo or libvirt host groups.
8. Log in test cadets and run `sudo c3tctl doctor --network`. Login produces draft evidence;
   final attendance requires `c3t roster confirm` by the responsible Section Leader.

## Services and isolation

Compose runs Postgres16, API, a separate SELECT-only web process, Gitea and the privileged
runner. Nginx publishes only `172.31.1.2:80/443`. Port 80 has section aggregates/static assets;
detail/auth paths redirect to TLS. The DB has no published port; API/Gitea maintenance ports
bind only to loopback. The host-network runner listens at `172.21.0.1:8090`, admitted only
from the API. No vulnerable target has campus/internet egress.

Only the runner gets Docker/libvirt sockets and NET_ADMIN. The web process has no host,
runner or flag secret and cannot modify the DB. Root owns `/etc/c3t`; individually mounted
secret files grant read access only to their service group. Credentials never enter git.
The workspace has a read-only root, bounded temporary storage and the user's own UID/GID
against a persistent home. Key, role and section changes revoke tokens and terminate old
workspace access. `c3t-shell` identifies the caller through sudo, not user-supplied UID data.

## CI and exercise deployment

Follow [CI setup](ci/README.md). Its default allocation is 2 vCPU/4 GiB/40 GiB sparse disk;
this fits the design's headroom, and provisioning checks current resources. The sealed
worker receives candidate source, approved images and a trusted harness over host-initiated
SSH. Disposable jobs cannot initiate network connections or obtain approval credentials.

`make export` creates the platform calendar/HTB seed and 26 **authoring drafts** that start
from the deck's PE text. All 55 practices of the year are seeded: the fall's 27 deck nights,
of which the workshop has no platform PE, and the spring's 28 lab nights and sessions, which
need no draft because a lab lives under `labs/`.
Drafts require authored targets, tiers, verifiers, known-good/bad fixtures and offline assets
before `draft: false`. The source contains no numeric THM targets: import the real values,
never substitute invented percentages. See [exercise authoring](gitea/exercise-guide.md)
and [runner contract](runner/README.md).

The candidate's `ci/images.lock` must be a subset of `/etc/c3t/ci-images.lock`. Operator-load
approved image digests first; CI does not pull arbitrary PR-supplied images. Add `ci/solve.sh`
and `ci/break.sh` for positive/negative verifier testing. Manual tasks remain human judgements.

```sh
sudo c3tctl deploy --date 2026-09-21
sudo c3tctl doctor --network
```

Deployment fetches approved main, verifies its trusted exact-SHA status and local test
receipt, checks the exported image archive, then loads the tested image IDs. It never executes
target Compose files on production or rebuilds after approval. Immutable files are staged
under `/srv/c3t/exercises/exercises/ID`. Reusing an ID with different files is refused;
version revised instruments. Offline bundles are written to `/srv/c3t/offline`; distribute
them to SL laptops before practice.

### Section Drill Boards

Section Leaders do not author exercises. They write a plan with `c3t plan`, or push
`sections/<date>/<section>.yml` to `c3t-lessons` themselves; the XO merges, and the same
three drills become that section's slide and its **Drill Board** for the 1715-1820 block. A
section with no merged plan gets a board too, from the lesson's own default drills.

```sh
sudo c3tctl sections --date today      # normally the c3t-sections.timer at 1545 does this
```

A board is a `practices` row and three `tasks` rows. Each drill is `verify: manual`, signed
off by the Section Leader in the room, `verify: answer`, graded against answers the Section
Leader listed, or `verify: flag`, a per-cadet flag planted on a box.

A plan that names no box is profile `none` and is never staged under `/srv/c3t/exercises`:
`c3t start` returns 409 and `c3t check` has nothing to run. A plan that names a box names it
by key from `deploy/targets/catalogue.yml`, and what is staged is written from the catalogue,
so each cadet starts their own copy on their own /24. Either way no plan-derived string
becomes an argument to bash, docker or virsh. Boards carry no offline bundle.

Boards are created twice - by `c3tctl deploy --date tomorrow` at 0300 and by
`c3t-sections.timer` at 1545 - and are refused once a drill has been signed off, like any
used instrument. They are section-scoped: a Section Leader can only record a completion on
their own section's board. That is a grading boundary, not an access boundary - task text is
readable by any cadet who names the id, here as everywhere else on the platform.

A cadet reaches their own with `c3t drills`, or `--exercise board` in front of any command.
A bare `c3t status` or `c3t start` at 1720 still answers about the night's team practice,
and `c3t review` with no `--exercise` on a board night is refused rather than resolved,
because task ids start at 1 on every instrument.

Profiles: none/personal/shared/vm. Per-cadet flags are supported for personal/workspace
targets; shared/VM tasks use script/artifact/manual checks. VM goldens must be verified
standalone qcow2 with DHCP and qemu-guest-agent; CI needs matching goldens in its sealed base.
Verifier containers receive only approved checker files and read-only user work/artifacts,
with a 30-second deadline. Errors/timeouts are recorded distinctly for SL manual override.

## Removal

`sudo ../teardown.sh --keep-data` stops and removes the compose stack, the systemd units,
the C3T firewall chains, the sshd drop-in, the sudoers entry and `/opt/c3t`, and leaves
`/srv/c3t`, `/etc/c3t` and `/var/lib/c3t/backups` untouched — re-running `deploy.sh` brings
the same range back with the same secrets, so previously issued flags still verify.

`sudo ../teardown.sh --destroy-data` additionally deletes the data. Postgres and Gitea are
bind mounts under `/srv/c3t`, not named volumes, so that directory *is* the database and
the repositories. It takes a backup first unless you pass `--no-backup`, prints a keep and
destroy plan, and requires the phrase `destroy c3t data` before proceeding. Per-dataset
`--keep-db`, `--keep-gitea`, `--keep-workspaces`, `--keep-artifacts`, `--keep-exercises`,
`--keep-roster`, `--keep-golden`, `--keep-secrets`, `--keep-tls` and `--keep-backups` cut
finer. Unix accounts survive unless you ask for `--remove-accounts`.

Neither mode touches `/etc/fstab`; `bootstrap.sh` leaves the original at
`/etc/fstab.pre-c3t` if you want to undo the quota options.

## Persistent Samba lab

Install `libguestfs-tools`, then prepare and provision with explicit domain names:

```sh
sudo /opt/c3t/deploy/ad/prepare-image.sh /absolute/jammy.qcow2 VERIFIED_SHA256 /srv/c3t/golden/ad-ubuntu.qcow2
sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/ad/manage.py provision \
  --domain YOUR_LAB_DOMAIN --netbios YOUR_NETBIOS_NAME \
  --golden /srv/c3t/golden/ad-ubuntu.qcow2 --sha256 PREPARED_IMAGE_SHA256
```

The uppercase values above are required inputs, not defaults. The scripts create the DC
and two realmd/SSSD Ubuntu members, each 1 vCPU/2 GiB. They have no campus route. A generated
root-only domain credential is passed through the guest agent; cloud-init seeds contain no
password. No vulnerable lesson accounts, SPNs or challenge content are invented.

An approved exercise can declare `target: {profile: vm, lab: ad, ttl_minutes: 130}`. Starting
it grants time-limited access to the three existing lab nodes. Ending it revokes access and
retains the persistent AD VMs. CI for that exercise needs the same lab provisioned inside
its sealed worker and enough worker RAM for the three nested guests. Increase its allocation
deliberately for that milestone; the default4 GiB CI base is for individual small targets.
`manage.py teardown` removes only recorded AD domains and generated overlays/seeds, preserving
the golden image and bootstrap credential.

## Operations

```sh
sudo c3tctl doctor --network
sudo c3tctl deploy --date today
sudo c3tctl teardown --date today
sudo c3tctl roster sync
sudo c3tctl report --week
sudo c3tctl export --semester fall26 >fall26.json
sudo c3tctl thm set a.cadet 55 --path NCL
sudo c3tctl thm import reviewed.csv     # columns uid,path,percent
sudo c3tctl backup
sudo c3tctl visitor enable visitor01 --name 'Actual visitor' --section gold \
  --key /absolute/visitor.pub --expires 2026-10-15 --approval immediate
```

Visitor `--approval immediate` records a root-owned override/audit and takes effect at once;
`--approval pr` creates a roster PR, leaving access unchanged until review/CI/merge. An unset
policy requires explicit selection. `/etc/c3t/visitor-overrides.json` takes precedence for
those slots until the operator removes the override. Visitors expire at the start of the
specified local date; their home and active instances are wiped, while training history stays.

Timers stage tomorrow at 0300, compile boards at 1545, build decks at 1550 and 1705, run the
canary login at 1500, reap every 10 minutes, sync rosters and check disk every 5 minutes,
and on Sundays back up at 0200, refresh the public rebuild seed at 0300, copy off-host at
0400 and prune build cache at 0430. The runner also reaps internally. `sudo c3tctl brief`
lists whatever needs somebody, and `systemctl --failed` and `journalctl -u c3t-NAME` show
why. Disk below 20% free is a journal and dashboard warning; below 15% the monitor takes
space back and the runner refuses new instances. The off-host copy fails visibly until its
destination is configured, or is switched off with `offhost_backup: disabled`.

## Backup, recovery and updates

Completed backups contain a PostgreSQL custom dump, Gitea's supported live dump, artifacts,
exercise/roster copies, each cadet's home as its own archive, the permanent identity ledger
and a separate root-only secrets archive. A snapshot is labelled complete only after it has
been restored: the dump into a scratch database and Gitea into a scratch directory, in
containers with no network, with the row counts compared. Finished snapshots have SHA-256
manifests, and the newest two are kept, which is the last two weeks. Off-host rsync uses
pinned SSH host keys. Protect the backup destination: it contains flag/session credentials
as well as training records.

`sudo c3tctl restore --verify` rehearses the newest snapshot again at any time and touches
nothing live. Restoring onto a fresh host is [`restore/RESTORE.md`](../restore/RESTORE.md),
which `c3tctl offsite` writes beside the rebuild seed: recover `/etc/c3t` before anything
starts, run `./deploy.sh`, restore the database with `pg_restore`, and put Gitea back with
`sudo c3tctl restore --gitea-into`. Each of those commands is the one the weekly rehearsal
runs. The whole procedure has not been run end to end on a spare host, and the document
says so.

Update with one command, from a checkout of the commit you want:

```sh
sudo c3tctl upgrade --from ~/ay27-practical-lessons --dry-run    # what it would do
sudo c3tctl upgrade --from ~/ay27-practical-lessons
```

It refuses a checkout with uncommitted changes, builds every image it needs before it
changes anything, will not restart the API or the runner while a practice is in progress,
and finishes with the doctor and the canary. Never copy files into `/opt/c3t` by hand: the
doctor compares what is installed with the commit it was stamped with. The compose file,
the schema and the host's sshd and sudo configuration are applied by `bootstrap.sh` and by
nothing else, and an upgrade that would need them says so and stops. Existing databases
are never implicitly dropped; schema changes need explicit migrations.

## Validation and host acceptance

Tests cover generator contracts, role/tier policy, all submission types, attendance confirmation,
HTB/THM provenance, browser token reuse/revocation/TLS, read-only web queries, assessment rules,
runner isolation/lifecycle/concurrency, quotas, Gitea status trust and blob rejection. The SQL
acceptance tests run against real PostgreSQL 16. Docker unit-test calls are controlled doubles.
All 25 decks build; changed slide types were rendered/inspected. Compose and shell syntax are
validated. These checks do not claim a measured deployment or load test on BFE-Server.

Before declaring the live range ready, run design section 22: known-open/nmap separation,
campus-uplink packet captures during target egress attempts, shared/VM/AD ACL expiry,
25 simultaneous starts, restart/reap/orphan cleanup, all dashboard routes with the API down,
a backup restore and a complete offline PE. `doctor --network` supplies positive-control
TCP probes; it does not replace packet captures or hardware measurements. Bootstrap, real
KVM lifecycles and Samba joins still require this host acceptance pass.

References: [Docker firewall ordering](https://docs.docker.com/engine/network/firewall-iptables/),
[Gitea reverse proxies](https://docs.gitea.com/administration/reverse-proxies/),
[Samba provisioning](https://www.samba.org/samba/docs/current/man-html/samba-tool.8.html),
[Ubuntu SSSD joining](https://ubuntu.com/server/docs/how-to/sssd/with-active-directory/).
