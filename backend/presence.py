"""Staying there without the window: the icon near the clock, the start with Windows, the PC kept awake.

The launcher owns the window and the icon; the page and the phone only leave requests here.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from backend import updates
from backend.config import DATA_DIR, FROZEN, PROJECT_ROOT, AppSettings

LINK_NAME = "LiveGravity.lnk"
BACKGROUND = "--background"  # started with Windows: no window

silent = False
managed = False  # True when the launcher is running us: only then can the window be closed and opened again
open_window = threading.Event()
quit_now = updates.quit_now
tray: Any = None

_awake = threading.Event()
_awake_thread: threading.Thread | None = None


def startup_folder() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home()) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _command() -> tuple[str, str]:
    """What starts this copy, and with which arguments."""
    if FROZEN:
        return sys.executable, BACKGROUND
    windowless = Path(sys.executable).with_name("pythonw.exe")
    return str(windowless if windowless.exists() else sys.executable), f'"{PROJECT_ROOT / "launcher.py"}" {BACKGROUND}'


def set_autostart(on: bool, folder: Path | None = None) -> bool:
    """A shortcut in the Startup folder, where the user finds it too. Whoever switched it off in Task Manager stays right."""
    link = (folder or startup_folder()) / LINK_NAME
    if sys.platform != "win32":
        return False
    if not on:
        if link.exists() and BACKGROUND.encode("utf-16-le") in link.read_bytes():  # ours, and not one the user made
            link.unlink(missing_ok=True)
        return False
    program, arguments = _command()
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LG_LINK); $s.TargetPath = $env:LG_PROGRAM; $s.Arguments = $env:LG_ARGUMENTS; "
        "$s.WorkingDirectory = $env:LG_FOLDER; $s.IconLocation = $env:LG_ICON; $s.Save()"
    )
    link.parent.mkdir(parents=True, exist_ok=True)
    values = {"LG_LINK": str(link), "LG_PROGRAM": program, "LG_ARGUMENTS": arguments, "LG_FOLDER": str(PROJECT_ROOT), "LG_ICON": str(PROJECT_ROOT / "static" / "favicon.ico")}
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env={**os.environ, **values}, creationflags=0x08000000, timeout=30, capture_output=True, check=False,
    )  # fmt: skip
    return link.exists()


def plugged_in() -> bool:
    class Power(ctypes.Structure):
        _fields_ = [("line", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_byte), ("saver", ctypes.c_byte), ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]

    state = Power()
    return not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(state)) or state.line != 0


def _hold() -> None:
    """The request belongs to the thread that makes it, so this one lives as long as the setting. The screen may go off."""
    while _awake.is_set():
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if plugged_in() else 0x80000000)
        threading.Event().wait(20)
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)


def keep_awake(on: bool) -> None:
    global _awake_thread
    if sys.platform != "win32":
        return
    if not on:
        _awake.clear()
        return
    _awake.set()
    if _awake_thread is None or not _awake_thread.is_alive():
        _awake_thread = threading.Thread(target=_hold, daemon=True, name="keep-awake")
        _awake_thread.start()


def apply(settings: AppSettings) -> None:
    """Makes the PC match the settings: at every start and after every change."""
    global silent
    silent = settings.silent_mode
    keep_awake(settings.keep_awake)
    if not managed:
        return
    set_autostart(settings.silent_mode and settings.autostart)
    if tray is not None:
        if settings.silent_mode:
            tray.show()
        else:
            tray.hide()


def first_time(what: str) -> bool:
    """True once for each thing worth explaining only once."""
    flag = DATA_DIR / "cache" / f"told-{what}"
    if flag.exists():
        return False
    try:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.write_text("", encoding="utf-8")
    except OSError:
        pass
    return True
