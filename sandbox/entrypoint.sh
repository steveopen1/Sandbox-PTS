#!/usr/bin/env bash
# PID 1 of the sandbox: virtual display -> window manager -> VNC/noVNC (live view)
# -> screen recorder -> cua-spacesd (the Computer Use daemon from the Cua stack).
#
# Computer Use is served by cua-spacesd (cua.env.v1 over gRPC/gRPC-Web/HTTP on :3211,
# desktop + shell + files + H.264 media stream + HTML5 viewer), not by a project daemon.
set -euo pipefail

export DISPLAY="${DISPLAY:-:99}"
export SCREEN_WIDTH="${SCREEN_WIDTH:-1280}"
export SCREEN_HEIGHT="${SCREEN_HEIGHT:-800}"
export RECORD="${RECORD:-1}"
export RECORD_FPS="${RECORD_FPS:-6}"
export RECORD_PATH="${RECORD_PATH:-/evidence/recording.mp4}"
export XDG_RUNTIME_DIR=/tmp/runtime-sandbox

# The per-sandbox bearer token is minted by sandbox-service and passed as CU_TOKEN.
# cua-spacesd reads its token from CUA_ENV_TOKEN.
export CUA_ENV_TOKEN="${CUA_ENV_TOKEN:-${CU_TOKEN:-}}"
export CUA_ENV_DATA_DIR="${CUA_ENV_DATA_DIR:-/tmp/cua-spacesd-data}"

if [ -z "${CU_TOKEN:-}" ]; then
  echo "CU_TOKEN is required" >&2
  exit 1
fi

mkdir -p "$XDG_RUNTIME_DIR" /tmp/.X11-unix "$CUA_ENV_DATA_DIR"
chmod 700 "$XDG_RUNTIME_DIR"

Xvfb "$DISPLAY" -screen 0 "${SCREEN_WIDTH}x${SCREEN_HEIGHT}x24" -ac +extension RANDR +render -noreset &
for _ in $(seq 1 50); do
  xdpyinfo -display "$DISPLAY" >/dev/null 2>&1 && break
  sleep 0.2
done

# The X server's own screensaver/DPMS must never blank the virtual display either.
# (xset comes with x11-xserver-utils; skip silently on images without it.)
if command -v xset >/dev/null 2>&1; then
  xset s off s noblank -dpms >/tmp/xset.log 2>&1 || true
fi

# Keep the desktop awake for the live view. The operator may idle for minutes between
# instructions and pooled sandboxes wait before they are claimed; XFCE's screensaver
# would otherwise lock the session (unlock dialog) and the power manager would blank
# the screen. Written before xfce4-session starts so the session reads it on startup.
XFCFG=/home/sandbox/.config/xfce4/xfconf/xfce-perchannel-xml
mkdir -p "$XFCFG"
cat > "$XFCFG/xfce4-screensaver.xml" <<'XML'
<?xml version="1.1" encoding="UTF-8"?>

<channel name="xfce4-screensaver" version="1.0">
  <property name="saver" type="empty">
    <property name="enabled" type="bool" value="false"/>
    <property name="idle-activation" type="empty">
      <property name="enabled" type="bool" value="false"/>
      <property name="delay" type="int" value="0"/>
    </property>
    <property name="lock-screen" type="bool" value="false"/>
  </property>
  <property name="lock" type="empty">
    <property name="enabled" type="bool" value="false"/>
    <property name="sleep-activation" type="bool" value="false"/>
  </property>
</channel>
XML
cat > "$XFCFG/xfce4-power-manager.xml" <<'XML'
<?xml version="1.1" encoding="UTF-8"?>

<channel name="xfce4-power-manager" version="1.0">
  <property name="xfce4-power-manager" type="empty">
    <property name="power-button-action" type="empty"/>
    <property name="show-panel-label" type="empty"/>
    <property name="lock-screen-suspend-hibernate" type="bool" value="false"/>
    <property name="show-tray-icon" type="bool" value="false"/>
    <property name="blank-on-ac" type="int" value="0"/>
    <property name="blank-on-battery" type="int" value="0"/>
    <property name="dpms-enabled" type="bool" value="false"/>
    <property name="dpms-on-ac-sleep" type="uint" value="0"/>
    <property name="dpms-on-ac-off" type="uint" value="0"/>
    <property name="dpms-on-battery-sleep" type="uint" value="0"/>
    <property name="dpms-on-battery-off" type="uint" value="0"/>
  </property>
</channel>
XML

# Mask the screensaver's autostart (XDG user override with Hidden=true) so it is not
# even launched into the XFCE session, and kill it if xfce4-session spawns it anyway.
mkdir -p /home/sandbox/.config/autostart
cat > /home/sandbox/.config/autostart/xfce4-screensaver.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Xfce Screensaver
Exec=xfce4-screensaver
Hidden=true
DESKTOP

dbus-launch --exit-with-session xfce4-session >/tmp/xfce.log 2>&1 &
sleep 1

# Belt and braces: the screensaver lock dialog must never take over the desktop.
# xfce4-session can re-spawn autostarted apps, hence the watchdog loop.
pkill -f xfce4-screensaver 2>/dev/null || true
( while true; do pkill -f xfce4-screensaver 2>/dev/null; sleep 15; done ) &

# One-click tool entries on the desktop come from the tool catalog (idempotent).
python3 /opt/cu/cu_agent.py --install-desktop >/tmp/cu-desktop.log 2>&1 || true

# VNC listens on loopback only; external viewers must go through websockify (6080)
# and then through the gateway's token-checked proxy.
# -threads: threaded LibVNCServer (one input + one output thread). Without it the
#   single-threaded poll loop stalls new RFB handshakes ~1-2 s and quantizes updates
#   to ~250 ms; measured handshake drops to ~0.25 s with it (see docs §13.26 A/B).
# -wait 5 / -defer 5: tighter poll/update cadence for a responsive live view.
x11vnc -display "$DISPLAY" -forever -shared -nopw -localhost -quiet -rfbport 5900 \
       -threads -wait 5 -defer 5 >/tmp/x11vnc.log 2>&1 &
websockify --web /usr/share/novnc 6080 127.0.0.1:5900 >/tmp/websockify.log 2>&1 &

# Full-session screen recording (ffmpeg x11grab). The worker stops it and downloads the
# finalized file through the Cua shell/files API before the sandbox is torn down.
python3 /opt/cu/recorder.py start || true

# Computer Use: cua-spacesd from the Cua runtime (v0.19.1, glibc build with desktop services
# and the cua-driver tool registry). Runs as the desktop user (uid 1000), no extra caps.
exec /opt/cu/cua-spacesd serve
