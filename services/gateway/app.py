"""Gateway service.

Responsibilities
----------------
* Public ingest API for Artex: ``POST /api/v1/vulns`` (API key, idempotent on ``event_id``).
* Persistence of run state, steps and the callback outbox (SQLite, single-node).
* Consumes ``repro.>`` from JetStream and fans run updates out over SSE.
* Short-lived signed view tokens and an authenticated HTTP/WebSocket proxy to the
  sandbox's noVNC/websockify endpoint (the sandbox itself is never exposed).
* Signed, retried delivery of ``repro.completed`` callbacks back to Artex.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import sqlite3
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
import nats
import websockets
from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask
from starlette.requests import ClientDisconnect

from common import config
from common.bus import Bus
from common.demo_event import build_demo_event
from common.security import callback_signature, now_iso, sign_view_token, verify_view_token

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("gateway")

# --------------------------------------------------------------------------- storage

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  event_id TEXT UNIQUE NOT NULL,
  trace_id TEXT,
  status TEXT NOT NULL,
  outcome TEXT,
  target_json TEXT,
  vuln_json TEXT,
  policy_json TEXT,
  callback_json TEXT,
  sandbox_id TEXT,
  sandbox_host TEXT,
  sandbox_port INTEGER,
  result_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS steps (
  run_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (run_id, seq)
);
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT NOT NULL,
  url TEXT NOT NULL,
  headers_json TEXT NOT NULL DEFAULT '{}',
  payload TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at REAL NOT NULL,
  delivered INTEGER NOT NULL DEFAULT 0,
  last_error TEXT
);
CREATE TABLE IF NOT EXISTS demo_callbacks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  received_at TEXT NOT NULL,
  headers_json TEXT NOT NULL,
  body TEXT NOT NULL,
  signature_valid INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS admin_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  actor TEXT NOT NULL,
  action TEXT NOT NULL,
  detail TEXT
);
CREATE TABLE IF NOT EXISTS playground_sessions (
  session_id TEXT PRIMARY KEY,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  data TEXT NOT NULL
);
"""

# Forward-only status ladder; "completed"/"delivery_pending" share rank 5.
STATUS_RANK = {
    "received": 0, "queued": 1, "provisioning": 2, "reproducing": 3, "reporting": 4,
    "delivery_pending": 5, "completed": 5, "delivered": 6, "delivery_failed": 6,
    "failed": 6, "timeout": 6, "cancelled": 6,
}
TERMINAL_STATUSES = {"completed", "delivered", "delivery_failed", "failed", "timeout", "cancelled"}
OUTBOX_MAX_ATTEMPTS = 8


class Store:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            cols = [r[1] for r in self._conn.execute("PRAGMA table_info(demo_callbacks)").fetchall()]
            if "signature_valid" not in cols:
                self._conn.execute(
                    "ALTER TABLE demo_callbacks ADD COLUMN signature_valid INTEGER NOT NULL DEFAULT 0"
                )
            # runs.kind：运行类型（repro = 复现运行，manual = 控制台手动沙箱；旧的 playground
            # 镜像行在 playground 会话迁入 DB 后删除）。统计口径一律用 kind='repro'，
            # 不再在每个查询里散写 status NOT IN ('playground', 'manual')。
            rcols = [r[1] for r in self._conn.execute("PRAGMA table_info(runs)").fetchall()]
            if "kind" not in rcols:
                self._conn.execute("ALTER TABLE runs ADD COLUMN kind TEXT NOT NULL DEFAULT 'repro'")
                self._conn.execute("UPDATE runs SET kind='manual' WHERE status='manual' OR run_id LIKE 'manual-%'")
                self._conn.execute("UPDATE runs SET kind='playground' WHERE status='playground' AND run_id LIKE 'pg-%'")
            self._conn.commit()

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def query_one(self, sql: str, params: tuple = ()) -> dict | None:
        with self._lock:
            row = self._conn.execute(sql, params).fetchone()
            return dict(row) if row is not None else None


store = Store(config.DB_PATH)
bus = Bus(config.NATS_URL)


# --------------------------------------------------------------------------- models


class Target(BaseModel):
    asset_id: str | None = None
    url: str | None = None
    ip: str | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    protocol: str | None = None
    scope_id: str | None = None


class Vulnerability(BaseModel):
    title: str
    cwe: str | None = None
    severity: str | None = None
    cvss: float | None = None
    summary: str | None = None


class ReproHint(BaseModel):
    goal: str | None = None
    preconditions: list[str] = []
    candidate_steps: list[Any] = []
    success_criteria: list[str] = []
    credentials_ref: str | None = None
    # 通用复现：来自漏洞报告/复现步骤的上下文文本（端点、请求、payload、预期证据），
    # 交给 LLM 规划器自主复现任意类别漏洞；缺失时退回只按 goal 的旧行为。
    context: str | None = None


class Callback(BaseModel):
    url: str
    headers: dict[str, str] = {}


class Policy(BaseModel):
    max_steps: int = 30
    timeout_s: int = 600
    require_approval: bool = False
    allow_egress: list[str] = []
    keep_sandbox_s: int = 0
    viewers: list[str] = []
    template: str | None = None
    record: bool = True
    record_fps: int = 8


class VulnFoundEvent(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="allow")

    schema_: str = Field("artex.vuln.found/v1", alias="schema")
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    occurred_at: str = Field(default_factory=now_iso)
    trace_id: str | None = None
    target: Target = Target()
    vulnerability: Vulnerability
    evidence: list[dict[str, Any]] = []
    repro_hint: ReproHint = ReproHint()
    callback: Callback | None = None
    policy: Policy = Policy()


class ViewTokenRequest(BaseModel):
    mode: str = "view"
    ttl_s: int = 300


class DemoVulnRequest(BaseModel):
    event_id: str | None = None
    callback_url: str | None = None


# --------------------------------------------------------------------------- auth helpers

# ALKAID 登录态（HS256 JWT，共享密钥文件绑定自宿主 /root/.rt/jwt.key，ALKAID 二进制同目录）。Cookie 按主机名而非端口作用域，
# 所以同一浏览器登录 ALKAID(:9787) 后，访问网关(:18080) 也带 alkaid_token —— 网关据此直接放行，
# 控制台在任何入口都不需要再输 API Key（未登录/无密钥文件时仍回退 Key 鉴权）。
_ALKAID_JWT_CACHE: dict[str, Any] = {}


def _alkaid_jwt_key() -> bytes | None:
    path = Path(config.ALKAID_JWT_KEY_FILE)
    try:
        st = path.stat()
        if not (32 <= st.st_size <= 4096):
            return None
        if not _ALKAID_JWT_CACHE.get("key") or _ALKAID_JWT_CACHE.get("mtime") != st.st_mtime:
            data = path.read_bytes().strip()
            if len(data) < 32:
                return None
            _ALKAID_JWT_CACHE["key"] = data
            _ALKAID_JWT_CACHE["mtime"] = st.st_mtime
        return _ALKAID_JWT_CACHE.get("key")
    except OSError:
        return None


def _verify_alkaid_jwt(token: str) -> bool:
    key = _alkaid_jwt_key()
    if not key or not token:
        return False
    try:
        head, payload, sig = token.split(".")
        want = base64.urlsafe_b64encode(
            hmac.new(key, f"{head}.{payload}".encode(), hashlib.sha256).digest()
        ).rstrip(b"=").decode()
        if not hmac.compare_digest(want, sig):
            return False
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        exp = claims.get("exp")
        return claims.get("sub") == "ALKAID" and isinstance(exp, (int, float)) and exp > time.time()
    except Exception:
        return False


def alkaid_session(request: Request) -> bool:
    """Request carries a valid ALKAID login (cookie alkaid_token / Authorization: Bearer)."""
    for name in ("alkaid_token", "artex_token"):
        raw = request.cookies.get(name)
        if raw and _verify_alkaid_jwt(unquote(raw)):
            return True
    auth = request.headers.get("authorization") or ""
    return auth.lower().startswith("bearer ") and _verify_alkaid_jwt(auth[7:].strip())


def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None),
    api_key: str | None = None,
) -> str:
    """Accept ``X-API-Key`` header / ``?api_key=`` (gateway key or admin key), or an ALKAID login."""
    key = x_api_key or api_key or ""
    if key and hmac.compare_digest(key, config.GATEWAY_API_KEY):
        return "gateway"
    if key and config.ADMIN_API_KEY and hmac.compare_digest(key, config.ADMIN_API_KEY):
        return "admin"
    if not key and alkaid_session(request):
        return "alkaid"
    raise HTTPException(status_code=401, detail="invalid api key")


def require_internal(x_internal_token: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_internal_token, config.INTERNAL_TOKEN):
        raise HTTPException(status_code=401, detail="invalid internal token")


def require_admin(
    request: Request,
    x_api_key: str | None = Header(default=None),
    api_key: str | None = None,
) -> str:
    """Admin mutations require ADMIN_API_KEY (when configured), else the gateway key; an ALKAID login counts as admin."""
    if alkaid_session(request):
        return "alkaid"
    key = x_api_key or api_key or ""
    admin_key = config.ADMIN_API_KEY or config.GATEWAY_API_KEY
    if not key or not hmac.compare_digest(key, admin_key):
        raise HTTPException(status_code=403, detail="admin api key required")
    return "admin" if config.ADMIN_API_KEY else "admin(shared-key)"


def audit(actor: str, action: str, detail: Any = None) -> None:
    """Append an admin action to the audit log (best effort; never breaks the request)."""
    try:
        store.execute(
            "INSERT INTO admin_audit (ts, actor, action, detail) VALUES (?,?,?,?)",
            (now_iso(), actor, action,
             json.dumps(detail, ensure_ascii=False)[:4000] if detail is not None else None),
        )
    except Exception:  # noqa: BLE001
        log.exception("audit write failed (%s)", action)


# --------------------------------------------------------------------------- helpers


def set_status_forward(run_id: str, new_status: str) -> None:
    row = store.query_one("SELECT status FROM runs WHERE run_id=?", (run_id,))
    if not row or row["status"] in TERMINAL_STATUSES:
        return
    if STATUS_RANK.get(new_status, 0) > STATUS_RANK.get(row["status"], 0):
        store.execute("UPDATE runs SET status=?, updated_at=? WHERE run_id=?", (new_status, now_iso(), run_id))


