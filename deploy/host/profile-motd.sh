# Installed to /etc/profile.d/c3t-motd.sh by deploy/host/bootstrap.sh.
#
# The banner for the accounts that reach a shell on this host: the XO, the CIC and the
# coaches. Cadets never get here - sshd force-commands them into their workspace and
# c3t-login prints the same banner before the container starts - so this deliberately does
# nothing for anybody outside c3t-users, including the platform owner's own operator account.
#
# profile.d rather than update-motd.d, because pam_motd runs its scripts as root without
# telling them whose login it is, and this banner is entirely about who you are.
case $- in
  *i*) ;;
  *) return 0 ;;
esac
if id -nG "${USER:-$(id -un)}" 2>/dev/null | tr ' ' '\n' | grep -qx c3t-users; then
    /usr/bin/python3 /opt/c3t/deploy/host/motd.py "${USER:-$(id -un)}" 2>/dev/null || true
fi
