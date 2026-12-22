"""Environment-driven configuration shared by all services."""

import base64
import json
import os


def _bool(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


NATS_URL = os.getenv("NATS_URL", "nats://localhost:4222")
STREAM_VULN = "ARTEX_VULN"
STREAM_REPRO = "ARTEX_REPRO"

GATEWAY_URL = os.getenv("GATEWAY_URL", "http://localhost:8080")
SANDBOX_SERVICE_URL = os.getenv("SANDBOX_SERVICE_URL", "http://localhost:8090")

# Shared secrets (override in .env for anything that is not a local demo).
GATEWAY_API_KEY = os.getenv("GATEWAY_API_KEY", "dev-ingest-key")
INTERNAL_TOKEN = os.getenv("INTERNAL_TOKEN", "dev-internal-token")
VIEW_TOKEN_SECRET = os.getenv("VIEW_TOKEN_SECRET", "dev-view-token-secret")
CALLBACK_SECRET = os.getenv("CALLBACK_SECRET", "dev-callback-secret")

DB_PATH = os.getenv("DB_PATH", "/data/artex.db")
EVIDENCE_DIR = os.getenv("EVIDENCE_DIR", "/evidence")
WEB_DIR = os.getenv("WEB_DIR", "/web")

# Demo endpoints are opt-in. Production compose/.env set DEMO_MODE=0 explicitly;
# this fallback keeps a bare local process from reopening demo routes by accident.
DEMO_MODE = _bool("DEMO_MODE", "0")
DEMO_CALLBACK_URL = os.getenv("DEMO_CALLBACK_URL", "http://gateway:8080/api/v1/demo/callback-sink")

# Sandbox control plane.
SANDBOX_PROVIDER = os.getenv("SANDBOX_PROVIDER", "docker")
SANDBOX_IMAGE = os.getenv("SANDBOX_IMAGE", "artex/sandbox-desktop:dev")
# Optional per-template images: "kali=artex/sandbox-kali:dev,default=artex/sandbox-desktop:dev".
# The run's policy.template (default SANDBOX_TEMPLATE) selects the image.
SANDBOX_IMAGE_MAP = os.getenv("SANDBOX_IMAGE_MAP", "")
# Customer-facing template UI only exposes explicitly approved sandbox base images.
# Comma-separated exact image:tag entries; do not expose every local Docker image.
SANDBOX_ALLOWED_IMAGES = os.getenv(
    "SANDBOX_ALLOWED_IMAGES",
    "artex/sandbox-kali:dev,artex/sandbox-desktop:dev",
)
# Optional host directory mounted read-only at /opt/tools in every sandbox
# (extra binaries, wordlists, catalog.d/*.json one-click launchers).
# Must be a HOST path (the docker daemon resolves the bind mount); the sandbox-service
# container mounts the same path at the same location so the admin API can manage files.
SANDBOX_TOOLS_DIR = os.getenv("SANDBOX_TOOLS_DIR", "")
# Where sandbox-service reads/writes tool files (defaults to SANDBOX_TOOLS_DIR).
SANDBOX_TOOLS_LOCAL_DIR = os.getenv("SANDBOX_TOOLS_LOCAL_DIR", "") or SANDBOX_TOOLS_DIR
# JSON file persisting sandbox templates (name -> image) editable from the admin console.
# Empty value = templates kept in memory only (bootstrapped from SANDBOX_IMAGE_MAP).
SANDBOX_TEMPLATES_FILE = os.getenv("SANDBOX_TEMPLATES_FILE", "")
SANDBOX_NETWORK = os.getenv("SANDBOX_NETWORK", "artex-sandboxes")
SANDBOX_TEMPLATE = os.getenv("SANDBOX_TEMPLATE", "default")
SANDBOX_CU_PORT = int(os.getenv("SANDBOX_CU_PORT", "3211"))
SANDBOX_VNC_PORT = int(os.getenv("SANDBOX_VNC_PORT", "6080"))
# 只读观看端点：沙箱内第二组 x11vnc -viewonly(5901) + websockify(6081)。网关的实时画面与分享
# 链接都连这个端口，只读由 x11vnc 服务端强制（noVNC 的 view_only 只是前端开关）。
SANDBOX_VIEW_VNC_PORT = int(os.getenv("SANDBOX_VIEW_VNC_PORT", "6081"))
SANDBOX_DEFAULT_TTL_S = int(os.getenv("SANDBOX_DEFAULT_TTL_S", "900"))
SANDBOX_MEM_LIMIT = os.getenv("SANDBOX_MEM_LIMIT", "3g")
SANDBOX_NANO_CPUS = int(os.getenv("SANDBOX_NANO_CPUS", "3000000000"))
# /dev/shm for Chromium/Burp (default docker 64m is too small) and process ceiling.
SANDBOX_SHM_SIZE = os.getenv("SANDBOX_SHM_SIZE", "512m")
SANDBOX_PIDS_LIMIT = int(os.getenv("SANDBOX_PIDS_LIMIT", "1024") or 1024)
# Concurrency guard: 0 = unlimited. Above the cap POST /sandboxes answers 429.
SANDBOX_MAX_ACTIVE = int(os.getenv("SANDBOX_MAX_ACTIVE", "0") or 0)
# Warm pool: pre-started idle containers for one template (claimed instantly by new runs).
SANDBOX_POOL_SIZE = int(os.getenv("SANDBOX_POOL_SIZE", "0") or 0)
SANDBOX_POOL_AGE_S = int(os.getenv("SANDBOX_POOL_AGE_S", "1800") or 1800)
# Template to pre-warm; empty = the current default template.
SANDBOX_POOL_TEMPLATE = os.getenv("SANDBOX_POOL_TEMPLATE", "").strip()
# Optional separate key for admin mutations (falls back to GATEWAY_API_KEY when unset).
ADMIN_API_KEY = os.getenv("ADMIN_API_KEY", "").strip()
# ALKAID JWT（HS256）共享密钥文件（Compose 默认只读挂载到 /run/secrets/alkaid_jwt.key）。存在时网关同时接受
# ALKAID 登录态（Cookie alkaid_token / Authorization: Bearer），控制台任何入口都无需再输 Key。
ALKAID_JWT_KEY_FILE = os.getenv("ALKAID_JWT_KEY_FILE", "/run/secrets/alkaid_jwt.key")

# Computer-use backend used by the report agent:
#   cua  = official cua-sandbox SDK (python) against cua-spacesd in the sandbox (default)
#   http = legacy project daemon cu_agent.py HTTP API (kept for comparison)
CU_BACKEND = os.getenv("CU_BACKEND", "cua").lower()

# Report agent.
PLANNER = os.getenv("PLANNER", "auto").lower()  # auto | scripted | llm | computer_agent (Cua ComputerAgent loop)
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "deepseek-chat")
LLM_IMAGE_MAX_WIDTH = int(os.getenv("LLM_IMAGE_MAX_WIDTH", "1024"))
LLM_HISTORY_IMAGES = int(os.getenv("LLM_HISTORY_IMAGES", "6"))
# Optional request shaping for OpenAI-compatible gateways:
#   LLM_MAX_TOKENS      >0 sends max_tokens (0 = omit, server default)
#   LLM_USER_AGENT      some gateways (Cloudflare-fronted) reject python-httpx/urllib UAs
#   LLM_SESSION_HEADER  header name that must carry a per-session id, e.g. opencode.ai's
#                       "x-opencode-session" (ALKAID llm_profiles.session_header_key)
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "0"))
LLM_USER_AGENT = os.getenv("LLM_USER_AGENT", "artex-repro-agent/1.0")
LLM_SESSION_HEADER = os.getenv("LLM_SESSION_HEADER", "").strip()


