"""Reminders said aloud when they are due. They live in a file, so those missed while the program was closed are told later."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR

REMINDERS_FILE = DATA_DIR / "reminders.json"
MAX_REMINDERS = 50
_lock = threading.Lock()


def _load(path: Path | None) -> list[dict[str, str]]:
    try:
        data = json.loads((path or REMINDERS_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [r for r in data if isinstance(r, dict) and r.get("at") and r.get("text")] if isinstance(data, list) else []


def _save(items: list[dict[str, str]], path: Path | None) -> None:
    target = path or REMINDERS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = target.with_suffix(".tmp")
    draft.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    draft.replace(target)


def add(text: str, at: str = "", minutes: float = 0, language: str = "en", path: Path | None = None) -> dict[str, Any]:
    from backend.tools.web import now_line, spoken_date

    clean = " ".join((text or "").split())
    if not clean:
        raise ValueError("text must not be empty.")
    if minutes and float(minutes) > 0:
        moment = datetime.now() + timedelta(minutes=float(minutes))
    else:
        try:
            moment = datetime.fromisoformat(at.strip())
        except ValueError:
            raise ValueError("Pass minutes, or at in the form 2026-03-31T15:00.") from None
        moment = moment.astimezone().replace(tzinfo=None) if moment.tzinfo else moment
    if moment < datetime.now() - timedelta(seconds=30):
        raise ValueError(f"{spoken_date(moment, language)} is in the past. Now it is {now_line(language)}.")
    with _lock:
        items = _load(path)
        if len(items) >= MAX_REMINDERS:
            raise ValueError("Too many reminders: cancel some first.")
        items.append({"at": moment.isoformat(timespec="seconds"), "text": clean[:300]})
        _save(sorted(items, key=lambda r: r["at"]), path)
    return {
        "status": "ok",
        "verified": True,
        "when": spoken_date(moment, language),
        "note": "It is said aloud only while LiveGravity is open; otherwise at the next start.",
    }


def listing(path: Path | None = None) -> list[dict[str, str]]:
    with _lock:
        return _load(path)


def cancel(text: str, path: Path | None = None) -> dict[str, Any]:
    from backend.memory import _find

    with _lock:
        items = _load(path)
        index = _find([r["text"] for r in items], text)
        if index is None:
            return {"status": "not_found", "error": "No single reminder matches.", "reminders": items}
        gone = items.pop(index)
        _save(items, path)
    return {"status": "ok", "verified": True, "cancelled": gone}


def due(path: Path | None = None) -> list[dict[str, str]]:
    """Takes out of the file the ones whose time has come."""
    now = datetime.now().isoformat(timespec="seconds")
    with _lock:
        items = _load(path)
        ready = [r for r in items if r["at"] <= now]
        if ready:
            _save([r for r in items if r["at"] > now], path)
    return ready
