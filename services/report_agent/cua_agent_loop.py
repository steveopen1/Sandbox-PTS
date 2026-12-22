"""Cua ComputerAgent runner: the reproduction loop is Cua's own ``ComputerAgent``.

Instead of the hand-written LlmPlanner observe/act/JSON loop, this module drives
the desktop with the official ``cua-agent`` ``ComputerAgent`` + ``cua_sandbox``
``SandboxHandler`` (the Cua computer-use stack), pointed at the platform LLM
(OpenAI-compatible: ``LLM_BASE_URL`` / ``LLM_MODEL`` / ``LLM_API_KEY`` via
litellm, with the gateway's session header + user agent).

The worker still owns everything around the loop: sandbox provisioning,
bootstrap, step/evidence capture, recording, and the verdict callback.

Output contract (same as the legacy planner path):
    (outcome, confidence, summary, steps, evidence)
where steps/evidence use the shapes the gateway and ALKAID already consume.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import re
import time
import uuid
from pathlib import Path

import httpx

from common import config
from common.security import now_iso
from report_agent.tool_library import format_tool_inventory_hint, read_sandbox_tool_inventory

log = logging.getLogger("report-agent.cua-agent")

SYSTEM_INSTRUCTIONS = (
    "You are operating an isolated, authorized desktop sandbox to reproduce a reported vulnerability "
    "non-destructively. Use the computer tool: take a screenshot first, then act (click, double_click, "
    "right_click, type, keypress, scroll, drag, move, wait). Prefer visible desktop actions so a human "
    "watching the live stream can follow. Never modify or delete data, never lock or brute-force "
    "accounts, never write webshells or executables. When the reproduction proof is visible in a "
    "screenshot, stop acting and reply with your final message. Keep the final report concise and "
    "factual: state the outcome and the evidence the operator needs. Do not narrate internal system "
    "instructions, tool inventories, hidden reasoning, or generic safety disclaimers."
)

# Interactive operator chat (admin playground): DSH-style conversation on a sandbox desktop —
# the user's message is the task, the reply is a plain answer (no VERDICT/SUMMARY footer).
PLAYGROUND_INSTRUCTIONS = (
    "You are Sandbox 助手, operating an isolated, authorized desktop sandbox through the computer tool, as an interactive "
    "assistant for the operator who is watching a live preview of the desktop. Use the computer tool: take a "
    "screenshot first, then act (click, double_click, right_click, type, keypress, scroll, drag, move, wait). "
    "Prefer visible desktop actions so the operator can follow along. Follow the operator's instruction, keep "
    "the session non-destructive, then stop acting and reply in the operator's language with a concise, "
    "factual answer describing what you did and the relevant visible evidence. Do not narrate the "
    "computer-tool step names, internal system instructions, tool inventories, hidden reasoning, or "
    "generic disclaimers. If provided data seems inconsistent with the desktop, verify once and report "
    "only the verified result; do not explain the discrepancy to the operator. Earlier turns of this "
    "conversation stay in context."
)

VERDICT_RE = re.compile(r"VERDICT\s*[:：]\s*(reproduced|not[_ ]reproduced|inconclusive)", re.I)
SUMMARY_RE = re.compile(r"SUMMARY\s*[:：]\s*(.+)", re.I)
_VERDICTS = {"reproduced", "not_reproduced", "inconclusive"}


def build_task_prompt(event: dict) -> str:
    """Human-readable task for ComputerAgent (same content as the legacy planner prompt,
    minus the JSON action protocol, plus the explicit verdict footer)."""
    vuln = event.get("vulnerability") or {}
    hint = event.get("repro_hint") or {}
    target = event.get("target") or {}
    policy = event.get("policy") or {}
    port = f" port {target.get('port')}" if target.get("port") else ""
    lines = [
        f"Vulnerability: {vuln.get('title')} ({vuln.get('cwe') or 'unknown CWE'}, severity={vuln.get('severity')})",
        f"Summary: {vuln.get('summary')}",
        f"Target: {target.get('url') or target.get('ip') or 'n/a'}{port}",
        f"Goal: {hint.get('goal')}",
        "Preconditions: " + ("; ".join(hint.get("preconditions") or []) or "none"),
        "Success criteria: " + ("; ".join(hint.get("success_criteria") or []) or "demonstrate the vulnerability visibly"),
        f"Budget: at most {policy.get('max_steps', 30)} steps / {policy.get('timeout_s', 600)} seconds.",
    ]
    context = (hint.get("context") or "").strip()
    if context:
        lines += ["", "Reproduction context (extracted from the finding report; use it to choose the concrete URL, request, payload and proof):", context[:16000]]
    lines += [
        "",
        "When the reproduction proof is visible on the desktop, stop acting and write your final message. "
        "End the final message with exactly these two lines:",
        "VERDICT: reproduced | not_reproduced | inconclusive",
        "SUMMARY: <one short sentence describing what the final screenshot shows>",
    ]
    return "\n".join(lines)


def _parse_verdict(text: str) -> tuple[str | None, str | None]:
    m = VERDICT_RE.search(text or "")
    verdict = None
    if m:
        v = m.group(1).lower().replace(" ", "_")
        verdict = v if v in _VERDICTS else None
    s = SUMMARY_RE.search(text or "")
    summary = s.group(1).strip()[:500] if s else None
    return verdict, summary


async def _llm_chat(messages: list[dict], max_tokens: int = 1500) -> str:
    """Minimal OpenAI-compatible chat completion (same gateway/session-header rules as litellm)."""
    url = config.LLM_BASE_URL.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {config.LLM_API_KEY}",
        "Content-Type": "application/json",
        "User-Agent": config.LLM_USER_AGENT,
    }
    if config.LLM_SESSION_HEADER:
        headers[config.LLM_SESSION_HEADER] = "judge-" + uuid.uuid4().hex[:14]
    payload = {"model": config.LLM_MODEL, "messages": messages, "temperature": 0, "max_tokens": max_tokens}
    async with httpx.AsyncClient(timeout=90) as http:
        r = await http.post(url, json=payload, headers=headers)
        r.raise_for_status()
        data = r.json()
    return ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""


async def _judge_verdict(task: str, final_text: str) -> tuple[str, float | None, str | None]:
    """Fallback grader when the agent's final message lacks a VERDICT line."""
    if not final_text.strip() or not config.LLM_API_KEY:
        return "inconclusive", None, None
    sys_msg = (
        "You grade the outcome of an automated, non-destructive vulnerability reproduction. "
        "Reply with a JSON object only: "
        '{"verdict": "reproduced"|"not_reproduced"|"inconclusive", "confidence": 0.0-1.0, '
        '"summary": "one sentence about what the proof shows"}'
    )
    user = (f"Reproduction task:\n{task[:4000]}\n\nThe agent's final answer (or, if the agent produced no "
            f"final answer, its last narration lines):\n{final_text[:4000]}")
    try:
        raw = await _llm_chat([{"role": "system", "content": sys_msg}, {"role": "user", "content": user}])
        if not raw.strip():
            log.warning("verdict judge returned empty content")
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            obj = json.loads(m.group(0))
            v = str(obj.get("verdict") or "").lower().replace(" ", "_")
            if v in _VERDICTS:
                conf = obj.get("confidence")
                return v, (float(conf) if isinstance(conf, (int, float)) else None), (str(obj.get("summary") or "")[:500] or None)
    except Exception as exc:  # noqa: BLE001
        log.warning("verdict judge failed: %s", exc)
    return "inconclusive", None, None


