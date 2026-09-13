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

For the same season with its records, restore the newest snapshot from /var/lib/c3t/backups
or wherever the off-host copy went, before the roster sync:

    sudo docker compose ... exec -T c3t-db pg_restore -U postgres -d c3t --clean /path/c3t.dump
    sudo -u git gitea restore-repo --repo_dir /path/gitea.zip    # see Gitea's own docs
    sudo rsync -a /path/artifacts/ /srv/c3t/artifacts/
    sudo tar -xzf /path/secrets.tar.gz -C /etc                  # flag derivation, session keys

Check it landed against `restore/summary.json`, which carries the row counts at the time the
seed was written.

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
