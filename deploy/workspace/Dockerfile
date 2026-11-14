# Build from the repository root. A digest is mandatory; never silently update Kali.
ARG KALI_IMAGE
FROM ${KALI_IMAGE}
ARG KALI_IMAGE
RUN case "$KALI_IMAGE" in kalilinux/kali-rolling@sha256:*) ;; *) echo 'KALI_IMAGE must pin kalilinux/kali-rolling by sha256 digest' >&2; exit 1;; esac
ENV DEBIAN_FRONTEND=noninteractive
# man-db and less because the manual pages were already here and unreadable: the image ships
# 1521 pages under /usr/share/man/man1 and had no reader and no pager, so `man find` answered
# "command not found" on a night whose whole subject is the command line. less earns its place
# twice over - man needs a pager, and a cadet pipes into one all evening.
#
# The rest are the utilities a person reaches for without thinking and then has to work around:
# strace and ltrace for watching a binary actually run, bsdextrautils for hexdump and column,
# moreutils for sponge and ts, bc for arithmetic in a pipeline, pv for a progress bar on a long
# transfer, htop and ncdu for finding what is eating the box. manpages-dev carries the section
# 2 and 3 pages, which is where a cadet reading an exploit ends up. ttyd serves this same
# shell over a websocket so the browser console can reach it; it is started by the runner
# as the cadet, bound to the workspace's own address, and never exposed directly.
RUN apt-get update && apt-get install -y --no-install-recommends \
    kali-linux-headless python3 python3-pip golang-go tmux vim nano git \
    curl wget jq ca-certificates iputils-ping \
    man-db manpages manpages-dev less bsdextrautils moreutils \
    strace ltrace bc pv htop ncdu tree \
    ttyd \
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
# The stock Kali motd is four lines of warranty disclaimer, and it was the first and only
# thing a cadet was told on arriving. The login card in profile.sh takes this space instead.
RUN : > /etc/motd
ENV PYTHONPATH=/opt/c3t C3T_API_URL=http://172.21.0.10:8000 C3T_TOKEN_FILE=/run/c3t/token
WORKDIR /home/cadet
CMD ["sleep", "infinity"]