def _load_llm_profiles() -> list[dict]:
    """Selectable OpenAI-compatible model profiles (ALKAID-compatible shape).

    Configuration is optional. Without it the existing single LLM_* settings are
    exposed as one default profile. Production can supply a JSON array through
    LLM_PROFILES_JSON or LLM_PROFILES_B64 (base64 is convenient for .env because
    it safely carries keys with punctuation). Secrets stay server-side; the admin
    API only returns id/name/format/model/is_default.
    """
    raw = os.getenv("LLM_PROFILES_B64", "").strip() or os.getenv("LLM_PROFILES_JSON", "").strip()
    if not raw:
        return [{
            "id": "default", "name": LLM_MODEL, "format": "openai", "model": LLM_MODEL,
            "base_url": LLM_BASE_URL, "api_key": LLM_API_KEY,
            "user_agent": LLM_USER_AGENT, "session_header_key": LLM_SESSION_HEADER,
            "max_tokens": LLM_MAX_TOKENS, "is_default": True,
        }]
    try:
        if os.getenv("LLM_PROFILES_B64", "").strip():
            raw = base64.b64decode(raw).decode("utf-8")
        data = json.loads(raw)
        rows = data.get("profiles", []) if isinstance(data, dict) else data
        profiles: list[dict] = []
        seen: set[str] = set()
        for i, p in enumerate(rows):
            if not isinstance(p, dict):
                continue
            pid = str(p.get("id") or f"profile-{i + 1}").strip()
            if not pid or pid in seen:
                continue
            seen.add(pid)
            fmt = str(p.get("format") or "openai").strip().lower()
            model = str(p.get("model") or LLM_MODEL).strip()
            profiles.append({
                "id": pid,
                "name": str(p.get("name") or pid).strip(),
                "format": fmt if fmt in ("openai", "anthropic") else "openai",
                "model": model,
                "base_url": str(p.get("base_url") or LLM_BASE_URL).strip(),
                "api_key": str(p.get("api_key") or LLM_API_KEY),
                "user_agent": str(p.get("user_agent") or LLM_USER_AGENT),
                "session_header_key": str(p.get("session_header_key") or "").strip(),
                "max_tokens": int(p.get("max_tokens") or 0),
                "is_default": bool(p.get("is_default")),
            })
        if not profiles:
            raise ValueError("empty profile list")
        if not any(p["is_default"] for p in profiles):
            profiles[0]["is_default"] = True
        return profiles
    except Exception as exc:  # noqa: BLE001 - never echo secrets from malformed config
        raise RuntimeError(f"invalid LLM_PROFILES configuration: {type(exc).__name__}") from None


LLM_PROFILES = _load_llm_profiles()
KEEP_SANDBOX = _bool("KEEP_SANDBOX", "0")
