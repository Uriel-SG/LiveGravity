from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from fastapi import WebSocket

from backend.config import PROJECT_ROOT


CURRENT_VERSION = str(json.loads((PROJECT_ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))["version"])


class ChromeExtensionBridge:
    """Manages the local WebSocket link to the unpacked LiveGravity Chrome MV3 extension."""

    def __init__(self) -> None:
        self._ws: WebSocket | None = None
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._send_lock = asyncio.Lock()
        self.version = ""
        self._reloaded_from = ""
        self._home: asyncio.AbstractEventLoop | None = None  # the connection belongs to this loop

    def is_connected(self) -> bool:
        return self._ws is not None

    def status(self) -> dict[str, Any]:
        return {"connected": self.is_connected(), "version": self.version, "outdated": self.is_connected() and self.version != CURRENT_VERSION}

    async def handle_websocket(self, websocket: WebSocket) -> None:
        await websocket.accept()
        # Replace previous socket if extension reconnected
        self._ws, self._home = websocket, asyncio.get_running_loop()
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue

                mtype = msg.get("type")
                if mtype == "hello":
                    self.version = str(msg.get("version") or "")
                    if self.version != CURRENT_VERSION and self._reloaded_from != self.version:
                        self._reloaded_from = self.version  # once: a copy loaded from another folder would never catch up
                        async with self._send_lock:
                            await websocket.send_text(json.dumps({"type": "reload"}))
                if mtype == "ping":
                    async with self._send_lock:
                        await websocket.send_text(json.dumps({"type": "pong"}))
                elif mtype == "response":
                    req_id = str(msg.get("id", ""))
                    fut = self._pending.pop(req_id, None)
                    if fut and not fut.done():
                        res = msg.get("result")
                        fut.set_result(res if isinstance(res, dict) else {"status": "ok", "value": res})
        except Exception:
            pass
        finally:
            # A late close of a replaced socket must not fail the calls running on the new one.
            if self._ws is websocket:
                self._ws = None
                for fut in list(self._pending.values()):
                    if not fut.done():
                        fut.set_result({"status": "error", "error": "Chrome extension disconnected."})
                self._pending.clear()

    async def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 5.0) -> dict[str, Any]:
        ws = self._ws
        if ws is None:
            return {"status": "extension_unavailable", "message": "LiveGravity Chrome Extension is not connected."}

        loop = asyncio.get_running_loop()
        if self._home is not None and self._home is not loop and self._home.is_running():  # a job, from its own thread
            return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(self.call(method, params, timeout), self._home))
        req_id = uuid.uuid4().hex[:12]
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut

        try:
            async with self._send_lock:
                await ws.send_text(json.dumps({"id": req_id, "method": method, "params": params or {}}))
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            return {"status": "error", "error": f"Chrome extension timed out on '{method}'."}
        except Exception as exc:
            return {"status": "error", "error": str(exc)}
        finally:
            self._pending.pop(req_id, None)


extension_bridge = ChromeExtensionBridge()