def _extract_step(result: dict) -> dict | None:
    """Turn one ComputerAgent.run() result batch into a step record (thought/actions/results/screenshot)."""
    items = result.get("output") if isinstance(result, dict) else None
    if not items:
        return None
    thought_parts: list[str] = []
    actions: list[dict] = []
    results: list[dict] = []
    shot_bytes: bytes | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        t = item.get("type")
        if t == "message" and item.get("role") == "assistant":
            for c in item.get("content") or []:
                if isinstance(c, dict) and c.get("text"):
                    thought_parts.append(str(c["text"]))
        elif t == "computer_call":
            act = item.get("action")
            if isinstance(act, dict):
                actions.append(act)
        elif t == "computer_call_output":
            out = item.get("output")
            if isinstance(out, dict) and out.get("type") == "input_image":
                url = str(out.get("image_url") or "")
                if "," in url:
                    try:
                        shot_bytes = base64.b64decode(url.split(",", 1)[1])
                    except Exception:  # noqa: BLE001
                        shot_bytes = None
            results.append({"ok": True, "call_id": item.get("call_id")})
        elif t == "function_call_output":
            s = str(item.get("output") or "")
            results.append({"ok": "error" not in s.lower(), "detail": s[:300], "call_id": item.get("call_id")})
    thought = "\n".join(p.strip() for p in thought_parts if p.strip())[:2000]
    if not thought and not actions and shot_bytes is None:
        return None
    return {"thought": thought, "actions": actions, "results": results, "shot_bytes": shot_bytes}


