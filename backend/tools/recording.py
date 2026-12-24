"""Presses the microphone of a chat program to record a voice message, and ends it by sending or throwing it away.

Two families exist: in some (Telegram for Windows) the button is held down and letting go sends; in others (WhatsApp, most
web chats) a click starts and a second button sends. Which one it is, is found out by looking at what happens.
"""

from __future__ import annotations

import ctypes
import re
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

from PIL import ImageChops

from backend.tools import desktop, uia, win32
from backend.tools.desktop import pyautogui

if sys.platform == "win32":
    import winsound

MICROPHONE = "the microphone button that records a voice message, next to the message box at the bottom of the open chat"
PERMISSION = "the button that allows this program to use the microphone, inside a permission request (Consenti, Allow, Yes)"
SEND = "the send button of the voice message being recorded, at the bottom of the chat"
NAMES = {
    "record": re.compile(
        r"\b(?:registra\w*|record\w*|nuov[oa]|new)\b.{0,16}\b(?:vocal|voice|audio)|^(?:messaggio|nota) vocale$|^voice (?:message|note|clip)$",
        re.IGNORECASE,
    ),
    "send": re.compile(r"^(?:invia|send)\b", re.IGNORECASE),
    "discard": re.compile(r"^(?:elimina|annulla|scarta|delete|cancel|discard)\b", re.IGNORECASE),
}
ROW_PX = 90  # send and discard stand in the same bar as the microphone
_DOWN, _UP = 0x0002, 0x0004  # MOUSEEVENTF_LEFTDOWN / LEFTUP


def _left_button(flag: int) -> None:
    """Without PyAutoGUI, whose failsafe would refuse to let go of the button when the pointer is in a corner."""
    if win32.IS_MAC:
        pyautogui.button_down() if flag == _DOWN else pyautogui.button_up()
    else:
        ctypes.windll.user32.mouse_event(flag, 0, 0, 0, 0)


def _point_at(x: int, y: int) -> None:
    pyautogui.warp(x, y) if win32.IS_MAC else ctypes.windll.user32.SetCursorPos(x, y)


def start_tone() -> None:
    """Tells the user when to start speaking."""
    if win32.IS_MAC:
        subprocess.run(["/usr/bin/afplay", "/System/Library/Sounds/Tink.aiff"], timeout=4, check=False)
        return
    try:
        winsound.Beep(880, 160)
    except (RuntimeError, OSError):
        pass


def pick_button(controls: list[dict[str, Any]], kind: str, near: tuple[int, int] | None = None) -> dict[str, Any] | None:
    """The lowest one for the microphone (voice messages already in the chat have similar names), the closest one otherwise."""
    fitting = [c for c in controls if c["type"] == "Button" and c["enabled"] and NAMES[kind].search(c["name"] or "")]
    if near is None:
        return max(fitting, key=lambda c: c["y_px"], default=None)
    fitting = [c for c in fitting if abs(c["y_px"] - near[1]) <= ROW_PX]
    return min(fitting, key=lambda c: abs(c["x_px"] - near[0]), default=None)


def find_button(hwnd: int, kind: str, near: tuple[int, int] | None = None) -> dict[str, Any] | None:
    try:
        found = pick_button(desktop.window_controls(hwnd), kind, near)
    except Exception:
        return None
    return {**found, "hwnd": hwnd} if found else None


def _bar(px: int, py: int) -> Any:
    """What stands to the left of the button: during a recording a timer appears there."""
    image = desktop.grab_screen()
    return None if image is None else image.convert("L").crop((max(0, px - 700), max(0, py - 40), max(1, px - 50), py + 40))


def _changed(before: Any, after: Any) -> bool:
    if before is None or after is None:
        return True
    return sum(ImageChops.difference(before, after).histogram()[24:]) > 400  # more than a blinking cursor


