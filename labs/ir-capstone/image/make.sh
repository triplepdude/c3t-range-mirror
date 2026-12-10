#!/bin/bash
# Make the capstone's evidence: one staged, inert incident on a small Linux machine, and
# everything an incident response team would be handed afterwards.
#
#   labs/ir-capstone/image/make.sh /some/scratch/directory [LEAD]
#
# WHAT IT DOES. It takes the range's own VM golden (Ubuntu 22.04), installs a small web
# application with two deliberate mistakes in it (a lookup page that hands its input to a
# shell, and a backup script the application's account may both edit and run as root),
# and boots it under QEMU inside a container that has no network of its own. For LEAD
# seconds (default 660) invented customers, a help desk and a load balancer's health check
# use the application. Then one client scans it, finds the lookup page, and uses it:
# a shell as the application, root through the backup script, an account, a key, a
# service that calls home, and an upload of the customer file. Forty-five seconds after the
# last of that the machine's memory is written out; then the power button is pressed so
# the machine writes its logs and stops; then logs and a handful of files are copied off
# its disk. The packet capture is QEMU's own record of the machine's network card.
#
# Nothing in it is hostile and nothing leaves the container. The "intruder" is c2.py and
# clients.py in this directory, the address they use, 203.0.113.77, is a documentation
# address that exists only on the container's loopback, and the container is run with
# --network none and removed when this finishes.
#
# WHAT IT NEEDS. The range host: /srv/c3t/golden/ubuntu-2204.qcow2, qemu-img, libguestfs
# (virt-customize, virt-copy-out, virt-ls), Docker, an account in the kvm group with sudo,
# and the internet once, to build the small image that carries QEMU.
#
# WHAT COMES OUT IS NOT THE SAME BYTES TWICE. Process ids, ephemeral ports and the odd
# second differ on every run, and so do the hashes. After making a new set: copy
# DIR/out/files over labs/ir-capstone/files (keep README.txt, report-template.md and
# symbols/), take the answers from the new evidence (solve.sh shows where each is found),
# update lab.yml - the artifact's sha256 and bytes and any answer that moved - then
# `sudo c3tctl lab evidence ir-capstone DIR/out/portal01.mem` and prove the lab. The
# proof says which answers no longer match.
#
# THE SYMBOLS in files/symbols are for the golden's kernel, 5.15.0-190-generic, the same
# table labs/memory-forensics uses; that lab's image/make.sh says how one is made.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(realpath -m "${1:?a scratch directory}")
lead=${2:-660}
golden=/srv/c3t/golden/ubuntu-2204.qcow2
mkdir -p "$work/serve" "$work/out"
cp "$here/c2.py" "$here/clients.py" "$here/run.sh" "$work/"
cp "$here/serve/stage.sh" "$here/serve/metrics.py" "$work/serve/"
python3 "$here/vm/customers.py" "$work/customers.csv"
rm -f "$work/victim.qcow2"
qemu-img create -q -f qcow2 -F qcow2 -b "$golden" "$work/victim.qcow2"
sudo virt-customize -q -a "$work/victim.qcow2" \
  --hostname portal01 --timezone UTC \
  --run-command 'useradd -m -s /bin/bash -u 1001 ops; useradd -r -m -d /opt/portal -s /bin/bash -u 1003 portal' \
  --run-command 'ssh-keygen -A; systemctl enable ssh; mkdir -p /srv/portal /var/log/portal /opt/portal' \
  --run-command 'systemctl mask systemd-timesyncd.service snapd.service snapd.socket snapd.seeded.service motd-news.timer motd-news.service ua-timer.timer fwupd-refresh.timer 2>/dev/null || true' \
  --run-command 'printf "10.0.2.15 portal01.ridgeline.example portal01\n10.0.2.20 fs01.ridgeline.example fs01\n" >> /etc/hosts' \
  --upload "$here/vm/app.py:/opt/portal/app.py" \
  --upload "$work/customers.csv:/srv/portal/customers.csv" \
  --upload "$here/vm/portal.service:/etc/systemd/system/portal.service" \
  --upload "$here/vm/portal-backup:/usr/local/sbin/portal-backup" \
  --upload "$here/vm/booted.service:/etc/systemd/system/booted.service" \
  --run-command 'chown root:root /opt/portal/app.py /etc/systemd/system/portal.service /etc/systemd/system/booted.service; chmod 644 /opt/portal/app.py /etc/systemd/system/portal.service /etc/systemd/system/booted.service' \
  --run-command 'chown portal:portal /opt/portal /var/log/portal; chown -R root:portal /srv/portal; chmod 750 /srv/portal; chmod 640 /srv/portal/customers.csv' \
  --run-command 'chown root:portal /usr/local/sbin/portal-backup; chmod 775 /usr/local/sbin/portal-backup' \
  --run-command 'printf "portal ALL=(root) NOPASSWD: /usr/local/sbin/portal-backup\n" > /etc/sudoers.d/portal; chmod 440 /etc/sudoers.d/portal; visudo -cf /etc/sudoers.d/portal' \
  --run-command 'systemctl enable portal.service booted.service' 2>&1 | grep -v 'random seed' || true
