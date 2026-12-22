"""Sandbox providers.

``DockerLocalProvider`` is the implemented single-node backend: one unprivileged
container per run on a dedicated Docker network, no published ports, reachable
only by the gateway and the report-agent.

``CubeSandboxProvider`` is the documented upgrade path (CubeSandbox exposes an
E2B-compatible API). It is a deliberate stub: every method raises until it is
implemented and exercised against a real CubeSandbox deployment.
"""

import asyncio
import logging
import secrets
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field

import httpx

log = logging.getLogger("sandbox")


@dataclass
class SandboxSpec:
    run_id: str
    template: str = "default"
    ttl_s: int = 900
    egress_allow: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    # Resolved image for ``template`` (set by the sandbox service from the template store);
    # when empty the provider falls back to SANDBOX_IMAGE_MAP / SANDBOX_IMAGE.
    image: str | None = None
    # Free-form owner tag (e.g. ALKAID finding id / caller) recorded on the container label.
    owner: str = ""


@dataclass
class SandboxInfo:
    sandbox_id: str
    container_name: str
    cu_url: str
    cu_token: str
    vnc_host: str
    vnc_port: int
    run_id: str
    created_at: float
    expires_at: float
    provider: str
    status: str = "running"
    template: str = ""
    image: str = ""
    owner: str = ""
    pooled: bool = False
    egress: bool = False

    def to_public_dict(self) -> dict:
        """Everything the report-agent / gateway needs; never exposed to browsers."""
        data = asdict(self)
        data.pop("container_name", None)
        return data


class SandboxProvider(ABC):
    name: str = "abstract"

    @abstractmethod
    async def create(self, spec: SandboxSpec) -> SandboxInfo: ...

    @abstractmethod
    async def get(self, sandbox_id: str) -> SandboxInfo | None: ...

    @abstractmethod
    async def list_active(self) -> list[SandboxInfo]: ...

    @abstractmethod
    async def destroy(self, sandbox_id: str) -> None: ...


