#!/usr/bin/env bash
#
# teardown.sh - take BFE-Server down, with the data decision made explicitly.
#
#   sudo ./teardown.sh --instances                 # tonight's containers and VMs only
#   sudo ./teardown.sh --keep-data                 # remove the platform, keep every record
#   sudo ./teardown.sh --destroy-data              # remove the platform AND the records
#   sudo ./teardown.sh --destroy-data --keep-db    # ... but keep the database
#
# One of the three modes is required. There is no default, because the difference between
# them is the difference between a reinstall and losing the semester's attendance record.
#
# --keep-data is reversible: re-run deploy.sh against the same host and everything under
# /srv/c3t, /etc/c3t and /var/lib/c3t/backups is still there, secrets included, so issued
# flags and cadet keys still work. --destroy-data is not reversible.
#
# Nothing here flushes a chain, a table or a directory it does not own. Removal is confined
# by rm_tree() to the four directories the platform installs into, and the firewall work
# deletes only the C3T-* chains and the jumps into them.

set -euo pipefail

INSTALL_DIR=/opt/c3t
DATA_DIR=/srv/c3t
ETC_DIR=/etc/c3t
BACKUP_DIR=/var/lib/c3t/backups
COMPOSE_FILE="$INSTALL_DIR/deploy/compose.yml"
COMPOSE_ENV="$ETC_DIR/compose.env"
COMPOSE_PROJECT=c3t

# Every unit deploy/host/bootstrap.sh installs, from deploy/host/systemd/.
UNITS="c3t.service c3t-firewall.service c3t-dnswatch.service
       c3t-backup.service c3t-backup.timer
       c3t-offhost-backup.service c3t-offhost-backup.timer
       c3t-offsite.service c3t-offsite.timer
       c3t-reap.service c3t-reap.timer
       c3t-deploy.service c3t-deploy.timer
       c3t-sections.service c3t-sections.timer
       c3t-decks.service c3t-decks.timer
       c3t-archive.service c3t-archive.timer
       c3t-deck-upload.service c3t-deck-upload.path
       c3t-plans.service c3t-plans.timer
       c3t-monitor.service c3t-monitor.timer
       c3t-prune.service c3t-prune.timer
       c3t-ci.service c3t-ci.timer
       c3t-demo-reset.service c3t-demo-reset.timer
       c3t-roster.path c3t-roster.service c3t-roster.timer c3t-canary.service c3t-canary.timer"

# Installed outside the four owned directories, so each is removed by name, never by glob.
HOST_FILES="/usr/local/sbin/c3tctl
            /usr/local/bin/c3t-shell
            /usr/local/bin/c3t
            /usr/local/libexec/c3t-login
            /etc/sudoers.d/c3t
            /etc/ssh/sshd_config.d/00-c3t.conf
            /etc/sysctl.d/90-c3t.conf
            /etc/modules-load.d/c3t.conf
            /etc/systemd/journald.conf.d/c3t.conf
            /etc/audit/rules.d/c3t.rules"

# Groups deploy/host/roster.py creates.
GROUPS="c3t-users c3t-staff c3t-admin c3t-sl c3t-black c3t-gold c3t-grey c3t-red"

MODE=""
DRY_RUN=0
ASSUME_YES=0
I_KNOW=0
BACKUP_FIRST=-1          # -1 = decide from the mode
REMOVE_ACCOUNTS=0
REMOVE_IMAGES=0
INSTANCE_DATE=""

KEEP_DB=0 KEEP_GITEA=0 KEEP_WORKSPACES=0 KEEP_ARTIFACTS=0 KEEP_EXERCISES=0
KEEP_ROSTER=0 KEEP_GOLDEN=0 KEEP_SECRETS=0 KEEP_TLS=0 KEEP_BACKUPS=0
KEEP_SOURCES=0

C_OK=""; C_WARN=""; C_ERR=""; C_DIM=""; C_OFF=""
if [ -t 1 ]; then
    C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_DIM=$'\033[2m'; C_OFF=$'\033[0m'
fi

