# section-crypto-box: the box a section plan gets when it says `target: crypto-box`.
#
# Same rules as linux-box and web-box: built on the operator-approved base from
# /etc/c3t/ci-images.lock with no network at any point, so there is nothing to fetch and
# nothing that can fail to build on a night when the range has no internet.
#
# What a cadet finds, and why each of them is here:
#   an HTTP note on 80                    the pointer that names the service on 7731
#   a token service on 7731               eight layered-encoding stages, 2.0 s each, in a row
#   a vault with a README and keys/       what the reader is for, and a name to read first
#   a keymaster config in /etc            somewhere to aim a path once the reader is open
#   an issue log in /var/lib/keymaster    repetitive enough for grep, and a second flag place
#
# The vault reader is the only route from the cadet's network to a file on this box, and its
# path check refuses .. and nothing else - see Keymaster.item in keymaster.py. Every flag
# place the catalogue advertises for crypto-box is retrieved through that one reader.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    mkdir -p /opt/drill/flags /opt/drill/vault/keys /var/lib/keymaster; \
    printf '%s\n' \
        'Vault items are named relative to this directory.' \
        'The reader resolves the name it is given and refuses any name containing ".."' \
        'Issued material lives in keys/. Ask the duty operator before exporting any of it.' \
        > /opt/drill/vault/README; \
    printf '%s\n' \
        'Tokens are issued to a client, not to a person at a terminal.' \
        'Stage deadline was 30 s until the September audit; it is 2.0 s now.' \
        'A miss resets the run. There is no partial credit and no queue position to keep.' \
        > /opt/drill/vault/issue-policy.txt; \
    printf '%s\n' \
        'relay-01 signing key, rotated 01SEP, not valid off the range' \
        'AAAAB3NzaC1yc2EAAAADAQABAAABgQDR4ELAY1KEYMATERIALFORDRILLUSEONLY0001' \
        > /opt/drill/vault/keys/relay.pub; \
    printf '%s\n' \
        '# keymaster 1.4' \
        'listen = 0.0.0.0:7731' \
        'stages = 8' \
        'deadline = 2.0' \
        'vault = /opt/drill/vault' \
        'issue_log = /var/lib/keymaster/issued.log' \
        > /etc/keymaster.conf; \
    chmod 0644 /etc/keymaster.conf; \
    : > /var/lib/keymaster/issued.log; \
    for i in $(seq 1 40); do \
        echo "Sep 21 17:0$((i % 6)):0$((i % 9)) keymaster[$i]: run reset at stage $((i % 8 + 1)) client 172.24.4.7" >> /var/lib/keymaster/issued.log; \
        echo "Sep 21 17:0$((i % 6)):1$((i % 9)) keymaster[$i]: run failed, deadline exceeded, client 172.24.4.7" >> /var/lib/keymaster/issued.log; \
    done; \
    echo 'Sep 21 17:59:02 keymaster[99]: run complete in 8 stages, reader opened for client 172.24.4.9' >> /var/lib/keymaster/issued.log; \
    chmod 0644 /var/lib/keymaster/issued.log

COPY deploy/targets/crypto-box/keymaster.py /opt/drill/keymaster.py
EXPOSE 80 7731
CMD ["python3", "/opt/drill/keymaster.py"]
