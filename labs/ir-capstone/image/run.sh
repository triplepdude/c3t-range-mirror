#!/bin/bash
# Inside a throwaway container with no network of its own: boot portal01, let the night
# happen to it, take its memory while it runs, then power it off so its logs are whole.
#   run.sh [LEAD]     seconds of an ordinary night before the attack (default 660)
set -euo pipefail
lead=${1:-660}
ip link set lo up
ip addr add 203.0.113.77/32 dev lo
cd /work && rm -f console.log mon.sock portal01.elf portal01.pcap c2.log c2.out clients.out low.done root.done exfil.bin qemu.pid
python3 /work/c2.py > /work/c2.out 2>&1 &
qemu-system-x86_64 -enable-kvm -cpu host -m 512 -smp 2 -display none -serial file:/work/console.log \
    -monitor unix:/work/mon.sock,server,nowait -drive file=/work/victim.qcow2,if=virtio,format=qcow2 \
    -netdev user,id=n0,hostfwd=tcp:127.0.0.1:18080-:8080 -device virtio-net-pci,netdev=n0 \
    -object filter-dump,id=fd0,netdev=n0,file=/work/portal01.pcap \
    -rtc base=2027-02-09T03:27:30 -pidfile /work/qemu.pid -daemonize
monitor() { socat -t "${2:-5}" - UNIX-CONNECT:/work/mon.sock <<< "$1" | tr -d '\r' | grep -av '^(qemu)\|^QEMU' || true; }
for attempt in $(seq 1 150); do
    grep -q PORTAL01-BOOTED /work/console.log 2>/dev/null && break
    sleep 2
done
grep -q PORTAL01-BOOTED /work/console.log || { echo 'portal01 never finished booting'; tail -20 /work/console.log; monitor quit; exit 1; }
sleep 15
python3 /work/clients.py "$lead" > /work/clients.out 2>&1 &
for attempt in $(seq 1 $(( (lead + 240) / 2 ))); do
    [ -e /work/root.done ] && break
    sleep 2
done
[ -e /work/root.done ] || { echo 'the intruder never finished'; tail -40 /work/c2.log; monitor quit; exit 1; }
sleep 45
# Memory first, while everything the intruder started is still running...
printf 'stop\ndump-guest-memory /work/portal01.elf\ncont\n' | socat -t 600 - UNIX-CONNECT:/work/mon.sock > /dev/null
sleep 8
# ...then the power button, so the machine writes its logs out and stops.
running() { [ -e /work/qemu.pid ] && kill -0 "$(cat /work/qemu.pid 2>/dev/null)" 2>/dev/null; }
monitor system_powerdown
for attempt in $(seq 1 60); do
    running || break
    sleep 2
done
if running; then echo 'portal01 did not power off; pulling the plug'; monitor quit; sleep 3; fi
chmod a+r /work/portal01.elf /work/portal01.pcap /work/console.log /work/c2.log
ls -la /work/portal01.elf /work/portal01.pcap | awk '{print $5, $9}'
