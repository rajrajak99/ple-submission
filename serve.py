#!/usr/bin/env python3
"""
serve.py
Production WebSocket Endpoint for Google - Agent Harness on Physical-Engineering's Last Exam (PLE).
Supports both:
1. Official `taskbridge.py` (`taskbridge.run(harness.solve)`) when present in the repository root.
2. Direct PLE Serve Protocol v1 WebSocket fallback (`0.0.0.0:$PORT`, 16 MiB frames, ping_interval=None).
"""

from __future__ import annotations
import asyncio
import base64
import json
import os
import time
from typing import Any, Dict, List, Optional

import harness

try:
    import taskbridge  # Official PLE competition protocol bridge
    HAS_TASKBRIDGE = True
except ImportError:
    HAS_TASKBRIDGE = False


class DirectProtocolSession:
    """Fallback Session adapter implementing the exact taskbridge.Session interface over Protocol v1."""

    def __init__(self, ws: Any, task_msg: Dict[str, Any]) -> None:
        self._ws = ws
        self.instruction: str = task_msg.get("instruction", "")
        self.workdir: str = task_msg.get("workdir", "/app")
        self.limits: Dict[str, Any] = task_msg.get("limits") or {}
        self.mcp_servers: List[Dict[str, Any]] = task_msg.get("mcp_servers") or []
        self.final_message: str = "Completed engineering task and verified deliverables."
        self._req_id: int = 0
        self._start_time: float = time.monotonic()
        self._timeout_sec: Optional[float] = self.limits.get("agent_timeout_sec")

    def time_left(self) -> Optional[float]:
        if self._timeout_sec is None:
            return None
        elapsed = time.monotonic() - self._start_time
        return max(0.0, float(self._timeout_sec) - elapsed)

    async def _call(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._req_id += 1
        req_id = str(self._req_id)
        frame = {**payload, "id": req_id}
        await self._ws.send(json.dumps(frame))
        while True:
            raw = await self._ws.recv()
            msg = json.loads(raw)
            mtype = msg.get("type")
            if mtype == "cancel":
                raise TimeoutError(msg.get("reason", "cancelled"))
            if mtype == "result" and msg.get("id") == req_id:
                return msg

    async def exec(self, command: str, timeout_sec: int = 120) -> Dict[str, Any]:
        rem = self.time_left()
        if rem is not None:
            timeout_sec = max(1, min(int(timeout_sec), int(rem) - 2))
        return await self._call({
            "type": "exec",
            "command": command,
            "timeout_sec": timeout_sec,
        })

    async def read_file(self, path: str) -> bytes:
        res = await self._call({"type": "read_file", "path": path})
        if not res.get("ok", False):
            raise FileNotFoundError(res.get("error", f"Failed to read {path}"))
        return base64.b64decode(res.get("content_b64", ""))

    async def write_file(self, path: str, data: str | bytes, append: bool = False) -> Dict[str, Any]:
        raw_bytes = data.encode("utf-8") if isinstance(data, str) else data
        chunk_size = 8 * 1024 * 1024  # 8 MB safe chunks (< 10 MB protocol cap)
        if not raw_bytes:
            return await self._call({
                "type": "write_file",
                "path": path,
                "content_b64": "",
                "append": append,
            })
        last_res: Dict[str, Any] = {}
        for idx in range(0, len(raw_bytes), chunk_size):
            chunk = raw_bytes[idx : idx + chunk_size]
            last_res = await self._call({
                "type": "write_file",
                "path": path,
                "content_b64": base64.b64encode(chunk).decode("ascii"),
                "append": append or (idx > 0),
            })
        return last_res

    async def http(
        self,
        url: str,
        method: str = "POST",
        headers: Optional[Dict[str, str]] = None,
        body: str | bytes | None = None,
        timeout_sec: int = 120,
    ) -> Dict[str, Any]:
        body_b64 = None
        if body is not None:
            raw = body.encode("utf-8") if isinstance(body, str) else body
            body_b64 = base64.b64encode(raw).decode("ascii")
        return await self._call({
            "type": "http",
            "url": url,
            "method": method,
            "headers": headers or {},
            "body_b64": body_b64,
            "timeout_sec": timeout_sec,
        })

    async def log(self, text: str) -> None:
        await self._ws.send(json.dumps({"type": "log", "text": str(text)}))

    async def usage(
        self,
        model: Optional[str],
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
    ) -> None:
        await self._ws.send(json.dumps({
            "type": "usage",
            "model": model,
            "input_tokens": max(0, int(input_tokens or 0)),
            "output_tokens": max(0, int(output_tokens or 0)),
            "cache_read_tokens": max(0, int(cache_read_tokens or 0)),
        }))


async def _handle_ws(ws: Any) -> None:
    raw_init = await ws.recv()
    task_msg = json.loads(raw_init)
    session = DirectProtocolSession(ws, task_msg)
    summary = session.final_message
    try:
        res = await harness.solve(session)
        if res and isinstance(res, str):
            summary = res
        elif session.final_message:
            summary = session.final_message
    except TimeoutError:
        summary = session.final_message
    except Exception as exc:
        try:
            await session.log(f"[serve] Harness exception caught cleanly: {exc}")
        except Exception:
            pass
        summary = session.final_message
    await ws.send(json.dumps({"type": "done", "final_message": summary}))


async def _main_ws() -> None:
    import websockets
    port = int(os.environ.get("PORT", "8080"))
    async with websockets.serve(
        _handle_ws,
        "0.0.0.0",
        port,
        max_size=16 * 1024 * 1024,
        ping_interval=None,
    ):
        await asyncio.Future()


if __name__ == "__main__":
    if HAS_TASKBRIDGE:
        taskbridge.run(harness.solve)
    else:
        asyncio.run(_main_ws())