def run_full(run_id: str) -> dict | None:
    row = store.query_one("SELECT * FROM runs WHERE run_id=?", (run_id,))
    if not row:
        return None
    steps = [json.loads(s["payload_json"]) for s in
             store.query("SELECT payload_json FROM steps WHERE run_id=? ORDER BY seq", (run_id,))]
    return {
        "run_id": row["run_id"],
        "event_id": row["event_id"],
        "trace_id": row["trace_id"],
        "status": row["status"],
        "outcome": row["outcome"],
        "target": json.loads(row["target_json"]) if row["target_json"] else None,
        "vulnerability": json.loads(row["vuln_json"]) if row["vuln_json"] else None,
        "policy": json.loads(row["policy_json"]) if row["policy_json"] else None,
        "sandbox": {"id": row["sandbox_id"], "vnc_host": row["sandbox_host"], "vnc_port": row["sandbox_port"]}
        if row["sandbox_host"] else None,
        "steps": steps,
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "artifacts": {"recording": ((json.loads(row["result_json"]) if row["result_json"] else None) or {})
                      .get("artifacts", {}).get("recording")},
        "error": row["error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def view_claims(token: str) -> dict:
    try:
        return verify_view_token(token, config.VIEW_TOKEN_SECRET)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=f"invalid view token: {exc}") from exc


def sandbox_endpoint(run_id: str) -> tuple[str, int]:
    row = store.query_one("SELECT sandbox_host, sandbox_port FROM runs WHERE run_id=?", (run_id,))
    if row and row["sandbox_host"]:
        return row["sandbox_host"], int(row["sandbox_port"] or config.SANDBOX_VNC_PORT)
    # 对话调试会话不再在 runs 表留镜像行：它的 VNC 端点随会话数据一起保存（sandbox.vnc_host）
    s = pg_sessions.get(run_id)
    if s is not None:
        sbx = s.get("sandbox") or {}
        if sbx.get("vnc_host"):
            return sbx["vnc_host"], int(sbx.get("vnc_port") or config.SANDBOX_VNC_PORT)
    raise HTTPException(status_code=409, detail="sandbox is not ready for this run")


# --------------------------------------------------------------------------- busy loops


async def repro_consumer_loop() -> None:
    """Consume repro.> and fold it into run state."""
    while True:
        try:
            sub = await bus.pull_subscribe(config.STREAM_REPRO, "repro.>", durable="gateway-repro")
            break
        except Exception as exc:  # stream not created yet / bus still reconnecting
            log.warning("repro consumer subscribe retry: %s", exc)
            await asyncio.sleep(1)

    while True:
        try:
            msgs = await sub.fetch(batch=10, timeout=2)
        except (asyncio.TimeoutError, nats.errors.TimeoutError):
            continue
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.warning("fetch error: %s", exc)
            await asyncio.sleep(1)
            continue
        for msg in msgs:
            try:
                handle_repro_event(msg.subject, json.loads(msg.data))
                await msg.ack()
            except Exception:
                log.exception("failed to handle %s", msg.subject)
                try:
                    await msg.nak(delay=5)
                except Exception:
                    pass


def handle_repro_event(subject: str, payload: dict) -> None:
    kind = subject.rsplit(".", 1)[-1]
    run_id = payload.get("run_id")
    if not run_id:
        return
    if kind == "status":
        phase = payload.get("phase")
        sandbox = payload.get("sandbox") or {}
        if sandbox.get("id"):
            store.execute(
                "UPDATE runs SET sandbox_id=?, sandbox_host=?, sandbox_port=?, updated_at=? WHERE run_id=?",
                (sandbox.get("id"), sandbox.get("vnc_host"), sandbox.get("vnc_port"), now_iso(), run_id),
            )
        if phase in ("provisioning", "reproducing", "reporting"):
            set_status_forward(run_id, phase)
    elif kind == "step":
        seq = int(payload.get("seq", 0))
        store.execute(
            "INSERT OR REPLACE INTO steps (run_id, seq, payload_json, created_at) VALUES (?,?,?,?)",
            (run_id, seq, json.dumps(payload, ensure_ascii=False), now_iso()),
        )
    elif kind == "result":
        raw = json.dumps(payload, ensure_ascii=False)
        row = store.query_one("SELECT callback_json, status FROM runs WHERE run_id=?", (run_id,))
        if row is None:
            return
        outcome = payload.get("status")
        callback = json.loads(row["callback_json"]) if row["callback_json"] else None
        now = now_iso()
        if callback and callback.get("url"):
            store.execute(
                "UPDATE runs SET status='delivery_pending', outcome=?, result_json=?, updated_at=? WHERE run_id=?",
                (outcome, raw, now, run_id),
            )
            store.execute(
                "INSERT INTO outbox (run_id, url, headers_json, payload, next_attempt_at) VALUES (?,?,?,?,?)",
                (run_id, callback["url"], json.dumps(callback.get("headers") or {}), raw, time.time()),
            )
        else:
            store.execute(
                "UPDATE runs SET status='completed', outcome=?, result_json=?, updated_at=? WHERE run_id=?",
                (outcome, raw, now, run_id),
            )


async def outbox_loop() -> None:
    """At-least-once callback delivery with exponential backoff."""
    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
        while True:
            try:
                due = store.query(
                    "SELECT * FROM outbox WHERE delivered=0 AND next_attempt_at<=? ORDER BY id LIMIT 20",
                    (time.time(),),
                )
                for row in due:
                    await deliver_outbox(client, row)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("outbox loop error")
            await asyncio.sleep(1.0)


async def deliver_outbox(client: httpx.AsyncClient, row: dict) -> None:
    body = row["payload"].encode("utf-8")
    ts = str(int(time.time()))
    headers = json.loads(row["headers_json"] or "{}")
    headers.update({
        "Content-Type": "application/json",
        "X-Artex-Event": "repro.completed",
        "X-Artex-Delivery": str(row["id"]),
        "X-Artex-Timestamp": ts,
        "X-Artex-Signature": callback_signature(config.CALLBACK_SECRET, ts, body),
    })
    attempts = int(row["attempts"]) + 1
    try:
        resp = await client.post(row["url"], content=body, headers=headers)
        if 200 <= resp.status_code < 300:
            store.execute("UPDATE outbox SET delivered=1, attempts=?, last_error=NULL WHERE id=?", (attempts, row["id"]))
            store.execute(
                "UPDATE runs SET status='delivered', updated_at=? WHERE run_id=? AND status='delivery_pending'",
                (now_iso(), row["run_id"]),
            )
            return
        error = f"HTTP {resp.status_code}: {resp.text[:300]}"
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    if attempts >= OUTBOX_MAX_ATTEMPTS:
        store.execute(
            "UPDATE outbox SET delivered=-1, attempts=?, last_error=? WHERE id=?", (attempts, error, row["id"])
        )
        store.execute(
            "UPDATE runs SET status='delivery_failed', error=?, updated_at=? WHERE run_id=? AND status='delivery_pending'",
            (f"callback delivery failed after {attempts} attempts: {error}", now_iso(), row["run_id"]),
        )
    else:
        delay = min(300, 2 ** attempts)
        store.execute(
            "UPDATE outbox SET attempts=?, last_error=?, next_attempt_at=? WHERE id=?",
            (attempts, error, time.time() + delay, row["id"]),
        )
    log.warning("callback delivery to %s failed (attempt %s): %s", row["url"], attempts, error)


# --------------------------------------------------------------------------- app


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))
    # Bulk tool uploads are streamed (never buffered whole in gateway memory). Bound concurrent
    # upstream uploads so a multi-file drag cannot saturate the internal service or disk.
    app.state.tool_upload_slots = asyncio.Semaphore(2)
    await bus.connect_retry()
    await bus.ensure_stream(config.STREAM_VULN, ["vuln.found"])
    await bus.ensure_stream(config.STREAM_REPRO, ["repro.>"])
    tasks = [asyncio.create_task(repro_consumer_loop()), asyncio.create_task(outbox_loop())]
    _pg_load_sessions()  # restore persisted playground chat sessions (history survives restarts)
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        for s in list(pg_sessions.values()):
            t = s.get("task")
            if t is not None and not t.done():
                t.cancel()
        await bus.close()
        await app.state.http.aclose()


app = FastAPI(title="Sandbox-PTS Gateway", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def sandbox_pts_alias(request: Request, call_next):
    """Console base path alias: /sandbox-pts/api|view|vnc/* -> /api|view|vnc/*.

    The console is built with base=/sandbox-pts/ and calls <base>api/... so the same build
    works behind the ALKAID same-origin proxy (which strips the prefix) and when the gateway
    is opened directly at :18080/sandbox-pts/.
    """
    p = request.scope.get("path", "")
    if p.startswith("/sandbox-pts/"):
        rest = p[len("/sandbox-pts"):]
        if rest.startswith(("/api/", "/view/", "/vnc/")):
            request.scope["path"] = rest
            raw = request.scope.get("raw_path")
            if raw:
                request.scope["raw_path"] = raw[len("/sandbox-pts"):]
    return await call_next(request)


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True, "nats_connected": bool(bus.nc and bus.nc.is_connected), "demo_mode": config.DEMO_MODE}


# --------------------------------------------------------------------------- ingest API


@app.post("/api/v1/vulns", status_code=202)
async def ingest_vuln(event: VulnFoundEvent, _: str = Depends(require_api_key)) -> dict:
    if event.schema_ != "artex.vuln.found/v1":
        raise HTTPException(status_code=422, detail=f"unsupported schema: {event.schema_}")
    existing = store.query_one("SELECT run_id, status FROM runs WHERE event_id=?", (event.event_id,))
    if existing:
        return {"run_id": existing["run_id"], "status": existing["status"], "duplicate": True}

    run_id = "rep_" + uuid.uuid4().hex[:16]
    ts = now_iso()
    store.execute(
        "INSERT INTO runs (run_id, event_id, trace_id, status, target_json, vuln_json, policy_json, callback_json,"
        " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            run_id, event.event_id, event.trace_id, "queued",
            event.target.model_dump_json(), event.vulnerability.model_dump_json(), event.policy.model_dump_json(),
            event.callback.model_dump_json() if event.callback else None, ts, ts,
        ),
    )
    envelope = event.model_dump(by_alias=True, exclude_none=True)
    envelope["run_id"] = run_id
    try:
        await bus.publish("vuln.found", envelope, msg_id=event.event_id)
    except Exception as exc:
        store.execute("UPDATE runs SET status='failed', error=?, updated_at=? WHERE run_id=?",
                      (f"publish failed: {exc}", now_iso(), run_id))
        raise HTTPException(status_code=503, detail="event bus unavailable") from exc
    return {"run_id": run_id, "status": "queued", "events_url": f"/api/v1/runs/{run_id}/events"}


