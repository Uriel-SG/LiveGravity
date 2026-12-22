from __future__ import annotations

import base64
import ctypes
import io
import os
import subprocess
import sys
import time
import webbrowser
from collections import deque
from pathlib import Path
from typing import Any

# Enable DPI awareness BEFORE importing pyautogui so screen sizes and coordinates match physical pixels.
if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

import pyautogui
import pyperclip
from PIL import ImageDraw, ImageGrab

try:
    import uiautomation as auto  # type: ignore[import-untyped]
except Exception:
    auto = None

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.08

SAFE_WINDOWS_APPS: dict[str, str] = {
    "notepad": "notepad.exe",
    "block notes": "notepad.exe",
    "calc": "calc.exe",
    "calculator": "calc.exe",
    "calcolatrice": "calc.exe",
    "explorer": "explorer.exe",
    "esplora file": "explorer.exe",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "wt": "wt.exe",
    "terminal": "wt.exe",
    "code": "code",
    "vscode": "code",
    "mspaint": "mspaint.exe",
    "paint": "mspaint.exe",
    "taskmgr": "taskmgr.exe",
}

KEY_ALIASES: dict[str, str] = {
    "control": "ctrl",
    "ctl": "ctrl",
    "windows": "win",
    "super": "win",
    "meta": "win",
    "escape": "esc",
    "return": "enter",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
    "spacebar": "space",
}

INTERACTIVE_UIA_TYPES: set[str] = {
    "ButtonControl",
    "EditControl",
    "MenuItemControl",
    "TabItemControl",
    "HyperlinkControl",
    "ListItemControl",
    "CheckBoxControl",
    "RadioButtonControl",
    "ComboBoxControl",
    "TreeItemControl",
    "SplitButtonControl",
    "DataItemControl",
    "ToolBarControl",
}

MUTATING_DESKTOP_TOOLS: set[str] = {
    "desktop_click",
    "desktop_click_element",
    "desktop_locate_and_click",
    "desktop_move",
    "desktop_drag",
    "desktop_type_text",
    "desktop_press_hotkey",
    "desktop_scroll",
    "desktop_open_app_or_url",
}


def norm_to_screen(x: int | float, y: int | float) -> tuple[int, int]:
    width, height = pyautogui.size()
    cx = max(0.0, min(1000.0, float(x)))
    cy = max(0.0, min(1000.0, float(y)))
    px = round((cx / 1000.0) * max(0, width - 1))
    py = round((cy / 1000.0) * max(0, height - 1))
    return px, py


def screen_to_norm(px: int | float, py: int | float) -> tuple[int, int]:
    width, height = pyautogui.size()
    nx = round((max(0.0, min(float(width - 1), float(px))) / max(1, width - 1)) * 1000.0)
    ny = round((max(0.0, min(float(height - 1), float(py))) / max(1, height - 1)) * 1000.0)
    return nx, ny


def clamp_screen_px(px: int | float, py: int | float) -> tuple[int, int]:
    width, height = pyautogui.size()
    return (
        max(0, min(int(width) - 1, round(float(px)))),
        max(0, min(int(height) - 1, round(float(py)))),
    )


def get_active_window_title() -> str:
    if sys.platform != "win32":
        return ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""


def desktop_get_info() -> dict[str, Any]:
    width, height = pyautogui.size()
    pos = pyautogui.position()
    nx, ny = screen_to_norm(pos.x, pos.y)
    return {
        "width": int(width),
        "height": int(height),
        "cursor_px": {"x": int(pos.x), "y": int(pos.y)},
        "cursor_norm": {"x": nx, "y": ny},
        "active_window": get_active_window_title(),
        "uia_available": auto is not None,
    }


def _validate_click_params(button: str, clicks: int) -> tuple[str, int]:
    btn = (button or "left").strip().lower()
    if btn not in {"left", "right", "middle"}:
        raise ValueError(f"Invalid button '{button}'. Expected left, right, or middle.")
    click_count = int(clicks)
    if not (1 <= click_count <= 3):
        raise ValueError(f"Invalid clicks={clicks}. Expected integer between 1 and 3.")
    return btn, click_count


def desktop_click_px(
    px: int,
    py: int,
    button: str = "left",
    clicks: int = 1,
) -> dict[str, Any]:
    btn, click_count = _validate_click_params(button, clicks)
    cx, cy = clamp_screen_px(px, py)
    nx, ny = screen_to_norm(cx, cy)
    pyautogui.moveTo(cx, cy, duration=0.12)
    pyautogui.click(x=cx, y=cy, button=btn, clicks=click_count)
    return {
        "status": "ok",
        "x_px": cx,
        "y_px": cy,
        "x_norm": nx,
        "y_norm": ny,
        "button": btn,
        "clicks": click_count,
    }


