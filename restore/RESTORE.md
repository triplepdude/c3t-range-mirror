# Rebuilding this range

This directory is the machine half of BFE-Server. It is written by `sudo c3tctl offsite` and
it holds no names, no keys, no flags and no records. Those live in Gitea and in the snapshot
under /var/lib/c3t/backups, and they are restored on top of what this builds.

## From nothing to a running, empty range

    git clone <this repository> bfe && cd bfe
    sudo cp restore/config.yml /etc/c3t/config.yml    # then edit owner and merge_authorities
    sudo cp restore/ci-images.lock /etc/c3t/ci-images.lock
    sudo ./deploy.sh

`deploy.sh` runs four phases: bootstrap (packages, /opt/c3t, secrets, TLS, quotas, sshd,
sudoers, systemd units, the libvirt range network, the compose stack and every timer), gitea
(the c3t organisation and its three repositories with branch protection), schedule (the 25
practice dates and their HTB windows), and doctor --network (live isolation probes). It
refuses a host that still has containers or VMs on it, and deletes nothing if it does.

`restore/images.lock` names the exact image digests the old host was running. Bootstrap pins
its own; if you need this range to be the same range and not merely the same shape, put those
digests into /etc/c3t/compose.env before bringing the stack up.

## Putting the people back

    sudo c3tctl roster sync

That is enough for a new season: accounts come from the merged main of c3t-roster, which is
in Gitea and not here.

For the same season with its records you need a snapshot: one dated folder from
/var/lib/c3t/backups on the old host, or from wherever the off-host copy went. Below it is
SNAP, and NAME is the folder's own name, which is a timestamp.

### 1. Secrets first, before deploy.sh

    sudo tar -xzf SNAP/secrets.tar.gz -C /etc       # and only then: sudo ./deploy.sh

This is the step whose position matters. Bootstrap keeps every secret it finds and
generates the ones it does not, and the database creates its two roles on first start with
whatever passwords are in /etc/c3t at that moment. Unpack the old secrets afterwards and the
files say one password while the database holds another; the API then loses the database the
next time its container is recreated, which may be days later and will not look related.
If the stack is already up on fresh secrets, start again. It is still an empty range.

### 2. Prove the snapshot survived the journey

    sudo rsync -a SNAP /var/lib/c3t/backups/        # no trailing slash on SNAP
    sudo c3tctl restore --verify --snapshot NAME

That restores it into scratch containers and counts what comes back. It touches nothing
else, so there is no reason not to.

### 3. The database

    C="docker compose --env-file /etc/c3t/compose.env -f /opt/c3t/deploy/compose.yml"
    sudo $C stop c3t-api c3t-web
    sudo sh -c "$C exec -T c3t-db pg_restore -U postgres -d c3t --clean --if-exists --exit-on-error < /var/lib/c3t/backups/NAME/c3t.dump"

### 4. Gitea

    sudo $C stop c3t-gitea
    sudo mv /srv/c3t/gitea /srv/c3t/gitea.empty
    sudo c3tctl restore --gitea-into /srv/c3t/gitea --snapshot NAME

`gitea dump` has no matching restore command; `gitea restore-repo` is for something else.
A dump is put back by laying it out as a data directory and rebuilding the database from
the SQL inside it, and that is what --gitea-into does. It refuses a directory with anything
in it, which is why the empty Gitea is moved aside first.

### 5. Everything else, and start it

    sudo rsync -a /var/lib/c3t/backups/NAME/artifacts/ /srv/c3t/artifacts/
    sudo tar -xzf /var/lib/c3t/backups/NAME/secrets.tar.gz -C /etc
    for home in /var/lib/c3t/backups/NAME/homes/*.tar.gz; do
        user=$(basename "$home" .tar.gz)
        sudo mkdir -p "/srv/c3t/workspaces/$user" && sudo tar -xzf "$home" -C "/srv/c3t/workspaces/$user"
    done
    sudo $C up -d
    sudo c3tctl restore --compare --snapshot NAME
    sudo c3tctl roster sync && sudo c3tctl doctor

The secrets go back a second time because the gitea phase of `deploy.sh` wrote tokens for
the empty Gitea that is now set aside. --compare counts every table in the live database
against the counts recorded in the snapshot and names any that differ.

The homes are one archive per cadet and unpack with their ownership intact. They hold a
cadet's work and not their downloads: files over 50 MB and anything under `.cache` were
left out when the snapshot was taken, and `homes.json` beside them says what else was.

### What has been rehearsed, and what has not

Steps 3 and 4 run every week. `c3tctl backup` restores each snapshot's database and Gitea
into scratch containers, with these commands, before it will call the snapshot complete,
and `c3tctl doctor` fails if the newest snapshot has no rehearsal on record.

The order around them has not been run end to end on a spare host. It follows from how
bootstrap.sh and db-init.sh treat a secret that already exists, which is a reading of the
code and not a rehearsal. Do it once, on a machine that does not matter, before the day it
does.

## What is not here, and where it is

| Thing | Where it lives |
|---|---|
| Cadet names, sections, roles, public keys | Gitea: `c3t-roster` |
| Exercise manifests, targets, verifiers | Gitea: `c3t-exercises` |
| Section training plans | Gitea: `c3t-lessons` |
| Attendance, submissions, HTB and THM records | Postgres, in the snapshot |
| Artifacts a cadet handed in | /srv/c3t/artifacts, in the snapshot |
| Flag derivation secret, session keys, tokens | /etc/c3t, in the snapshot, root-only |

The split is deliberate. A public repository that can rebuild the machine is useful to
everybody and dangerous to nobody. A public repository holding a cadet's record is neither.