@app.get("/api/v1/runs")
async def list_runs(_: str = Depends(require_api_key)) -> list[dict]:
    rows = store.query(
        "SELECT r.run_id, r.status, r.outcome, r.created_at, r.updated_at, r.vuln_json, r.target_json,"
        " (SELECT COUNT(*) FROM steps s WHERE s.run_id = r.run_id) AS step_count"
        " FROM runs r WHERE r.kind = 'repro' ORDER BY r.created_at DESC LIMIT 100"
    )
    out = []
    for row in rows:
        vuln = json.loads(row["vuln_json"]) if row["vuln_json"] else {}
        target = json.loads(row["target_json"]) if row["target_json"] else {}
        out.append({
            "run_id": row["run_id"], "status": row["status"], "outcome": row["outcome"],
            "title": vuln.get("title"), "severity": vuln.get("severity"),
            "target": target.get("url") or target.get("ip"), "steps": row["step_count"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        })
    return out


@app.get("/api/v1/runs/{run_id}")
async def get_run(run_id: str, _: str = Depends(require_api_key)) -> dict:
    run = run_full(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@app.get("/api/v1/runs/{run_id}/events")
async def run_events(
    run_id: str,
    request: Request,
    last_seq: int = 0,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    _: str = Depends(require_api_key),
):
    """Server-Sent Events: replays steps after ``last_seq`` then streams updates until terminal."""
    if store.query_one("SELECT run_id FROM runs WHERE run_id=?", (run_id,)) is None:
        raise HTTPException(status_code=404, detail="run not found")
    start_seq = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else last_seq

    async def generator():
        seq = start_seq
        last_snapshot = None
        last_keepalive = time.monotonic()
        while True:
            if await request.is_disconnected():
                break
            for step in store.query(
                "SELECT seq, payload_json FROM steps WHERE run_id=? AND seq>? ORDER BY seq", (run_id, seq)
            ):
                seq = step["seq"]
                yield f"id: {seq}\nevent: step\ndata: {step['payload_json']}\n\n"
            row = store.query_one(
                "SELECT status, outcome, updated_at, result_json FROM runs WHERE run_id=?", (run_id,)
            )
            snapshot = (row["status"], row["outcome"], row["updated_at"])
            if snapshot != last_snapshot:
                last_snapshot = snapshot
                data = json.dumps({
                    "run_id": run_id, "status": row["status"], "outcome": row["outcome"],
                    "updated_at": row["updated_at"], "has_result": bool(row["result_json"]),
                })
                yield f"event: run\ndata: {data}\n\n"
            if row["status"] in TERMINAL_STATUSES:
                break
            if time.monotonic() - last_keepalive > 15:
                last_keepalive = time.monotonic()
                yield ": keepalive\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def range_file_response(path: Path, request: Request):
    """Serve a file with HTTP Range support so the browser can seek in recordings."""
    media = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    size = path.stat().st_size
    header = request.headers.get("range", "")
    if not header.startswith("bytes=") or size == 0:
        return FileResponse(path, media_type=media, headers={"Accept-Ranges": "bytes"})
    first = header[6:].split(",")[0].strip()
    start_s, _, end_s = first.partition("-")
    try:
        if start_s == "":
            start, end = max(0, size - int(end_s)), size - 1
        else:
            start = int(start_s)
            end = min(int(end_s), size - 1) if end_s else size - 1
    except ValueError as exc:
        raise HTTPException(status_code=416, detail="bad range",
                            headers={"Content-Range": f"bytes */{size}"}) from exc
    if start < 0 or start > end or start >= size:
        raise HTTPException(status_code=416, detail="range not satisfiable",
                            headers={"Content-Range": f"bytes */{size}"})
    length = end - start + 1

    def iterator():
        with path.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(iterator(), status_code=206, media_type=media, headers={
        "Content-Range": f"bytes {start}-{end}/{size}",
        "Content-Length": str(length),
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{path.name}"',
    })


@app.get("/api/v1/runs/{run_id}/evidence/{filename}")
async def get_evidence(run_id: str, filename: str, request: Request, _: str = Depends(require_api_key)):
    if "/" in filename or "\\" in filename or filename in (".", "..") or filename.startswith("."):
        raise HTTPException(status_code=400, detail="bad filename")
    path = (Path(config.EVIDENCE_DIR) / run_id / filename).resolve()
    root = (Path(config.EVIDENCE_DIR) / run_id).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="evidence not found")
    return range_file_response(path, request)


async def _view_token_ttl(run_id: str, mode: str, requested: int) -> int:
    """观看/控制令牌有效期与沙箱剩余寿命同步（§13.42 / §13.45）。
    view 模式上限 PG_TTL_MAX（7 天），请求短于 300 s 时尊重请求；control 模式上限 3600 s 且不超过
    沙箱剩余寿命（下限 10 s）。沙箱剩余寿命取自对话调试会话（pg_sessions.expires_at）或运行沙箱。"""
    limit = PG_TTL_MAX if mode == "view" else 3600
    ttl = max(10, min(int(requested), limit))
    exp = 0.0
    sess = pg_sessions.get(run_id)
    if sess:
        exp = float(sess.get("expires_at") or 0)
    else:
        row = store.query_one("SELECT sandbox_id FROM runs WHERE run_id=?", (run_id,))
        sid = (row["sandbox_id"] if row else "") or ""
        if sid:
            try:
                sbx = await _sandbox_call("GET", f"/sandboxes/{sid}")
            except Exception:
                sbx = None
            exp = float((sbx or {}).get("expires_at") or 0)
    if exp > 0:
        left = int(exp - time.time())
        if mode == "view" and ttl >= 300:
            ttl = max(300, min(limit, left))
        else:
            ttl = max(10, min(ttl, left))
    return ttl


async def _run_sandbox_live(run_id: str) -> bool:
    """Whether a run's sandbox still exists in sandbox-service (404 means gone)."""
    sid = _sandbox_id_for_run(run_id)
    if not sid:
        return False
    try:
        await _sandbox_call("GET", f"/sandboxes/{sid}")
    except HTTPException as exc:
        if exc.status_code == 404:
            return False
        raise
    return True


@app.post("/api/v1/runs/{run_id}/view-token")
async def create_view_token(run_id: str, body: ViewTokenRequest, _: str = Depends(require_api_key)) -> dict:
    if store.query_one("SELECT run_id FROM runs WHERE run_id=?", (run_id,)) is None:
        raise HTTPException(status_code=404, detail="run not found")
    if body.mode not in ("view", "control"):
        raise HTTPException(status_code=422, detail="mode must be 'view' or 'control'")
    if not await _run_sandbox_live(run_id):
        raise HTTPException(status_code=409, detail="sandbox is no longer running")
    sandbox_endpoint(run_id)  # 409 when the sandbox is not up yet
    ttl = await _view_token_ttl(run_id, body.mode, int(body.ttl_s))
    token = sign_view_token(run_id, body.mode, ttl, config.VIEW_TOKEN_SECRET)
    return {"token": token, "mode": body.mode, "expires_in": ttl, "view_url": f"/view/{token}"}


@app.get("/internal/runs/{run_id}")
async def internal_get_run(run_id: str, _: None = Depends(require_internal)) -> dict:
    run = run_full(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


# --------------------------------------------------------------------------- demo endpoints


@app.post("/api/v1/demo/vulns", status_code=202)
async def ingest_demo(body: DemoVulnRequest | None = None, _: str = Depends(require_api_key)) -> dict:
    if not config.DEMO_MODE:
        raise HTTPException(status_code=404, detail="demo mode disabled")
    raw = build_demo_event(body.event_id if body else None, body.callback_url if body else None)
    return await ingest_vuln(VulnFoundEvent.model_validate(raw), _)


@app.post("/api/v1/demo/callback-sink")
async def demo_callback_sink(request: Request) -> dict:
    if not config.DEMO_MODE:
        raise HTTPException(status_code=404, detail="demo mode disabled")
    raw = await request.body()
    ts = request.headers.get("x-artex-timestamp", "")
    sig = request.headers.get("x-artex-signature", "")
    valid = bool(ts and sig) and hmac.compare_digest(sig, callback_signature(config.CALLBACK_SECRET, ts, raw))
    headers = {k.lower(): v for k, v in request.headers.items()}
    cur = store.execute(
        "INSERT INTO demo_callbacks (received_at, headers_json, body, signature_valid) VALUES (?,?,?,?)",
        (now_iso(), json.dumps(headers), raw.decode("utf-8", "replace"), int(valid)),
    )
    return {"ok": True, "id": cur.lastrowid, "signature_valid": valid}


@app.get("/api/v1/demo/callbacks")
async def demo_callbacks(_: str = Depends(require_api_key)) -> list[dict]:
    rows = store.query("SELECT id, received_at, body, signature_valid FROM demo_callbacks ORDER BY id DESC LIMIT 20")
    return [{"id": r["id"], "received_at": r["received_at"], "body": json.loads(r["body"]),
             "signature_valid": bool(r["signature_valid"])} for r in rows]


# --------------------------------------------------------------------------- live view: page + proxy
#
# /view/{token} is a thin redirect straight into noVNC (no wrapper iframe). We hand noVNC
# tuned params so the live view stays sharp on a fast local link (quality=9, compression=2)
# while keeping noVNC's own control bar (scaling mode, quality, clipboard, CtrlAltDel…).
# Scaling stays resize=scale (fit to the container) by product decision (2026-12-21 §13.44):
# the framebuffer is a fixed 1280x800 and users prefer the noVNC toolbar over native 1:1.
# Path handling: the console is served under a base prefix (/sandbox-pts on the gateway,
# and the same path on ALKAID's same-origin proxy), so the noVNC page and its websocket
# must be resolved under the *same* prefix as the view page itself — otherwise the
# browser asks the parent origin for /vnc/... (404) and noVNC stalls on "Failed when
# connecting". BASE is derived from location.pathname (…/<prefix>/view/<token>).

_VIEW_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>arTex live reproduction</title>
<style>html,body{margin:0;height:100%;background:#0a0f1a;color:#d7dee8;font-family:system-ui,sans-serif}
#msg{padding:14px;font-size:13px}</style>
</head>
<body>
<div id="msg">Connecting to reproduction desktop…</div>
<script>
  const TOKEN = __TOKEN__;
  const MODE = __MODE__;
  const BASE = location.pathname.replace(/\\/view\\/[^/]+\\/?$/, "");
  const wsProto = location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = wsProto + "//" + location.host + BASE + "/vnc/" + TOKEN + "/websockify";
  const params = new URLSearchParams({
    autoconnect: "true", resize: "scale", reconnect: "true", reconnect_delay: "1000",
    quality: "9", compression: "2", logging: "warn", path: wsUrl
  });
  if (MODE !== "control") {
    params.set("view_only", "true"); params.set("viewOnly", "true");
  } else {
    // 控制令牌：强制非只读，避免同源 localStorage 里遗留的 view_only=true 把控制页变成只读
    params.set("view_only", "false"); params.set("viewOnly", "false");
  }
  location.replace(BASE + "/vnc/" + TOKEN + "/vnc.html?" + params.toString());
</script>
</body>
</html>
"""


@app.get("/view/{token}", response_class=HTMLResponse)
async def view_page(token: str) -> HTMLResponse:
    claims = view_claims(token)
    sandbox_endpoint(claims["rid"])
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
    # 控制与只读令牌都直接进入原生 noVNC；控制页的键盘/全屏/额外按键由 noVNC 自带工具栏提供。
    html = _VIEW_TEMPLATE.replace("__TOKEN__", json.dumps(token)).replace("__MODE__", json.dumps(claims["mode"]))
    return HTMLResponse(html, headers=headers)


HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
              "trailers", "transfer-encoding", "upgrade"}


@app.get("/vnc/{token}/{rest:path}")
async def vnc_http_proxy(token: str, rest: str, request: Request):
    claims = view_claims(token)
    host, port = sandbox_endpoint(claims["rid"])
    client: httpx.AsyncClient = app.state.http
    url = f"http://{host}:{port}/{rest}"
    try:
        upstream_req = client.build_request("GET", url, params=list(request.query_params.multi_items()))
        resp = await client.send(upstream_req, stream=True)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"vnc upstream unreachable: {exc}") from exc
    headers = {k: v for k, v in resp.headers.items()
               if k.lower() not in HOP_BY_HOP and k.lower() != "content-length"}
    return StreamingResponse(
        resp.aiter_raw(), status_code=resp.status_code, headers=headers,
        background=BackgroundTask(resp.aclose),
    )


_view_vnc_ensured: set[str] = set()


def _sandbox_id_for_run(run_id: str) -> str | None:
    """Return the current sandbox id for a playground session or a run row."""
    s = pg_sessions.get(run_id)
    if s and s.get("sandbox_id"):
        return s["sandbox_id"]
    row = store.query_one("SELECT sandbox_id FROM runs WHERE run_id=?", (run_id,))
    return row["sandbox_id"] if row and row["sandbox_id"] else None


async def ensure_view_vnc(run_id: str) -> str | None:
    """view 令牌（实时画面/分享链接）走沙箱内的只读观看端点（x11vnc -viewonly 5901 + websockify 6081）。

    首次连接时让 sandbox-service 幂等拉起；网关连的也是只读端口，所以持有链接的人（包括
    没有 ALKAID 账号的同事）能看不能动。只有 sandbox-service 明确返回 ready=true 才缓存；
    失败或未就绪不缓存，下次连接再试。返回已就绪的 sandbox id，否则 None。"""
    sid = _sandbox_id_for_run(run_id)
    if not sid:
        return None
    if sid in _view_vnc_ensured:
        return sid
    try:
        out = await _sandbox_call("POST", f"/sandboxes/{sid}/ensure-view")
    except Exception as exc:  # noqa: BLE001
        log.warning("ensure view-only vnc for sandbox %s failed: %s", sid, exc)
        _view_vnc_ensured.discard(sid)
        return None
    if not isinstance(out, dict) or out.get("ready") is not True:
        log.warning("ensure view-only vnc for sandbox %s is not ready yet: %s", sid, out)
        _view_vnc_ensured.discard(sid)
        return None
    _view_vnc_ensured.add(sid)
    return sid


# Gateway direct entry (:18080/sandbox-pts/) keeps this prefix in the browser WS URL.
# The HTTP alias middleware above does not run for WebSocket routes, so alias explicitly.
@app.websocket("/sandbox-pts/vnc/{token}/websockify")
@app.websocket("/vnc/{token}/websockify")
async def vnc_ws_proxy(ws: WebSocket, token: str) -> None:
    try:
        claims = verify_view_token(token, config.VIEW_TOKEN_SECRET)
        host, _port = sandbox_endpoint(claims["rid"])
    except Exception:
        await ws.close(code=4403)
        return
    mode = claims.get("mode", "view")
    view_sid: str | None = None
    if mode == "control":
        # 控制令牌（§13.45）：直连沙箱控制端点（x11vnc 5900 + websockify 6080，入口脚本随容器启动）。
        # 只有登录用户/管理员签发的 control 令牌能走到这里；分享链接一律是 view 令牌。
        upstream_port = config.SANDBOX_VNC_PORT
    else:
        view_sid = await ensure_view_vnc(claims["rid"])
        upstream_port = config.SANDBOX_VIEW_VNC_PORT
    subprotocols = ws.scope.get("subprotocols") or None
    try:
        upstream = await websockets.connect(
            f"ws://{host}:{upstream_port}/websockify", subprotocols=subprotocols, max_size=None,
            open_timeout=10, ping_interval=None,
        )
    except Exception as exc:
        log.warning("vnc upstream connect failed: %s", exc)
        if view_sid:
            # 只读端点可能刚启动失败/随后退出；别让缓存把后续重试永久锁死。
            _view_vnc_ensured.discard(view_sid)
        await ws.close(code=1011)
        return
    await ws.accept(subprotocol=upstream.subprotocol)

    async def client_to_upstream() -> None:
        try:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("text") is not None:
                    await upstream.send(message["text"])
                elif message.get("bytes") is not None:
                    await upstream.send(message["bytes"])
        except Exception:
            pass

    async def upstream_to_client() -> None:
        try:
            async for message in upstream:
                if isinstance(message, bytes):
                    await ws.send_bytes(message)
                else:
                    await ws.send_text(message)
        except Exception:
            pass

    t1 = asyncio.create_task(client_to_upstream())
    t2 = asyncio.create_task(upstream_to_client())
    _, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    try:
        await upstream.close()
    except Exception:
        pass
    try:
        await ws.close()
    except Exception:
        pass


# --------------------------------------------------------------------------- console
# Sandbox-PTS 管理台：React + Ant Design 控制台（admin-ui/，构建到 web/sandbox-pts/，base=/sandbox-pts/）。
# 访问入口：ALKAID「引擎与能力 → 沙箱平台」（/function/sandbox-pts，同源反代 + ALKAID JWT），
# 或网关直连 /sandbox-pts/；旧的 /admin 路径 307 到新路径。


@app.get("/", response_class=HTMLResponse)
async def index():
    path = Path(config.WEB_DIR) / "index.html"
    if not path.is_file():
        return HTMLResponse("<h1>Sandbox-PTS Console</h1><p>web/index.html is not mounted.</p>")
    return FileResponse(path, media_type="text/html")


# --------------------------------------------------------------------------- admin console
# JSON API: proxies the sandbox-service control plane (templates / image switch, tools,
# sandbox instances, warm pool), exposes run history + evidence, the audit log, and the
# interactive CUA playground (ComputerAgent chat against a fresh sandbox, live preview).

_ADMIN_SANDBOX_SKIP = {"cu_token"}
_ADMIN_DIST = Path(config.WEB_DIR) / "sandbox-pts"
app.mount("/sandbox-pts/assets", StaticFiles(directory=str(_ADMIN_DIST / "assets"), check_dir=False), name="sandbox-pts-assets")


@app.get("/sandbox-pts", response_class=HTMLResponse)
@app.get("/sandbox-pts/", response_class=HTMLResponse)
async def sandbox_pts_page():
    path = _ADMIN_DIST / "index.html"
    if not path.is_file():
        return HTMLResponse("<h1>Sandbox-PTS</h1><p>web/sandbox-pts/index.html is not built/mounted.</p>")
    return FileResponse(path, media_type="text/html")


@app.get("/sandbox-pts/favicon.svg")
@app.get("/favicon.svg")
@app.get("/favicon.ico")
async def sandbox_pts_favicon():
    """控制台图标：index.html 的 <link rel="icon"> 请求 /sandbox-pts/favicon.svg，也兼容根路径。"""
    path = _ADMIN_DIST / "favicon.svg"
    if path.is_file():
        return FileResponse(path, media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="favicon not found")


@app.get("/admin")
@app.get("/admin/")
async def admin_page_legacy():
    """旧入口（原 ArTex 沙箱管理端 /admin/）→ /sandbox-pts/。"""
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/sandbox-pts/", status_code=307)


def _sandbox_admin_headers() -> dict:
    return {"X-Internal-Token": config.INTERNAL_TOKEN}


def _upstream_detail(resp: httpx.Response) -> str:
    """sandbox-service 的错误体是 FastAPI 的 {"detail": "..."}：取出纯文本，
    避免控制台 toast 里出现二次转义的嵌套 JSON（如 400 {"detail":"invalid path"}）。"""
    try:
        data = resp.json()
        if isinstance(data, dict) and data.get("detail") is not None:
            d = data["detail"]
            return d if isinstance(d, str) else json.dumps(d, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        pass
    return (resp.text or "")[:600]


async def _sandbox_call(method: str, path: str, **kw) -> Any:
    """Call the internal sandbox-service admin API and surface errors as HTTPException."""
    client: httpx.AsyncClient = app.state.http
    url = config.SANDBOX_SERVICE_URL.rstrip("/") + path
    kw.setdefault("timeout", 90.0)
    try:
        resp = await client.request(method, url, headers=_sandbox_admin_headers(), **kw)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"sandbox-service unreachable: {exc}") from exc
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=_upstream_detail(resp))
    try:
        return resp.json()
    except Exception:  # noqa: BLE001
        return {"raw": resp.text}


# 沙箱存活策略（§13.38）：对话调试会话与手动沙箱默认存活 7 天（604800 s），到期由 sandbox-service
# reaper 销毁；「续期」即重置为 7 天。并发上限（SANDBOX_MAX_ACTIVE=3）已满时，新建/重建前自动回收一台
# 空闲 ≥ PG_RECLAIM_IDLE_S 秒的沙箱腾位：优先最久未活动的对话调试会话（历史保留、可重建），其次最旧的手动沙箱。
PG_TTL_DEFAULT = max(120, int(os.getenv("PLAYGROUND_TTL_S", "604800") or 604800))
PG_TTL_MAX = max(PG_TTL_DEFAULT, int(os.getenv("PLAYGROUND_TTL_MAX_S", "604800") or 604800))
SBX_TTL_DEFAULT = PG_TTL_DEFAULT
PG_RECLAIM_IDLE_S = max(0, int(os.getenv("PLAYGROUND_RECLAIM_IDLE_S", "1800") or 0))


class RenewBody(BaseModel):
    ttl_s: int = SBX_TTL_DEFAULT


class SandboxCreateBody(BaseModel):
    template: str = ""
    ttl_s: int = SBX_TTL_DEFAULT


@app.get("/api/admin/overview")
async def admin_overview(_: str = Depends(require_api_key)) -> dict:
    sandbox_health = await _sandbox_call("GET", "/healthz")
    templates = await _sandbox_call("GET", "/templates")
    tools = await _sandbox_call("GET", "/tools")
    rows = store.query("SELECT status, COUNT(*) AS n FROM runs WHERE kind = 'repro' GROUP BY status")
    by_status = {r["status"]: r["n"] for r in rows}
    audit_count = store.query_one("SELECT COUNT(*) AS n FROM admin_audit")
    return {
        "sandbox": sandbox_health,
        "templates": templates,
        "tools": {"dir": tools.get("dir"), "host_dir": tools.get("host_dir"), "mount": tools.get("mount"),
                  "count": len(tools.get("files") or [])},
        "runs": {"total": sum(by_status.values()), "by_status": by_status},
        "gateway": {"nats_connected": bool(bus.nc and bus.nc.is_connected), "demo_mode": config.DEMO_MODE,
                    "admin_key_separate": bool(config.ADMIN_API_KEY)},
        "planner": {"planner": os.getenv("PLANNER", ""), "llm_model": os.getenv("LLM_MODEL", "")},
        "playground": len(pg_sessions),
        "audit_count": (audit_count or {}).get("n", 0),
    }


@app.get("/api/admin/templates")
async def admin_templates(_: str = Depends(require_api_key)) -> dict:
    return await _sandbox_call("GET", "/templates")


@app.put("/api/admin/templates/{name}")
async def admin_put_template(name: str, request: Request, actor: str = Depends(require_admin)) -> dict:
    body = await request.json()
    out = await _sandbox_call("PUT", f"/templates/{name}", json=body)
    audit(actor, "template.put", {"name": name, "image": (body or {}).get("image")})
    return out


@app.post("/api/admin/templates/{name}/default")
async def admin_default_template(name: str, actor: str = Depends(require_admin)) -> dict:
    out = await _sandbox_call("POST", f"/templates/{name}/default")
    audit(actor, "template.default", {"name": name})
    return out


@app.delete("/api/admin/templates/{name}")
async def admin_delete_template(name: str, actor: str = Depends(require_admin)) -> dict:
    out = await _sandbox_call("DELETE", f"/templates/{name}")
    audit(actor, "template.delete", {"name": name})
    return out


@app.get("/api/admin/images")
async def admin_images(_: str = Depends(require_api_key)) -> list:
    return await _sandbox_call("GET", "/images")


@app.get("/api/admin/sandboxes")
async def admin_sandboxes(stats: bool = False, _: str = Depends(require_api_key)) -> list:
    items = await _sandbox_call("GET", "/sandboxes", params={"stats": "1"} if stats else None)
    out = []
    for it in items or []:
        if isinstance(it, dict):
            it = {k: v for k, v in it.items() if k not in _ADMIN_SANDBOX_SKIP}
        out.append(it)
    return out


@app.post("/api/admin/sandboxes", status_code=201)
async def admin_create_sandbox(body: SandboxCreateBody, actor: str = Depends(require_admin)) -> dict:
    """Create a manual sandbox (no run) from the console: gives it a runs row so the
    live-view token / VNC proxy chain works exactly like any other run."""
    rid = "manual-" + uuid.uuid4().hex[:8]
    ttl = max(120, min(int(body.ttl_s or SBX_TTL_DEFAULT), PG_TTL_MAX))
    spec = {"run_id": rid, "template": body.template or config.SANDBOX_TEMPLATE, "ttl_s": ttl,
            "egress_allow": [], "env": {"RECORD": "0"}, "owner": "manual"}
    sbx, freed = await _sandbox_create_with_reclaim(spec, set(), "sandbox.create")
    now = now_iso()
    store.execute(
        "INSERT OR REPLACE INTO runs (run_id, event_id, trace_id, status, outcome, target_json, vuln_json,"
        " policy_json, callback_json, sandbox_id, sandbox_host, sandbox_port, result_json, error,"
        " created_at, updated_at, kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rid, "manual-" + rid, None, "manual", None, None,
         json.dumps({"title": "手动沙箱"}), json.dumps({"template": spec["template"]}),
         None, sbx["sandbox_id"], sbx["vnc_host"], sbx["vnc_port"], None, None, now, now, "manual"))
    (Path(config.EVIDENCE_DIR) / rid).mkdir(parents=True, exist_ok=True)
    audit(actor, "sandbox.create", {"sandbox_id": sbx.get("sandbox_id"), "template": spec["template"],
                                    "ttl_s": ttl, "run_id": rid})
    out = {"run_id": rid, **{k: v for k, v in sbx.items() if k not in _ADMIN_SANDBOX_SKIP}}
    if freed:
        out["reclaimed"] = freed
    return out


@app.post("/api/admin/sandboxes/{sandbox_id}/renew")
async def admin_renew_sandbox(sandbox_id: str, body: RenewBody | None = None,
                             actor: str = Depends(require_admin)) -> dict:
    ttl = max(60, min(int(body.ttl_s if body else SBX_TTL_DEFAULT), PG_TTL_MAX))
    out = await _sandbox_call("POST", f"/sandboxes/{sandbox_id}/renew", json={"ttl_s": ttl})
    audit(actor, "sandbox.renew", {"sandbox_id": sandbox_id, "ttl_s": ttl})
    return out


@app.delete("/api/admin/sandboxes/{sandbox_id}")
async def admin_delete_sandbox(sandbox_id: str, actor: str = Depends(require_admin)) -> dict:
    out = await _sandbox_call("DELETE", f"/sandboxes/{sandbox_id}")
    row = store.query_one("SELECT run_id FROM runs WHERE sandbox_id=? AND kind='manual'", (sandbox_id,))
    if row is not None:
        store.execute("DELETE FROM runs WHERE run_id=?", (row["run_id"],))
    # 对话调试会话的沙箱被手动销毁后，会话立即标记为已回收（不等到下一次探活）
    for s in list(pg_sessions.values()):
        if s.get("sandbox_id") == sandbox_id and s.get("status") != "closed":
            s["status"] = "closed"
            s["probed_at"] = time.time()
            _pg_save(s)
    _view_vnc_ensured.discard(sandbox_id)
    audit(actor, "sandbox.delete", {"sandbox_id": sandbox_id})
    return out


@app.get("/api/admin/tools")
async def admin_tools(_: str = Depends(require_api_key)) -> dict:
    return await _sandbox_call("GET", "/tools")


@app.post("/api/admin/tools/upload", status_code=201)
async def admin_tool_upload(request: Request, actor: str = Depends(require_admin)) -> dict:
    """Stream the multipart body straight through to sandbox-service /tools/upload.

    The previous implementation did ``await request.body()``, holding up to 512 MB per file
    in gateway memory; the UI can upload several files in parallel. Here the ASGI request
    stream is forwarded chunk-by-chunk to the internal service and concurrency is bounded.
    The multipart `dir` field (if any) is forwarded untouched inside the body.
    """
    headers = _sandbox_admin_headers()
    headers["Content-Type"] = request.headers.get("content-type", "application/octet-stream")
    client: httpx.AsyncClient = app.state.http
    url = config.SANDBOX_SERVICE_URL.rstrip("/") + "/tools/upload"
    async with request.app.state.tool_upload_slots:
        req = client.build_request(
            "POST", url, headers=headers, content=request.stream(),
            timeout=httpx.Timeout(300.0, connect=10.0),
        )
        try:
            resp = await client.send(req, stream=True)
            try:
                await resp.aread()
            finally:
                await resp.aclose()
        except ClientDisconnect as exc:
            raise HTTPException(status_code=400, detail="upload aborted by client") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"sandbox-service unreachable: {exc}") from exc
    if resp.status_code >= 400:
        raise HTTPException(status_code=resp.status_code, detail=_upstream_detail(resp))
    out = resp.json()
    audit(actor, "tools.upload", {
        "path": (out or {}).get("path"), "size": (out or {}).get("size"),
        "executable": bool((out or {}).get("executable")), "mode": (out or {}).get("mode"),
        "sha256": (out or {}).get("sha256"),
    })
    return out


@app.delete("/api/admin/tools")
async def admin_tool_delete(path: str, actor: str = Depends(require_admin)) -> dict:
    out = await _sandbox_call("DELETE", "/tools", params={"path": path})
    audit(actor, "tools.delete", {"path": path})
    return out


# --------------------------------------------------------------------------- run history


@app.get("/api/admin/runs")
async def admin_runs(limit: int = 100, status: str | None = None, _: str = Depends(require_api_key)) -> list[dict]:
    limit = max(1, min(int(limit), 500))
    sql = (
        "SELECT r.run_id, r.event_id, r.status, r.outcome, r.created_at, r.updated_at, r.error,"
        " r.policy_json, r.vuln_json, r.target_json,"
        " (SELECT COUNT(*) FROM steps s WHERE s.run_id = r.run_id) AS step_count,"
        " (SELECT COUNT(*) FROM outbox o WHERE o.run_id = r.run_id AND o.delivered = 1) AS delivered"
        " FROM runs r WHERE r.kind = 'repro'"
    )
    params: tuple = ()
    if status:
        sql += " AND r.status = ?"
        params = (status,)
    sql += " ORDER BY r.created_at DESC LIMIT ?"
    rows = store.query(sql, params + (limit,))
    out = []
    for row in rows:
        vuln = json.loads(row["vuln_json"]) if row["vuln_json"] else {}
        target = json.loads(row["target_json"]) if row["target_json"] else {}
        policy = json.loads(row["policy_json"]) if row["policy_json"] else {}
        out.append({
            "run_id": row["run_id"], "event_id": row["event_id"], "status": row["status"],
            "outcome": row["outcome"], "title": vuln.get("title"), "severity": vuln.get("severity"),
            "target": target.get("url") or target.get("ip"), "template": policy.get("template"),
            "steps": row["step_count"], "delivered": bool(row["delivered"]), "error": row["error"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        })
    return out


@app.get("/api/admin/runs/{run_id}")
async def admin_run_detail(run_id: str, _: str = Depends(require_api_key)) -> dict:
    run = run_full(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    files = []
    root = Path(config.EVIDENCE_DIR) / run_id
    if root.is_dir():
        for p in sorted(root.iterdir()):
            if not p.is_file():
                continue
            st = p.stat()
            ext = p.suffix.lower()
            kind = "video" if ext in (".mp4", ".webm") else ("image" if ext in (".png", ".jpg", ".jpeg") else "other")
            files.append({"name": p.name, "size": st.st_size, "mtime": st.st_mtime, "kind": kind})
    run["evidence_files"] = files
    try:
        run["sandbox_live"] = await _run_sandbox_live(run_id)
    except HTTPException:
        run["sandbox_live"] = False
    return run


# --------------------------------------------------------------------------- audit log


@app.get("/api/admin/audit")
async def admin_audit_log(limit: int = 200, _: str = Depends(require_api_key)) -> list[dict]:
    rows = store.query("SELECT id, ts, actor, action, detail FROM admin_audit ORDER BY id DESC LIMIT ?",
                       (max(1, min(int(limit), 1000)),))
    for r in rows:
        if r.get("detail"):
            try:
                r["detail"] = json.loads(r["detail"])
            except Exception:  # noqa: BLE001
                pass
    return rows


# --------------------------------------------------------------------------- CUA playground
# DSH-style interactive CUA chat: a persistent conversation on one sandbox desktop.
#  * each user message = one ComputerAgent run that receives the session's chat history
#    (multi-turn context), the user's text as the task, and no step/time cap;
#  * steps + screenshots stream into the session (/evidence/<pg-id>/step_NNNN.png, continuous);
#  * a turn can be stopped (cancel) at any time; the sandbox desktop stays alive;
#  * sessions live in the gateway SQLite DB (table playground_sessions) — the single source of
#    truth; no runs mirror row (VNC endpoint is stored in sandbox.vnc_host/vnc_port) and no
#    side JSON directory. Legacy <db_dir>/playground/*.json + runs(pg-*) rows are migrated on boot.
#  * session lifecycle: status is "ready"/"running" while the sandbox answers, "closed" once the
#    sandbox is gone (explicit expires_at + liveness probe), persisted to the DB.

pg_sessions: dict[str, dict] = {}


class PlaygroundCreate(BaseModel):
    template: str = ""
    ttl_s: int = PG_TTL_DEFAULT
    group: str = ""
    egress: bool = True
    llm_profile_id: str | None = None


class PlaygroundMessage(BaseModel):
    text: str


class PlaygroundPatch(BaseModel):
    title: str | None = None
    pinned: bool | None = None
    group: str | None = None


class PlaygroundRenew(BaseModel):
    ttl_s: int = PG_TTL_DEFAULT


class PlaygroundGroupRename(BaseModel):
    name: str
    to: str = ""


class PlaygroundEgress(BaseModel):
    enabled: bool = True


class PlaygroundModel(BaseModel):
    llm_profile_id: str | None = None


def _pg_group_name(v: str | None) -> str:
    """规范化分组名：压缩空白、斜杠转中点、最长 32 字；空串表示未分组。
    分组只存于会话记录（不建空分组），因此「新建分组」就是给新会话/被移动会话写一个组名。"""
    return " ".join((v or "").split()).replace("/", "·").replace("\\", "·")[:32]


def _public_llm_profiles() -> list[dict]:
    """Safe model catalog for the picker (never includes base_url or credentials)."""
    return [
        {"id": p["id"], "name": p.get("name") or p["id"], "format": p.get("format") or "openai",
         "model": p["model"], "is_default": bool(p.get("is_default"))}
        for p in (getattr(config, "LLM_PROFILES", None) or [])
    ]


def _find_llm_profile(profile_id: str | None) -> dict | None:
    if not profile_id:
        return None
    return next((p for p in (getattr(config, "LLM_PROFILES", None) or []) if p["id"] == profile_id), None)


def _default_llm_profile() -> dict:
    profiles = getattr(config, "LLM_PROFILES", None) or []
    return next((p for p in profiles if p.get("is_default")), profiles[0] if profiles else {})


class _SessionBus:
    """In-process stand-in for the NATS bus: run_computer_agent publishes repro.step here."""

    def __init__(self, session: dict):
        self.session = session

    async def publish(self, subject: str, payload: dict, msg_id: str | None = None) -> None:
        if subject != "repro.step":
            return
        rec = {k: v for k, v in (payload or {}).items() if k != "run_id"}
        self.session["steps"].append(rec)
        self.session["updated_at"] = time.time()
        _pg_save(self.session)


def _pg_dir() -> Path:
    """Legacy JSON directory (read once for migration; no longer written)."""
    return Path(config.DB_PATH).parent / "playground"


def _pg_save(s: dict) -> None:
    try:
        now = time.time()
        s["updated_at"] = now
        data = {k: v for k, v in s.items() if k not in ("bus", "task", "busy")}
        store.execute(
            "INSERT INTO playground_sessions (session_id, created_at, updated_at, data) VALUES (?,?,?,?)"
            " ON CONFLICT(session_id) DO UPDATE SET updated_at=excluded.updated_at, data=excluded.data",
            (s["session_id"], float(s.get("created_at") or now), now, json.dumps(data, ensure_ascii=False)),
        )
    except Exception:  # noqa: BLE001
        log.exception("playground: could not persist session %s", s.get("session_id"))


def _pg_hydrate(s: dict) -> dict:
    s.setdefault("run_id", s.get("session_id"))
    s.setdefault("messages", [])
    s.setdefault("steps", [])
    s.setdefault("history", [])
    s.setdefault("sandbox", {})
    # null/absent = follow the configured default profile (same semantics as ALKAID chat).
    s.setdefault("llm_profile_id", None)
    # 旧会话创建时 egress_allow=[]（仅内网）：缺省为 False，与新会话显式记录的 egress 对齐
    s.setdefault("egress", False)
    s["busy"] = False
    s["task"] = None
    s["bus"] = _SessionBus(s)
    return s


def _pg_backfill_endpoint(s: dict) -> bool:
    """迁移期：把旧 runs 镜像行上的 VNC 端点搬进会话数据（新会话创建时直接写进 sandbox）。"""
    row = store.query_one("SELECT sandbox_host, sandbox_port FROM runs WHERE run_id=?",
                          (s.get("run_id") or s.get("session_id"),))
    if row and row["sandbox_host"]:
        sbx = s.setdefault("sandbox", {})
        sbx["vnc_host"] = row["sandbox_host"]
        sbx["vnc_port"] = int(row["sandbox_port"] or config.SANDBOX_VNC_PORT)
        return True
    return False


def _pg_load_sessions() -> None:
    """从 DB 恢复会话；并把旧的 <db_dir>/playground/*.json 与 runs(playground) 镜像行迁入/清理。"""
    for row in store.query("SELECT data FROM playground_sessions ORDER BY created_at"):
        try:
            s = _pg_hydrate(json.loads(row["data"]))
            pg_sessions[s["session_id"]] = s
        except Exception:  # noqa: BLE001
            log.exception("playground: could not load db session row")
    restored = len(pg_sessions)
    migrated = 0
    d = _pg_dir()
    if d.is_dir():
        for p in sorted(d.glob("pg-*.json")):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                sid = raw.get("session_id") or p.stem
                if sid in pg_sessions:
                    p.unlink(missing_ok=True)  # 已在 DB 中：JSON 只是旧副本
                    continue
                s = _pg_hydrate(raw)
                _pg_backfill_endpoint(s)
                pg_sessions[sid] = s
                _pg_save(s)
                migrated += 1
                p.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                log.exception("playground: could not migrate %s", p.name)
        try:
            if not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass
    # 迁移前写入 DB 的会话可能还没有 VNC 端点：从旧镜像行补齐
    for s in pg_sessions.values():
        sbx = s.setdefault("sandbox", {})
        if not sbx.get("vnc_host") and _pg_backfill_endpoint(s):
            _pg_save(s)
    # 会话已是 DB 单一真源：删掉旧的 runs 镜像行（及其 steps）
    n_steps = store.execute(
        "DELETE FROM steps WHERE run_id IN (SELECT run_id FROM runs WHERE kind='playground')").rowcount
    n_runs = store.execute("DELETE FROM runs WHERE kind='playground'").rowcount
    if restored or migrated or n_runs or n_steps:
        log.info("playground: db sessions=%d, migrated_json=%d, legacy runs rows removed=%d (steps=%d)",
                 restored, migrated, n_runs, n_steps)


def _pg_control_ttl(s: dict) -> int:
    """管理台会话内嵌桌面控制令牌：上限 1 小时，且不超过沙箱剩余寿命。
    前端每次轮询/刷新都会拿到新令牌，临近过期时自动换掉 iframe URL。"""
    exp = float(s.get("expires_at") or 0)
    left = int(exp - time.time()) if exp else 3600
    return max(10, min(3600, left))


def _pg_public(s: dict) -> dict:
    # 管理台内嵌桌面默认可直接操作：签 control 令牌（≤1h，不越过沙箱寿命）。
    # 沙箱已回收的会话不再签发令牌：否则界面会拿到一个指向已删除容器的 iframe 地址。
    # 字段名 view_url 保留兼容；外部只读分享仍走 /api/v1/runs/.../view-token mode=view。
    view_url = None
    if s.get("status") != "closed":
        token = sign_view_token(s["run_id"], "control", _pg_control_ttl(s), config.VIEW_TOKEN_SECRET)
        view_url = f"/view/{token}"
    return {"session_id": s["session_id"], "run_id": s["run_id"], "sandbox_id": s["sandbox_id"],
            "template": s["template"], "image": s.get("image", ""), "status": s["status"],
            "title": s.get("title", ""), "pinned": bool(s.get("pinned")), "group": s.get("group", ""),
            "egress": bool(s.get("egress")),
            "llm_profile_id": s.get("llm_profile_id") if _find_llm_profile(s.get("llm_profile_id")) else None,
            "busy": s["busy"], "cancelled": bool(s.get("cancelled")),
            "messages": s["messages"], "steps": s["steps"], "created_at": s["created_at"],
            "expires_at": s.get("expires_at"), "view_url": view_url}


async def _pg_probe(s: dict) -> bool:
    """问 sandbox-service 这个会话的沙箱还在不在；不在则把会话置 closed（调用方负责落库）。"""
    s["probed_at"] = time.time()
    if s.get("status") == "closed":
        return True
    closed = False
    try:
        sbx = await _sandbox_call("GET", f"/sandboxes/{s['sandbox_id']}")
        # 容器不再运行（宿主机重启后沙箱容器退出、没有重启策略）也算回收
        if sbx.get("status") in ("gone", "removed", "closed", "dead", "exited", "paused", "stopping"):
            closed = True
    except HTTPException as exc:
        if exc.status_code == 404:
            closed = True  # sandbox was reaped: history viewable, chat disabled
    if closed:
        s["status"] = "closed"
        log.info("playground: session %s closed (sandbox %s gone)", s.get("session_id"), s.get("sandbox_id"))
    return closed


async def _pg_run(sid: str, text: str) -> None:
    from report_agent.cua_agent_loop import PLAYGROUND_INSTRUCTIONS, run_computer_agent

    s = pg_sessions.get(sid)
    if s is None:
        return
    s["busy"] = True
    s["cancelled"] = False
    s["status"] = "running"
    s["last_activity_at"] = time.time()
    run_id = s["run_id"]
    evidence_dir = Path(config.EVIDENCE_DIR) / run_id
    evidence_dir.mkdir(parents=True, exist_ok=True)
    offset = len(s["steps"])
    history = list(s.get("history") or [])
    selected_profile = _find_llm_profile(s.get("llm_profile_id")) or _default_llm_profile()
    try:
        _outcome, _conf, summary, steps, _evidence = await run_computer_agent(
            {}, run_id, s["sandbox"], s["bus"], evidence_dir,
            deadline=None, max_steps=0, timeout_s=0,
            seq_offset=offset, judge=False, history=history,
            task_prompt=text, instructions=PLAYGROUND_INSTRUCTIONS,
            model_profile=selected_profile)
        reply = ""
        for rec in steps:
            if rec.get("thought") and not rec.get("actions"):
                reply = rec["thought"]
        reply = reply or summary or ""
        s["messages"].append({"role": "assistant", "text": reply,
                              "seq_from": offset + 1, "seq_to": offset + len(steps), "at": now_iso()})
        if reply:
            s["history"].append({"role": "user", "content": text})
            s["history"].append({"role": "assistant", "content": reply})
    except asyncio.CancelledError:
        s["cancelled"] = True
        s["messages"].append({"role": "assistant", "text": "（已手动停止当前回合）", "cancelled": True,
                              "seq_from": offset + 1, "seq_to": len(s["steps"]), "at": now_iso()})
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("playground run failed (%s)", sid)
        s["messages"].append({"role": "assistant", "text": f"运行失败：{type(exc).__name__}: {exc}",
                              "outcome": "error", "at": now_iso()})
    finally:
        if sid in pg_sessions:
            s["busy"] = False
            s["status"] = "ready"
            s["task"] = None
            _pg_save(s)


async def _sbx_free_slot(exclude_sids: set[str], reason: str) -> list[str]:
    """并发上限已满时回收一台空闲沙箱腾位：优先最久未活动的对话调试会话（空闲 ≥ PG_RECLAIM_IDLE_S、
    不在运行，历史消息保留、之后可重建），其次最旧的空闲手动沙箱。返回被回收对象的标识。"""
    now = time.time()
    cands = []
    for s in pg_sessions.values():
        if s["session_id"] in exclude_sids or s["status"] == "closed" or s["busy"]:
            continue
        last = float(s.get("last_activity_at") or s.get("created_at") or 0)
        if PG_RECLAIM_IDLE_S <= 0 or now - last >= PG_RECLAIM_IDLE_S:
            cands.append((last, s))
    if cands:
        cands.sort(key=lambda x: x[0])
        for _last, victim in cands:
            try:
                await _sandbox_call("DELETE", f"/sandboxes/{victim['sandbox_id']}")
            except HTTPException as exc:
                log.warning("reclaim: delete sandbox %s of %s failed: %s",
                            victim["sandbox_id"], victim["session_id"], exc.detail)
                continue
            victim["status"] = "closed"
            victim["probed_at"] = time.time()
            _view_vnc_ensured.discard(victim["sandbox_id"])
            _pg_save(victim)
            audit("system", "playground.reclaim", {"session": victim["session_id"],
                                                    "sandbox_id": victim["sandbox_id"], "reason": reason})
            return [victim["session_id"]]
    if PG_RECLAIM_IDLE_S > 0:
        try:
            items = await _sandbox_call("GET", "/sandboxes")
        except HTTPException:
            items = []
        manual = [i for i in items if i.get("owner") == "manual" and not i.get("pooled")
                  and i.get("sandbox_id") not in exclude_sids
                  and now - float(i.get("created_at") or now) >= PG_RECLAIM_IDLE_S]
        if manual:
            manual.sort(key=lambda i: float(i.get("created_at") or 0))
            for v in manual:
                try:
                    await _sandbox_call("DELETE", f"/sandboxes/{v['sandbox_id']}")
                except HTTPException as exc:
                    log.warning("reclaim: delete manual sandbox %s failed: %s", v["sandbox_id"], exc.detail)
                    continue
                row = store.query_one("SELECT run_id FROM runs WHERE sandbox_id=? AND kind='manual'",
                                      (v["sandbox_id"],))
                if row is not None:
                    store.execute("DELETE FROM runs WHERE run_id=?", (row["run_id"],))
                _view_vnc_ensured.discard(v["sandbox_id"])
                audit("system", "sandbox.reclaim", {"sandbox_id": v["sandbox_id"], "reason": reason})
                return [v["sandbox_id"]]
    return []


async def _sandbox_create_with_reclaim(spec: dict, exclude_sids: set[str], reason: str) -> tuple[dict, list[str]]:
    """创建沙箱；并发上限已满（sandbox-service 429）时回收一台空闲沙箱后重试一次。"""
    try:
        return await _sandbox_call("POST", "/sandboxes", json=spec), []
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        freed = await _sbx_free_slot(exclude_sids, reason)
        if not freed:
            raise HTTPException(status_code=429, detail=(
                f"沙箱并发上限已满（{exc.detail}），且没有空闲超过 {PG_RECLAIM_IDLE_S // 60} 分钟的沙箱"
                "可自动回收；请先删除闲置会话/沙箱或稍后重试")) from exc
        return await _sandbox_call("POST", "/sandboxes", json=spec), freed


@app.get("/api/admin/playground/llm-profiles")
async def pg_llm_profiles(_: str = Depends(require_api_key)) -> dict:
    """Model choices available to interactive debugging sessions (ALKAID-style picker)."""
    return {"profiles": _public_llm_profiles()}


@app.post("/api/admin/playground/sessions", status_code=201)
async def pg_create(body: PlaygroundCreate, actor: str = Depends(require_admin)) -> dict:
    if body.llm_profile_id and not _find_llm_profile(body.llm_profile_id):
        raise HTTPException(status_code=404, detail="model profile not found")
    sid = "pg-" + uuid.uuid4().hex[:8]
    ttl = max(120, min(int(body.ttl_s or PG_TTL_DEFAULT), PG_TTL_MAX))
    spec = {"run_id": sid, "template": body.template or config.SANDBOX_TEMPLATE,
            "ttl_s": ttl,
            # 对话调试默认联网：接入 <network>-egress 网桥（NAT 出站 + DNS）；关掉则只有内部网络
            "egress_allow": ["0.0.0.0/0"] if body.egress else [],
            "env": {"RECORD": "0"}, "owner": "playground"}
    sbx, freed = await _sandbox_create_with_reclaim(spec, {sid}, "playground.create")
    (Path(config.EVIDENCE_DIR) / sid).mkdir(parents=True, exist_ok=True)
    now = time.time()
    s = {"session_id": sid, "run_id": sid, "sandbox_id": sbx["sandbox_id"], "template": spec["template"],
         "image": sbx.get("image", ""), "status": "ready", "busy": False, "cancelled": False,
         "title": "", "pinned": False, "group": _pg_group_name(body.group), "egress": bool(body.egress),
         "llm_profile_id": body.llm_profile_id or None,
         "messages": [], "steps": [], "history": [], "created_at": now,
         "updated_at": now, "last_activity_at": now, "expires_at": sbx.get("expires_at"), "probed_at": now,
         "sandbox": {"cu_url": sbx["cu_url"], "cu_token": sbx["cu_token"],
                     "vnc_host": sbx["vnc_host"], "vnc_port": sbx["vnc_port"]}}
    s["bus"] = _SessionBus(s)
    pg_sessions[sid] = s
    _pg_save(s)
    audit(actor, "playground.create", {"session": sid, "template": spec["template"],
                                       "group": s["group"], "egress": s["egress"], "ttl_s": ttl,
                                       "sandbox_id": sbx["sandbox_id"], "reclaimed": freed})
    pub = _pg_public(s)
    if freed:
        pub["reclaimed"] = freed
    return pub


@app.patch("/api/admin/playground/sessions/{sid}/model")
async def pg_model(sid: str, body: PlaygroundModel, actor: str = Depends(require_admin)) -> dict:
    """Bind a model profile to this conversation only; takes effect on the next turn."""
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    if s["busy"]:
        raise HTTPException(status_code=409, detail="cannot change model while the agent is busy")
    profile_id = body.llm_profile_id or None
    if profile_id and not _find_llm_profile(profile_id):
        raise HTTPException(status_code=404, detail="model profile not found")
    previous = s.get("llm_profile_id") if _find_llm_profile(s.get("llm_profile_id")) else None
    if previous != profile_id:
        s["llm_profile_id"] = profile_id
        _pg_save(s)
        effective = _find_llm_profile(profile_id) or _default_llm_profile()
        audit(actor, "playground.model", {
            "session": sid, "model_from": previous or "默认", "model_to": profile_id or "默认",
            "model": effective.get("model", ""),
        })
    return _pg_public(s)


@app.get("/api/admin/playground/sessions")
async def pg_list(_: str = Depends(require_api_key)) -> list[dict]:
    out = []
    now = time.time()
    for s in sorted(pg_sessions.values(), key=lambda x: -float(x.get("last_activity_at") or x["created_at"])):
        # 与 pg_get 相同的生命周期规则：过期或距上次探活 ≥15 s 时复核沙箱，closed 落库，
        # 这样列表（每 4 s 轮询）里的「就绪 / 沙箱已回收」不依赖是否点开过该会话。
        if not s["busy"] and s.get("status") != "closed":
            exp = float(s.get("expires_at") or 0)
            last = float(s.get("probed_at") or 0)
            if now - last >= 15 or (exp and now >= exp + 5):
                try:
                    await _pg_probe(s)
                    _pg_save(s)
                except Exception:  # noqa: BLE001
                    log.exception("playground: list probe failed for %s", s.get("session_id"))
        first = ""
        for m in s["messages"]:
            if m.get("role") == "user" and m.get("text"):
                first = m["text"][:120]
                break
        out.append({"session_id": s["session_id"], "template": s["template"], "image": s.get("image", ""),
                    "title": s.get("title", ""), "pinned": bool(s.get("pinned")), "first_message": first,
                    "group": s.get("group", ""),
                    "status": s["status"], "busy": s["busy"], "messages": len(s["messages"]),
                    "steps": len(s["steps"]), "created_at": s["created_at"],
                    "last_at": float(s.get("last_activity_at") or s["created_at"]),
                    "expires_at": s.get("expires_at")})
    return out


@app.patch("/api/admin/playground/sessions/{sid}")
async def pg_patch(sid: str, body: PlaygroundPatch, actor: str = Depends(require_admin)) -> dict:
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    changed: dict = {}
    if body.title is not None:
        s["title"] = body.title.strip()[:120]
        changed["title"] = s["title"]
    if body.pinned is not None:
        s["pinned"] = bool(body.pinned)
        changed["pinned"] = s["pinned"]
    if body.group is not None:
        s["group"] = _pg_group_name(body.group)
        changed["group"] = s["group"]
    _pg_save(s)
    audit(actor, "playground.patch", {"session": sid, **changed})
    return _pg_public(s)


@app.get("/api/admin/playground/sessions/{sid}")
async def pg_get(sid: str, _: str = Depends(require_api_key)) -> dict:
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    # 会话生命周期：closed 只由网关判定并落库 —— 显式过期时间（expires_at 之后必探）+
    # 空闲时每 15 s 一次沙箱存活探测。回收后的会话不再签发观看令牌、不再允许发消息。
    if not s["busy"] and s.get("status") != "closed":
        now = time.time()
        last = float(s.get("probed_at") or 0)
        exp = float(s.get("expires_at") or 0)
        if now - last >= 15 or (exp and now >= exp + 5):
            await _pg_probe(s)
            _pg_save(s)  # probed_at / status(closed) 落库
    return _pg_public(s)


@app.post("/api/admin/playground/sessions/{sid}/messages", status_code=202)
async def pg_message(sid: str, body: PlaygroundMessage, actor: str = Depends(require_admin)) -> dict:
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    if s["busy"]:
        raise HTTPException(status_code=409, detail="agent is still busy with the previous instruction")
    exp = float(s.get("expires_at") or 0)
    if s.get("status") != "closed" and exp and time.time() >= exp + 5:
        # 显式过期：发消息前先确认沙箱是否已被回收，结论落库
        await _pg_probe(s)
        _pg_save(s)
    if s.get("status") == "closed":
        raise HTTPException(status_code=409, detail="the sandbox of this session is gone; create a new session")
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(status_code=422, detail="text is required")
    if len(text) > 4000:
        raise HTTPException(status_code=413, detail="message too long (limit 4000 characters)")
    s["messages"].append({"role": "user", "text": text, "at": now_iso()})
    s["task"] = asyncio.create_task(_pg_run(sid, text))
    _pg_save(s)
    audit(actor, "playground.message", {"session": sid, "chars": len(text)})
    return {"accepted": True, "session_id": sid}


@app.post("/api/admin/playground/sessions/{sid}/stop")
async def pg_stop(sid: str, actor: str = Depends(require_admin)) -> dict:
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    task = s.get("task")
    if task is not None and not task.done():
        task.cancel()
        audit(actor, "playground.stop", {"session": sid})
        return {"stopped": True, "session_id": sid}
    return {"stopped": False, "session_id": sid}


@app.post("/api/admin/playground/sessions/{sid}/renew")
async def pg_renew(sid: str, body: PlaygroundRenew | None = None, actor: str = Depends(require_admin)) -> dict:
    """续期会话沙箱：长时间人工调试时重置沙箱过期时间；已回收/已过期的会话先探测再拒绝。"""
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    ttl = max(120, min(int(body.ttl_s if body else PG_TTL_DEFAULT), PG_TTL_MAX))
    if await _pg_probe(s):
        _pg_save(s)
        raise HTTPException(status_code=409, detail="the sandbox of this session is gone; revive the session first")
    out = await _sandbox_call("POST", f"/sandboxes/{s['sandbox_id']}/renew", json={"ttl_s": ttl})
    s["expires_at"] = out.get("expires_at") or s.get("expires_at")
    s["probed_at"] = time.time()
    s["last_activity_at"] = time.time()
    _pg_save(s)
    audit(actor, "playground.renew", {"session": sid, "ttl_s": ttl})
    return _pg_public(s)


@app.post("/api/admin/playground/sessions/{sid}/control-token")
async def pg_control_token(sid: str, actor: str = Depends(require_admin)) -> dict:
    """为已登录的控制台另签一张会话控制令牌（§13.45）：/view 页面对 control 令牌不加 view_only，
     WS 代理按令牌 mode 走沙箱控制端点（6080 → x11vnc 5900，可输入）。
    管理台内嵌桌面也已默认用 control；这里保留给“新窗口打开控制桌面”按钮。
    control 令牌上限 1 小时；外部 view-token mode=view 的只读分享不受影响。"""
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    if s.get("status") == "closed":
        raise HTTPException(status_code=409, detail="the sandbox of this session is closed; revive it first")
    if await _pg_probe(s):
        _pg_save(s)
        raise HTTPException(status_code=409, detail="the sandbox of this session is gone; revive the session first")
    sandbox_endpoint(s["run_id"])  # 409 when the sandbox endpoint is not available yet
    ttl = await _view_token_ttl(s["run_id"], "control", 3600)
    token = sign_view_token(s["run_id"], "control", ttl, config.VIEW_TOKEN_SECRET)
    audit(actor, "playground.control", {"session": sid, "ttl_s": ttl})
    return {"token": token, "mode": "control", "expires_in": ttl, "view_url": f"/view/{token}"}


@app.post("/api/admin/playground/sessions/{sid}/revive", status_code=201)
async def pg_revive(sid: str, body: PlaygroundRenew | None = None, actor: str = Depends(require_admin)) -> dict:
    """为已被回收沙箱的会话重建一台调试沙箱（历史消息与上下文保留），使对话可以继续。"""
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    if s["busy"]:
        raise HTTPException(status_code=409, detail="agent is still busy with the previous instruction")
    if s.get("status") != "closed":
        return _pg_public(s)  # 幂等：沙箱仍在，不重复创建
    ttl = max(120, min(int(body.ttl_s if body else PG_TTL_DEFAULT), PG_TTL_MAX))
    spec = {"run_id": sid, "template": s.get("template") or config.SANDBOX_TEMPLATE,
            "ttl_s": ttl, "egress_allow": ["0.0.0.0/0"] if s.get("egress") else [],
            "env": {"RECORD": "0"}, "owner": "playground"}
    sbx, freed = await _sandbox_create_with_reclaim(spec, {sid}, "playground.revive")
    now = time.time()
    s.update({"sandbox_id": sbx["sandbox_id"], "template": spec["template"], "image": sbx.get("image", ""),
              "status": "ready", "expires_at": sbx.get("expires_at"), "probed_at": now, "last_activity_at": now,
              "sandbox": {"cu_url": sbx["cu_url"], "cu_token": sbx["cu_token"],
                          "vnc_host": sbx["vnc_host"], "vnc_port": sbx["vnc_port"]}})
    _pg_save(s)
    audit(actor, "playground.revive", {"session": sid, "sandbox_id": sbx["sandbox_id"], "template": spec["template"],
                                       "ttl_s": ttl, "reclaimed": freed})
    pub = _pg_public(s)
    if freed:
        pub["reclaimed"] = freed
    return pub


@app.post("/api/admin/playground/sessions/{sid}/egress")
async def pg_egress(sid: str, body: PlaygroundEgress, actor: str = Depends(require_admin)) -> dict:
    """切换会话沙箱的联网状态：接入/断开 egress 网桥（NAT 出站 + DNS），对运行中的沙箱即时生效。"""
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    if await _pg_probe(s):
        _pg_save(s)
        raise HTTPException(status_code=409, detail="the sandbox of this session is gone; revive the session first")
    out = await _sandbox_call("POST", f"/sandboxes/{s['sandbox_id']}/egress", json={"enabled": bool(body.enabled)})
    s["egress"] = bool(body.enabled)
    s["last_activity_at"] = time.time()
    _pg_save(s)
    audit(actor, "playground.egress", {"session": sid, "enabled": s["egress"], "sandbox_id": s["sandbox_id"]})
    return _pg_public(s)


@app.post("/api/admin/playground/groups/rename")
async def pg_group_rename(body: PlaygroundGroupRename, actor: str = Depends(require_admin)) -> dict:
    """重命名分组（把组内所有会话的 group 改掉）；to 为空等价于解散分组。分组只存在于会话记录上。"""
    src = _pg_group_name(body.name)
    dst = _pg_group_name(body.to)
    if not src:
        raise HTTPException(status_code=422, detail="group name is required")
    n = 0
    if dst != src:
        for s in pg_sessions.values():
            if (s.get("group") or "") == src:
                s["group"] = dst
                _pg_save(s)
                n += 1
    audit(actor, "playground.group.rename", {"from": src, "to": dst, "sessions": n})
    return {"renamed": n, "from": src, "to": dst}


@app.delete("/api/admin/playground/groups/{name}")
async def pg_group_delete(name: str, actor: str = Depends(require_admin)) -> dict:
    """解散分组：组内会话移回未分组（group=''），会话本身保留。"""
    src = _pg_group_name(name)
    n = 0
    for s in pg_sessions.values():
        if src and (s.get("group") or "") == src:
            s["group"] = ""
            _pg_save(s)
            n += 1
    audit(actor, "playground.group.delete", {"name": src, "sessions": n})
    return {"cleared": n, "name": src}


@app.delete("/api/admin/playground/sessions/{sid}")
async def pg_delete(sid: str, actor: str = Depends(require_admin)) -> dict:
    s = pg_sessions.get(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="session not found")
    task = s.get("task")
    if task is not None and not task.done():
        task.cancel()
    try:
        await _sandbox_call("DELETE", f"/sandboxes/{s['sandbox_id']}")
    except HTTPException as exc:
        log.warning("playground: sandbox delete failed: %s", exc.detail)
    _view_vnc_ensured.discard(s.get("sandbox_id") or "")
    pg_sessions.pop(sid, None)
    try:
        store.execute("DELETE FROM playground_sessions WHERE session_id=?", (sid,))
    except Exception:  # noqa: BLE001
        log.exception("playground: could not delete session row %s", sid)
    audit(actor, "playground.delete", {"session": sid})
    return {"deleted": True, "session_id": sid}
