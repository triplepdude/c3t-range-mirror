# The mistake task 12 is about: the two lines that came from web01 left on web01's clock,
# with a Z on the end as though they were UTC. It is the solver's own timeline with those
# two moved back the five hours a conversion would have added, so every line is still in
# order and every detail is still right. A checker that took this would be checking that
# the file has five lines.
timeline=$HOME/log-analysis/timeline.txt
left_local=$(while read -r when stage detail; do
    case "$stage" in
        shell|ssh) when=$(date -u -d "@$(( $(date -u -d "$when" +%s) - 18000 ))" +%Y-%m-%dT%H:%M:%SZ) ;;
    esac
    echo "$when $stage $detail"
done < "$timeline")
echo "$left_local" | sort > "$timeline"
