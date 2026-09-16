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