def desktop_click(
    x: int,
    y: int,
    button: str = "left",
    clicks: int = 1,
) -> dict[str, Any]:
    btn, click_count = _validate_click_params(button, clicks)
    px, py = norm_to_screen(x, y)
    pyautogui.moveTo(px, py, duration=0.12)
    pyautogui.click(x=px, y=py, button=btn, clicks=click_count)
    return {"status": "ok", "x_norm": x, "y_norm": y, "x_px": px, "y_px": py, "button": btn, "clicks": click_count}


def desktop_move(x: int, y: int) -> dict[str, Any]:
    px, py = norm_to_screen(x, y)
    pyautogui.moveTo(px, py, duration=0.12)
    return {"status": "ok", "x_norm": x, "y_norm": y, "x_px": px, "y_px": py}


def desktop_drag(
    from_x: int,
    from_y: int,
    to_x: int,
    to_y: int,
    duration: float = 0.3,
) -> dict[str, Any]:
    sx, sy = norm_to_screen(from_x, from_y)
    tx, ty = norm_to_screen(to_x, to_y)
    dur = max(0.1, min(2.0, float(duration)))
    pyautogui.moveTo(sx, sy, duration=0.1)
    pyautogui.dragTo(tx, ty, duration=dur, button="left")
    return {
        "status": "ok",
        "from_px": {"x": sx, "y": sy},
        "to_px": {"x": tx, "y": ty},
        "duration": dur,
    }


def desktop_type_text(text: str, press_enter: bool = False) -> dict[str, Any]:
    if not isinstance(text, str):
        raise ValueError("text must be a string.")
    if len(text) > 5000:
        raise ValueError("text exceeds maximum length of 5000 characters.")

    previous_clipboard: str | None = None
    try:
        previous_clipboard = pyperclip.paste()
    except Exception:
        previous_clipboard = None

    try:
        pyperclip.copy(text)
        time.sleep(0.03)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.06)
        if press_enter:
            pyautogui.press("enter")
    finally:
        if previous_clipboard is not None:
            try:
                time.sleep(0.05)
                pyperclip.copy(previous_clipboard)
            except Exception:
                pass

    return {"status": "ok", "chars": len(text), "press_enter": bool(press_enter)}


def normalize_keys(keys: list[str]) -> list[str]:
    if not keys or not isinstance(keys, list):
        raise ValueError("keys must be a non-empty list of key names.")
    if len(keys) > 4:
        raise ValueError("Maximum 4 keys allowed per hotkey.")

    valid_keys = set(pyautogui.KEYBOARD_KEYS)
    normalized: list[str] = []
    for raw in keys:
        k = str(raw).strip().lower()
        k = KEY_ALIASES.get(k, k)
        if k not in valid_keys:
            raise ValueError(f"Unsupported key '{raw}'.")
        normalized.append(k)
    return normalized


def desktop_press_hotkey(keys: list[str]) -> dict[str, Any]:
    normalized = normalize_keys(keys)
    if len(normalized) == 1:
        pyautogui.press(normalized[0])
    else:
        pyautogui.hotkey(*normalized)
    return {"status": "ok", "keys": normalized}


def desktop_scroll(
    clicks: int,
    x: int | None = None,
    y: int | None = None,
) -> dict[str, Any]:
    amount = max(-2000, min(2000, int(clicks)))
    moved_to: dict[str, int] | None = None
    if x is not None and y is not None:
        px, py = norm_to_screen(x, y)
        pyautogui.moveTo(px, py, duration=0.08)
        moved_to = {"x": px, "y": py}
    pyautogui.scroll(amount)
    return {"status": "ok", "clicks": amount, "moved_to_px": moved_to}


