"""Thin async wrapper around NATS JetStream used by every service."""

import asyncio
import logging

import nats
from nats.js.api import StreamConfig

log = logging.getLogger("bus")


class Bus:
    def __init__(self, url: str):
        self.url = url
        self.nc = None
        self.js = None

    async def connect(self) -> "Bus":
        self.nc = await nats.connect(self.url, connect_timeout=5, max_reconnect_attempts=-1)
        self.js = self.nc.jetstream()
        return self

    async def connect_retry(self, attempts: int = 60, delay: float = 1.0) -> "Bus":
        last: Exception | None = None
        for _ in range(attempts):
            try:
                return await self.connect()
            except Exception as exc:  # broker still starting
                last = exc
                await asyncio.sleep(delay)
        raise RuntimeError(f"cannot connect to NATS at {self.url}: {last}")

    async def ensure_stream(self, name: str, subjects: list[str], duplicate_window_s: int = 86400) -> None:
        try:
            await self.js.stream_info(name)
            return
        except Exception:
            pass
        log.info("creating stream %s subjects=%s", name, subjects)
        try:
            await self.js.add_stream(
                StreamConfig(name=name, subjects=subjects, duplicate_window=duplicate_window_s)
            )
        except Exception as exc:  # lost a race with another service creating the same stream
            log.warning("ensure_stream %s: %s", name, exc)

    async def publish(self, subject: str, payload: dict, msg_id: str | None = None) -> None:
        headers = {"Nats-Msg-Id": msg_id} if msg_id else None
        await self.js.publish(subject, _json_bytes(payload), headers=headers)

    async def pull_subscribe(self, stream: str, subject: str, durable: str):
        return await self.js.pull_subscribe(subject, durable=durable, stream=stream)

    async def close(self) -> None:
        if self.nc is not None:
            try:
                await self.nc.drain()
            except Exception:
                pass
            self.nc = None


def _json_bytes(payload: dict) -> bytes:
    import json

    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
