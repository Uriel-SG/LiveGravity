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
from PIL import Image, ImageChops, ImageDraw, ImageGrab, ImageStat

try:
    import uiautomation as auto  # type: ignore[import-untyped]
except Exception:
    auto = None

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.02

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
    "desktop_focus_window",
    "desktop_close_window",
    "browser_navigate",
}

TITLEBAR_CLOSE_NAMES: set[str] = {"close", "chiudi", "cerrar", "fermer", "schließen"}
TITLEBAR_CHROME_IDS: set[str] = {"close", "minimize", "maximize", "restore"}
BROWSER_WINDOW_HINTS: tuple[str, ...] = ("chrome", "edge", "firefox", "brave", "opera", "vivaldi")
OMNIBOX_HINTS: tuple[str, ...] = (
    "barra degli indirizzi",
    "address and search",
    "address bar",
    "omnibox",
    "cerca o digita",
    "search or enter web address",
)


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


def capture_screen_thumb() -> Image.Image | None:
    try:
        return ImageGrab.grab(all_screens=False).convert("L").resize((320, 200), Image.Resampling.BILINEAR)
    except Exception:
        return None


def capture_live_jpeg_bytes(max_w: int = 1280, quality: int = 75) -> bytes | None:
    try:
        img = ImageGrab.grab(all_screens=False).convert("RGB")
        if img.width > max_w:
            scale = max_w / img.width
            img = img.resize((max_w, max(1, round(img.height * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        return buf.getvalue()
    except Exception:
        return None


def _is_browser_window(title: str) -> bool:
    low = (title or "").lower()
    return any(h in low for h in BROWSER_WINDOW_HINTS)


def _is_omnibox_name(name: str) -> bool:
    low = (name or "").lower()
    return any(h in low for h in OMNIBOX_HINTS)


def compute_diff_pct(before: Image.Image | None, after: Image.Image | None) -> float:
    if before is None or after is None or before.size != after.size:
        return -1.0
    diff = ImageChops.difference(before, after)
    mean_val = ImageStat.Stat(diff).mean[0]
    return round((mean_val / 255.0) * 100.0, 3)


def get_focused_control_info() -> dict[str, str]:
    if auto is None:
        return {"name": "", "type": ""}
    try:
        with auto.UIAutomationInitializerInThread():
            ctrl = auto.GetFocusedControl()
            if ctrl is None:
                return {"name": "", "type": ""}
            return {
                "name": (getattr(ctrl, "Name", "") or "").strip()[:100],
                "type": (getattr(ctrl, "ControlTypeName", "") or "").removesuffix("Control"),
            }
    except Exception:
        return {"name": "", "type": ""}


def _build_verification(
    action_kind: str,
    before_win: str,
    before_thumb: Image.Image | None,
    settle_sec: float = 0.14,
) -> dict[str, Any]:
    if settle_sec > 0:
        time.sleep(settle_sec)
    after_win = get_active_window_title()
    after_thumb = capture_screen_thumb()
    diff_pct = compute_diff_pct(before_thumb, after_thumb)
    focused = get_focused_control_info()
    screen_changed = diff_pct < 0 or diff_pct >= 0.12
    window_changed = before_win != after_win

    warnings: list[str] = []
    if action_kind == "scroll" and not screen_changed:
        if focused.get("type") in {"Edit", "ComboBox"}:
            warnings.append(
                f"Screen did NOT scroll (diff={diff_pct}%). Focus is inside text input "
                f"'{focused.get('name') or focused.get('type')}'. Click neutral page content "
                f"(e.g. x=500, y=500) or press Escape first, then retry scrolling."
            )
        else:
            warnings.append(
                f"Screen did NOT scroll (diff={diff_pct}%). Cursor may not be over the scrollable area "
                f"or the page reached its boundary. Move cursor to the scrollable content and retry."
            )
    elif action_kind == "click":
        if _is_omnibox_name(focused.get("name", "")):
            warnings.append(
                f"WRONG TARGET: Click landed on the browser Address/Search bar ('{focused.get('name')}'), "
                "NOT inside the webpage! Do NOT type webpage searches here; use desktop_locate_and_click "
                "for in-page inputs or browser_navigate(url) to visit a URL."
            )
        if window_changed and _is_browser_window(before_win) and _is_browser_window(after_win):
            warnings.append(
                f"NAVIGATION DRIFT: Browser tab/page changed from '{before_win}' to '{after_win}'. "
                "Verify you did not accidentally click a bookmark or tab; use browser_navigate(url) to return if wrong."
            )
        if not screen_changed and not window_changed:
            warnings.append(
                f"Visual screen barely changed after click (diff={diff_pct}%). "
                "Verify with desktop_verify_screen whether the click actually hit the intended target."
            )

    return {
        "screen_changed": screen_changed,
        "pixel_diff_pct": diff_pct,
        "window_changed": window_changed,
        "before_window": before_win,
        "after_window": after_win,
        "focused_control": focused,
        "warning": " | ".join(warnings),
    }


def desktop_click_px(
    px: int,
    py: int,
    button: str = "left",
    clicks: int = 1,
) -> dict[str, Any]:
    btn, click_count = _validate_click_params(button, clicks)
    cx, cy = clamp_screen_px(px, py)
    nx, ny = screen_to_norm(cx, cy)
    before_win = get_active_window_title()
    before_thumb = capture_screen_thumb()
    pyautogui.moveTo(cx, cy, duration=0.04)
    pyautogui.click(x=cx, y=cy, button=btn, clicks=click_count)
    verification = _build_verification("click", before_win, before_thumb)
    return {
        "status": "ok",
        "x_px": cx,
        "y_px": cy,
        "x_norm": nx,
        "y_norm": ny,
        "button": btn,
        "clicks": click_count,
        "verification": verification,
    }


def desktop_click(
    x: int,
    y: int,
    button: str = "left",
    clicks: int = 1,
) -> dict[str, Any]:
    px, py = norm_to_screen(x, y)
    res = desktop_click_px(px, py, button=button, clicks=clicks)
    res["x_norm"] = x
    res["y_norm"] = y
    return res


def desktop_move(x: int, y: int) -> dict[str, Any]:
    px, py = norm_to_screen(x, y)
    pyautogui.moveTo(px, py, duration=0.04)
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
    before_win = get_active_window_title()
    before_thumb = capture_screen_thumb()
    if len(normalized) == 1:
        pyautogui.press(normalized[0])
    else:
        pyautogui.hotkey(*normalized)
    verification = _build_verification("hotkey", before_win, before_thumb)
    return {"status": "ok", "keys": normalized, "verification": verification}


def desktop_scroll(
    clicks: int,
    x: int | None = None,
    y: int | None = None,
) -> dict[str, Any]:
    amount = max(-2000, min(2000, int(clicks)))
    before_win = get_active_window_title()
    before_thumb = capture_screen_thumb()
    moved_to: dict[str, int] | None = None
    if x is not None and y is not None:
        px, py = norm_to_screen(x, y)
        pyautogui.moveTo(px, py, duration=0.08)
        moved_to = {"x": px, "y": py}
    pyautogui.scroll(amount)
    verification = _build_verification("scroll", before_win, before_thumb)
    return {"status": "ok", "clicks": amount, "moved_to_px": moved_to, "verification": verification}


def desktop_list_windows(filter_text: str = "") -> dict[str, Any]:
    if sys.platform != "win32":
        return {"status": "ok", "count": 0, "windows": []}

    user32 = ctypes.windll.user32
    fg_hwnd = user32.GetForegroundWindow()
    needle = (filter_text or "").strip().lower()
    windows: list[dict[str, Any]] = []

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title == "Program Manager":
            return True
        if needle and needle not in title.lower():
            return True
        rect = RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if (rect.right - rect.left) <= 20 or (rect.bottom - rect.top) <= 20:
            return True
        windows.append(
            {
                "hwnd": int(hwnd),
                "title": title[:140],
                "is_active": int(hwnd) == int(fg_hwnd),
                "rect": [rect.left, rect.top, rect.right, rect.bottom],
            }
        )
        return True

    user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return {"status": "ok", "count": len(windows), "windows": windows[:40]}


def desktop_focus_window(title_query: str) -> dict[str, Any]:
    query = (title_query or "").strip()
    if not query:
        raise ValueError("title_query must not be empty.")
    matches = desktop_list_windows(filter_text=query)["windows"]
    if not matches:
        all_titles = [w["title"] for w in desktop_list_windows()["windows"][:15]]
        return {"status": "not_found", "query": query, "open_windows": all_titles}

    target = matches[0]
    hwnd = target["hwnd"]
    user32 = ctypes.windll.user32
    SW_RESTORE = 9
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.2)
    active = get_active_window_title()
    return {
        "status": "ok",
        "focused_title": target["title"],
        "hwnd": hwnd,
        "verified_active": query.lower() in active.lower() or active == target["title"],
        "active_window": active,
    }


def desktop_close_window(title_query: str) -> dict[str, Any]:
    query = (title_query or "").strip()
    if not query:
        raise ValueError("title_query must not be empty.")
    matches = desktop_list_windows(filter_text=query)["windows"]
    if not matches:
        all_titles = [w["title"] for w in desktop_list_windows()["windows"][:15]]
        return {"status": "not_found", "query": query, "verified_closed": False, "open_windows": all_titles}

    target = matches[0]
    hwnd = target["hwnd"]
    user32 = ctypes.windll.user32
    WM_CLOSE = 0x0010
    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

    closed = False
    for _ in range(10):
        time.sleep(0.1)
        if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
            closed = True
            break

    return {
        "status": "ok" if closed else "warning",
        "title": target["title"],
        "hwnd": hwnd,
        "verified_closed": closed,
        "message": (
            f"Window '{target['title']}' closed and verified."
            if closed
            else f"Sent WM_CLOSE to '{target['title']}', but window is STILL open (it may have a save dialog or require focus)."
        ),
    }


def browser_navigate(url: str) -> dict[str, Any]:
    clean = (url or "").strip()
    if not clean:
        raise ValueError("url must not be empty.")
    if not (clean.lower().startswith("http://") or clean.lower().startswith("https://")):
        clean = "https://" + clean

    before_win = get_active_window_title()
    before_thumb = capture_screen_thumb()

    # Focus an open browser if current foreground is not a browser
    if not _is_browser_window(before_win):
        focused_browser = False
        for hint in ("Chrome", "Edge", "Brave", "Firefox"):
            res = desktop_focus_window(hint)
            if res.get("status") == "ok":
                focused_browser = True
                break
        if not focused_browser:
            webbrowser.open(clean)
            verification = _build_verification("navigate", before_win, before_thumb, settle_sec=1.2)
            return {"status": "ok", "method": "webbrowser.open", "url": clean, "verification": verification}

    # Deterministic Ctrl+L -> paste URL -> Enter
    pyautogui.hotkey("ctrl", "l")
    time.sleep(0.12)
    desktop_type_text(clean, press_enter=True)
    verification = _build_verification("navigate", before_win, before_thumb, settle_sec=1.2)
    return {
        "status": "ok",
        "method": "ctrl_l_paste_enter",
        "url": clean,
        "verification": verification,
    }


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

        try:
            root_rect = root.BoundingRectangle
        except Exception:
            root_rect = None
        root_is_browser = _is_browser_window(getattr(root, "Name", "") or get_active_window_title())

        start_node = root
        if root_is_browser and scope == "foreground":
            try:
                doc = root.DocumentControl(searchDepth=12)
                if doc.Exists(0, 0) and doc.GetChildren():
                    start_node = doc
            except Exception:
                start_node = root

        queue: deque[tuple[Any, int]] = deque([(start_node, 0)])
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
                        in_titlebar = False
                        in_browser_chrome = False
                        if root_rect and root_rect.width() > 100:
                            near_top_right = (cy - root_rect.top) <= 56 and (root_rect.right - cx) <= 170
                            if near_top_right and (
                                name.lower() in TITLEBAR_CLOSE_NAMES or auto_id.lower() in TITLEBAR_CHROME_IDS
                            ):
                                in_titlebar = True
                            if root_is_browser and ((cy - root_rect.top) <= 135 or _is_omnibox_name(name)):
                                in_browser_chrome = True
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
                                "in_titlebar": in_titlebar,
                                "in_browser_chrome": in_browser_chrome,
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
    allow_window_close: bool = False,
    allow_browser_chrome: bool = False,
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
        # auto: search foreground app/page first, then Desktop icons.
        # Do NOT silently fall back to Windows Taskbar when a foreground app/browser is active
        # (prevents clicking Windows Notifications or tray chevron instead of bottom-right web widgets!).
        candidates = _collect_uia_elements(filter_text=query, control_type=control_type, max_elements=30, scope="foreground")
        if not candidates:
            candidates.extend(_collect_desktop_icons(filter_text=query))

    if not candidates and control_type:
        candidates = _collect_uia_elements(filter_text=query, control_type="", max_elements=30, scope="foreground")
        candidates.extend(_collect_desktop_icons(filter_text=query))

    if not allow_window_close and candidates:
        safe_candidates = [c for c in candidates if not c.get("in_titlebar")]
        if not safe_candidates and any(c.get("in_titlebar") for c in candidates):
            return {
                "found": False,
                "blocked_titlebar_close": True,
                "query": query,
                "message": (
                    f"Blocked clicking top-right window titlebar button '{query}' to prevent accidentally closing the entire app/browser! "
                    "To close an inner modal/post, use desktop_locate_and_click('X button inside the modal/post') or desktop_press_hotkey(['esc']). "
                    "To intentionally close an app or folder window, use desktop_close_window(title_query)."
                ),
            }
        candidates = safe_candidates

    if not allow_browser_chrome and candidates:
        page_candidates = [c for c in candidates if not c.get("in_browser_chrome")]
        if page_candidates:
            candidates = page_candidates
        elif any(_is_omnibox_name(c.get("name", "")) for c in candidates):
            return {
                "found": False,
                "blocked_browser_chrome": True,
                "query": query,
                "message": (
                    f"Blocked clicking the browser Address/Search bar ('{candidates[0].get('name')}') instead of an in-page element! "
                    "To visit a URL use browser_navigate(url). To click a search box or button INSIDE the webpage "
                    "(below the browser bookmarks bar), use desktop_locate_and_click with a clear visual description."
                ),
            }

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
    allow_window_close: bool = False,
) -> dict[str, Any]:
    found = desktop_find_element(
        name=name,
        control_type=control_type,
        scope=scope,
        allow_window_close=allow_window_close,
    )
    if not found.get("found"):
        return {
            "status": "not_found",
            "blocked_titlebar_close": bool(found.get("blocked_titlebar_close")),
            "message": found.get("message")
            or f"No UIA element found for '{name}'. Use desktop_locate_and_click as visual fallback.",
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
