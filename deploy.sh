#!/usr/bin/env bash
#
# deploy.sh - stand BFE-Server up from this checkout, in one command.
#
#   sudo ./deploy.sh --dry-run     # print every command, run none of them
#   sudo ./deploy.sh               # do it
#   sudo ./deploy.sh --only doctor # re-run one phase
#
# This is a driver, not an installer. The installer is deploy/host/bootstrap.sh and it is
# the only thing here that touches the host; the other three phases are the follow-ups
# deploy/README.md tells you to run by hand afterwards. Everything this script executes is
# one of the five commands listed in run_phase(), which is what makes --dry-run honest:
# there is no second path that mutates anything.
#
# What it deliberately does NOT do:
#
#   * roster sync. /srv/c3t/roster is a clone of XO-merged Gitea main, and the seeded
#     roster is empty on purpose - "the empty initial roster intentionally grants nobody
#     access to the range". c3t-roster.path and c3t-roster.timer pick the roster up within
#     five minutes of the XO merging it. Forcing it earlier would invert the trust model.
#   * exercise deployment. c3tctl deploy requires a CI receipt against an approved SHA,
#     and no exercise has been authored or reviewed on a fresh host. c3t-deploy.timer
#     stages tomorrow's exercise at 0300 once one exists.
#   * anything needing operator input: config.yml owner and backup destination, named
#     XO/CIC Gitea accounts, Section Leader write access, certificate trust, real roster
#     entries and public keys, AD domain names, approved golden image digests. Those are
#     listed at the end rather than invented. See deploy/README.md.
#
# Teardown is teardown.sh. This script deletes nothing.

set -euo pipefail

REPO=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
INSTALL_DIR=/opt/c3t
VENV_PYTHON="$INSTALL_DIR/.venv/bin/python"

ALL_PHASES="bootstrap gitea schedule doctor"
DRY_RUN=0
ASSUME_YES=0
ONLY=""
SKIP=""

C_OK=""; C_WARN=""; C_ERR=""; C_DIM=""; C_OFF=""
if [ -t 1 ]; then
    C_OK=$'\033[32m'; C_WARN=$'\033[33m'; C_ERR=$'\033[31m'; C_DIM=$'\033[2m'; C_OFF=$'\033[0m'
fi

say()  { printf '%s\n' "$*"; }
head1() { printf '\n%s== %s %s%s\n' "$C_DIM" "$1" "$(printf '=%.0s' $(seq 1 $((50 - ${#1}))))" "$C_OFF"; }
ok()   { printf '  %s+%s %s\n' "$C_OK" "$C_OFF" "$*"; }
step() { printf '    %s\n' "$*"; }
warn() { printf '  %s!%s %s\n' "$C_WARN" "$C_OFF" "$*" >&2; }
die()  { printf '  %sx%s %s\n' "$C_ERR" "$C_OFF" "$*" >&2; exit 1; }

usage() {
    sed -n '2,29p' "$0" | sed 's/^#\{1,2\} \{0,1\}//'
    cat <<'USAGE'

Phases, in order:
  bootstrap   sudo deploy/host/bootstrap.sh - packages, /opt/c3t, secrets, TLS, quotas,
              image digests, sshd and sudoers, systemd units, the libvirt range network,
              the compose stack and every timer. Refuses a host that still has containers
              or VMs on it, and deletes nothing if it does.
  gitea       deploy/gitea/bootstrap.py - the c3t org, c3t-roster, c3t-exercises and
              c3t-lessons, branch protection and the pre-receive hook.
  schedule    c3tctl schedule sync - the 25 practice dates and their HTB windows.
  doctor      c3tctl doctor --network - live checks. Non-zero exit on any failure.

Options:
  --dry-run          print the commands and run none of them
  --yes, -y          do not pause between bootstrap and the follow-up phases
  --only  P[,P...]   run only these phases
  --skip  P[,P...]   run everything except these phases
  --help, -h         this
USAGE
}

# The only thing in this file that executes anything. One command per call, so --dry-run
# is a property of the script's shape rather than a claim about its 500 branches.
#
# It returns the command's status, and every caller pairs it with "|| return 1": these
# phases run with set -e disabled, so without that a failed installer still prints the
# green line that says it worked.
run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        printf '    %sdry%s %s\n' "$C_DIM" "$C_OFF" "$(printf '%q ' "$@")"
        return 0
    fi
    "$@"
}

wanted() {
    local phase=$1
    case ",$SKIP," in *",$phase,"*) return 1 ;; esac
    [ -z "$ONLY" ] && return 0
    case ",$ONLY," in *",$phase,"*) return 0 ;; esac
    return 1
}

parse_args() {
    while [ $# -gt 0 ]; do
        case "$1" in
            --dry-run)  DRY_RUN=1 ;;
            --yes|-y)   ASSUME_YES=1 ;;
            --only)     ONLY=${2:?--only needs a phase list}; shift ;;
            --skip)     SKIP=${2:?--skip needs a phase list}; shift ;;
            --help|-h)  usage; exit 0 ;;
            *)          usage >&2; die "unknown option: $1" ;;
        esac
        shift
    done
    local phase
    for phase in ${ONLY//,/ } ${SKIP//,/ }; do
        case " $ALL_PHASES " in
            *" $phase "*) ;;
            *) die "unknown phase '$phase'; known phases are: $ALL_PHASES" ;;
        esac
    done
}

