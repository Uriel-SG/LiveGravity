"""Commands that may take long, or ask something: they go on in the background, can be read, answered and stopped. The same goes for
the user's servers, reached with SSH through a session that stays open, so that folder and variables are kept between commands.
"""

from __future__ import annotations

import base64
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from backend.work import servers

IS_WINDOWS = sys.platform == "win32"
_QUIET = {"creationflags": 0x08000000} if IS_WINDOWS else {"start_new_session": True}  # CREATE_NO_WINDOW
MAX_KEPT = 400_000  # characters of output kept for each command
MAX_SHOWN = 6000


def clip(text: str, limit: int = MAX_SHOWN) -> str:
    """Beginning and end: errors are usually at the end."""
    if len(text) <= limit:
        return text
    return f"{text[: limit // 3]}\n...[{len(text) - limit} characters left out]...\n{text[-(limit * 2 // 3) :]}"


def stop_tree(process: subprocess.Popen[bytes]) -> None:
    """Stops the program and everything it had started."""
    if process.poll() is not None:
        return
    if IS_WINDOWS:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=10, check=False, creationflags=0x08000000)
    else:
        try:
            os.killpg(process.pid, 9)
        except ProcessLookupError:
            pass


class Running:
    """A program that is running, with its output read as it comes."""

    def __init__(self, line: list[str] | str, folder: str | None = None, shell: bool = False) -> None:
        self.started = time.monotonic()
        self._text, self._total, self._told = "", 0, 0  # what is kept, how much there has been, how much was already passed on
        self._lock = threading.Lock()
        self.process = subprocess.Popen(
            line, shell=shell, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **_QUIET
        )  # fmt: skip
        self._reader = threading.Thread(target=self._read, daemon=True, name="command-output")
        self._reader.start()

    def _read(self) -> None:
        assert self.process.stdout is not None
        while chunk := self.process.stdout.read1(65536):  # type: ignore[attr-defined]
            with self._lock:
                fresh = chunk.decode("utf-8", errors="replace")
                self._total += len(fresh)
                self._text = (self._text + fresh)[-MAX_KEPT:]

    @property
    def text(self) -> str:
        with self._lock:
            return self._text

    def new_text(self, keep: bool = False) -> str:
        """What came out since the last time; with `keep` it will be given again."""
        with self._lock:
            fresh = self._text[max(0, len(self._text) - (self._total - self._told)) :]
            if not keep:
                self._told = self._total
        return fresh

    def write(self, text: str) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(text.encode("utf-8"))
        self.process.stdin.flush()

    def wait(self, seconds: float, over: threading.Event | None = None) -> bool:
        """True when it has ended. Returns early if the job is being stopped."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and not (over and over.is_set()):
            if self.process.poll() is not None:
                self._reader.join(timeout=1.5)  # a program it left behind may keep the pipe open for ever
                return True
            time.sleep(0.05)
        return self.process.poll() is not None

    def stop(self) -> None:
        stop_tree(self.process)


class ServerSession:
    """One shell on a server that stays open. The end of each command is recognised by a line nobody else could write."""

    def __init__(self, name: str) -> None:
        self.server = servers.find(name)
        self.running = Running([*servers.ssh_command(self.server), "command -v bash >/dev/null 2>&1 && exec bash; exec sh"])
        self._busy_with = ""

    def alive(self) -> bool:
        return self.running.process.poll() is None

    def run(self, command: str, seconds: float, over: threading.Event) -> dict[str, Any]:
        if self._busy_with:
            done = self._collect(seconds, over)
            if done["status"] == "running":
                return {**done, "note": "The previous command is still going on: this one was NOT started. Wait for it with an empty command."}
            if not command.strip():
                return done
        mark = f"__LG_{secrets.token_hex(8)}__"
        self.running.new_text()
        self._busy_with = mark
        # Wrapped, so that a quote left open cannot swallow what follows; and with nothing to read from the keyboard, so that a
        # command that asks something fails instead of waiting for ever
        wrapped = base64.b64encode(command.encode("utf-8")).decode("ascii")
        self.running.write(f"eval \"$(echo {wrapped} | base64 -d)\" </dev/null 2>&1; printf '\\n{mark}%s\\n' \"$?\"\n")
        return self._collect(seconds, over)

    def _collect(self, seconds: float, over: threading.Event) -> dict[str, Any]:
        until = time.monotonic() + seconds
        pattern = re.compile(rf"\n?{self._busy_with}(\d+)\r?\n")
        while time.monotonic() < until and not over.is_set():
            text = self.running.new_text(keep=True)
            found = pattern.search(text)
            if found:
                self.running.new_text()
                self._busy_with = ""
                code = int(found.group(1))
                return {"status": "ok" if code == 0 else "error", "exit_code": code, "output": clip(text[: found.start()].strip())}
            if not self.alive():
                self.running._reader.join(timeout=1.0)
                return {"status": "error", "error": "The connection to the server was closed.", "output": clip(self.running.new_text().strip())}
            time.sleep(0.05)
        return {"status": "running", "output": clip(self.running.new_text(keep=True).strip()), "note": "Still going on: call again with an empty command to wait."}

    def close(self) -> None:
        self.running.stop()


class Desk:
    """What one job has open: commands in the background and sessions on servers. Everything ends with the job."""

    def __init__(self, folder: Path, over: threading.Event) -> None:
        self.folder, self.over = folder, over
        self._commands: dict[str, Running] = {}
        self._sessions: dict[str, ServerSession] = {}

    def run(self, command: str, shell: str = "", folder: str = "", wait_seconds: float = 60) -> dict[str, Any]:
        text = (command or "").strip()
        if not text:
            raise ValueError("command must not be empty.")
        place = Path(folder).expanduser() if folder else self.folder
        if not place.is_absolute():
            place = self.folder / place
        if not place.is_dir():
            raise ValueError(f"The folder '{place}' does not exist.")
        line: list[str] | str
        if IS_WINDOWS and (shell or "powershell").lower() != "cmd":
            utf8 = "$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;$OutputEncoding=[System.Text.Encoding]::UTF8;"
            line = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", utf8 + text]
        elif IS_WINDOWS:
            line = f"chcp 65001>nul & {text}"
        else:
            line = ["/bin/bash" if shell == "bash" else "/bin/zsh", "-c", text]
        started = Running(line, str(place), shell=isinstance(line, str))
        if started.wait(max(1.0, min(600.0, float(wait_seconds or 60))), self.over):
            return self._ended(started, started.text)
        name = f"c{len(self._commands) + 1}"
        self._commands[name] = started
        return {
            "status": "running", "id": name, "output": clip(started.new_text().strip()),
            "note": "Still going on. command_output waits for it, command_input answers a question it asks, command_stop ends it.",
        }  # fmt: skip

    @staticmethod
    def _ended(command: Running, text: str) -> dict[str, Any]:
        code = command.process.returncode
        return {"status": "ok" if code == 0 else "error", "exit_code": code, "output": clip(text.strip()), "seconds": round(time.monotonic() - command.started, 1)}

    def _command(self, name: str) -> Running:
        if name not in self._commands:
            raise ValueError(f"There is no command '{name}'. Running: {', '.join(self._commands) or 'none'}.")
        return self._commands[name]

    def output(self, name: str, wait_seconds: float = 30) -> dict[str, Any]:
        command = self._command(name)
        if command.wait(max(0.0, min(600.0, float(wait_seconds or 0))), self.over):
            del self._commands[name]
            return self._ended(command, command.new_text())
        return {"status": "running", "id": name, "output": clip(command.new_text().strip()), "running_for_seconds": round(time.monotonic() - command.started)}

    def answer(self, name: str, text: str) -> dict[str, Any]:
        command = self._command(name)
        command.write(f"{text}\n")
        return self.output(name, 5)

    def stop(self, name: str) -> dict[str, Any]:
        command = self._commands.pop(name, None) or self._command(name)
        command.stop()
        return {"status": "ok", "stopped": name, "output": clip(command.new_text().strip())}

    def on_server(self, name: str, command: str, wait_seconds: float = 60) -> dict[str, Any]:
        key = servers.find(name)["name"].lower()
        session = self._sessions.get(key)
        if session is None or not session.alive():
            session = self._sessions[key] = ServerSession(name)
        result = session.run(command, max(1.0, min(600.0, float(wait_seconds or 60))), self.over)
        if not session.alive():
            self._sessions.pop(key, None)
            reason = servers.explain(str(result.get("output") or ""))
            if reason:
                result["error"] = reason
        return result

    def copy(self, name: str, here: str, there: str, upload: bool) -> dict[str, Any]:
        local = Path(here).expanduser()
        local = local if local.is_absolute() else self.folder / local
        if upload and not local.exists():
            raise ValueError(f"'{local}' does not exist.")
        done = Running(servers.scp_command(servers.find(name), str(local), there, upload))
        if not done.wait(600, self.over):
            done.stop()
            return {"status": "error", "error": "The copy was still going on after 10 minutes and was stopped."}
        result = self._ended(done, done.text)
        if result["status"] == "ok" and not upload:
            result["file"] = str(local)
        return result

    def close(self) -> None:
        for command in self._commands.values():
            command.stop()
        for session in self._sessions.values():
            session.close()
        self._commands.clear()
        self._sessions.clear()
