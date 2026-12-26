"""The icon near the clock: the only thing visible while LiveGravity works without its window."""

from __future__ import annotations

import ctypes
import threading
from collections.abc import Callable
from ctypes import wintypes
from typing import Any

from backend.config import PROJECT_ROOT

ICON = PROJECT_ROOT / "static" / "favicon.ico"
_CALLBACK = 0x8000 + 1  # WM_APP + 1
_DO = 0x8000 + 2
_OPEN, _QUIT = 1, 2

_IT = {"open": "Apri LiveGravity", "quit": "Esci"}
_EN = {"open": "Open LiveGravity", "quit": "Quit"}

_WndProc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _WindowClass(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT), ("procedure", _WndProc), ("class_extra", ctypes.c_int), ("window_extra", ctypes.c_int), ("instance", wintypes.HINSTANCE),
        ("icon", wintypes.HICON), ("cursor", wintypes.HANDLE), ("background", wintypes.HBRUSH), ("menu", wintypes.LPCWSTR), ("name", wintypes.LPCWSTR),
    ]  # fmt: skip


class _IconData(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("window", wintypes.HWND), ("ident", wintypes.UINT), ("flags", wintypes.UINT), ("callback", wintypes.UINT),
        ("icon", wintypes.HICON), ("tip", wintypes.WCHAR * 128), ("state", wintypes.DWORD), ("state_mask", wintypes.DWORD), ("info", wintypes.WCHAR * 256),
        ("version", wintypes.UINT), ("info_title", wintypes.WCHAR * 64), ("info_flags", wintypes.DWORD), ("guid", ctypes.c_byte * 16), ("balloon", wintypes.HICON),
    ]  # fmt: skip


def _windows() -> tuple[Any, Any, Any]:
    """With private copies of the libraries: argument types set here must not change those of the rest of the program."""
    user, shell, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("kernel32")
    kernel.GetModuleHandleW.restype = wintypes.HMODULE
    kernel.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    user.DefWindowProcW.restype = ctypes.c_ssize_t
    user.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.CreateWindowExW.restype = wintypes.HWND
    user.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]  # fmt: skip
    user.LoadImageW.restype = wintypes.HANDLE
    user.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user.CreatePopupMenu.restype = wintypes.HMENU
    user.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.LPVOID]
    user.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    user.DestroyMenu.argtypes = [wintypes.HMENU]
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.SetForegroundWindow.argtypes = [wintypes.HWND]
    user.DestroyWindow.argtypes = [wintypes.HWND]
    shell.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_IconData)]
    return user, shell, kernel


