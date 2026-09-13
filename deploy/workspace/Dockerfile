# Build from the repository root. A digest is mandatory; never silently update Kali.
ARG KALI_IMAGE
FROM ${KALI_IMAGE}
ARG KALI_IMAGE
RUN case "$KALI_IMAGE" in kalilinux/kali-rolling@sha256:*) ;; *) echo 'KALI_IMAGE must pin kalilinux/kali-rolling by sha256 digest' >&2; exit 1;; esac
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    kali-linux-headless python3 python3-pip golang-go tmux vim nano git \
    curl wget jq ca-certificates iputils-ping \
    && if dpkg-query -W unattended-upgrades >/dev/null 2>&1; then apt-get purge -y unattended-upgrades; fi \
    && rm -rf /var/lib/apt/lists/*
# Passwordless sudo inside the workspace. A cyber team that cannot run tcpdump in its own
# lab works around the platform instead of with it, and the range is the point. The rules
# name ALL rather than a username because the uid differs per cadet and each container holds
# exactly one of them. timestamp_timeout=-1 with a tmpfs at /run/sudo keeps sudo off the
# read-only root filesystem; !lecture stops it explaining itself every first use.
RUN install -d -m 0755 /run/sudo \
    && printf 'Defaults !lecture\nDefaults timestamp_timeout=-1\nALL ALL=(ALL) NOPASSWD: ALL\n' \
       > /etc/sudoers.d/c3t-cadet \
    && chmod 0440 /etc/sudoers.d/c3t-cadet \
    && visudo -cf /etc/sudoers.d/c3t-cadet
COPY deploy/app/cli.py deploy/app/colours.py deploy/app/tui.py deploy/app/preferences.py /opt/c3t/app/
COPY deploy/app/c3t /usr/local/bin/c3t
RUN chmod 755 /usr/local/bin/c3t && touch /opt/c3t/app/__init__.py
# vim, because a cadet who lands in an editor they cannot leave loses ten minutes of a
# thirty-minute block, and vim is the one every writeup guide on the internet assumes. It is
# only a default: ~/.config/c3t/profile overrides it, that file lives in the bind-mounted
# home so it survives every rebuild, and `c3t profile --edit` creates it.
COPY deploy/workspace/profile.sh /etc/profile.d/c3t-environment.sh
ENV PYTHONPATH=/opt/c3t C3T_API_URL=http://172.21.0.10:8000 C3T_TOKEN_FILE=/run/c3t/token
WORKDIR /home/cadet
CMD ["sleep", "infinity"]