say()   { printf '%s\n' "$*"; }
head1() { printf '\n%s== %s %s%s\n' "$C_DIM" "$1" "$(printf '=%.0s' $(seq 1 $((50 - ${#1}))))" "$C_OFF"; }
ok()    { printf '  %s+%s %s\n' "$C_OK" "$C_OFF" "$*"; }
step()  { printf '    %s\n' "$*"; }
warn()  { printf '  %s!%s %s\n' "$C_WARN" "$C_OFF" "$*" >&2; }
die()   { printf '  %sx%s %s\n' "$C_ERR" "$C_OFF" "$*" >&2; exit 1; }

usage() {
    sed -n '2,20p' "$0" | sed 's/^#\{1,2\} \{0,1\}//'
    cat <<'USAGE'

Modes (exactly one required):
  --instances       Destroy running instances only - target containers, VM domains and
                    their overlays - through c3tctl, so the database stays consistent.
                    Services, timers, accounts and all data stay. This is the 2000
                    practice-night cleanup, and c3t-reap.timer already does it hourly.
  --keep-data       Remove the platform, keep every record. Stops and removes the compose
                    stack, the systemd units, the C3T firewall chains, the sshd drop-in,
                    the sudoers entry and /opt/c3t. Everything under /srv/c3t, /etc/c3t
                    and /var/lib/c3t/backups stays, and so do the Unix accounts.
  --destroy-data    Everything --keep-data does, plus /srv/c3t (which is where Postgres
                    and Gitea actually live - they are bind mounts, not volumes),
                    /etc/c3t and the on-host backups. This deletes the semester's
                    attendance and completion record. Requires typing the phrase
                    "destroy c3t data" unless you pass both --yes and --i-know.

Keeping parts of the data (only meaningful with --destroy-data):
  --keep-db         keep /srv/c3t/postgres   (attendance, submissions, notes)
  --keep-gitea      keep /srv/c3t/gitea      (the Gitea repositories themselves)
  --keep-workspaces keep /srv/c3t/workspaces (cadets' own work)
  --keep-artifacts  keep /srv/c3t/artifacts  (uploaded deliverables)
  --keep-exercises  keep /srv/c3t/exercises  (staged exercise definitions)
  --keep-roster     keep /srv/c3t/roster     (the approved roster checkout)
  --keep-sources    keep /srv/c3t/exercise-source and /srv/c3t/lesson-source (the
                    root-owned clones of the approved Gitea branches)
  --keep-golden     keep /srv/c3t/golden and /srv/c3t/overlays (VM images)
  --keep-secrets    keep /etc/c3t secrets and config.yml. Rotating the flag secret
                    invalidates every flag ever issued, so think before dropping this.
  --keep-tls        keep /etc/c3t/tls        (the cert the team's laptops trust)
  --keep-backups    keep /var/lib/c3t/backups

Other:
  --backup-first    c3tctl backup before removing anything (default: on for
                    --destroy-data, off otherwise)
  --no-backup       skip that backup even when destroying
  --remove-accounts also delete the cadets' Unix accounts, homes and authorized_keys.
                    Off by default: deleting a person's account is its own decision.
  --remove-images   also delete the locally built c3t-* images
  --date YYYY-MM-DD with --instances, tear down one practice date
  --dry-run         print every action, execute nothing
  --yes, -y         do not prompt
  --i-know          acknowledge --destroy-data non-interactively (needs --yes too)
  --help, -h        this
USAGE
}

run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '    %sdry%s %s\n' "$C_DIM" "$C_OFF" "$(printf '%q ' "$@")"
        return 0
    fi
    "$@"
}

# A read-only probe. Also inert under --dry-run: "read-only" is a claim about the command
# we believe we are running, and --dry-run should not rest on that claim being true.
probe_out() {
    [ "$DRY_RUN" -eq 1 ] && { printf ''; return 0; }
    "$@" 2>/dev/null || true
}

# The only thing in this file that deletes a path. Everything it is given must live inside
# one of the four directories the platform installs into.
rm_tree() {
    local path=$1
    case "$path" in
        "$DATA_DIR"|"$DATA_DIR"/*|"$ETC_DIR"|"$ETC_DIR"/*|"$INSTALL_DIR"|"$INSTALL_DIR"/*|"$BACKUP_DIR"|"$BACKUP_DIR"/*) ;;
        *) die "refusing to remove '$path': outside the platform's own directories" ;;
    esac
    case "$path" in *..*|*//*) die "refusing to remove '$path': suspicious path" ;; esac
    [ -e "$path" ] || return 0
    run rm -rf --one-file-system -- "$path"
}

compose() {
    [ -f "$COMPOSE_FILE" ] || return 0
    local env_args=()
    [ -f "$COMPOSE_ENV" ] && env_args=(--env-file "$COMPOSE_ENV")
    run docker compose --project-name "$COMPOSE_PROJECT" \
        "${env_args[@]}" -f "$COMPOSE_FILE" "$@"
}

parse_args() {
    local seen=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --instances)       MODE=instances;    seen=$((seen+1)) ;;
            --keep-data)       MODE=keep-data;    seen=$((seen+1)) ;;
            --destroy-data)    MODE=destroy-data; seen=$((seen+1)) ;;
            --keep-db)         KEEP_DB=1 ;;
            --keep-gitea)      KEEP_GITEA=1 ;;
            --keep-workspaces) KEEP_WORKSPACES=1 ;;
            --keep-artifacts)  KEEP_ARTIFACTS=1 ;;
            --keep-exercises)  KEEP_EXERCISES=1 ;;
            --keep-roster)     KEEP_ROSTER=1 ;;
            --keep-sources)    KEEP_SOURCES=1 ;;
            --keep-golden)     KEEP_GOLDEN=1 ;;
            --keep-secrets)    KEEP_SECRETS=1 ;;
            --keep-tls)        KEEP_TLS=1 ;;
            --keep-backups)    KEEP_BACKUPS=1 ;;
            --backup-first)    BACKUP_FIRST=1 ;;
            --no-backup)       BACKUP_FIRST=0 ;;
            --remove-accounts) REMOVE_ACCOUNTS=1 ;;
            --remove-images)   REMOVE_IMAGES=1 ;;
            --date)            INSTANCE_DATE=${2:?--date needs YYYY-MM-DD}; shift ;;
            --dry-run)         DRY_RUN=1 ;;
            --yes|-y)          ASSUME_YES=1 ;;
            --i-know)          I_KNOW=1 ;;
            --help|-h)         usage; exit 0 ;;
            *)                 usage >&2; die "unknown option: $1" ;;
        esac
        shift
    done
    [ "$seen" -le 1 ] || die "--instances, --keep-data and --destroy-data are mutually exclusive"
    [ -n "$MODE" ] || { usage >&2; die "pick one of --instances, --keep-data or --destroy-data"; }
    if [ -n "$INSTANCE_DATE" ]; then
        [ "$MODE" = instances ] || die "--date only applies to --instances"
        case "$INSTANCE_DATE" in
            [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;;
            *) die "--date must be YYYY-MM-DD" ;;
        esac
    fi
    [ "$BACKUP_FIRST" -eq -1 ] && { [ "$MODE" = destroy-data ] && BACKUP_FIRST=1 || BACKUP_FIRST=0; }
    return 0
}

keeping()   { printf '  %skeep%s     %s\n'    "$C_OK"  "$C_OFF" "$*"; }
destroying(){ printf '  %sDESTROY%s  %s\n'    "$C_ERR" "$C_OFF" "$*"; }

# The plan is printed before anything is confirmed, so the decision is made against what
# will actually happen rather than against which flags were remembered.
print_plan() {
    head1 plan
    case "$MODE" in
        instances)
            destroying "instances${INSTANCE_DATE:+ for $INSTANCE_DATE} (containers, VM domains, overlays)"
            keeping    "services, timers, database, all data, accounts"
            ;;
        keep-data)
            destroying "compose stack, systemd units, C3T firewall chains, host files, $INSTALL_DIR"
            keeping    "$DATA_DIR (database, Gitea, workspaces, artifacts, golden images)"
            keeping    "$ETC_DIR (secrets, config, TLS)  and  $BACKUP_DIR"
            keeping    "Unix accounts and authorized_keys"
            ;;
        destroy-data)
            destroying "compose stack, systemd units, C3T firewall chains, host files, $INSTALL_DIR"
            local d
            for d in "postgres:the attendance and submission record:$KEEP_DB" \
                     "gitea:the Gitea repositories themselves:$KEEP_GITEA" \
                     "workspaces:every cadet's own work:$KEEP_WORKSPACES" \
                     "artifacts:uploaded deliverables:$KEEP_ARTIFACTS" \
                     "exercises:staged exercise definitions:$KEEP_EXERCISES" \
                     "roster:the approved roster checkout:$KEEP_ROSTER" \
                     "exercise-source:the approved exercise checkout:$KEEP_SOURCES" \
                     "lesson-source:the approved section-plan checkout:$KEEP_SOURCES" \
                     "golden:VM golden images:$KEEP_GOLDEN"; do
                IFS=: read -r name what keep <<<"$d"
                if [ "$keep" -eq 1 ]; then keeping "$DATA_DIR/$name - $what"
                else destroying "$DATA_DIR/$name - $what"; fi
            done
            if [ "$KEEP_SECRETS" -eq 1 ]; then keeping "$ETC_DIR secrets - issued flags stay valid"
            else destroying "$ETC_DIR secrets - every flag ever issued becomes invalid"; fi
            if [ "$KEEP_TLS" -eq 1 ]; then keeping "$ETC_DIR/tls"
            else destroying "$ETC_DIR/tls - laptops will have to trust a new certificate"; fi
            if [ "$KEEP_BACKUPS" -eq 1 ]; then keeping "$BACKUP_DIR"
            else destroying "$BACKUP_DIR - the on-host backups too"; fi
            ;;
    esac
    if [ "$REMOVE_ACCOUNTS" -eq 1 ]; then destroying "cadet Unix accounts, homes and authorized_keys"
    elif [ "$MODE" != instances ]; then keeping "Unix accounts (pass --remove-accounts to delete them)"; fi
    [ "$REMOVE_IMAGES" -eq 1 ] && destroying "locally built c3t-* images"
    if [ "$BACKUP_FIRST" -eq 1 ]; then keeping "a fresh c3tctl backup is taken first"; fi
    say ""
}

confirm() {
    [ "$DRY_RUN" -eq 1 ] && return 0
    if [ "$MODE" = destroy-data ]; then
        if [ "$ASSUME_YES" -eq 1 ] && [ "$I_KNOW" -eq 1 ]; then return 0; fi
        [ -t 0 ] || die "--destroy-data with no terminal needs both --yes and --i-know"
        local reply
        printf '  This deletes the records listed above. Type %sdestroy c3t data%s to continue: ' "$C_ERR" "$C_OFF"
        read -r reply
        [ "$reply" = "destroy c3t data" ] || die "cancelled"
        return 0
    fi
    [ "$ASSUME_YES" -eq 1 ] && return 0
    [ -t 0 ] || die "no terminal to confirm at; pass --yes"
    local reply
    printf '  Proceed? [y/N] '
    read -r reply
    case "$reply" in y|Y|yes|YES) return 0 ;; *) die "cancelled" ;; esac
}

backup_now() {
    [ "$BACKUP_FIRST" -eq 1 ] || return 0
    head1 backup
    if [ "$DRY_RUN" -eq 1 ]; then
        step "dry c3tctl backup"
        return 0
    fi
    if ! command -v c3tctl >/dev/null 2>&1; then
        warn "c3tctl is not installed, so no backup can be taken."
        [ "$I_KNOW" -eq 1 ] || die "refusing to destroy data with no backup; pass --no-backup to accept that"
        return 0
    fi
    run c3tctl backup
    ok "backup written under $BACKUP_DIR"
}

# Through c3tctl, so the database learns the instances are gone. Falling back to raw docker
# would leave rows claiming instances that no longer exist.
teardown_instances() {
    head1 instances
    if ! command -v c3tctl >/dev/null 2>&1 && [ "$DRY_RUN" -eq 0 ]; then
        warn "c3tctl is absent; skipping the database-consistent teardown"
        return 0
    fi
    if [ -n "$INSTANCE_DATE" ]; then
        run c3tctl teardown --date "$INSTANCE_DATE"
        ok "instances for $INSTANCE_DATE destroyed"
    else
        run c3tctl reap
        ok "expired instances reaped"
        step "c3tctl reap only takes expired instances; use --date to force one practice night"
    fi
}

stop_stack() {
    head1 services
    local unit
    for unit in $UNITS; do
        run systemctl disable --now "$unit" >/dev/null 2>&1 || true
    done
    ok "systemd units stopped and disabled"

    # `down` removes the containers and the c3t-control network but never touches the bind
    # mounts under /srv/c3t, which is where the data actually lives.
    compose down --remove-orphans || warn "compose down reported an error; continuing"
    ok "compose stack removed"

    if [ "$REMOVE_IMAGES" -eq 1 ]; then
        local images
        images=$(probe_out docker images --format '{{.Repository}}:{{.Tag}}' --filter 'reference=c3t-*')
        if [ -n "$images" ]; then
            run docker rmi $images || warn "some images are still in use; left alone"
        fi
        ok "locally built c3t-* images removed"
    fi
}

remove_libvirt_network() {
    command -v virsh >/dev/null 2>&1 || return 0
    probe_out virsh net-info c3t-range | grep -q . || return 0
    run virsh net-destroy c3t-range >/dev/null 2>&1 || true
    run virsh net-undefine c3t-range >/dev/null 2>&1 || true
    ok "libvirt network c3t-range removed"
}

# Deletes only the chains deploy/host/firewall.py created, and only the jumps into them.
# The parent chains - DOCKER-USER, FORWARD, INPUT - are never flushed: Docker and libvirt
# keep their own rules there and flushing would take the host's networking with it.
remove_firewall() {
    head1 firewall
    command -v iptables >/dev/null 2>&1 || { step "iptables absent; nothing to remove"; return 0; }
    local parent child
    for parent in DOCKER-USER FORWARD; do
        run iptables -w 10 -D "$parent" -j C3T-FORWARD 2>/dev/null || true
    done
    run iptables -w 10 -D INPUT -j C3T-INPUT 2>/dev/null || true
    for child in C3T-FORWARD C3T-INPUT C3T-ACCESS; do
        run iptables -w 10 -F "$child" 2>/dev/null || true
        run iptables -w 10 -X "$child" 2>/dev/null || true
    done
    ok "C3T-FORWARD, C3T-INPUT and C3T-ACCESS removed; parent chains untouched"

    if command -v ip6tables >/dev/null 2>&1; then
        for parent in INPUT FORWARD; do
            run ip6tables -w 10 -D "$parent" -j C3T-IPV6 2>/dev/null || true
        done
        run ip6tables -w 10 -F C3T-IPV6 2>/dev/null || true
        run ip6tables -w 10 -X C3T-IPV6 2>/dev/null || true
        ok "C3T-IPV6 removed"
    fi
}

remove_host_files() {
    head1 host
    local path
    for path in $HOST_FILES; do
        [ -e "$path" ] || continue
        run rm -f "$path"
    done
    ok "CLI entry points, sudoers, sshd drop-in, sysctl, journald and audit rules removed"

    # sshd only if its drop-in was actually there, and never without validating first.
    if [ "$DRY_RUN" -eq 1 ]; then
        step "dry sshd -t && systemctl reload ssh"
    elif command -v sshd >/dev/null 2>&1 || [ -x /usr/sbin/sshd ]; then
        if "${SSHD:-/usr/sbin/sshd}" -t; then
            systemctl reload ssh >/dev/null 2>&1 || systemctl reload sshd >/dev/null 2>&1 || true
            ok "sshd reloaded without the C3T drop-in"
        else
            warn "sshd -t fails even with the C3T drop-in gone; NOT reloading. Fix /etc/ssh/sshd_config."
        fi
    fi

    run systemctl daemon-reload || true
    local unit
    for unit in $UNITS; do
        [ -e "/etc/systemd/system/$unit" ] || continue
        run rm -f "/etc/systemd/system/$unit"
    done
    run systemctl daemon-reload || true
    ok "unit files removed"

    remove_libvirt_network
    rm_tree "$INSTALL_DIR"
    ok "$INSTALL_DIR removed"
    step "note: /etc/fstab still carries usrquota,grpquota and /etc/fstab.pre-c3t is the"
    step "      original. Quotas are harmless if left; restore that file to undo them."
}

remove_accounts() {
    [ "$REMOVE_ACCOUNTS" -eq 1 ] || return 0
    head1 accounts
    local members user group
    members=$(probe_out getent group c3t-users | cut -d: -f4 | tr ',' ' ')
    for user in $members; do
        [ -n "$user" ] || continue
        run userdel --remove "$user" || warn "could not remove $user"
        run rm -f "/etc/ssh/authorized_keys.d/$user"
    done
    for group in $GROUPS; do
        probe_out getent group "$group" | grep -q . || continue
        run groupdel "$group" 2>/dev/null || true
    done
    ok "cadet accounts, homes, keys and the c3t-* groups removed"
}

# /srv/c3t/postgres and /srv/c3t/gitea are bind mounts, not named volumes, so the database
# and the git repositories are deleted here and nowhere else.
remove_data() {
    head1 data
    local name keep
    for name in "postgres:$KEEP_DB" "gitea:$KEEP_GITEA" "workspaces:$KEEP_WORKSPACES" \
                "artifacts:$KEEP_ARTIFACTS" "exercises:$KEEP_EXERCISES" "roster:$KEEP_ROSTER" \
                "golden:$KEEP_GOLDEN" "overlays:$KEEP_GOLDEN" \
                "exercise-source:$KEEP_SOURCES" "lesson-source:$KEEP_SOURCES" \
                "offline:0" "materials:0" "runner:0"; do
        IFS=: read -r name keep <<<"$name"
        [ "$keep" -eq 1 ] && { step "kept $DATA_DIR/$name"; continue; }
        rm_tree "$DATA_DIR/$name"
    done
    # Only if nothing was kept, so a partial destroy leaves the tree coherent.
    if [ -d "$DATA_DIR" ] && [ -z "$(probe_out ls -A "$DATA_DIR")" ]; then
        rm_tree "$DATA_DIR"
    fi
    ok "data directories removed"

    if [ "$KEEP_SECRETS" -eq 1 ]; then
        step "kept $ETC_DIR secrets and config.yml"
    else
        # A sweep, not a list. The hand-written list predated the Gitea work and never
        # grew with it, so --destroy-data reported "secrets removed" while leaving behind
        # gitea-token (a full admin credential), ci-key (the CI worker's private SSH key),
        # and gitea-cadet-users.txt and gitea-initial-users.txt, which hold a first-login
        # password for every member of the team. Anything a later bootstrap step adds is
        # now covered without anybody remembering to come back here. rm_tree confines every
        # deletion to $ETC_DIR/*, and tls is skipped because the next line decides it.
        local secret
        for secret in "$ETC_DIR"/* "$ETC_DIR"/.[!.]*; do
            [ -e "$secret" ] || continue
            [ "$secret" = "$ETC_DIR/tls" ] && continue
            rm_tree "$secret"
        done
        ok "secrets and configuration removed"
    fi
    [ "$KEEP_TLS" -eq 1 ] && step "kept $ETC_DIR/tls" || { rm_tree "$ETC_DIR/tls"; ok "TLS material removed"; }
    if [ -d "$ETC_DIR" ] && [ -z "$(probe_out ls -A "$ETC_DIR")" ]; then
        rm_tree "$ETC_DIR"
    fi
    [ "$KEEP_BACKUPS" -eq 1 ] && step "kept $BACKUP_DIR" || { rm_tree "$BACKUP_DIR"; ok "on-host backups removed"; }
}

main() {
    parse_args "$@"
    [ "$DRY_RUN" -eq 1 ] || [ "$(id -u)" -eq 0 ] || die "run this with sudo"
    print_plan
    confirm
    backup_now
    case "$MODE" in
        instances)
            teardown_instances
            ;;
        keep-data)
            teardown_instances
            stop_stack
            remove_firewall
            remove_host_files
            remove_accounts
            ;;
        destroy-data)
            teardown_instances
            stop_stack
            remove_firewall
            remove_host_files
            remove_accounts
            remove_data
            ;;
    esac
    say ""
    if [ "$DRY_RUN" -eq 1 ]; then
        say "Dry run complete. Nothing was changed."
    else
        case "$MODE" in
            instances)    say "Instances are gone. The platform is still running." ;;
            keep-data)    say "Platform removed. Every record is still on this host; re-run deploy.sh to bring it back." ;;
            destroy-data) say "Platform and the selected data are gone." ;;
        esac
    fi
}

main "$@"
