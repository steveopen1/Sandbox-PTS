"""HTTP client for the in-sandbox computer-use daemon (cu_agent.py)."""

import httpx


class CuClient:
    def __init__(self, base_url: str, token: str):
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {token}"},
            timeout=httpx.Timeout(120.0, connect=5.0),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def health(self) -> dict:
        resp = await self._http.get("/health")
        resp.raise_for_status()
        return resp.json()

    async def screenshot(self) -> bytes:
        resp = await self._http.post("/screenshot", json={})
        resp.raise_for_status()
        return resp.content

    async def act(self, actions: list[dict]) -> list[dict]:
        resp = await self._http.post("/actions", json={"actions": actions})
        resp.raise_for_status()
        return resp.json().get("results", [])

    async def execute(self, cmd: str, timeout_s: float = 30.0) -> dict:
        resp = await self._http.post("/exec", json={"cmd": cmd, "timeout_s": timeout_s})
        resp.raise_for_status()
        return resp.json()

    async def fingerprint(self) -> dict:
        resp = await self._http.get("/env")
        resp.raise_for_status()
        return resp.json()

    async def stop_recording(self) -> dict:
        resp = await self._http.post("/recording/stop", timeout=90.0)
        resp.raise_for_status()
        return resp.json()

    async def recording(self) -> bytes:
        resp = await self._http.get("/recording", timeout=300.0)
        resp.raise_for_status()
        return resp.content
