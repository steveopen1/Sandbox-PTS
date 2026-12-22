"""Report Agent worker.

Consumes ``vuln.found`` from JetStream, leases an isolated sandbox from the
sandbox service, drives the desktop through the computer-use API, publishes
``repro.step`` / ``repro.status`` events while it works, and finishes with a
single ``repro.result`` event that the gateway persists and delivers back to
Artex as a signed callback.
"""

import asyncio
import hashlib
import json
import logging
import shlex
import time
import uuid
from pathlib import Path

import httpx
import nats

from common import config
from common.bus import Bus
from common.security import now_iso
from report_agent.cua_agent_loop import run_computer_agent
from report_agent.cua_client import CuaClient
from report_agent.cu_client import CuClient
from report_agent.planner import LlmPlanner, Planner, ScriptedPlanner

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("report-agent")


def build_cu(sandbox: dict):
    """CU backend: ``cua`` = official cua-sandbox SDK against cua-spacesd in the sandbox,
    ``http`` = legacy project daemon (cu_agent.py)."""
    if config.CU_BACKEND == "cua":
        return CuaClient(sandbox["cu_url"], sandbox["cu_token"])
    return CuClient(sandbox["cu_url"], sandbox["cu_token"])


# --------------------------------------------------------------------------- helpers


def build_planner(event: dict) -> Planner:
    hint = event.get("repro_hint") or {}
    scripted = hint.get("candidate_steps") or []
    mode = config.PLANNER
    if mode == "scripted" or (mode == "auto" and scripted):
        return ScriptedPlanner(scripted)
    if not config.LLM_API_KEY:
        raise RuntimeError("LLM planner selected but LLM_API_KEY is empty")
    return LlmPlanner(event, config.LLM_BASE_URL, config.LLM_API_KEY, config.LLM_MODEL)


async def apply_bootstrap(cu, event: dict, run_id: str) -> list[dict]:
    """Optional sandbox-side setup executed once, before the observe/act loop starts.

    ``event.bootstrap`` is used when the reported target cannot be reached from the isolated
    sandbox (no egress) or must not be touched at all: the event ships a small local replica of
    the vulnerable endpoint as ``files`` (base64) plus the ``commands`` that start it.

    Keys: ``files`` [{path, content_b64}], ``commands`` [shell string, must detach with
    ``setsid -f``], ``command_timeout_s`` (default 30), ``ready_cmd`` (polled until rc 0),
    ``ready_timeout_s`` (default 15).
    """
    boot = event.get("bootstrap") or {}
    files = boot.get("files") or []
    commands = boot.get("commands") or []
    ready_cmd = boot.get("ready_cmd")
    results: list[dict] = []
    if not files and not commands and not ready_cmd:
        return results
    for item in files:
        path = str(item.get("path") or "")
        b64 = str(item.get("content_b64") or "")
        if not path or not b64:
            continue
        writer = (
            "import base64,pathlib; p=pathlib.Path(%r); p.parent.mkdir(parents=True,exist_ok=True); "
            "p.write_bytes(base64.b64decode(%r))" % (path, b64)
        )
        res = await cu.execute("python3 -c " + shlex.quote(writer), 30)
        results.append({"kind": "file", "path": path, "ok": res.get("ok"), "rc": res.get("rc")})
        if not res.get("ok"):
            raise RuntimeError(f"bootstrap file {path} failed: {(res.get('stderr') or '')[-300:]}")
    for cmd in commands:
        res = await cu.execute(str(cmd), float(boot.get("command_timeout_s") or 30))
        results.append({"kind": "command", "cmd": str(cmd)[:200], "ok": res.get("ok"), "rc": res.get("rc")})
        if not res.get("ok"):
            raise RuntimeError(
                f"bootstrap command failed (rc={res.get('rc')}): {str(cmd)[:160]} "
                f"{(res.get('stderr') or '')[-300:]}"
            )
    if ready_cmd:
        wait_s = float(boot.get("ready_timeout_s") or 15)
        t0, last = time.monotonic(), None
        while time.monotonic() - t0 < wait_s:
            last = await cu.execute(str(ready_cmd), 15)
            if last.get("ok"):
                break
            await asyncio.sleep(0.5)
        results.append({"kind": "ready", "ok": bool(last and last.get("ok")), "rc": last.get("rc") if last else None})
        if not last or not last.get("ok"):
            raise RuntimeError(
                f"bootstrap ready_cmd did not succeed within {wait_s:.0f}s: rc={last.get('rc') if last else None} "
                f"{(last.get('stderr') or '')[-300:] if last else ''}"
            )
    log.info("bootstrap applied for %s: %d file(s), %d command(s)", run_id, len(files), len(commands))
    return results


