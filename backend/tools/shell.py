from __future__ import annotations

import asyncio
import subprocess
import tempfile
import time
from pathlib import Path
from typing import IO, Any

from backend.tools import win32

MAX_OUTPUT_CHARS = 4000


def _read(stream: IO[bytes]) -> str:
    stream.seek(0)
    return stream.read().decode("utf-8", errors="replace").strip()


def _clip(text: str) -> str:
    return text[:MAX_OUTPUT_CHARS] + ("\n...[truncated]" if len(text) > MAX_OUTPUT_CHARS else "")


def _stop_tree(proc: subprocess.Popen[bytes]) -> None:
    """Killing only the shell would leave alive the program it started."""
    if proc.poll() is None:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=10,
            check=False,
        )


async def shell_run(
    command: str,
    shell: str = "powershell",
    working_dir: str = "",
    timeout_sec: int = 30,
) -> dict[str, Any]:
    """Runs a command and returns when it ends, or as soon as the program it started opens a window.

    A script that shows a message waits for the user: waiting for it in turn would block the assistant, which is the
    one asked to press OK. The output goes to files and not to pipes, because a pipe stays open as long as any
    descendant lives, even after the shell itself is gone.
    """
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

    line: str | list[str]
    if sh == "powershell":
        # Windows PowerShell answers in the OEM code page by default, which garbles accents.
        utf8 = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        line = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", utf8 + clean_cmd]
    else:
        # cmd.exe has its own quoting rules: hand it the raw line, or quoted paths break.
        line = f"chcp 65001>nul & {clean_cmd}"

    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        proc = await asyncio.to_thread(
            subprocess.Popen,
            line,
            shell=sh == "cmd",
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            cwd=cwd,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        started = time.monotonic()
        next_look = started + 0.6
        try:
            while proc.poll() is None:
                now = time.monotonic()
                if now - started > timeout:
                    await asyncio.to_thread(_stop_tree, proc)
                    return {
                        "status": "error",
                        "error": f"Command timed out after {timeout}s and was stopped, with everything it had started. "
                        "Start programs that must stay open with Start-Process; what needs minutes is a job for work_start.",
                        "shell": sh,
                        "command": clean_cmd,
                        "stdout": _clip(_read(out)),
                        "stderr": _clip(_read(err)),
                    }
                if now >= next_look:
                    next_look = now + 0.4
                    opened = await asyncio.to_thread(win32.windows_of_descendants, proc.pid)
                    if opened:
                        await asyncio.to_thread(win32.force_foreground, opened[0]["hwnd"])
                        return {
                            "status": "running",
                            "shell": sh,
                            "windows": [{"title": w["title"], "pid": w["pid"]} for w in opened],
                            "stdout": _clip(_read(out)),
                            "note": "The program is open and now in front; it goes on until its window is closed. To answer it, "
                            "click its button with desktop_click_element. To stop it: Stop-Process -Id <pid>, never by name "
                            "(LiveGravity itself runs on Python).",
                        }
                await asyncio.sleep(0.03)
        except asyncio.CancelledError:
            await asyncio.to_thread(_stop_tree, proc)
            raise
        stdout, stderr = _read(out), _read(err)

    return {
        "status": "ok" if proc.returncode == 0 else "error",
        "returncode": proc.returncode,
        "shell": sh,
        "stdout": _clip(stdout),
        "stderr": _clip(stderr),
        "truncated": max(len(stdout), len(stderr)) > MAX_OUTPUT_CHARS,
    }
