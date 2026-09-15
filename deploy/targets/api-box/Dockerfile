# section-api-box: the box a section plan gets when it says `target: api-box`.
#
# Same rules as the other targets: built on the operator-approved base in
# /etc/c3t/ci-images.lock with no network at any point, so nothing below installs or
# fetches anything. A target that needs the internet to build is a target that cannot be
# rebuilt on a night when the internet is down.
#
# What a cadet finds, and why each of them is here:
#   a JSON API on 8080 and nothing on 80        scan before you browse
#   a changelog endpoint carrying a password    the boring endpoint is the way in
#   bearer tokens from POST /api/v1/token       Authorization headers, in Repeater
#   reports by id with no owner check           the object reference nobody compares
#   an export that answers POST and not GET     method matters, and OPTIONS admits it
#   attachments opened by name under /srv/reports   one field wide enough to read any file
#   error bodies with the failing frame in them what DEBUG left on costs
#
# The attachment on report 2 already points outside the export root. That is deliberate:
# the data shows a cadet the escape before they think to try it themselves.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    useradd --create-home --shell /usr/sbin/nologin r.iyer; \
    useradd --system --shell /usr/sbin/nologin --no-create-home svc_ingest; \
    mkdir -p /opt/drill/flags /srv/reports /srv/ingest; \
    printf 'section,hours,range,notes\n2,14,alpha,none\n3,9,alpha,radio check late\n4,11,bravo,none\n' \
        > /srv/reports/usage-sep.csv; \
    printf 'rehearsal after action\n- start 1715, all sections on the net by 1723\n- ingest queue backed up again, see report 2\n' \
        > /srv/reports/aar-notes.txt; \
    printf '{"captured": "2026-09-01", "hosts": 14, "subnets": ["172.24.0.0/16"]}\n' \
        > /srv/reports/baseline-2026-09-01.json; \
    printf '{"queued": 3, "last_error": "attachment path not under export root", "ticket": "OPS-118"}\n' \
        > /srv/ingest/raw-2026-09-12.json; \
    chmod 0755 /srv/reports /srv/ingest /opt/drill /opt/drill/flags; \
    chmod 0644 /srv/reports/usage-sep.csv /srv/reports/aar-notes.txt \
        /srv/reports/baseline-2026-09-01.json /srv/ingest/raw-2026-09-12.json

COPY deploy/targets/api-box/app.py /opt/drill/app.py
EXPOSE 8080
CMD ["python3", "/opt/drill/app.py"]
