"""In-sandbox computer-use daemon.

Exposes a small authenticated HTTP API over the sandbox's loopback Docker network:
  GET  /health          liveness + screen geometry
  GET  /tools           one-click tool catalog (built-in + /opt/tools/catalog*.json)
  POST /screenshot      PNG of the whole desktop
  POST /actions         execute a batch of actions (incl. {"type":"tool","tool":"burpsuite"})
  POST /tools/{id}/launch  launch a catalog tool, wait for its window, focus it
  POST /exec            run a shell command and capture stdout/stderr/rc
  GET  /env             environment fingerprint (template, os, kernel, screen, tool versions)

Only reachable from containers attached to the sandbox network and only with the
per-sandbox bearer token (CU_TOKEN).
"""

import asyncio
import glob
import hashlib
import hmac
import json
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

DISPLAY = os.environ.get("DISPLAY", ":99")
TOKEN = os.environ.get("CU_TOKEN", "")
ENV = {**os.environ, "DISPLAY": DISPLAY}

BUILTIN_TOOLS = [
    {"id": "terminal", "title": "Terminal", "category": "desktop", "cmd": ["xterm"],
     "window_class": "XTerm", "window_wait_s": 15, "singleton": False},
    {"id": "chromium", "title": "Chromium", "category": "browser",
     "cmd": ["chromium", "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu", "--window-size=1280,800"],
     "window_class": "Chromium", "window_wait_s": 25, "singleton": False},
]

app = FastAPI(title="cu-agent", docs_url=None, redoc_url=None, openapi_url=None)


# --------------------------------------------------------------------------- catalog


def _catalog_paths() -> list[str]:
    paths: list[str] = []
    override = os.environ.get("CU_TOOLS_CATALOG", "").strip()
    if override:
        paths.append(override)
    paths.append("/opt/cu/catalog.json")
    paths.append("/opt/tools/catalog.json")
    paths.extend(sorted(glob.glob("/opt/tools/catalog.d/*.json")))
    return paths


def load_catalog() -> list[dict]:
    tools: list[dict] = [dict(t, builtin=True) for t in BUILTIN_TOOLS]
    seen = {t["id"] for t in tools}
    for path in _catalog_paths():
        if not path or not os.path.isfile(path):
            continue
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:
            continue
        entries = data.get("tools", []) if isinstance(data, dict) else data
        for tool in entries or []:
            if isinstance(tool, dict) and tool.get("id") and tool["id"] not in seen and tool.get("cmd"):
                tools.append(tool)
                seen.add(tool["id"])
    return tools


def find_tool(tool_id: str) -> dict | None:
    for tool in load_catalog():
        if tool.get("id") == tool_id:
            return tool
    return None


def install_desktop_entries() -> int:
    desktop = Path.home() / "Desktop"
    apps = Path.home() / ".local/share/applications"
    desktop.mkdir(parents=True, exist_ok=True)
    apps.mkdir(parents=True, exist_ok=True)
    count = 0
    for tool in load_catalog():
        cmd = tool.get("cmd")
        if not cmd:
            continue
        exec_line = " ".join(shlex.quote(str(part)) for part in [*cmd, *(tool.get("args") or [])])
        body = "\n".join([
            "[Desktop Entry]",
            "Type=Application",
            f"Name={tool.get('title') or tool['id']}",
            f"Comment={tool.get('category', '')} tool (arTex sandbox)",
            f"Exec={exec_line}",
            f"Icon={tool.get('icon', 'applications-other')}",
            "Terminal=false",
            "Categories=Network;Security;",
        ]) + "\n"
        for directory in (desktop, apps):
            path = directory / f"artex-{tool['id']}.desktop"
            try:
                path.write_text(body, encoding="utf-8")
                path.chmod(0o755)
                count += 1
            except Exception:
                pass
    return count


if len(sys.argv) > 1 and sys.argv[1] == "--install-desktop":
    print(f"installed {install_desktop_entries()} desktop entries")
    sys.exit(0)

if not TOKEN:
    raise RuntimeError("CU_TOKEN is required")


# --------------------------------------------------------------------------- auth / exec helpers


def check_auth(authorization: str = Header(default="")) -> None:
    presented = authorization[7:] if authorization.lower().startswith("bearer ") else ""
    if not presented or not hmac.compare_digest(presented, TOKEN):
        raise HTTPException(status_code=401, detail="unauthorized")


def run_sync(cmd: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=ENV)


