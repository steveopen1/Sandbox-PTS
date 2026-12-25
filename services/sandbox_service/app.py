"""Sandbox control-plane service (internal only; never exposed to the browser).

Owns:
  * sandbox lifecycle (create / list / get / renew / delete) on the configured provider;
  * the sandbox **template store** (name -> image, persisted as JSON, editable from the
    admin console) so an operator can switch the image (e.g. kali -> desktop -> other);
  * the **tools store**: files uploaded from the admin console (wordlists, custom tools)
    live in a host directory that is bind-mounted read-only at /opt/tools in every sandbox
    (new files are immediately visible in running sandboxes because it is a bind mount).
"""

import asyncio
import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from pydantic import BaseModel

from common import config
from sandbox_service.providers import CubeSandboxProvider, DockerLocalProvider, SandboxInfo, SandboxSpec

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("sandbox-service")

provider = None
registry: dict[str, SandboxInfo] = {}
# Warm pool: template name -> idle pre-started sandboxes ready to be claimed by a run.
pool: dict[str, list[SandboxInfo]] = {}
_pool_lock = asyncio.Lock()


# --------------------------------------------------------------------------- registry persistence
# Docker 容器标签创建后不可改：从预热池认领的容器标签仍是 artex.pooled=1 / 旧 expires_at。
# 若只依赖标签做重启对账，sandbox-service 一旦重启就会把「已认领、正在跑」的容器当作遗留空闲池
# 容器销毁（复现/对话调试会被误杀）。因此把 registry 快照落到 /data/sandboxes.json（与
# templates.json 同卷），启动时以快照里的归属、创建/过期时间为准，再与真实容器对账。

def _state_path() -> Path | None:
    tf = getattr(config, "SANDBOX_TEMPLATES_FILE", "") or ""
    return (Path(tf).parent / "sandboxes.json") if tf else None


def _state_save() -> None:
    p = _state_path()
    if p is None:
        return
    try:
        data = {sid: asdict(info) for sid, info in registry.items()}
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:  # noqa: BLE001
        log.exception("could not persist sandbox registry state")


def _state_load() -> dict:
    p = _state_path()
    if p is None or not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        log.exception("could not read sandbox registry state; falling back to container labels")
        return {}


