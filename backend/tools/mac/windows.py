"""Windows, programs and session of macOS, with the functions of `win32`. A window is known by the number macOS gives it."""

from __future__ import annotations

import ctypes
import subprocess
import time
from collections.abc import Callable
from typing import Any

import Quartz as Q
from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication, NSWorkspace

from backend.tools.mac import ax, clipboard, pointer

Rect = tuple[int, int, int, int]
DOCK, DESKTOP = 0x7FFF0001, 0x7FFF0002  # they are not windows, but the tools treat them as such
BROWSER_PROCESSES: set[str] = {
    "google chrome", "google chrome beta", "google chrome for testing", "microsoft edge", "safari", "firefox", "brave browser",
    "opera", "vivaldi", "chromium", "arc",
}  # fmt: skip

__all__ = [
    "BROWSER_PROCESSES", "PanicHotkey", "app_windows", "child_windows", "client_rect", "clipboard_is_text_or_empty", "close_window",
    "desktop_listview_hwnd", "edit_controls", "force_foreground", "foreground_hwnd", "is_session_locked", "lock_workstation",
    "press_navigation", "process_name", "related_popups", "root_hwnd_at", "taskbar_hwnd", "taskbar_rect", "top_level_windows",
    "type_unicode", "visible_rect", "window_class", "window_gone", "window_pid", "window_rect", "window_title", "windows_of_descendants",
]  # fmt: skip


def listing(everything: bool = False) -> list[Any]:
    """From the front to the back."""
    option = Q.kCGWindowListOptionAll if everything else Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    return list(Q.CGWindowListCopyWindowInfo(option, 0) or [])


def info_of(hwnd: int) -> Any:
    if not hwnd or hwnd in (DOCK, DESKTOP):
        return None
    found = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionIncludingWindow, hwnd)
    if found:
        return found[0]
    return next((w for w in listing(everything=True) if w["kCGWindowNumber"] == hwnd), None)  # in the Dock or hidden


def rect_of(info: Any) -> Rect:
    b = info["kCGWindowBounds"]
    return round(b["X"]), round(b["Y"]), round(b["X"] + b["Width"]), round(b["Y"] + b["Height"])


def program(pid: int) -> str:
    """Name of the program's own file, which is the same in every language ('google chrome', 'telegram')."""
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if pid else None
    if app is None:
        return ""
    path = app.bundleURL() or app.executableURL()
    return str(path.lastPathComponent()).removesuffix(".app").lower() if path else str(app.localizedName() or "").lower()


def _is_ordinary(info: Any) -> bool:
    return info["kCGWindowLayer"] == 0 and info.get("kCGWindowAlpha", 1) > 0


def foreground_hwnd() -> int:
    pid = ax.front_pid()
    if pid:
        window = ax.focused_window(pid)
        number = ax.window_id(window) if window is not None else 0
        if number:
            return number
    for info in listing():
        if _is_ordinary(info) and (not pid or info["kCGWindowOwnerPID"] == pid):
            return int(info["kCGWindowNumber"])
    return 0


def window_title(hwnd: int) -> str:
    if hwnd in (DOCK, DESKTOP):
        return "Dock" if hwnd == DOCK else "Desktop"
    info = info_of(hwnd)
    if info is None:
        return ""
    title = str(info.get("kCGWindowName") or "")
    if not title:  # without the permission to see the screen macOS leaves it out
        window = ax.window_element(int(info["kCGWindowOwnerPID"]), hwnd)
        title = str(ax.get(window, "AXTitle") or "") if window is not None else ""
    return title or str(info.get("kCGWindowOwnerName") or "")


def window_class(hwnd: int) -> str:
    return "Progman" if hwnd in (0, DESKTOP) else ""


def window_rect(hwnd: int) -> Rect | None:
    if hwnd == DOCK:
        return taskbar_rect()
    if hwnd == DESKTOP:
        width, height = pointer.size()
        return 0, 0, width, height
    info = info_of(hwnd)
    return rect_of(info) if info is not None else None


visible_rect = client_rect = window_rect


def window_pid(hwnd: int) -> int:
    info = info_of(hwnd)
    return int(info["kCGWindowOwnerPID"]) if info is not None else 0


def process_name(hwnd: int) -> str:
    return program(window_pid(hwnd))


