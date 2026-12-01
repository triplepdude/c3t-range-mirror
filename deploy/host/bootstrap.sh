#!/usr/bin/env bash
# Install platform files; intentionally does not retire existing workloads.
set -euo pipefail
umask 077
[[ $EUID -eq 0 ]] || { echo 'Run sudo ./deploy/host/bootstrap.sh' >&2; exit 1; }
source /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 22.04 ]] || { echo 'This installer targets the confirmed Ubuntu 22.04 host.' >&2; exit 1; }
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
docker info >/dev/null
docker compose version >/dev/null || { echo 'Install Docker Compose v2 before continuing.' >&2; exit 1; }
if [[ ! -e /etc/c3t/config.yml ]]; then
    if [[ -n $(docker ps -aq) ]] || [[ -n $(virsh list --all --name 2>/dev/null | sed '/^$/d') ]]; then
        echo 'Existing containers or VMs found. Retire the tryout stack before installation; nothing was deleted.' >&2
        exit 1
    fi
fi
apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y \
    python3 python3-venv python3-yaml python3-pip quota rsync openssl git curl \
    auditd unattended-upgrades libvirt-clients libvirt-daemon-system \
    qemu-utils cloud-image-utils virtinst iptables bridge-utils acl
install -d -m 0755 /opt/c3t /usr/local/libexec /srv/c3t /etc/ssh/authorized_keys.d
# 0755 and not 0700 like the rest of /srv/c3t: c3t-edge bind-mounts this read-only and
# serves it at /decks/. It is the one directory here whose contents are meant to leave.
install -d -m 0755 /srv/c3t/decks
install -d -m 0700 /etc/c3t /etc/c3t/tls /var/lib/c3t/backups
if [[ $repo != /opt/c3t ]]; then
    # --chown/--chmod, not a bare -a: -a implies -o -g -p, so a plain copy would carry the
    # checkout's own uid and its group-writable modes onto /opt/c3t. Root executes files from
    # this tree - firewall.py at every boot from c3t.service, and login.py and admin.py from
    # the two NOPASSWD sudoers rules - so whoever owns the checkout would own root.
    rsync -a --chown=root:root --chmod=go-w \
        --exclude .git --exclude .venv --exclude out --exclude .env --exclude __pycache__ "$repo/" /opt/c3t/
    # .git is excluded on purpose - root executes from this tree and a checkout root can
    # write to is a checkout that owns root - so the one fact from it worth keeping is
    # written out here. `c3tctl offsite` puts this in the rebuild seed, which is how a
    # restore knows which commit the range it is replacing was actually running.
    git -C "$repo" rev-parse HEAD > /opt/c3t/.platform-commit 2>/dev/null || true
    chmod 0644 /opt/c3t/.platform-commit 2>/dev/null || true
fi
python3 -m venv /opt/c3t/.venv
/opt/c3t/.venv/bin/pip install -r /opt/c3t/requirements.txt -r /opt/c3t/deploy/app/requirements.txt
# venv and pip both honour the 077 umask at the top of this file, so the interpreter came
# out 0700 root and /usr/local/bin/c3t - the XO's, the CIC's and the coaches' own range CLI -
# died with "Permission denied" for every one of them, at a path root can run perfectly.
# Nothing in here is a secret: it is an interpreter and the packages from requirements.txt.
# Readable and executable, never writable, matching /opt/c3t itself.
chmod -R go-w,go+rX /opt/c3t/.venv
if [[ ! -e /etc/c3t/config.yml ]]; then
    install -m 0600 /opt/c3t/deploy/config.example.yml /etc/c3t/config.yml
fi
for directory in exercises roster workspaces golden overlays artifacts offline materials runner postgres gitea; do
    install -d -m 0750 "/srv/c3t/$directory"
done
setfacl -m u:libvirt-qemu:rx /srv/c3t/golden /srv/c3t/overlays
setfacl -m d:u:libvirt-qemu:rwX /srv/c3t/overlays
chown 10001:10001 /srv/c3t/artifacts
# Gitea's own uid, matching USER_UID/USER_GID in compose.yml. Deliberately not 1000: on a
# host where an administrator already holds uid 1000, that would hand Gitea's database -
# password hashes, tokens, sessions - and every graded repository to a human login.
chown 10002:10002 /srv/c3t/gitea
for secret in secret host-token runner-token web-token web-session-key postgres-password api-db-password web-db-password; do
    if [[ ! -s /etc/c3t/$secret ]]; then openssl rand -hex 32 >"/etc/c3t/$secret"; fi
    chmod 0600 "/etc/c3t/$secret"
