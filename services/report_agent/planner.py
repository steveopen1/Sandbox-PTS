"""Planners for the Report Agent.

``ScriptedPlanner`` replays ``repro_hint.candidate_steps`` deterministically
(used by the demo and the smoke test).
``LlmPlanner`` drives an OpenAI-compatible vision chat model (e.g. DeepSeek)
through the observe -> decide -> act loop, one JSON decision per screenshot.
"""

import base64
import io
import json
import logging
import re
import uuid
from dataclasses import dataclass, field

import httpx
from PIL import Image

from common import config

log = logging.getLogger("planner")

META_KEYS = {"thought", "caption", "intent", "verdict", "confidence", "summary", "done"}

SYSTEM_PROMPT = """You are Report Agent. You operate a Linux desktop inside an isolated sandbox through a computer-use API in order to reproduce a reported vulnerability and collect visual evidence that a human can review.

At each turn you receive a screenshot of the desktop plus a short history. Reply with ONE JSON object and nothing else:
{"thought": "<one short sentence>", "actions": [ ...0-3 actions... ], "done": false}

When the reproduction is finished, reply:
{"thought": "...", "actions": [], "done": true, "verdict": "reproduced" | "not_reproduced" | "inconclusive", "confidence": <0..1>, "summary": "<what the evidence shows>"}

Actions (coordinates are pixels from the top-left of the screenshot):
- {"type": "click", "x": <int>, "y": <int>, "button": "left"|"right"|"middle", "count": 1}
- {"type": "move", "x": <int>, "y": <int>}
- {"type": "type", "text": "<text to type>"}
- {"type": "key", "combo": "ctrl+l" | "Return" | "alt+F4" | ...}   (xdotool key syntax)
- {"type": "scroll", "x": <int>, "y": <int>, "dy": <int>}          (dy > 0 scrolls down)
- {"type": "wait", "ms": <int>}
- {"type": "terminal", "cmd": "<shell command>"}                    (opens a visible xterm running the command)
- {"type": "tool", "tool": "chromium" | "terminal" | "burpsuite" | "sqlmap" | "zaproxy" | "wireshark" | "nmap-terminal" | ...}  (launch a desktop tool from the catalog and focus its window)
- {"type": "exec", "cmd": "<shell command>"}                        (runs headless; stdout/stderr come back in the result)

Rules:
- Take small steps and verify each effect on the next screenshot before continuing.
- Prefer actions that are visible on screen so that a human watching the stream can follow the reproduction.
- Stay within the stated target scope. Never attack other hosts, never run destructive or persistence commands, never touch files outside the sandbox."""


@dataclass
class Decision:
    actions: list[dict] = field(default_factory=list)
    thought: str | None = None
    caption: str | None = None
    done: bool = False
    verdict: str | None = None
    confidence: float | None = None
    summary: str | None = None


class Planner:
    needs_image = False

    async def decide(self, screenshot_png: bytes, steps: list[dict], remaining_steps: int, remaining_s: float) -> Decision:
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


class ScriptedPlanner(Planner):
    """Replays a fixed list of computer-use actions; each item may carry meta keys."""

    def __init__(self, step_defs: list):
        self._items = list(step_defs)
        self._idx = 0

    async def decide(self, screenshot_png, steps, remaining_steps, remaining_s) -> Decision:
        if remaining_s <= 0:
            return Decision(done=True, verdict="timeout", summary="time budget exhausted")
        if self._idx >= len(self._items) or remaining_steps <= 0:
            return Decision(done=True, verdict="inconclusive", summary="scripted steps exhausted without a verdict")
        item = self._items[self._idx]
        self._idx += 1
        if isinstance(item, str):
            item = {"type": "exec", "cmd": item}
        if not isinstance(item, dict):
            return Decision(done=True, verdict="inconclusive", summary=f"unsupported scripted step: {item!r}")
        done = bool(item.get("done")) or item.get("type") == "done"
        action = {k: v for k, v in item.items() if k not in META_KEYS}
        if done or not action or action.get("type") == "screenshot":
            actions = []
        else:
            actions = [action]
        return Decision(
            actions=actions,
            thought=item.get("thought") or item.get("intent"),
            caption=item.get("caption"),
            done=done,
            verdict=(item.get("verdict") or "inconclusive") if done else None,
            confidence=item.get("confidence") if done else None,
            summary=item.get("summary") if done else None,
        )


