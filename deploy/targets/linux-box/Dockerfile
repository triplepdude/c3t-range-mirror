# section-linux-box: the box a section plan gets when it says `target: linux-box`.
#
# Built from the operator-approved base in /etc/c3t/ci-images.lock, with no network at any
# point - everything below is already in the base image. That matters because this is built
# on the range host itself, and a target that needs to reach the internet to build is a
# target that cannot be rebuilt on a night when the internet is down.
#
# What a cadet finds, and why each of them is here:
#   four listening ports with version banners    service enumeration, `ss`, `nc`, `curl -I`
#   a backup agent behind the 9001 banner        the file read every flag place rests on
#   three ordinary user accounts with homes      /etc/passwd reading and `awk`
#   a SUID find(1)                               the classic GTFOBins privilege escalation
#   a world-writable directory without sticky    permissions and `stat`
#   a repetitive log                             grep / awk / sort / uniq -c pipelines
#
# The agent is what makes a flag on this box gettable at all. A cadet never has a shell
# here, so a flag place is only real if a file in it can be pulled over the wire, and the
# SUID find and the world-writable share do nothing for somebody who is only on the network.
# See serve.py for the route and for the bug that opens it.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    for name in jhicks m.ross svc_backup; do \
        useradd --create-home --shell /bin/bash "$name"; \
    done; \
    useradd --system --shell /usr/sbin/nologin --no-create-home drillsvc; \
    mkdir -p /opt/drill/flags /srv/shared /var/log; \
    chmod 0777 /srv/shared; \
    chmod 1777 /tmp; \
    cp /usr/bin/find /usr/local/bin/find; \
    chmod 4755 /usr/local/bin/find; \
    : > /var/log/drill.log; \
    for i in $(seq 1 40); do \
        echo "Sep 21 17:0$((i % 6)):11 drill-host sshd[${i}0]: Failed password for invalid user admin from 172.24.4.7 port 5$i ssh2" >> /var/log/drill.log; \
        echo "Sep 21 17:0$((i % 6)):12 drill-host sshd[${i}1]: Failed password for jhicks from 172.24.4.7 port 6$i ssh2" >> /var/log/drill.log; \
        echo "Sep 21 17:0$((i % 6)):13 drill-host cron[${i}2]: (svc_backup) CMD (/usr/local/bin/backup.sh)" >> /var/log/drill.log; \
    done; \
    chmod 0644 /var/log/drill.log; \
    printf '#!/bin/sh\n# nightly, do not edit\n/usr/local/bin/find /srv/shared -mtime +7 -delete\n' \
        > /usr/local/bin/backup.sh; \
    chmod 0755 /usr/local/bin/backup.sh; \
    printf 'handover 21SEP: relay decommissioned, its agent left running on 9001\n' \
        > /srv/shared/handover.txt; \
    printf 'nothing permanent in here, the nightly job deletes anything over a week old\n' \
        > /srv/shared/shift-notes.txt

COPY deploy/targets/linux-box/serve.py /opt/drill/serve.py
EXPOSE 22 80 8080 9001
CMD ["python3", "/opt/drill/serve.py"]
