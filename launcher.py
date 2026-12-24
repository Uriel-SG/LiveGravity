"""LiveGravity as an ordinary program: starts the local server without a console and shows the page in its own window.

Closing the window ends everything. Starting it twice brings back the window already open.
"""

from __future__ import annotations

import os
import runpy
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HOST = "127.0.0.1"
IS_MAC = sys.platform == "darwin"


def _answers(port: int) -> str:
    """'ours' when LiveGravity is already running there, 'other' for another program, '' when the port is free."""
    import httpx

    try:
        with socket.create_connection((HOST, port), timeout=0.4):
            pass
    except OSError:
        return ""
    try:
        reply = httpx.get(f"http://{HOST}:{port}/api/status", timeout=4, trust_env=False)
        return "ours" if "agy_available" in reply.json() else "other"
    except Exception:
        return "other"


def _tell(text: str) -> None:
    if IS_MAC:
        said = text.replace("\\", "").replace('"', "'")
        subprocess.run(["/usr/bin/osascript", "-e", f'display dialog "{said}" with title "LiveGravity" buttons {{"OK"}}'], check=False)
        return
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, text, "LiveGravity", 0x40)


def _browser() -> str:
    """Chrome if there is one, otherwise Edge, which every Windows has."""
    if IS_MAC:
        for name in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium"):
            for folder in (Path("/Applications"), Path.home() / "Applications"):
                program = folder / f"{name}.app" / "Contents" / "MacOS" / name
                if program.is_file():
                    return str(program)
        return ""
    import winreg

    for name in ("chrome.exe", "msedge.exe"):
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{name}")
            except OSError:
                continue
            if path and Path(path.strip('"')).is_file():
                return path.strip('"')
    return ""


def _open_window(port: int, profile: Path) -> subprocess.Popen[bytes] | None:
    """A profile of its own: the process then lives exactly as long as the window, and the microphone permission stays."""
    url = f"http://{HOST}:{port}/"
    exe = _browser()
    if not exe:
        import webbrowser

        webbrowser.open(url)
        return None
    profile.mkdir(parents=True, exist_ok=True)
    options = [
        f"--app={url}", f"--user-data-dir={profile}", "--window-size=1360,860", "--no-first-run", "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required", "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
    ]  # fmt: skip
    return subprocess.Popen([exe, *options])


def _is_open(window: subprocess.Popen[bytes]) -> bool:
    """On a Mac a browser stays alive after its last window is closed: what counts there is the window."""
    if window.poll() is not None:
        return False
    if not IS_MAC:
        return True
    from backend.main import page_seen
    from backend.tools.mac import ax, windows

    now = time.monotonic()
    if ax.allowed():
        there = bool(ax.children(ax.application(window.pid), "AXWindows"))  # those in the Dock too
    else:  # only what is on screen can be seen: a page in the Dock is known because it keeps asking for the permissions
        there = now - page_seen["at"] < 8 or any(w["kCGWindowOwnerPID"] == window.pid for w in windows.listing())
    if there:
        _seen[window.pid] = now
    return now - _seen.setdefault(window.pid, now + 20) < 3  # it has 20 seconds to appear, then 3 to be missed


_seen: dict[int, float] = {}


def _close_window(window: subprocess.Popen[bytes]) -> None:
    """As if the user had closed it, so that the browser keeps the microphone permission and does not report a crash."""
    if IS_MAC:
        window.terminate()  # Chrome treats it as an ordinary exit
        try:
            window.wait(timeout=6)
        except subprocess.TimeoutExpired:
            window.kill()
        return
    import ctypes

    from backend.tools import win32

    for shown in win32.app_windows():
        if win32.is_console_window(shown["hwnd"]):
            ctypes.windll.user32.PostMessageW(shown["hwnd"], 0x0010, 0, 0)  # WM_CLOSE
    try:
        window.wait(timeout=6)
    except subprocess.TimeoutExpired:
        window.terminate()


def _redirect_output(folder: Path) -> None:
    """A program without a console has no output at all: what would be printed goes to a file."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "server.log"
    if path.exists() and path.stat().st_size > 2_000_000:
        path.unlink()
    sys.stdout = sys.stderr = path.open("a", encoding="utf-8", buffering=1)


def _keep_program_folder_clean() -> None:
    """The Windows interfaces are translated to Python at the first use: into the data folder, so that removing the
    program leaves nothing behind."""
    from backend.config import DATA_DIR, FROZEN

    if not FROZEN or IS_MAC:
        return
    sys.dont_write_bytecode = True
    folder = DATA_DIR / "cache" / "comtypes"
    folder.mkdir(parents=True, exist_ok=True)
    import comtypes.client
    import comtypes.gen

    comtypes.client.gen_dir = str(folder)
    comtypes.gen.__path__.insert(0, str(folder))


def main() -> None:
    _keep_program_folder_clean()
    if len(sys.argv) > 2 and sys.argv[1] == "--module":  # helper processes, such as the approval banner
        module = sys.argv[2]
        sys.argv = [module, *sys.argv[3:]]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
        return

    from backend.config import DATA_DIR, EXTENSION_DIR, PROJECT_ROOT, load_settings

    settings = load_settings()
    profile = DATA_DIR / "window"
    running = _answers(settings.port)
    if running == "ours":
        from backend.tools import win32

        shown = next((w["hwnd"] for w in win32.app_windows() if win32.is_console_window(w["hwnd"])), 0)
        if shown:
            win32.force_foreground(shown)
        else:
            _open_window(settings.port, profile)
        return
    if running == "other":
        italian = settings.language == "it"
        _tell(
            f"La porta {settings.port} è usata da un altro programma. Chiudilo, oppure scrivi PORT=8766 nel file .env in {DATA_DIR}."
            if italian
            else f"Port {settings.port} is used by another program. Close it, or write PORT=8766 in the .env file in {DATA_DIR}."
        )
        return

    if getattr(sys, "frozen", False):
        _redirect_output(DATA_DIR / "logs")
        if EXTENSION_DIR != PROJECT_ROOT / "extension":
            shutil.copytree(PROJECT_ROOT / "extension", EXTENSION_DIR, dirs_exist_ok=True)

    import uvicorn

    from backend.main import app

    server = uvicorn.Server(
        uvicorn.Config(app, host=HOST, port=settings.port, log_config=None, timeout_graceful_shutdown=3)
    )
    worker = threading.Thread(target=server.run, daemon=True, name="server")
    worker.start()
    deadline = time.monotonic() + 30
    while not server.started and worker.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:
        _tell("LiveGravity non è riuscito ad avviarsi: vedi logs/server.log." if settings.language == "it" else "LiveGravity could not start: see logs/server.log.")
        return

    from backend import updates

    if IS_MAC:
        from AppKit import NSApplication

        from backend.tools.mac import ax, capture

        NSApplication.sharedApplication().setActivationPolicy_(1)  # no icon of its own in the Dock
        for permission in (ax, capture):
            if not permission.allowed():
                permission.ask()  # macOS asks only once; from then on the page tells what is missing
    window = _open_window(settings.port, profile)
    # Opened as a tab of the default browser there is no window to wait for: the server lives until Windows closes it
    while (_is_open(window) if window else worker.is_alive()) and not updates.quit_now.wait(0.4):
        pass
    if window and window.poll() is None:
        _close_window(window)
    server.should_exit = True
    worker.join(timeout=8)
    os._exit(0)  # a tool still running in a thread must not keep the program alive without a window


if __name__ == "__main__":
    main()
