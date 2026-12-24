"""Mouse and keyboard through Quartz events. It offers the few functions of PyAutoGUI that the program uses, with the same names."""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable
from typing import Any, NamedTuple

import Quartz as Q

FAILSAFE = True
PAUSE = 0.01


class FailSafeException(Exception):
    """The user moved the pointer into a corner of the screen: stop everything."""


class Point(NamedTuple):
    x: int
    y: int


class Size(NamedTuple):
    width: int
    height: int


# Positions of the keys on an American keyboard; letters and symbols are corrected below for the keyboard in use.
_NAMED = {
    "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "delete": 117, "home": 115, "end": 119,
    "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126, "insert": 114, "help": 114,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103,
    "f12": 111, "f13": 105, "f14": 107, "f15": 113, "f16": 106, "f17": 64, "f18": 79, "f19": 80, "f20": 90,
}  # fmt: skip
_AMERICAN = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15,
    "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29,
    "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44,
    "n": 45, "m": 46, ".": 47, "`": 50,
}  # fmt: skip
MODIFIERS = {
    "cmd": (55, Q.kCGEventFlagMaskCommand), "shift": (56, Q.kCGEventFlagMaskShift), "alt": (58, Q.kCGEventFlagMaskAlternate),
    "ctrl": (59, Q.kCGEventFlagMaskControl), "fn": (63, Q.kCGEventFlagMaskSecondaryFn),
}  # fmt: skip


def _keyboard_in_use() -> dict[str, int]:
    """Where each character is on the user's keyboard: on a French one Cmd+A is not where the American one has it.

    macOS only answers on the main thread, so this runs once, when the module is loaded.
    """
    if threading.current_thread() is not threading.main_thread():
        return {}
    try:
        carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        carbon.TISCopyCurrentKeyboardLayoutInputSource.restype = ctypes.c_void_p
        carbon.TISGetInputSourceProperty.restype = ctypes.c_void_p
        carbon.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFDataGetBytePtr.restype = ctypes.c_void_p
        cf.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
        source = carbon.TISCopyCurrentKeyboardLayoutInputSource()
        data = carbon.TISGetInputSourceProperty(source, ctypes.c_void_p.in_dll(carbon, "kTISPropertyUnicodeKeyLayoutData"))
        if not data:
            return {}
        layout = cf.CFDataGetBytePtr(data)
        carbon.UCKeyTranslate.argtypes = [
            ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_uint16),
        ]  # fmt: skip
        found: dict[str, int] = {}
        for code in range(51):
            dead, length, chars = ctypes.c_uint32(0), ctypes.c_ulong(0), (ctypes.c_uint16 * 4)()
            failed = carbon.UCKeyTranslate(
                layout, code, 3, 0, int(carbon.LMGetKbdType()), 1, ctypes.byref(dead), 4, ctypes.byref(length), chars
            )
            if not failed and length.value == 1 and chars[0] > 32:
                found.setdefault(chr(chars[0]).lower(), code)
        return found
    except Exception:
        return {}


_CHARACTERS = {**_AMERICAN, **_keyboard_in_use()}
KEYBOARD_KEYS = [*_NAMED, *_CHARACTERS, *MODIFIERS]
_source = Q.CGEventSourceCreate(Q.kCGEventSourceStatePrivate)  # the keys the user is holding do not mix with ours
_held: str | None = None


def size() -> Size:
    bounds = Q.CGDisplayBounds(Q.CGMainDisplayID())
    return Size(int(bounds.size.width), int(bounds.size.height))


def position() -> Point:
    spot = Q.CGEventGetLocation(Q.CGEventCreate(None))
    return Point(int(spot.x), int(spot.y))


def _check() -> None:
    if FAILSAFE:
        x, y = position()
        width, height = size()
        if x in (0, width - 1) and y in (0, height - 1):
            raise FailSafeException("The pointer is in a corner of the screen.")


_BUTTONS = {
    "left": (Q.kCGMouseButtonLeft, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp, Q.kCGEventLeftMouseDragged),
    "right": (Q.kCGMouseButtonRight, Q.kCGEventRightMouseDown, Q.kCGEventRightMouseUp, Q.kCGEventRightMouseDragged),
    "middle": (Q.kCGMouseButtonCenter, Q.kCGEventOtherMouseDown, Q.kCGEventOtherMouseUp, Q.kCGEventOtherMouseDragged),
}


def _mouse(kind: int, x: float, y: float, button: int, count: int = 0) -> None:
    event = Q.CGEventCreateMouseEvent(_source, kind, (x, y), button)
    if count:
        Q.CGEventSetIntegerValueField(event, Q.kCGMouseEventClickState, count)
    Q.CGEventPost(Q.kCGHIDEventTap, event)


def warp(x: float, y: float) -> None:
    """Moves the pointer whatever happens: used to put it back, when the safety corner would refuse."""
    button = _BUTTONS[_held or "left"]
    _mouse(button[3] if _held else Q.kCGEventMouseMoved, x, y, button[0])


def moveTo(x: float, y: float, duration: float = 0.0) -> None:  # noqa: N802 - PyAutoGUI's name
    _check()
    start = position()
    steps = max(1, round(duration * 60))
    for i in range(1, steps + 1):
        warp(start.x + (x - start.x) * i / steps, start.y + (y - start.y) * i / steps)
        time.sleep(duration / steps if duration else 0.012)