def start(px: int, py: int, hwnd: int = 0) -> dict[str, Any]:
    """`how` in the answer says what ends it: "hold" (the button is still down) or "click"."""
    cx, cy = desktop._safe_px(px, py)
    if hwnd and not win32.is_same_app_surface(win32.root_hwnd_at(cx, cy), hwnd):
        win32.force_foreground(hwnd)
        time.sleep(0.12)
        if not win32.is_same_app_surface(win32.root_hwnd_at(cx, cy), hwnd):
            return {"status": "occluded", "message": "Not pressed: another window covers the button. Move it, then retry."}
    pyautogui.moveTo(cx, cy)
    time.sleep(0.25)  # the hover effect must not be mistaken for a recording
    before = _bar(cx, cy)
    _left_button(_DOWN)
    down = True
    try:
        time.sleep(0.7)
        if _changed(before, _bar(cx, cy)):
            down = False  # left to the caller on purpose
            return {"status": "ok", "how": "hold", "x_px": cx, "y_px": cy, "hwnd": hwnd, "idle": before}
    finally:
        if down:
            _left_button(_UP)
    time.sleep(0.8)
    if _changed(before, _bar(cx, cy)):
        return {"status": "ok", "how": "click", "x_px": cx, "y_px": cy, "hwnd": hwnd, "idle": before}
    return {
        "status": "error",
        "error": "The microphone was pressed but NOTHING IS BEING RECORDED: do not say the message. Look at the screen, that may not have been "
        "the right button.",
    }


def is_over(recording: dict[str, Any], seconds: float = 3.0) -> bool:
    """The bar looks as it did before recording: in a chat that is what sending leaves behind."""
    idle = recording.get("idle")
    deadline = time.monotonic() + seconds
    while idle is not None and time.monotonic() < deadline:
        if not _changed(idle, _bar(recording["x_px"], recording["y_px"])):
            return True
        time.sleep(0.2)
    return False


def _press(x: int, y: int) -> None:
    px, py = desktop._safe_px(x, y)
    _point_at(px, py)
    time.sleep(0.05)
    _left_button(_DOWN)
    _left_button(_UP)


def _name_at(spot: tuple[int, int]) -> str:
    """What the microphone's place is called now: while recording many programs put the send button there."""
    try:
        return (uia.element_at(*spot) or {}).get("name") or ""
    except Exception:
        return ""


def release(recording: dict[str, Any], send: bool) -> None:
    """Lets go of a button that is being held. Elsewhere, it throws the recording away."""
    if not send:
        width, height = pyautogui.size()
        _point_at(width // 2, height // 2)
        time.sleep(0.12)
    _left_button(_UP)


def end(recording: dict[str, Any], send: bool, locate: Callable[[], dict[str, Any] | None] | None = None) -> bool:
    """Sends or discards, and checks that the recording is over. False when the program is still recording."""
    spot = (recording["x_px"], recording["y_px"])
    if recording["how"] == "hold":
        release(recording, send)
        if not send or is_over(recording, 2.0):
            return True
        # It began when the button went down and goes on by itself: it has to be sent with a button like the others

    def by_place() -> dict[str, Any] | None:
        return {"x_px": spot[0], "y_px": spot[1]} if NAMES["send" if send else "discard"].search(_name_at(spot)) else None

    def by_name() -> dict[str, Any] | None:
        return find_button(recording["hwnd"], "send" if send else "discard", spot)

    def same_place() -> dict[str, Any] | None:
        return {"x_px": spot[0], "y_px": spot[1]}

    ways = [by_place, by_name, *([locate] if locate else []), same_place] if send else [by_name]
    for way in ways:
        if NAMES["record"].search(_name_at(spot)):  # the microphone is back in its place: pressing it would start again
            return True
        button = way()
        if button is None:
            continue
        _press(button["x_px"], button["y_px"])
        if is_over(recording, 2.0):
            return True
    if not send:
        pyautogui.press("esc")
        return is_over(recording, 1.0)
    return bool(NAMES["record"].search(_name_at(spot)))