def is_session_locked() -> bool:
    session = Q.CGSessionCopyCurrentDictionary()
    if session is None:  # nobody is using the screen
        return True
    return bool(session.get("CGSSessionScreenIsLocked")) or program(ax.front_pid()) == "loginwindow"


def lock_workstation() -> bool:
    login = ctypes.CDLL("/System/Library/PrivateFrameworks/login.framework/Versions/Current/login")
    login.SACLockScreenImmediate()
    until = time.monotonic() + 4
    while time.monotonic() < until:
        if is_session_locked():
            return True
        time.sleep(0.1)
    return is_session_locked()


def top_level_windows() -> list[int]:
    return [int(w["kCGWindowNumber"]) for w in listing() if _is_ordinary(w)]


_put_away: tuple[float, list[dict[str, Any]]] = (0.0, [])


def _minimized(shown: set[int]) -> list[dict[str, Any]]:
    """Windows in the Dock or of a hidden program. Asking every program takes a while: once in two seconds is enough."""
    global _put_away
    if time.monotonic() - _put_away[0] > 2:
        found: list[dict[str, Any]] = []
        real: dict[int, dict[int, Any]] = {}
        for info in listing(everything=True):
            number, pid = int(info["kCGWindowNumber"]), int(info["kCGWindowOwnerPID"])
            if number in shown or not _is_ordinary(info) or info.get("kCGWindowIsOnscreen"):
                continue
            if pid not in real:
                app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
                ordinary = app is not None and app.activationPolicy() == 0
                real[pid] = {ax.window_id(w): w for w in ax.children(ax.application(pid), "AXWindows")} if ordinary else {}
            window = real[pid].get(number)
            if window is not None:
                owner = str(info.get("kCGWindowOwnerName") or "")
                title = str(ax.get(window, "AXTitle") or owner)[:140]
                found.append({"hwnd": number, "title": title, "app": owner, "is_active": False, "minimized": True, "rect": list(rect_of(info))})
        _put_away = (time.monotonic(), found)
    return [w for w in _put_away[1] if w["hwnd"] not in shown]


def app_windows() -> list[dict[str, Any]]:
    front = foreground_hwnd()
    out: list[dict[str, Any]] = []
    shown = listing()
    named = {w["kCGWindowOwnerPID"] for w in shown if _is_ordinary(w) and w.get("kCGWindowName")}
    for info in shown:
        rect = rect_of(info)
        if not info.get("kCGWindowName") and info["kCGWindowOwnerPID"] in named:
            continue  # a sheet or a shadow of a window already in the list
        if not _is_ordinary(info) or rect[2] - rect[0] <= 40 or rect[3] - rect[1] <= 40:
            continue
        number, owner = int(info["kCGWindowNumber"]), str(info.get("kCGWindowOwnerName") or "")
        title = str(info.get("kCGWindowName") or owner)[:140]
        out.append({"hwnd": number, "title": title, "app": owner, "is_active": number == front, "minimized": False, "rect": list(rect)})
    return out + _minimized({w["hwnd"] for w in out})


def prepare() -> None:
    """At the start of a conversation: the programs already open that need a while to describe their content are told now."""
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        if app.activationPolicy() == 0:
            pid = int(app.processIdentifier())
            ax.ask_for_content(pid, program(pid) in BROWSER_PROCESSES)


def child_windows(_hwnd: int, _class_prefix: str) -> list[int]:
    return []


