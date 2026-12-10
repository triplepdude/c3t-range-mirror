#!/bin/bash
# Inside a throwaway container: boot fs01, let the intruder in from outside, take its memory.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq >/dev/null && apt-get install -y -qq qemu-system-x86 qemu-utils iproute2 python3 socat openssh-client >/dev/null 2>&1
ip addr add 203.0.113.77/32 dev lo
mkdir -p /work/serve && cp /work/updater.py /work/serve/updater.py
python3 /work/c2.py > /work/c2.log 2>&1 &
rm -f /work/console.log /work/mon.sock /work/fs01.elf /work/intruder.ready
chmod 600 /work/intruder
# The night of the incident, as the machine's own clock has it.
qemu-system-x86_64 -enable-kvm -cpu host -m 512 -smp 2 -display none -serial file:/work/console.log \
    -monitor unix:/work/mon.sock,server,nowait -drive file=/work/victim.qcow2,if=virtio,format=qcow2 \
    -nic user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:2222-:22 -rtc base=2027-01-28T02:11:40 -daemonize
for attempt in $(seq 1 150); do
    grep -q FS01-BOOTED /work/console.log 2>/dev/null && break
    sleep 2
done
grep -q FS01-BOOTED /work/console.log || { echo 'fs01 never finished booting'; tail -20 /work/console.log; echo quit | socat - UNIX-CONNECT:/work/mon.sock; exit 1; }
sleep 20
python3 /work/intruder.py > /work/intruder.log 2>&1 &
for attempt in $(seq 1 60); do
    [ -e /work/intruder.ready ] && break
    sleep 2
done
[ -e /work/intruder.ready ] || { echo 'the intruder never finished typing'; tail -30 /work/intruder.log; echo quit | socat - UNIX-CONNECT:/work/mon.sock; exit 1; }
sleep 25
cat /work/c2.log
printf 'stop\ndump-guest-memory /work/fs01.elf\ninfo status\nquit\n' | socat -t 600 - UNIX-CONNECT:/work/mon.sock | grep -a "VM status" || true
ls -la /work/fs01.elf
chmod a+r /work/fs01.elf /work/console.log /work/intruder.log
