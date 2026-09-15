# section-service-box: the box a section plan gets when it says `target: service-box`.
#
# Built from the operator-approved base in /etc/c3t/ci-images.lock, with no network at any
# point - everything below is already in the base image. Same rule as the other two targets:
# a box that needs the internet to build is a box that cannot be rebuilt on a night when the
# internet is down.
#
# There is no HTTP on this box and no banner that a scanner can turn into a service name.
# What a cadet finds, and why each of them is here:
#   a line protocol on tcp/67                    a port number is a convention, not a promise
#   a directory service on tcp/79                account enumeration by difference in replies
#   a log intake on tcp/5140 that never replies  proving a silent service worked, by side effect
#   a status datagram on udp/69                  the part of the box no TCP tool can see
#   a duty roster in /etc/drill                  names to feed the directory service
#   a log spool in /var/log/drill                what the control service reads by name
#
# The spool below is what the one weakness on this box reads from: LOG on tcp/67 joins its
# argument onto /var/log/drill and never checks where the name leads. That is the only route
# from the cadet's network to a file here, so it is also the only reason a flag planted
# anywhere on this box can be retrieved at all.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    useradd --create-home --shell /bin/bash --comment 'J. Hicks,watch NCO' jhicks; \
    useradd --create-home --shell /bin/bash --comment 'M. Ross,supply' m.ross; \
    useradd --system --create-home --shell /usr/sbin/nologin \
        --comment 'backup service,nightly' svc_backup; \
    mkdir -p /opt/drill/flags /etc/drill /var/log/drill; \
    printf '%s\n' \
        '# Section duty roster, S-6. Kept by the watch officer. A name here is a person who' \
        '# was on the roster at some point; it is not a promise that the account still exists.' \
        '# name        billet               account' \
        'Hicks, J.     watch NCO            jhicks' \
        'Ross, M.      supply               m.ross' \
        'Okafor, D.    comms                d.okafor' \
        'Reyes, T.     comms, detached      t.reyes' \
        'Vance, K.     S-6, departed JUL    k.vance' \
        '(service)     nightly backup       svc_backup' \
        > /etc/drill/roster.txt; \
    : > /var/log/drill/intake.log; \
    for i in $(seq 1 30); do \
        echo "Sep 21 17:0$((i % 6)):11 drill-svc-01 sshd[${i}0]: Failed password for invalid user d.okafor from 172.24.4.7 port 5$i ssh2" >> /var/log/drill/auth.log; \
        echo "Sep 21 17:0$((i % 6)):12 drill-svc-01 sshd[${i}1]: Accepted password for jhicks from 172.24.4.9 port 6$i ssh2" >> /var/log/drill/auth.log; \
        echo "Sep 21 17:0$((i % 6)):13 drill-svc-01 relay[${i}2]: forwarded 1 record for section black" >> /var/log/drill/relay.log; \
    done; \
    chmod 0644 /etc/drill/roster.txt /var/log/drill/auth.log /var/log/drill/relay.log \
        /var/log/drill/intake.log

COPY deploy/targets/service-box/serve.py /opt/drill/serve.py
EXPOSE 67/tcp 69/udp 79/tcp 5140/tcp
CMD ["python3", "/opt/drill/serve.py"]
