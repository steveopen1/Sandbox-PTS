"""Token, signature and payload helpers shared by the gateway and report-agent."""

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _view_sig(secret: str, body: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()[:16]
    return _b64u_encode(digest)


def sign_view_token(run_id: str, mode: str, ttl_s: int, secret: str) -> str:
    payload = {"rid": run_id, "mode": mode, "exp": int(time.time()) + int(ttl_s)}
    body = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_view_sig(secret, body)}"


def verify_view_token(token: str, secret: str) -> dict:
    try:
        body, sig = token.split(".", 1)
    except ValueError as exc:
        raise ValueError("malformed token") from exc
    if not hmac.compare_digest(sig, _view_sig(secret, body)):
        raise ValueError("bad signature")
    try:
        payload = json.loads(_b64u_decode(body))
    except Exception as exc:
        raise ValueError("malformed payload") from exc
    if int(payload.get("exp", 0)) < int(time.time()):
        raise ValueError("token expired")
    if payload.get("mode") not in ("view", "control"):
        raise ValueError("bad mode")
    return payload


def callback_signature(secret: str, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 over ``<timestamp>.<raw body>``; sent as X-Artex-Signature: sha256=<hex>."""
    mac = hmac.new(secret.encode("utf-8"), f"{timestamp}.".encode("ascii") + body, hashlib.sha256).hexdigest()
    return f"sha256={mac}"