def build_result(event: dict, run_id: str, outcome: str, confidence: float | None, summary: str | None,
                 steps: list[dict], evidence: list[dict], env: dict, started_at: str, started_mono: float,
                 recording: dict | None = None) -> dict:
    commands = [
        action["cmd"]
        for step in steps
        for action in step.get("actions", [])
        if isinstance(action, dict) and action.get("type") in ("exec", "terminal") and action.get("cmd")
    ]
    return {
        "schema": "artex.repro.completed/v1",
        "event_id": str(uuid.uuid4()),
        "run_id": run_id,
        "vuln_event_id": event.get("event_id"),
        "trace_id": event.get("trace_id"),
        "status": outcome,
        "confidence": confidence,
        "summary": summary,
        "steps": steps,
        "evidence": evidence,
        "artifacts": {"recording": recording},
        "poc": {"script_ref": None, "commands": commands},
        "env": env,
        "timing": {
            "started_at": started_at,
            "ended_at": now_iso(),
            "steps": len(steps),
            "elapsed_s": round(time.monotonic() - started_mono, 1),
        },
        "limitations": [] if outcome == "reproduced" else [
            "Automated reproduction did not reach a verified verdict; human review recommended."
        ],
    }


async def create_sandbox(http: httpx.AsyncClient, run_id: str, policy: dict, timeout_s: int,
                         owner: str = "") -> dict:
    resp = await http.post(
        f"{config.SANDBOX_SERVICE_URL}/sandboxes",
        headers={"X-Internal-Token": config.INTERNAL_TOKEN},
        json={
            "run_id": run_id,
            "template": policy.get("template") or config.SANDBOX_TEMPLATE,
            "ttl_s": max(900, timeout_s + 300),
            "egress_allow": policy.get("allow_egress") or [],
            "owner": (owner or str(policy.get("owner") or ""))[:64],
            "env": {
                # Recording is owned by the worker: it starts a run-scoped recorder right after
                # the sandbox is claimed (see _start_run_recording), never at container boot —
                # warm-pool containers can idle for many minutes and must not record that time.
                "RECORD": "0",
                "RECORD_FPS": str(max(1, min(int(policy.get("record_fps") or 8), 30))),
            },
        },
    )
    resp.raise_for_status()
    return resp.json()


async def release_sandbox(http: httpx.AsyncClient, sandbox_id: str, keep_s: int) -> None:
    headers = {"X-Internal-Token": config.INTERNAL_TOKEN}
    try:
        if keep_s and keep_s > 0:
            await http.post(
                f"{config.SANDBOX_SERVICE_URL}/sandboxes/{sandbox_id}/renew",
                json={"ttl_s": int(keep_s)}, headers=headers,
            )
        else:
            await http.delete(f"{config.SANDBOX_SERVICE_URL}/sandboxes/{sandbox_id}", headers=headers)
    except Exception as exc:
        log.warning("sandbox cleanup failed for %s: %s", sandbox_id, exc)


async def stop_and_fetch_recording(cu, run_id: str, evidence_dir: Path, evidence: list[dict],
                                   rec_path: str | None = None) -> dict | None:
    """Finalize the in-sandbox screen recording, copy it into the shared evidence volume and
    return an artifact descriptor (also appended to ``evidence``).

    ``rec_path`` is the run-scoped recording file started by ``start_recording`` (defaults to
    the legacy fixed path when the client/planner does not manage run-scoped recording).
    """
    try:
        meta = await cu.stop_recording(rec_path)
    except Exception as exc:
        log.warning("recording stop failed for %s: %s", run_id, exc)
        return None
    if not meta or int(meta.get("bytes") or 0) <= 0:
        log.warning("no recording produced for %s: %s", run_id, meta)
        return None
    try:
        data = await cu.recording(rec_path)
    except Exception as exc:
        log.warning("recording download failed for %s: %s", run_id, exc)
        return None
    filename = "recording.mp4"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    (evidence_dir / filename).write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    artifact = {
        "kind": "recording", "file": filename, "uri": f"evidence://runs/{run_id}/{filename}",
        "mime": "video/mp4", "sha256": sha, "bytes": len(data),
        "duration_s": meta.get("duration_s"), "fps": meta.get("fps"), "wall_s": meta.get("wall_s"),
    }
    evidence.append({"kind": "recording", "uri": artifact["uri"], "sha256": sha,
                     "caption": "full-desktop screen recording of the reproduction run"})
    return artifact


