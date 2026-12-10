#!/bin/bash
# Task 12: the DNS tunnel put back together, exactly.
#
# /work is the cadet's home, read only. Exit 0 accepts, 1 refuses with the line printed,
# anything else is a fault and the cadet is told to ask for a review by hand.
#
# What the file is held to is in exfil.lines beside this script, which build.py writes from
# the same bytes it puts in the capture: the size, the line count, the SHA-256 of the whole,
# and then the SHA-256 of each line. Nothing here runs tshark. A checker that had to parse
# the capture would fail on the night the capture could not be parsed.
set -u
fail() { echo "$1"; exit 1; }

want=$(dirname "$0")/exfil.lines
[ -r "$want" ] || { echo "The checker's own list is missing: $want"; exit 3; }
size=$(awk '$1 == "bytes" {print $2}' "$want")
lines=$(awk '$1 == "lines" {print $2}' "$want")
whole=$(awk '$1 == "whole" {print $2}' "$want")
piece=35                                    # bytes of data in one DNS question

file=/work/pcap-analysis/exfil.txt
[ -e "$file" ] || fail "There is no ~/pcap-analysis/exfil.txt. Make the directory, then write the decoded data into that file."
[ -f "$file" ] && [ ! -L "$file" ] || fail "~/pcap-analysis/exfil.txt has to be an ordinary file."
[ -r "$file" ] || fail "~/pcap-analysis/exfil.txt cannot be read. chmod 644 it and check again."
[ -s "$file" ] || fail "~/pcap-analysis/exfil.txt is empty. Did the pipeline print an error instead of data?"
got=$(wc -c < "$file")
[ "$got" -le 1048576 ] || fail "That file is $got bytes. What left is a few kilobytes: ninety DNS questions cannot carry more."

# Exactly right, or right once what an editor adds is taken off again: carriage returns,
# blank lines at the end, a last line with no newline.
digest() { sha256sum | cut -d' ' -f1; }
tidy() {
    tr -d '\r' < "$file" | awk '{ line[NR] = $0 }
        END { last = NR; while (last > 0 && line[last] ~ /^[ \t]*$/) last--; for (n = 1; n <= last; n++) print line[n] }'
}
if [ "$(digest < "$file")" = "$whole" ] || [ "$(tidy | digest)" = "$whole" ]; then
    echo "That is exactly what left: $lines lines, every piece once and in order."
    exit 0
fi

# It is not. Say which mistake it looks like, without saying what the data is.
if grep -q -a -E '^[A-Za-z2-7=]{40,}$' "$file" && ! grep -q -a '[^A-Za-z2-7=[:space:]]' "$file"; then
    fail "That is still encoded: it is all base32 letters. Put it in capitals (tr a-z A-Z), then base32 -d."
fi
if [ "$(head -c 9 "$file" | tr -d '\000')" != "# harvest" ]; then
    fail "That does not start the way the data does. Take the second label of each name, in the order of the first, join the pieces with nothing between them, and put them in capitals before base32 -d."
fi
extra=$((got - size))
if [ "$got" -ge $((size * 2 - piece)) ]; then
    fail "That is $got bytes and what left is $size: about twice over. An answer repeats the name it was asked, so keep the questions only: dns.flags.response == 0."
fi
if [ "$extra" -gt 0 ] && [ $((extra % piece)) -eq 0 ]; then
    fail "That is $got bytes and what left is $size: $((extra / piece)) piece(s) too many. Some questions were asked twice. Keep one of each piece number; sort -u on the names does it."
fi
if [ "$extra" -lt 0 ] && [ $((-extra % piece)) -eq 0 ]; then
    fail "That is $got bytes and what left is $size: $((-extra / piece)) piece(s) short. Every question under the tunnel's domain carries one piece."
fi
if [ "$extra" -eq 0 ]; then
    number=0
    while IFS= read -r text; do
        number=$((number + 1))
        [ "$(printf '%s' "$text" | digest)" = "$(sed -n "$((number + 3))p" "$want")" ] || break
    done < <(tidy)
    fail "The right size and the wrong bytes: it goes wrong at line $number. Two pieces arrive late in the capture. Put the pieces in the order of their numbers, the first label, before you join them."
fi
fail "That is $got bytes and what left is $size. Use every question under the tunnel's domain once, in the order of the piece number in its first label, and join the pieces with nothing between them."
