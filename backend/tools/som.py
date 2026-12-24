"""Set-of-Marks: numbered handles for real controls, re-validated right before every click."""

from __future__ import annotations

import threading
import time
from typing import Any

import cv2
import numpy as np

from backend.tools import desktop, pixels, uia, win32

_CACHE_LOCK = threading.Lock()
_SOM_CACHE: dict[int, dict[str, Any]] = {}

_PUBLIC_KEYS = ("type", "name", "x_norm", "y_norm", "value", "checked", "selected", "shortcut")


def register_marks(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Caches the controls as marks [1..N] and returns the compact legend sent to the model."""
    cache: dict[int, dict[str, Any]] = {}
    legend: list[dict[str, Any]] = []
    window_rects: dict[int, Any] = {}
    for idx, el in enumerate(elements, start=1):
        hwnd = int(el.get("hwnd") or 0)
        if hwnd and hwnd not in window_rects:
            window_rects[hwnd] = win32.window_rect(hwnd)
        cache[idx] = {"id": idx, **el, "window_rect": window_rects.get(hwnd)}
        entry: dict[str, Any] = {"id": idx}
        for key in _PUBLIC_KEYS:
            value = el.get(key)
            if value not in (None, "", False) or key == "checked" and value is False:
                entry[key] = value[:60] if isinstance(value, str) else value
        if el.get("enabled") is False:
            entry["disabled"] = True
        legend.append(entry)
    with _CACHE_LOCK:
        _SOM_CACHE.clear()
        _SOM_CACHE.update(cache)
    return legend


def _draw_marks(frame: np.ndarray, marks: list[dict[str, Any]], scale: float) -> None:
    taken: list[tuple[int, int, int, int]] = []
    for el in marks:
        left, top, right, bottom = (round(v * scale) for v in el["rect"])
        cv2.rectangle(frame, (left, top), (right, bottom), (232, 115, 26), 1)
        tag = str(el["id"])
        width, height = 8 * len(tag) + 6, 15
        # Prefer a spot that hides neither the control nor another tag.
        spots = [(left, top - height), (left - width, top), (right, top), (left, bottom), (left, top)]
        for bx, by in spots:
            box = (bx, by, bx + width, by + height)
            inside = bx >= 0 and by >= 0 and box[2] <= frame.shape[1] and box[3] <= frame.shape[0]
            if inside and not any(box[0] < t[2] and t[0] < box[2] and box[1] < t[3] and t[1] < box[3] for t in taken):
                break
        bx, by = max(0, min(frame.shape[1] - width, bx)), max(0, min(frame.shape[0] - height, by))
        taken.append((bx, by, bx + width, by + height))
        cv2.rectangle(frame, (bx, by), (bx + width, by + height), (232, 115, 26), -1)
        cv2.putText(frame, tag, (bx + 3, by + 12), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)


def _dedupe(elements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drops the inner copy of controls exposed twice (list item + identical child)."""
    out: list[dict[str, Any]] = []
    seen: dict[tuple[str, int, int], bool] = {}
    for el in elements:
        key = (el["name"], el["x_px"] // 6, el["y_px"] // 6)
        if key not in seen:
            seen[key] = True
            out.append(el)
    return out


def desktop_som_snapshot(
    scope: str = "foreground",
    max_elements: int = 45,
) -> tuple[dict[str, Any], bytes | None]:
    """Numbers the visible controls [1..N], caches them and draws the marks on a screenshot."""
    limit = max(1, min(80, int(max_elements or 45)))
    if scope == "desktop":
        raw = [e for e in desktop._collect_desktop_icons() if not e.get("covered")]
        raw += desktop._collect_taskbar_elements(max_elements=40)
    else:
        raw = desktop._collect_uia_elements(filter_text="", max_elements=limit * 3, scope="foreground")
        if raw and raw[0].get("source") == "pixels":
            limit = 80
            raw.sort(key=lambda e: e["type"] == "Text")  # fields and buttons first, then the texts
    usable = _dedupe([e for e in raw if not e.get("in_titlebar") and not e.get("in_browser_chrome")])
    legend = register_marks(usable[:limit])

    jpeg_bytes: bytes | None = None
    img = desktop.grab_screen()
    if img is not None:
        try:
            scale = min(1.0, 1280 / img.width)
            arr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
            if scale < 1.0:
                arr = cv2.resize(arr, (round(img.width * scale), round(img.height * scale)), interpolation=cv2.INTER_AREA)
            with _CACHE_LOCK:
                marks = list(_SOM_CACHE.values())
            _draw_marks(arr, marks, scale)
            ok, buf = cv2.imencode(".jpg", arr, [cv2.IMWRITE_JPEG_QUALITY, 80])
            jpeg_bytes = buf.tobytes() if ok else None
        except Exception:
            jpeg_bytes = None

    meta: dict[str, Any] = {
        "status": "ok",
        "window": win32.window_title(win32.target_hwnd()),
        "count": len(legend),
        "marks": legend,
    }
    if len(usable) > limit:
        meta["not_shown"] = len(usable) - limit
        meta["hint"] = "More controls exist: raise max_elements or use desktop_list_elements(filter_text=...)."
    if not legend:
        meta["hint"] = "This app exposes no controls. Use desktop_locate_and_click or anchors."
    return meta, jpeg_bytes


def get_som_mark(mark_id: int) -> dict[str, Any] | None:
    with _CACHE_LOCK:
        item = _SOM_CACHE.get(int(mark_id))
        return dict(item) if item else None


def _overlap(a: list[int], b: list[int]) -> float:
    inter = uia.clip_rect(tuple(a), tuple(b))  # type: ignore[arg-type]
    if inter is None:
        return 0.0
    area = (inter[2] - inter[0]) * (inter[3] - inter[1])
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - area
    return area / max(1, union)


def resolve_mark(mark_id: int) -> dict[str, Any]:
    """Current position of a mark.

    The UI may have moved, scrolled or changed since the snapshot. The pixel is checked first (~3 ms);
    on mismatch the control is searched again, and a mark that no longer exists is refused.
    """
    el = get_som_mark(mark_id)
    if el is None:
        return {
            "status": "not_found",
            "message": f"Mark [{mark_id}] not found. Call desktop_som_snapshot first.",
        }
    hwnd = int(el.get("hwnd") or 0)
    if not hwnd:
        return {"status": "ok", "element": el}
    if win32.window_gone(hwnd):
        return {"status": "stale", "message": f"The window of mark [{mark_id}] is closed. Take a new desktop_som_snapshot."}

    if win32.foreground_hwnd() != hwnd and not str(el["type"]).startswith(("Desktop", "Taskbar")):
        if not win32.is_same_app_surface(win32.root_hwnd_at(el["x_px"], el["y_px"]), hwnd):
            win32.force_foreground(hwnd)
            time.sleep(0.1)

    old, new = el.get("window_rect"), win32.window_rect(hwnd)
    if old and new and (old[0], old[1]) != (new[0], new[1]):
        dx, dy = new[0] - old[0], new[1] - old[1]
        el["x_px"] += dx
        el["y_px"] += dy
        el["rect"] = [el["rect"][0] + dx, el["rect"][1] + dy, el["rect"][2] + dx, el["rect"][3] + dy]

    picture = el.get("source") == "pixels"
    hit = None if picture else uia.element_at(el["x_px"], el["y_px"])
    wanted = uia.norm_text(el["name"])
    if hit is not None and hit["name"] and uia.norm_text(hit["name"]) == wanted:
        return {"status": "ok", "element": el}

    try:
        current = desktop.window_controls(hwnd)
    except Exception:
        return {"status": "ok", "element": el}
    base_type = str(el["type"]).removeprefix("Taskbar").replace("DesktopIcon", "ListItem")
    if picture:
        twins = [c for c in current if pixels.fold(c["name"]) == pixels.fold(el["name"])]
    else:
        twins = [c for c in current if c["type"] == base_type and uia.norm_text(c["name"]) == wanted]
    if not twins:
        return {
            "status": "stale",
            "message": f"Mark [{mark_id}] '{el['name'][:60]}' is no longer on screen. Take a new desktop_som_snapshot.",
        }
    still_there = [c for c in twins if _overlap(c["rect"], el["rect"]) > 0.5]
    if not still_there and len(twins) > 1:
        return {
            "status": "stale",
            "message": f"The view changed and '{el['name'][:60]}' now appears {len(twins)} times. Take a new desktop_som_snapshot.",
        }
    fresh = (still_there or twins)[0]
    el.update({k: fresh[k] for k in ("x_px", "y_px", "rect", "enabled")})
    return {"status": "ok", "element": desktop._with_norm(el)}


def checkbox_state(mark_id: int) -> bool | None:
    """Current state of a marked checkbox, None when the mark is something else."""
    mark = get_som_mark(mark_id)
    if mark is None or mark["type"] != "CheckBox":
        return None
    for control in desktop.window_controls(int(mark.get("hwnd") or 0)):
        if control["type"] == "CheckBox" and _overlap(control["rect"], mark["rect"]) > 0.4:
            return bool(control.get("checked"))
    return None


def desktop_click_mark(
    mark_id: int,
    button: str = "left",
    clicks: int = 1,
) -> dict[str, Any]:
    found = resolve_mark(mark_id)
    if found["status"] != "ok":
        return found
    el = found["element"]
    res = desktop.desktop_click_px(
        el["x_px"], el["y_px"], button=button, clicks=clicks, expected_hwnd=int(el.get("hwnd") or 0)
    )
    return {**res, "method": "som", "mark_id": int(mark_id), "element_name": el["name"], "element_type": el["type"]}


def _fill_picture_field(mark_id: int, text: str, press_enter: bool) -> dict[str, Any]:
    """Fills a field seen only as pixels (RDP) and reads it back with the local text recognition."""
    found = resolve_mark(mark_id)
    if found["status"] != "ok":
        return found
    el = found["element"]
    if el["type"] != "Edit":
        return {"status": "error", "error": f"Mark [{mark_id}] '{el['name'][:60]}' is not a text field. Nothing was typed."}
    hwnd = int(el.get("hwnd") or 0)
    left, top, right, bottom = el["rect"]
    remote = win32.process_name(hwnd) in pixels.REMOTE_PROCESSES
    clicked = desktop.desktop_click_px(min(left + 20, el["x_px"]), el["y_px"], expected_hwnd=hwnd)
    if clicked["status"] != "ok":
        return clicked

    def replace(paste: bool) -> str:
        # Home + Shift+End works in old programs too, where Ctrl+A often does nothing
        win32.press_navigation("home", [])
        win32.press_navigation("end", ["shift"])
        if not text:
            desktop.pyautogui.press("delete")
        elif paste:
            desktop._paste_text(text, sync_delay=0.35 if remote else 0.0)
        else:
            win32.type_unicode(text)
        content = ""
        for _ in range(4):
            time.sleep(0.12 if not remote else 0.25)
            frame = desktop.grab_screen()
            content = pixels.read_text(np.asarray(frame), (left + 2, top + 2, right - 2, bottom - 2)) if frame else ""
            if pixels.fold(content) == pixels.fold(text):
                break
        return content

    content = replace(paste=len(text) > 1)
    if not content and text:
        content = replace(paste=False)  # clipboard sharing may be disabled in the remote session
    matches = pixels.fold(content) == pixels.fold(text)
    result: dict[str, Any] = {
        "status": "ok",
        "method": "picture_fill",
        "mark_id": int(mark_id),
        "element_name": el["name"],
        "field_now_reads": content,
        "press_enter": bool(press_enter),
    }
    if matches:
        result["text_verified"] = True
    elif content:
        result.update(text_verified=False, warning=f"The field reads '{content}' instead of '{text}'. Check before continuing.")
    else:
        result["warning"] = "The field content could not be read (very short text). Check the screen before continuing."
    if press_enter:
        desktop.pyautogui.press("enter")
    return result


def desktop_fill_mark(
    mark_id: int,
    text: str,
    press_enter: bool = False,
) -> dict[str, Any]:
    mark = get_som_mark(mark_id)
    if mark and mark.get("source") == "pixels":
        return _fill_picture_field(mark_id, text, press_enter)
    clicked = desktop_click_mark(mark_id)
    if clicked.get("status") != "ok":
        return clicked
    focused = desktop.get_focused_control_info()
    if focused.get("type") in uia.NON_EDITABLE_FOCUS and clicked["element_type"] not in {"DataItem", "ListItem"}:
        # Ctrl+A + paste outside a text field would select and overwrite something else.
        return {
            "status": "error",
            "error": (
                f"Mark [{mark_id}] '{clicked['element_name'][:60]}' did not take text focus "
                f"(focus is on {focused.get('type')} '{focused.get('name', '')[:60]}'). Nothing was typed."
            ),
        }
    desktop.pyautogui.hotkey(desktop.MAIN_KEY, "a")
    type_res = desktop.desktop_type_text(text, press_enter=press_enter)
    return {**type_res, "method": "som_fill", "mark_id": int(mark_id), "element_name": clicked["element_name"]}