# --------------------------------------------------------------------------- run


async def _start_run_recording(cu, run_id: str, policy: dict) -> str | None:
    """Start a run-scoped screen recording on the freshly claimed sandbox.

    Returns the in-sandbox recording path, or None when recording is disabled by policy, the
    client cannot start recordings (legacy HTTP client: fixed path is finalized by
    ``stop_and_fetch_recording`` as before), or the start failed (the run continues without a
    recording rather than failing)."""
    if not bool(policy.get("record", True)):
        return None
    if not hasattr(cu, "start_recording"):
        return None
    rec_path = f"/evidence/run-{run_id}.mp4"
    try:
        await cu.start_recording(rec_path, fps=int(policy.get("record_fps") or 8))
    except Exception as exc:  # noqa: BLE001
        log.warning("run-scoped recording start failed for %s: %s", run_id, exc)
        return None
    log.info("run-scoped recording started for %s at %s", run_id, rec_path)
    return rec_path


async def process_event(bus: Bus, event: dict) -> None:
    run_id = event.get("run_id")
    if not run_id:
        log.warning("vuln.found without run_id ignored")
        return
    policy = event.get("policy") or {}
    timeout_s = int(policy.get("timeout_s") or 600)
    max_steps = int(policy.get("max_steps") or 30)
    keep_s = int(policy.get("keep_sandbox_s") or 0)
    started_at, started_mono = now_iso(), time.monotonic()

    async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0)) as http:
        # Idempotency gate: only the first delivery of a queued run gets to work.
        resp = await http.get(f"{config.GATEWAY_URL}/internal/runs/{run_id}",
                              headers={"X-Internal-Token": config.INTERNAL_TOKEN})
        if resp.status_code == 404:
            log.warning("run %s unknown to gateway; skipping", run_id)
            return
        resp.raise_for_status()
        state = resp.json()
        if state.get("status") not in ("received", "queued"):
            log.info("run %s already in status %s; skipping duplicate delivery", run_id, state.get("status"))
            return

        try:
            sandbox = await create_sandbox(http, run_id, policy, timeout_s,
                                       owner=str(event.get("trace_id") or ""))
        except Exception as exc:
            log.exception("sandbox provisioning failed for %s", run_id)
            result = build_result(event, run_id, "error", None, f"sandbox provisioning failed: {exc}",
                                  [], [], {}, started_at, started_mono)
            await bus.publish("repro.result", result, msg_id=f"{run_id}:result")
            return

        sandbox_id = sandbox["sandbox_id"]
        await bus.publish(
            "repro.status",
            {"run_id": run_id, "phase": "provisioning",
             "sandbox": {"id": sandbox_id, "vnc_host": sandbox["vnc_host"], "vnc_port": sandbox["vnc_port"]}},
            msg_id=f"{run_id}:status:provisioning",
        )

        cu = build_cu(sandbox)
        record_on = bool(policy.get("record", True))
        rec_path = await _start_run_recording(cu, run_id, policy)
        planner: Planner | None = None
        steps: list[dict] = []
        evidence: list[dict] = []
        recording: dict | None = None
        outcome, confidence, summary, env = "error", None, None, {}
        seq = 0
        deadline = started_mono + timeout_s
        evidence_dir = Path(config.EVIDENCE_DIR) / run_id
        evidence_dir.mkdir(parents=True, exist_ok=True)

        try:
            boot_results = await apply_bootstrap(cu, event, run_id)
            await bus.publish("repro.status", {"run_id": run_id, "phase": "reproducing"},
                              msg_id=f"{run_id}:status:reproducing")

            if config.PLANNER == "computer_agent":
                # Cua's own ComputerAgent loop (cua-agent + SandboxHandler) on the same sandbox.
                outcome, confidence, summary, steps, evidence = await run_computer_agent(
                    event, run_id, sandbox, bus, evidence_dir, deadline, max_steps, timeout_s)
            else:
                planner = build_planner(event)
                while True:
                    remaining_s = deadline - time.monotonic()
                    if remaining_s <= 0:
                        outcome, summary = "timeout", f"time budget of {timeout_s}s exhausted after {seq} steps"
                        break
                    shot = await cu.screenshot()
                    if not shot:
                        raise RuntimeError("sandbox returned an empty screenshot")
                    filename = f"step_{seq + 1:04d}.png"
                    (evidence_dir / filename).write_bytes(shot)
                    shot_sha = hashlib.sha256(shot).hexdigest()

                    decision = await planner.decide(shot, steps, max_steps - seq, remaining_s)
                    results = await cu.act(decision.actions) if decision.actions else []
                    seq += 1

                    record = {
                        "seq": seq,
                        "thought": decision.thought,
                        "actions": decision.actions,
                        "results": results,
                        "caption": decision.caption,
                        "screenshot": {"file": filename, "sha256": shot_sha},
                        "at": now_iso(),
                    }
                    steps.append(record)
                    evidence.append({"kind": "screenshot", "uri": f"evidence://runs/{run_id}/{filename}",
                                     "sha256": shot_sha, "step": seq, "caption": decision.caption})
                    await bus.publish("repro.step", {"run_id": run_id, **record}, msg_id=f"{run_id}:step:{seq}")

                    if decision.done:
                        outcome = decision.verdict or "inconclusive"
                        confidence = decision.confidence
                        summary = decision.summary
                        break
                    if seq >= max_steps:
                        outcome, summary = "inconclusive", f"step budget of {max_steps} exhausted without a verdict"
                        break

            await bus.publish("repro.status", {"run_id": run_id, "phase": "reporting"},
                              msg_id=f"{run_id}:status:reporting")
            try:
                env = await cu.fingerprint()
            except Exception as exc:
                log.warning("fingerprint failed for %s: %s", run_id, exc)
        except Exception as exc:
            log.exception("reproduction failed for %s", run_id)
            outcome, summary = "error", f"{type(exc).__name__}: {exc}"
        finally:
            if record_on:
                try:
                    recording = await stop_and_fetch_recording(cu, run_id, evidence_dir, evidence, rec_path)
                except Exception:
                    log.exception("recording finalization failed for %s", run_id)
            try:
                await cu.aclose()
            except Exception:
                pass
            if planner is not None:
                try:
                    await planner.aclose()
                except Exception:
                    pass
            await release_sandbox(http, sandbox_id, keep_s)

        result = build_result(event, run_id, outcome, confidence, summary, steps, evidence, env,
                              started_at, started_mono, recording)
        await bus.publish("repro.result", result, msg_id=f"{run_id}:result")
        log.info("run %s finished: %s after %s steps", run_id, outcome, len(steps))


