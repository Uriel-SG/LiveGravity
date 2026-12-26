"""LiveGravity as an ordinary program: starts the local server without a console and shows the page in its own window.

Closing the window ends everything, unless the silent mode is on: then an icon stays near the clock. Starting the program twice
brings back the window already open.
"""

from __future__ import annotations

import os
import runpy
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HOST = "127.0.0.1"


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
    import ctypes

    ctypes.windll.user32.MessageBoxW(None, text, "LiveGravity", 0x40)


def _browser() -> str:
    """Chrome if there is one, otherwise Edge, which every Windows has."""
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


def _our_window() -> int:
    from backend.tools import win32

    return next((w["hwnd"] for w in win32.app_windows() if win32.is_console_window(w["hwnd"])), 0)


def _show_window(port: int, profile: Path) -> subprocess.Popen[bytes] | None:
    """The one already open, or a new one: in front in both cases, although it is not the user who starts it directly."""
    from backend.tools import win32

    shown, window = _our_window(), None
    if not shown:
        window = _open_window(port, profile)
        deadline = time.monotonic() + 8
        while not shown and time.monotonic() < deadline:
            time.sleep(0.2)
            shown = _our_window()
    if shown:
        win32.force_foreground(shown)
    return window


def _close_window(window: subprocess.Popen[bytes]) -> None:
    """As if the user had closed it, so that the browser keeps the microphone permission and does not report a crash."""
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

    if not FROZEN:
        return
    sys.dont_write_bytecode = True
    folder = DATA_DIR / "cache" / "comtypes"
    folder.mkdir(parents=True, exist_ok=True)
    import comtypes.client
    import comtypes.gen

    comtypes.client.gen_dir = str(folder)
    comtypes.gen.__path__.insert(0, str(folder))


def _ask_running_copy(port: int, profile: Path) -> None:
    """Another copy is already there: it opens its window, and we give it the right to come in front."""
    import ctypes

    import httpx

    ctypes.windll.user32.AllowSetForegroundWindow(0xFFFFFFFF)
    try:
        if httpx.post(f"http://{HOST}:{port}/api/window/open", timeout=4, trust_env=False).json().get("managed"):
            time.sleep(3)  # the right ends with us
            return
    except (httpx.HTTPError, ValueError):
        pass
    _show_window(port, profile)


def _icon() -> None:
    """Creates the icon near the clock. Whether it is shown depends on the settings."""
    import ctypes

    from backend import presence, updates
    from backend.config import load_settings
    from backend.main import app
    from backend.tray import Tray

    def italian() -> bool:
        return load_settings().language == "it"

    def leave(ask: bool) -> None:
        jobs = app.state.jobs.running()
        if ask and jobs:
            question = "C'è un lavoro in corso: uscendo si ferma. Uscire lo stesso?" if italian() else "A job is in progress and would stop. Quit anyway?"
            if ctypes.windll.user32.MessageBoxW(None, question, "LiveGravity", 0x4 | 0x20 | 0x10000 | 0x100) != 6:  # yes/no, no is the default
                return
        updates.quit_now.set()

    def state() -> str:
        phone, jobs, it = app.state.phone.state, app.state.jobs.running(), italian()
        names = {
            "connected": ("Telegram: collegato", "Telegram: connected"), "offline": ("Telegram: senza rete", "Telegram: no network"),
            "refused": ("Telegram: chiave rifiutata", "Telegram: key refused"), "conflict": ("Telegram: bot usato altrove", "Telegram: bot in use elsewhere"),
            "pairing": ("Telegram: da collegare", "Telegram: to be connected"),
        }  # fmt: skip
        lines = [names[phone][0 if it else 1]] if phone in names else []
        lines.append((f"Lavori in corso: {jobs}" if it else f"Jobs in progress: {jobs}") if jobs else ("In attesa" if it else "Waiting"))
        return "\n".join(lines)

    presence.managed = True
    presence.tray = Tray(presence.open_window.set, leave, lambda: load_settings().language, state)


def _stay(window: subprocess.Popen[bytes] | None, port: int, profile: Path, worker: threading.Thread, background: bool) -> subprocess.Popen[bytes] | None:
    """Until the user has finished. Returns the window still open, if there is one."""
    from backend import presence, updates
    from backend.config import load_settings

    in_a_tab = window is None and not background  # in the default browser there is no window to wait for: the server lives until Windows closes it
    while worker.is_alive() and not updates.quit_now.wait(0.4):
        if presence.open_window.is_set():
            presence.open_window.clear()
            window = _show_window(port, profile) or window
            continue
        if in_a_tab or (window is not None and window.poll() is None):
            continue
        if presence.silent and presence.tray.visible:
            if window is not None and presence.first_time("tray"):
                italian = load_settings().language == "it"
                presence.tray.notify(
                    "LiveGravity resta attivo" if italian else "LiveGravity is still running",
                    "Lo trovi qui, vicino all'orologio. Per chiuderlo del tutto: tasto destro, Esci." if italian else "It is here, near the clock. To close it completely: right click, Quit.",
                )
            window = None
            continue
        if _our_window():  # opened again by the browser itself, which gave us no process to follow
            continue
        break
    return window


def main() -> None:
    _keep_program_folder_clean()
    if len(sys.argv) > 2 and sys.argv[1] == "--module":  # helper processes, such as the approval banner
        module = sys.argv[2]
        sys.argv = [module, *sys.argv[3:]]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
        return

    from backend.config import DATA_DIR, load_settings

    settings = load_settings()
    profile = DATA_DIR / "window"
    running = _answers(settings.port)
    background = "--background" in sys.argv[1:] and settings.silent_mode
    if running == "ours":
        if not background:
            _ask_running_copy(settings.port, profile)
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

    import uvicorn

    from backend.main import app

    _icon()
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

    from backend import presence

    presence.apply(settings)
    window = None if background else _open_window(settings.port, profile)
    window = _stay(window, settings.port, profile, worker, background)
    if window and window.poll() is None:
        _close_window(window)
    presence.tray.hide()
    server.should_exit = True
    worker.join(timeout=8)
    os._exit(0)  # a tool still running in a thread must not keep the program alive without a window


if __name__ == "__main__":
    main()
