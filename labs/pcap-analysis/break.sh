# The mistake task 12 is about: decoding the tunnel's questions in the order they were
# captured. Five pieces were asked twice and two arrived late, so this file is five pieces
# too long and out of order, and a checker that only looked for readable text would take it.
A=$C3T_FILES/afternoon.pcap
domain=$(tshark -r "$A" -Y 'dns.flags.response == 0' -T fields -e dns.qry.name.len -e dns.qry.name \
    | sort -n | awk 'END {print $2}' | awk -F. '{print $(NF-1) "." $NF}')
mkdir -p "$HOME/pcap-analysis"
tshark -r "$A" -Y "dns.flags.response == 0 && dns.qry.name contains \"$domain\"" -T fields -e dns.qry.name \
    | cut -d. -f2 | tr -d '\n' | tr a-z A-Z | base32 -d > "$HOME/pcap-analysis/exfil.txt"