done
# Individual file bind mounts are readable by the application's non-root identity.
# /etc/c3t itself remains root-only, so host accounts cannot traverse to the files.
for secret in secret host-token runner-token web-token web-session-key; do
    chown root:10001 "/etc/c3t/$secret"
    chmod 0640 "/etc/c3t/$secret"
done
if [[ ! -e /etc/c3t/tls/server.crt ]]; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 365 \
        -subj '/CN=172.31.1.2' -addext 'subjectAltName=IP:172.31.1.2' \
        -keyout /etc/c3t/tls/server.key -out /etc/c3t/tls/server.crt
fi
chmod 0600 /etc/c3t/tls/server.key
chmod 0644 /etc/c3t/tls/server.crt
# Resolve upstream tags once, then use immutable image digests on every restart.
if [[ ! -e /etc/c3t/compose.env ]]; then
    : >/etc/c3t/compose.env.new
    for pair in 'POSTGRES_IMAGE postgres:16' 'GITEA_IMAGE gitea/gitea:1.26' 'NGINX_IMAGE nginx:stable' 'KALI_IMAGE kalilinux/kali-rolling:latest' 'PYTHON_IMAGE python:3.12-slim-bookworm'; do
        read -r variable reference <<<"$pair"
        docker pull "$reference"
        digest=$(docker image inspect "$reference" --format '{{index .RepoDigests 0}}')
        printf '%s=%s\n' "$variable" "$digest" >>/etc/c3t/compose.env.new
    done
    printf 'API_DB_PASSWORD=%s\nWEB_DB_PASSWORD=%s\n' \
        "$(cat /etc/c3t/api-db-password)" "$(cat /etc/c3t/web-db-password)" >>/etc/c3t/compose.env.new
    mv /etc/c3t/compose.env.new /etc/c3t/compose.env
fi
python3 /opt/c3t/deploy/host/quotas.py
install -m 0755 /opt/c3t/deploy/c3tctl /usr/local/sbin/c3tctl
install -m 0755 /opt/c3t/deploy/host/c3t-shell /usr/local/bin/c3t-shell
install -m 0755 /opt/c3t/deploy/host/c3t-admin-cli /usr/local/bin/c3t
cat >/usr/local/libexec/c3t-login <<'SH'
#!/usr/bin/env bash
set -euo pipefail
exec /opt/c3t/.venv/bin/python /opt/c3t/deploy/host/login.py "$@"
SH
chmod 0755 /usr/local/libexec/c3t-login
visudo -cf /opt/c3t/deploy/host/sudoers
install -m 0440 /opt/c3t/deploy/host/sudoers /etc/sudoers.d/c3t
install -m 0644 /opt/c3t/deploy/host/sshd.conf /etc/ssh/sshd_config.d/00-c3t.conf
install -m 0644 /opt/c3t/deploy/host/profile-motd.sh /etc/profile.d/c3t-motd.sh
install -m 0644 /opt/c3t/deploy/host/profile-environment.sh /etc/profile.d/c3t-environment.sh
# Ubuntu's own message of the day is a product tour, and the five accounts that reach a
# shell here are operating a range, not evaluating a distribution. The operational ones -
# pending updates, a required reboot, a scheduled fsck - are left in place.
for chatter in 00-header 10-help-text 50-motd-news 91-contract-ua-esm-status 91-release-upgrade 95-hwe-eol; do
    [[ -e /etc/update-motd.d/$chatter ]] && chmod -x "/etc/update-motd.d/$chatter" || true
    # motd-news has a timer of its own that runs the script directly rather than through
    # run-parts, so taking the execute bit off left the unit failing 203/EXEC every twelve
    # hours forever. `systemctl --failed` is the command an operator is supposed to be able to
    # trust at 1700; one permanently red unit that is red on purpose teaches them to skip it.
    if [[ $chatter == 50-motd-news ]]; then
        systemctl mask --now motd-news.timer motd-news.service >/dev/null 2>&1 || true
        systemctl reset-failed motd-news.timer motd-news.service >/dev/null 2>&1 || true
    fi
done
# Leaving a config sshd will not parse is how a headless box at 172.31.1.2 stops accepting
# logins at its next reboot, long after whoever ran this has gone home. If the effective
# config does not validate, put the host back the way we found it and stop. sshd -t checks
# the whole file set, so the fault is not necessarily ours - but ours is the part we added.
if ! sshd -t; then
    rm -f /etc/ssh/sshd_config.d/00-c3t.conf
    echo 'sshd rejected the effective configuration (output above). The C3T drop-in has been' >&2
    echo 'removed and sshd was NOT reloaded; the running server is untouched. Fix the reported' >&2
    echo 'line, then re-run this installer.' >&2
    exit 1
