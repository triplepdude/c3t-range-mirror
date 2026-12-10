#!/bin/bash
# Make fs01.mem: the memory of a small Linux machine with a staged, inert incident in it.
#
#   labs/memory-forensics/image/make.sh /some/scratch/directory
#
# WHAT IT DOES. It takes the range's own VM golden (Ubuntu 22.04), adds two accounts, a
# backup job and a listener with a misleading name, and boots it under QEMU inside a
# throwaway container. From outside the machine it logs in over ssh as one of the accounts
# and types what an intruder would: fetch a script, run it. The script starts one process
# that says hello to an address every few seconds and holds a page of memory, then deletes
# its own files. Then the machine is paused and its memory written out.
#
# Nothing in it is hostile and nothing leaves the container: the "command and control"
# address 203.0.113.77 is a documentation address that exists only on the container's own
# loopback, and the container is removed when this finishes.
#
# WHAT IT NEEDS. Run on the range host as an account in the kvm group, with sudo for
# libguestfs and Docker: /srv/c3t/golden/ubuntu-2204.qcow2, qemu-img, virt-customize, and
# the internet once, for the container to install QEMU.
#
# WHAT COMES OUT IS NOT THE SAME FILE TWICE. Process ids, addresses and ports differ on
# every run, and so does the file's SHA-256. After making a new one: take the answers from
# it again (solve.sh shows how), update lab.yml - the artifact's sha256 and bytes, and every
# answer that changed - then `sudo c3tctl lab evidence memory-forensics <dir>/fs01.mem` and
# prove the lab. The proof says which answers no longer match.
#
# THE SYMBOLS. Volatility needs a symbol table for the exact kernel in the image. The one in
# files/symbols/ is for 5.15.0-190-generic. If the golden's kernel has moved on, make another:
# download linux-image-unsigned-<version>-dbgsym from ddebs.ubuntu.com, take
# usr/lib/debug/boot/vmlinux-<version> out of it, and run
#   dwarf2json linux --elf vmlinux-<version> | xz > files/symbols/linux/<name>.json.xz
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(realpath -m "${1:?a scratch directory}")
golden=/srv/c3t/golden/ubuntu-2204.qcow2
mkdir -p "$work"
cp "$here/c2.py" "$here/intruder.py" "$here/run.sh" "$here/incident/updater.py" "$work/"
rm -f "$work/intruder" "$work/intruder.pub" "$work/victim.qcow2"
ssh-keygen -q -t ed25519 -N '' -C 'm.ortiz@laptop' -f "$work/intruder"
qemu-img create -q -f qcow2 -F qcow2 -b "$golden" "$work/victim.qcow2"
sudo virt-customize -q -a "$work/victim.qcow2" \
  --hostname fs01 --timezone UTC \
  --run-command 'useradd -m -s /bin/bash -u 1001 m.ortiz; useradd -m -s /bin/bash -u 1002 svc_backup' \
  --run-command 'ssh-keygen -A; systemctl enable ssh; mkdir -p /home/m.ortiz/.ssh /var/backups/.staging' \
  --run-command 'systemctl mask systemd-timesyncd.service snapd.service snapd.socket snapd.seeded.service motd-news.timer motd-news.service ua-timer.timer fwupd-refresh.timer 2>/dev/null || true' \
  --upload "$work/intruder.pub:/home/m.ortiz/.ssh/authorized_keys" \
  --run-command 'chown -R m.ortiz:m.ortiz /home/m.ortiz/.ssh; chmod 700 /home/m.ortiz/.ssh; chmod 600 /home/m.ortiz/.ssh/authorized_keys' \
  --run-command 'head -c 8192 /dev/urandom > /var/backups/.staging/payroll-2027Q1.tar.gz; chown -R svc_backup:svc_backup /var/backups/.staging' \
  --upload "$here/incident/backup-sync:/usr/local/bin/backup-sync" \
  --upload "$here/incident/systemd-resolvd:/usr/local/sbin/systemd-resolvd" \
  --upload "$here/incident/backup-sync.service:/etc/systemd/system/backup-sync.service" \
  --upload "$here/incident/systemd-resolvd.service:/etc/systemd/system/systemd-resolvd.service" \
  --upload "$here/incident/booted.service:/etc/systemd/system/booted.service" \
  --run-command 'chmod 755 /usr/local/bin/backup-sync /usr/local/sbin/systemd-resolvd; systemctl enable backup-sync.service systemd-resolvd.service booted.service'
sudo chown "$(id -u):$(id -g)" "$work/victim.qcow2"
sudo docker run --rm --name c3t-memlab --device /dev/kvm --cap-add NET_ADMIN \
    -v "$work:/work" -v /srv/c3t/golden:/srv/c3t/golden:ro ubuntu:22.04 /work/run.sh
sudo install -m 0644 "$work/fs01.elf" "$work/fs01.mem"
sha256sum "$work/fs01.mem"
stat -c '%s bytes' "$work/fs01.mem"