def desktop_open_app_or_url(target: str) -> dict[str, Any]:
    clean = (target or "").strip()
    if not clean:
        raise ValueError("target must not be empty.")
    if "\n" in clean or "\r" in clean or "\x00" in clean:
        raise ValueError("Invalid control characters in target.")

    lower = clean.lower()
    if lower.startswith("http://") or lower.startswith("https://"):
        opened = webbrowser.open(clean)
        return {"status": "ok", "kind": "url", "target": clean, "opened": bool(opened)}

    if lower in SAFE_WINDOWS_APPS:
        exe = SAFE_WINDOWS_APPS[lower]
        subprocess.Popen([exe], shell=False)
        return {"status": "ok", "kind": "app", "target": exe}

    candidate = Path(clean)
    if candidate.exists():
        if hasattr(os, "startfile"):
            os.startfile(str(candidate))
        else:
            subprocess.Popen([str(candidate)], shell=False)
        return {"status": "ok", "kind": "path", "target": str(candidate)}

    # Search user / OneDrive / Public Desktop folders for matching shortcut, file, or folder name
    desktop_dirs = [
        Path.home() / "Desktop",
        Path.home() / "OneDrive" / "Desktop",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
    ]
    for ddir in desktop_dirs:
        if not ddir.is_dir():
            continue
        try:
            entries = list(ddir.iterdir())
        except Exception:
            continue
        # Exact full-name or stem match first
        for entry in entries:
            if entry.name.lower() == lower or entry.stem.lower() == lower:
                if hasattr(os, "startfile"):
                    os.startfile(str(entry))
                else:
                    subprocess.Popen([str(entry)], shell=False)
                return {"status": "ok", "kind": "desktop_item", "target": str(entry)}

    raise ValueError(
        f"Unsupported target '{clean}'. Use an http(s) URL, a known app "
        f"({', '.join(sorted(set(SAFE_WINDOWS_APPS.keys())))}), a Desktop item name, or an existing local path."
    )


