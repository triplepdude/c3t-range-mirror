ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}
# The CLI comes from Docker's own repository, not from Debian's docker.io. bookworm ships
# client 20.10, which speaks API 1.41; a current daemon refuses anything below 1.44 with
# "client version 1.41 is too old". The runner would start, answer /health, and fail every
# single docker call - no workspace, no target, no verifier. docker.io also drags in a
# daemon this container has no use for; only the client is installed here.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libvirt-clients qemu-utils iptables bash ca-certificates curl gnupg \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && chmod a+r /etc/apt/keyrings/docker.asc \
    && printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian %s stable\n' \
        "$(dpkg --print-architecture)" "$(. /etc/os-release && echo "$VERSION_CODENAME")" \
        >/etc/apt/sources.list.d/docker.list \
    && apt-get update && apt-get install -y --no-install-recommends docker-ce-cli \
    && apt-get purge -y curl gnupg && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir PyYAML==6.0.2
WORKDIR /opt/c3t
COPY deploy/runner /opt/c3t/runner
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "runner.service"]