class DockerLocalProvider(SandboxProvider):
    name = "docker"

    def __init__(self, image: str, network: str, cu_port: int = 8765, vnc_port: int = 6080,
                 mem_limit: str = "3g", nano_cpus: int = 3_000_000_000, ready_timeout_s: float = 90.0,
                 tools_dir: str = "", image_map: dict[str, str] | None = None,
                 shm_size: str = "512m", pids_limit: int = 1024, view_vnc_port: int = 6081):
        self.image = image
        self.image_map = dict(image_map or {})
        self.tools_dir = (tools_dir or "").strip()
        self.network = network
        self.cu_port = cu_port
        self.vnc_port = vnc_port
        # 只读观看端点（x11vnc -viewonly 5901 + websockify <view_vnc_port>），见 docs §13.40
        self.view_vnc_port = view_vnc_port
        self.mem_limit = mem_limit
        self.nano_cpus = nano_cpus
        self.shm_size = shm_size
        self.pids_limit = pids_limit
        self.ready_timeout_s = ready_timeout_s
        self._client = None

    # -- docker client (lazy so the service starts even if the daemon is briefly down)
    @property
    def client(self):
        if self._client is None:
            import docker

            client = docker.from_env()
            client.ping()
            self._client = client
        return self._client

    def _ensure_network(self) -> None:
        import docker

        try:
            self.client.networks.get(self.network)
        except docker.errors.NotFound:
            self.client.networks.create(self.network, driver="bridge")

    def _ensure_egress_network(self) -> str:
        # 出网网络：非 internal 的 bridge，提供 NAT 出站 + DNS。仅当 spec.egress_allow
        # 非空（显式授权目标）时把沙箱额外接入此网；内网 self.network 仍供网关 CU 连接。
        import docker

        name = self.network + "-egress"
        try:
            self.client.networks.get(name)
        except docker.errors.NotFound:
            self.client.networks.create(name, driver="bridge", internal=False)
        return name

    def _info_from_container(self, container) -> SandboxInfo:
        labels = container.labels or {}
        name = container.name
        return SandboxInfo(
            sandbox_id=labels.get("artex.sandbox_id", name.removeprefix("artex-")),
            container_name=name,
            cu_url=f"http://{name}:{self.cu_port}",
            cu_token=labels.get("artex.cu_token", ""),
            vnc_host=name,
            vnc_port=self.vnc_port,
            run_id=labels.get("artex.run_id", ""),
            created_at=float(labels.get("artex.created_at") or 0.0),
            expires_at=float(labels.get("artex.expires_at") or 0.0),
            provider=self.name,
            status=getattr(container, "status", "running") or "running",
            template=labels.get("artex.template", ""),
            image=labels.get("artex.image", ""),
            owner=labels.get("artex.owner", ""),
            pooled=labels.get("artex.pooled", "") == "1",
            egress=bool(
                (((getattr(container, "attrs", None) or {}).get("NetworkSettings", {}) or {}).get("Networks") or {})
                .get(self.network + "-egress")
            ),
        )

    def _create_container(self, spec: SandboxSpec, pooled: bool = False) -> SandboxInfo:
        self._ensure_network()
        sandbox_id = "sbx-" + uuid.uuid4().hex[:12]
        name = f"artex-{sandbox_id}"
        cu_token = secrets.token_urlsafe(24)
        now = time.time()
        expires = now + max(60, int(spec.ttl_s))
        image = spec.image or self.image_map.get(spec.template, self.image)
        extra = {}
        if self.tools_dir:
            extra["volumes"] = {self.tools_dir: {"bind": "/opt/tools", "mode": "ro"}}
        container = self.client.containers.run(
            image,
            name=name,
            detach=True,
            network=self.network,
            environment={
                "CU_TOKEN": cu_token,
                "RUN_ID": spec.run_id,
                "SANDBOX_TEMPLATE": spec.template,
                **spec.env,
            },
            labels={
                "artex.sandbox": "1",
                "artex.sandbox_id": sandbox_id,
                "artex.run_id": spec.run_id,
                "artex.cu_token": cu_token,
                "artex.created_at": f"{now:.0f}",
                "artex.expires_at": f"{expires:.0f}",
                "artex.template": spec.template,
                "artex.image": image,
                "artex.owner": spec.owner,
                "artex.pooled": "1" if pooled else "0",
            },
            mem_limit=self.mem_limit,
            nano_cpus=self.nano_cpus,
            pids_limit=self.pids_limit,
            shm_size=self.shm_size,
            auto_remove=False,
            restart_policy={"Name": "no"},
            security_opt=["no-new-privileges:true"],
            cap_drop=["ALL"],
            **extra,
        )
        if spec.egress_allow:
            self._connect_egress(container)
        try:
            container.reload()
        except Exception:  # noqa: BLE001
            pass
        return self._info_from_container(container)

    def _connect_egress(self, container) -> None:
        try:
            egress_net = self._ensure_egress_network()
            self.client.networks.get(egress_net).connect(container)
        except Exception:  # noqa: BLE001
            log.exception("could not attach %s to the egress network", getattr(container, "name", "?"))

    def _attach_egress_sync(self, sandbox_id: str) -> None:
        container = self.client.containers.get(f"artex-{sandbox_id}")
        self._connect_egress(container)

    async def attach_egress(self, sandbox_id: str) -> None:
        """Attach a (pooled) sandbox to the egress network once a run needs outbound access."""
        await asyncio.to_thread(self._attach_egress_sync, sandbox_id)

    def _disconnect_egress(self, container) -> None:
        try:
            self.client.networks.get(self.network + "-egress").disconnect(container)
        except Exception:  # noqa: BLE001
            log.debug("could not detach %s from the egress network", getattr(container, "name", "?"))

    def _detach_egress_sync(self, sandbox_id: str) -> None:
        container = self.client.containers.get(f"artex-{sandbox_id}")
        self._disconnect_egress(container)

    async def detach_egress(self, sandbox_id: str) -> None:
        """Detach a sandbox from the egress network again (back to internal-only)."""
        await asyncio.to_thread(self._detach_egress_sync, sandbox_id)

    def _stats_sync(self, sandbox_id: str) -> dict:
        try:
            container = self.client.containers.get(f"artex-{sandbox_id}")
            s = container.stats(stream=False)
            cpu = s.get("cpu_stats", {}) or {}
            pre = s.get("precpu_stats", {}) or {}
            cpu_delta = (cpu.get("cpu_usage", {}).get("total_usage", 0) or 0) - \
                        (pre.get("cpu_usage", {}).get("total_usage", 0) or 0)
            sys_delta = (cpu.get("system_cpu_usage", 0) or 0) - (pre.get("system_cpu_usage", 0) or 0)
            ncpu = cpu.get("online_cpus") or len(cpu.get("cpu_usage", {}).get("percpu_usage") or []) or 1
            cpu_pct = round((cpu_delta / sys_delta) * ncpu * 100, 1) if sys_delta > 0 else 0.0
            mem_usage = (s.get("memory_stats", {}) or {}).get("usage", 0) or 0
            return {"cpu_pct": cpu_pct, "mem_mb": round(mem_usage / 1048576, 1)}
        except Exception:  # noqa: BLE001
            return {}

    async def stats(self, sandbox_id: str) -> dict:
        return await asyncio.to_thread(self._stats_sync, sandbox_id)

    async def _wait_ready(self, info: SandboxInfo) -> bool:
        deadline = time.monotonic() + self.ready_timeout_s
        url = f"{info.cu_url}/health"
        headers = {"Authorization": f"Bearer {info.cu_token}"}
        async with httpx.AsyncClient(timeout=3.0) as client:
            while time.monotonic() < deadline:
                try:
                    resp = await client.get(url, headers=headers)
                    # cua-spacesd answers 204 on /health; the legacy daemon answers 200.
                    if resp.status_code in (200, 204):
                        return True
                except Exception:
                    pass
                await asyncio.sleep(0.5)
        return False

    async def create(self, spec: SandboxSpec) -> SandboxInfo:
        info = await asyncio.to_thread(self._create_container, spec)
        if not await self._wait_ready(info):
            await self.destroy(info.sandbox_id)
            raise RuntimeError(f"sandbox {info.sandbox_id} did not become ready within {self.ready_timeout_s:.0f}s")
        return info

    async def create_pooled(self, spec: SandboxSpec) -> SandboxInfo:
        """Create an idle pre-warmed container (labelled artex.pooled=1, no run attached yet)."""
        info = await asyncio.to_thread(self._create_container, spec, True)
        if not await self._wait_ready(info):
            await self.destroy(info.sandbox_id)
            raise RuntimeError(f"pooled sandbox {info.sandbox_id} did not become ready in {self.ready_timeout_s:.0f}s")
        return info

    def _get_sync(self, sandbox_id: str) -> SandboxInfo | None:
        import docker

        try:
            container = self.client.containers.get(f"artex-{sandbox_id}")
        except docker.errors.NotFound:
            return None
        except Exception:
            self._client = None
            raise
        # 容器还在但没在跑（宿主机重启/守护进程重启后沙箱容器以 255 退出，没有重启策略）——
        # 对调用方等同于沙箱已消失：registry 里的旧条目不能再被当成存活会话返回。
        status = getattr(container, "status", "") or ""
        if status != "running":
            return None
        return self._info_from_container(container)

    async def get(self, sandbox_id: str) -> SandboxInfo | None:
        return await asyncio.to_thread(self._get_sync, sandbox_id)

    def _list_sync(self) -> list[SandboxInfo]:
        containers = self.client.containers.list(filters={"label": "artex.sandbox=1"})
        return [self._info_from_container(c) for c in containers]

    async def list_active(self) -> list[SandboxInfo]:
        return await asyncio.to_thread(self._list_sync)

    def _destroy_sync(self, sandbox_id: str) -> None:
        import docker

        try:
            container = self.client.containers.get(f"artex-{sandbox_id}")
            container.remove(force=True)
        except docker.errors.NotFound:
            pass

    async def destroy(self, sandbox_id: str) -> None:
        await asyncio.to_thread(self._destroy_sync, sandbox_id)

    # ---- 只读观看端点（docs §13.40）----------------------------------------------
    # 实时画面与分享链接统一连 <view_vnc_port>：沙箱里多起一组 x11vnc -viewonly(5901) +
    # websockify(6081)。-viewonly 由 x11vnc 在协议层丢弃所有输入事件，所以拿到观看令牌
    # 的人（包括分享给的外部同事）能看不能动；noVNC 的 view_only=true 只是前端开关。
    def _ensure_view_sync(self, sandbox_id: str) -> dict:
        port = int(self.view_vnc_port)
        # 用 python 直接判端口 + Popen 拉起（start_new_session 脱离 exec 会话）；不用 pgrep 判活：
        # `sh -c "... x11vnc ... rfbport 5901 ..."` 的脚本正文会命中 pgrep -f 自己的父 shell。
        script = (
            "import os, socket, subprocess, sys, time\n"
            "def up(p):\n"
            "    s = socket.socket(); s.settimeout(0.5)\n"
            "    try:\n"
            "        return s.connect_ex(('127.0.0.1', p)) == 0\n"
            "    finally:\n"
            "        s.close()\n"
            "def spawn(args, log):\n"
            "    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=open(log, 'wb'),\n"
            "                     stderr=subprocess.STDOUT, start_new_session=True)\n"
            "disp = os.environ.get('DISPLAY') or ':99'\n"
            "if not up(5901):\n"
            "    spawn(['x11vnc', '-display', disp, '-viewonly', '-nopw', '-forever', '-shared', '-localhost',\n"
            "           '-quiet', '-rfbport', '5901', '-threads', '-wait', '5', '-defer', '5'], '/tmp/x11vnc-view.log')\n"
            f"if not up({port}):\n"
            f"    spawn(['websockify', '--web', '/usr/share/novnc', '{port}', '127.0.0.1:5901'], '/tmp/websockify-view.log')\n"
            "for _ in range(30):\n"
            f"    if up(5901) and up({port}):\n"
            "        print('VIEW_READY'); sys.exit(0)\n"
            "    time.sleep(0.2)\n"
            "print('VIEW_PENDING'); sys.exit(1)\n"
        )
        container = self.client.containers.get(f"artex-{sandbox_id}")
        res = container.exec_run(["python3", "-c", script])
        out = (res.output or b"").decode("utf-8", "replace").strip()
        return {"ready": "VIEW_READY" in out, "view_port": port, "output": out[-200:]}

    async def ensure_view_vnc(self, sandbox_id: str) -> dict:
        return await asyncio.to_thread(self._ensure_view_sync, sandbox_id)


