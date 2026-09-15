# section-git-box: the box a section plan gets when it says `target: git-box`.
#
# Same rules as the other two: built on the operator-approved base from
# /etc/c3t/ci-images.lock, with no network at any point and no package install. There is no
# git binary in this image, so the repository the box serves is written byte by byte by
# build_repo.py out of the standard library. See deploy/targets/catalogue.yml.
#
# What a cadet finds: a small static site on port 80, deployed by copying a working copy
# into the document root, which is to say with its .git directory still attached; three
# commits, the last of which deletes the file that names the site's maintenance endpoint
# and its token; and that endpoint, which joins a caller-supplied name onto the document
# root and opens whatever comes out. Nothing here has a shell for the cadet to reach.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    for name in gtaylor m.ross; do \
        useradd --create-home --shell /bin/bash "$name"; \
    done; \
    useradd --system --shell /usr/sbin/nologin --no-create-home deploy; \
    mkdir -p /opt/drill/flags /srv/www; \
    printf '%s\n' \
        'armory deploy checklist' \
        '1. pull main on the web host' \
        '2. rsync the checkout into the document root' \
        '3. curl the index once and read the response headers' \
        > /home/gtaylor/deploy-checklist.txt; \
    chown gtaylor:gtaylor /home/gtaylor/deploy-checklist.txt; \
    : > /var/log/armory-access.log; \
    for i in $(seq 1 30); do \
        echo "172.24.4.$((i % 9 + 2)) - - [02/Sep/2026:17:1$((i % 6)):0$((i % 10)) -0400] \"GET /notes/tools.md HTTP/1.1\" 200 341 \"-\" \"curl/8.5.0\"" >> /var/log/armory-access.log; \
        echo "172.24.4.$((i % 9 + 2)) - - [02/Sep/2026:17:1$((i % 6)):1$((i % 10)) -0400] \"GET /admin HTTP/1.1\" 404 162 \"-\" \"Mozilla/5.0\"" >> /var/log/armory-access.log; \
    done; \
    chmod 0644 /var/log/armory-access.log

COPY deploy/targets/git-box/app.py /opt/drill/app.py
COPY deploy/targets/git-box/build_repo.py /opt/drill/build_repo.py
# The builder goes away once it has run. /opt/drill is outside the document root, but it is
# readable through the very endpoint this drill ends at, and a cadet who gets that far
# should find the box rather than the recipe for the box.
RUN python3 /opt/drill/build_repo.py && rm -rf /opt/drill/build_repo.py /opt/drill/__pycache__

EXPOSE 80
CMD ["python3", "/opt/drill/app.py"]
