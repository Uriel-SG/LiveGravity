"""Thin Win32 layer: window lookup, reliable focusing, occlusion checks and the global panic hotkey.

Everything OS-specific that is not UI Automation lives here, so the other tools stay portable.
All functions degrade to harmless defaults on non-Windows platforms.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

IS_WINDOWS = sys.platform == "win32"

# Unique marker in the web console <title>: lets us recognise our own window and never automate it.
CONSOLE_TITLE = "LiveGravity Console"

BROWSER_PROCESSES: set[str] = {
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "chromium.exe",
}
_BROWSER_TITLE_RE = re.compile(
    r"(?:^|[-–—]\s*)(?:google chrome|chrome|chromium|microsoft edge|edge|mozilla firefox|firefox|brave|opera|vivaldi)\s*$",
    re.IGNORECASE,
)
SHELL_CLASSES: set[str] = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}

Rect = tuple[int, int, int, int]

if IS_WINDOWS:
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")
    _ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    for _name, _res, _args in (
        ("GetForegroundWindow", wintypes.HWND, []),
        ("OpenInputDesktop", wintypes.HANDLE, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]),
        ("CloseDesktop", wintypes.BOOL, [wintypes.HANDLE]),
        ("GetWindowTextLengthW", ctypes.c_int, [wintypes.HWND]),
        ("GetWindowTextW", ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
        ("GetClassNameW", ctypes.c_int, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]),
        ("GetWindowRect", wintypes.BOOL, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]),
        ("IsWindow", wintypes.BOOL, [wintypes.HWND]),
        ("IsWindowVisible", wintypes.BOOL, [wintypes.HWND]),
        ("IsIconic", wintypes.BOOL, [wintypes.HWND]),
        ("GetWindowThreadProcessId", wintypes.DWORD, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]),
        ("WindowFromPoint", wintypes.HWND, [wintypes.POINT]),
        ("GetAncestor", wintypes.HWND, [wintypes.HWND, wintypes.UINT]),
        ("GetWindowLongW", ctypes.c_long, [wintypes.HWND, ctypes.c_int]),
        ("EnumWindows", wintypes.BOOL, [_ENUMPROC, wintypes.LPARAM]),
        ("FindWindowW", wintypes.HWND, [wintypes.LPCWSTR, wintypes.LPCWSTR]),
        ("FindWindowExW", wintypes.HWND, [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]),
        ("SetForegroundWindow", wintypes.BOOL, [wintypes.HWND]),
        ("BringWindowToTop", wintypes.BOOL, [wintypes.HWND]),
        ("ShowWindow", wintypes.BOOL, [wintypes.HWND, ctypes.c_int]),
        ("AttachThreadInput", wintypes.BOOL, [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]),
        ("PostMessageW", wintypes.BOOL, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
        ("PostThreadMessageW", wintypes.BOOL, [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]),
        ("RegisterHotKey", wintypes.BOOL, [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]),
        ("UnregisterHotKey", wintypes.BOOL, [wintypes.HWND, ctypes.c_int]),
        ("GetMessageW", ctypes.c_int, [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]),
        (
            "PeekMessageW",
            wintypes.BOOL,
            [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT],
        ),
        ("IsClipboardFormatAvailable", wintypes.BOOL, [wintypes.UINT]),
        ("CountClipboardFormats", ctypes.c_int, []),
    ):
        _fn = getattr(_user32, _name)
        _fn.restype = _res
        _fn.argtypes = _args
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


# --------------------------------------------------------------------------- window queries


def foreground_hwnd() -> int:
    return int(_user32.GetForegroundWindow() or 0) if IS_WINDOWS else 0


def window_title(hwnd: int) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_class(hwnd: int) -> str:
    if not IS_WINDOWS or not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_rect(hwnd: int) -> Rect | None:
    if not IS_WINDOWS or not hwnd:
        return None
    rect = wintypes.RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def visible_rect(hwnd: int) -> Rect | None:
    """Window as the user sees it, without the invisible resize border."""
    if not IS_WINDOWS or not hwnd:
        return None
    rect = wintypes.RECT()
    if _dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:  # EXTENDED_FRAME_BOUNDS
        return window_rect(hwnd)
    return rect.left, rect.top, rect.right, rect.bottom


def client_rect(hwnd: int) -> Rect | None:
    """Window content in screen pixels, without title bar and borders."""
    if not IS_WINDOWS or not hwnd:
        return None
    rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
    if not _user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
        return None
    _user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(origin))
    return origin.x, origin.y, origin.x + rect.right, origin.y + rect.bottom


def window_pid(hwnd: int) -> int:
    if not IS_WINDOWS or not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def process_name(hwnd: int) -> str:
    """Lower-case executable name owning the window ('chrome.exe'), or '' when unavailable."""
    pid = window_pid(hwnd)
    if not pid:
        return ""
    handle = _kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if not _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return ""
        return os.path.basename(buf.value).lower()
    finally:
        _kernel32.CloseHandle(handle)


def is_browser_title(title: str) -> bool:
    """True only when the *application suffix* is a browser: 'Operazioni' or 'Knowledge base' must not match."""
    clean = (title or "").replace("​", "").strip()
    return bool(_BROWSER_TITLE_RE.search(clean))


def is_browser_hwnd(hwnd: int) -> bool:
    name = process_name(hwnd)
    return name in BROWSER_PROCESSES if name else is_browser_title(window_title(hwnd))


def _session_flag() -> int:
    """What Windows itself says of this session: 0 locked, 1 unlocked, -1 unknown."""
    wts = ctypes.WinDLL("wtsapi32")
    data, size = ctypes.c_void_p(), wintypes.DWORD()
    query = wts.WTSQuerySessionInformationW
    query.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    if not query(None, 0xFFFFFFFF, 25, ctypes.byref(data), ctypes.byref(size)) or not data.value:  # WTSSessionInfoEx
        return -1
    try:
        # Level, padding, SessionId, SessionState, SessionFlags
        return int(ctypes.cast(data, ctypes.POINTER(ctypes.c_int32))[4]) if size.value >= 20 else -1
    finally:
        wts.WTSFreeMemory(data)


def is_session_locked() -> bool:
    """On the lock screen Windows ignores every synthetic click and key press."""
    if not IS_WINDOWS:
        return False
    if _session_flag() == 0:  # WTS_SESSIONSTATE_LOCK
        return True
    if process_name(foreground_hwnd()) == "lockapp.exe":
        return True
    # The administrator prompt lives on a desktop of its own, that no program can open.
    desktop = _user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desktop:
        return True
    _user32.CloseDesktop(desktop)
    return False


def idle_seconds() -> float:
    """Since the last movement of the mouse or key pressed, by anybody."""
    if not IS_WINDOWS:
        return 0.0

    class LastInput(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("time", wintypes.DWORD)]

    last = LastInput(ctypes.sizeof(LastInput), 0)
    if not _user32.GetLastInputInfo(ctypes.byref(last)):
        return 0.0
    return ((int(_kernel32.GetTickCount()) - int(last.time)) & 0xFFFFFFFF) / 1000


def lock_workstation() -> bool:
    """Win+L cannot be simulated: Windows ignores it when it comes from a program. This is its own function for that."""
    if not IS_WINDOWS or not _user32.LockWorkStation():
        return False
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if is_session_locked():
            return True
        time.sleep(0.1)
    return is_session_locked()


def is_console_window(hwnd: int) -> bool:
    return bool(hwnd) and CONSOLE_TITLE in window_title(hwnd) and is_browser_hwnd(hwnd)


def _is_cloaked(hwnd: int) -> bool:
    """Suspended UWP apps are 'visible' but cloaked by DWM: nobody can see or click them."""
    value = ctypes.c_int(0)
    try:
        _dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(value), ctypes.sizeof(value))
    except OSError:
        return False
    return value.value != 0


def top_level_windows() -> list[int]:
    """Visible, non-cloaked top-level windows in z-order (topmost first)."""
    if not IS_WINDOWS:
        return []
    found: list[int] = []

    def _cb(hwnd: int, _lparam: int) -> bool:
        if _user32.IsWindowVisible(hwnd) and not _is_cloaked(hwnd):
            found.append(int(hwnd))
        return True

    _user32.EnumWindows(_ENUMPROC(_cb), 0)
    return found


def child_windows(hwnd: int, class_prefix: str) -> list[int]:
    """Visible windows inside this one, by the beginning of their class name."""
    if not IS_WINDOWS:
        return []
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(child: int, _param: int) -> bool:
        if window_class(child).startswith(class_prefix) and _user32.IsWindowVisible(child):
            found.append(child)
        return True

    _user32.EnumChildWindows(hwnd, visit, 0)
    return found


def app_windows() -> list[dict[str, Any]]:
    """Titled, user-facing windows in z-order."""
    fg = foreground_hwnd()
    out: list[dict[str, Any]] = []
    for hwnd in top_level_windows():
        title = window_title(hwnd).strip()
        if not title or window_class(hwnd) in SHELL_CLASSES:
            continue
        rect = window_rect(hwnd)
        if rect is None or rect[2] - rect[0] <= 20 or rect[3] - rect[1] <= 20:
            continue
        out.append(
            {
                "hwnd": hwnd,
                "title": title[:140],
                "is_active": hwnd == fg,
                "minimized": bool(_user32.IsIconic(hwnd)),
                "rect": list(rect),
            }
        )
    return out


def _descendants(root_pid: int) -> set[int]:
    """Processes started, directly or not, by this one."""

    class _Entry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD),
            ("heap", ctypes.c_size_t),
            ("module", wintypes.DWORD),
            ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD),
            ("priority", ctypes.c_long),
            ("flags", wintypes.DWORD),
            ("exe", ctypes.c_wchar * 260),
        ]

    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = wintypes.HANDLE(_kernel32.CreateToolhelp32Snapshot(0x2, 0))  # TH32CS_SNAPPROCESS
    entry = _Entry(size=ctypes.sizeof(_Entry))
    children: dict[int, list[int]] = {}
    more = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        children.setdefault(int(entry.parent), []).append(int(entry.pid))
        more = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    _kernel32.CloseHandle(snapshot)
    found: set[int] = set()
    queue = [root_pid]
    while queue:
        for pid in children.get(queue.pop(), []):
            if pid not in found and pid != root_pid:
                found.add(pid)
                queue.append(pid)
    return found


def windows_of_descendants(root_pid: int) -> list[dict[str, Any]]:
    """Windows opened by a command, whoever in its process tree owns them."""
    if not IS_WINDOWS:
        return []
    family = _descendants(root_pid) | {root_pid}
    return [{**win, "pid": pid} for win in app_windows() if (pid := window_pid(win["hwnd"])) in family]


def target_hwnd() -> int:
    """The window the user means: the foreground one, unless that is our own console.

    While talking to LiveGravity the console often holds the focus; the intended target is then the
    next window below it in z-order.
    """
    fg = foreground_hwnd()
    if not is_console_window(fg):
        return fg
    for win in app_windows():
        if not win["minimized"] and not is_console_window(win["hwnd"]):
            return int(win["hwnd"])
    return fg


def related_popups(hwnd: int) -> list[int]:
    """Menus and drop-downs are separate top-level windows of the same process, above their owner."""
    if not IS_WINDOWS or not hwnd:
        return []
    pid = window_pid(hwnd)
    popups: list[int] = []
    for other in top_level_windows():
        if other == hwnd:
            break  # anything below the window in z-order cannot be its open popup
        if window_pid(other) != pid:
            continue
        rect = window_rect(other)
        if rect is None or rect[2] - rect[0] < 8 or rect[3] - rect[1] < 8:
            continue
        is_menu = window_class(other) == "#32768"
        is_popup_style = bool(_user32.GetWindowLongW(other, -16) & 0x80000000)  # WS_POPUP
        if is_menu or (is_popup_style and int(_user32.GetAncestor(other, 3) or 0) == hwnd):  # GA_ROOTOWNER
            popups.append(other)
    return popups[:4]


def root_hwnd_at(px: int, py: int) -> int:
    """Top-level window that would actually receive a click at this pixel."""
    if not IS_WINDOWS:
        return 0
    child = _user32.WindowFromPoint(wintypes.POINT(int(px), int(py)))
    return int(_user32.GetAncestor(child, 2) or 0) if child else 0  # GA_ROOT


def is_same_app_surface(hit: int, expected: int) -> bool:
    if hit == expected:
        return True
    return bool(hit) and hit in related_popups(expected)


def desktop_listview_hwnd() -> int:
    """SysListView32 that hosts the Desktop icons (parent is Progman or a WorkerW)."""
    if not IS_WINDOWS:
        return 0
    parents = [int(_user32.FindWindowW("Progman", None) or 0)]
    parents += [h for h in top_level_windows() if window_class(h) == "WorkerW"]
    for parent in parents:
        view = _user32.FindWindowExW(parent, None, "SHELLDLL_DefView", None) if parent else None
        if view:
            return int(_user32.FindWindowExW(view, None, "SysListView32", None) or 0)
    return 0


def taskbar_hwnd() -> int:
    return int(_user32.FindWindowW("Shell_TrayWnd", None) or 0) if IS_WINDOWS else 0


def taskbar_rect() -> Rect | None:
    return window_rect(taskbar_hwnd())


# --------------------------------------------------------------------------- window actions


def force_foreground(hwnd: int, timeout: float = 0.6) -> bool:
    """SetForegroundWindow is ignored for background processes: borrow the foreground input queue first."""
    if not IS_WINDOWS or not hwnd or not _user32.IsWindow(hwnd):
        return False
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    if foreground_hwnd() == hwnd:
        return True

    me = _kernel32.GetCurrentThreadId()
    fg = foreground_hwnd()
    fg_thread = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = bool(fg_thread and fg_thread != me and _user32.AttachThreadInput(me, fg_thread, True))
    try:
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(me, fg_thread, False)

    start = time.monotonic()
    nudged = False
    while time.monotonic() - start < timeout:
        if foreground_hwnd() == hwnd:
            return True
        if not nudged and time.monotonic() - start > timeout * 0.4:
            # An injected no-op key makes this process eligible to set the foreground window.
            _user32.keybd_event(0xE8, 0, 0, 0)
            _user32.keybd_event(0xE8, 0, 2, 0)
            _user32.SetForegroundWindow(hwnd)
            nudged = True
        time.sleep(0.02)
    return foreground_hwnd() == hwnd


def close_window(hwnd: int) -> None:
    if IS_WINDOWS:
        _user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE


def window_gone(hwnd: int) -> bool:
    return not IS_WINDOWS or not _user32.IsWindow(hwnd) or not _user32.IsWindowVisible(hwnd)


def clipboard_is_text_or_empty() -> bool:
    """False when the clipboard holds an image or files that a text round-trip would destroy."""
    if not IS_WINDOWS:
        return True
    return bool(_user32.IsClipboardFormatAvailable(13)) or _user32.CountClipboardFormats() == 0


def edit_controls(hwnd: int) -> list[int]:
    """Classic Edit/RichEdit children (Delphi, VB, WinForms ERPs), the focused one first."""
    if not IS_WINDOWS or not hwnd:
        return []
    found: list[int] = []

    def _cb(child: int, _lparam: int) -> bool:
        if _user32.IsWindowVisible(child) and "edit" in window_class(child).lower():
            found.append(int(child))
        return True

    _user32.EnumChildWindows(wintypes.HWND(hwnd), _ENUMPROC(_cb), 0)
    return found


def _send(hwnd: int, message: int, wparam: Any, lparam: Any) -> int:
    """SendMessage that cannot hang on a frozen application."""
    result = ctypes.c_size_t(0)
    _user32.SendMessageTimeoutW(wintypes.HWND(hwnd), message, wparam, lparam, 0x0002, 1000, ctypes.byref(result))
    return int(result.value)


def select_in_edit(hwnd: int, text: str, occurrence: int = 1) -> str | None:
    """Selects text inside a classic edit control and returns what is selected, or None when absent."""
    length = _send(hwnd, 0x000E, None, None)  # WM_GETTEXTLENGTH
    if not 0 < length < 60_000:
        return None
    buf = ctypes.create_unicode_buffer(length + 2)
    _send(hwnd, 0x000D, ctypes.c_size_t(length + 1), buf)  # WM_GETTEXT
    content = buf.value
    if "richedit" in window_class(hwnd).lower():
        content = content.replace("\r\n", "\r")  # RichEdit counts a line break as one character
    start = -1
    for _ in range(max(1, occurrence)):
        start = content.lower().find(text.lower(), start + 1)
        if start < 0:
            return None
    end = start + len(text)
    _send(hwnd, 0x00B1, ctypes.c_size_t(start), ctypes.c_ssize_t(end))  # EM_SETSEL
    _send(hwnd, 0x00B7, None, None)  # EM_SCROLLCARET
    packed = _send(hwnd, 0x00B0, None, None)  # EM_GETSEL
    return content[packed & 0xFFFF : packed >> 16 & 0xFFFF]


NAVIGATION_KEYS: dict[str, int] = {
    "home": 0x24, "end": 0x23, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "pageup": 0x21, "pagedown": 0x22, "insert": 0x2D, "delete": 0x2E,
}  # fmt: skip
_MODIFIER_KEYS = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B}


def press_navigation(key: str, modifiers: list[str]) -> None:
    """Navigation key with modifiers, flagged as 'extended'.

    Without the flag Windows takes them for number-pad keys: with NumLock on, Shift+End does not select.
    """
    if not IS_WINDOWS:
        return
    code = NAVIGATION_KEYS[key]
    held = [_MODIFIER_KEYS[m] for m in modifiers]
    scan = _user32.MapVirtualKeyW
    for vk in held:
        _user32.keybd_event(vk, scan(vk, 0), 1 if vk == 0x5B else 0, 0)
    _user32.keybd_event(code, scan(code, 0), 1, 0)  # KEYEVENTF_EXTENDEDKEY
    _user32.keybd_event(code, scan(code, 0), 3, 0)
    for vk in reversed(held):
        _user32.keybd_event(vk, scan(vk, 0), 3 if vk == 0x5B else 2, 0)
    time.sleep(0.01)


def type_unicode(text: str) -> None:
    """Types text with synthetic Unicode key events, without touching the clipboard."""
    if not IS_WINDOWS or not text:
        return

    class _KeyInput(ctypes.Structure):
        _fields_ = [
            ("vk", wintypes.WORD),
            ("scan", wintypes.WORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("extra", ctypes.c_size_t),
        ]

    class _InputUnion(ctypes.Union):
        # The padding gives the union the size of MOUSEINPUT, its largest member.
        _fields_ = [("ki", _KeyInput), ("padding", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]

    class _Input(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]

    units = memoryview(text.encode("utf-16-le")).cast("H")
    events = (_Input * (len(units) * 2))()
    for i, unit in enumerate(units):
        for j, flags in enumerate((0x0004, 0x0006)):  # KEYEVENTF_UNICODE, then | KEYEVENTF_KEYUP
            event = events[i * 2 + j]
            event.type = 1  # INPUT_KEYBOARD
            event.u.ki = _KeyInput(0, unit, flags, 0, 0)
    _user32.SendInput(len(events), events, ctypes.sizeof(_Input))


class PanicHotkey:
    """System-wide Shift+Esc: works while another window has the focus, which is when it matters."""

    def __init__(self, callback: Callable[[], None]) -> None:
        self._callback = callback
        self._thread: threading.Thread | None = None
        self._thread_id = 0

    def start(self) -> None:
        if not IS_WINDOWS or (self._thread and self._thread.is_alive()):
            return
        ready = threading.Event()
        self._thread = threading.Thread(target=self._loop, args=(ready,), daemon=True, name="panic-hotkey")
        self._thread.start()
        ready.wait(1.0)

    def stop(self) -> None:
        if self._thread and self._thread.is_alive() and self._thread_id:
            _user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
            self._thread.join(timeout=1.0)
        self._thread = None

    def _loop(self, ready: threading.Event) -> None:
        self._thread_id = int(_kernel32.GetCurrentThreadId())
        msg = wintypes.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # force creation of the message queue
        registered = _user32.RegisterHotKey(None, 1, 0x4004, 0x1B)  # MOD_SHIFT | MOD_NOREPEAT, VK_ESCAPE
        ready.set()
        if not registered:
            return
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    self._callback()
        finally:
            _user32.UnregisterHotKey(None, 1)
