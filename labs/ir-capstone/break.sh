# The mistake task 9 is about: the report the solver wrote, with the intruder's address
# replaced by the load balancer's. It is what the capture shows as the source of every web
# request, and it is the address a cadet who never opened access.log will blame. Everything
# else on the page is still right, so a checker that took this would be checking that the
# page has five headings.
cd "$C3T_FILES"
intruder=$(awk '$9 == 404 {print $1}' logs/access.log | sort | uniq -c | sort -rn | awk 'NR == 1 {print $2}')
sed -i "s/$intruder/10.0.2.2/g" "$HOME/ir-capstone/report.md"
