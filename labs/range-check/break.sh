# The mistake task 10 is about: a scan of the default thousand ports, which misses two of
# the three. A checker that accepted this would be checking that a file exists.
nmap -Pn -T4 "$C3T_TARGET" > "$HOME/range-check/scan.txt"
