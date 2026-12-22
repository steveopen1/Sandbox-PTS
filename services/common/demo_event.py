"""Self-contained demo finding used by the console button and the smoke test.

The scripted planner executes ``repro_hint.candidate_steps`` verbatim, so this
demo needs no external target: it only proves the full chain
ingest -> bus -> sandbox -> computer-use -> live preview -> callback.
"""

import uuid

from common import config
from common.security import now_iso


def build_demo_event(event_id: str | None = None, callback_url: str | None = None) -> dict:
    return {
        "schema": "artex.vuln.found/v1",
        "event_id": event_id or str(uuid.uuid4()),
        "occurred_at": now_iso(),
        "trace_id": uuid.uuid4().hex[:16],
        "target": {"asset_id": "demo-web-01", "url": "http://demo.internal:8080/login", "ip": "10.20.30.40",
                   "port": 8080, "protocol": "http", "scope_id": "scope-demo"},
        "vulnerability": {
            "title": "Demo: terminal proof marker inside sandbox",
            "cwe": "CWE-79",
            "severity": "medium",
            "cvss": 6.1,
            "summary": "Demo finding that exercises the reproduction pipeline without touching a real target.",
        },
        "evidence": [{"kind": "http_exchange", "ref": "s3://artex-evidence/findings/demo/request.http"}],
        "repro_hint": {
            "goal": "Open a visible terminal in the sandbox desktop that prints VULN-REPRO-MARKER-7f3a.",
            "preconditions": [],
            "candidate_steps": [
                {
                    "type": "terminal",
                    "cmd": "echo VULN-REPRO-MARKER-7f3a; sleep 120",
                    "thought": "Open a visible terminal as the observation surface for the demo.",
                },
                {"type": "wait", "ms": 1500},
                {
                    "type": "done",
                    "verdict": "reproduced",
                    "confidence": 0.6,
                    "summary": "Demo terminal showing VULN-REPRO-MARKER-7f3a is visible inside the sandbox.",
                },
            ],
            "success_criteria": ["A terminal window showing VULN-REPRO-MARKER-7f3a is visible in the recorded frames"],
        },
        "callback": {"url": callback_url or config.DEMO_CALLBACK_URL, "headers": {}},
        "policy": {"max_steps": 10, "timeout_s": 180, "require_approval": False, "allow_egress": [],
                   "keep_sandbox_s": 120, "viewers": ["user:demo"]},
    }
