from __future__ import annotations

import ctypes
import io
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from PIL import Image, ImageGrab

from backend.config import PROJECT_ROOT
from backend.tools import desktop

SKILLS_DIR = PROJECT_ROOT / "skills"
MAX_RECORDED_EVENTS = 60
MAX_KEYFRAMES = 10


def slugify(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return clean[:48] or "custom-skill"


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    text = raw.lstrip("\ufeff")
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta: dict[str, str] = {}
    for line in parts[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, parts[2].strip()


def _format_skill_md(name: str, description: str, mode: str, body: str) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    safe_name = name.strip() or "Unnamed Skill"
    safe_desc = description.strip().replace("\n", " ") or "Learned workflow."
    safe_mode = mode if mode in {"gui", "shell", "hybrid"} else "hybrid"
    clean_body = body.strip()
    if clean_body.startswith("---"):
        _, clean_body = _parse_frontmatter(clean_body)
    return (
        f"---\n"
        f"name: {safe_name}\n"
        f"description: {safe_desc}\n"
        f"mode: {safe_mode}\n"
        f"updated: {today}\n"
        f"---\n\n"
        f"{clean_body}\n"
    )


def skill_list(skills_dir: Path | None = None) -> list[dict[str, Any]]:
    base = skills_dir or SKILLS_DIR
    if not base.exists():
        return []
    items: list[dict[str, Any]] = []
    for sub in sorted(base.iterdir()):
        if not sub.is_dir():
            continue
        md_file = sub / "SKILL.md"
        if not md_file.exists():
            continue
        try:
            raw = md_file.read_text(encoding="utf-8")
            meta, _ = _parse_frontmatter(raw)
            items.append(
                {
                    "slug": sub.name,
                    "name": meta.get("name") or sub.name,
                    "description": meta.get("description") or "",
                    "mode": meta.get("mode") or "hybrid",
                    "updated": meta.get("updated") or "",
                }
            )
        except Exception:
            continue
    return items


def skill_read(name_or_slug: str, skills_dir: Path | None = None) -> dict[str, Any]:
    base = skills_dir or SKILLS_DIR
    query = (name_or_slug or "").strip()
    if not query:
        raise ValueError("Skill name must not be empty.")

    direct = base / slugify(query) / "SKILL.md"
    target_file: Path | None = direct if direct.exists() else None
    if target_file is None and base.exists():
        low = query.lower()
        for item in skill_list(base):
            if item["slug"].lower() == low or item["name"].lower() == low or low in item["name"].lower():
                candidate = base / item["slug"] / "SKILL.md"
                if candidate.exists():
                    target_file = candidate
                    break

    if target_file is None:
        return {
            "found": False,
            "error": f"Skill '{query}' not found.",
            "available": [s["slug"] for s in skill_list(base)],
        }

    raw = target_file.read_text(encoding="utf-8")
    meta, body = _parse_frontmatter(raw)
    return {
        "found": True,
        "slug": target_file.parent.name,
        "name": meta.get("name") or target_file.parent.name,
        "description": meta.get("description") or "",
        "mode": meta.get("mode") or "hybrid",
        "updated": meta.get("updated") or "",
        "content": raw,
        "body": body,
    }


def skill_save(
    name: str,
    description: str,
    content: str,
    mode: str = "hybrid",
    skills_dir: Path | None = None,
) -> dict[str, Any]:
    base = skills_dir or SKILLS_DIR
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Skill name must not be empty.")
    slug = slugify(clean_name)
    folder = base / slug
    folder.mkdir(parents=True, exist_ok=True)
    md_file = folder / "SKILL.md"
    formatted = _format_skill_md(clean_name, description, mode, content)
    md_file.write_text(formatted, encoding="utf-8")
    return {
        "status": "ok",
        "slug": slug,
        "name": clean_name,
        "description": description.strip(),
        "mode": mode if mode in {"gui", "shell", "hybrid"} else "hybrid",
        "path": str(md_file),
    }


def skill_delete(slug: str, skills_dir: Path | None = None) -> dict[str, Any]:
    base = skills_dir or SKILLS_DIR
    clean = slugify(slug)
    folder = base / clean
    md_file = folder / "SKILL.md"
    if not md_file.exists():
        return {"status": "not_found", "slug": clean}
    md_file.unlink()
    try:
        folder.rmdir()
    except OSError:
        pass
    return {"status": "deleted", "slug": clean}


def format_skills_index_for_prompt(skills_dir: Path | None = None) -> str:
    items = skill_list(skills_dir)
    if not items:
        return "No saved custom skills yet."
    lines = [f"- `{s['slug']}` ({s['name']}, mode={s['mode']}): {s['description']}" for s in items[:25]]
    return "\n".join(lines)


class SkillRecorder:
    """Watches user desktop clicks and window transitions to learn reusable SKILL.md workflows."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._started_at: float = 0.0
        self._goal: str = ""
        self._events: list[dict[str, Any]] = []
        self._keyframes: list[bytes] = []

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "recording": self._running,
                "goal": self._goal,
                "event_count": len(self._events),
                "keyframe_count": len(self._keyframes),
                "elapsed_sec": round(time.time() - self._started_at, 1) if self._running else 0.0,
            }

    def start(self, goal: str = "") -> dict[str, Any]:
        with self._lock:
            if self._running:
                return {"status": "already_recording", **self.status()}
            self._running = True
            self._started_at = time.time()
            self._goal = (goal or "").strip()
            self._events = []
            self._keyframes = []
            self._thread = threading.Thread(target=self._watch_loop, daemon=True)
            self._thread.start()
        return {"status": "recording", **self.status()}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._running = False
            thread = self._thread
            self._thread = None
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
        with self._lock:
            return {
                "status": "stopped",
                "goal": self._goal,
                "events": list(self._events),
                "keyframes": list(self._keyframes),
                "duration_sec": round(time.time() - self._started_at, 1) if self._started_at else 0.0,
            }

    @staticmethod
    def _capture_keyframe() -> bytes | None:
        try:
            img = ImageGrab.grab(all_screens=False).convert("RGB")
            if img.width > 1024:
                scale = 1024 / img.width
                img = img.resize((1024, max(1, round(img.height * scale))), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=72)
            return buf.getvalue()
        except Exception:
            return None

    @staticmethod
    def _inspect_point(px: int, py: int) -> dict[str, str]:
        if desktop.auto is None:
            return {"name": "", "type": ""}
        try:
            with desktop.auto.UIAutomationInitializerInThread():
                ctrl = desktop.auto.ControlFromPoint(px, py)
                if ctrl is None:
                    return {"name": "", "type": ""}
                return {
                    "name": (getattr(ctrl, "Name", "") or "").strip()[:100],
                    "type": (getattr(ctrl, "ControlTypeName", "") or "").removesuffix("Control"),
                }
        except Exception:
            return {"name": "", "type": ""}

    def _watch_loop(self) -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        prev_lbtn = False
        prev_rbtn = False
        last_win = ""

        # Capture initial keyframe
        kf0 = self._capture_keyframe()
        if kf0:
            with self._lock:
                self._keyframes.append(kf0)

        while True:
            with self._lock:
                if not self._running or len(self._events) >= MAX_RECORDED_EVENTS:
                    break

            cur_win = desktop.get_active_window_title()
            if cur_win and cur_win != last_win:
                last_win = cur_win
                with self._lock:
                    self._events.append(
                        {
                            "t": round(time.time() - self._started_at, 2),
                            "action": "window_focus",
                            "window": cur_win[:120],
                        }
                    )

            lbtn = bool(user32.GetAsyncKeyState(0x01) & 0x8000)
            rbtn = bool(user32.GetAsyncKeyState(0x02) & 0x8000)

            clicked_btn = None
            if lbtn and not prev_lbtn:
                clicked_btn = "left"
            elif rbtn and not prev_rbtn:
                clicked_btn = "right"

            prev_lbtn = lbtn
            prev_rbtn = rbtn

            if clicked_btn:
                pos = desktop.pyautogui.position()
                nx, ny = desktop.screen_to_norm(pos.x, pos.y)
                el_info = self._inspect_point(int(pos.x), int(pos.y))
                ev = {
                    "t": round(time.time() - self._started_at, 2),
                    "action": f"click_{clicked_btn}",
                    "window": cur_win[:120],
                    "x_norm": nx,
                    "y_norm": ny,
                    "element_name": el_info["name"],
                    "element_type": el_info["type"],
                }
                kf = self._capture_keyframe() if len(self._keyframes) < MAX_KEYFRAMES else None
                with self._lock:
                    self._events.append(ev)
                    if kf and len(self._keyframes) < MAX_KEYFRAMES:
                        self._keyframes.append(kf)

            time.sleep(0.06)


def synthesize_skill_from_recording(
    name: str,
    goal: str,
    events: list[dict[str, Any]],
    keyframes: list[bytes],
    api_key: str,
    model: str = "gemini-flash-lite-latest",
) -> str:
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing.")

    prompt = (
        "You are creating a reusable LiveGravity SKILL.md procedure from a recorded user demonstration on Windows.\n"
        f"Skill Name: {name}\n"
        f"User Goal: {goal or name}\n\n"
        "Recorded Action Trace (chronological):\n"
        f"{events}\n\n"
        "Write clear, concise Markdown instructions (NO YAML frontmatter, start directly with a `# Title` heading) containing:\n"
        "1. **When to use** (1-2 lines)\n"
        "2. **Preferred Execution Strategy** (whether to prefer `shell_run`, `desktop_open_app_or_url`, `desktop_click_element`, or `desktop_locate_and_click`)\n"
        "3. **Step-by-Step Procedure** (numbered concrete steps referencing exact element names, windows, or commands)\n"
        "4. **Verification & Error Recovery** (how to verify each step succeeded and what to do if focus/scroll/click misses)\n"
    )

    parts: list[Any] = [prompt]
    for kf in keyframes[:6]:
        parts.append(types.Part.from_bytes(data=kf, mime_type="image/jpeg"))

    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    response = client.models.generate_content(
        model=model,
        contents=parts,
        config=types.GenerateContentConfig(temperature=0.2),
    )
    return (response.text or "").strip() or f"# {name}\n\n1. Follow recorded steps: {events}"
