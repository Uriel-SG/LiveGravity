from __future__ import annotations

import io
import threading
from typing import Any

from PIL import Image, ImageDraw, ImageGrab

from backend.tools import desktop

_CACHE_LOCK = threading.Lock()
_SOM_CACHE: dict[int, dict[str, Any]] = {}


def desktop_som_snapshot(
    scope: str = "foreground",
    max_elements: int = 45,
) -> tuple[dict[str, Any], bytes | None]:
    """Collects UIA controls, caches numeric IDs [1..N], and draws a crisp Set-of-Marks JPEG."""
    limit = max(1, min(80, int(max_elements)))
    raw_elements = desktop._collect_uia_elements(
        filter_text="",
        max_elements=limit + 10,
        scope="desktop" if scope == "desktop" else "foreground",
    )
    safe = [e for e in raw_elements if not e.get("in_titlebar") and not e.get("in_browser_chrome")][:limit]

    indexed: list[dict[str, Any]] = []
    cache_map: dict[int, dict[str, Any]] = {}
    for idx, el in enumerate(safe, start=1):
        entry = {"id": idx, **el}
        indexed.append(
            {
                "id": idx,
                "type": el["type"],
                "name": el["name"][:60],
                "x_norm": el["x_norm"],
                "y_norm": el["y_norm"],
            }
        )
        cache_map[idx] = entry

    with _CACHE_LOCK:
        _SOM_CACHE.clear()
        _SOM_CACHE.update(cache_map)

    jpeg_bytes: bytes | None = None
    try:
        img = ImageGrab.grab(all_screens=False).convert("RGB")
        orig_w, orig_h = img.size
        max_w = 1280
        scale = min(1.0, max_w / max(1, orig_w))
        if scale < 1.0:
            img = img.resize((max(1, round(orig_w * scale)), max(1, round(orig_h * scale))), Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(img)

        for idx, el in cache_map.items():
            l, t, r, b = el["rect"]
            sl, st, sr, sb = round(l * scale), round(t * scale), round(r * scale), round(b * scale)
            draw.rectangle([(sl, st), (sr, sb)], outline=(26, 115, 232), width=1)
            tag = str(idx)
            tw = 7 * len(tag) + 6
            th = 13
            bx = max(0, min(img.width - tw, sl))
            by = max(0, st - th if st >= th else st)
            draw.rectangle([(bx, by), (bx + tw, by + th)], fill=(26, 115, 232))
            draw.text((bx + 3, by + 1), tag, fill=(255, 255, 255))

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=78)
        jpeg_bytes = buf.getvalue()
    except Exception:
        jpeg_bytes = None

    return {
        "status": "ok",
        "window": desktop.get_active_window_title(),
        "count": len(indexed),
        "marks": indexed,
    }, jpeg_bytes


def get_som_mark(mark_id: int) -> dict[str, Any] | None:
    with _CACHE_LOCK:
        item = _SOM_CACHE.get(int(mark_id))
        return dict(item) if item else None


def desktop_click_mark(
    mark_id: int,
    button: str = "left",
    clicks: int = 1,
) -> dict[str, Any]:
    el = get_som_mark(mark_id)
    if not el:
        return {
            "status": "not_found",
            "message": f"Mark [{mark_id}] not found in current Set-of-Marks cache. Call desktop_som_snapshot first.",
        }
    res = desktop.desktop_click_px(el["x_px"], el["y_px"], button=button, clicks=clicks)
    return {**res, "method": "som", "mark_id": int(mark_id), "element_name": el["name"], "element_type": el["type"]}


def desktop_fill_mark(
    mark_id: int,
    text: str,
    press_enter: bool = False,
) -> dict[str, Any]:
    el = get_som_mark(mark_id)
    if not el:
        return {
            "status": "not_found",
            "message": f"Mark [{mark_id}] not found in current Set-of-Marks cache. Call desktop_som_snapshot first.",
        }
    desktop.desktop_click_px(el["x_px"], el["y_px"], button="left", clicks=1)
    desktop.pyautogui.hotkey("ctrl", "a")
    type_res = desktop.desktop_type_text(text, press_enter=press_enter)
    return {
        **type_res,
        "method": "som_fill",
        "mark_id": int(mark_id),
        "element_name": el["name"],
        "focused_control": desktop.get_focused_control_info(),
    }
