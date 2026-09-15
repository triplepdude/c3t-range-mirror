# section-creds-box: the box a section plan gets when it says `target: creds-box`.
#
# Built on the operator-approved base in /etc/c3t/ci-images.lock with no network at any
# point: no apt, no pip, nothing fetched. Every hash below is produced here at build time by
# openssl and python3, both already in the base image, so a cadet cracks a real hash of a
# real password rather than a string copied off a write-up.
#
# What a cadet finds, and why each of them is here:
#   a status page that names its own export mount   reading the page, not just the banner
#   a browsable /exports/ on port 80                the backup nobody meant to publish
#   four accounts in four storage formats           hashid, `john --list=formats`, picking -m
#   two crypt formats in one shadow file            john loads one of them and warns about
#                                                   the other, so the file needs two runs
#   one of the four already disabled                a cracked password is not always a
#                                                   working password
#   a sync daemon on 8140 that wants those accounts cracked material has to be used, not
#                                                   just collected
#   GET on that daemon joining a path unchecked     the traversal the drill ends on
#
# The passwords are deliberately shallow in rockyou.txt - rangers is line 131, warrior 1641,
# blackhawk 13084, bravo1 40313 - and the salts are fixed rather than random so the box is
# the same every night and a Section Leader can rehearse the drill they are about to set. A
# hash nobody cracks inside a 45 minute block teaches nothing.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    useradd --create-home --shell /bin/bash jhicks; \
    useradd --create-home --shell /bin/bash m.ross; \
    useradd --system --shell /usr/sbin/nologin --no-create-home svc_sync; \
    useradd --system --shell /usr/sbin/nologin --no-create-home svc_backup; \
    mkdir -p /opt/drill/flags /etc/provsync/accounts /etc/provsync/profiles \
        /srv/provsync/exports /var/backups; \
    \
    # The store the daemon actually authenticates against. jhicks still carries the $1$ hash
    # the 2011 server wrote, which is why one shadow file here holds two crypt formats. The
    # locked accounts are left in so a cadet learns to drop * and ! before they start.
    { \
      echo 'root:*:20342:0:99999:7:::'; \
      echo 'daemon:*:20342:0:99999:7:::'; \
      echo 'sshd:!:20342:0:99999:7:::'; \
      echo 'm.ross:!:20342:0:99999:7:::'; \
      echo "jhicks:$(openssl passwd -1 -salt Kd3pL9wA bravo1):20180:0:99999:7:::"; \
      echo "svc_sync:$(openssl passwd -6 -salt 7sQ2mVxE rangers):20342:0:99999:7:::"; \
    } > /etc/provsync/accounts/shadow.bak; \
    \
    # The table kept from the old server: unsalted, one row per algorithm, and a status
    # column that tells a cadet which cracked password is still worth anything.
    { \
      echo 'username,algorithm,hash,status,last_sync'; \
      echo "m.ross,md5,$(python3 -c 'import hashlib;print(hashlib.md5(b"blackhawk").hexdigest())'),disabled,2026-08-30"; \
      echo "svc_backup,sha1,$(python3 -c 'import hashlib;print(hashlib.sha1(b"warrior").hexdigest())'),enabled,2026-09-12"; \
    } > /etc/provsync/accounts/legacy-accounts.csv; \
    \
    { \
      echo '# provsync 1.6 - S1 provisioning sync daemon'; \
      echo 'listen = 0.0.0.0:8140'; \
      echo 'console = 0.0.0.0:80'; \
      echo 'account_store = /etc/provsync/accounts'; \
      echo 'profile_dir = /etc/provsync/profiles'; \
      echo 'export_dir = /srv/provsync/exports'; \
      echo 'export_retain_days = 30'; \
    } > /etc/provsync/accounts/provsync.conf; \
    \
    { \
      echo 'provsync nightly account export'; \
      echo '-------------------------------'; \
      echo 'Written at 0215 daily. Holds the shadow entries for the accounts provsync'; \
      echo 'manages plus the legacy account table carried over from the 2011 server for'; \
      echo 'anyone who has not been migrated yet.'; \
      echo ''; \
      echo 'Do not publish this directory. S1-118 tracks moving it back off the document'; \
      echo 'root after the 2.4 upgrade put it here.'; \
    } > /etc/provsync/accounts/README; \
    \
    # What a cadet fetches once they are authenticated, and what GET is meant to be for.
    { \
      echo '# provsync profile: baseline'; \
      echo 'shell = /bin/bash'; \
      echo 'home_mode = 0750'; \
      echo 'password_min_days = 7'; \
    } > /etc/provsync/profiles/baseline.conf; \
    { \
      echo '# provsync profile: s1-workstation'; \
      echo 'inherits = baseline'; \
      echo 'groups = users,plugdev'; \
    } > /etc/provsync/profiles/s1-workstation.conf; \
    { \
      echo '# provsync profile: retention'; \
      echo 'inherits = baseline'; \
      echo 'disable_after_days = 90'; \
    } > /etc/provsync/profiles/retention.conf; \
    \
    # The export is a copy, not a second source of truth. The file permissions here were
    # never the problem: the console publishing the directory is.
    for name in README provsync.conf shadow.bak legacy-accounts.csv; do \
        cp "/etc/provsync/accounts/$name" "/srv/provsync/exports/$name"; \
    done; \
    chmod 0640 /etc/provsync/accounts/* /srv/provsync/exports/*; \
    chmod 0644 /etc/provsync/profiles/*; \
    printf 'provsync account export, 2026-09-12 02:15\n' > /var/backups/provsync-export.log; \
    # Real files, because the catalogue calls this "the box's own backups" and the first
    # person to read a flag out of here found an empty directory. A cadet who reaches /var/backups
    # should find what a Debian box actually keeps there, and one of them names an account the
    # export does not - which is worth a sentence in a writeup.
    cp /etc/passwd /var/backups/passwd.bak; \
    cp /etc/group /var/backups/group.bak; \
    printf 'svc_legacy:x:998:998:decommissioned sync account:/nonexistent:/usr/sbin/nologin\n' \
        >> /var/backups/passwd.bak; \
    chmod 0644 /var/backups/passwd.bak /var/backups/group.bak

# crypt was removed from the standard library in Python 3.13 and this box authenticates
# through it. Fail the build rather than the night: the base image is pinned by digest, so
# this can only start mattering when an operator deliberately moves that pin, and the right
# moment to find out is while they are moving it, not at 1735 when AUTH stops answering.
RUN python3 -c "import crypt; assert crypt.crypt('x', '\$6\$salt')"

COPY deploy/targets/creds-box/serve.py /opt/drill/serve.py
EXPOSE 80 8140
# -W ignore::DeprecationWarning because crypt is deprecated in 3.12 and says so on import.
# An operator reading `docker logs` to decide whether this box is healthy should not have to
# tell that warning apart from a fault.
CMD ["python3", "-W", "ignore::DeprecationWarning", "/opt/drill/serve.py"]
