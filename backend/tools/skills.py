from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.config import PROJECT_ROOT

SKILLS_DIR = PROJECT_ROOT / "skills"
MAX_INDEXED_SKILLS = 60


def slugify(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii")
    clean = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return clean[:48].strip("-") or "custom-skill"


def _parse_frontmatter(raw: str) -> tuple[dict[str, str], str]:
    text = raw.lstrip("\ufeff").replace("\r\n", "\n")
    match = re.match(r"^---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)(.*)$", text, re.DOTALL)
    if not match:
        return {}, text
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, match.group(2).strip()


def _format_skill_md(name: str, description: str, mode: str, body: str) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    safe_name = re.sub(r"\s+", " ", name).strip() or "Unnamed Skill"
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
        # Voice requests are approximate: accept the skill sharing the most words with the request.
        wanted = set(slugify(query).split("-"))
        best = 0.0
        for item in skill_list(base):
            words = set(item["slug"].split("-")) | set(slugify(item["name"]).split("-"))
            overlap = len(wanted & words) / max(1, len(wanted))
            if overlap > best and overlap >= 0.6:
                best, target_file = overlap, base / item["slug"] / "SKILL.md"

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
    previous_slug: str = "",
    keep_existing: bool = False,
) -> dict[str, Any]:
    """Writes skills/<slug>/SKILL.md.

    previous_slug: slug being edited; when the name changed the old folder is removed (rename).
    keep_existing: never overwrite another skill, pick the next free name instead (new recordings).
    """
    base = skills_dir or SKILLS_DIR
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Skill name must not be empty.")
    if not (content or "").strip():
        raise ValueError("Skill content must not be empty.")
    slug = slugify(clean_name)
    if keep_existing:
        base_name, n = clean_name, 2
        while (base / slug / "SKILL.md").exists():
            clean_name = f"{base_name} ({n})"
            slug = slugify(f"{base_name[:40]} {n}")
            n += 1
    folder = base / slug
    folder.mkdir(parents=True, exist_ok=True)
    md_file = folder / "SKILL.md"
    formatted = _format_skill_md(clean_name, description, mode, content)
    md_file.write_text(formatted, encoding="utf-8")
    if previous_slug and slugify(previous_slug) != slug:
        skill_delete(previous_slug, base)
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
    lines = [f"- `{s['slug']}` ({s['name']}, mode={s['mode']}): {s['description']}" for s in items[:MAX_INDEXED_SKILLS]]
    if len(items) > MAX_INDEXED_SKILLS:
        lines.append(f"- ...and {len(items) - MAX_INDEXED_SKILLS} more: call `skill_list`.")
    return "\n".join(lines)
