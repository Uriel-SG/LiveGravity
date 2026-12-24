"""Watches mouse and keyboard during a demonstration, with the same messages as the Windows hooks of `recorder`."""

from __future__ import annotations

import queue
import time
from typing import Any

import Quartz as Q

from backend.tools.mac import pointer

_NAMES = {code: name for name, code in pointer._CHARACTERS.items()}
_NAMES.update({code: name for name, code in pointer._NAMED.items() if name not in {"return", "help"}})
_CLICKS = {
    Q.kCGEventLeftMouseDown: ("down", "left"), Q.kCGEventLeftMouseUp: ("up", "left"),
    Q.kCGEventRightMouseDown: ("down", "right"), Q.kCGEventRightMouseUp: ("up", "right"),
}  # fmt: skip


class InputHooks:
    def __init__(self, sink: queue.Queue[tuple[str, float, Any]]) -> None:
        self._sink = sink
        kinds = (*_CLICKS, Q.kCGEventScrollWheel, Q.kCGEventKeyDown)
        self._tap = pointer.EventTap(kinds, self._seen, "skill-hooks")

    def start(self) -> bool:
        return self._tap.begin()

    def stop(self) -> None:
        self._tap.stop()

    def _seen(self, kind: int, event: Any) -> None:
        from backend.tools.recorder import _ALWAYS_RECORDED

        if kind == Q.kCGEventKeyDown:
            key = _NAMES.get(Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode), "")
            flags = Q.CGEventGetFlags(event)
            held = [name for name, (_code, flag) in pointer.MODIFIERS.items() if name != "fn" and flags & flag]
            # Option writes characters such as '@': alone it is typing, and what is typed is never stored
            if key and ({"cmd", "ctrl"} & set(held) or key in _ALWAYS_RECORDED):
                self._sink.put(("keys", time.time(), [*held, key]))
            else:
                self._sink.put(("typing", time.time(), None))
            return
        spot = Q.CGEventGetLocation(event)
        x, y = int(spot.x), int(spot.y)
        if kind == Q.kCGEventScrollWheel:
            lines = Q.CGEventGetIntegerValueField(event, Q.kCGScrollWheelEventPointDeltaAxis1)
            if lines:
                self._sink.put(("wheel", time.time(), (x, y, 120 if lines > 0 else -120)))
        else:
            action, button = _CLICKS[kind]
            self._sink.put((action, time.time(), (x, y, button)))
