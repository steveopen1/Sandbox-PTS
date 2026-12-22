# Prototype desktop sandbox image: Xvfb + XFCE + x11vnc + noVNC/websockify
# + cua-spacesd (Cua Computer Use daemon) + in-sandbox ffmpeg recorder.
# Build:  docker build -t artex/sandbox-desktop:dev ./sandbox
# Requires sandbox/cua/cua-spacesd (glibc release build of cua-spacesd; see sandbox/cua/fetch-spacesd.sh).
FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    DISPLAY=:99 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      xvfb x11vnc x11-utils xdotool scrot xclip xterm dbus-x11 \
      xfce4 xfce4-terminal novnc websockify chromium curl ca-certificates procps \
      ffmpeg python3 python3-pip python3-pil \
      libxkbcommon0 libstdc++6 libxi6 libxtst6 \
      fonts-noto-cjk fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages "fastapi>=0.111,<1" "uvicorn>=0.30,<1"

COPY chromium-wrapper.sh /usr/local/bin/chromium
COPY cu_agent.py /opt/cu/cu_agent.py
COPY recorder.py /opt/cu/recorder.py
COPY cua/cua-spacesd /opt/cu/cua-spacesd
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh /usr/local/bin/chromium /opt/cu/cu_agent.py \
             /opt/cu/recorder.py /opt/cu/cua-spacesd

# Run the desktop as a non-root user: with cap_drop=ALL, root-owned helpers such as
# xterm's grantpt() (chown on the pty slave) fail, while a regular user works normally
# and the container no longer needs any capability at all.
RUN useradd -m -u 1000 -s /bin/bash sandbox \
 && mkdir -p /tmp/.X11-unix /tmp/runtime-sandbox /evidence /home/sandbox/.config \
 && chmod 1777 /tmp/.X11-unix \
 && chown -R sandbox:sandbox /home/sandbox /evidence /tmp/runtime-sandbox
ENV HOME=/home/sandbox \
    LANG=C.UTF-8
USER sandbox

EXPOSE 3211 6080
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
