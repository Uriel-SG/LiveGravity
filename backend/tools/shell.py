from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

MAX_OUTPUT_CHARS = 4000


async def shell_run(
    command: str,
    shell: str = "powershell",
    working_dir: str = "",
    timeout_sec: int = 30,
) -> dict[str, Any]:
    clean_cmd = (command or "").strip()
    if not clean_cmd:
        raise ValueError("command must not be empty.")

    sh = (shell or "powershell").strip().lower()
    if sh not in {"powershell", "cmd"}:
        raise ValueError("shell must be 'powershell' or 'cmd'.")

    timeout = max(3, min(120, int(timeout_sec)))
    cwd: str | None = None
    if working_dir and working_dir.strip():
        p = Path(working_dir.strip())
        if not p.is_dir():
            raise ValueError(f"working_dir does not exist: {working_dir}")
        cwd = str(p)

    if sh == "powershell":
        argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", clean_cmd]
    else:
        argv = ["cmd.exe", "/C", clean_cmd]

    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd,
    )

    try:
        stdout_raw, stderr_raw = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        return {
            "status": "error",
            "error": f"Command timed out after {timeout}s.",
            "shell": sh,
            "command": clean_cmd,
        }
    except asyncio.CancelledError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        await proc.wait()
        raise

    stdout = stdout_raw.decode("utf-8", errors="replace").strip()
    stderr = stderr_raw.decode("utf-8", errors="replace").strip()
    truncated = len(stdout) > MAX_OUTPUT_CHARS or len(stderr) > MAX_OUTPUT_CHARS

    return {
        "status": "ok" if proc.returncode == 0 else "error",
        "returncode": proc.returncode,
        "shell": sh,
        "stdout": stdout[:MAX_OUTPUT_CHARS] + ("\n...[truncated]" if len(stdout) > MAX_OUTPUT_CHARS else ""),
        "stderr": stderr[:MAX_OUTPUT_CHARS] + ("\n...[truncated]" if len(stderr) > MAX_OUTPUT_CHARS else ""),
        "truncated": truncated,
    }