class LlmPlanner(Planner):
    """OpenAI-compatible vision chat model performing one decision per screenshot."""

    needs_image = True

    def __init__(self, event: dict, base_url: str, api_key: str, model: str):
        self._event = event
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._model = model
        self._session_id = uuid.uuid4().hex
        headers = {"User-Agent": config.LLM_USER_AGENT}
        if config.LLM_SESSION_HEADER:
            headers[config.LLM_SESSION_HEADER] = f"artex-repro-{self._session_id}"
        self._headers = headers
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=10.0), headers=headers)
        self._messages: list[dict] | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    # -- prompt construction -------------------------------------------------
    def _task_text(self) -> str:
        ev = self._event
        vuln = ev.get("vulnerability") or {}
        target = ev.get("target") or {}
        hint = ev.get("repro_hint") or {}
        policy = ev.get("policy") or {}
        port = f" port {target.get('port')}" if target.get("port") else ""
        context = (hint.get("context") or "").strip()
        lines = [
            "Reproduce the following reported vulnerability inside the provided Linux desktop sandbox and collect visual evidence.",
            f"Vulnerability: {vuln.get('title')} ({vuln.get('cwe') or 'unknown CWE'}, severity={vuln.get('severity')})",
            f"Summary: {vuln.get('summary')}",
            f"Target: {target.get('url') or target.get('ip') or 'n/a'}{port}",
            f"Goal: {hint.get('goal')}",
            "Preconditions: " + ("; ".join(hint.get("preconditions") or []) or "none"),
            "Success criteria: " + ("; ".join(hint.get("success_criteria") or []) or "None specified; demonstrate the vulnerability visibly."),
            f"Budget: at most {policy.get('max_steps', 30)} steps / {policy.get('timeout_s', 600)} seconds.",
            "Available desktop tools: Chromium, Firefox, Burp Suite and a terminal (xterm) are installed on the Kali desktop. "
            "Prefer visible desktop actions (launch tools via {\"type\":\"tool\",\"tool\":\"chromium\"|\"burpsuite\"|\"terminal\"}, or open an xterm) "
            "so a live viewer can follow; use {\"type\":\"exec\"} only for quick lookups that do not need to be visible.",
        ]
        if context:
            lines.append("")
            lines.append("Reproduction context (extracted from the finding report; use it to choose the concrete URL, request, payload and proof):")
            lines.append(context[:16000])
        return "\n".join(lines)

    def _init_messages(self) -> list[dict]:
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": self._task_text() + "\n\nStart by looking at the first screenshot."},
        ]

    # -- helpers ---------------------------------------------------------------
    @staticmethod
    def _image_url(png: bytes) -> str:
        return "data:image/png;base64," + base64.b64encode(png).decode("ascii")

    @staticmethod
    def _shrink(png: bytes, max_width: int) -> bytes:
        try:
            image = Image.open(io.BytesIO(png))
            if image.width > max_width:
                height = int(image.height * max_width / image.width)
                image = image.resize((max_width, height))
                buf = io.BytesIO()
                image.save(buf, format="PNG")
                return buf.getvalue()
        except Exception:
            pass
        return png

    @staticmethod
    def _extract_json(text: str) -> dict | None:
        text = text.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text)
        try:
            obj = json.loads(text)
        except Exception:
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end <= start:
                return None
            try:
                obj = json.loads(text[start:end + 1])
            except Exception:
                return None
        return obj if isinstance(obj, dict) else None

    def _parse(self, content: str) -> Decision | None:
        obj = self._extract_json(content)
        if obj is None:
            return None
        raw_actions = obj.get("actions") or []
        actions = []
        if isinstance(raw_actions, list):
            actions = [a for a in raw_actions if isinstance(a, dict) and a.get("type")][:5]
        confidence = obj.get("confidence")
        try:
            confidence = float(confidence) if confidence is not None else None
        except Exception:
            confidence = None
        return Decision(
            actions=actions,
            thought=obj.get("thought"),
            caption=obj.get("caption"),
            done=bool(obj.get("done")),
            verdict=obj.get("verdict"),
            confidence=confidence,
            summary=obj.get("summary"),
        )

    def _trim(self) -> None:
        keep = max(2, config.LLM_HISTORY_IMAGES) * 2
        if len(self._messages) > 2 + keep:
            self._messages = self._messages[:2] + self._messages[-keep:]

    async def _complete(self) -> str:
        payload = {"model": self._model, "messages": self._messages, "temperature": 0.1, "stream": False}
        if config.LLM_MAX_TOKENS > 0:
            payload["max_tokens"] = config.LLM_MAX_TOKENS
        resp = await self._http.post(self._url, json=payload, headers={"Authorization": f"Bearer {self._api_key}"})
        resp.raise_for_status()
        data = resp.json()
        return (data["choices"][0]["message"].get("content") or "").strip()

    # -- main entry --------------------------------------------------------------
    async def decide(self, screenshot_png, steps, remaining_steps, remaining_s) -> Decision:
        if self._messages is None:
            self._messages = self._init_messages()
        png = self._shrink(screenshot_png, config.LLM_IMAGE_MAX_WIDTH)
        last_actions = steps[-1]["actions"] if steps else []
        text = (f"Screenshot after step {len(steps)} (last actions: {json.dumps(last_actions, ensure_ascii=False)[:400]}). "
                f"Steps remaining: {remaining_steps}, seconds remaining: {int(remaining_s)}. Decide the next actions.")
        self._messages.append({
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": self._image_url(png)}},
            ],
        })
        for _ in range(2):
            content = await self._complete()
            decision = self._parse(content)
            if decision is not None:
                self._messages.append({"role": "assistant", "content": content})
                self._trim()
                return decision
            self._messages.append({"role": "user", "content": "Your previous reply was not a valid JSON object. Reply with the JSON object only."})
        return Decision(done=True, verdict="inconclusive", summary="LLM planner failed to return valid JSON")