def button_down(button: str = "left", count: int = 1) -> None:
    global _held
    x, y = position()
    _mouse(_BUTTONS[button][1], x, y, _BUTTONS[button][0], count)
    _held = button


def button_up(button: str = "left", count: int = 1) -> None:
    global _held
    x, y = position()
    _mouse(_BUTTONS[button][2], x, y, _BUTTONS[button][0], count)
    _held = None


def mouseDown(button: str = "left") -> None:  # noqa: N802
    _check()
    button_down(button)


def mouseUp(button: str = "left") -> None:  # noqa: N802
    button_up(button)


def click(x: float | None = None, y: float | None = None, button: str = "left", clicks: int = 1, interval: float = 0.0) -> None:
    _check()
    if x is not None and y is not None:
        warp(x, y)
        time.sleep(0.012)
    for i in range(1, clicks + 1):
        button_down(button, i)
        time.sleep(0.02)
        button_up(button, i)
        if i < clicks:
            time.sleep(interval)
    time.sleep(PAUSE)


def scroll(amount: float) -> None:
    """Same measure as the Windows wheel (120 for each notch, positive goes up); a notch is about 90 points."""
    _check()
    left = round(amount * 0.75)
    while left:
        part = max(-300, min(300, left))
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateScrollWheelEvent(_source, Q.kCGScrollEventUnitPixel, 1, part))
        left -= part
        time.sleep(0.01)


def _key(code: int, down: bool, flags: int) -> None:
    event = Q.CGEventCreateKeyboardEvent(_source, code, down)
    own = Q.CGEventGetFlags(event) & (Q.kCGEventFlagMaskNumericPad | Q.kCGEventFlagMaskSecondaryFn)  # arrows carry them
    Q.CGEventSetFlags(event, own | flags)
    Q.CGEventPost(Q.kCGHIDEventTap, event)


def key_code(key: str) -> int:
    code = _NAMED.get(key, _CHARACTERS.get(key))
    if code is None:
        raise ValueError(f"Unsupported key '{key}'.")
    return code


def hotkey(*keys: str) -> None:
    _check()
    keys = tuple("cmd" if k == "win" else k for k in keys)
    held = [k for k in keys if k in MODIFIERS]
    plain = [k for k in keys if k not in MODIFIERS]
    if "cmd" in held:  # what people call "delete" on a Mac is the key above Return
        plain = ["backspace" if k == "delete" else k for k in plain]
    codes = [key_code(k) for k in plain]
    flags = 0
    for name in held:
        flags |= MODIFIERS[name][1]
        _key(MODIFIERS[name][0], True, flags)
        time.sleep(0.008)
    try:
        for code in codes:
            _key(code, True, flags)
            time.sleep(0.015)
            _key(code, False, flags)
    finally:
        for name in reversed(held):
            flags &= ~MODIFIERS[name][1]
            _key(MODIFIERS[name][0], False, flags)
    time.sleep(PAUSE)


def press(key: str) -> None:
    hotkey(key)


def type_unicode(text: str) -> None:
    """Types any character without touching the clipboard."""
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n")):
        if number:
            hotkey("enter")
        part = ""
        for char in [*line, ""]:
            if part and (not char or len((part + char).encode("utf-16-le")) > 32):
                for down in (True, False):
                    event = Q.CGEventCreateKeyboardEvent(_source, 0, down)
                    Q.CGEventSetFlags(event, 0)
                    Q.CGEventKeyboardSetUnicodeString(event, len(part.encode("utf-16-le")) // 2, part)
                    Q.CGEventPost(Q.kCGHIDEventTap, event)
                time.sleep(0.012)
                part = ""
            part += char


class EventTap(threading.Thread):
    """Listens to the keyboard or the mouse everywhere, without changing anything. Needs the Accessibility permission."""

    def __init__(self, kinds: tuple[int, ...], callback: Callable[[int, Any], None], name: str) -> None:
        super().__init__(daemon=True, name=name)
        self._kinds, self._callback = kinds, callback
        self._loop: Any = None
        self._ready = threading.Event()
        self._working = False

    def run(self) -> None:
        def seen(_proxy: Any, kind: int, event: Any, _info: Any) -> Any:
            if kind in (Q.kCGEventTapDisabledByTimeout, Q.kCGEventTapDisabledByUserInput):
                Q.CGEventTapEnable(tap, True)
            else:
                try:
                    self._callback(kind, event)
                except Exception:
                    pass
            return event

        mask = 0
        for kind in self._kinds:
            mask |= 1 << kind
        tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGHeadInsertEventTap, Q.kCGEventTapOptionListenOnly, mask, seen, None)
        if tap:
            self._loop = Q.CFRunLoopGetCurrent()
            Q.CFRunLoopAddSource(self._loop, Q.CFMachPortCreateRunLoopSource(None, tap, 0), Q.kCFRunLoopCommonModes)
            Q.CGEventTapEnable(tap, True)
            self._working = True
        self._ready.set()
        if tap:
            Q.CFRunLoopRun()
            Q.CGEventTapEnable(tap, False)

    def begin(self) -> bool:
        self.start()
        self._ready.wait(2.0)
        return self._working

    def stop(self) -> None:
        if self._loop is not None and self.is_alive():
            Q.CFRunLoopStop(self._loop)
            self.join(timeout=1.5)
