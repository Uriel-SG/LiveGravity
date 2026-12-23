from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from backend.config import find_agy_path

MAX_SUMMARY_CHARS = 4000
MAX_LINE_BYTES = 16 * 1024 * 1024  # asyncio's 64 KB default breaks on long NDJSON events


class AntigravityRunner:
    def __init__(self, default_workspace: str = "") -> None:
        self.default_workspace = default_workspace
        self.last_conversation_id: str | None = None
        self.active_proc: asyncio.subprocess.Process | None = None
        self._active_prompt: str | None = None
        self._lock = asyncio.Lock()

    def agy_path(self) -> str | None:
        return find_agy_path()

    def status(self) -> dict[str, Any]:
        proc = self.active_proc
        running = proc is not None and proc.returncode is None
        return {
            "agy_available": self.agy_path() is not None,
            "agy_path": self.agy_path(),
            "running": running,
            "pid": proc.pid if running and proc else None,
            "active_prompt": self._active_prompt if running else None,
            "last_conversation_id": self.last_conversation_id,
        }

    def build_command(
        self,
        prompt: str,
        workspace: str | None = None,
        continue_conversation: bool = True,
        auto_approve: bool = False,
    ) -> list[str]:
        agy = self.agy_path()
        if not agy:
            raise RuntimeError("Antigravity CLI ('agy') not found on PATH or standard install directory.")

        cmd = [
            agy,
            "-p",
            prompt,
            "--output-format",
            "stream-json",
            "--print-timeout",
            "5m",
        ]

        effective_ws = (workspace or self.default_workspace or "").strip()
        if effective_ws and Path(effective_ws).exists():
            cmd.extend(["--add-dir", effective_ws])

        if continue_conversation and self.last_conversation_id:
            cmd.extend(["--conversation", self.last_conversation_id])

        if auto_approve:
            cmd.append("--dangerously-skip-permissions")

        return cmd

    @staticmethod
    def parse_ndjson_line(line: str) -> dict[str, Any] | None:
        stripped = line.strip()
        if not stripped:
            return None
        try:
            data = json.loads(stripped)
            if isinstance(data, dict):
                return data
            return {"type": "log", "text": str(data)}
        except json.JSONDecodeError:
            return {"type": "log", "text": stripped}

    @staticmethod
    def _extract_text_fragment(event: dict[str, Any]) -> str:
        for key in ("response", "text", "delta", "content", "message"):
            val = event.get(key)
            if isinstance(val, str) and val.strip():
                return val
        return ""

    async def run_task(
        self,
        prompt: str,
        workspace: str | None = None,
        continue_conversation: bool = True,
        auto_approve: bool = False,
        on_event: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            raise ValueError("prompt must not be empty.")

        async with self._lock:
            if self.active_proc is not None and self.active_proc.returncode is None:
                return {
                    "status": "busy",
                    "error": "An Antigravity task is already running. Wait or cancel it first.",
                    "active_prompt": self._active_prompt,
                }

            cmd = self.build_command(
                prompt=clean_prompt,
                workspace=workspace,
                continue_conversation=continue_conversation,
                auto_approve=auto_approve,
            )

            effective_ws = (workspace or self.default_workspace or "").strip()
            cwd = effective_ws if effective_ws and Path(effective_ws).is_dir() else None

            self._active_prompt = clean_prompt
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                limit=MAX_LINE_BYTES,
            )
            self.active_proc = proc

        collected_chunks: list[str] = []
        final_response: str | None = None
        stderr_text = ""

        async def _read_stderr() -> str:
            if not proc.stderr:
                return ""
            raw = await proc.stderr.read()
            return raw.decode("utf-8", errors="replace").strip()

        stderr_task = asyncio.create_task(_read_stderr())

        try:
            if proc.stdout:
                while True:
                    raw_line = await proc.stdout.readline()
                    if not raw_line:
                        break
                    line = raw_line.decode("utf-8", errors="replace")
                    event = self.parse_ndjson_line(line)
                    if not event:
                        continue

                    conv_id = event.get("conversation_id")
                    if isinstance(conv_id, str) and conv_id.strip():
                        self.last_conversation_id = conv_id.strip()

                    if isinstance(event.get("response"), str) and event["response"].strip():
                        final_response = event["response"]
                    else:
                        frag = self._extract_text_fragment(event)
                        if frag:
                            collected_chunks.append(frag)

                    if on_event:
                        await on_event(event)

            returncode = await proc.wait()
            stderr_text = await stderr_task
        except BaseException:  # cancellation or a stream error: never leave the agent running unattended
            await self._terminate_proc(proc)
            stderr_task.cancel()
            raise
        finally:
            if self.active_proc is proc:
                self.active_proc = None
                self._active_prompt = None

        full_output = final_response if final_response is not None else "\n".join(collected_chunks).strip()
        if not full_output and stderr_text:
            full_output = stderr_text

        truncated = len(full_output) > MAX_SUMMARY_CHARS
        summary = full_output[:MAX_SUMMARY_CHARS] + ("\n...[truncated]" if truncated else "")

        return {
            "status": "ok" if returncode == 0 else "error",
            "returncode": returncode,
            "conversation_id": self.last_conversation_id,
            "response": summary,
            "truncated": truncated,
            "stderr": stderr_text[:1000] if stderr_text else "",
        }

    @staticmethod
    async def _terminate_proc(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        try:
            proc.terminate()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                return
            await proc.wait()

    async def cancel(self) -> dict[str, Any]:
        proc = self.active_proc
        if proc is None or proc.returncode is not None:
            return {"status": "idle", "cancelled": False}
        await self._terminate_proc(proc)
        self.active_proc = None
        self._active_prompt = None
        return {"status": "cancelled", "cancelled": True}
