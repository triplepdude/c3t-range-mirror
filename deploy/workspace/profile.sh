# Installed to /etc/profile.d/c3t-environment.sh in the workspace image.
#
# The login shell a cadet lands in, from `docker exec -lc` in login.py. Sets only what a
# person would otherwise have to set themselves, and never overrides a choice they made.
#
# ~/.config/c3t/profile is the cadet's own file. It is a home directory bind mount, so it
# outlives `c3t reset` and the nightly container recycle, exactly like their work does.
: "${EDITOR:=vim}"
: "${VISUAL:=$EDITOR}"
if [ -r "$HOME/.config/c3t/profile" ]; then
    # One key, read without eval: this file is edited by hand and the shell must not run it.
    __c3t_editor=$(sed -n 's/^[[:space:]]*editor[[:space:]]*=[[:space:]]*//p' \
                   "$HOME/.config/c3t/profile" | sed 's/[[:space:]]*#.*$//' | tail -n 1)
    if [ -n "$__c3t_editor" ]; then
        EDITOR=$__c3t_editor
        VISUAL=$__c3t_editor
    fi
    unset __c3t_editor
fi
export EDITOR VISUAL

# Shell history, written as it happens rather than on a clean exit.
#
# Bash appends ~/.bash_history when a login shell exits normally. A cadet who closes the
# terminal, drops the VPN or has their container recycled under them loses the lot - and from
# 21 SEP a Practice Exercise checker reads that file as evidence that a command was actually
# run. Losing it would fail work that was done, which is the worst way for a checker to be
# wrong, so each command is appended the moment it is entered.
#
# histappend as well as -a, because two terminals are normal on a practice night and the
# default is for the second one to close and truncate what the first wrote. A cadet who set
# either of these themselves keeps their own value.
shopt -s histappend 2>/dev/null || true
: "${HISTSIZE:=5000}"
: "${HISTFILESIZE:=20000}"
export HISTSIZE HISTFILESIZE
case "${PROMPT_COMMAND:-}" in
    *history\ -a*) ;;
    '') PROMPT_COMMAND='history -a' ;;
    *)  PROMPT_COMMAND="history -a; ${PROMPT_COMMAND}" ;;
esac
export PROMPT_COMMAND

# The login card.
#
# What a cadet saw here before was the stock Kali copyright notice: four lines of warranty
# disclaimer, and nothing about C3T, tonight, or the one command that does anything. On
# 16 SEP fifteen cadets logged in behind that banner, seven typed nothing at all, and only
# two ever ran `c3t`. The shell was a dead end and nobody had told them otherwise.
#
# Guarded three ways, because this runs on the login path and must never be the reason a
# login is slow or broken: only an interactive terminal (so the runner's own `docker exec`
# and every checker container skip it), only when c3t is installed, and under a timeout.
# `c3t welcome` handles its own failures and exits 0 even when the API is down, so the
# fallback below is for the case where it could not run at all.
if [ -t 1 ] && [ -z "${C3T_NO_WELCOME:-}" ] && command -v c3t >/dev/null 2>&1; then
    timeout 8 c3t welcome 2>/dev/null || printf '\n  C3T  BFE-Server\n\n  Type  %s  and press Return to see tonight.\n\n' 'c3t'
fi

# A near-miss of `c3t` should reach `c3t`, not a dead end.
#
# On 14 OCT six people logged in and one of them typed, in order: ls, ls, ls, exit, exit,
# exit, ls, ls, c, cs, cd, ls, ls, exit, exit. The `c` and the `cs` are somebody reaching for
# a command they half-remember; bash answered "command not found" twice and they left. The
# login card had already scrolled off behind the ls output.
#
# Only near-misses get the pointer. A cadet who typos `lss` does not need to be told about
# c3t every time, and a hint that fires on everything is a hint people stop reading.
command_not_found_handle() {
    case "$1" in
        c|c3|ct|cs|ct3|c3t?*|3ct|ce3t|c3y|v3t)
            printf '%s: not a command. You probably want:\n\n' "$1" >&2
            printf '  c3t          tonight, and everything you can do\n' >&2
            printf '  c3t tasks    what you have to hand in\n' >&2
            printf '  c3t howto    the handbook\n\n' >&2
            return 127
            ;;
    esac
    printf '%s: command not found\n' "$1" >&2
    return 127
}
