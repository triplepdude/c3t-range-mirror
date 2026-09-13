# Installed to /etc/profile.d/c3t-environment.sh by deploy/host/bootstrap.sh.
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