fi
# Validate actual effective directives, since OpenSSH uses first-value-wins.
# Not `sshd -T | grep -q ...`: grep -q exits at the first match while sshd is still
# writing the rest of its 90-odd lines, sshd takes SIGPIPE, and `set -o pipefail`
# turns that into a failed install two lines after the config was accepted. Ask sshd
# once, then match against what it said.
effective_sshd=$(sshd -T)
grep -q '^passwordauthentication no$' <<<"$effective_sshd"
grep -q '^permitrootlogin prohibit-password$' <<<"$effective_sshd"
timedatectl set-timezone America/New_York
install -m 0644 /opt/c3t/deploy/host/systemd/* /etc/systemd/system/
install -m 0644 /opt/c3t/deploy/host/sysctl.conf /etc/sysctl.d/90-c3t.conf
printf 'br_netfilter\n' >/etc/modules-load.d/c3t.conf
modprobe br_netfilter
sysctl --system >/dev/null
if ! virsh net-info c3t-range >/dev/null 2>&1; then
    virsh net-define /opt/c3t/deploy/host/range-network.xml
fi
virsh net-autostart c3t-range
virsh net-start c3t-range 2>/dev/null || virsh net-info c3t-range | grep -q 'Active:.*yes'
install -d /etc/systemd/journald.conf.d
install -m 0644 /opt/c3t/deploy/host/journald.conf /etc/systemd/journald.conf.d/c3t.conf
install -m 0644 /opt/c3t/deploy/host/audit.rules /etc/audit/rules.d/c3t.rules
augenrules --load
source /etc/c3t/compose.env
postgres_gid=$(docker run --rm --network none --entrypoint id "$POSTGRES_IMAGE" -g postgres)
for secret in postgres-password api-db-password web-db-password; do
    chown "root:$postgres_gid" "/etc/c3t/$secret"
    chmod 0640 "/etc/c3t/$secret"
done
docker build --build-arg KALI_IMAGE="$KALI_IMAGE" -t c3t-workspace:local -f /opt/c3t/deploy/workspace/Dockerfile /opt/c3t
# The targets a section plan may name, from deploy/targets/catalogue.yml. Built here and
# not by CI, on the operator-approved base already in /etc/c3t/ci-images.lock, with no
# network: a target that needs the internet to build is a target that cannot be rebuilt on
# a night when the internet is down. The c3t-exercise/ tag is the one namespace the runner
# accepts without an immutable digest, and it is reserved for images built from this tree.
while read -r image build; do
    [ -n "$image" ] || continue
    docker build --network none --build-arg BASE_IMAGE="$PYTHON_IMAGE" \
        -t "$image" -f "/opt/c3t/deploy/targets/$build/Dockerfile" /opt/c3t
done <<<"$(python3 /opt/c3t/deploy/host/catalogue.py --images)"
docker compose --env-file /etc/c3t/compose.env -f /opt/c3t/deploy/compose.yml build
systemctl daemon-reload
systemctl enable --now c3t.service
systemctl enable --now c3t-firewall.service
systemctl enable --now c3t-dnswatch.service
systemctl reload ssh
systemctl enable --now unattended-upgrades
systemctl enable --now c3t-backup.timer c3t-reap.timer c3t-deploy.timer \
    c3t-monitor.timer c3t-prune.timer c3t-roster.path c3t-roster.timer c3t-ci.timer c3t-demo-reset.timer \
    c3t-sections.timer c3t-plans.timer c3t-decks.timer c3t-archive.timer c3t-deck-upload.path \
    c3t-canary.timer
# The off-host copy is the one timer that is not enabled unconditionally. With no
# destination it fails every week by design, to say the copies do not exist; but once an
# operator has decided not to keep any, re-enabling that on every install just leaves a
# permanently red unit for people to learn to ignore.
if [[ $(python3 -c "import yaml;print(yaml.safe_load(open('/etc/c3t/config.yml')).get('offhost_backup'))") == disabled ]]; then
    systemctl disable --now c3t-offhost-backup.timer 2>/dev/null || true
else
    systemctl enable --now c3t-offhost-backup.timer
fi
# The public rebuild seed, on the same three-state rule as the off-host copy above.
if [[ $(python3 -c "import yaml;print(yaml.safe_load(open('/etc/c3t/config.yml')).get('offsite_repo'))") == disabled ]]; then
    systemctl disable --now c3t-offsite.timer 2>/dev/null || true
else
    systemctl enable --now c3t-offsite.timer
fi
echo 'Platform started. Keep this SSH session open until a second administrator login succeeds.'
echo 'Next: sudo /opt/c3t/.venv/bin/python /opt/c3t/deploy/gitea/bootstrap.py'
echo 'Then seed approved roster keys, configure CI and run: c3tctl schedule sync; c3tctl doctor --network'
