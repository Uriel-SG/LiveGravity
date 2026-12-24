"""Learning mode: watches a live demonstration and turns it into a reusable SKILL.md.

Privacy: plain keystrokes are never logged. Typed text is learned from the *final value* of the field,
password fields are skipped, and nothing done inside the LiveGravity console is recorded.

Remote desktops and custom-drawn programs expose neither names nor values. There each action keeps a copy of the
window, read with the local OCR in a second thread so that the demonstration is never slowed down.
"""

from __future__ import annotations

import ctypes
import queue
import re
import threading
import time
from typing import Any

import cv2
import numpy as np
from google.genai import types
from PIL import Image

from backend.tools import desktop, grounding, pixels, uia, win32

MAX_RECORDED_EVENTS = 200
MAX_KEYFRAMES = 24
MAX_SYNTHESIS_IMAGES = 10
READ_LIMIT_SECONDS = 45  # to read what is still queued when the demonstration ends

_SPECIAL_KEYS: dict[int, str] = {
    0x08: "backspace", 0x09: "tab", 0x0D: "enter", 0x1B: "esc", 0x20: "space", 0x21: "pageup",
    0x22: "pagedown", 0x23: "end", 0x24: "home", 0x25: "left", 0x26: "up", 0x27: "right",
    0x28: "down", 0x2D: "insert", 0x2E: "delete", **{0x70 + i: f"f{i + 1}" for i in range(12)},
}  # fmt: skip
_ALWAYS_RECORDED = {"tab", "enter", "esc", "delete", "pageup", "pagedown", *(f"f{i}" for i in range(1, 13))}
_MODIFIERS = ((0x11, "ctrl"), (0x12, "alt"), (0x10, "shift"), (0x5B, "win"), (0x5C, "win"))


