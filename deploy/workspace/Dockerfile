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
# exactly one of them. timestamp_timeout=-1 means sudo never keeps a timestamp to expire;
# !lecture stops it explaining itself every first use.
RUN install -d -m 0755 /run/sudo \
    && printf 'Defaults !lecture\nDefaults timestamp_timeout=-1\nALL ALL=(ALL) NOPASSWD: ALL\n' \
       > /etc/sudoers.d/c3t-cadet \
    && chmod 0440 /etc/sudoers.d/c3t-cadet \
    && visudo -cf /etc/sudoers.d/c3t-cadet
# The desktop a cadet opens in a browser tab.
#
# The shell is still the range. This is for the nights the lesson is a GUI: Burp for the web
# block, Wireshark for packet analysis, Ghidra for reversing, and a browser to drive them.
# Those tools are named in six of the fall decks and nothing here could run them.
#
# XFCE piece by piece rather than kali-desktop-xfce. The metapackage brings a display
# manager, a power manager and xfce4-screensaver, and a screen locker is the one thing that
# must not be here: these accounts have no password, so a locked screen cannot be unlocked.
# The build fails if one ever arrives as somebody's dependency.
#
# TigerVNC serves the session to the loopback only, and noVNC with websockify puts it on a
# websocket, so the only client a cadet needs is the browser they already have open.
RUN apt-get update && apt-get install -y --no-install-recommends \
    xfce4-session xfwm4 xfdesktop4 xfce4-panel xfce4-settings xfce4-terminal thunar \
    xfce4-appfinder xfce4-whiskermenu-plugin mousepad ristretto \
    kali-themes kali-menu adwaita-icon-theme \
    dbus-x11 xdg-utils at-spi2-core xclip x11-xserver-utils x11-utils \
    tigervnc-standalone-server tigervnc-common novnc \
    firefox-esr wireshark burpsuite ghidra \
    && rm -rf /var/lib/apt/lists/* \
    && if dpkg-query -W -f='${Package}\n' | grep -Ex 'xfce4-screensaver|light-locker|xscreensaver'; then \
         echo 'a screen locker was installed; these accounts cannot unlock one' >&2; exit 1; fi \
    # Live capture from the Wireshark window without sudo. The workspace already holds both
    # capabilities and passwordless sudo, so this grants nothing; it removes a dead end.
    && setcap cap_net_raw,cap_net_admin=eip /usr/bin/dumpcap && chmod 755 /usr/bin/dumpcap
COPY deploy/workspace/desktop.sh /usr/local/bin/c3t-desktop
COPY deploy/workspace/novnc-defaults.json /usr/share/novnc/defaults.json
COPY deploy/workspace/novnc-entry.py /usr/local/lib/c3t-novnc-entry.py
RUN python3 /usr/local/lib/c3t-novnc-entry.py /usr/share/novnc
COPY deploy/workspace/firefox-policies.json /usr/lib/firefox-esr/distribution/policies.json
# What the panel names, the panel, and the wallpaper. Kept apart from the tools above so
# that changing a launcher does not mean fetching Ghidra again.
#
# The wallpaper takes two steps. With no choice recorded, xfdesktop draws
# /usr/share/images/desktop-base/default, and without that file the desktop is black.
# kali-desktop-base points desktop-background in that directory at Kali's picture, but the
# name xfdesktop asks for is Debian's and Kali does not make it, so the link is made here.
#
# The last line checks the result, and the build stops there if anything is missing.
RUN apt-get update && apt-get install -y --no-install-recommends \
    xfce4-cpugraph-plugin xfce4-genmon-plugin xfce4-notifyd kali-desktop-base \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf desktop-background /usr/share/images/desktop-base/default
COPY deploy/workspace/panel.xml /etc/xdg/xfce4/panel/default.xml
COPY deploy/workspace/terminal.xml /etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-terminal.xml
COPY deploy/workspace/desktop-defaults.py /usr/local/lib/c3t-desktop-defaults.py
RUN python3 /usr/local/lib/c3t-desktop-defaults.py
# What the slides tell a cadet to type.
#
# For a semester the lessons and this image were written by people who did not compare
# notes. The WireGuard night's tasks begin `wg genkey` and there was no wg. The reversing
# deck steps through gdb and there was no gdb; the privilege escalation deck compiles an
# exploit and there was no compiler; two decks run `crontab -l`. Twenty-nine commands shown
# on slides answered "command not found".
#
# The names matter as much as the tools. A deck that says secretsdump.py or crackmapexec is
# naming what the cadet will type, so those names resolve here even where Kali has since
# renamed the tool. rockyou is unpacked because every slide that uses it says rockyou.txt.
#
# volatility3 and git-dumper are not packaged by Kali and come from PyPI.
#
# The last line reads lesson-commands.txt, which is generated from the lessons themselves,
# and stops the build if any command in it does not resolve. A test keeps that list equal
# to what the lessons show, so the two cannot drift apart again without something failing.
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libc6-dev make gdb checksec ncat gnupg cron imagemagick wtmpdb \
    wireguard-tools wireguard-go \
    foremost steghide hexedit pngcheck reglookup python3-evtx debsums \
    auditd ufw gitleaks pyinstxtractor python3-pwntools \
    sox minimodem rtl-433 hackrf \
    && rm -rf /var/lib/apt/lists/* \
    && pip3 install --no-cache-dir --break-system-packages volatility3 git-dumper \
    && ln -sf /usr/bin/nxc /usr/local/bin/crackmapexec \
    && ln -sf /usr/bin/impacket-secretsdump /usr/local/bin/secretsdump.py \
    && ln -sf /usr/bin/evtx_dump /usr/local/bin/evtx_dump.py \
    && ln -sf /usr/bin/pyinstxtractor /usr/local/bin/pyinstxtractor.py \
    && ln -sf /usr/share/peass/linpeas/linpeas.sh /usr/local/bin/linpeas.sh \
    && gunzip -k /usr/share/wordlists/rockyou.txt.gz
# What the spring's labs tell a cadet to type.
#
# The spring is labs, and a lab names its tools in lab.yml. These are the ones the fall's
# decks never needed: YARA for malware triage; the Windows artifact readers, because the
# evidence is Windows and the workspace is not; chisel, ligolo-ng and sshuttle for pivoting;
# unsquashfs for firmware; gmpy2 and z3 for the arithmetic the crypto nights turn into; and
# CyberChef, which opens in the desktop's Firefox from the Kali menu.
#
# sshpass is here for the same reason a cadet wants it: a jump box with a password, inside a
# script. oletools and analyzeMFT are not packaged by Kali and come from PyPI.
#
# In a layer of its own, after the fall's, so adding a lab's tool does not fetch Ghidra again.
RUN apt-get update && apt-get install -y --no-install-recommends \
    yara python3-yara ssdeep python3-lief bulk-extractor name-that-hash \
    regripper libhivex-bin python3-hivex libregf-utils libscca-utils liblnk-utils libevtx-utils \
    libfsntfs-utils \
    chisel ligolo-ng sshuttle sshpass krb5-user enum4linux-ng \
    squashfs-tools patchelf ropper gef \
    python3-gmpy2 python3-z3 python3-dpkt cyberchef \
    && rm -rf /var/lib/apt/lists/* \
    && pip3 install --no-cache-dir --break-system-packages oletools analyzeMFT
COPY deploy/workspace/lessontools.py /usr/local/lib/c3t-lessontools.py
COPY deploy/workspace/lesson-commands.txt /usr/local/share/c3t/lesson-commands.txt
RUN python3 /usr/local/lib/c3t-lessontools.py --check /usr/local/share/c3t/lesson-commands.txt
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
