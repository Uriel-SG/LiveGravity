"""What the assistant remembers about the user from one session to the next: short sentences in a file the user can edit."""

from __future__ import annotations

import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR
from backend.tools.uia import norm_text

MEMORY_FILE = DATA_DIR / "memory.md"
MAX_NOTES = 60
MAX_LENGTH = 240
_HEADER = (
    "# What LiveGravity remembers\n\n"
    "One note per line. You can edit or delete them here: they are read at the start of each session.\n\n"
)
_SECRET_RE = re.compile(
    r"passw|\bpwd\b|\bpin\b|\bcvv\b|codice di sicurezza|api.?key|AIza[0-9A-Za-z_\-]{10}|"
    r"\b(?:\d[ -]?){13,19}\b|\bIT\d{2}[A-Z]\d{10}[0-9A-Z]{12}\b",
    re.IGNORECASE,
)
_lock = threading.Lock()


def notes(path: Path | None = None) -> list[str]:
    try:
        text = (path or MEMORY_FILE).read_text(encoding="utf-8-sig")
    except OSError:
        return []
    return [m.group(1).strip() for m in re.finditer(r"^\s*[-*]\s+(.+)$", text, re.MULTILINE)]


def _write(items: list[str], path: Path | None) -> None:
    target = path or MEMORY_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = target.with_suffix(".tmp")
    draft.write_text(_HEADER + "".join(f"- {item}\n" for item in items), encoding="utf-8")
    draft.replace(target)  # never a half-written file


def remember(note: str, replaces: str = "", path: Path | None = None) -> dict[str, Any]:
    clean = " ".join((note or "").split()).lstrip("-* ")
    if not clean:
        raise ValueError("note must not be empty.")
    if len(clean) > MAX_LENGTH:
        raise ValueError(f"Keep a note under {MAX_LENGTH} characters: one fact, not a procedure (procedures go in skill_save).")
    if _SECRET_RE.search(clean):
        return {"status": "error", "error": "Passwords, card numbers, bank codes and keys are never remembered: tell the user."}
    with _lock:
        items = notes(path)
        old = _find(items, replaces) if replaces else None
        if replaces and old is None:
            return {"status": "not_found", "error": f"No note about '{replaces}'.", "notes": items}
        if old is not None:
            items[old] = clean
        elif any(norm_text(clean) == norm_text(i) for i in items):
            return {"status": "ok", "verified": True, "already_known": clean}
        elif len(items) >= MAX_NOTES:
            return {"status": "error", "error": f"The memory is full ({MAX_NOTES} notes): ask the user which ones to forget."}
        else:
            items.append(clean)
        _write(items, path)
        ok = clean in notes(path)
    return {"status": "ok" if ok else "error", "verified": ok, "remembered": clean, "on": f"{datetime.now():%Y-%m-%d}"}


def forget(about: str, path: Path | None = None) -> dict[str, Any]:
    with _lock:
        items = notes(path)
        index = _find(items, about)
        if index is None:
            return {"status": "not_found", "error": f"No single note matches '{about}'.", "notes": items}
        gone = items.pop(index)
        _write(items, path)
        ok = gone not in notes(path)
    return {"status": "ok" if ok else "error", "verified": ok, "forgotten": gone}


def _find(items: list[str], about: str) -> int | None:
    """The only note that contains those words; None when there are none or several."""
    if str(about).strip().isdigit() and 1 <= int(about) <= len(items):
        return int(about) - 1
    words = [w for w in re.findall(r"\w+", norm_text(about)) if len(w) > 2]
    if not words:
        return None
    scores = [sum(w in norm_text(item) for w in words) for item in items]
    best = max(scores, default=0)
    return scores.index(best) if best >= max(1, len(words) * 0.6) and scores.count(best) == 1 else None


def replace_all(text: str, path: Path | None = None) -> list[str]:
    """Saves the list edited by the user in the settings page."""
    items = [" ".join(line.split()).lstrip("-* ") for line in text.splitlines()]
    items = [i[:MAX_LENGTH] for i in items if i and not i.startswith("#")][:MAX_NOTES]
    with _lock:
        _write(items, path)
    return items


def for_prompt(path: Path | None = None) -> str:
    items = notes(path)
    return "\n".join(f"- {item}" for item in items[:MAX_NOTES]) if items else "(nothing yet)"
