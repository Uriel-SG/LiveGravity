from __future__ import annotations

import base64
import ctypes
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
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

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageGrab, ImageStat

if sys.platform == "darwin":
    from backend.tools.mac import capture
    from backend.tools.mac import clipboard as pyperclip
    from backend.tools.mac import pointer as pyautogui
    from backend.tools.mac.system import open_with_mac
else:
    import pyautogui
    import pyperclip

from backend.tools import office, pixels, system, uia, win32
from backend.tools.uia import auto, norm_text

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.01


# The key that makes a shortcut: the others think in "ctrl", a Mac in "cmd".
MAIN_KEY = "cmd" if win32.IS_MAC else "ctrl"

SAFE_WINDOWS_APPS: dict[str, str] = {
    "notepad": "notepad.exe",
    "block notes": "notepad.exe",
    "blocco note": "notepad.exe",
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
if win32.IS_MAC:
    SAFE_WINDOWS_APPS = {}
    KEY_ALIASES.update(windows="cmd", super="cmd", meta="cmd", win="cmd", command="cmd", option="alt", opt="alt")
    # There these are typed with ctrl: Ctrl+C stops a program, Cmd+C copies
    _TERMINALS = {"terminal", "iterm", "iterm2", "warp", "ghostty", "kitty", "alacritty"}
    _MAC_SHORTCUTS = {
        ("cmd", "l"): ["ctrl", "cmd", "q"], ("alt", "tab"): ["cmd", "tab"], ("alt", "f4"): ["cmd", "q"], ("ctrl", "y"): ["cmd", "shift", "z"],
    }  # fmt: skip


def _as_on_a_mac(keys: list[str], asked: list[str]) -> list[str]:
    """The model knows more Windows shortcuts than Mac ones: here Ctrl+C would do nothing."""
    if win32.process_name(win32.target_hwnd()) in _TERMINALS | pixels.REMOTE_PROCESSES:
        return keys
    known = _MAC_SHORTCUTS.get(tuple(keys))
    if known and (keys[0] != "cmd" or asked[0].strip().lower() in {"win", "windows", "super"}):  # Cmd+L is the address bar, Win+L locks
        return known
    if keys[0] == "ctrl" and "cmd" not in keys and re.fullmatch(r"[abcefhiklnoprstuvwxz]", keys[-1]):
        return ["cmd", *keys[1:]]
    return keys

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

TITLEBAR_CLOSE_NAMES: set[str] = {"close", "chiudi", "cerrar", "fermer", "schliessen", "schließen"}
TITLEBAR_CHROME_IDS: set[str] = {"close", "minimize", "maximize", "restore"}
# Words the model adds around the real caption ("pulsante Salva" -> "Salva").
ROLE_WORDS: set[str] = {
    "button", "pulsante", "bottone", "tasto", "campo", "field", "casella", "box", "input", "icona", "icon",
    "menu", "voce", "scheda", "tab", "link", "the", "il", "lo", "la", "l", "di", "del", "della",
}  # fmt: skip
SNAP_RADIUS_PX = 16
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
    return win32.window_title(win32.foreground_hwnd())


def _screen_rect() -> tuple[int, int, int, int]:
    width, height = pyautogui.size()
    return 0, 0, int(width), int(height)


def ensure_target_foreground() -> int:
    """Keyboard and UIA actions must never land in LiveGravity's own console window."""
    target = win32.target_hwnd()
    if target and target != win32.foreground_hwnd() and win32.force_foreground(target):
        time.sleep(0.06)
    return target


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


def grab_screen() -> Image.Image | None:
    """Full-resolution RGB screenshot of the primary monitor."""
    try:
        if win32.IS_MAC:
            return capture.grab()
        return ImageGrab.grab(all_screens=False).convert("RGB")
    except Exception:
        return None


def _thumb(frame: Image.Image | None) -> Image.Image | None:
    if frame is None:
        return None
    return frame.convert("L").resize((320, 200), Image.Resampling.BILINEAR)


def capture_screen_thumb() -> Image.Image | None:
    return _thumb(grab_screen())


_LAST_FRAME: tuple[float, Image.Image] | None = None


def encode_jpeg(img: Image.Image, max_w: int = 1280, quality: int = 75) -> bytes:
    arr = np.asarray(img)
    if img.width > max_w:
        height = max(1, round(img.height * max_w / img.width))
        arr = cv2.resize(arr, (max_w, height), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("JPEG encoding failed.")
    return buf.tobytes()


def capture_live_jpeg_bytes(max_w: int = 1280, quality: int = 75) -> bytes | None:
    """JPEG for the Live stream. Reuses the frame the verification step grabbed a moment ago."""
    recent = _LAST_FRAME
    frame = recent[1] if recent and time.monotonic() - recent[0] < 0.15 else grab_screen()
    try:
        return encode_jpeg(frame, max_w, quality) if frame is not None else None
    except Exception:
        return None


def frame_signature(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("RGB").resize((96, 54), Image.Resampling.BILINEAR), dtype=np.int16)


def signature_changed(before: np.ndarray, after: np.ndarray) -> bool:
    """Counts the changed cells instead of averaging them: a small dialog or a typed word must not be averaged away."""
    return int((np.abs(after - before).sum(axis=2) > 24).sum()) >= 2


def live_jpeg(image: Image.Image, grid: bool = False) -> bytes:
    """Frame for the Live model, with the 0-1000 coordinate lines when asked."""
    frame = image.convert("RGB")
    if frame.width > 1280:
        frame = frame.resize((1280, round(frame.height * 1280 / frame.width)), Image.Resampling.LANCZOS)
    if grid:
        veil = Image.new("RGBA", frame.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(veil)
        for i in range(1, 10):
            x, y, text = frame.width * i // 10, frame.height * i // 10, str(i * 100)
            draw.line([(x, 0), (x, frame.height)], fill=(26, 115, 232, 87))
            draw.line([(0, y), (frame.width, y)], fill=(26, 115, 232, 87))
            for left, top in ((x - 13, 2), (2, y - 7)):
                draw.rectangle([left, top, left + 27, top + 13], fill=(19, 19, 20, 190))
                draw.text((left + 4, top + 1), text, fill=(138, 180, 248, 255))
        frame = Image.alpha_composite(frame.convert("RGBA"), veil).convert("RGB")
    return encode_jpeg(frame, 1280, 72)


def _is_browser_window(title: str) -> bool:
    return win32.is_browser_title(title)


def _is_omnibox_name(name: str) -> bool:
    low = (name or "").lower()
    return any(h in low for h in OMNIBOX_HINTS)


def compute_diff_pct(before: Image.Image | None, after: Image.Image | None) -> float:
    if before is None or after is None or before.size != after.size:
        return -1.0
    diff = ImageChops.difference(before, after)
    mean_val = ImageStat.Stat(diff).mean[0]
    return round((mean_val / 255.0) * 100.0, 3)


def local_diff_pct(before: Image.Image | None, after: Image.Image | None, point: tuple[int, int] | None) -> float:
    """Share of changed pixels around the action: catches checkbox ticks that vanish in a full-screen mean."""
    if before is None or after is None or point is None or before.size != after.size:
        return 0.0
    x, y = point
    box = (max(0, x - 110), max(0, y - 60), min(before.width, x + 110), min(before.height, y + 60))
    if box[2] <= box[0] or box[3] <= box[1]:
        return 0.0
    a = np.asarray(before.crop(box).convert("L"), dtype=np.int16)
    b = np.asarray(after.crop(box).convert("L"), dtype=np.int16)
    return round(float((np.abs(a - b) > 24).mean()) * 100.0, 2)


def _changed(diff_pct: float, local_pct: float) -> bool:
    return diff_pct < 0 or diff_pct >= 0.12 or local_pct >= 0.25


def get_focused_control_info() -> dict[str, str]:
    item = uia.focused_element()
    if item is None:
        return {"name": "", "type": ""}
    info = {"name": item["name"][:100], "type": item["type"]}
    if item.get("value"):
        info["value"] = item["value"]
    return info


def _focus_key() -> dict[str, Any]:
    item = uia.focused_element() or {}
    return {k: item.get(k) for k in ("name", "type", "automation_id", "rect")}


def _wait_until_settled(
    before: Image.Image | None,
    point: tuple[int, int] | None,
    max_wait: float,
    before_focus: dict[str, Any] | None = None,
) -> Image.Image | None:
    """Returns as soon as the UI reacted and stopped moving; waits longer only for slow apps."""
    if before is None:
        time.sleep(min(max_wait, 0.14))
        return grab_screen()
    start = time.monotonic()
    before_thumb = _thumb(before)
    previous: Image.Image | None = None
    changed_at = 0.0
    time.sleep(0.03)
    while True:
        frame = grab_screen()
        thumb = _thumb(frame)
        now = time.monotonic()
        if _changed(compute_diff_pct(before_thumb, thumb), local_diff_pct(before, frame, point)):
            changed_at = changed_at or now
            if previous is not None and compute_diff_pct(previous, thumb) < 0.05:
                return frame
            if now - changed_at > 0.3:  # video or endless animation
                return frame
        elif before_focus is not None and now - start > 0.06 and _focus_key() != before_focus:
            return frame  # no visible effect, but the focus moved: the click was received
        if now - start >= max_wait:
            return frame
        previous = thumb
        time.sleep(0.02)


def desktop_select_text(text: str, occurrence: int = 1) -> dict[str, Any]:
    if not (text or "").strip():
        raise ValueError("text must not be empty.")
    return uia.select_text(win32.target_hwnd(), text, max(1, int(occurrence or 1)))


def _build_verification(
    action_kind: str,
    before_win: str,
    before_thumb: Image.Image | None,
    settle_sec: float = 0.4,
    before_frame: Image.Image | None = None,
    point: tuple[int, int] | None = None,
    before_focus: dict[str, Any] | None = None,
) -> dict[str, Any]:
    global _LAST_FRAME
    focus_moved = False
    local_pct = 0.0
    if before_frame is not None:
        after_frame = _wait_until_settled(before_frame, point, settle_sec, before_focus)
        focus_moved = before_focus is not None and _focus_key() != before_focus
        after_thumb = _thumb(after_frame)
        local_pct = local_diff_pct(before_frame, after_frame, point)
        if after_frame is not None:
            _LAST_FRAME = (time.monotonic(), after_frame)
    else:
        if settle_sec > 0:
            time.sleep(settle_sec)
        after_thumb = capture_screen_thumb()
    after_win = get_active_window_title()
    diff_pct = compute_diff_pct(before_thumb, after_thumb)
    focused = get_focused_control_info()
    screen_changed = _changed(diff_pct, local_pct)
    window_changed = before_win != after_win

    warnings: list[str] = []
    note = ""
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
            if _point_in_browser_page(point):
                # Following a link inside the page is expected to change the title.
                note = f"Page changed from '{before_win}' to '{after_win}'."
            else:
                warnings.append(
                    f"NAVIGATION DRIFT: Browser tab/page changed from '{before_win}' to '{after_win}'. "
                    "Verify you did not accidentally click a bookmark or tab; use browser_navigate(url) to return if wrong."
                )
        if not screen_changed and not window_changed and not focus_moved:
            warnings.append(
                f"Nothing visibly changed after the click (diff={diff_pct}%). Do NOT blindly click again: "
                "it may have toggled something. Check the fresh frame or call desktop_verify_screen first."
            )

    result: dict[str, Any] = {
        "screen_changed": screen_changed,
        "pixel_diff_pct": diff_pct,
        "window_changed": window_changed,
        "before_window": before_win,
        "after_window": after_win,
        "focused_control": focused,
        "warning": " | ".join(warnings),
    }
    if note:
        result["note"] = note
    return result


def _point_in_browser_page(point: tuple[int, int] | None) -> bool:
    if point is None:
        return False
    rect = win32.window_rect(win32.foreground_hwnd())
    return rect is not None and point[1] - rect[1] > 135


def unpark_mouse() -> None:
    """A pointer resting in a corner since before the request would make every key press fail. Called when a request
    begins: moving the mouse into a corner afterwards still stops the assistant."""
    if not win32.IS_WINDOWS and not win32.IS_MAC:
        return
    x, y = pyautogui.position()
    width, height = pyautogui.size()
    if x in (0, width - 1) and y in (0, height - 1):
        place = (width // 2 if x else 40, height // 2 if y else 40)
        pyautogui.warp(*place) if win32.IS_MAC else ctypes.windll.user32.SetCursorPos(*place)


def _safe_px(px: int | float, py: int | float) -> tuple[int, int]:
    """Clamp one pixel inside the screen: the exact corners trigger PyAutoGUI's failsafe on the next action."""
    cx, cy = clamp_screen_px(px, py)
    width, height = pyautogui.size()
    return max(1, min(int(width) - 2, cx)), max(1, min(int(height) - 2, cy))


def desktop_click_px(
    px: int,
    py: int,
    button: str = "left",
    clicks: int = 1,
    expected_hwnd: int = 0,
) -> dict[str, Any]:
    btn, click_count = _validate_click_params(button, clicks)
    cx, cy = _safe_px(px, py)
    nx, ny = screen_to_norm(cx, cy)

    if expected_hwnd and not win32.is_same_app_surface(win32.root_hwnd_at(cx, cy), expected_hwnd):
        # Another window (often our own console after an approval) covers the target.
        win32.force_foreground(expected_hwnd)
        time.sleep(0.12)
        hit = win32.root_hwnd_at(cx, cy)
        if not win32.is_same_app_surface(hit, expected_hwnd):
            return {
                "status": "occluded",
                "clicked": False,
                "message": (
                    f"Not clicked: '{win32.window_title(hit)[:80]}' covers the target in "
                    f"'{win32.window_title(expected_hwnd)[:80]}'. Focus or move the windows, then retry."
                ),
            }

    before_win = get_active_window_title()
    pyautogui.moveTo(cx, cy)
    time.sleep(0.03)  # let hover effects render so they are not mistaken for the click result
    before = grab_screen()
    focus = _focus_key()
    pyautogui.click(x=cx, y=cy, button=btn, clicks=click_count, interval=0.06 if click_count > 1 else 0.0)
    landed = pyautogui.position()
    verification = _build_verification(
        "click", before_win, _thumb(before), before_frame=before, point=(cx, cy), before_focus=focus
    )
    if abs(int(landed[0]) - cx) > 2 or abs(int(landed[1]) - cy) > 2:
        extra = f"The mouse was moved during the click (cursor at {int(landed[0])},{int(landed[1])}); verify the result."
        verification["warning"] = " | ".join(w for w in (verification["warning"], extra) if w)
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


def snap_to_control(px: int, py: int, radius: int = SNAP_RADIUS_PX) -> dict[str, Any]:
    """Turns an estimated coordinate into a control.

    A point already on a control is kept as is. A near miss is moved to the closest control within
    `radius` pixels, which absorbs the error of coordinates read from a downscaled video frame.
    """
    cx, cy = _safe_px(px, py)
    result: dict[str, Any] = {"x_px": cx, "y_px": cy, "snapped": False, "hwnd": win32.root_hwnd_at(cx, cy)}
    hit = uia.element_at(cx, cy)
    if hit is None:
        return result
    if hit["type"] in uia.INTERACTIVE_TYPES:
        result.update(label=hit["name"], element_type=hit["type"])
        return result

    try:
        controls = window_controls(result["hwnd"])
    except Exception:
        return result
    best: dict[str, Any] | None = None
    best_key: tuple[float, float] = (float(radius) + 0.01, 0.0)
    for el in controls:
        if el["type"] == "Document" or not el["enabled"]:
            continue
        left, top, right, bottom = el["rect"]
        gap = max(left - cx, 0, cx - right + 1) + max(top - cy, 0, cy - bottom + 1)
        key = (float(gap), float((right - left) * (bottom - top)))
        if key < best_key:
            best, best_key = el, key
    if best is None:
        return result
    result.update(label=best["name"], element_type=best["type"])
    if best_key[0] > 0:
        result.update(x_px=best["x_px"], y_px=best["y_px"], snapped=True)
    return result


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
    px, py = _safe_px(px, py)
    pyautogui.moveTo(px, py)
    return {"status": "ok", "x_norm": x, "y_norm": y, "x_px": px, "y_px": py}


def desktop_drag(
    from_x: int,
    from_y: int,
    to_x: int,
    to_y: int,
    duration: float = 0.3,
) -> dict[str, Any]:
    sx, sy = _safe_px(*norm_to_screen(from_x, from_y))
    tx, ty = _safe_px(*norm_to_screen(to_x, to_y))
    dur = max(0.15, min(2.0, float(duration)))
    before_win = get_active_window_title()
    pyautogui.moveTo(sx, sy)
    before = grab_screen()
    pyautogui.mouseDown(button="left")
    try:
        # A tiny first step crosses the system drag threshold; the pause lets the drop target react.
        pyautogui.moveTo(sx + (6 if tx >= sx else -6), sy, duration=0.0)
        time.sleep(0.05)
        pyautogui.moveTo(tx, ty, duration=dur)
        time.sleep(0.08)
    finally:
        pyautogui.mouseUp(button="left")
    return {
        "status": "ok",
        "verification": _build_verification("drag", before_win, _thumb(before), before_frame=before, point=(tx, ty)),
        "from_px": {"x": sx, "y": sy},
        "to_px": {"x": tx, "y": ty},
        "duration": dur,
    }


class _ClipboardGuard:
    """Pastes through the clipboard, then gives the user's own content back.

    The restore is delayed: slow apps (Electron, RDP, ERPs) read the clipboard well after Ctrl+V and
    would otherwise paste the *old* content. Consecutive pastes share a single pending restore.
    """

    DELAY = 1.8 if win32.IS_MAC else 0.7  # a busy Mac was seen reading it after more than a second

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._original: str | None = None
        self._ours: str | None = None
        self._timer: threading.Timer | None = None
        self._generation = 0

    def put(self, text: str) -> None:
        with self._lock:
            self._generation += 1
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
                try:
                    now = pyperclip.paste()
                    if now != self._ours:  # the user copied something since our last paste: that is what to give back
                        self._original = now
                except Exception:
                    pass
            else:
                try:
                    self._original = pyperclip.paste()
                except Exception:
                    self._original = None
            pyperclip.copy(text)
            self._ours = text

    def schedule_restore(self) -> None:
        with self._lock:
            self._timer = threading.Timer(self.DELAY, self._restore, args=(self._generation,))
            self._timer.daemon = True
            self._timer.start()

    def _restore(self, generation: int) -> None:
        with self._lock:
            if generation != self._generation:
                return  # superseded by a newer paste
            self._timer = None
            try:
                # Leave the clipboard alone when the user copied something in the meantime.
                if self._original is not None and pyperclip.paste() == self._ours:
                    pyperclip.copy(self._original)
            except Exception:
                pass
            self._original = self._ours = None


_CLIPBOARD = _ClipboardGuard()


def _paste_text(text: str, sync_delay: float = 0.0) -> None:
    keep_binary = not win32.clipboard_is_text_or_empty()
    if keep_binary and len(text) <= 400 and "\n" not in text:
        win32.type_unicode(text)  # an image or files are on the clipboard: do not destroy them
        return
    _CLIPBOARD.put(text)
    time.sleep(0.02 + sync_delay)  # a remote session receives the clipboard a moment later
    pyautogui.hotkey(MAIN_KEY, "v")
    _CLIPBOARD.schedule_restore()


def desktop_type_text(text: str, press_enter: bool = False) -> dict[str, Any]:
    if not isinstance(text, str):
        raise ValueError("text must be a string.")
    if len(text) > 5000:
        raise ValueError("text exceeds maximum length of 5000 characters.")

    before = get_focused_control_info()
    _paste_text(text)
    time.sleep(0.06)

    result: dict[str, Any] = {
        "status": "ok",
        "chars": len(text),
        "press_enter": bool(press_enter),
        "window": get_active_window_title(),
        "focused_control": {k: before[k] for k in ("name", "type") if k in before},
    }
    if before.get("type") in {"Edit", "ComboBox"} and text and len(text) <= 150:
        # Read the field back; slow apps get a few extra chances before we report a mismatch.
        verified = False
        for _ in range(6):
            now = get_focused_control_info()
            if norm_text(text) in norm_text(now.get("value", "")):
                verified = True
                break
            time.sleep(0.05)
        if verified:
            result["text_verified"] = True
        elif "value" in now or "value" in before:
            result["text_verified"] = False
            result["warning"] = f"The field now contains '{now.get('value', '')[:80]}': check it before continuing."
    elif before.get("type") in uia.NON_EDITABLE_FOCUS:
        result["warning"] = (
            f"Focus was on a {before['type']} ('{before.get('name', '')}'), not on a text field: "
            "the text was probably lost. Click the field first."
        )

    if press_enter:
        if len(text) > 150:
            time.sleep(0.1)
        pyautogui.press("enter")
    return result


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
    return _as_on_a_mac(normalized, [str(k) for k in keys]) if win32.IS_MAC else normalized


def desktop_press_hotkey(keys: list[str]) -> dict[str, Any]:
    normalized = normalize_keys(keys)
    if set(normalized) in ({"win", "l"}, {"ctrl", "cmd", "q"}):
        locked = win32.lock_workstation()
        return {
            "status": "ok" if locked else "error",
            "keys": normalized,
            "verified": locked,
            "message": "The PC is locked. Until the user unlocks it you can talk but not see or operate the screen."
            if locked
            else "Windows did not confirm the lock.",
        }
    conflict = office.shortcut_conflict(normalized)
    if conflict:
        return {"status": "error", "error": conflict}
    before_win = get_active_window_title()
    before = grab_screen()
    if len(normalized) > 1 and normalized[-1] in win32.NAVIGATION_KEYS and set(normalized[:-1]) <= {"ctrl", "shift", "alt", "win"}:
        win32.press_navigation(normalized[-1], normalized[:-1])
    elif len(normalized) == 1:
        pyautogui.press(normalized[0])
    else:
        pyautogui.hotkey(*normalized)
    verification = _build_verification("hotkey", before_win, _thumb(before), settle_sec=0.3, before_frame=before)
    return {"status": "ok", "keys": normalized, "verification": verification}


_SCROLL_NOTCHES = {"little": 3, "page": 7, "end": 7}
_END_REPEATS = 30  # browsers cap a single wheel event at about one screen


def desktop_scroll(
    direction: str = "down",
    amount: str = "page",
    x: int | None = None,
    y: int | None = None,
) -> dict[str, Any]:
    """The direction is a word, not a sign: the Live model often sent a positive number to go down."""
    way = str(direction or "").strip().lower()
    if way not in {"down", "up"}:
        raise ValueError("direction must be 'down' or 'up'.")
    size = str(amount or "page").strip().lower()
    if size not in _SCROLL_NOTCHES:
        raise ValueError("amount must be 'little', 'page' or 'end'.")
    wheel = 120 * _SCROLL_NOTCHES[size] * (1 if way == "up" else -1)
    before_win = get_active_window_title()
    moved_to: dict[str, int] | None = None
    if x is not None and y is not None:
        px, py = _safe_px(*norm_to_screen(x, y))
        moved_to = {"x": px, "y": py}
    else:
        # The wheel acts on the window under the cursor: bring the cursor over the target window.
        target = win32.target_hwnd()
        rect = uia.clip_rect(win32.window_rect(target) or (0, 0, 0, 0), _screen_rect())
        cursor = pyautogui.position()
        # On a Mac the menu bar belongs to the program in front, but there the wheel does nothing
        outside = win32.IS_MAC and rect and not (rect[0] <= cursor[0] < rect[2] and rect[1] <= cursor[1] < rect[3])
        if rect and (outside or not win32.is_same_app_surface(win32.root_hwnd_at(int(cursor[0]), int(cursor[1])), target)):
            moved_to = {"x": (rect[0] + rect[2]) // 2, "y": (rect[1] + rect[3]) // 2}
    if moved_to:
        pyautogui.moveTo(moved_to["x"], moved_to["y"])
    before = grab_screen()
    for _ in range(_END_REPEATS if size == "end" else 1):
        pyautogui.scroll(wheel)
        if size == "end":
            time.sleep(0.03)
    verification = _build_verification("scroll", before_win, _thumb(before), settle_sec=0.5, before_frame=before)
    moved = bool(verification.get("screen_changed"))
    result = {"status": "ok", "direction": way, "amount": size, "moved": moved, "moved_to_px": moved_to, "verification": verification}
    if not moved:
        edge, other = ("bottom", "up") if way == "down" else ("top", "down")
        result["note"] = (
            f"Nothing moved: either this is already the {edge} (then only direction '{other}' can move it) or the pointer is "
            "not over the scrollable area: pass x and y inside it."
        )
        return result
    try:  # the video frame arrives late: without this the model scrolls past what it is looking for
        result["now_visible"] = [line[:90] for line in desktop_read_screen().get("lines", [])[:45]]
    except Exception:
        result["now_visible"] = []
    return result


def desktop_list_windows(filter_text: str = "") -> dict[str, Any]:
    needle = norm_text(filter_text)
    windows = [w for w in win32.app_windows() if not needle or needle in norm_text(w["title"])]
    return {"status": "ok", "count": len(windows), "windows": windows[:40]}


def _match_windows(query: str) -> list[dict[str, Any]]:
    """Best title matches first. Our own console is only returned when asked for by name."""
    needle = norm_text(query)
    wants_console = "livegravity" in needle
    ranked: list[tuple[int, dict[str, Any]]] = []
    for win in desktop_list_windows(filter_text=query)["windows"]:
        if not wants_console and win32.is_console_window(win["hwnd"]):
            continue
        title = norm_text(win["title"])
        if title == needle:
            rank = 0
        elif re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", title):
            rank = 1
        else:
            rank = 2
        ranked.append((rank, win))
    ranked.sort(key=lambda item: item[0])
    if ranked or len(needle) < 3:
        return [win for _, win in ranked]
    # Chat programs put the name of the open chat in the title: "Telegram" is only the name of the program
    if win32.IS_MAC:  # there no title has it
        whole = re.compile(rf"(?<!\w){re.escape(needle)}(?!\w)")
        return [w for w in win32.app_windows() if whole.search(norm_text(f"{w.get('app', '')} | {win32.process_name(w['hwnd'])}"))]
    return [w for w in win32.app_windows() if norm_text(win32.process_name(w["hwnd"]).removesuffix(".exe")) == needle]


def _open_titles() -> list[str]:
    return [w["title"] for w in desktop_list_windows()["windows"][:15]]


def desktop_focus_window(title_query: str) -> dict[str, Any]:
    query = (title_query or "").strip()
    if not query:
        raise ValueError("title_query must not be empty.")
    matches = _match_windows(query)
    if not matches:
        return {"status": "not_found", "query": query, "open_windows": _open_titles()}

    target = matches[0]
    active = win32.force_foreground(target["hwnd"])
    return {
        "status": "ok" if active else "warning",
        "focused_title": target["title"],
        "hwnd": target["hwnd"],
        "verified_active": active,
        "active_window": get_active_window_title(),
        "other_matches": [w["title"] for w in matches[1:5]],
    }


def desktop_close_window(title_query: str) -> dict[str, Any]:
    query = (title_query or "").strip()
    if not query:
        raise ValueError("title_query must not be empty.")
    matches = _match_windows(query)
    if not matches:
        return {"status": "not_found", "query": query, "verified_closed": False, "open_windows": _open_titles()}
    if len(matches) > 1 and norm_text(matches[0]["title"]) != norm_text(query):
        return {
            "status": "ambiguous",
            "verified_closed": False,
            "message": "Several windows match: nothing was closed. Call again with the full title of the right one.",
            "matches": [w["title"] for w in matches[:8]],
        }

    target = matches[0]
    hwnd = target["hwnd"]
    win32.close_window(hwnd)
    closed = False
    for _ in range(30):
        time.sleep(0.05)
        if win32.window_gone(hwnd):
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


def _normalize_url(url: str) -> str:
    clean = (url or "").strip()
    if not clean:
        raise ValueError("url must not be empty.")
    if not clean.lower().startswith(("http://", "https://")):
        clean = "https://" + clean
    return clean


def browser_navigate(url: str) -> dict[str, Any]:
    clean = _normalize_url(url)
    before_win = get_active_window_title()

    browser = 0
    for win in win32.app_windows():
        # Never drive the console tab itself: Ctrl+L there would navigate away and kill the live session.
        if not win32.is_console_window(win["hwnd"]) and win32.is_browser_hwnd(win["hwnd"]):
            browser = win["hwnd"]
            break
    if not browser or not win32.force_foreground(browser):
        before = capture_screen_thumb()
        webbrowser.open(clean)
        verification = _build_verification("navigate", before_win, before, settle_sec=1.2)
        return {"status": "ok", "method": "webbrowser.open", "url": clean, "verification": verification}

    before_win = get_active_window_title()
    before_frame = grab_screen()
    pyautogui.hotkey(MAIN_KEY, "l")
    time.sleep(0.1)
    _paste_text(clean)
    time.sleep(0.06)
    pyautogui.press("enter")

    # The tab title changes when the new page starts rendering: a far better signal than a fixed sleep.
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline and get_active_window_title() == before_win:
        time.sleep(0.08)
    verification = _build_verification(
        "navigate", before_win, _thumb(before_frame), settle_sec=0.8, before_frame=before_frame
    )
    return {"status": "ok", "method": "ctrl_l_paste_enter", "url": clean, "verification": verification}


def _start_menu_match(name: str) -> Path | None:
    """Finds an installed app by its Start Menu shortcut ('excel', 'spotify', the company ERP...)."""
    needle = norm_text(name)
    if len(needle) < 3:
        return None
    best: tuple[int, int, Path] | None = None
    for root in (os.environ.get("APPDATA"), os.environ.get("PROGRAMDATA")):
        base = Path(root or "") / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        if not root or not base.is_dir():
            continue
        for link in base.rglob("*.lnk"):
            stem = norm_text(link.stem)
            if "uninstall" in stem or "disinstalla" in stem:
                continue
            if stem == needle:
                rank = 0
            elif re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", stem):
                rank = 1
            else:
                continue
            key = (rank, len(stem), link)
            if best is None or key[:2] < best[:2]:
                best = key
    return best[2] if best else None


def _await_new_window(known: set[int], before_fg: int, names: tuple[str, ...] = (), timeout: float = 7.0) -> dict[str, Any]:
    """Waits for the launched app to show up and focuses it, so the next action does not hit the old window."""
    started = time.monotonic()
    wanted = [norm_text(n) for n in names if n]
    while time.monotonic() - started < timeout:
        time.sleep(0.08)
        if wanted and time.monotonic() - started > 0.6:
            # Programs with a single window (WhatsApp, Settings...) come back instead of opening another one.
            for win in win32.app_windows():
                if win["hwnd"] in known and any(n in norm_text(f"{win['title']} {win.get('app', '')}") for n in wanted) and not win32.is_console_window(win["hwnd"]):
                    if win["is_active"] or (time.monotonic() - started > 1.5 and win32.force_foreground(win["hwnd"])):
                        return {"window_ready": True, "window": win["title"], "was_already_open": True}
                    break
        for win in win32.app_windows():
            if win["hwnd"] not in known:
                win32.force_foreground(win["hwnd"])
                time.sleep(0.15)
                return {"window_ready": True, "window": win32.window_title(win["hwnd"])}
        fg = win32.foreground_hwnd()
        if fg and fg != before_fg and not win32.is_console_window(fg):
            return {"window_ready": True, "window": win32.window_title(fg)}
    return {"window_ready": False, "warning": "No new window appeared yet: check with desktop_list_windows."}


def launch(kind: str, target: str, starter: Any, names: tuple[str, ...] = ()) -> dict[str, Any]:
    known = {w["hwnd"] for w in win32.app_windows()}
    before_fg = win32.foreground_hwnd()
    starter()
    return {"status": "ok", "kind": kind, "target": target, **_await_new_window(known, before_fg, names)}


def _shell_open(path: Path) -> None:
    if hasattr(os, "startfile"):
        os.startfile(str(path))
    elif win32.IS_MAC:
        open_with_mac(str(path))
    else:
        subprocess.Popen([str(path)], shell=False)


def desktop_open_app_or_url(target: str) -> dict[str, Any]:
    clean = (target or "").strip()
    if not clean:
        raise ValueError("target must not be empty.")
    if "\n" in clean or "\r" in clean or "\x00" in clean:
        raise ValueError("Invalid control characters in target.")

    lower = clean.lower()
    if lower.startswith(("http://", "https://")):
        opened = webbrowser.open(clean)
        return {"status": "ok", "kind": "url", "target": clean, "opened": bool(opened)}

    if lower in SAFE_WINDOWS_APPS:
        exe = SAFE_WINDOWS_APPS[lower]
        resolved = shutil.which(exe) or exe
        if resolved.lower().endswith((".cmd", ".bat")):  # e.g. VS Code's 'code' is a script, not an .exe
            return launch(
                "app", exe, lambda: subprocess.Popen(["cmd.exe", "/c", resolved], creationflags=0x08000000)
            )
        return launch("app", exe, lambda: subprocess.Popen([resolved], shell=False))

    candidate = Path(clean).expanduser()
    if candidate.is_absolute() and candidate.exists():
        return launch("path", str(candidate), lambda: _shell_open(candidate))

    # Search user / OneDrive / Public Desktop folders for matching shortcut, file, or folder name
    desktop_dirs = [
        Path.home() / "Desktop",
        Path.home() / "OneDrive" / "Desktop",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
    ]
    wanted = norm_text(clean)
    for ddir in desktop_dirs:
        try:
            entries = list(ddir.iterdir()) if ddir.is_dir() else []
        except OSError:
            continue
        for entry in entries:
            if wanted in (norm_text(entry.name), norm_text(entry.stem)):
                return launch("desktop_item", str(entry), lambda e=entry: _shell_open(e))

    app = system.find_app(clean)  # Store apps (WhatsApp, Teams, the new Outlook...) have no shortcut file
    if app is not None:
        return launch("app", app[0], lambda: system.start_app(app[1]), (app[0],))

    shortcut = _start_menu_match(clean)
    if shortcut is not None:
        return launch("start_menu", shortcut.stem, lambda: _shell_open(shortcut))

    if _match_windows(clean):  # "open X" often means a window that is already open
        return {"kind": "open_window", "target": clean, **desktop_focus_window(clean)}

    raise ValueError(
        f"Unsupported target '{clean}'. Use an http(s) URL, the name of an installed app, "
        "a Desktop item name, or an existing absolute path."
    )


def _with_norm(el: dict[str, Any]) -> dict[str, Any]:
    el["x_norm"], el["y_norm"] = screen_to_norm(el["x_px"], el["y_px"])
    return el


def window_controls(hwnd: int, include_text: bool = False) -> list[dict[str, Any]]:
    """Controls of a window: from UI Automation or, when it is just a picture (RDP, Citrix...), from its pixels."""
    controls = uia.collect_window(hwnd, _screen_rect(), include_text=include_text)
    if pixels.is_picture_only(hwnd, controls) and pixels.available():
        return pixels.collect_window(hwnd, _screen_rect())
    return controls


def _matches(el: dict[str, Any], needle: str) -> bool:
    if needle and el.get("source") == "pixels":
        return pixels.fold(needle) in pixels.fold(el["name"])
    return not needle or needle in norm_text(el["name"]) or needle in norm_text(el.get("automation_id", ""))


def _collect_desktop_icons(filter_text: str = "") -> list[dict[str, Any]]:
    """Desktop icons. `covered` marks the ones hidden behind a window, which must not be clicked."""
    needle = norm_text(filter_text)
    out: list[dict[str, Any]] = []
    try:
        icons = uia.collect_window(win32.desktop_listview_hwnd(), _screen_rect())
    except Exception:
        return []
    for el in icons:
        if not _matches(el, needle):
            continue
        el["type"] = "DesktopIcon"
        root = win32.root_hwnd_at(el["x_px"], el["y_px"])
        el["covered"] = win32.window_class(root) not in {"Progman", "WorkerW"}
        el["hwnd"] = root
        out.append(_with_norm(el))
    return out


def _collect_taskbar_elements(filter_text: str = "", max_elements: int = 30) -> list[dict[str, Any]]:
    needle = norm_text(filter_text)
    try:
        items = uia.collect_window(win32.taskbar_hwnd(), _screen_rect())
    except Exception:
        return []
    out = [_with_norm(el) for el in items if _matches(el, needle)]
    for el in out:
        el["type"] = f"Taskbar{el['type']}"
    return out[:max_elements]


def _collect_uia_elements(
    filter_text: str = "",
    control_type: str = "",
    max_elements: int = 50,
    scope: str = "foreground",
) -> list[dict[str, Any]]:
    """Visible controls of the target window plus its open menus/drop-downs (which come first)."""
    if auto is None:
        return []
    needle = norm_text(filter_text)
    type_needle = (control_type or "").strip().lower().removesuffix("control")
    hwnd = win32.target_hwnd()
    results: list[dict[str, Any]] = []

    for surface in [*win32.related_popups(hwnd), hwnd]:
        try:
            found = window_controls(surface, include_text=bool(needle))
        except Exception:
            continue
        root_rect = win32.window_rect(surface)
        for el in found:
            if type_needle and type_needle not in el["type"].lower():
                continue
            if not _matches(el, needle):
                continue
            near_top_right = (
                root_rect is not None
                and el["y_px"] - root_rect[1] <= 56
                and (el["x_px"] - root_rect[0] if win32.IS_MAC else root_rect[2] - el["x_px"]) <= 170
            )
            el["in_titlebar"] = near_top_right and (
                norm_text(el["name"]) in TITLEBAR_CLOSE_NAMES or el["automation_id"].lower() in TITLEBAR_CHROME_IDS
            )
            el["in_browser_chrome"] = bool(el.get("in_browser_chrome")) or (
                _is_omnibox_name(el["name"]) and win32.is_browser_hwnd(surface)
            )
            results.append(_with_norm(el))
            if len(results) >= max_elements:
                return results
    return results


_PICTURE_WINDOWS: dict[int, tuple[float, bool]] = {}


def is_picture_window(hwnd: int) -> bool:
    """Remote session or custom-drawn program: its controls exist only as pixels."""
    if not hwnd or not pixels.available():
        return False
    checked, is_picture = _PICTURE_WINDOWS.get(hwnd, (0.0, False))
    if time.monotonic() - checked > 60:
        is_picture = pixels.is_picture_only(hwnd, uia.collect_window(hwnd, _screen_rect()))
        _PICTURE_WINDOWS[hwnd] = (time.monotonic(), is_picture)
    return is_picture


def picture_lines() -> list[str] | None:
    """Text of the window in front when it is only a picture, None for ordinary windows."""
    hwnd = win32.target_hwnd()
    return pixels.as_table(pixels.collect_window(hwnd, _screen_rect())) if is_picture_window(hwnd) else None


def desktop_read_screen(filter_text: str = "") -> dict[str, Any]:
    """Text of the active window, line by line, read locally: exact codes and figures, no guessing from video."""
    if not pixels.available():
        return {"status": "error", "error": "Text recognition is not available on this computer."}
    hwnd = win32.target_hwnd()
    needle = pixels.fold(filter_text)
    lines = pixels.as_table(pixels.collect_window(hwnd, _screen_rect()))
    shown = [line for line in lines if not needle or needle in pixels.fold(line)]
    return {"status": "ok", "window": win32.window_title(hwnd), "lines": shown[:90], "line_count": len(lines)}


def desktop_list_elements(
    filter_text: str = "",
    max_elements: int = 40,
    scope: str = "auto",
) -> dict[str, Any]:
    limit = max(1, min(100, int(max_elements)))
    sc = (scope or "auto").strip().lower()
    elements: list[dict[str, Any]] = []

    if sc == "desktop_icons":
        elements = _collect_desktop_icons(filter_text=filter_text)
    elif sc == "desktop":
        elements = _collect_desktop_icons(filter_text=filter_text)
        elements.extend(_collect_taskbar_elements(filter_text=filter_text, max_elements=25))
    else:
        elements = _collect_uia_elements(filter_text=filter_text, max_elements=limit, scope="foreground")
        if sc != "foreground":
            if len(elements) < limit:
                elements.extend(e for e in _collect_desktop_icons(filter_text=filter_text) if not e.get("covered"))
            if len(elements) < limit:
                elements.extend(_collect_taskbar_elements(filter_text=filter_text, max_elements=20))

    return {
        "status": "ok",
        "window": win32.window_title(win32.target_hwnd()),
        "scope": sc,
        "count": len(elements[:limit]),
        "elements": elements[:limit],
    }


def text_match_score(text: str, query: str) -> int:
    """How well a caption answers a query. Whole words beat fragments, so 'OK' never matches 'Book'."""
    name, q = norm_text(text), norm_text(query)
    if not name or not q:
        return 0
    if name == q:
        return 100
    closeness = round(12 * len(q) / max(len(name), len(q)))
    if re.search(rf"(?<!\w){re.escape(q)}(?!\w)", name):
        return (70 if name.startswith(q) else 58) + closeness
    if q in name and len(q) >= 4:
        return 32 + closeness
    return 0


def score_uia_match(element: dict[str, Any], query: str, control_type: str = "") -> int:
    score = text_match_score(element.get("name") or "", query)
    if element.get("source") == "pixels" and score < 100:
        name, wanted = pixels.fold(element["name"]), pixels.fold(query)
        if name == wanted:
            score = 100
        elif len(wanted) >= 4 and wanted in name:
            score = max(score, 50 + round(12 * len(wanted) / len(name)))
        if element["type"] == "Text":
            score -= 15  # "Salva" means the button, not a sentence that mentions it
    if score < 100:
        by_id = text_match_score(element.get("automation_id") or "", query)
        score = max(score, round(by_id * 0.7))
    if score == 0:
        return 0
    if element.get("interactive"):
        score += 20
    if control_type and control_type.strip().lower() in (element.get("type") or "").lower():
        score += 25
    if element.get("enabled") is False:
        score -= 40
    return score


def _same_spot(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """A list item and the text inside it are one target, not two."""
    if "rect" not in a or "rect" not in b:
        return a["x_px"] == b["x_px"] and a["y_px"] == b["y_px"]

    def inside(inner: dict[str, Any], outer: dict[str, Any]) -> bool:
        left, top, right, bottom = outer["rect"]
        return left <= inner["x_px"] <= right and top <= inner["y_px"] <= bottom

    return inside(a, b) or inside(b, a)


def _strip_role_words(query: str) -> str:
    kept = [w for w in re.split(r"[\s']+", query) if norm_text(w) not in ROLE_WORDS]
    return " ".join(kept)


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

    def search(text: str) -> list[dict[str, Any]]:
        if sc == "desktop_icons":
            return _collect_desktop_icons(filter_text=text)
        if sc == "desktop":
            return _collect_desktop_icons(filter_text=text) + _collect_taskbar_elements(filter_text=text)
        found = _collect_uia_elements(filter_text=text, control_type=control_type, max_elements=60, scope="foreground")
        if not found and control_type:
            found = _collect_uia_elements(filter_text=text, control_type="", max_elements=60, scope="foreground")
        # Do NOT silently fall back to the Windows Taskbar when a foreground app/browser is active
        # (prevents clicking Windows Notifications or tray chevron instead of bottom-right web widgets!).
        if not found and sc != "foreground":
            found = _collect_desktop_icons(filter_text=text)
        return found

    candidates = search(query)
    if not candidates:
        shorter = _strip_role_words(query)
        if shorter and norm_text(shorter) != norm_text(query):
            candidates = search(shorter)
            query = shorter if candidates else query

    if not allow_window_close and candidates:
        safe_candidates = [c for c in candidates if not c.get("in_titlebar")]
        if not safe_candidates:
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

    covered = [c for c in candidates if c.get("covered")]
    candidates = [c for c in candidates if not c.get("covered")]
    if covered and not candidates:
        return {
            "found": False,
            "query": query,
            "message": (
                f"Desktop icon '{covered[0]['name']}' is hidden behind another window. "
                f"Open it directly with desktop_open_app_or_url('{covered[0]['name']}')."
            ),
        }

    scored = [(score_uia_match(c, query, control_type), c) for c in candidates]
    scored = sorted((item for item in scored if item[0] > 0), key=lambda item: item[0], reverse=True)
    if not scored:
        fallback = _collect_uia_elements(max_elements=15, scope="foreground")
        return {"found": False, "query": query, "suggestions": [e["name"] for e in fallback]}

    top_score, best = scored[0]
    twins = [best]
    for score, other in scored[1:]:
        if score == top_score and not any(_same_spot(other, t) for t in twins):
            twins.append(other)
    if len(twins) > 1:
        return {
            "found": False,
            "ambiguous": True,
            "query": query,
            "message": f"{len(twins)} identical matches for '{query}': nothing was clicked. Pick one by its mark id.",
            "candidates": twins[:12],
        }
    return {"found": True, "element": best, "alternatives": [c["name"] for _, c in scored[1:5]]}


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
            "candidates": found.get("candidates", []),
            "message": found.get("message")
            or f"No UIA element found for '{name}'. Use desktop_locate_and_click as visual fallback.",
            "suggestions": found.get("suggestions", []),
        }

    el = found["element"]
    click_res = desktop_click_px(
        el["x_px"], el["y_px"], button=button, clicks=clicks, expected_hwnd=int(el.get("hwnd") or 0)
    )
    return {
        **click_res,
        "method": "uia",
        "element_name": el["name"],
        "element_type": el["type"],
    }


def capture_target_preview_b64(px: int, py: int, crop_radius: int = 130) -> str:
    """Captures a zoomed crop of the primary monitor around (px, py) with a red crosshair."""
    try:
        img = grab_screen()
        if img is None:
            return ""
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
