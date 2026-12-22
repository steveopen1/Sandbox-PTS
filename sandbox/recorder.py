"""In-sandbox desktop recorder (ffmpeg x11grab -> H.264 MP4, faststart).

Runs as a helper inside the sandbox image next to cua-spacesd. The worker drives it through
the Cua shell API:

    python3 /opt/cu/recorder.py start     (called by entrypoint.sh; honours RECORD / RECORD_FPS)
    python3 /opt/cu/recorder.py stop      -> prints one JSON line (prefixed __REC__) with the
                                             finalized file's size/duration/sha256
    python3 /opt/cu/recorder.py meta      -> prints the same JSON without stopping ffmpeg

The state shared between the short-lived CLI invocations is the ffmpeg PID file and the start
timestamp file under /tmp; the media file lives at RECORD_PATH (/evidence/recording.mp4).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

RECORD_PATH = Path(os.environ.get("RECORD_PATH", "/evidence/recording.mp4"))
RECORD_FPS = max(1, min(int(os.environ.get("RECORD_FPS", "6")), 30))
RECORD_ENABLED = os.environ.get("RECORD", "1").strip().lower() not in ("0", "false", "off", "no", "")
DISPLAY = os.environ.get("DISPLAY", ":99")
PID_FILE = Path("/tmp/cu-recorder.pid")
START_FILE = Path("/tmp/cu-recorder.start")
LOG_FILE = Path("/tmp/cu-recorder.log")
MARK = "__REC__"


def _geometry() -> tuple[int, int]:
    w = int(os.environ.get("SCREEN_WIDTH", "0") or 0)
    h = int(os.environ.get("SCREEN_HEIGHT", "0") or 0)
    if w > 0 and h > 0:
        return w, h
    try:
        out = subprocess.run(["xdotool", "getdisplaygeometry"], capture_output=True, text=True,
                             timeout=5, env={**os.environ, "DISPLAY": DISPLAY}).stdout.split()
        return int(out[0]), int(out[1])
    except Exception:
        return 0, 0


def _pid() -> int | None:
    try:
        return int(PID_FILE.read_text().strip())
    except Exception:
        return None


def _alive(pid: int) -> bool:
    """True only for a live (non-zombie) process: ffmpeg is reparented to PID 1 and a
    zombie would otherwise look alive forever and block finalization."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        state = stat.rsplit(")", 1)[1].split()[0]
        return state not in ("Z", "X")
    except Exception:
        return False


def start() -> None:
    if not RECORD_ENABLED:
        print("recording disabled by RECORD=0")
        return
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("ffmpeg is not installed in this template", file=sys.stderr)
        return
    width, height = _geometry()
    if width <= 0 or height <= 0:
        print("display not ready", file=sys.stderr)
        return
    if _alive(_pid() or -1):
        print("recorder already running")
        return
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        RECORD_PATH.unlink()
    except FileNotFoundError:
        pass
    # veryfast/crf30 @ RECORD_FPS (default 6): ~26% less encoder CPU than the old
    # veryfast/crf28 @ 8 with near-identical file size (docs §13.26). ultrafast would
    # cut CPU further but roughly doubles the MP4 size, so it is left as an opt-in.
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "x11grab", "-draw_mouse", "1", "-video_size", f"{width}x{height}",
        "-framerate", str(RECORD_FPS), "-i", DISPLAY,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-pix_fmt", "yuv420p",
        "-g", str(RECORD_FPS * 2), "-movflags", "+faststart", str(RECORD_PATH),
    ]
    log = open(LOG_FILE, "ab")
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                            start_new_session=True, env={**os.environ, "DISPLAY": DISPLAY})
    PID_FILE.write_text(str(proc.pid))
    START_FILE.write_text(str(time.time()))
    print(f"recorder started pid={proc.pid} fps={RECORD_FPS} path={RECORD_PATH}")


def _duration(path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1",
             str(path)], capture_output=True, text=True, timeout=20,
        ).stdout.strip()
        return round(float(out), 2) if out else None
    except Exception:
        return None


def meta() -> dict:
    pid = _pid()
    running = bool(pid and _alive(pid))
    size = RECORD_PATH.stat().st_size if RECORD_PATH.is_file() else 0
    out: dict = {"enabled": RECORD_ENABLED, "file": RECORD_PATH.name, "running": running,
                 "fps": RECORD_FPS, "bytes": size}
    try:
        out["wall_s"] = round(time.time() - float(START_FILE.read_text()), 1)
    except Exception:
        pass
    if size > 0 and not running:
        data = RECORD_PATH.read_bytes()
        out.update({"sha256": hashlib.sha256(data).hexdigest(), "duration_s": _duration(RECORD_PATH),
                    "finalized": True})
    return out


def stop() -> dict:
    pid = _pid()
    if pid and _alive(pid):
        try:
            os.kill(pid, signal.SIGINT)
        except ProcessLookupError:
            pass
        deadline = time.time() + 25
        while time.time() < deadline and _alive(pid):
            time.sleep(0.2)
        if _alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            time.sleep(0.5)
    return meta()


def main(argv: list[str]) -> int:
    action = argv[1] if len(argv) > 1 else "meta"
    if action == "start":
        start()
        return 0
    result = stop() if action == "stop" else meta()
    print(MARK + json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
