# Kali desktop sandbox: Kali Rolling + XFCE + web toolset (burpsuite, sqlmap, zaproxy, nikto, gobuster, wfuzz, ...).
# Build with the sandbox directory as context:
#   docker build -f sandbox/kali/Dockerfile -t artex/sandbox-kali:dev ./sandbox
# Build arg KALI_MIRROR selects the apt mirror (default: mirrors.ustc.edu.cn, fast from CN networks).
FROM kalilinux/kali-rolling

ARG KALI_MIRROR=mirrors.ustc.edu.cn
ENV DEBIAN_FRONTEND=noninteractive \
    DISPLAY=:99 \
    LANG=C.UTF-8 \
    PYTHONUNBUFFERED=1

RUN rm -f /etc/apt/sources.list /etc/apt/sources.list.d/*.sources /etc/apt/sources.list.d/*.list \
 && printf 'deb http://%s/kali kali-rolling main contrib non-free non-free-firmware\n' "$KALI_MIRROR" > /etc/apt/sources.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      kali-desktop-xfce kali-tools-web nmap wireshark \
      xvfb x11vnc x11-utils novnc websockify xdotool scrot xclip xterm dbus-x11 \
      chromium curl ca-certificates procps libcap2-bin ffmpeg \
      libxkbcommon0 libstdc++6 libxi6 libxtst6 \
      python3 python3-pip python3-pil fonts-noto-cjk \
 && apt-get clean && rm -rf /var/lib/apt/lists/*

RUN pip3 install --no-cache-dir --break-system-packages "fastapi>=0.111,<1" "uvicorn>=0.30,<1"

# Agent-harness tooling (Cua agent harnesses, e.g. opencode / claude-code / hermes):
# node release tarballs are .tar.xz (needs xz-utils to unpack) and the harnesses install
# npm packages; bake both in so `agents.ensure(["opencode"])` works offline-of-first-boot.
RUN apt-get update \
 && apt-get install -y --no-install-recommends xz-utils npm \
 && apt-get clean && rm -rf /var/lib/apt/lists/*

COPY cu_agent.py /opt/cu/cu_agent.py
COPY recorder.py /opt/cu/recorder.py
COPY cua/cua-spacesd /opt/cu/cua-spacesd
COPY entrypoint.sh /usr/local/bin/entrypoint.sh
# Baked catalog lives next to cu_agent (not under /opt/tools) so a host tools directory
# mounted at /opt/tools can add to it without shadowing the built-in tool set.
COPY kali/catalog.json /opt/cu/catalog.json
RUN chmod +x /usr/local/bin/entrypoint.sh /opt/cu/cu_agent.py /opt/cu/recorder.py /opt/cu/cua-spacesd

# Non-root user (uid 1000). Strip SUID/SGID and keep only the file capabilities
# nmap/nping/ping need, matching the upstream artex-sandbox posture.
RUN useradd -m -u 1000 -s /bin/bash sandbox \
 && mkdir -p /tmp/.X11-unix /tmp/runtime-sandbox /evidence /opt/tools /home/sandbox/.config /home/sandbox/Desktop \
 && chmod 1777 /tmp/.X11-unix \
 && (find / -xdev -perm /6000 -type f -exec chmod a-s {} + 2>/dev/null || true) \
 && (setcap cap_net_raw+ep /usr/bin/nmap 2>/dev/null || true) \
 && (setcap cap_net_raw+ep /usr/bin/nping 2>/dev/null || true) \
 && (setcap cap_net_raw+ep /usr/bin/ping 2>/dev/null || setcap cap_net_raw+ep /bin/ping 2>/dev/null || true) \
 && chown -R sandbox:sandbox /home/sandbox /evidence /tmp/runtime-sandbox

ENV HOME=/home/sandbox
USER sandbox

EXPOSE 3211 6080
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