sudo chown "$(id -u):$(id -g)" "$work/victim.qcow2"

sudo docker build -q -t c3t-capstone-stage:tmp - <<'DOCKERFILE'
FROM ubuntu:22.04
RUN apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
    qemu-system-x86 qemu-utils iproute2 python3 socat >/dev/null && rm -rf /var/lib/apt/lists/*
DOCKERFILE
sudo docker run --rm --name c3t-capstone-stage --network none --device /dev/kvm --cap-add NET_ADMIN \
    -v "$work:/work" -v /srv/c3t/golden:/srv/c3t/golden:ro c3t-capstone-stage:tmp /work/run.sh "$lead"
sudo docker rmi -f c3t-capstone-stage:tmp >/dev/null

# What the response team is handed, laid out as the lab's files/ is.
out="$work/out/files"
sudo rm -rf "$work/out"; mkdir -p "$out/logs" "$out/disk/tmp"
sudo virt-copy-out -a "$work/victim.qcow2" /var/log/auth.log /var/log/syslog /var/log/portal/access.log "$out/logs/"
for path in /etc/passwd /etc/group /etc/sudoers.d/portal /usr/local/sbin/portal-backup /root/.ssh/authorized_keys \
            /etc/systemd/system/portal-metrics.service /etc/systemd/system/portal.service \
            /usr/local/bin/portal-metrics /opt/portal/app.py /tmp/.r; do
    sudo mkdir -p "$out/disk$(dirname "$path")"
    sudo virt-copy-out -a "$work/victim.qcow2" "$path" "$out/disk$(dirname "$path")/"
done
sudo virt-ls -a "$work/victim.qcow2" -lR --uids --time-t /etc/sudoers.d /etc/systemd/system /usr/local/bin \
    /usr/local/sbin /opt/portal /srv/portal /root/.ssh /home /tmp /var/backups > "$work/listing.raw"
sudo chown -R "$(id -u):$(id -g)" "$work/out"
python3 "$here/listing.py" "$work/listing.raw" "$out/disk/etc/passwd" "$out/disk/etc/group" > "$out/disk/listing.txt"
sudo install -m 0644 -o "$(id -u)" -g "$(id -g)" "$work/portal01.pcap" "$out/portal01.pcap"
sudo install -m 0644 -o "$(id -u)" -g "$(id -g)" "$work/portal01.elf" "$work/out/portal01.mem"
find "$out" -type f -exec chmod 644 {} +
if cat "$out"/logs/* | grep -qaP '\x00'; then echo 'a log has NUL bytes in it: the machine did not shut down cleanly' >&2; exit 1; fi
( cd "$work/out" && sha256sum portal01.mem files/portal01.pcap && stat -c '%s bytes  %n' portal01.mem )
echo MADE