class Tray:
    """`state` gives the lines shown in the menu and beside the icon; the two callbacks are called from the icon's thread.
    `on_quit` is told whether there is somebody to ask: not when Windows itself is closing."""

    def __init__(self, on_open: Callable[[], None], on_quit: Callable[[bool], None], language: Callable[[], str], state: Callable[[], str]) -> None:
        self._on_open, self._on_quit, self._language, self._state = on_open, on_quit, language, state
        self._thread: threading.Thread | None = None
        self._window = 0
        self._ready = threading.Event()
        self._todo: list[Callable[[], None]] = []

    @property
    def visible(self) -> bool:
        return bool(self._window) and self._thread is not None and self._thread.is_alive()

    def show(self) -> bool:
        if self._thread is None or not self._thread.is_alive():
            self._ready.clear()
            self._thread = threading.Thread(target=self._run, daemon=True, name="tray")
            self._thread.start()
            self._ready.wait(5)
        return self.visible

    def hide(self) -> None:
        if self.visible:
            self._post(lambda: self._user.DestroyWindow(self._window))
            if self._thread is not threading.current_thread() and self._thread is not None:
                self._thread.join(timeout=3)

    def notify(self, title: str, text: str) -> None:
        """A Windows notification, which also stays in the notification centre."""

        def send() -> None:
            data = self._data(0x10)  # NIF_INFO
            data.info_title, data.info, data.info_flags = title[:63], text[:255], 0x1
            self._shell.Shell_NotifyIconW(1, ctypes.byref(data))

        if self.visible:
            self._post(send)

    # ---------------------------------------------------------------- icon's thread

    def _post(self, action: Callable[[], None]) -> None:
        self._todo.append(action)
        self._user.PostMessageW(self._window, _DO, 0, 0)

    def _data(self, flags: int) -> _IconData:
        data = _IconData()
        data.size, data.window, data.ident, data.flags = ctypes.sizeof(_IconData), self._window, 1, flags
        data.callback, data.icon, data.tip = _CALLBACK, self._icon, f"LiveGravity\n{self._state()}"[:127]
        return data

    def _add(self) -> None:
        self._shell.Shell_NotifyIconW(0, ctypes.byref(self._data(0x1 | 0x2 | 0x4)))  # message, icon, tip

    def _run(self) -> None:
        self._user, self._shell, kernel = _windows()
        module = kernel.GetModuleHandleW(None)
        self._icon = self._user.LoadImageW(None, str(ICON), 1, self._user.GetSystemMetrics(49), self._user.GetSystemMetrics(50), 0x10)  # small, from file
        self._procedure = _WndProc(self._message)  # kept: Windows calls it for as long as the window lives
        self._restarted = self._user.RegisterWindowMessageW("TaskbarCreated")
        name = f"LiveGravityTray{id(self):x}"
        shape = _WindowClass(0, self._procedure, 0, 0, module, None, None, None, None, name)
        if not self._user.RegisterClassW(ctypes.byref(shape)):
            self._ready.set()
            return
        self._window = self._user.CreateWindowExW(0, name, "LiveGravityTray", 0, 0, 0, 0, 0, None, None, module, None) or 0
        if self._window:
            self._add()
            self._user.SetTimer(wintypes.HWND(self._window), 1, 10_000, None)
        self._ready.set()
        message = wintypes.MSG()
        while self._window and self._user.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self._user.TranslateMessage(ctypes.byref(message))
            self._user.DispatchMessageW(ctypes.byref(message))
        self._window = 0
        self._user.UnregisterClassW(name, wintypes.HINSTANCE(module))

    def _message(self, window: int, message: int, first: int, second: int) -> int:
        try:
            if message == _CALLBACK:
                if second in (0x0202, 0x0203):  # left button
                    self._on_open()
                elif second == 0x0205:
                    self._menu()
                return 0
            if message == _DO:
                while self._todo:
                    self._todo.pop(0)()
                return 0
            if message == 0x0113:  # WM_TIMER: what the icon says when the mouse is over it
                self._shell.Shell_NotifyIconW(1, ctypes.byref(self._data(0x4)))
                return 0
            if message == self._restarted:  # the taskbar was restarted and has lost every icon
                self._add()
                return 0
            if message == 0x0016 and first:  # Windows is closing
                self._on_quit(False)
                return 0
            if message == 0x0002:  # WM_DESTROY
                self._shell.Shell_NotifyIconW(2, ctypes.byref(self._data(0)))
                self._user.PostQuitMessage(0)
                return 0
        except Exception as exc:
            print(f"Tray icon: {type(exc).__name__}: {exc}")
        return int(self._user.DefWindowProcW(window, message, first, second))

    def _menu(self) -> None:
        words = _IT if self._language() == "it" else _EN
        menu = self._user.CreatePopupMenu()
        for line in self._state().splitlines():
            self._user.AppendMenuW(menu, 0x1, 0, line)  # grey: information only
        self._user.AppendMenuW(menu, 0x800, 0, None)
        self._user.AppendMenuW(menu, 0, _OPEN, words["open"])
        self._user.AppendMenuW(menu, 0, _QUIT, words["quit"])
        self._user.SetMenuDefaultItem(menu, _OPEN, 0)
        spot = wintypes.POINT()
        self._user.GetCursorPos(ctypes.byref(spot))
        self._user.SetForegroundWindow(self._window)  # otherwise the menu stays open when clicking elsewhere
        chosen = self._user.TrackPopupMenu(menu, 0x100 | 0x2, spot.x, spot.y, 0, self._window, None)  # returns the choice
        self._user.PostMessageW(self._window, 0, 0, 0)
        self._user.DestroyMenu(menu)
        if chosen == _OPEN:
            self._on_open()
        elif chosen == _QUIT:
            self._on_quit(True)
