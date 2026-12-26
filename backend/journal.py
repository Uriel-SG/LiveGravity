"""Diary of what happened, one JSON line per event in logs/, kept on this PC only.

Without it a problem noticed by the user could only be reconstructed from memory. It never contains images, audio,
the API key or the content of password fields. JOURNAL=off in .env disables it.
"""

from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR

LOGS_DIR = DATA_DIR / "logs"
KEEP_DAYS = 14
MAX_TEXT = 700
MAX_ITEMS = 25
_SECRET_RE = re.compile(r"passw|\bpwd\b|\bpin\b|\bcvv\b|\bcvc\b|\botp\b|token|api.?key|segret|secret|codice di (?:verifica|sicurezza)", re.IGNORECASE)
_VALUE_KEYS = {"value", "text", "verified_value"}
_SKIPPED_KEYS = {"preview_image", "stream_line"}
_FINAL = {"completed", "error", "rejected", "cancelled"}


def _is_secret_field(data: dict[str, Any]) -> bool:
    named = " ".join(str(data.get(k) or "") for k in ("target", "label", "name", "field", "type"))
    return bool(_SECRET_RE.search(named))


def clean(data: Any, depth: int = 0) -> Any:
    """Short copy without secrets."""
    if isinstance(data, dict):
        secret = _is_secret_field(data)
        return {
            k: "(hidden)" if (secret and k in _VALUE_KEYS) or _SECRET_RE.search(str(k)) else clean(v, depth + 1)
            for k, v in data.items()
            if k not in _SKIPPED_KEYS
        }
    if isinstance(data, (list, tuple)):
        items = [clean(v, depth + 1) for v in data[:MAX_ITEMS]]
        return [*items, f"... {len(data) - MAX_ITEMS} more"] if len(data) > MAX_ITEMS else items
    if isinstance(data, str):
        text = re.sub(r"\b(?:AIza[\w-]{20,}|AQ\.[\w-]{20,}|\d{8,10}:AA[\w-]{30,}|private-[0-9a-f]{16,})", "(api key)", data)
        return text if len(text) <= MAX_TEXT else f"{text[:MAX_TEXT]}... ({len(text)} chars)"
    return data


class Journal:
    def __init__(self, folder: Path = LOGS_DIR, enabled: bool = True) -> None:
        self.folder = folder
        self.enabled = enabled
        self._lock = threading.Lock()
        self._speech: dict[str, Any] | None = None  # transcripts arrive in fragments of a few letters
        if enabled:
            self._remove_old()

    def _remove_old(self) -> None:
        oldest = (datetime.now() - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
        for file in self.folder.glob("20*.jsonl") if self.folder.is_dir() else []:
            if file.stem < oldest:
                try:
                    file.unlink()
                except OSError:
                    continue

    def note(self, event: dict[str, Any]) -> None:
        """Takes the same events the page receives."""
        kind = event.get("type")
        if not self.enabled or kind in {"model_text", "tool_event"} and event.get("status") not in _FINAL:
            return
        with self._lock:
            if kind == "transcript":
                who = "user" if event.get("role") == "user" else "assistant"
                if self._speech and self._speech["who"] == who:
                    self._speech["said"] += str(event.get("text") or "")
                    return
                self._flush()
                self._speech = {"at": self._now(), "who": who, "said": str(event.get("text") or "")}
                return
            self._flush()
            if kind == "turn_complete":
                return
            if kind == "tool_event":
                line = {"at": self._now(), "tool": event.get("tool"), "status": event.get("status"), "ms": event.get("duration_ms")}
                self._write({**line, "args": clean(event.get("args") or {}), "result": clean(event.get("result") or {})})
            else:
                self._write({"at": self._now(), "event": kind, **clean({k: v for k, v in event.items() if k != "type"})})

    def close(self) -> None:
        with self._lock:
            self._flush()

    @staticmethod
    def _now() -> str:
        return datetime.now().strftime("%H:%M:%S.") + f"{int(time.time() * 1000) % 1000:03d}"

    def _flush(self) -> None:
        speech, self._speech = self._speech, None
        if speech and speech["said"].strip():
            self._write({**speech, "said": clean(" ".join(speech["said"].split()))})

    def _write(self, line: dict[str, Any]) -> None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{datetime.now():%Y-%m-%d}.jsonl"
            with path.open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(line, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass  # a full or read-only disk must never stop the assistant