# --------------------------------------------------------------------------- main loop


async def run_worker() -> None:
    bus = Bus(config.NATS_URL)
    await bus.connect_retry()
    await bus.ensure_stream(config.STREAM_VULN, ["vuln.found"])
    await bus.ensure_stream(config.STREAM_REPRO, ["repro.>"])
    sub = await bus.pull_subscribe(config.STREAM_VULN, "vuln.found", durable="report-agent")
    log.info("report-agent ready (planner=%s, sandbox_provider=%s)", config.PLANNER, config.SANDBOX_PROVIDER)

    while True:
        try:
            msgs = await sub.fetch(batch=1, timeout=5)
        except (asyncio.TimeoutError, nats.errors.TimeoutError):
            continue
        except Exception as exc:
            log.warning("fetch error: %s", exc)
            await asyncio.sleep(1)
            continue
        for msg in msgs:
            meta = getattr(msg, "metadata", None)
            if meta is not None and meta.num_delivered > 3:
                log.error("message dropped after %s deliveries", meta.num_delivered)
                await bus.publish("repro.dlq",
                                  {"raw": msg.data.decode("utf-8", "replace"), "reason": "max deliveries exceeded"},
                                  msg_id=f"dlq:{uuid.uuid4().hex}")
                await msg.ack()
                continue
            try:
                event = json.loads(msg.data)
            except Exception:
                log.exception("undecodable message dropped")
                await msg.ack()
                continue
            try:
                await process_event(bus, event)
                await msg.ack()
            except Exception:
                log.exception("unhandled error while processing event")
                await msg.nak(delay=10)


if __name__ == "__main__":
    asyncio.run(run_worker())