def parse_image_map(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in (raw or "").split(","):
        key, sep, value = item.partition("=")
        if sep and key.strip() and value.strip():
            out[key.strip()] = value.strip()
    return out


def _allowed_sandbox_images() -> frozenset[str]:
    raw = getattr(config, "SANDBOX_ALLOWED_IMAGES", "") or ""
    return frozenset(p.strip() for p in raw.split(",") if p.strip())


def _is_approved_sandbox_image(image: str) -> bool:
    """Only curated base images may be shown/selected for customer sandbox templates."""
    value = (image or "").strip()
    return bool(value) and value in _allowed_sandbox_images()


def build_provider():
    if config.SANDBOX_PROVIDER == "docker":
        return DockerLocalProvider(
            image=config.SANDBOX_IMAGE,
            image_map=parse_image_map(config.SANDBOX_IMAGE_MAP),
            tools_dir=config.SANDBOX_TOOLS_DIR,
            network=config.SANDBOX_NETWORK,
            cu_port=config.SANDBOX_CU_PORT,
            vnc_port=config.SANDBOX_VNC_PORT,
            view_vnc_port=config.SANDBOX_VIEW_VNC_PORT,
            mem_limit=config.SANDBOX_MEM_LIMIT,
            nano_cpus=config.SANDBOX_NANO_CPUS,
            shm_size=config.SANDBOX_SHM_SIZE,
            pids_limit=config.SANDBOX_PIDS_LIMIT,
        )
    if config.SANDBOX_PROVIDER in ("cube", "e2b"):
        return CubeSandboxProvider()
    raise RuntimeError(f"unknown SANDBOX_PROVIDER: {config.SANDBOX_PROVIDER}")


def require_internal(x_internal_token: str = Header(default="")) -> None:
    if not hmac_compare(x_internal_token, config.INTERNAL_TOKEN):
        raise HTTPException(status_code=401, detail="invalid internal token")


def hmac_compare(a: str, b: str) -> bool:
    import hmac

    return hmac.compare_digest(a or "", b or "")


# --------------------------------------------------------------------------- template store

_TEMPLATES_LOCK = threading.Lock()
_MEM_TEMPLATES: dict | None = None


def _bootstrap_templates() -> dict:
    """Initial template list: from SANDBOX_IMAGE_MAP when set, else the single SANDBOX_IMAGE."""
    image_map = parse_image_map(config.SANDBOX_IMAGE_MAP)
    templates = [{"name": k, "image": v, "description": ""} for k, v in image_map.items()]
    if not templates:
        templates = [{"name": config.SANDBOX_TEMPLATE or "default",
                      "image": config.SANDBOX_IMAGE, "description": "default image"}]
    names = [t["name"] for t in templates]
    default = config.SANDBOX_TEMPLATE if config.SANDBOX_TEMPLATE in names else names[0]
    return {"default": default, "templates": templates}


def _normalize_templates(data: dict) -> dict:
    templates = []
    for t in data.get("templates") or []:
        if not isinstance(t, dict) or not t.get("name") or not t.get("image"):
            continue
        templates.append({"name": str(t["name"]).strip(), "image": str(t["image"]).strip(),
                          "description": str(t.get("description") or "")})
    if not templates:
        return _bootstrap_templates()
    names = [t["name"] for t in templates]
    default = str(data.get("default") or "").strip()
    if default not in names:
        default = names[0]
    dedup: dict[str, dict] = {}
    for t in templates:
        dedup[t["name"]] = t
    return {"default": default, "templates": list(dedup.values())}


def load_templates() -> dict:
    global _MEM_TEMPLATES
    path = config.SANDBOX_TEMPLATES_FILE
    with _TEMPLATES_LOCK:
        if not path:
            if _MEM_TEMPLATES is None:
                _MEM_TEMPLATES = _bootstrap_templates()
            return json.loads(json.dumps(_MEM_TEMPLATES))
        if not Path(path).is_file():
            data = _bootstrap_templates()
            _write_templates(path, data)
            return data
        try:
            data = _normalize_templates(json.loads(Path(path).read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            log.exception("template store %s is corrupt; falling back to bootstrap", path)
            data = _bootstrap_templates()
        return data


def _write_templates(path: str, data: dict) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def save_templates(data: dict) -> dict:
    global _MEM_TEMPLATES
    data = _normalize_templates(data)
    with _TEMPLATES_LOCK:
        path = config.SANDBOX_TEMPLATES_FILE
        if not path:
            _MEM_TEMPLATES = data
        else:
            _write_templates(path, data)
    return data


def resolve_template(name: str) -> tuple[str, str]:
    """Return (template_name, image) for the requested template; unknown -> the default template."""
    data = load_templates()
    by_name = {t["name"]: t for t in data["templates"]}
    requested = (name or "").strip() or "default"
    if requested not in by_name:
        requested = data["default"]
    return requested, by_name[requested]["image"]


# --------------------------------------------------------------------------- warm pool


def pool_template_name() -> str:
    """Template the warm pool pre-starts (SANDBOX_POOL_TEMPLATE, else the current default)."""
    if config.SANDBOX_POOL_TEMPLATE:
        try:
            return resolve_template(config.SANDBOX_POOL_TEMPLATE)[0]
        except Exception:  # noqa: BLE001
            pass
    return load_templates()["default"]


async def _spawn_pooled(tname: str) -> None:
    tname, image = resolve_template(tname)
    # Pool containers must not record while idle: the worker starts a run-scoped recorder at
    # claim time, so a recording never contains warm-pool idle time.
    spec = SandboxSpec(run_id="pool", template=tname, ttl_s=config.SANDBOX_POOL_AGE_S + 300,
                       image=image, env={"POOLED": "1", "RECORD": "0"})
    try:
        info = await provider.create_pooled(spec)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        log.exception("pool: failed to pre-warm template %s", tname)
        return
    info.pooled = True
    info.expires_at = time.time() + config.SANDBOX_POOL_AGE_S
    pool.setdefault(tname, []).append(info)
    log.info("pool: pre-warmed %s (template=%s image=%s)", info.sandbox_id, tname, image)


async def refill_pool() -> None:
    """Top the warm pool up to SANDBOX_POOL_SIZE (serialised, one spawn at a time)."""
    if config.SANDBOX_POOL_SIZE <= 0:
        return
    async with _pool_lock:
        tname = pool_template_name()
        have = len(pool.get(tname) or [])
        for _ in range(max(0, config.SANDBOX_POOL_SIZE - have)):
            await _spawn_pooled(tname)


# --------------------------------------------------------------------------- tools store


def _tools_root() -> Path:
    root = (config.SANDBOX_TOOLS_LOCAL_DIR or "").strip()
    if not root:
        raise HTTPException(status_code=400, detail="tools store is not configured (SANDBOX_TOOLS_DIR)")
    p = Path(root)
    p.mkdir(parents=True, exist_ok=True)
    return p.resolve()


def _safe_join(root: Path, rel: str) -> Path:
    rel = (rel or "").replace("\\", "/").strip().lstrip("/")
    parts = [x for x in rel.split("/") if x not in ("", ".")]
    if any(x == ".." for x in parts):
        raise HTTPException(status_code=400, detail="invalid path")
    target = (root.joinpath(*parts)).resolve()
    if target != root and root not in target.parents:
        raise HTTPException(status_code=400, detail="invalid path")
    return target


_UPLOAD_TMP_PREFIX = ".upload-"
_UPLOAD_TMP_SUFFIX = ".part"
_UPLOAD_TMP_MAX_AGE_S = 3600


def _is_upload_temp(name: str) -> bool:
    return name.startswith(_UPLOAD_TMP_PREFIX) and name.endswith(_UPLOAD_TMP_SUFFIX)


def _purge_stale_upload_parts(root: Path, max_age_s: int = _UPLOAD_TMP_MAX_AGE_S) -> int:
    """Remove old interrupted-upload scratch files from the bind-mounted tools store.

    Never touches a recent temp file because another request may still be streaming it.
    Returns the number of removed files.
    """
    removed = 0
    now = time.time()
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            if not _is_upload_temp(fn):
                continue
            fp = Path(dirpath) / fn
            try:
                if now - fp.stat().st_mtime < max_age_s:
                    continue
                fp.unlink()
                removed += 1
                log.warning("removed stale upload scratch file: %s", fp.relative_to(root))
            except OSError:
                log.exception("could not inspect/remove upload scratch file %s", fp)
    return removed


# --------------------------------------------------------------------------- reaper / lifespan


async def reaper_loop() -> None:
    while True:
        await asyncio.sleep(10)
        try:
            now = time.time()
            # 1) age out idle pool members and keep the pool topped up
            for tname, items in list(pool.items()):
                keep = []
                for info in items:
                    if now > info.expires_at:
                        log.info("reaping pooled sandbox %s (template %s)", info.sandbox_id, tname)
                        try:
                            await provider.destroy(info.sandbox_id)
                        except Exception:
                            log.exception("destroy failed for pooled %s", info.sandbox_id)
                            keep.append(info)  # keep tracking it so the next tick retries
                    else:
                        keep.append(info)
                pool[tname] = keep
            if config.SANDBOX_POOL_SIZE > 0:
                tname = pool_template_name()
                if len(pool.get(tname) or []) < config.SANDBOX_POOL_SIZE:
                    asyncio.create_task(refill_pool())
            # 2) expires run sandboxes
            for sandbox_id, info in list(registry.items()):
                if now > info.expires_at:
                    log.info("reaping expired sandbox %s (run %s)", sandbox_id, info.run_id)
                    try:
                        await provider.destroy(sandbox_id)
                    except Exception:
                        log.exception("destroy failed for %s", sandbox_id)
                        continue
                    registry.pop(sandbox_id, None)
                    _state_save()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("reaper error")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global provider
    provider = build_provider()
    # materialise the template store early (bootstraps the JSON file once)
    try:
        data = load_templates()
        log.info("templates: default=%s (%d entries, file=%s)",
                 data["default"], len(data["templates"]), config.SANDBOX_TEMPLATES_FILE or "<memory>")
    except Exception:  # noqa: BLE001
        log.exception("template store init failed")
    try:
        state = _state_load()
        for info in await provider.list_active():
            saved = state.get(info.sandbox_id) or {}
            if saved:
                # 认领/创建时写入的快照优先（容器标签无法改写）
                info.run_id = saved.get("run_id") or info.run_id
                info.owner = saved.get("owner") or info.owner
                info.template = saved.get("template") or info.template
                info.created_at = float(saved.get("created_at") or info.created_at)
                info.expires_at = float(saved.get("expires_at") or info.expires_at)
                info.pooled = bool(saved.get("pooled", False))
            if info.pooled:
                # really idle leftovers from a previous process are not tracked in the pool: discard
                await provider.destroy(info.sandbox_id)
                continue
            if info.expires_at > time.time():
                registry[info.sandbox_id] = info
            else:
                await provider.destroy(info.sandbox_id)
        _state_save()
    except Exception:
        log.exception("could not reconcile existing sandboxes at startup")
    try:
        if config.SANDBOX_TOOLS_LOCAL_DIR:
            _purge_stale_upload_parts(_tools_root())
    except Exception:
        log.exception("could not clean stale upload scratch files at startup")
    task = asyncio.create_task(reaper_loop())
    if config.SANDBOX_POOL_SIZE > 0:
        asyncio.create_task(refill_pool())
        log.info("warm pool enabled: size=%d template=%s max_age=%ss",
                 config.SANDBOX_POOL_SIZE, pool_template_name(), config.SANDBOX_POOL_AGE_S)
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="Artex Sandbox Service", version="0.2.0", lifespan=lifespan)


class RenewRequest(BaseModel):
    ttl_s: int = 300


class EgressRequest(BaseModel):
    enabled: bool = True


class TemplateBody(BaseModel):
    image: str
    description: str = ""


@app.get("/healthz")
async def healthz() -> dict:
    docker_ok = None
    if provider is not None and provider.name == "docker":
        try:
            docker_ok = bool(provider.client.ping())
        except Exception:
            docker_ok = False
    try:
        tpl = load_templates()
        tpl_info = {"default": tpl["default"], "count": len(tpl["templates"])}
    except Exception:  # noqa: BLE001
        tpl_info = None
    pool_info = None
    if config.SANDBOX_POOL_SIZE > 0:
        try:
            pname = pool_template_name()
            pool_info = {"size": config.SANDBOX_POOL_SIZE, "template": pname,
                         "ready": len(pool.get(pname) or [])}
        except Exception:  # noqa: BLE001
            pool_info = {"size": config.SANDBOX_POOL_SIZE, "template": None, "ready": 0}
    return {"ok": True, "provider": getattr(provider, "name", None), "active": len(registry),
            "docker_ok": docker_ok, "templates": tpl_info,
            "tools_dir": config.SANDBOX_TOOLS_DIR or None,
            "max_active": config.SANDBOX_MAX_ACTIVE or None, "pool": pool_info}


# --------------------------------------------------------------------------- sandboxes


@app.post("/sandboxes", status_code=201)
async def create_sandbox(spec: SandboxSpec, _: None = Depends(require_internal)) -> dict:
    try:
        tname, image = resolve_template(spec.template)
        spec.template = tname
        if image:
            spec.image = image
    except Exception:  # noqa: BLE001
        log.exception("template resolution failed; falling back to provider default image")
    active = sum(1 for i in registry.values() if not i.pooled)
    if config.SANDBOX_MAX_ACTIVE > 0 and active >= config.SANDBOX_MAX_ACTIVE:
        raise HTTPException(status_code=429,
                            detail=f"sandbox concurrency limit reached ({active}/{config.SANDBOX_MAX_ACTIVE})")
    claimed: SandboxInfo | None = None
    if config.SANDBOX_POOL_SIZE > 0:
        async with _pool_lock:
            items = pool.get(spec.template) or []
            if items:
                claimed = items.pop(0)
    if claimed is not None:
        if spec.egress_allow and hasattr(provider, "attach_egress"):
            try:
                await provider.attach_egress(claimed.sandbox_id)
            except Exception:  # noqa: BLE001
                log.exception("pooled sandbox %s: egress attach failed", claimed.sandbox_id)
        now = time.time()
        info = SandboxInfo(**{**asdict(claimed), "run_id": spec.run_id, "owner": spec.owner,
                              "created_at": now, "expires_at": now + max(60, int(spec.ttl_s)),
                              "pooled": False, "status": "running"})
        registry[info.sandbox_id] = info
        _state_save()
        log.info("claimed pooled sandbox %s for run %s (template=%s)", info.sandbox_id, spec.run_id, spec.template)
        asyncio.create_task(refill_pool())
        return info.to_public_dict()
    info = await provider.create(spec)
    registry[info.sandbox_id] = info
    _state_save()
    log.info("created sandbox %s for run %s (template=%s image=%s ttl=%ss)",
             info.sandbox_id, spec.run_id, spec.template, spec.image, spec.ttl_s)
    return info.to_public_dict()


async def _live_info(sandbox_id: str, drop_missing: bool = True) -> SandboxInfo | None:
    """registry 里的归属/创建时间/过期时间优先（认领自预热池的容器标签是旧的），
    但存活与否以真实容器为准：容器已退出/消失时把 registry 条目摘掉并视为不存在。"""
    info = registry.get(sandbox_id)
    live = await provider.get(sandbox_id)
    if live is None:
        if info is not None and drop_missing:
            registry.pop(sandbox_id, None)
            _state_save()
            log.info("sandbox %s is no longer running; dropped from registry", sandbox_id)
        return None
    return info or live


@app.get("/sandboxes")
async def list_sandboxes(stats: bool = False, _: None = Depends(require_internal)) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for sid in list(registry.keys()):
        info = await _live_info(sid)
        if info is None:
            continue
        d = info.to_public_dict()
        if stats and hasattr(provider, "stats"):
            try:
                d.update(await provider.stats(info.sandbox_id))
            except Exception:  # noqa: BLE001
                pass
        out.append(d)
        seen.add(d["sandbox_id"])
    # Warm-pool members stay outside `registry` until claimed, but operators still need
    # to see (and be able to destroy) idle pre-warmed containers.
    for items in list(pool.values()):
        for info in list(items):
            if info.sandbox_id in seen:
                continue
            d = info.to_public_dict()
            d["pooled"] = True
            if stats and hasattr(provider, "stats"):
                try:
                    d.update(await provider.stats(info.sandbox_id))
                except Exception:  # noqa: BLE001
                    pass
            out.append(d)
            seen.add(d["sandbox_id"])
    return out


@app.get("/sandboxes/{sandbox_id}")
async def get_sandbox(sandbox_id: str, _: None = Depends(require_internal)) -> dict:
    info = await _live_info(sandbox_id)
    if info is None:
        raise HTTPException(status_code=404, detail="sandbox not found")
    return info.to_public_dict()


@app.post("/sandboxes/{sandbox_id}/renew")
async def renew_sandbox(sandbox_id: str, body: RenewRequest, _: None = Depends(require_internal)) -> dict:
    info = await _live_info(sandbox_id)
    if info is None:
        raise HTTPException(status_code=404, detail="sandbox not found")
    info.expires_at = time.time() + max(30, min(int(body.ttl_s), 30 * 86400))
    registry[sandbox_id] = info
    _state_save()
    return info.to_public_dict()


@app.post("/sandboxes/{sandbox_id}/egress")
async def sandbox_egress(sandbox_id: str, body: EgressRequest, _: None = Depends(require_internal)) -> dict:
    """切换沙箱外网访问：接入/断开 <network>-egress 网桥（NAT 出站 + DNS）。
    对运行中的容器即时生效，所以在线会话可以随时切换联网状态。"""
    info = await _live_info(sandbox_id)
    if info is None:
        raise HTTPException(status_code=404, detail="sandbox not found")
    fn = getattr(provider, "attach_egress" if body.enabled else "detach_egress", None)
    if fn is None:
        raise HTTPException(status_code=501, detail="egress toggle is not supported by this provider")
    await fn(sandbox_id)
    info.egress = bool(body.enabled)
    registry[sandbox_id] = info
    _state_save()
    return info.to_public_dict()


@app.delete("/sandboxes/{sandbox_id}")
async def delete_sandbox(sandbox_id: str, _: None = Depends(require_internal)) -> dict:
    try:
        await provider.destroy(sandbox_id)
    except Exception as exc:
        log.exception("destroy %s failed", sandbox_id)
        # Keep the registry / pool entry so the reaper retries; the caller must not
        # believe capacity was freed when the container is still running.
        raise HTTPException(status_code=502, detail=f"failed to destroy sandbox: {exc}") from exc
    registry.pop(sandbox_id, None)
    removed_pool = False
    for tname, items in list(pool.items()):
        kept = [i for i in items if i.sandbox_id != sandbox_id]
        if len(kept) != len(items):
            removed_pool = True
        pool[tname] = kept
    _state_save()
    if removed_pool and config.SANDBOX_POOL_SIZE > 0:
        asyncio.create_task(refill_pool())
    return {"deleted": True, "sandbox_id": sandbox_id}


@app.post("/sandboxes/{sandbox_id}/ensure-view")
async def ensure_view(sandbox_id: str, _: None = Depends(require_internal)) -> dict:
    """幂等拉起沙箱内的只读观看端点（x11vnc -viewonly 5901 + websockify 6081）。

    网关的实时画面与分享链接都经这个端口，只读由 x11vnc 服务端强制；旧的 6080/5900
    控制口只留在容器网络内部。旧沙箱（镜像未改）首次观看时也会被这里补起。"""
    info = await _live_info(sandbox_id)
    if info is None:
        raise HTTPException(status_code=404, detail="sandbox not found")
    fn = getattr(provider, "ensure_view_vnc", None)
    if fn is None:
        raise HTTPException(status_code=501, detail="view-only vnc is not supported by this provider")
    out = await fn(sandbox_id)
    return {"sandbox_id": sandbox_id, **out}


# --------------------------------------------------------------------------- templates API


@app.get("/templates")
async def get_templates(_: None = Depends(require_internal)) -> dict:
    data = load_templates()
    data["file"] = config.SANDBOX_TEMPLATES_FILE or None
    return data


@app.put("/templates/{name}")
async def put_template(name: str, body: TemplateBody, _: None = Depends(require_internal)) -> dict:
    name = name.strip()
    image = body.image.strip()
    if not name or not image:
        raise HTTPException(status_code=400, detail="name and image are required")
    if not _is_approved_sandbox_image(image):
        raise HTTPException(status_code=400, detail="image is not an approved sandbox base image")
    data = load_templates()
    templates = [t for t in data["templates"] if t["name"] != name]
    templates.append({"name": name, "image": image, "description": body.description.strip()})
    data["templates"] = templates
    return save_templates(data)


@app.post("/templates/{name}/default")
async def set_default_template(name: str, _: None = Depends(require_internal)) -> dict:
    data = load_templates()
    if name not in {t["name"] for t in data["templates"]}:
        raise HTTPException(status_code=404, detail="template not found")
    data["default"] = name
    return save_templates(data)


@app.delete("/templates/{name}")
async def delete_template(name: str, _: None = Depends(require_internal)) -> dict:
    data = load_templates()
    if name == data["default"]:
        raise HTTPException(status_code=409, detail="cannot delete the default template; set another default first")
    data["templates"] = [t for t in data["templates"] if t["name"] != name]
    return save_templates(data)


@app.get("/images")
async def list_images(_: None = Depends(require_internal)) -> list[dict]:
    """Local docker images usable for templates (empty when the provider is not docker)."""
    if provider is None or getattr(provider, "name", "") != "docker":
        return []

    def _ls() -> list[dict]:
        out = []
        for img in provider.client.images.list():
            tags = [t for t in (img.tags or []) if t and not t.startswith("<none>") and _is_approved_sandbox_image(t)]
            if not tags:
                continue  # skip dangling/untagged intermediate layers
            out.append({"id": img.short_id, "tags": tags,
                        "size": int((img.attrs or {}).get("Size") or 0),
                        "created": (img.attrs or {}).get("Created", "")})
        out.sort(key=lambda x: x["tags"][0] if x["tags"] else "")
        return out

    return await asyncio.to_thread(_ls)


# --------------------------------------------------------------------------- tools API


@app.get("/tools")
async def list_tools(_: None = Depends(require_internal)) -> dict:
    root = _tools_root()
    try:
        _purge_stale_upload_parts(root)
    except Exception:
        log.exception("could not clean stale upload scratch files")
    files = []
    directories = []
    for dirpath, dirnames, filenames in os.walk(root):
        for dn in dirnames:
            directories.append(str((Path(dirpath) / dn).relative_to(root)).replace("\\", "/"))
        for fn in filenames:
            if _is_upload_temp(fn):
                continue  # in-flight atomic upload, not a tool-library entry
            fp = Path(dirpath) / fn
            try:
                st = fp.stat()
            except OSError:
                continue
            files.append({"path": str(fp.relative_to(root)).replace("\\", "/"),
                          "size": st.st_size, "mtime": st.st_mtime,
                          "executable": bool(st.st_mode & 0o111)})
    files.sort(key=lambda x: x["path"])
    directories.sort()
    return {"dir": str(root), "host_dir": config.SANDBOX_TOOLS_DIR or None,
            "mount": "/opt/tools", "files": files, "directories": directories}


@app.post("/tools/upload", status_code=201)
async def upload_tool(file: UploadFile = File(...), dir: str = Form(""),
                      _: None = Depends(require_internal)) -> dict:
    root = _tools_root()
    try:
        _purge_stale_upload_parts(root)
    except Exception:
        log.exception("could not clean stale upload scratch files")
    rel_dir = _safe_join(root, dir) if dir else root
    filename = Path(file.filename or "file").name
    if not filename or filename in (".", ".."):
        raise HTTPException(status_code=400, detail="invalid filename")
    target = _safe_join(root, str((rel_dir / filename).relative_to(root)))
    target.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    mode = 0o644
    digest = hashlib.sha256()
    tmp_path: Path | None = None
    try:
        # Write beside the target, then atomically replace it. A sandbox reader never sees a
        # half-written/truncated upload and a failed overwrite leaves the previous file intact.
        # The temp name is dot-prefixed and filtered from /tools listing; it lives on the same
        # bind-mounted filesystem, so os.replace is atomic. Never write through a symlink.
        with tempfile.NamedTemporaryFile(mode="wb", dir=str(target.parent), prefix=".upload-", suffix=".part", delete=False) as out:
            tmp_path = Path(out.name)
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                if size == 0 and (chunk.startswith(b"\x7fELF") or chunk.startswith(b"#!")):
                    # Uploaded binaries/shebang scripts are tools the agent should be able to run.
                    # Wordlists and other data remain 0644. /opt/tools itself stays read-only.
                    mode = 0o755
                size += len(chunk)
                if size > 512 * 1024 * 1024:
                    raise HTTPException(status_code=413, detail="file too large (limit 512MB)")
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, target)
        tmp_path = None
    except HTTPException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise
    except OSError as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        log.exception("tool upload failed: %s", target.relative_to(root))
        raise HTTPException(status_code=500, detail=f"failed to store tool file: {exc.strerror or type(exc).__name__}") from exc
    sha256 = digest.hexdigest()
    log.info("tool uploaded: %s (%d bytes, mode %o, sha256=%s)", target.relative_to(root), size, mode, sha256[:16])
    return {"path": str(target.relative_to(root)).replace("\\", "/"), "size": size,
            "executable": bool(mode & 0o111), "mode": f"{mode:04o}", "sha256": sha256}


@app.delete("/tools")
async def delete_tool(path: str, _: None = Depends(require_internal)) -> dict:
    root = _tools_root()
    target = _safe_join(root, path)
    if target == root:
        raise HTTPException(status_code=400, detail="refusing to delete the tools root")
    if target.is_dir():
        import shutil

        shutil.rmtree(target)
    elif target.is_file():
        target.unlink()
    else:
        raise HTTPException(status_code=404, detail="tool not found")
    log.info("tool deleted: %s", path)
    return {"deleted": True, "path": path}
