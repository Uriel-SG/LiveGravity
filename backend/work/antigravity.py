"""The Antigravity program at work for us, through the protocol it offers to editors (ACP, JSON lines on its input and output).

It keeps the user's own sign-in, but works with a profile of its own: there its rule is to ask before acting, whatever the user has
chosen for when they use it by themselves, and those questions come to us.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend import __version__
from backend.config import DATA_DIR, find_agy_path
from backend.work import rules, servers
from backend.work.commands import stop_tree

IS_WINDOWS = sys.platform == "win32"
_QUIET = {"creationflags": 0x08000000} if IS_WINDOWS else {"start_new_session": True}
PROFILE = DATA_DIR / "antigravity"
ENOUGH = 0.03  # below this share of quota a job would stop half-way
EFFORTS = ("low", "medium", "high", "xhigh")
_QUOTA_RE = re.compile(r"quota|rate.?limit|limit (?:reached|exceeded)|hit your .{0,20}limit|exhausted|\b429\b", re.IGNORECASE)


class Unavailable(RuntimeError):
    """It cannot do this job now: not installed, not signed in, or out of quota."""


def _run(*args: str, timeout: float = 40) -> str:
    program = find_agy_path()
    if not program:
        raise Unavailable("not_installed")
    try:
        done = subprocess.run([program, *args], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, check=False, **_QUIET)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unavailable(type(exc).__name__) from exc
    if done.returncode:
        raise Unavailable("not_signed_in" if args[:1] == ("login",) else done.stderr.decode("utf-8", "replace").strip()[:200] or "error")
    return done.stdout.decode("utf-8", errors="replace")


# ------------------------------------------------------------------ what it offers

_known: dict[str, tuple[float, Any]] = {}
_known_lock = threading.Lock()


def _remember(key: str, seconds: float, ask: Callable[[], Any]) -> Any:
    with _known_lock:
        at, value = _known.get(key, (0.0, None))
        if not at or time.monotonic() - at > seconds:
            value = ask()
            _known[key] = (time.monotonic(), value)
        return value


def forget() -> None:
    with _known_lock:
        _known.clear()


def read_models(listing: str) -> list[dict[str, Any]]:
    """'gemini-helium-high <tab> Gemini Helium (High)': the model and its effort are two separate choices for the user."""
    found: dict[str, dict[str, Any]] = {}
    for line in listing.splitlines():
        ident, _, label = line.partition("\t")
        if not label.strip() or " " in ident.strip():
            continue
        base, effort = re.fullmatch(rf"(.+?)(?:-({'|'.join(EFFORTS)}))?", ident.strip()).groups()  # type: ignore[union-attr]
        name = re.sub(r"\s*\((?:Low|Medium|High|XHigh|Extra)\)$", "", label.strip())
        entry = found.setdefault(base, {"id": base, "name": name, "efforts": []})
        if effort:
            entry["efforts"].append(effort)
    for entry in found.values():
        entry["efforts"].sort(key=EFFORTS.index)
    return list(found.values())


def models() -> list[dict[str, Any]]:
    return _remember("models", 3600, lambda: read_models(_run("models")))


def signed_in() -> bool:
    try:
        _remember("login", 600, lambda: _run("login", "--status", timeout=20))
        return True
    except Unavailable:
        return False


def read_quota(answer: str) -> list[dict[str, Any]]:
    """Groups of models that share a quota, with the smallest share left among their limits."""
    data = json.loads(answer)
    groups = []
    for group in data["command"]["data"]["groups"]:
        limits = [b for b in group.get("buckets") or [] if not b.get("disabled")]
        if limits:
            tightest = min(limits, key=lambda b: b.get("remaining_fraction", 0))
            names = str(group.get("description") or "").partition(":")[2]
            groups.append(
                {
                    "name": group.get("name", ""), "models": [n.strip() for n in names.split(",") if n.strip()],
                    "left": round(float(tightest.get("remaining_fraction", 0)), 3), "resets": tightest.get("reset_time", ""),
                }
            )  # fmt: skip
    return groups


def quota() -> list[dict[str, Any]]:
    return _remember("quota", 60, lambda: read_quota(_run("usage", "--json")))


def quota_for(model: str) -> dict[str, Any] | None:
    """The limit that applies to a model. None when it cannot be known: then it is simply tried."""
    try:
        name = next((m["name"] for m in models() if m["id"] == model), "")
        return next((g for g in quota() if name and name in g["models"]), None)
    except (Unavailable, ValueError, KeyError, TypeError):
        return None


def usable(model: str) -> str:
    """'' when a job can start, otherwise why not."""
    if not find_agy_path():
        return "not_installed"
    if not signed_in():
        return "not_signed_in"
    limit = quota_for(model)
    return "out_of_quota" if limit and limit["left"] < ENOUGH else ""


# ------------------------------------------------------------------ installation

_WINDOWS_SCRIPT = "irm https://antigravity.google/cli/install.ps1 | iex"
_installing: dict[str, Any] = {"phase": "idle"}


def install_state() -> dict[str, Any]:
    return dict(_installing)


def _install() -> None:
    try:
        if not find_agy_path():
            winget = shutil.which("winget") if IS_WINDOWS else None
            if winget:  # Google's own package, whose fingerprint winget checks
                subprocess.run(
                    [winget, "install", "--id", "Google.AntigravityCLI", "--exact", "--silent", "--accept-source-agreements", "--accept-package-agreements"],
                    capture_output=True, timeout=900, check=False, **_QUIET,
                )  # fmt: skip
            if not find_agy_path() and IS_WINDOWS:
                subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _WINDOWS_SCRIPT], capture_output=True, timeout=900, check=False, **_QUIET)
        if not find_agy_path():
            _installing.update(phase="error", reason="install")
            return
        forget()
        if not signed_in():
            _installing.update(phase="signing_in")
            _run("login", timeout=600)  # opens Google's page in the browser and waits
            forget()
        _installing.update(phase="done" if signed_in() else "error", reason="login")
    except Exception as exc:
        print(f"Antigravity was not installed: {type(exc).__name__}: {exc}")
        _installing.update(phase="error", reason="login" if find_agy_path() else "install")


def install() -> dict[str, Any]:
    """Only on the user's request. Then Google's page asks them to sign in: LiveGravity never sees those credentials."""
    if _installing["phase"] not in {"installing", "signing_in"}:
        _installing.clear()
        _installing.update(phase="signing_in" if find_agy_path() else "installing")
        threading.Thread(target=_install, daemon=True, name="antigravity-install").start()
    return install_state()


# ------------------------------------------------------------------ one job


class Worker:
    """One job done by Antigravity."""

    def __init__(
        self, task: str, folder: Path, language: str, over: threading.Event, tell: Callable[[str], None], ask: Callable[[str, rules.Effect], bool],
        model: str = "", effort: str = "", safety_mode: str = "smart", history: str = "", command: list[str] | None = None,
    ) -> None:  # fmt: skip
        self.task, self.folder, self.language, self.over = task, folder, language, over
        self.tell, self.ask, self.safety_mode, self.history = tell, ask, safety_mode, history
        self.model, self.effort = model, effort
        self.diary: list[str] = []
        self._said: dict[str, str] = {}
        self._last_said = ""
        self._answers: dict[int, dict[str, Any]] = {}
        self._arrived = threading.Condition()
        self._number = 0
        self._write_lock = threading.Lock()
        self._command = command
        self._process: subprocess.Popen[bytes] | None = None

    # ---------------------------------------------------------------- protocol

    def _open(self) -> None:
        settings = PROFILE / "antigravity-cli" / "settings.json"
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text(json.dumps({"toolPermission": "request-review"}), encoding="utf-8")
        program = find_agy_path()
        if not program and not self._command:
            raise Unavailable("not_installed")
        self._process = subprocess.Popen(
            self._command or [str(program), "acp", "--gemini-dir", str(PROFILE)], cwd=str(self.folder),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **_QUIET,
        )  # fmt: skip
        threading.Thread(target=self._listen, daemon=True, name="antigravity").start()

    def _send(self, message: dict[str, Any]) -> None:
        assert self._process is not None and self._process.stdin is not None
        with self._write_lock:
            self._process.stdin.write((json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n").encode("utf-8"))
            self._process.stdin.flush()

    def _listen(self) -> None:
        assert self._process is not None and self._process.stdout is not None
        for raw in self._process.stdout:
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            method = message.get("method")
            if method is None and "id" in message:
                with self._arrived:
                    self._answers[message["id"]] = message
                    self._arrived.notify_all()
            elif method == "session/update":
                self._seen(message.get("params", {}).get("update") or {})
            elif method == "session/request_permission":  # the user may take minutes: meanwhile the rest must be heard
                threading.Thread(target=self._permission, args=(message,), daemon=True, name="antigravity-question").start()
            elif "id" in message:
                self._send({"id": message["id"], "error": {"code": -32601, "message": "Not available here."}})
        with self._arrived:
            self._arrived.notify_all()

    def _call(self, method: str, params: dict[str, Any], seconds: float | None = 60) -> dict[str, Any]:
        self._number += 1
        number, until = self._number, time.monotonic() + seconds if seconds else None
        self._send({"id": number, "method": method, "params": params})
        with self._arrived:
            while number not in self._answers:
                if self.over.is_set():
                    raise InterruptedError
                if self._process is None or self._process.poll() is not None:
                    raise Unavailable("it ended by itself")
                if until and time.monotonic() > until:
                    raise Unavailable(f"no answer to {method}")
                self._arrived.wait(0.25)
            answer = self._answers.pop(number)
        if "error" in answer:
            text = json.dumps(answer["error"], ensure_ascii=False)
            raise Unavailable("out_of_quota" if _QUOTA_RE.search(text) else "not_signed_in" if re.search(r"auth|sign.?in|log.?in", text, re.IGNORECASE) else text[:300])
        return dict(answer.get("result") or {})

    # ---------------------------------------------------------------- what it says and asks

    def _seen(self, update: dict[str, Any]) -> None:
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            ident = str(update.get("messageId") or "")
            self._said[ident] = self._said.get(ident, "") + str((update.get("content") or {}).get("text") or "")
            self._last_said = ident
        elif kind in {"tool_call", "tool_call_update"}:
            title = str(update.get("title") or update.get("name") or "")
            if update.get("status") == "in_progress":
                self.tell(rules.scrub(title, *servers.secrets()))
            elif update.get("status") in {"completed", "failed"}:
                output = update.get("rawOutput")
                text = output.get("output") if isinstance(output, dict) else output
                self.diary.append(f"{title[:200]} -> {update['status']} {str(text or '')[:160]}".replace("\n", " "))

    def _permission(self, message: dict[str, Any]) -> None:
        call = message["params"].get("toolCall") or {}
        title = str(call.get("title") or call.get("name") or "?")
        effect = rules.effect_of_step(str(call.get("kind") or ""), title, call.get("rawInput") or call.get("args"))
        yes = not self.over.is_set() and (not rules.needs_a_yes(effect, self.safety_mode) or self.ask(title, effect))
        options = message["params"].get("options") or []
        chosen = next((o for o in options if o.get("kind") == ("allow_once" if yes else "reject_once")), None)
        outcome = {"outcome": "selected", "optionId": chosen["optionId"]} if chosen else {"outcome": "cancelled"}
        if not yes:
            self.diary.append(f"NOT DONE, the user said no: {title[:200]}")
        try:
            self._send({"id": message["id"], "result": {"outcome": outcome}})
        except (OSError, ValueError):
            pass  # it ended in the meantime

    # ---------------------------------------------------------------- job

    def _request(self) -> str:
        language = "Italian" if self.language == "it" else "English"
        parts = [self.task]
        if self.history:
            parts.append(f"Someone else began this job. What was already done:\n{self.history}\nCheck the present state, then go on from there.")
        if servers.names():
            known = ", ".join(f"{s['name']} ({servers.alias(s['name'])})" for s in servers.listing())
            parts.append(f"The user's servers: {known}. Reach them only with: ssh -F \"{servers.SSH_CONFIG}\" <name in brackets> \"<command>\". Never open that file nor the keys.")
        parts.append(
            "Work by yourself to the end, and prove that the result works. If the user refuses a step, do not look for another way. "
            f"Your last message is read aloud to the user in {language}: at most five short sentences, no Markdown, no lists of commands: what was done, how you "
            "know it works, what did not work out, what is left to them."
        )
        return "\n\n".join(parts)

    def run(self) -> str:
        try:
            self._open()
            self._call("initialize", {"protocolVersion": 1, "clientCapabilities": {}, "clientInfo": {"name": "livegravity", "version": __version__}})
            session = self._call("session/new", {"cwd": str(self.folder), "mcpServers": []}, 90)
            ident = session["sessionId"]
            offered = {o.get("id"): [v.get("value") for v in o.get("options") or []] for o in session.get("configOptions") or []}
            for option, wanted in (("mode", "default"), ("model", self.model), ("thought_level", self.effort)):
                if wanted and wanted in offered.get(option, []):
                    self._call("session/set_config_option", {"sessionId": ident, "configId": option, "value": wanted})
            answer = self._call("session/prompt", {"sessionId": ident, "prompt": [{"type": "text", "text": self._request()}]}, None)
            last = self._said.get(self._last_said, "").strip()
            if not last and self.diary and answer.get("stopReason") in {None, "end_turn"}:  # after a refusal it stops without a word
                ending = "Now write only the last message for the user, as asked: what was done, what was not and why."
                answer = self._call("session/prompt", {"sessionId": ident, "prompt": [{"type": "text", "text": ending}]}, 120)
                last = self._said.get(self._last_said, "").strip()
            if answer.get("stopReason") not in {None, "end_turn"} or (_QUOTA_RE.search(last) and len(last) < 400 and not self.diary):
                raise Unavailable("out_of_quota" if _QUOTA_RE.search(last) else str(answer.get("stopReason")))
            return last or "The job ended without a report."
        finally:
            self.close()

    def close(self) -> None:
        if self._process is not None:
            stop_tree(self._process)
