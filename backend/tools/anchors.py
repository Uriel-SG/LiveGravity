from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import ImageGrab

from backend.config import PROJECT_ROOT
from backend.tools import desktop

ANCHORS_DIR = PROJECT_ROOT / "anchors"


def _slug(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", (name or "").strip().lower()).strip("-")[:48] or "anchor"


def anchor_list(anchors_dir: Path | None = None) -> list[dict[str, Any]]:
    base = anchors_dir or ANCHORS_DIR
    if not base.exists():
        return []
    out: list[dict[str, Any]] = []
    for meta_file in sorted(base.glob("*.json")):
        try:
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            if (base / f"{meta_file.stem}.png").exists():
                out.append(data)
        except Exception:
            continue
    return out


def anchor_save(
    name: str,
    x_norm: int,
    y_norm: int,
    radius_px: int = 36,
    offset_x: int = 0,
    offset_y: int = 0,
    anchors_dir: Path | None = None,
) -> dict[str, Any]:
    clean = (name or "").strip()
    if not clean:
        raise ValueError("Anchor name must not be empty.")
    base = anchors_dir or ANCHORS_DIR
    base.mkdir(parents=True, exist_ok=True)
    slug = _slug(clean)

    px, py = desktop.norm_to_screen(x_norm, y_norm)
    rad = max(16, min(120, int(radius_px)))
    img = ImageGrab.grab(all_screens=False).convert("RGB")
    w, h = img.size
    left = max(0, px - rad)
    top = max(0, py - rad)
    right = min(w, px + rad)
    bottom = min(h, py + rad)
    crop = img.crop((left, top, right, bottom))

    png_path = base / f"{slug}.png"
    meta_path = base / f"{slug}.json"
    crop.save(png_path, format="PNG")
    meta = {
        "slug": slug,
        "name": clean,
        "width": crop.width,
        "height": crop.height,
        "offset_x": int(offset_x),
        "offset_y": int(offset_y),
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {"status": "ok", **meta}


def anchor_locate(
    name: str,
    min_score: float = 0.80,
    offset_x: int | None = None,
    offset_y: int | None = None,
    anchors_dir: Path | None = None,
    screen_rgb: np.ndarray | None = None,
) -> dict[str, Any]:
    base = anchors_dir or ANCHORS_DIR
    slug = _slug(name)
    png_path = base / f"{slug}.png"
    meta_path = base / f"{slug}.json"
    if not png_path.exists():
        return {"found": False, "error": f"Anchor '{name}' not found.", "available": [a["slug"] for a in anchor_list(base)]}

    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    tpl = cv2.imread(str(png_path), cv2.IMREAD_GRAYSCALE)
    if tpl is None:
        return {"found": False, "error": f"Failed to load anchor image '{slug}.png'."}

    if screen_rgb is None:
        pil_screen = ImageGrab.grab(all_screens=False).convert("RGB")
        screen_gray = cv2.cvtColor(np.array(pil_screen), cv2.COLOR_RGB2GRAY)
    else:
        screen_gray = cv2.cvtColor(screen_rgb, cv2.COLOR_RGB2GRAY)

    th, tw = tpl.shape[:2]
    sh, sw = screen_gray.shape[:2]
    if th > sh or tw > sw:
        return {"found": False, "error": "Anchor template larger than screen."}

    res = cv2.matchTemplate(screen_gray, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    score = round(float(max_val), 4)

    if score < float(min_score):
        return {"found": False, "slug": slug, "score": score, "min_score": float(min_score)}

    ox = int(meta.get("offset_x", 0)) if offset_x is None else int(offset_x)
    oy = int(meta.get("offset_y", 0)) if offset_y is None else int(offset_y)
    cx = int(max_loc[0] + tw // 2 + ox)
    cy = int(max_loc[1] + th // 2 + oy)
    nx, ny = desktop.screen_to_norm(cx, cy)
    return {
        "found": True,
        "slug": slug,
        "name": meta.get("name", name),
        "score": score,
        "x_px": cx,
        "y_px": cy,
        "x_norm": nx,
        "y_norm": ny,
    }


def anchor_click(
    name: str,
    offset_x: int | None = None,
    offset_y: int | None = None,
    button: str = "left",
    clicks: int = 1,
    min_score: float = 0.80,
    anchors_dir: Path | None = None,
) -> dict[str, Any]:
    loc = anchor_locate(name=name, min_score=min_score, offset_x=offset_x, offset_y=offset_y, anchors_dir=anchors_dir)
    if not loc.get("found"):
        return {"status": "not_found", **loc}
    res = desktop.desktop_click_px(loc["x_px"], loc["y_px"], button=button, clicks=clicks)
    return {**res, "method": "visual_anchor", "anchor": loc["slug"], "score": loc["score"]}
