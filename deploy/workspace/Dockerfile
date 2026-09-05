# Build from the repository root. A digest is mandatory; never silently update Kali.
ARG KALI_IMAGE
FROM ${KALI_IMAGE}
ARG KALI_IMAGE
RUN case "$KALI_IMAGE" in kalilinux/kali-rolling@sha256:*) ;; *) echo 'KALI_IMAGE must pin kalilinux/kali-rolling by sha256 digest' >&2; exit 1;; esac
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    kali-linux-headless python3 python3-pip golang-go tmux vim nano git \
    curl wget jq ca-certificates \
    && if dpkg-query -W unattended-upgrades >/dev/null 2>&1; then apt-get purge -y unattended-upgrades; fi \
    && rm -rf /var/lib/apt/lists/*
COPY deploy/app/cli.py deploy/app/colours.py /opt/c3t/app/
COPY deploy/app/c3t /usr/local/bin/c3t
RUN chmod 755 /usr/local/bin/c3t && touch /opt/c3t/app/__init__.py
ENV PYTHONPATH=/opt/c3t C3T_API_URL=http://172.21.0.10:8000 C3T_TOKEN_FILE=/run/c3t/token
WORKDIR /home/cadet
CMD ["sleep", "infinity"]
