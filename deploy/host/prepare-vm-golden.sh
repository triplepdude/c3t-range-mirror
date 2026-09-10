#!/usr/bin/env bash
# Prepare a plain VM target golden. Package work happens in a libguestfs appliance, so the
# image never boots on the range before it is sealed.
#
# The runner attaches no cloud-init seed to a VM target: the domain it defines is a disk, a
# NIC on the isolated c3t-range network, a serial console and a guest-agent channel. A
# golden must therefore bring up DHCP and answer guest-ping on its own, within 90 seconds,
# with nothing handed to it. That is what this script guarantees, and it is the whole
# difference between a cloud image and a golden.
#
# This is the base for VM exercises. It has no user, no password and no authorized key by
# design - an exercise author copies it and adds whatever the lesson needs. For the Samba
# lab use deploy/ad/prepare-image.sh instead.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 3 ]] || { echo 'Usage: sudo prepare-vm-golden.sh SOURCE_QCOW2 SHA256 OUTPUT_QCOW2' >&2; exit 2; }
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
  --install qemu-guest-agent \
  --run-command 'systemctl enable qemu-guest-agent' \
  --run-command 'systemctl mask unattended-upgrades apt-daily.service apt-daily-upgrade.service apt-daily.timer apt-daily-upgrade.timer' \
  --run-command 'systemctl disable unattended-upgrades || true' \
  `# cloud-init has no datasource on the range and would spend the readiness window` \
  `# searching for one. Networking is written out here instead, so it does not depend on` \
  `# a fallback that only exists while cloud-init is enabled.` \
  --run-command 'touch /etc/cloud/cloud-init.disabled' \
  --write '/etc/netplan/99-c3t-dhcp.yaml:network:
  version: 2
  ethernets:
    c3t-range-nic:
      match:
        name: "en*"
      dhcp4: true
      dhcp6: false
' \
  --run-command 'chmod 0600 /etc/netplan/99-c3t-dhcp.yaml; rm -f /etc/netplan/50-cloud-init.yaml; netplan generate' \
  --run-command 'systemctl enable systemd-networkd' \
  --run-command 'truncate -s 0 /etc/machine-id; rm -f /var/lib/dbus/machine-id; rm -f /usr/sbin/policy-rc.d' \
  --run-command 'touch /var/lib/c3t-vm-golden'
chmod 0444 "$output"
chgrp "$(id -gn libvirt-qemu)" "$(dirname -- "$output")"
chmod 0710 "$(dirname -- "$output")"
sha256sum "$output" >"$output.sha256"
echo "Prepared VM golden. Its verified digest is in $output.sha256; name that digest as"
echo "target.golden_sha256 in the exercise, and the file's basename as target.golden."