class CubeSandboxProvider(SandboxProvider):
    """Upgrade path: CubeSandbox (RustVMM + KVM MicroVM, E2B-compatible API).

    Intended mapping once implemented and verified against a live CubeSandbox:
      * ``create``  -> E2B SDK ``Sandbox.create(template=<desktop template>)`` and a
                       sandbox-side computer-use daemon reachable via the sandbox host.
      * ``destroy`` -> ``sandbox.kill()``.
      * egress      -> CubeSandbox network policy derived from ``spec.egress_allow``.
    Not exercised in this repository; the Docker backend is the working prototype.
    """

    name = "cube"

    def __init__(self, *_, **__):
        self.enabled = False

    def _not_ready(self) -> None:
        raise NotImplementedError(
            "CubeSandboxProvider is a documented stub. Point SANDBOX_PROVIDER=docker for the "
            "prototype, or implement this class against the E2B-compatible CubeSandbox SDK."
        )

    async def create(self, spec: SandboxSpec) -> SandboxInfo:
        self._not_ready()

    async def get(self, sandbox_id: str) -> SandboxInfo | None:
        self._not_ready()

    async def list_active(self) -> list[SandboxInfo]:
        self._not_ready()

    async def destroy(self, sandbox_id: str) -> None:
        self._not_ready()