def _collect_desktop_icons(filter_text: str = "") -> list[dict[str, Any]]:
    if auto is None:
        return []

    width, height = pyautogui.size()
    needle = (filter_text or "").strip().lower()
    results: list[dict[str, Any]] = []

    with auto.UIAutomationInitializerInThread():
        root = auto.GetRootControl()
        if root is None:
            return []

        folder_view = None
        for win in root.GetChildren():
            cls = getattr(win, "ClassName", "") or ""
            if cls in ("Progman", "WorkerW"):
                fv = win.ListControl(searchDepth=3, Name="Desktop")
                if not fv.Exists(0, 0):
                    fv = win.ListControl(searchDepth=3, ClassName="SysListView32")
                if fv.Exists(0, 0):
                    folder_view = fv
                    break

        if folder_view is None:
            return []

        try:
            items = folder_view.GetChildren()
        except Exception:
            return []

        for item in items:
            try:
                name = (getattr(item, "Name", "") or "").strip()
                rect = item.BoundingRectangle
            except Exception:
                continue
            if not name or not rect or rect.width() <= 2 or rect.height() <= 2:
                continue
            if needle and needle not in name.lower():
                continue
            cx = int((rect.left + rect.right) // 2)
            cy = int((rect.top + rect.bottom) // 2)
            if 0 <= cx < width and 0 <= cy < height:
                nx, ny = screen_to_norm(cx, cy)
                results.append(
                    {
                        "name": name[:120],
                        "type": "DesktopIcon",
                        "automation_id": "",
                        "x_px": cx,
                        "y_px": cy,
                        "x_norm": nx,
                        "y_norm": ny,
                        "rect": [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)],
                        "interactive": True,
                    }
                )
    return results


def _collect_taskbar_elements(filter_text: str = "", max_elements: int = 30) -> list[dict[str, Any]]:
    if auto is None:
        return []

    width, height = pyautogui.size()
    needle = (filter_text or "").strip().lower()
    results: list[dict[str, Any]] = []

    with auto.UIAutomationInitializerInThread():
        root = auto.GetRootControl()
        if root is None:
            return []
        tray = root.PaneControl(searchDepth=1, ClassName="Shell_TrayWnd")
        if not tray.Exists(0, 0):
            return []

        queue: deque[tuple[Any, int]] = deque([(tray, 0)])
        visited = 0
        while queue and visited < 200 and len(results) < max_elements:
            ctrl, depth = queue.popleft()
            visited += 1
            try:
                ctype = getattr(ctrl, "ControlTypeName", "") or ""
                name = (getattr(ctrl, "Name", "") or "").strip()
                rect = ctrl.BoundingRectangle
            except Exception:
                continue
            if rect and rect.width() > 2 and rect.height() > 2 and name and ctype in INTERACTIVE_UIA_TYPES:
                if not needle or needle in name.lower():
                    cx = int((rect.left + rect.right) // 2)
                    cy = int((rect.top + rect.bottom) // 2)
                    if 0 <= cx < width and 0 <= cy < height:
                        nx, ny = screen_to_norm(cx, cy)
                        results.append(
                            {
                                "name": name[:120],
                                "type": f"Taskbar{ctype.removesuffix('Control')}",
                                "automation_id": "",
                                "x_px": cx,
                                "y_px": cy,
                                "x_norm": nx,
                                "y_norm": ny,
                                "rect": [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)],
                                "interactive": True,
                            }
                        )
            if depth < 5:
                try:
                    for ch in ctrl.GetChildren():
                        queue.append((ch, depth + 1))
                except Exception:
                    pass
    return results


def _collect_uia_elements(
    filter_text: str = "",
    control_type: str = "",
    max_elements: int = 50,
    scope: str = "foreground",
    max_depth: int = 7,
    max_nodes: int = 450,
) -> list[dict[str, Any]]:
    if auto is None:
        return []

    width, height = pyautogui.size()
    needle = (filter_text or "").strip().lower()
    type_needle = (control_type or "").strip().lower()
    results: list[dict[str, Any]] = []

    with auto.UIAutomationInitializerInThread():
        root = auto.GetRootControl() if scope == "desktop" else auto.GetForegroundControl()
        if root is None:
            return []

        queue: deque[tuple[Any, int]] = deque([(root, 0)])
        visited = 0

        while queue and visited < max_nodes and len(results) < max_elements:
            ctrl, depth = queue.popleft()
            visited += 1

            try:
                ctype = getattr(ctrl, "ControlTypeName", "") or ""
                name = (getattr(ctrl, "Name", "") or "").strip()
                auto_id = (getattr(ctrl, "AutomationId", "") or "").strip()
                rect = ctrl.BoundingRectangle
            except Exception:
                continue

            if rect and rect.width() > 2 and rect.height() > 2:
                cx = int((rect.left + rect.right) // 2)
                cy = int((rect.top + rect.bottom) // 2)
                in_bounds = 0 <= cx < width and 0 <= cy < height
                is_interactive = ctype in INTERACTIVE_UIA_TYPES
                if in_bounds and name and (is_interactive or needle):
                    type_ok = not type_needle or type_needle in ctype.lower()
                    text_ok = not needle or needle in name.lower() or needle in auto_id.lower()
                    if type_ok and text_ok:
                        nx, ny = screen_to_norm(cx, cy)
                        results.append(
                            {
                                "name": name[:120],
                                "type": ctype.removesuffix("Control"),
                                "automation_id": auto_id[:60],
                                "x_px": cx,
                                "y_px": cy,
                                "x_norm": nx,
                                "y_norm": ny,
                                "rect": [int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)],
                                "interactive": is_interactive,
                            }
                        )

            if depth < max_depth:
                try:
                    children = ctrl.GetChildren()
                except Exception:
                    children = []
                for child in children:
                    queue.append((child, depth + 1))

    return results


def desktop_list_elements(
    filter_text: str = "",
    max_elements: int = 40,
    scope: str = "auto",
) -> dict[str, Any]:
    limit = max(1, min(100, int(max_elements)))
    sc = (scope or "auto").strip().lower()
    elements: list[dict[str, Any]] = []

    if sc == "desktop_icons":
        elements = _collect_desktop_icons(filter_text=filter_text)[:limit]
    elif sc == "foreground":
        elements = _collect_uia_elements(filter_text=filter_text, max_elements=limit, scope="foreground")
    elif sc == "desktop":
        elements = _collect_desktop_icons(filter_text=filter_text)
        elements.extend(_collect_taskbar_elements(filter_text=filter_text, max_elements=25))
        elements = elements[:limit]
    else:
        # auto: foreground window + desktop icons + taskbar
        elements = _collect_uia_elements(filter_text=filter_text, max_elements=limit, scope="foreground")
        if len(elements) < limit:
            elements.extend(_collect_desktop_icons(filter_text=filter_text))
        if len(elements) < limit:
            elements.extend(_collect_taskbar_elements(filter_text=filter_text, max_elements=20))
        elements = elements[:limit]

    return {
        "status": "ok",
        "window": get_active_window_title(),
        "scope": sc,
        "count": len(elements),
        "elements": elements,
    }


def score_uia_match(element: dict[str, Any], query: str, control_type: str = "") -> int:
    q = query.strip().lower()
    name = (element.get("name") or "").strip().lower()
    aid = (element.get("automation_id") or "").strip().lower()
    ctype = (element.get("type") or "").strip().lower()

    score = 0
    if name == q:
        score += 100
    elif name.startswith(q):
        score += 70
    elif q in name:
        score += 45
    elif aid and q in aid:
        score += 35

    if element.get("interactive"):
        score += 20
    if control_type and control_type.strip().lower() in ctype:
        score += 25
    return score


def desktop_find_element(
    name: str,
    control_type: str = "",
    scope: str = "auto",
) -> dict[str, Any]:
    query = (name or "").strip()
    if not query:
        raise ValueError("name must not be empty.")

    sc = (scope or "auto").strip().lower()
    candidates: list[dict[str, Any]] = []

    if sc == "desktop_icons":
        candidates = _collect_desktop_icons(filter_text=query)
    elif sc == "foreground":
        candidates = _collect_uia_elements(filter_text=query, control_type=control_type, max_elements=40, scope="foreground")
    elif sc == "desktop":
        candidates = _collect_desktop_icons(filter_text=query) + _collect_taskbar_elements(filter_text=query)
    else:
        # auto: search foreground, then desktop icons, then taskbar
        candidates = _collect_uia_elements(filter_text=query, control_type=control_type, max_elements=30, scope="foreground")
        candidates.extend(_collect_desktop_icons(filter_text=query))
        candidates.extend(_collect_taskbar_elements(filter_text=query, max_elements=20))

    if not candidates and control_type:
        candidates = _collect_uia_elements(filter_text=query, control_type="", max_elements=30, scope="foreground")
        candidates.extend(_collect_desktop_icons(filter_text=query))

    if not candidates:
        fallback = _collect_desktop_icons()[:10] + _collect_uia_elements(max_elements=10, scope="foreground")
        return {
            "found": False,
            "query": query,
            "suggestions": [e["name"] for e in fallback[:15]],
        }

    ranked = sorted(
        candidates,
        key=lambda e: score_uia_match(e, query, control_type),
        reverse=True,
    )
    best = ranked[0]
    return {"found": True, "element": best, "alternatives": [e["name"] for e in ranked[1:5]]}


def desktop_click_element(
    name: str,
    control_type: str = "",
    button: str = "left",
    clicks: int = 1,
    scope: str = "auto",
) -> dict[str, Any]:
    found = desktop_find_element(name=name, control_type=control_type, scope=scope)
    if not found.get("found"):
        return {
            "status": "not_found",
            "message": f"Nessun elemento UIA trovato per '{name}'. Usa desktop_locate_and_click come fallback visivo.",
            "suggestions": found.get("suggestions", []),
        }

    el = found["element"]
    click_res = desktop_click_px(el["x_px"], el["y_px"], button=button, clicks=clicks)
    return {
        **click_res,
        "method": "uia",
        "element_name": el["name"],
        "element_type": el["type"],
    }


def capture_target_preview_b64(px: int, py: int, crop_radius: int = 130) -> str:
    """Captures a zoomed crop of the primary monitor around (px, py) with a red crosshair."""
    try:
        img = ImageGrab.grab(all_screens=False)
        w, h = img.size
        cx = max(0, min(w - 1, int(px)))
        cy = max(0, min(h - 1, int(py)))

        left = max(0, cx - crop_radius)
        top = max(0, cy - crop_radius)
        right = min(w, left + crop_radius * 2)
        bottom = min(h, top + crop_radius * 2)
        left = max(0, right - crop_radius * 2)
        top = max(0, bottom - crop_radius * 2)

        crop = img.crop((left, top, right, bottom)).convert("RGB")
        rx = cx - left
        ry = cy - top

        draw = ImageDraw.Draw(crop)
        # Outer white halo + crisp red crosshair for visibility on dark and light UIs
        draw.line([(rx - 22, ry), (rx + 22, ry)], fill=(255, 255, 255), width=3)
        draw.line([(rx, ry - 22), (rx, ry + 22)], fill=(255, 255, 255), width=3)
        draw.line([(rx - 20, ry), (rx + 20, ry)], fill=(220, 38, 38), width=1)
        draw.line([(rx, ry - 20), (rx, ry + 20)], fill=(220, 38, 38), width=1)
        draw.ellipse([(rx - 10, ry - 10), (rx + 10, ry + 10)], outline=(255, 255, 255), width=2)
        draw.ellipse([(rx - 9, ry - 9), (rx + 9, ry + 9)], outline=(220, 38, 38), width=1)
        draw.ellipse([(rx - 2, ry - 2), (rx + 2, ry + 2)], fill=(220, 38, 38))

        buf = io.BytesIO()
        crop.save(buf, format="JPEG", quality=82)
        encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"
    except Exception:
        return ""
