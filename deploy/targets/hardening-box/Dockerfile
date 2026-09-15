# section-hardening-box: the box a section plan gets when it says `target: hardening-box`.
#
# Same rules as the other two: built on the operator-approved base in /etc/c3t/ci-images.lock
# with no network, no package install, and nothing in it named by anybody outside this
# repository. See deploy/targets/catalogue.yml.
#
# This box inverts the drill. The cadet is not breaking in, they are auditing: a posture
# agent on 9100 publishes the host's own configuration for review, and the configuration is
# genuinely wrong in ways that have names and fixes.
#
# What a cadet finds, and why each of them is here:
#   agent.conf 0644 with credentials in it     a secret every account on the host can read
#   /config, unauthenticated, redacting by a    a management endpoint nobody documented, and
#     denylist that misses auditor_token          redaction decided by the spelling of a name
#   sshd_config with root login by password     an authentication decision in the wrong place
#   maint-rotate running a 0777 script as root  a job running as the wrong account
#   a sudo rule of the (ALL, !root) shape with  CVE-2019-14287, where -u#-1 is still root
#     sudo 1.8.16 in the package inventory
#   OpenSSH 7.2p2 on the banner and in the      software years past the end of its support
#     package inventory
#   svc_maint with a home and /bin/bash         a service account created like a person
#
# The base image's own filesystem-check cron file is removed below, so the scheduled table
# a cadet reads is the maintenance section's work and nothing else. A row about e2fsprogs
# is a distractor, and it names a path this host has no business having.
#
# The two modes that are wrong - a credential file every account can read, and a root cron
# job whose script is owned by the service account and writable by anybody - are set here
# rather than inherited from whatever the base image happened to do, so the inventory a
# cadet reads is the same on every night the box is rebuilt.
#
# Everything the agent reports about modes, accounts, cron and sshd it reads off this
# filesystem when the request arrives, so a cadet who retrieves a file can check the report
# against it. That is the second half of the drill: name the finding, then show it is not
# theoretical. The evidence endpoint is what makes the second half possible - it joins the
# path it is given onto the evidence root without confining the result, and it is the only
# route from the cadet's network to a file on this box, so it is also the only reason a flag
# planted anywhere here can be retrieved at all.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    useradd --create-home --shell /bin/bash a.whitlock; \
    useradd --create-home --shell /bin/bash svc_maint; \
    useradd --create-home --shell /usr/sbin/nologin auditor; \
    mkdir -p /opt/drill/flags /etc/posture /etc/ssh /etc/cron.d /etc/sudoers.d \
             /var/lib/posture/evidence /srv/maint

COPY deploy/targets/hardening-box/agent.py /opt/drill/agent.py
COPY deploy/targets/hardening-box/agent.conf /etc/posture/agent.conf
COPY deploy/targets/hardening-box/sshd_config /etc/ssh/sshd_config
COPY deploy/targets/hardening-box/packages.list /var/lib/posture/packages.list

RUN set -eux; \
    printf '#!/bin/sh\n# Rotate collected evidence. Edited on shift; leave it writable.\nfind /var/lib/posture/evidence -type f -mtime +30 -delete\n' \
        > /usr/local/bin/rotate-evidence.sh; \
    printf 'SHELL=/bin/sh\nPATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\n*/10 * * * * root /usr/local/bin/rotate-evidence.sh\n17 3 * * * svc_maint /usr/bin/find /srv/maint -type f -mtime +14 -delete\n' \
        > /etc/cron.d/maint-rotate; \
    printf '# Raised during the last maintenance window so the section could run checks.\nsvc_maint ALL=(ALL, !root) NOPASSWD: /usr/bin/id, /usr/bin/find\n' \
        > /etc/sudoers.d/maint; \
    printf 'Evidence collected for the installation auditor.\n\nFiles here are named relative to this directory when the agent is asked for them:\n  GET /evidence?path=sshd_config.snapshot\n\nSnapshots are taken at collection and are not refreshed between runs.\n' \
        > /var/lib/posture/evidence/README; \
    cp /etc/ssh/sshd_config /var/lib/posture/evidence/sshd_config.snapshot; \
    cp /etc/cron.d/maint-rotate /var/lib/posture/evidence/crontab.snapshot; \
    cp /etc/sudoers.d/maint /var/lib/posture/evidence/sudoers.snapshot; \
    chmod 0644 /opt/drill/agent.py /etc/ssh/sshd_config /var/lib/posture/packages.list; \
    chmod 0755 /opt/drill/flags /var/lib/posture/evidence; \
    chmod 0644 /var/lib/posture/evidence/README \
               /var/lib/posture/evidence/sshd_config.snapshot \
               /var/lib/posture/evidence/crontab.snapshot \
               /var/lib/posture/evidence/sudoers.snapshot; \
    chmod 0440 /etc/sudoers.d/maint; \
    chmod 0644 /etc/cron.d/maint-rotate; \
    chown root:root /etc/ssh/sshd_config /etc/cron.d/maint-rotate /etc/sudoers.d/maint; \
    chmod 0644 /etc/posture/agent.conf; \
    chown root:root /etc/posture/agent.conf; \
    chown svc_maint:svc_maint /usr/local/bin/rotate-evidence.sh; \
    chmod 0777 /usr/local/bin/rotate-evidence.sh; \
    chmod 0777 /srv/maint; \
    printf 'work orders for the maintenance section\n' > /srv/maint/README; \
    chmod 0666 /srv/maint/README; \
    rm -f /etc/cron.d/e2scrub_all

EXPOSE 22 80 9100
CMD ["python3", "/opt/drill/agent.py"]
