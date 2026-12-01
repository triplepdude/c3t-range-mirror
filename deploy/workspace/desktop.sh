#!/bin/bash
# c3t-desktop ADDRESS [PORT]
#
# This cadet's desktop: an X server, an XFCE session on it, and a websocket bridge that the
# browser's noVNC talks to. Started by the runner inside the workspace, as the cadet, every
# time the workspace comes up. Calling it twice is safe; the second call finds the first.
#
# There is no VNC password, on purpose. The X server only listens on the loopback inside
# this container, and the bridge binds the workspace's own address, which the host firewall
# opens to the edge proxy and to nothing else. The edge only forwards a browser that holds
# a signed session for this account. A second secret in here would be one more thing for a
# cadet to lose and would protect nothing that those three do not.
set -u
ADDRESS=${1:?usage: c3t-desktop ADDRESS [PORT]}
PORT=${2:-6080}
RFB_PORT=5901

export HOME=${HOME:-/home/cadet}
export USER=${USER:-$(id -un)}
export DISPLAY=:1
export LANG=${LANG:-C.UTF-8}
export XDG_RUNTIME_DIR=/tmp/runtime-$(id -u)
STATE=/tmp/c3t-desktop
mkdir -p "$STATE"
mkdir -p -m 700 "$XDG_RUNTIME_DIR"
cd "$HOME" || exit 1

# One desktop per workspace. The lock is held for as long as anything started below is
# alive, so a second login, or the runner coming back after a restart, changes nothing.
exec 9>"$STATE/lock"
flock -n 9 || exit 0

# Each piece is kept running on its own. A cadet who logs out of XFCE gets a fresh session
# rather than a grey screen and a call for help, and an X server that dies takes the
# session with it and both come back.
respawn() {
    local log=$1
    shift
    while :; do
        "$@" >>"$log" 2>&1
        sleep 2
    done
}

rm -f /tmp/.X1-lock /tmp/.X11-unix/X1
respawn "$STATE/x.log" Xtigervnc "$DISPLAY" -geometry "${C3T_GEOMETRY:-1600x900}" -depth 24 \
    -rfbport "$RFB_PORT" -localhost -SecurityTypes None -AlwaysShared \
    -desktop "C3T $USER" -nolisten tcp &

for _ in $(seq 1 50); do
    [ -S /tmp/.X11-unix/X1 ] && break
    sleep 0.2
done

respawn "$STATE/session.log" dbus-launch --exit-with-session startxfce4 &
respawn "$STATE/bridge.log" websockify --web /usr/share/novnc "$ADDRESS:$PORT" "127.0.0.1:$RFB_PORT" &
wait
