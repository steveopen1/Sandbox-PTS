"""Computer-use client backed by the Cua stack.

Replaces the former project daemon (``cu_agent.py`` HTTP API) with the open-source Cua runtime:
the sandbox runs ``cua-spacesd`` 0.19.1 (desktop provider + cua-driver tool registry + H.264
media stream + HTML5 viewer, port 3211) and this client drives it through the official
``cua-sandbox`` Python SDK (``Sandbox.connect(url=..., token=...)``).

The public surface mirrors the previous client so the worker, planner and contracts stay
unchanged: ``screenshot``, ``act`` (click / move / type / key / scroll / wait / terminal /
exec / tool), ``execute``, ``fingerprint``, ``stop_recording``, ``recording``, ``aclose``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shlex
from typing import Any

log = logging.getLogger("cua-client")

REC_MARK = "__REC__"
TOOL_MARK = "__TOOL__"


def split_combo(combo: str) -> list[str]:
    """xdotool-style combo ("ctrl+l", "alt+F4", "Return") -> Cua keypress list."""
    parts = [p.strip() for p in str(combo).split("+") if p.strip()]
    return parts or [str(combo)]


class CuaClient:
    def __init__(self, base_url: str, token: str):
        self._url = base_url.rstrip("/")
        self._token = token
        self._sb = None
        self._lock = asyncio.Lock()

    # -- connection ------------------------------------------------------------
    async def _sandbox(self):
        if self._sb is None:
            async with self._lock:
                if self._sb is None:
                    from cua_sandbox import Sandbox

                    self._sb = await Sandbox.connect(
                        url=self._url, token=self._token, telemetry_enabled=False
                    )
        return self._sb

    async def aclose(self) -> None:
        sb, self._sb = self._sb, None
        if sb is not None:
            try:
                await sb.disconnect()
            except Exception as exc:  # pragma: no cover - best effort on teardown
                log.warning("disconnect failed: %s", exc)

    # -- meta -------------------------------------------------------------------
    async def health(self) -> dict:
        await self._sandbox()
        return {"ok": True, "backend": "cua"}

    async def fingerprint(self) -> dict:
        sb = await self._sandbox()
        code = (
            "import json,os,platform,shutil,subprocess;"
            "geo=subprocess.run(['xdotool','getdisplaygeometry'],capture_output=True,text=True).stdout.split();"
            "print(json.dumps({'backend':'cua','cua_spacesd':'0.19.1','hostname':platform.node(),"
            "'os':platform.platform(),'kernel':platform.release(),'screen':geo,"
            "'template':os.environ.get('SANDBOX_TEMPLATE'),"
            "'tools':{n:bool(shutil.which(n)) for n in ['xdotool','scrot','xterm','chromium','curl','python3','ffmpeg']}}))"
        )
        try:
            res = await sb.shell.run("python3 -c " + shlex.quote(code), timeout=20)
            return json.loads(res.stdout.strip().splitlines()[-1])
        except Exception as exc:
            log.warning("fingerprint failed: %s", exc)
            return {"backend": "cua"}

    # -- observation ------------------------------------------------------------
    async def screenshot(self) -> bytes:
        sb = await self._sandbox()
        return await sb.screenshot()

    # -- execution ----------------------------------------------------------------
    async def execute(self, cmd: str, timeout_s: float = 30.0) -> dict:
        sb = await self._sandbox()
        timeout_s = max(0.5, min(float(timeout_s), 120.0))
        try:
            res = await sb.shell.run(cmd, timeout=max(1, int(round(timeout_s))))
        except Exception as exc:
            return {"ok": False, "type": "exec", "rc": None, "stdout": "",
                    "stderr": f"{type(exc).__name__}: {exc}", "timed_out": True}
        return {"ok": bool(res.success), "type": "exec", "rc": res.returncode,
                "stdout": (res.stdout or "")[-4000:], "stderr": (res.stderr or "")[-2000:],
                "timed_out": False}

    async def act(self, actions: list[dict]) -> list[dict]:
        results: list[dict] = []
        for action in actions:
            if not isinstance(action, dict):
                results.append({"ok": False, "error": f"unsupported action: {action!r}"})
                continue
            try:
                results.append(await self._action(action))
            except Exception as exc:
                results.append({"ok": False, "type": action.get("type"),
                                "error": f"{type(exc).__name__}: {exc}"})
        return results

    async def _action(self, action: dict) -> dict:
        sb = await self._sandbox()
        kind = action.get("type")
        if kind in ("tool", "launch"):
            return await self._launch_tool(str(action.get("tool") or action.get("id") or ""), action.get("args"))
        if kind == "move":
            await sb.mouse.move(int(action["x"]), int(action["y"]))
            return {"ok": True, "type": kind}
        if kind == "click":
            if action.get("x") is None or action.get("y") is None:
                raise ValueError("click requires x and y")
            x, y = int(action["x"]), int(action["y"])
            button = str(action.get("button", "left")).lower()
            count = max(1, min(int(action.get("count", 1)), 5))
            if button == "right" and count == 1:
                await sb.mouse.right_click(x, y)
            elif count >= 2:
                await sb.mouse.double_click(x, y)
                for _ in range(count - 2):
                    await sb.mouse.click(x, y, button=button)
            else:
                await sb.mouse.click(x, y, button=button)
            return {"ok": True, "type": kind, "button": button, "count": count}
        if kind == "type":
            text = str(action.get("text", ""))
            await sb.keyboard.type(text)
            return {"ok": True, "type": kind, "chars": len(text)}
        if kind == "key":
            combo = str(action.get("combo", ""))
            await sb.keyboard.keypress(split_combo(combo))
            return {"ok": True, "type": kind, "combo": combo}
        if kind == "scroll":
            if action.get("x") is None or action.get("y") is None:
                raise ValueError("scroll requires x and y")
            x, y = int(action["x"]), int(action["y"])
            dy = int(action.get("dy", 0))
            steps = max(1, min(int(action.get("steps") or abs(dy) // 100 or 3), 20))
            # cua: positive scroll_y scrolls up, negative scrolls down (wheel notches)
            await sb.mouse.scroll(x, y, 0, -steps if dy >= 0 else steps)
            return {"ok": True, "type": kind, "steps": steps}
        if kind == "wait":
            ms = max(0, min(int(action.get("ms", 500)), 60000))
            await asyncio.sleep(ms / 1000.0)
            return {"ok": True, "type": kind, "ms": ms}
        if kind == "terminal":
            cmd = str(action.get("cmd", ""))
            title = str(action.get("title", "repro"))
            inner = (f"setsid -f xterm -T {shlex.quote(title)} -geometry 100x24+30+30 "
                     f"-e bash -lc {shlex.quote(cmd)}")
            res = await sb.shell.run(inner, timeout=15)
            return {"ok": bool(res.success), "type": kind}
        if kind == "exec":
            return await self.execute(str(action.get("cmd", "")), float(action.get("timeout_s", 30)))
        raise ValueError(f"unknown action type: {kind!r}")

    async def _launch_tool(self, tool_id: str, extra_args: list | None) -> dict:
        """Launch a catalog tool through the sandbox's cu_agent catalog helper (window wait,
        focus, singleton handling) and return its JSON result."""
        sb = await self._sandbox()
        payload = (
            "import sys,json; sys.path.insert(0,'/opt/cu'); import cu_agent; "
            "args=json.loads(sys.argv[2]) if len(sys.argv)>2 and sys.argv[2] else None; "
            f"print('{TOOL_MARK}'+json.dumps(cu_agent.launch_tool(sys.argv[1], args)))"
        )
        cmd = "python3 -c {} {} {}".format(
            shlex.quote(payload), shlex.quote(tool_id), shlex.quote(json.dumps(extra_args or []))
        )
        res = await sb.shell.run(cmd, timeout=120)
        out = res.stdout or ""
        for line in out.splitlines():
            if line.startswith(TOOL_MARK):
                try:
                    return json.loads(line[len(TOOL_MARK):])
                except Exception:
                    break
        return {"ok": False, "type": "tool", "tool": tool_id,
                "error": (res.stderr or out or "tool launcher produced no result")[-400:]}

    # -- recording ----------------------------------------------------------------
    async def start_recording(self, rec_path: str = "/evidence/recording.mp4", fps: int = 8) -> dict:
        """Start a run-scoped screen recording whose first frame is "now".

        Any recorder started at container boot (warm-pool idle) is finalized first, so the
        media file and its duration cover this run only. ``recorder.py start`` is idempotent
        while ffmpeg is alive, hence the stop-then-start sequence.
        """
        sb = await self._sandbox()
        try:
            await sb.shell.run("python3 /opt/cu/recorder.py stop", timeout=60)
        except Exception as exc:  # noqa: BLE001 - best effort: no boot recorder to stop
            log.warning("boot recorder stop failed: %s", exc)
        fps = max(1, min(int(fps or 8), 30))
        cmd = "RECORD=1 RECORD_PATH={p} RECORD_FPS={fps} python3 /opt/cu/recorder.py start".format(
            p=shlex.quote(rec_path), fps=fps)
        res = await sb.shell.run(cmd, timeout=30)
        out = ((res.stdout or "") + (res.stderr or "")).strip()
        if "recorder started" not in out:
            raise RuntimeError(f"recorder start failed: {out[-300:]}")
        return {"started": True, "path": rec_path, "fps": fps}

    async def stop_recording(self, rec_path: str | None = None) -> dict:
        sb = await self._sandbox()
        cmd = "python3 /opt/cu/recorder.py stop"
        if rec_path:
            cmd = f"RECORD_PATH={shlex.quote(rec_path)} " + cmd
        res = await sb.shell.run(cmd, timeout=60)
        for line in (res.stdout or "").splitlines():
            if line.startswith(REC_MARK):
                return json.loads(line[len(REC_MARK):])
        raise RuntimeError(f"recorder stop produced no meta: {(res.stderr or res.stdout or '')[-300:]}")

    async def recording(self, rec_path: str | None = None) -> bytes:
        sb = await self._sandbox()
        return await sb.files.read_bytes(rec_path or "/evidence/recording.mp4")