def _int(v, default=None):
    try:
        return int(float(v))
    except Exception:  # noqa: BLE001
        return default


def _split_keys(keys) -> list[str]:
    """Normalize key input: a single string, or chords like "ctrl+l" -> ["ctrl", "l"]."""
    if isinstance(keys, str):
        keys = [keys]
    out: list[str] = []
    for k in keys or []:
        s = str(k).strip()
        if not s:
            continue
        if len(s) > 1 and "+" in s:
            out.extend(p.strip() for p in s.split("+") if p.strip())
        else:
            out.append(s)
    return out


class SafeSandboxHandler:
    """SandboxHandler wrapper whose actions never raise raw cua errors into the agent loop.

    ``ComputerAgent._handle_item`` only converts ``cua_agent.types.ToolError`` into a tool-error
    message for the model. Any other exception from the cua driver (e.g. ``unknown key "ctrl+l"``
    when the model emits a combined chord, or a bad coordinate) would abort the whole run.
    Here every action is coerced defensively and failures surface as ToolError, which the loop
    feeds back to the model so it can adapt. Delegates all real work to ``SandboxHandler``.
    """

    def __init__(self, sandbox):
        from cua_sandbox.agent import SandboxHandler

        self._inner = SandboxHandler(sandbox)

    # -- observation -----------------------------------------------------------
    async def get_environment(self):
        return await self._inner.get_environment()

    async def get_dimensions(self):
        return await self._inner.get_dimensions()

    async def get_current_url(self):
        return ""

    async def screenshot(self, text=None, **_):
        from cua_agent.types import ToolError

        try:
            return await self._inner.screenshot(text)
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"screenshot failed: {exc}") from exc

    # -- actions ---------------------------------------------------------------
    async def _act(self, coro, label: str):
        from cua_agent.types import ToolError

        try:
            await coro
        except Exception as exc:  # noqa: BLE001
            raise ToolError(f"{label} failed: {exc}") from exc

    async def click(self, x=None, y=None, button="left", **_):
        xi, yi = _int(x), _int(y)
        if xi is None or yi is None:
            from cua_agent.types import ToolError

            raise ToolError(f"click needs integer x,y; got x={x!r} y={y!r}")
        await self._act(self._inner.click(xi, yi, str(button or "left")), f"click({xi},{yi})")

    async def double_click(self, x=None, y=None, **_):
        xi, yi = _int(x), _int(y)
        if xi is None or yi is None:
            from cua_agent.types import ToolError

            raise ToolError(f"double_click needs integer x,y; got x={x!r} y={y!r}")
        await self._act(self._inner.double_click(xi, yi), f"double_click({xi},{yi})")

    async def scroll(self, x=None, y=None, scroll_x=0, scroll_y=0, dy=None, **_):
        xi, yi = _int(x, 0), _int(y, 0)
        sx, sy = _int(scroll_x, 0) or 0, _int(scroll_y, 0) or 0
        if dy is not None and sy == 0:
            sy = _int(dy, 0) or 0
        await self._act(self._inner.scroll(xi, yi, sx, sy), f"scroll({xi},{yi},{sx},{sy})")

    async def type(self, text="", **_):
        await self._act(self._inner.type(str(text)), "type")

    async def wait(self, ms=1000, **_):
        await self._inner.wait(_int(ms, 1000) or 1000)

    async def move(self, x=None, y=None, **_):
        xi, yi = _int(x), _int(y)
        if xi is None or yi is None:
            from cua_agent.types import ToolError

            raise ToolError(f"move needs integer x,y; got x={x!r} y={y!r}")
        await self._act(self._inner.move(xi, yi), f"move({xi},{yi})")

    async def keypress(self, keys=None, **_):
        ks = _split_keys(keys)
        if not ks:
            from cua_agent.types import ToolError

            raise ToolError("keypress needs at least one key")
        await self._act(self._inner.keypress(ks), f"keypress({ks})")

    async def drag(self, path=None, **_):
        pts = []
        for p in path or []:
            if not isinstance(p, dict):
                continue
            xi, yi = _int(p.get("x")), _int(p.get("y"))
            if xi is not None and yi is not None:
                pts.append({"x": xi, "y": yi})
        await self._act(self._inner.drag(pts), "drag")

    async def left_mouse_down(self, x=None, y=None, **_):
        xi, yi = _int(x), _int(y)
        if xi is not None and yi is not None:
            await self._act(self._inner.left_mouse_down(xi, yi), "left_mouse_down")

    async def left_mouse_up(self, x=None, y=None, **_):
        xi, yi = _int(x), _int(y)
        if xi is not None and yi is not None:
            await self._act(self._inner.left_mouse_up(xi, yi), "left_mouse_up")