def windows_of_descendants(root_pid: int) -> list[dict[str, Any]]:
    table = subprocess.run(["/bin/ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=5, check=False).stdout
    below: dict[int, list[int]] = {}
    for line in table.splitlines():
        pid, parent = (int(n) for n in line.split())
        below.setdefault(parent, []).append(pid)
    family, queue = {root_pid}, [root_pid]
    while queue:
        for pid in below.get(queue.pop(), []):
            if pid not in family:
                family.add(pid)
                queue.append(pid)
    return [{**w, "pid": pid} for w in app_windows() if not w["minimized"] and (pid := window_pid(w["hwnd"])) in family]


def related_popups(hwnd: int) -> list[int]:
    """Open menus, panels and sheets of the same program that stand above this window."""
    pid = window_pid(hwnd)
    popups: list[int] = []
    for info in listing():
        number, rect = int(info["kCGWindowNumber"]), rect_of(info)
        if number == hwnd:
            break
        if not pid or info["kCGWindowOwnerPID"] != pid or rect[2] - rect[0] < 8 or rect[3] - rect[1] < 8:
            continue
        if info["kCGWindowLayer"] > 0 or not info.get("kCGWindowName"):
            popups.append(number)
    return popups[:4]


def root_hwnd_at(px: int, py: int) -> int:
    """The window that would receive a click there. The menu bar belongs to the program in front, whoever draws it."""
    menu_bar = Q.CGWindowLevelForKey(Q.kCGMainMenuWindowLevelKey)
    for info in listing():
        left, top, right, bottom = rect_of(info)
        if not (left <= px < right and top <= py < bottom) or info.get("kCGWindowAlpha", 1) <= 0:
            continue
        owner = str(info.get("kCGWindowOwnerName") or "")
        if owner == "Window Server":
            if info["kCGWindowLayer"] == menu_bar:
                return foreground_hwnd()
            continue
        if program(int(info["kCGWindowOwnerPID"])) == "dock":  # its window is as large as the screen, and almost entirely empty
            dock = taskbar_rect()
            if dock and dock[0] <= px < dock[2] and dock[1] <= py < dock[3]:
                return DOCK
            continue
        return int(info["kCGWindowNumber"])
    return DESKTOP


def desktop_listview_hwnd() -> int:
    return DESKTOP


def taskbar_hwnd() -> int:
    return DOCK


def dock_list() -> Any:
    for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.dock"):
        for part in ax.children(ax.application(app.processIdentifier())):
            if ax.get(part, "AXRole") == "AXList":
                return part
    return None


def taskbar_rect() -> Rect | None:
    dock = dock_list()
    rect = ax.frame(dock) if dock is not None else None
    width, height = pointer.size()
    if rect is None or rect[1] >= height - 4 or rect[0] >= width - 4 or rect[2] <= 4:  # hidden until the pointer reaches it
        return None
    return rect


def force_foreground(hwnd: int, timeout: float = 0.8) -> bool:
    pid = window_pid(hwnd)
    if not pid:
        return False
    if foreground_hwnd() == hwnd:
        return True
    window = ax.window_element(pid, hwnd)
    app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    if app is not None and app.isHidden():
        app.unhide()
    if window is not None:
        if ax.get(window, "AXMinimized"):
            ax.put(window, "AXMinimized", False)
        ax.act(window, "AXRaise")
        ax.put(window, "AXMain", True)
    # macOS may ignore a program that brings another one to the front; asked through Accessibility, it obeys
    if not ax.put(ax.application(pid), "AXFrontmost", True) and app is not None:
        app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if foreground_hwnd() == hwnd:
            return True
        time.sleep(0.02)
    return window is None and ax.front_pid() == pid


def close_window(hwnd: int) -> None:
    window = ax.window_element(window_pid(hwnd), hwnd)
    button = ax.get(window, "AXCloseButton") if window is not None else None
    if button is not None:
        ax.act(button)
    elif force_foreground(hwnd):
        pointer.hotkey("cmd", "w")


def window_gone(hwnd: int) -> bool:
    if hwnd in (DOCK, DESKTOP):
        return False
    info = info_of(hwnd)
    return info is None or not info.get("kCGWindowIsOnscreen")


def clipboard_is_text_or_empty() -> bool:
    return clipboard.is_text_or_empty()


def edit_controls(_hwnd: int) -> list[int]:
    return []


def press_navigation(key: str, modifiers: list[str]) -> None:
    pointer.hotkey(*modifiers, key)


def type_unicode(text: str) -> None:
    pointer.type_unicode(text)


class PanicHotkey:
    """Shift+Esc everywhere, as on Windows."""

    def __init__(self, callback: Callable[[], None]) -> None:
        self._callback = callback
        self._tap: pointer.EventTap | None = None

    def _seen(self, _kind: int, event: Any) -> None:
        shift = Q.CGEventGetFlags(event) & Q.kCGEventFlagMaskShift
        again = Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventAutorepeat)
        if shift and not again and Q.CGEventGetIntegerValueField(event, Q.kCGKeyboardEventKeycode) == 53:
            self._callback()

    def start(self) -> None:
        if self._tap is None or not self._tap.is_alive():
            self._tap = pointer.EventTap((Q.kCGEventKeyDown,), self._seen, "panic-hotkey")
            self._tap.begin()

    def stop(self) -> None:
        if self._tap:
            self._tap.stop()
        self._tap = None
