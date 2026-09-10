#!/usr/bin/env bash
# Prepare a reusable CI guest; run once after supplying a verified Ubuntu 22.04 cloud image.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && ( $# -eq 2 || $# -eq 3 ) ]] || { echo 'Usage: sudo provision.sh /absolute/jammy-cloudimg.qcow2 SHA256 [APPROVED_GOLDEN_DIRECTORY]' >&2; exit 2; }
image=$(realpath -- "$1")
[[ $2 =~ ^[0-9a-f]{64}$ ]] || { echo 'Expected SHA-256 digest' >&2; exit 2; }
printf '%s  %s\n' "$2" "$image" | sha256sum -c -
[[ $(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo) -ge 8192 ]] || { echo 'CI requires at least 8 GiB currently available memory.' >&2; exit 1; }
[[ $(df --output=avail -B1 /srv/c3t | tail -1) -ge 64424509440 ]] || { echo 'CI requires at least 60 GiB currently free disk.' >&2; exit 1; }
[[ $(nproc) -ge 4 ]] || { echo 'CI requires at least four host CPUs.' >&2; exit 1; }
virsh net-info default >/dev/null
virsh net-dumpxml default | python3 -c 'import sys,xml.etree.ElementTree as E; n=E.parse(sys.stdin).getroot(); assert n.find("ip").get("address")=="192.168.122.1", "CI filter requires the documented default network gateway"'
virsh net-start default 2>/dev/null || virsh net-info default | grep -q 'Active:.*yes'
install -d -m 0700 /srv/c3t/ci /srv/c3t/ci/jobs
setfacl -m u:libvirt-qemu:rx /srv/c3t/ci
[[ ! -e /srv/c3t/ci/base.qcow2 ]] || { echo 'CI base already exists; leave existing CI state intact.' >&2; exit 1; }
if [[ ! -e /etc/c3t/ci-key ]]; then ssh-keygen -q -t ed25519 -N '' -f /etc/c3t/ci-key; fi
# A new base is a new guest with a new host key, on the same address as the last one.
# The pinned entry from a previous provision fails StrictHostKeyChecking, and because
# the readiness test below is the loop's own condition, the run does not report the
# rejection - it just spins for the full fifteen minutes and then blames cloud-init.
# The client key in /etc/c3t/ci-key is kept; only the server's identity is re-learned.
rm -f /etc/c3t/ci-known-hosts
qemu-img info --output=json "$image" | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["format"]=="qcow2" and not d.get("backing-filename"), "Use a standalone qcow2"'
qemu-img convert -O qcow2 "$image" /srv/c3t/ci/base.qcow2
qemu-img resize /srv/c3t/ci/base.qcow2 40G
public_key=$(cat /etc/c3t/ci-key.pub)
cat >/srv/c3t/ci/user-data <<EOF
#cloud-config
hostname: c3t-ci
users:
  - name: c3tci
    shell: /bin/bash
    sudo: ALL=(ALL) NOPASSWD:ALL
    ssh_authorized_keys:
      - $public_key
ssh_pwauth: false
disable_root: true
package_update: true
packages: [docker.io, python3-venv, python3-yaml, qemu-guest-agent, curl, git, iptables, libvirt-daemon-system, libvirt-clients, qemu-system-x86, qemu-utils, cloud-image-utils]
runcmd:
  - [systemctl, enable, --now, docker, qemu-guest-agent]
  - [touch, /var/lib/c3t-ci-ready]