preflight() {
    head1 preflight
    [ "$DRY_RUN" -eq 1 ] || [ "$(id -u)" -eq 0 ] || die "run this with sudo"
    [ -x "$REPO/deploy/host/bootstrap.sh" ] || die "$REPO/deploy/host/bootstrap.sh is missing or not executable"
    ok "running from $REPO"
    if [ "$DRY_RUN" -eq 1 ]; then
        ok "dry run: nothing below is executed"
    fi
}

# bootstrap.sh ends by telling you to keep your SSH session open until a second
# administrator login succeeds, because it has just rewritten sshd's configuration. Running
# three more phases of provisioning inside that window is exactly what it is warning about.
confirm_login_still_works() {
    [ "$ASSUME_YES" -eq 1 ] && return 0
    [ "$DRY_RUN" -eq 1 ] && return 0
    if [ ! -t 0 ]; then
        die "sshd was just reconfigured. Open a second SSH session, confirm it works, then re-run with --skip bootstrap (or pass --yes to skip this check)."
    fi
    say ""
    warn "sshd has been reconfigured. Open a SECOND ssh session to this host now and confirm"
    warn "it logs in. Do not close this one."
    local reply
    printf '  Did the second login succeed? [y/N] '
    read -r reply
    case "$reply" in
        y|Y|yes|YES) ok "continuing" ;;
        *) die "stopping here. The stack is up; re-run with --skip bootstrap once logins are confirmed." ;;
    esac
}

phase_bootstrap() {
    head1 bootstrap
    step "this is the installer; everything else in this script is a follow-up"
    run "$REPO/deploy/host/bootstrap.sh" || return 1
    ok "packages, /opt/c3t, secrets, TLS, quotas, sshd, sudoers, timers and the compose stack"
    confirm_login_still_works
}

phase_gitea() {
    head1 gitea
    if [ "$DRY_RUN" -eq 0 ] && [ ! -x "$VENV_PYTHON" ]; then
        die "$VENV_PYTHON is missing; run the bootstrap phase first"
    fi
    run "$VENV_PYTHON" "$INSTALL_DIR/deploy/gitea/bootstrap.py" || return 1
    ok "org c3t, repos c3t-roster, c3t-exercises and c3t-lessons, protection, pre-receive hook"
    step "the initial admin credential is in /etc/c3t/gitea-initial-admin.txt"
    step "Section Leaders push section plans to c3t-lessons; the XO merges, and a merged"
    step "plan becomes both a slide and that section's 1715 Drill Board"
    step "only exercise authors need write on c3t-exercises; that queue runs the KVM worker"
}

phase_schedule() {
    head1 schedule
    run c3tctl schedule sync || return 1
    ok "25 practice dates and their HTB windows are in the database"
}

phase_doctor() {
    head1 doctor
    if [ "$DRY_RUN" -eq 1 ]; then
        step "dry c3tctl doctor --network"
        return 0
    fi
    # A failing doctor is the answer, not a crash: print it and carry the exit code out.
    if c3tctl doctor --network; then
        ok "all checks pass"
    else
        warn "doctor reported failures (above). Fix them before the first practice."
        return 1
    fi
}

next_steps() {
    head1 "what only you can do"
    cat <<'NEXT'
  These need decisions or data this script cannot invent. deploy/README.md has the detail.

  1. Edit /etc/c3t/config.yml: platform owner, visitor approval policy (immediate or pr),
     and the off-host backup destination.
  2. In Gitea: create the named XO and CIC accounts, then re-run
     deploy/gitea/bootstrap.py --approver USER for each merge authority, and give the
     Section Leaders write access to c3t-lessons (and c3t-exercises only if they are
     also authoring runnable exercises - that repository runs the CI worker).
  3. Trust /etc/c3t/tls/server.crt on team laptops. It expires in a year.
  4. Have the Section Leaders open roster pull requests with real cadets and their public
     keys. Once the XO merges, c3t-roster.path syncs it within five minutes - you do not
     run roster sync by hand.
  5. Load the approved CI image digests into /etc/c3t/ci-images.lock, then follow
     deploy/ci/README.md to provision the sealed KVM CI worker.
  6. For the Samba lab, prepare a golden image per the "Persistent Samba lab" section.

  Then, on a practice day:  c3tctl doctor --network   at 1700.
NEXT
}

main() {
    parse_args "$@"
    preflight
    local phase failed=0
    for phase in $ALL_PHASES; do
        if ! wanted "$phase"; then
            head1 "$phase"
            step "skipped"
            continue
        fi
        if "phase_$phase"; then
            continue
        fi
        # Everything after bootstrap needs /opt/c3t and the venv it creates, so carrying on
        # would bury the real reason under three more failures. The likeliest reason by far
        # is the installer's own refusal to touch a host that still has containers or VMs
        # on it, which is a thing to go and fix, not to push past.
        if [ "$phase" = bootstrap ]; then
            say ""
            die "the installer stopped (above). Nothing after it can run, so neither did it.
     If it refused because containers or VMs are present, retire them first - the
     installer deletes nothing itself. Then re-run this script."
        fi
        failed=1
    done
    next_steps
    if [ "$DRY_RUN" -eq 1 ]; then
        say ""
        say "Dry run complete. Nothing was changed."
    elif [ "$failed" -ne 0 ]; then
        say ""
        warn "finished with failures reported above"
        return 1
    fi
    return 0
}

main "$@"
