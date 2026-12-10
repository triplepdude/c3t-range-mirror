#!/bin/bash
# Task 10: a saved scan of every TCP port on the cadet's own box.
# /work is the cadet's home, read only. Exit 0 accepts, 1 rejects, anything else is an
# infrastructure fault and the cadet is told to ask for a review by hand.
set -u
fail() { echo "$1"; exit 1; }

scan=/work/range-check/scan.txt
[ -f "$scan" ] || fail "There is no ~/range-check/scan.txt. Make the directory, then write nmap's output into that file."
[ -s "$scan" ] || fail "~/range-check/scan.txt is empty. Did the scan finish before you looked?"
grep -q 'Nmap scan report' "$scan" || fail "That file is not nmap's output: it has no 'Nmap scan report' line."
missing=''
for port in 80 4747 9009; do
    grep -Eq "^${port}/tcp[[:space:]]+open" "$scan" || missing="$missing $port"
done
[ -z "$missing" ] || fail "The scan does not show every open port. A scan of the default thousand ports misses two of them; -p- scans all 65535."
echo "scan.txt shows all three open ports. That is every port, not the default thousand."