EOF
printf 'instance-id: c3t-ci\nlocal-hostname: c3t-ci\n' >/srv/c3t/ci/meta-data
cloud-localds /srv/c3t/ci/seed.iso /srv/c3t/ci/user-data /srv/c3t/ci/meta-data
setfacl -m u:libvirt-qemu:rw /srv/c3t/ci/base.qcow2
setfacl -m u:libvirt-qemu:r /srv/c3t/ci/seed.iso
# Defaults are deploy/ci/README.md's 2 vCPU / 4 GiB, which sizes the worker for one
# small container target. A VM exercise runs a nested guest inside this one and the
# AD lab runs three, so those milestones need a deliberate increase - made here
# rather than by editing this line, so the default stays the documented one.
memory_mib=${C3T_CI_MEMORY_MIB:-4096}
vcpus=${C3T_CI_VCPUS:-2}
[[ $memory_mib =~ ^[0-9]+$ && $vcpus =~ ^[0-9]+$ ]] || { echo 'C3T_CI_MEMORY_MIB and C3T_CI_VCPUS must be integers.' >&2; exit 2; }
virt-install --name c3t-ci --memory "$memory_mib" --vcpus "$vcpus" --cpu host-passthrough --import --noautoconsole \
    --os-variant ubuntu22.04 --disk path=/srv/c3t/ci/base.qcow2,format=qcow2,bus=virtio \
    --disk path=/srv/c3t/ci/seed.iso,device=cdrom --network network=default,model=virtio,mac=52:54:00:c3:70:01 \
    --graphics none --channel unix,target_type=virtio,name=org.qemu.guest_agent.0
echo 'Waiting for cloud-init (up to 15 minutes).'
address=''
for _ in $(seq 1 180); do
    address=$(virsh domifaddr c3t-ci --source lease | awk '/ipv4/ {split($4,a,"/"); print a[1]; exit}')
    if [[ -n $address ]] && ssh -i /etc/c3t/ci-key -o BatchMode=yes -o ConnectTimeout=3 \
        -o StrictHostKeyChecking=accept-new -o HostKeyAlias=c3t-ci -o UserKnownHostsFile=/etc/c3t/ci-known-hosts \
        "c3tci@$address" 'test -f /var/lib/c3t-ci-ready'; then break; fi
    sleep 5
done
[[ -n $address ]] || { echo 'CI VM did not acquire an address; inspect cloud-init console.' >&2; exit 1; }
ssh -i /etc/c3t/ci-key -o BatchMode=yes -o StrictHostKeyChecking=yes -o HostKeyAlias=c3t-ci \
    -o UserKnownHostsFile=/etc/c3t/ci-known-hosts "c3tci@$address" 'test -f /var/lib/c3t-ci-ready'
if [[ -n ${3:-} ]]; then
    golden_directory=$(realpath -- "$3")
    [[ -d $golden_directory && $golden_directory == /srv/c3t/golden ]] || { echo 'Approved goldens must be in /srv/c3t/golden.' >&2; exit 1; }
    ssh -i /etc/c3t/ci-key -o BatchMode=yes -o StrictHostKeyChecking=yes -o HostKeyAlias=c3t-ci -o UserKnownHostsFile=/etc/c3t/ci-known-hosts \
        "c3tci@$address" 'sudo mkdir -p /srv/c3t/golden'
    tar -C "$golden_directory" -cf - . | ssh -i /etc/c3t/ci-key -o BatchMode=yes -o StrictHostKeyChecking=yes \
        -o HostKeyAlias=c3t-ci -o UserKnownHostsFile=/etc/c3t/ci-known-hosts "c3tci@$address" 'sudo tar -xf - -C /srv/c3t/golden; sudo chmod 755 /srv/c3t/golden; sudo chmod a+r /srv/c3t/golden/*'
fi
virsh dumpxml c3t-ci >/srv/c3t/ci/domain.xml
virsh shutdown c3t-ci
for _ in $(seq 1 60); do
    [[ $(virsh domstate c3t-ci) == 'shut off' ]] && break
    sleep 2
done
[[ $(virsh domstate c3t-ci) == 'shut off' ]] || { echo 'Guest must shut down before sealing its image.' >&2; exit 1; }
virsh undefine c3t-ci
# Undefine first, so the shipped XML is authoritative on a re-provision. Without it a
# second run dies on "filter 'c3t-ci' already exists with uuid", which is exactly
# the path README.md sends you down to seal a new base containing VM goldens - and
# it would also mean a corrected filter never reaching an already-provisioned host.
virsh nwfilter-undefine c3t-ci >/dev/null 2>&1 || true
virsh nwfilter-define /opt/c3t/deploy/ci/worker-filter.xml
touch /srv/c3t/ci/base-sealed
printf '%s\n' "$address" >/srv/c3t/ci/address
echo 'CI base sealed. Controller will create a fresh overlay for every commit.'
