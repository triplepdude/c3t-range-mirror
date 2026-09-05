#!/usr/bin/env bash
# Package installation occurs in a libguestfs appliance, before the isolated lab boots.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 3 ]] || { echo 'Usage: sudo prepare-image.sh SOURCE_QCOW2 SHA256 OUTPUT_QCOW2' >&2; exit 2; }
source_image=$(realpath -- "$1")
digest=$2
output=$(realpath -m -- "$3")
[[ $digest =~ ^[0-9a-f]{64}$ && $output == /srv/c3t/golden/*.qcow2 && ! -e $output ]] || { echo 'Output must be a new qcow2 under /srv/c3t/golden and SHA256 must be explicit.' >&2; exit 2; }
command -v virt-customize >/dev/null || { echo 'Install libguestfs-tools on the host first.' >&2; exit 1; }
printf '%s  %s\n' "$digest" "$source_image" | sha256sum -c -
qemu-img info --output=json "$source_image" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["format"]=="qcow2" and not d.get("backing-filename"), "Source must be standalone qcow2"'
qemu-img convert -O qcow2 "$source_image" "$output"
qemu-img resize "$output" 16G
virt-customize -a "$output" \
  --run-command 'test "$(. /etc/os-release; printf %s "$ID:$VERSION_ID")" = ubuntu:22.04' \
  --run-command 'printf "#!/bin/sh\nexit 101\n" >/usr/sbin/policy-rc.d; chmod 755 /usr/sbin/policy-rc.d' \
  --install samba,samba-dsdb-modules,samba-vfs-modules,samba-common-bin,winbind,krb5-user,realmd,sssd-ad,sssd-tools,adcli,libnss-sss,libpam-sss,packagekit,qemu-guest-agent,cloud-init,python3 \
  --run-command 'systemctl disable smbd nmbd winbind samba-ad-dc sssd unattended-upgrades apt-daily.timer apt-daily-upgrade.timer || true' \
  --run-command 'systemctl mask unattended-upgrades apt-daily.service apt-daily-upgrade.service apt-daily.timer apt-daily-upgrade.timer' \
  --run-command 'systemctl enable qemu-guest-agent; rm -f /usr/sbin/policy-rc.d' \
  --run-command 'cloud-init clean --logs; truncate -s 0 /etc/machine-id; rm -f /var/lib/dbus/machine-id; touch /var/lib/c3t-ad-golden'
chmod 0444 "$output"
chgrp "$(id -gn libvirt-qemu)" "$(dirname -- "$output")"
chmod 0710 "$(dirname -- "$output")"
sha256sum "$output" >"$output.sha256"
echo "Prepared immutable AD golden image. Its verified digest is in $output.sha256."
