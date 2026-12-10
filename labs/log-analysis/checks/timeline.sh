#!/bin/bash
# Task 12: the intrusion as a five-line timeline, every time in UTC, oldest first.
#
#     2027-01-05T14:03:59Z stage detail
#
# /work is the cadet's home, read only. Exit 0 accepts, 1 refuses with what was printed,
# anything else is a fault and the cadet is told to ask for a review by hand.
#
# It says which line is wrong and what kind of wrong, never what would have been right.
# It never prints anything back out of the file either: that file is the cadet's to write,
# and to point wherever they like.
set -u
fail() { echo "$1"; exit 1; }

file=/work/log-analysis/timeline.txt
example='2027-01-05T14:03:59Z'
[ -e "$file" ] || [ -L "$file" ] || fail "There is no ~/log-analysis/timeline.txt yet. mkdir -p ~/log-analysis, then write your five lines into that file."
{ [ -f "$file" ] && [ "$(readlink -f "$file")" = "$file" ]; } || fail "~/log-analysis/timeline.txt has to be an ordinary file of your own, not a link and not a directory."
[ "$(stat -c %s "$file")" -le 4096 ] || fail "~/log-analysis/timeline.txt is far too big for five lines. One line a stage: a time, the stage, the detail."

# What each stage is, for the messages, and what the logs say about it.
# The expected times and details are written by build.py and are not included in the public mirror.
declare -A at=(      [shell]=REMOVED [ssh]=REMOVED [lateral]=REMOVED [account]=REMOVED [rdp]=REMOVED )
declare -A detail=(  [shell]=REMOVED [ssh]=REMOVED [lateral]=REMOVED [account]=REMOVED [rdp]=REMOVED )
declare -A moment=(  [shell]='the first request that carried a command to the web shell'
                     [ssh]='the line where the sprayed password is accepted'
                     [lateral]="the first successful logon on the file server from the web server's address after the ssh logon, which is not the backup job's"
                     [account]='the event that records the new account being created'
                     [rdp]='the RDP logon (LogonType 10) that came from outside' )
declare -A wants=(   [shell]='the address that sent it' [ssh]='the account that was logged in to'
                     [lateral]='the account that logged on' [account]='the name of the new account'
                     [rdp]='the address it came from' )

lines=()
while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}
    [[ "$line" =~ ^[[:space:]]*(#.*)?$ ]] && continue
    lines+=("$line")
done < "$file" 2>/dev/null
[ "${#lines[@]}" -eq 5 ] || fail "A timeline here is five lines, one for each stage, and yours has ${#lines[@]}. Blank lines and lines that begin with # are not counted."

declare -A seen=()
number=0 before=0
for line in "${lines[@]}"; do
    number=$((number + 1))
    read -r when stage what rest <<< "$line"
    [[ "$when" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,9})?Z$ ]] \
        || fail "Line $number: it has to begin with a UTC time written like $example. A T between the date and the time, a Z on the end, then a space."
    epoch=$(date -u -d "$when" +%s 2>/dev/null) || fail "Line $number: that is the right shape for a time, but there is no such date or hour."
    stage=${stage,,}
    case "$stage" in
        shell|ssh|lateral|account|rdp) ;;
        *) fail "Line $number: the second word has to be one of the five stages: shell, ssh, lateral, account, rdp." ;;
    esac
    [ -z "${seen[$stage]:-}" ] || fail "Line $number: the stage $stage is already on line ${seen[$stage]}. Each of the five appears once."
    seen[$stage]=$number
    [ -n "$what" ] || fail "Line $number ($stage): there is no third word. It wants ${wants[$stage]}."
    [ "$epoch" -gt "$before" ] || fail "Line $number is not later than the line above it. A timeline runs oldest first, and sort does that for you once every time is on the same clock."
    before=$epoch
    off=$(( epoch - $(date -u -d "${at[$stage]}" +%s) ))
    if [ "${off#-}" -gt 1 ]; then
        case "$stage:$off" in
            shell:-18000|ssh:-18000)
                fail "Line $number ($stage): that is the time as the log prints it, and web01's clock is not UTC. The README says how far apart they are." ;;
            shell:-36000|ssh:-36000)
                fail "Line $number ($stage): the conversion went the wrong way. web01 is behind UTC, so UTC is later than the log says." ;;
        esac
        fail "Line $number ($stage): that is not when it happened. The stage wants ${moment[$stage]}, in UTC."
    fi
    what=${what,,}
    what=${what##*\\}
    [ "$what" = "${detail[$stage]}" ] || fail "Line $number ($stage): the time is right and the third word is not. It wants ${wants[$stage]}."
done
echo "Five stages, five moments, one clock. That is the intrusion in the order it happened, and it is the first thing anybody asks an analyst for."