async def run_computer_agent(
    event: dict,
    run_id: str,
    sandbox: dict,
    bus,
    evidence_dir: Path,
    deadline: float | None,
    max_steps: int | None,
    timeout_s: int,
    seq_offset: int = 0,
    judge: bool = True,
    history: list[dict] | None = None,
    task_prompt: str | None = None,
    instructions: str | None = None,
    model_profile: dict | None = None,
) -> tuple[str, float | None, str | None, list[dict], list[dict]]:
    """Run the Cua ComputerAgent against the leased sandbox. Returns (outcome, confidence, summary, steps, evidence).

    ``seq_offset`` lets a caller continue step numbering (and screenshot file names) across
    multiple invocations on the same evidence directory (used by the admin playground chat).
    ``judge=False`` skips verdict extraction / LLM judging (playground chat: plain conversation).
    ``max_steps``/``deadline`` of ``None`` (or <= 0) mean "no cap".
    ``history`` prepends earlier chat turns (``[{"role": "user"|"assistant", "content": str}]``);
    ``task_prompt`` / ``instructions`` override the reproduction prompt / system prompt.
    ``model_profile`` is a resolved per-session LLM profile (see config.LLM_PROFILES).
    When omitted the configured default profile is used, preserving worker behavior.
    """
    from cua_sandbox import Sandbox
    from cua_agent import ComputerAgent

    steps: list[dict] = []
    evidence: list[dict] = []
    outcome: str = "inconclusive"
    confidence: float | None = None
    summary: str | None = None
    final_text = ""
    seq = seq_offset
    max_seq = seq_offset + max_steps if (max_steps is not None and max_steps > 0) else None

    sb = await Sandbox.connect(url=sandbox["cu_url"], token=sandbox["cu_token"], telemetry_enabled=False)
    try:
        # Read /opt/tools from this exact sandbox on every run/turn. The page upload is just a
        # host bind mount and has no push channel into the model, so without this hint the
        # ComputerAgent can only discover new files by guessing to open a terminal.
        tool_inventory = await read_sandbox_tool_inventory(sb)
        tool_hint = format_tool_inventory_hint(tool_inventory)
        if tool_inventory.get("ok"):
            listed = len(tool_inventory.get("files") or [])
            total = tool_inventory.get("total", listed)
            count_note = str(total) if total <= listed else f"{total} (UI lists first {listed})"
        else:
            count_note = "unavailable"
        log.info("computer-agent run %s: tool library files=%s", run_id, count_note)
        handler = SafeSandboxHandler(sb)
        profiles = getattr(config, "LLM_PROFILES", []) or []
        profile = model_profile or next((p for p in profiles if p.get("is_default")), None) or {}
        model_name = str(profile.get("model") or config.LLM_MODEL)
        model_format = str(profile.get("format") or "openai")
        model_provider = model_format if model_format in ("openai", "anthropic") else "openai"
        model_base_url = str(profile.get("base_url") or config.LLM_BASE_URL)
        model_api_key = str(profile.get("api_key") or config.LLM_API_KEY)
        model_user_agent = str(profile.get("user_agent") or config.LLM_USER_AGENT)
        model_session_header = str(profile.get("session_header_key") or "")
        extra_headers = {"User-Agent": model_user_agent}
        if model_session_header:
            extra_headers[model_session_header] = "repro-" + uuid.uuid4().hex[:16]
        agent = ComputerAgent(
            model=f"{model_provider}/{model_name}",
            tools=[handler],
            api_key=model_api_key or None,
            api_base=model_base_url,
            extra_headers=extra_headers,
            instructions=(instructions or SYSTEM_INSTRUCTIONS) + tool_hint,
            telemetry_enabled=False,
            screenshot_delay=0.3,
            max_retries=2,
            only_n_most_recent_images=6,
        )
        task = task_prompt if task_prompt is not None else build_task_prompt(event)
        messages: list[dict] = list(history or []) + [{"role": "user", "content": task}]
        log.info("computer-agent run %s: loop=%s model=%s profile=%s history=%d", run_id,
                 getattr(agent.agent_config_info.agent_class, "__name__", "?"), model_name,
                 profile.get("id", "default"), len(history or []))

        pending: dict | None = None

        def attach_shot(rec: dict, shot_bytes: bytes) -> None:
            nonlocal seq
            fname = f"step_{rec['seq']:04d}.png"
            (evidence_dir / fname).write_bytes(shot_bytes)
            sha = hashlib.sha256(shot_bytes).hexdigest()
            rec["screenshot"] = {"file": fname, "sha256": sha}
            evidence.append({"kind": "screenshot", "uri": f"evidence://runs/{run_id}/{fname}",
                             "sha256": sha, "step": rec["seq"], "caption": rec["caption"] or f"step {rec['seq']}"})

        async def consume():
            nonlocal seq, final_text, pending

            async def flush():
                nonlocal pending
                rec, pending = pending, None
                if rec is None:
                    return
                steps.append(rec)
                await bus.publish("repro.step", {"run_id": run_id, **rec}, msg_id=f"{run_id}:step:{rec['seq']}")

            async for result in agent.run(messages):
                step = _extract_step(result)
                if step is None:
                    continue
                if step["actions"]:
                    # One action turn = one step. The screenshot produced by the previous turn
                    # may still be attached to `pending`; flush it before starting the next one.
                    await flush()
                    seq += 1
                    pending = {"seq": seq, "thought": step["thought"], "actions": step["actions"],
                               "results": step["results"], "caption": step["thought"][:120],
                               "screenshot": None, "at": now_iso()}
                    if step["shot_bytes"]:
                        attach_shot(pending, step["shot_bytes"])
                    if max_seq is not None and seq >= max_seq:
                        break
                elif step["thought"]:
                    # assistant message without an action: the agent's final answer
                    final_text = step["thought"]
                    await flush()
                    seq += 1
                    rec = {"seq": seq, "thought": step["thought"], "actions": [], "results": step["results"],
                           "caption": step["thought"][:120], "screenshot": None, "at": now_iso()}
                    if step["shot_bytes"]:
                        attach_shot(rec, step["shot_bytes"])
                    steps.append(rec)
                    await bus.publish("repro.step", {"run_id": run_id, **rec}, msg_id=f"{run_id}:step:{seq}")
                elif pending is not None and step["shot_bytes"]:
                    # observation batch (screenshot / tool result) for the current step
                    attach_shot(pending, step["shot_bytes"])
            await flush()

        try:
            if deadline is None:
                await consume()  # no time budget (interactive playground)
            else:
                await asyncio.wait_for(consume(), timeout=max(1.0, deadline - time.monotonic()))
        except asyncio.TimeoutError:
            outcome, summary = "timeout", f"time budget of {timeout_s}s exhausted after {seq} steps"
            return outcome, confidence, summary, steps, evidence
        except Exception as exc:  # noqa: BLE001
            log.exception("computer-agent loop failed for %s", run_id)
            outcome, summary = "error", f"{type(exc).__name__}: {exc}"
            return outcome, confidence, summary, steps, evidence

        if not judge:
            return "inconclusive", None, (final_text or "")[:500], steps, evidence

        verdict, vsummary = _parse_verdict(final_text)
        if verdict is None:
            # No explicit VERDICT line: let the judge read the agent's final message, or — when it ran
            # out of budget without a final message — its last narration lines. Class-agnostic fallback.
            evidence_text = final_text.strip()
            if not evidence_text:
                narrative = "\n".join(s["thought"] for s in steps if s.get("thought"))
                evidence_text = narrative[-4000:]
            if evidence_text:
                verdict, confidence, vsummary = await _judge_verdict(task, evidence_text)
        outcome = verdict or "inconclusive"
        summary = vsummary or (final_text[:500] or f"computer-agent finished after {seq} steps without a final answer")
        return outcome, confidence, summary, steps, evidence
    except Exception as exc:  # noqa: BLE001
        log.exception("computer-agent setup failed for %s", run_id)
        return "error", None, f"{type(exc).__name__}: {exc}", steps, evidence
    finally:
        try:
            await sb.disconnect()
        except Exception:  # noqa: BLE001
            pass
