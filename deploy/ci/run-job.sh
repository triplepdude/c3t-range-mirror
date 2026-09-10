#!/usr/bin/env bash
# Host broker owns credentials; disposable guest receives only source and trusted harness.
set -euo pipefail
umask 077
[[ $EUID -eq 0 && $# -eq 3 ]] || { echo 'Usage: run-job.sh SOURCE_TAR SHA RESULT_JSON' >&2; exit 2; }
source_tar=$(realpath -- "$1")
sha=$2
result=$(realpath -m -- "$3")
[[ $sha =~ ^[0-9a-f]{40}$ && $source_tar == /srv/c3t/ci/jobs/* && $result == /srv/c3t/ci/jobs/* ]] || exit 2
[[ -f /srv/c3t/ci/base.qcow2 && -f /srv/c3t/ci/base-sealed ]] || { echo 'Provision and seal CI base first.' >&2; exit 1; }
exec 9>/run/c3t-ci-guest.lock
flock -n 9 || { echo 'CI guest busy' >&2; exit 1; }
overlay=/srv/c3t/ci/job.qcow2
[[ ! -e $overlay ]] || { echo 'Orphaned CI overlay: inspect previous run before deleting it.' >&2; exit 1; }
if virsh dominfo c3t-ci >/dev/null 2>&1; then
    echo 'An existing CI domain needs operator inspection; no resources were removed.' >&2
    exit 1
fi
guest_started=false
cleanup() {
    if [[ $guest_started == true ]]; then virsh destroy c3t-ci >/dev/null 2>&1 || true; fi
    # Exact script-owned file; never a wildcard or computed recursive removal.
    [[ -f $overlay && ! -L $overlay ]] && rm -- "$overlay"
}
trap cleanup EXIT
qemu-img create -f qcow2 -F qcow2 -b /srv/c3t/ci/base.qcow2 "$overlay"
setfacl -m u:libvirt-qemu:rw "$overlay"
python3 - <<'PY'
from pathlib import Path
import xml.etree.ElementTree as ET
tree = ET.parse('/srv/c3t/ci/domain.xml')
for nic in tree.findall('./devices/interface'):
    existing = nic.find('filterref')
    if existing is not None:
        nic.remove(existing)
    ET.SubElement(nic,'filterref',{'filter':'c3t-ci'})
for disk in tree.findall('./devices/disk'):
    source = disk.find('source')
    if source is not None and source.get('file') == '/srv/c3t/ci/base.qcow2':
        source.set('file','/srv/c3t/ci/job.qcow2')
        # domain.xml came from `virsh dumpxml` of the provisioning guest, whose disk was
        # the base image with no backing chain, so it carries an empty <backingStore/>.
        # Left in place that element is a positive assertion that this disk has no backing
        # file either, and libvirt starts qemu with "backing":null - the overlay opens as a
        # blank 40 GB disk, the guest boots nothing, and the job dies on "No route to host"
        # with an empty console. Drop it and let libvirt read the overlay's own chain.
        backing = disk.find('backingStore')
        if backing is not None:
            disk.remove(backing)
tree.write('/srv/c3t/ci/job.xml')
PY
virsh create /srv/c3t/ci/job.xml
guest_started=true
address=''
# Ask the guest, not the lease file. libvirt keeps every lease it has ever handed the
# worker's MAC and returns the first of them, so once a base has been re-sealed the retired
# guest's address shadows the live one and every job talks to nothing for four minutes. The
# agent answers for the machine that is actually running. It is polled for the whole window
# rather than falling back on the first pass, because the lease is always there instantly
# and would win every time. 127.* is skipped because the agent also reports loopback, and
# `|| true` is inside the substitution because a probe failing while the guest boots is
# expected and `set -o pipefail` would otherwise end the script one second in.
for _ in $(seq 1 60); do
    address=$(virsh domifaddr c3t-ci --source agent 2>/dev/null | awk '/ipv4/ && $4 !~ /^127\./ {split($4,a,"/"); print a[1]; exit}' || true)
    [[ -n $address ]] && break
    sleep 2
done
if [[ -z $address ]]; then
    echo 'CI guest agent reported no address; falling back to the DHCP lease.' >&2
    address=$(virsh domifaddr c3t-ci --source lease 2>/dev/null | awk '/ipv4/ {split($4,a,"/"); print a[1]; exit}' || true)
fi
[[ -n $address ]] || exit 1
# HostKeyAlias pins the worker's key under a name instead of under whatever address
# libvirt's DHCP happened to hand it. The lease is not stable - it moved from .31 to
# .32 across a re-seal and back again when the first lease expired - and a known_hosts
# file keyed by address then rejects the guest on its own host key with "No ED25519
# host key is known for 192.168.122.31", failing every job. The alternative, pinning
# the address with a DHCP reservation, would mean editing libvirt's default network,
# which deploy/ci/README.md says this must not do. Strict checking is unchanged.
ssh_args=(-i /etc/c3t/ci-key -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=yes
          -o HostKeyAlias=c3t-ci -o UserKnownHostsFile=/etc/c3t/ci-known-hosts)
for _ in $(seq 1 60); do
    if ssh "${ssh_args[@]}" "c3tci@$address" true; then break; fi
    sleep 2
done
ssh "${ssh_args[@]}" "c3tci@$address" 'mkdir -p /tmp/c3t-platform /tmp/c3t-source'
tar -C /opt/c3t --exclude=.venv --exclude='.venv-*' --exclude=.git --exclude=out -cf - deploy \
    | ssh "${ssh_args[@]}" "c3tci@$address" 'tar -xf - -C /tmp/c3t-platform'
scp "${ssh_args[@]}" "$source_tar" "c3tci@$address:/tmp/source.tar"
# Load already-approved workspace base image; exercise Dockerfiles cannot request host mounts.
docker save c3t-workspace:local | ssh "${ssh_args[@]}" "c3tci@$address" 'sudo docker load >/dev/null'
approved_images="$(dirname -- "$source_tar")/approved-images.txt"
[[ -f $approved_images && ! -L $approved_images ]] || { echo 'Missing broker-approved image list.' >&2; exit 1; }
while IFS= read -r approved_image; do
    [[ -z $approved_image ]] && continue
    [[ $approved_image =~ ^[a-zA-Z0-9][a-zA-Z0-9._/:@-]+@sha256:[a-f0-9]{64}$ ]] || exit 1
    docker save "$approved_image" | ssh "${ssh_args[@]}" "c3tci@$address" 'sudo docker load >/dev/null'
done <"$approved_images"
status=0
ssh "${ssh_args[@]}" "c3tci@$address" \
    "tar -xf /tmp/source.tar -C /tmp/c3t-source && sudo modprobe br_netfilter && sudo sysctl -w net.bridge.bridge-nf-call-iptables=1 && sudo python3 /tmp/c3t-platform/deploy/host/firewall.py && sudo virsh net-define /tmp/c3t-platform/deploy/host/range-network.xml && sudo virsh net-start c3t-range && sudo env C3T_CI_DISPOSABLE=1 python3 /tmp/c3t-platform/deploy/ci/test_exercises.py --repo /tmp/c3t-source --output /tmp/result.json --commit $sha" || status=$?
scp "${ssh_args[@]}" "c3tci@$address:/tmp/result.json" "$result.raw" || exit 1
if [[ $status -eq 0 ]] && python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("images") else 1)' "$result.raw"; then
    scp "${ssh_args[@]}" "c3tci@$address:/tmp/validated-images.tar" "$(dirname -- "$result")/images.tar" || status=1
fi
python3 - "$result.raw" "$result" "$sha" "$status" <<'PY'
import hashlib,json,sys
from pathlib import Path
raw=json.loads(Path(sys.argv[1]).read_text())
raw['sha']=sys.argv[3]
raw['passed']=int(sys.argv[4]) == 0 and raw.get('commit') == sys.argv[3] and raw.get('status') == 'success'
if raw.get('images'):
    archive=Path(sys.argv[2]).parent/'images.tar'
    digest=hashlib.sha256()
    if archive.is_file():
        with archive.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):
                digest.update(block)
        raw['passed'] = raw['passed'] and digest.hexdigest() == raw.get('image_archive_sha256')
    else:
        raw['passed'] = False
Path(sys.argv[2]).write_text(json.dumps(raw,indent=2))
if not raw['passed']:
    sys.exit(1)
PY
exit "$status"
