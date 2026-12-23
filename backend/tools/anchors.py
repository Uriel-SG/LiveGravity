from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from backend.config import PROJECT_ROOT
from backend.tools import desktop

ANCHORS_DIR = PROJECT_ROOT / "anchors"


def _slug(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:48] or "anchor"


def _grab_rgb() -> np.ndarray:
    img = desktop.grab_screen()
    if img is None:
        raise RuntimeError("Screenshot not available (locked screen or secure desktop).")
    return np.asarray(img)


def _read_gray(path: Path) -> np.ndarray | None:
    # cv2.imread cannot open paths with accents on Windows
    return cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_GRAYSCALE)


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
    screen = _grab_rgb()
    h, w = screen.shape[:2]
    left = max(0, px - rad)
    top = max(0, py - rad)
    right = min(w, px + rad)
    bottom = min(h, py + rad)
    crop = screen[top:bottom, left:right]
    if float(crop.std()) < 6.0:
        raise ValueError("This area is almost a flat colour and cannot be recognised later. Pick a spot with text or an icon.")

    png_path = base / f"{slug}.png"
    meta_path = base / f"{slug}.json"
    ok, encoded = cv2.imencode(".png", cv2.cvtColor(crop, cv2.COLOR_RGB2BGR))
    if not ok:
        raise RuntimeError("Could not encode the anchor image.")
    png_path.write_bytes(encoded.tobytes())
    meta = {
        "slug": slug,
        "name": clean,
        "width": int(crop.shape[1]),
        "height": int(crop.shape[0]),
        # Near a screen edge the crop is not centred on the requested point: remember the real one.
        "point_x": px - left,
        "point_y": py - top,
        "saved_x": px,
        "saved_y": py,
        "offset_x": int(offset_x),
        "offset_y": int(offset_y),
    }
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {"status": "ok", **meta}


def _peaks(screen: np.ndarray, tpl: np.ndarray, count: int = 4) -> list[tuple[float, int, int]]:
    """Best distinct matches as (score, left, top), strongest first."""
    res = cv2.matchTemplate(screen, tpl, cv2.TM_CCOEFF_NORMED)
    th, tw = tpl.shape[:2]
    out: list[tuple[float, int, int]] = []
    for _ in range(count):
        _, value, _, (x, y) = cv2.minMaxLoc(res)
        out.append((round(float(value), 4), int(x), int(y)))
        res[max(0, y - th // 2) : y + th // 2 + 1, max(0, x - tw // 2) : x + tw // 2 + 1] = -1.0
    return out


def _best_peaks(screen: np.ndarray, tpl: np.ndarray, min_score: float) -> tuple[list[tuple[float, int, int]], float]:
    """Matches at the saved size first; other zoom levels only when that fails (changed DPI or zoom)."""
    peaks = _peaks(screen, tpl)
    if peaks[0][0] >= min_score:
        return peaks, 1.0
    best, best_scale = peaks, 1.0
    for scale in (0.8, 0.9, 1.1, 1.25, 1.5):
        height, width = round(tpl.shape[0] * scale), round(tpl.shape[1] * scale)
        if height < 12 or width < 12 or height > screen.shape[0] or width > screen.shape[1]:
            continue
        method = cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        found = _peaks(screen, cv2.resize(tpl, (width, height), interpolation=method))
        if found[0][0] > best[0][0]:
            best, best_scale = found, scale
    return best, best_scale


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
    tpl = _read_gray(png_path)
    if tpl is None:
        return {"found": False, "error": f"Failed to load anchor image '{slug}.png'."}

    if screen_rgb is None:
        screen_rgb = _grab_rgb()
    screen_gray = cv2.cvtColor(screen_rgb, cv2.COLOR_RGB2GRAY)

    th, tw = tpl.shape[:2]
    sh, sw = screen_gray.shape[:2]
    if th > sh or tw > sw:
        return {"found": False, "error": "Anchor template larger than screen."}

    peaks, scale = _best_peaks(screen_gray, tpl, float(min_score))
    score = peaks[0][0]
    if score < float(min_score):
        return {"found": False, "slug": slug, "score": score, "min_score": float(min_score)}

    # Identical widgets (e.g. the same button on every row): use the one closest to where it was saved.
    rivals = [pk for pk in peaks if pk[0] >= score - 0.03]
    if len(rivals) > 1:
        if "saved_x" not in meta:
            return {"found": False, "slug": slug, "score": score, "error": f"{len(rivals)} identical matches on screen."}
        rivals.sort(key=lambda pk: (pk[1] - meta["saved_x"]) ** 2 + (pk[2] - meta["saved_y"]) ** 2)
    score, left, top = rivals[0]

    ox = int(meta.get("offset_x", 0)) if offset_x is None else int(offset_x)
    oy = int(meta.get("offset_y", 0)) if offset_y is None else int(offset_y)
    cx = round(left + (meta.get("point_x", tw // 2) + ox) * scale)
    cy = round(top + (meta.get("point_y", th // 2) + oy) * scale)
    nx, ny = desktop.screen_to_norm(cx, cy)
    return {
        "found": True,
        "slug": slug,
        "name": meta.get("name", name),
        "score": score,
        "scale": scale,
        "similar_matches": len(rivals) - 1,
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