class _InputHooks:
    """Low-level mouse/keyboard hooks. Callbacks only enqueue, so they never slow the user down.

    Unlike polling, hooks cannot miss a quick click.
    """

    def __init__(self, sink: queue.Queue[tuple[str, float, Any]]) -> None:
        self._sink = sink
        self._thread: threading.Thread | None = None
        self._thread_id = 0

    def start(self) -> bool:
        ready = threading.Event()
        self._ok = False
        self._thread = threading.Thread(target=self._loop, args=(ready,), daemon=True, name="skill-hooks")
        self._thread.start()
        ready.wait(2.0)
        return self._ok

    def stop(self) -> None:
        if self._thread and self._thread.is_alive() and self._thread_id:
            win32._user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
            self._thread.join(timeout=1.5)

    def _loop(self, ready: threading.Event) -> None:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        lresult = ctypes.c_ssize_t
        proc_type = ctypes.WINFUNCTYPE(lresult, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, wintypes.HINSTANCE, wintypes.DWORD]
        user32.CallNextHookEx.restype = lresult
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.GetAsyncKeyState.restype = ctypes.c_short

        class MouseInfo(ctypes.Structure):
            _fields_ = [("pt", wintypes.POINT), ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]  # fmt: skip

        class KeyInfo(ctypes.Structure):
            _fields_ = [("vk", wintypes.DWORD), ("scan", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]  # fmt: skip

        buttons = {0x0201: ("down", "left"), 0x0202: ("up", "left"), 0x0204: ("down", "right"), 0x0205: ("up", "right")}

        def on_mouse(code: int, wparam: int, lparam: int) -> int:
            if code >= 0 and (wparam in buttons or wparam == 0x020A):
                info = ctypes.cast(lparam, ctypes.POINTER(MouseInfo)).contents
                if wparam == 0x020A:
                    delta = ctypes.c_short(info.data >> 16).value
                    self._sink.put(("wheel", time.time(), (info.pt.x, info.pt.y, delta)))
                else:
                    kind, button = buttons[wparam]
                    self._sink.put((kind, time.time(), (info.pt.x, info.pt.y, button)))
            return user32.CallNextHookEx(None, code, wparam, lparam)

        def on_key(code: int, wparam: int, lparam: int) -> int:
            if code >= 0 and wparam in (0x0100, 0x0104):  # WM_KEYDOWN, WM_SYSKEYDOWN
                vk = ctypes.cast(lparam, ctypes.POINTER(KeyInfo)).contents.vk
                held = [name for key, name in _MODIFIERS if user32.GetAsyncKeyState(key) & 0x8000]
                alt_gr = bool(user32.GetAsyncKeyState(0xA5) & 0x8000)  # AltGr types characters like '@'
                keys = _shortcut(vk, [] if alt_gr else held)
                if keys:
                    self._sink.put(("keys", time.time(), keys))
                else:
                    self._sink.put(("typing", time.time(), None))  # the key itself is never stored
            return user32.CallNextHookEx(None, code, wparam, lparam)

        mouse_proc, key_proc = proc_type(on_mouse), proc_type(on_key)
        self._thread_id = int(win32._kernel32.GetCurrentThreadId())
        hooks = [user32.SetWindowsHookExW(14, mouse_proc, None, 0), user32.SetWindowsHookExW(13, key_proc, None, 0)]
        self._ok = bool(hooks[0])
        ready.set()
        msg = wintypes.MSG()
        try:
            while self._ok and win32._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            for hook in hooks:
                if hook:
                    user32.UnhookWindowsHookEx(hook)


def _shortcut(vk: int, held: list[str]) -> list[str] | None:
    """Shortcut worth learning, or None for ordinary typing (which must never be logged)."""
    key = _SPECIAL_KEYS.get(vk) or (chr(vk).lower() if 0x30 <= vk <= 0x5A else "")
    if not key:
        return None
    modifiers = list(dict.fromkeys(held))
    if any(m in modifiers for m in ("ctrl", "alt", "win")) or key in _ALWAYS_RECORDED:
        return [*modifiers, key]
    return None


class _PictureReader:
    """Gives names and typed values to what happens in a window made only of pixels."""

    def __init__(self) -> None:
        self._jobs: queue.Queue[tuple[str, dict[str, Any], Any, int, tuple[int, int]] | None] = queue.Queue()
        self._fields: dict[int, list[dict[str, Any]]] = {}  # window -> fields as last read
        self._thread = threading.Thread(target=self._loop, daemon=True, name="skill-reader")
        self._thread.start()

    def add(self, kind: str, event: dict[str, Any], hwnd: int, point: tuple[int, int] = (0, 0)) -> None:
        """"click": what was pressed. "typed": which fields changed since the previous look. "look": just the state."""
        image = pixels.snapshot(hwnd, desktop._screen_rect())
        if image is not None:
            self._jobs.put((kind, event, image, hwnd, point))

    def finish(self, seconds: float = READ_LIMIT_SECONDS) -> None:
        self._jobs.put(None)
        self._thread.join(timeout=seconds)

    def _loop(self) -> None:
        while (job := self._jobs.get()) is not None:
            kind, event, image, hwnd, point = job
            try:
                found = pixels.read_snapshot(image, hwnd)
            except Exception:
                continue
            fields = [e for e in found if e["type"] == "Edit"]
            before, self._fields[hwnd] = self._fields.get(hwnd), fields
            if kind == "typed" and before is not None:
                event["changes"] = _changed_fields(before, fields)
            elif kind == "click":
                element = _element_under(found, point)
                if element:
                    event.update(element_name=element["name"], element_type=element["type"])
                    if element.get("row"):
                        event["row"] = element["row"][:160]


def _element_under(elements: list[dict[str, Any]], point: tuple[int, int]) -> dict[str, Any] | None:
    """Smallest control containing the point, with a little tolerance around plain texts."""
    x, y = point
    hits = []
    for el in elements:
        left, top, right, bottom = el["rect"]
        slack = 6 if el["type"] == "Text" else 1
        if left - slack <= x <= right + slack and top - slack <= y <= bottom + slack:
            hits.append(((right - left) * (bottom - top), el))
    return min(hits, key=lambda h: h[0])[1] if hits else None


def _changed_fields(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(label, new value) of the fields whose content is new. Masked values (passwords) are left out."""
    out = []
    for field in after:
        value = str(field.get("value") or "").strip()
        if not re.search(r"\w", value) or re.search(r"[•●*]{2,}", value) or re.fullmatch(r"([oO0])\1{2,}", value):
            continue
        twin = next((b for b in before if all(abs(p - q) <= 6 for p, q in zip(b["rect"], field["rect"], strict=True))), None)
        if pixels.fold(str((twin or {}).get("value") or "")) != pixels.fold(value):
            out.append((field["name"], value))
    return out


def settle_picture_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turns the "typed" looks into field values, only the final one of each run, and numbers the events again."""
    out: list[dict[str, Any]] = []
    for event in events:
        if event["action"] != "typed":
            out.append(event)
            continue
        for field, value in event.get("changes") or []:
            last = out[-1] if out else None
            if last and last["action"] == "type_text" and last["field"] == field and last["window"] == event["window"]:
                last["text"] = value  # a pause in the middle of the same text
            else:
                out.append({"t": event["t"], "action": "type_text", "field": field, "text": value, "window": event["window"]})
    return [{**event, "n": i} for i, event in enumerate(out, start=1)]


class SkillRecorder:
    """Collects clicks, drags, scrolls, shortcuts, field values and window switches of a demonstration."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._queue: queue.Queue[tuple[str, float, Any]] = queue.Queue()
        self._hooks: _InputHooks | None = None
        self._reset("")

    def _reset(self, goal: str) -> None:
        self._started_at = 0.0
        self._stopped_at = 0.0
        self._goal = goal
        self._events: list[dict[str, Any]] = []
        self._keyframes: list[tuple[int, bytes]] = []
        self._last_window = ""
        self._field: dict[str, Any] | None = None
        self._known_values: dict[tuple[Any, ...], str] = {}  # last value seen in each field
        self._press: tuple[int, int, dict[str, Any]] | None = None
        self._reader: _PictureReader | None = None
        self._typed_in = 0  # picture window with typing not looked at yet

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "recording": self._running,
                "goal": self._goal,
                "event_count": len(self._events),
                "keyframe_count": len(self._keyframes),
                "full": len(self._events) >= MAX_RECORDED_EVENTS,
                "elapsed_sec": round(time.time() - self._started_at, 1) if self._running else 0.0,
            }

    def start(self, goal: str = "") -> dict[str, Any]:
        with self._lock:
            if self._running:
                return {"status": "already_recording", **self.status()}
            if not win32.IS_WINDOWS and not win32.IS_MAC:
                return {"status": "unsupported", **self.status()}
            self._reset((goal or "").strip())
            self._queue = queue.Queue()
            self._started_at = time.time()
            self._hooks = _InputHooks(self._queue)
            if not self._hooks.start():
                return {"status": "error", "error": "Could not install the input hooks.", **self.status()}
            self._running = True
            self._thread = threading.Thread(target=self._watch_loop, daemon=True, name="skill-recorder")
            self._thread.start()
            return {"status": "recording", **self.status()}

    def stop(self) -> dict[str, Any]:
        with self._lock:
            was_running, self._running = self._running, False
            thread, hooks = self._thread, self._hooks
            self._thread = self._hooks = None
            if was_running:
                self._stopped_at = time.time()
        if hooks:
            hooks.stop()
        if thread and thread.is_alive():
            thread.join(timeout=3.0)
        if self._reader:
            self._reader.finish()
            self._reader = None
        with self._lock:
            events = settle_picture_events(self._events)
            # Looks became values, so the numbers changed: each screenshot must still point at its click.
            clicked = [[e["n"] for e in group if e["action"].startswith(("click_", "drag"))] for group in (self._events, events)]
            number = dict(zip(*clicked, strict=True))
            return {
                "status": "stopped" if was_running else "not_recording",
                "goal": self._goal,
                "events": events,
                "keyframes": [(number.get(n, n), jpeg) for n, jpeg in self._keyframes],
                "duration_sec": round(max(0.0, self._stopped_at - self._started_at), 1),
            }

    # ------------------------------------------------------------------ worker

    def _add(self, when: float, action: str, **data: Any) -> dict[str, Any] | None:
        with self._lock:
            if len(self._events) >= MAX_RECORDED_EVENTS:
                return None
            event = {"n": len(self._events) + 1, "t": round(when - self._started_at, 1), "action": action, **data}
            self._events.append(event)
            return event

    def _watch_loop(self) -> None:
        while True:
            with self._lock:
                running = self._running
            try:
                kind, when, data = self._queue.get(timeout=0.15)
            except queue.Empty:
                if not running:
                    break
                try:
                    self._look_at_typing()
                    self._track_focus()
                except Exception:
                    pass
                continue
            try:
                self._handle(kind, when, data)
            except Exception:
                continue
        self._flush_field()

    def _handle(self, kind: str, when: float, data: Any) -> None:
        if kind == "typing":
            hwnd = win32.foreground_hwnd()
            if desktop.is_picture_window(hwnd) and not win32.is_console_window(hwnd):
                self._typed_in = hwnd
            elif self._queue.empty():
                time.sleep(0.01)  # let the application receive the key before reading the field
                self._track_focus()
            return
        if kind == "keys":
            if win32.is_console_window(win32.foreground_hwnd()):
                return
            self._look_at_typing(when)
            editing = data[0] == desktop.MAIN_KEY and data[-1] in {"a", "c", "v", "x", "z"}  # still working on the same field
            if not editing and (len(data) > 1 or data[-1] in {"enter", "tab", "esc"}):
                self._flush_field()
            self._add(when, "hotkey", keys=data, window=desktop.get_active_window_title()[:120])
            return

        x, y, detail = data
        if kind == "up":
            if self._press and self._press[2]["action"].startswith("click_"):
                px, py, event = self._press
                if abs(x - px) > 10 or abs(y - py) > 10:
                    nx, ny = desktop.screen_to_norm(x, y)
                    event.update(action="drag", to_x_norm=nx, to_y_norm=ny)
            self._press = None
            return

        root = win32.root_hwnd_at(x, y)
        if win32.is_console_window(root):
            self._press = None
            return
        nx, ny = desktop.screen_to_norm(x, y)

        if kind == "wheel":
            last = self._events[-1] if self._events else None
            if last and last["action"] == "scroll" and last["amount"] * detail > 0:
                last["amount"] += detail
            else:
                self._add(when, "scroll", amount=detail, x_norm=nx, y_norm=ny, window=win32.window_title(root)[:120])
            return

        # Inspect first: a menu item may be gone a few milliseconds after the click.
        self._look_at_typing(when)
        picture = desktop.is_picture_window(root)
        element = {} if picture else uia.element_at(x, y) or {}
        last = self._events[-1] if self._events else None
        if (
            last
            and last["action"] == f"click_{detail}"
            and abs(last["x_norm"] - nx) <= 4
            and abs(last["y_norm"] - ny) <= 4
            and when - self._started_at - last["t"] <= 0.6
        ):
            last["clicks"] = last.get("clicks", 1) + 1
            return
        self._flush_field()
        self._note_window(when, win32.window_title(root))
        event = self._add(
            when,
            f"click_{detail}",
            window=win32.window_title(root)[:120],
            element_name=element.get("name", ""),
            element_type=element.get("type", ""),
            x_norm=nx,
            y_norm=ny,
        )
        if event is None:
            return
        if element.get("automation_id"):
            event["automation_id"] = element["automation_id"]
        if picture:
            self._read_later("click", event, root, (x, y))
        self._press = (x, y, event)
        if self._is_text_field(element):
            self._observe_field(root, win32.window_title(root), element)  # value before typing starts
        self._capture_keyframe(event["n"], x, y)

    def _read_later(self, kind: str, event: dict[str, Any], hwnd: int, point: tuple[int, int] = (0, 0)) -> None:
        if self._reader is None:
            self._reader = _PictureReader()
        self._reader.add(kind, event, hwnd, point)

    def _look_at_typing(self, when: float | None = None) -> None:
        """Called when the typing pauses and just before the key or click that ends it."""
        hwnd, self._typed_in = self._typed_in, 0
        if hwnd:
            event = self._add(when or time.time(), "typed", window=win32.window_title(hwnd)[:120])
            if event is not None:
                self._read_later("typed", event, hwnd)

    def _note_window(self, when: float, title: str) -> None:
        if title and title != self._last_window:
            self._last_window = title
            self._add(when, "window_focus", window=title[:120])

    def _track_focus(self) -> None:
        hwnd = win32.foreground_hwnd()
        if win32.is_console_window(hwnd):
            self._flush_field()
            return
        title = win32.window_title(hwnd)
        if title and title != self._last_window and desktop.is_picture_window(hwnd):
            self._read_later("look", {}, hwnd)  # what the fields contained before any typing
        self._note_window(time.time(), title)
        focused = uia.focused_element()
        if focused is None or not self._is_text_field(focused):
            self._flush_field()
            return
        self._observe_field(hwnd, title, focused)

    @staticmethod
    def _is_text_field(element: dict[str, Any]) -> bool:
        return element.get("type") in {"Edit", "ComboBox", "Document"} and not element.get("password")

    def _observe_field(self, hwnd: int, title: str, focused: dict[str, Any]) -> None:
        key = (hwnd, focused["name"], focused["automation_id"], focused["rect"][0], focused["rect"][1])
        value = focused.get("value", "")
        if self._field is None or self._field["key"] != key:
            self._flush_field()
            self._field = {"key": key, "name": focused["name"], "type": focused["type"], "window": title,
                           "initial": self._known_values.get(key, value), "value": value}  # fmt: skip
        elif value or self._field["type"] != "Document":
            self._field["value"] = value

    def _flush_field(self) -> None:
        field, self._field = self._field, None
        if field:
            self._known_values[field["key"]] = field["value"]
        if field and field["value"] and field["value"] != field["initial"]:
            self._add(
                time.time(), "type_text", field=field["name"] or field["type"], text=field["value"],
                window=field["window"][:120],
            )  # fmt: skip

    def _capture_keyframe(self, event_n: int, x: int, y: int) -> None:
        if len(self._keyframes) >= MAX_KEYFRAMES:
            return
        img = desktop.grab_screen()
        if img is None:
            return
        frame = np.array(img)
        cv2.circle(frame, (x, y), 22, (255, 255, 255), 6)
        cv2.circle(frame, (x, y), 22, (220, 38, 38), 3)
        jpeg = desktop.encode_jpeg(Image.fromarray(frame), max_w=1024, quality=72)
        with self._lock:
            self._keyframes.append((event_n, jpeg))


# ---------------------------------------------------------------------- synthesis


def describe_event(event: dict[str, Any]) -> str:
    where = f" in '{event['window']}'" if event.get("window") else ""
    action = event["action"]
    if action == "window_focus":
        return f"Switch to window '{event['window']}'"
    if action == "type_text":
        return f"Type \"{event['text']}\" into field '{event['field']}'{where}"
    if action == "hotkey":
        return f"Press {'+'.join(event['keys'])}{where}"
    if action == "scroll":
        return f"Scroll {'up' if event['amount'] > 0 else 'down'} ({max(1, round(abs(event['amount']) / 120))} wheel notches; a page is 7){where}"
    target = f"'{event['element_name']}' [{event.get('element_type', '')}]" if event.get("element_name") else "unnamed element"
    spot = f"(x={event.get('x_norm')}, y={event.get('y_norm')})"
    if event.get("row") and event["row"] != event.get("element_name"):
        target += f" in the row '{event['row']}'"
    if action == "drag":
        return f"Drag from {target} {spot} to (x={event['to_x_norm']}, y={event['to_y_norm']}){where}"
    verb = {1: "Click", 2: "Double-click"}.get(event.get("clicks", 1), "Triple-click")
    return f"{verb}{' (right button)' if action == 'click_right' else ''} {target} {spot}{where}"


def trace_to_markdown(name: str, goal: str, events: list[dict[str, Any]]) -> str:
    """Plain transcript used when Gemini is unavailable, so a demonstration is never lost."""
    steps = "\n".join(f"{i}. {describe_event(e)}" for i, e in enumerate(events, start=1))
    return f"# {name}\n\n> {goal or name}\n\n## Procedure (recorded steps)\n{steps}\n"


def split_title(markdown: str) -> tuple[str, str, str]:
    """Extracts '# Title' and '> summary' from the generated text. Returns (title, summary, body)."""
    text = markdown.strip()
    fenced = re.match(r"^```(?:markdown|md)?\s*\n(.*)\n```$", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    title = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    summary = re.search(r"^>\s*(.+)$", text, re.MULTILINE)
    return (
        title.group(1).strip() if title else "",
        summary.group(1).strip() if summary else "",
        text,
    )


def _spread(items: list[Any], count: int) -> list[Any]:
    if len(items) <= count:
        return items
    return [items[round(i * (len(items) - 1) / (count - 1))] for i in range(count)]


def synthesize_skill_from_recording(
    name: str,
    goal: str,
    events: list[dict[str, Any]],
    keyframes: list[tuple[int, bytes]],
    api_key: str,
    model: str = "gemini-flash-lite-latest",
    language: str = "en",
) -> str:
    if not api_key:
        raise ValueError("GEMINI_API_KEY is missing.")

    trace = "\n".join(f"{e['n']}. [{e['t']}s] {describe_event(e)}" for e in events)
    prompt = f"""You turn a recorded demonstration on Windows into a reusable procedure for LiveGravity, an assistant that operates the PC with tools.

Skill name: {name or '(choose a short one)'}
User goal: {goal or '(infer it from the trace)'}

Recorded trace (chronological, coordinates are 0..1000 of the screen):
{trace}

The screenshots that follow show the screen at some of those steps; a red circle marks the click.

Write the procedure in {'Italian' if language == 'it' else 'English'}, as Markdown, without front matter or code fences:
# <short title>
> <one line: when to use this skill>
## Inputs
Values that will differ next time (names, dates, quantities, files), each with the demonstrated value as example. Write "None" if there are none.
## Procedure
Numbered steps. One action per step, with the exact window, element name and text seen in the trace. Leave out accidental clicks and detours.
## Verification
What must be visible at the end, and what to do if a step fails.

Tools to name in the steps, best first:
- Web pages: dom_navigate(url), dom_fill(target, value), dom_click(target)
- Windows apps: desktop_open_app_or_url(target) to start one, desktop_focus_window(title) for an open one, desktop_click_element(name), desktop_type_text(text), desktop_press_hotkey(keys)
- Several fields in a row: desktop_run_sequence(steps)
- Files, folders, processes: shell_run(command)
- Remote desktop and old ERPs: the same Windows tools, because captions and fields are read from the image
- Only for elements without a name: desktop_locate_and_click(visual description)
Name the tool in every step. When a field is filled, write one step such as "Replace the content of field X with ..." and drop the keys used to select text or move between fields. LiveGravity is the assistant that will read this, not the application: never mention it. Refer to elements by name. Never rely on raw coordinates, because windows move. Do not invent steps that are not in the trace."""

    parts: list[Any] = [prompt]
    for event_n, jpeg in _spread(keyframes, MAX_SYNTHESIS_IMAGES):
        parts.append(f"Screen at step {event_n}:")
        parts.append(types.Part.from_bytes(data=jpeg, mime_type="image/jpeg"))

    text = grounding._generate(
        grounding._get_client(api_key, timeout_ms=60_000),
        model,
        parts,
        types.GenerateContentConfig(temperature=0.2),
        hedge_after=None,
    ).strip()
    if not text:
        raise RuntimeError("Gemini returned an empty skill.")
    return text


def recording_to_skill(
    name: str,
    goal: str,
    recording: dict[str, Any],
    api_key: str,
    model: str,
    language: str,
) -> dict[str, Any]:
    """Returns {name, description, body, warning}. Falls back to the plain transcript on any API problem."""
    events = recording["events"]
    warning = ""
    try:
        text = synthesize_skill_from_recording(
            name, goal, events, recording["keyframes"], api_key, model=model, language=language
        )
    except Exception as exc:
        warning = f"Gemini could not write the skill ({exc}). The raw recorded steps were saved instead."
        text = trace_to_markdown(name or goal or "Recorded Skill", goal, events)
    title, summary, body = split_title(text)
    return {
        "name": name or title or goal or "Recorded Skill",
        "description": summary or goal or name,
        "body": body,
        "warning": warning,
    }


if win32.IS_MAC:
    from backend.tools.mac.hooks import InputHooks as _InputHooks