def display_size() -> tuple[int, int]:
    try:
        out = run_sync(["xdotool", "getdisplaygeometry"]).stdout.split()
        return int(out[0]), int(out[1])
    except Exception:
        return 0, 0


def run_command(cmd: str, timeout_s: float = 30.0, cwd: str | None = None) -> dict:
    timeout_s = max(0.5, min(float(timeout_s), 120.0))
    try:
        proc = subprocess.run(["bash", "-lc", cmd], capture_output=True, text=True,
                              timeout=timeout_s, env=ENV, cwd=cwd)
        return {"ok": proc.returncode == 0, "type": "exec", "rc": proc.returncode,
                "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-2000:], "timed_out": False}
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        return {"ok": False, "type": "exec", "rc": None, "stdout": stdout[-2000:],
                "stderr": f"timed out after {timeout_s}s", "timed_out": True}


def _search_window(flag: str, pattern: str) -> str | None:
    try:
        out = run_sync(["xdotool", "search", "--onlyvisible", flag, pattern], timeout=5).stdout.split()
        return out[-1] if out else None
    except Exception:
        return None


def find_window(cls: str | None = None, name: str | None = None) -> str | None:
    if cls:
        wid = _search_window("--class", cls)
        if wid:
            return wid
    if name:
        return _search_window("--name", name)
    return None


def focus_window(wid: str) -> str:
    run_sync(["xdotool", "windowactivate", "--sync", wid], timeout=5)
    try:
        title = run_sync(["xdotool", "getwindowname", wid], timeout=5).stdout.strip()
    except Exception:
        title = ""
    return title


def launch_tool(tool_id: str, extra_args: list[str] | None = None) -> dict:
    tool = find_tool(tool_id)
    if tool is None:
        raise ValueError(f"unknown tool: {tool_id!r}")
    cmd = [str(part) for part in (tool.get("cmd") or [])]
    if not cmd:
        raise ValueError(f"tool {tool_id!r} has no command")
    cmd += [str(part) for part in (tool.get("args") or [])]
    if extra_args:
        cmd += [str(part) for part in extra_args]
    cls, name = tool.get("window_class"), tool.get("window_name")
    wid = find_window(cls, name) if (cls or name) else None
    if wid and tool.get("singleton", True):
        title = focus_window(wid)
        return {"ok": True, "type": "tool", "tool": tool_id, "window": wid, "title": title, "already_running": True}

    env = {**ENV, **{str(k): str(v) for k, v in (tool.get("env") or {}).items()}}
    log_path = f"/tmp/cu-tool-{tool_id}.log"
    log_file = open(log_path, "wb")
    proc = subprocess.Popen(cmd, env=env, stdout=log_file, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, start_new_session=True,
                            cwd=tool.get("cwd") or os.path.expanduser("~"))
    wait_s = float(tool.get("window_wait_s", 20))
    deadline = time.time() + wait_s
    wid = None
    while time.time() < deadline:
        if cls or name:
            wid = find_window(cls, name)
            if wid:
                break
        if proc.poll() is not None:
            break
        time.sleep(0.3)
    if wid:
        title = focus_window(wid)
        return {"ok": True, "type": "tool", "tool": tool_id, "pid": proc.pid, "window": wid, "title": title}
    if proc.poll() is None:
        return {"ok": True, "type": "tool", "tool": tool_id, "pid": proc.pid, "window": None,
                "note": "process running, no matching window yet"}
    tail = ""
    try:
        tail = Path(log_path).read_text(errors="replace")[-600:]
    except Exception:
        pass
    return {"ok": False, "type": "tool", "tool": tool_id, "pid": proc.pid, "window": None,
            "error": f"process exited rc={proc.returncode}", "output_tail": tail}


def execute_action(action: dict) -> dict:
    kind = action.get("type")
    if kind in ("tool", "launch"):
        return launch_tool(str(action.get("tool", "")), action.get("args"))
    if kind == "move":
        run_sync(["xdotool", "mousemove", str(int(action["x"])), str(int(action["y"]))])
        return {"ok": True, "type": kind}
    if kind == "click":
        if action.get("x") is not None and action.get("y") is not None:
            run_sync(["xdotool", "mousemove", str(int(action["x"])), str(int(action["y"]))])
        button = {"left": "1", "middle": "2", "right": "3"}.get(str(action.get("button", "left")), "1")
        count = max(1, min(int(action.get("count", 1)), 5))
        run_sync(["xdotool", "click", "--repeat", str(count), "--delay", "80", button])
        return {"ok": True, "type": kind, "button": button, "count": count}
    if kind == "type":
        text = str(action.get("text", ""))
        run_sync(["xdotool", "type", "--delay", str(int(action.get("delay_ms", 20))), "--", text], timeout=60)
        return {"ok": True, "type": kind, "chars": len(text)}
    if kind == "key":
        combo = str(action.get("combo", ""))
        run_sync(["xdotool", "key", "--clearmodifiers", combo])
        return {"ok": True, "type": kind, "combo": combo}
    if kind == "scroll":
        if action.get("x") is not None and action.get("y") is not None:
            run_sync(["xdotool", "mousemove", str(int(action["x"])), str(int(action["y"]))])
        dy = int(action.get("dy", 0))
        steps = max(1, min(int(action.get("steps") or abs(dy) // 100 or 3), 20))
        button = "5" if dy >= 0 else "4"
        run_sync(["xdotool", "click", "--repeat", str(steps), "--delay", "40", button])
        return {"ok": True, "type": kind, "button": button, "steps": steps}
    if kind == "terminal":
        cmd = str(action.get("cmd", ""))
        title = str(action.get("title", "repro"))
        proc = subprocess.Popen(
            ["xterm", "-T", title, "-geometry", "100x24+30+30", "-e", "bash", "-lc", cmd],
            env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
        )
        return {"ok": True, "type": kind, "pid": proc.pid}
    if kind == "exec":
        return run_command(str(action.get("cmd", "")), float(action.get("timeout_s", 30)), action.get("cwd"))
    raise ValueError(f"unknown action type: {kind!r}")


class ActionBatch(BaseModel):
    actions: list[Any] = Field(default_factory=list)


class ExecRequest(BaseModel):
    cmd: str
    timeout_s: float = 30.0
    cwd: str | None = None


class LaunchRequest(BaseModel):
    args: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- screen recording
# Every sandbox records its whole desktop session to RECORD_PATH (H.264 MP4, faststart so it
# is seekable/streamable right after finalization). Recording starts with cu_agent and is
# finalized on POST /recording/stop, which the worker calls before tearing the sandbox down.

RECORD_ENABLED = os.environ.get("RECORD", "1").strip().lower() not in ("0", "false", "off", "no", "")
RECORD_FPS = max(1, min(int(os.environ.get("RECORD_FPS", "8")), 30))
RECORD_PATH = os.environ.get("RECORD_PATH", "/evidence/recording.mp4")
RECORDER: dict[str, Any] = {"proc": None, "started_at": None, "error": None}


def start_recording() -> None:
    if not RECORD_ENABLED:
        RECORDER["error"] = "recording disabled by RECORD=0"
        return
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        RECORDER["error"] = "ffmpeg is not installed in this template"
        return
    width, height = display_size()
    if width <= 0 or height <= 0:
        RECORDER["error"] = "display not ready"
        return
    Path(RECORD_PATH).parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "x11grab", "-draw_mouse", "1", "-video_size", f"{width}x{height}",
        "-framerate", str(RECORD_FPS), "-i", DISPLAY,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
        "-g", str(RECORD_FPS * 2), "-movflags", "+faststart", RECORD_PATH,
    ]
    log_file = open("/tmp/cu-recorder.log", "ab")
    RECORDER["proc"] = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log_file,
                                        stderr=subprocess.STDOUT, env=ENV)
    RECORDER["started_at"] = time.time()
    RECORDER["error"] = None


def _recording_duration(path: Path) -> float | None:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=20,
        )
        return round(float(proc.stdout.strip()), 2) if proc.stdout.strip() else None
    except Exception:
        return None


def recording_meta() -> dict:
    path = Path(RECORD_PATH)
    proc = RECORDER.get("proc")
    running = bool(proc is not None and proc.poll() is None)
    meta: dict[str, Any] = {
        "enabled": RECORD_ENABLED, "file": path.name, "running": running, "fps": RECORD_FPS,
        "bytes": path.stat().st_size if path.is_file() else 0, "error": RECORDER.get("error"),
    }
    if RECORDER.get("started_at"):
        meta["wall_s"] = round(time.time() - RECORDER["started_at"], 1)
    if meta["bytes"] > 0 and not running:
        data = path.read_bytes()
        meta.update({"sha256": hashlib.sha256(data).hexdigest(), "duration_s": _recording_duration(path),
                     "finalized": True})
    return meta


def stop_recording() -> dict:
    proc = RECORDER.get("proc")
    if proc is not None and proc.poll() is None:
        proc.send_signal(signal.SIGINT)
        try:
            proc.wait(timeout=25)
        except Exception:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
    return recording_meta()


# --------------------------------------------------------------------------- endpoints


@app.get("/health")
def health(_: None = Depends(check_auth)) -> dict:
    width, height = display_size()
    return {
        "ok": width > 0 and height > 0,
        "screen": {"width": width, "height": height},
        "display": DISPLAY,
        "hostname": socket.gethostname(),
        "template": os.environ.get("SANDBOX_TEMPLATE"),
        "run_id": os.environ.get("RUN_ID"),
    }


@app.get("/tools")
def list_tools(_: None = Depends(check_auth)) -> dict:
    return {"tools": load_catalog()}


@app.post("/tools/{tool_id}/launch")
async def launch_tool_endpoint(tool_id: str, body: LaunchRequest | None = None, _: None = Depends(check_auth)) -> dict:
    try:
        return await asyncio.to_thread(launch_tool, tool_id, body.args if body else None)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/screenshot")
def screenshot(_: None = Depends(check_auth)) -> Response:
    fd, path = tempfile.mkstemp(suffix=".png", prefix="cu-shot-")
    os.close(fd)
    try:
        proc = run_sync(["scrot", "-o", path], timeout=15)
        if proc.returncode != 0 or not os.path.getsize(path):
            raise HTTPException(status_code=500, detail=f"scrot failed: {proc.stderr.strip()[:200]}")
        data = Path(path).read_bytes()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    return Response(content=data, media_type="image/png",
                    headers={"X-Sha256": hashlib.sha256(data).hexdigest()})


@app.post("/actions")
async def do_actions(body: ActionBatch, _: None = Depends(check_auth)) -> dict:
    results = []
    for action in body.actions:
        if not isinstance(action, dict):
            results.append({"ok": False, "error": "action must be an object"})
            continue
        try:
            if action.get("type") == "wait":
                ms = max(0, min(int(action.get("ms", 0)), 30000))
                await asyncio.sleep(ms / 1000.0)
                results.append({"ok": True, "type": "wait", "ms": ms})
            else:
                results.append(await asyncio.to_thread(execute_action, action))
        except Exception as exc:
            results.append({"ok": False, "type": action.get("type"), "error": f"{type(exc).__name__}: {exc}"})
    return {"results": results}


@app.post("/exec")
async def exec_endpoint(body: ExecRequest, _: None = Depends(check_auth)) -> dict:
    return await asyncio.to_thread(run_command, body.cmd, body.timeout_s, body.cwd)


@app.get("/recording/meta")
def recording_meta_endpoint(_: None = Depends(check_auth)) -> dict:
    return recording_meta()


@app.post("/recording/stop")
async def recording_stop_endpoint(_: None = Depends(check_auth)) -> dict:
    return await asyncio.to_thread(stop_recording)


@app.get("/recording")
def recording_file_endpoint(_: None = Depends(check_auth)) -> FileResponse:
    path = Path(RECORD_PATH)
    if not path.is_file() or path.stat().st_size == 0:
        raise HTTPException(status_code=404, detail="no recording available")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


def _tool_version(tool: str) -> str | None:
    if not shutil.which(tool):
        return None
    try:
        proc = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=5, env=ENV)
        lines = (proc.stdout or proc.stderr).strip().splitlines()
        return lines[0][:120] if lines else None
    except Exception:
        return None


@app.get("/env")
def env_fingerprint(_: None = Depends(check_auth)) -> dict:
    width, height = display_size()
    os_name = ""
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip().strip('"')
    except Exception:
        pass
    tools = {name: version for name in ["xdotool", "scrot", "xterm", "chromium", "curl", "python3", "ffmpeg",
                                        "burpsuite", "sqlmap", "nmap", "msfconsole"]
             if (version := _tool_version(name))}
    catalog = [t["id"] for t in load_catalog()]
    base = {"template": os.environ.get("SANDBOX_TEMPLATE"), "os": os_name,
            "kernel": os.uname().release, "screen": {"width": width, "height": height}, "tools": tools,
            "catalog": catalog}
    fingerprint = hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest()[:16]
    return {"hostname": socket.gethostname(), "run_id": os.environ.get("RUN_ID"), "display": DISPLAY,
            **base, "fingerprint": fingerprint}


if __name__ == "__main__":
    import uvicorn

    start_recording()
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("CU_PORT", "8765")), log_level="warning")
