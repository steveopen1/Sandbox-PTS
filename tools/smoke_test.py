#!/usr/bin/env python3
"""End-to-end smoke test: POST a finding -> follow the run -> verify callback delivery.

Usage: python3 tools/smoke_test.py --base http://127.0.0.1:8080 --api-key dev-ingest-key
Exits 0 only when the run finishes as ``delivered`` with outcome ``reproduced``.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
TERMINAL = ("delivered", "completed", "delivery_failed", "failed", "timeout", "cancelled")


def call(method: str, url: str, key: str | None = None, body: dict | None = None, timeout: int = 30):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("X-API-Key", key)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8080")
    parser.add_argument("--api-key", default="dev-ingest-key")
    parser.add_argument("--timeout", type=int, default=240)
    parser.add_argument("--callback-url", default="http://gateway:8080/api/v1/demo/callback-sink",
                        help="URL the gateway container posts the signed result to (must be reachable from inside the gateway container)")
    args = parser.parse_args()
    base = args.base.rstrip("/")

    event = json.loads((ROOT / "contracts/examples/vuln.found.example.json").read_text(encoding="utf-8"))
    event["event_id"] = str(uuid.uuid4())
    event["occurred_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    event["callback"] = {"url": args.callback_url, "headers": {"X-Smoke-Test": "1"}}
    event["policy"]["keep_sandbox_s"] = 0

    status, body = call("POST", f"{base}/api/v1/vulns", args.api_key, event)
    if status not in (200, 202) or not isinstance(body, dict):
        print(f"ingest failed: HTTP {status} {body}")
        return 1
    run_id = body["run_id"]
    print(f"run_id={run_id} status={body.get('status')}")

    deadline = time.time() + args.timeout
    run = None
    while time.time() < deadline:
        code, run = call("GET", f"{base}/api/v1/runs/{run_id}", args.api_key)
        if code == 200 and isinstance(run, dict) and run.get("status") in TERMINAL:
            break
        time.sleep(2)
    else:
        print("timed out waiting for the run to finish")
        return 2

    result = run.get("result") or {}
    print(f"final status={run.get('status')} outcome={run.get('outcome')} steps={len(run.get('steps') or [])}")
    print(f"summary: {result.get('summary')}")
    for ev in result.get("evidence", []):
        print(f"evidence: {ev.get('uri')} sha256={str(ev.get('sha256'))[:12]}")

    rec = ((run.get("artifacts") or {}).get("recording")) or {}
    if rec.get("file"):
        print(f"recording: {rec.get('file')} bytes={rec.get('bytes')} duration_s={rec.get('duration_s')} "
              f"fps={rec.get('fps')} sha256={str(rec.get('sha256'))[:12]}")
        try:
            req = urllib.request.Request(f"{base}/api/v1/runs/{run_id}/evidence/{rec['file']}", headers={"X-API-Key": args.api_key})
            with urllib.request.urlopen(req, timeout=60) as resp:
                import hashlib
                data = resp.read()
            sha_ok = hashlib.sha256(data).hexdigest() == rec.get("sha256")
            print(f"recording download: {len(data)} bytes sha256_matches={sha_ok}")
        except Exception as exc:  # noqa: BLE001
            print(f"recording download failed: {exc}")
    else:
        print("recording: MISSING")

    code, callbacks = call("GET", f"{base}/api/v1/demo/callbacks", args.api_key)
    delivered = isinstance(callbacks, list) and any(c["body"].get("run_id") == run_id for c in callbacks)
    print(f"callback delivered to demo sink: {delivered}")
    if delivered:
        entry = next(c for c in callbacks if c["body"].get("run_id") == run_id)
        print(f"callback signature_valid: {entry.get('signature_valid')}")

    ok = run.get("status") == "delivered" and run.get("outcome") == "reproduced" and delivered
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
