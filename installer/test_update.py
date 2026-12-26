"""Real update of an installed copy, from one .msi to the next: runs on GitHub's computer before a release is prepared.

    python installer/test_update.py <this version>.msi <next version>.msi

It installs and removes LiveGravity, so it refuses to run on a computer where somebody may be using it.
"""

from __future__ import annotations

import ctypes
import functools
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

APP = "http://127.0.0.1:8765"
PROGRAM = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "LiveGravity" / "LiveGravity.exe"
DATA = Path(os.environ["LOCALAPPDATA"]) / "LiveGravity"


def ask(path: str, method: str = "GET") -> dict[str, Any]:
    return httpx.request(method, APP + path, timeout=20, trust_env=False).json()


def wait(what: str, condition: Any, seconds: float) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = condition()
            if value:
                print(f"ok: {what}")
                return value
        except (httpx.HTTPError, ValueError, KeyError):
            pass
        time.sleep(0.5)
    for log in (DATA / "logs" / "server.log", DATA / "cache" / "updates" / "result.json"):
        print(f"--- {log.name}\n{log.read_text(encoding='utf-8')[-3000:] if log.exists() else 'missing'}")
    raise SystemExit(f"FAILED: {what}")


def windows(title: str) -> list[int]:
    """Visible or not, by the end of their title."""
    user, found = ctypes.WinDLL("user32"), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd: int, _: int) -> bool:
        text = ctypes.create_unicode_buffer(200)
        user.GetWindowTextW(wintypes.HWND(hwnd), text, 200)
        if text.value == title or (text.value.startswith(title) and user.IsWindowVisible(wintypes.HWND(hwnd))):
            found.append(hwnd)
        return True

    user.EnumWindows(each, 0)
    return found


def post(hwnd: int, message: int, first: int = 0, second: int = 0) -> None:
    ctypes.WinDLL("user32").PostMessageW(wintypes.HWND(hwnd), message, wintypes.WPARAM(first), wintypes.LPARAM(second))


def close_page() -> None:
    for hwnd in windows("LiveGravity"):
        post(hwnd, 0x0010)  # WM_CLOSE


def silent_mode() -> None:
    """The window goes and comes back, the program stays. Then, without the silent mode, both go together."""
    link = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "LiveGravity.lnk"
    ours = lambda: [h for h in windows("LiveGravity") if h not in windows("LiveGravityTray")]  # noqa: E731
    wait("the window is there", ours, 40)
    assert not link.exists() and not windows("LiveGravityTray")
    on = httpx.post(APP + "/api/config", json={"silent_mode": True, "autostart": True}, timeout=60, trust_env=False).json()
    assert on["silent_mode"] and on["can_stay"], on
    wait("the icon near the clock", lambda: windows("LiveGravityTray"), 10)
    assert b"-\0-\0b\0a\0c\0k" in link.read_bytes(), "it does not start with Windows"
    close_page()
    wait("the window closes", lambda: not ours(), 20)
    time.sleep(5)
    assert ask("/api/status")["silent_mode"], "it did not stay"
    made = httpx.post(APP + "/api/plans", json={"action": "add", "what": "report", "time": "08:00"}, timeout=60, trust_env=False).json()
    assert made["ok"] and made["plans"][0]["next"], made
    httpx.post(APP + "/api/plans", json={"action": "run_now", "id": made["plans"][0]["id"]}, timeout=60, trust_env=False)
    wait("without the window, the report of the day is done", lambda: (ask("/api/plans")["plans"][0].get("outcome") or {}).get("ok"), 30)
    tray = windows("LiveGravityTray")[0]
    post(tray, 0x8001, 0, 0x0202)  # a click on the icon
    wait("a click on the icon brings the window back", ours, 30)
    close_page()
    wait("the window closes again", lambda: not ours(), 20)
    subprocess.run([str(PROGRAM)], timeout=40, check=True)
    wait("a second start brings the window back", ours, 30)
    post(tray, 0x8001, 0, 0x0205)  # right button
    menu = wait("the menu opens", lambda: ctypes.WinDLL("user32").FindWindowW("#32768", None), 10)
    from PIL import ImageGrab

    ImageGrab.grab().save("silent-mode.png")
    post(menu, 0x0100, 0x1B)  # Esc
    post(tray, 0x001F)  # WM_CANCELMODE
    time.sleep(1)
    httpx.post(APP + "/api/config", json={"silent_mode": False}, timeout=60, trust_env=False)
    wait("no icon any more", lambda: not windows("LiveGravityTray"), 10)
    assert not link.exists(), "it would still start with Windows"
    close_page()

    def gone() -> bool:
        try:
            ask("/api/status")
        except httpx.HTTPError:
            return True
        return False

    wait("without the silent mode the program ends with its window", gone, 30)


def main() -> None:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        raise SystemExit("This test replaces and removes the installed LiveGravity: it runs only on GitHub Actions.")
    old, new = (Path(a).resolve() for a in sys.argv[1:3])
    versions = [re.search(r"-(\d+\.\d+\.\d+)-win64", p.name).group(1) for p in (old, new)]  # type: ignore[union-attr]
    print("from", versions[0], "to", versions[1])

    folder = Path(tempfile.mkdtemp())
    (folder / new.name).write_bytes(new.read_bytes())

    def publish(digest: str) -> None:
        asset = {"browser_download_url": f"http://127.0.0.1:8790/{new.name}", "digest": f"sha256:{digest}", "size": new.stat().st_size}
        (folder / "latest.json").write_text(json.dumps({"tag_name": f"v{versions[1]}", "assets": [asset]}), encoding="utf-8")

    server = ThreadingHTTPServer(("127.0.0.1", 8790), functools.partial(SimpleHTTPRequestHandler, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    subprocess.run(["msiexec", "/i", str(old), "/qn", "/norestart"], check=True)
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / ".env").write_text("GEMINI_VOICE=Puck\n", encoding="utf-8")
    subprocess.Popen([str(PROGRAM)], env={**os.environ, "LIVEGRAVITY_TEST_FEED": "http://127.0.0.1:8790/latest.json"})
    wait("the installed copy starts", lambda: ask("/api/status")["version"] == versions[0], 90)

    publish("0" * 64)
    wait("the new version is noticed", lambda: ask("/api/update?force=true")["available"] == versions[1], 20)
    ask("/api/update/install", "POST")
    wait("a file that is not the published one is refused", lambda: ask("/api/update?progress=true").get("reason") == "fingerprint", 60)
    assert ask("/api/status")["version"] == versions[0]

    publish(hashlib.sha256(new.read_bytes()).hexdigest())
    ask("/api/update?force=true")
    began = time.monotonic()
    ask("/api/update/install", "POST")
    wait("the program closes, updates and reopens", lambda: ask("/api/status")["version"] == versions[1], 240)
    print(f"seconds: {time.monotonic() - began:.0f}")
    status = ask("/api/status")
    assert status["voice"] == "Puck", "the settings were lost"
    assert not list((DATA / "cache" / "updates").glob("*.msi*")), "the installer was left behind"
    result = DATA / "cache" / "updates" / "result.json"
    told = ask("/api/update/result") if result.exists() else {"ok": True, "note": "already told by the page"}
    assert told["ok"], told
    print("result:", told)

    silent_mode()
    with (DATA / ".env").open("a", encoding="utf-8") as file:
        file.write("\nSILENT_MODE=on\nAUTOSTART=on\n")
    subprocess.Popen([str(PROGRAM), "--background"])
    wait("it starts without a window", lambda: ask("/api/status")["silent_mode"] and windows("LiveGravityTray"), 60)
    link = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "LiveGravity.lnk"
    wait("it will start with Windows", link.exists, 30)
    assert not windows("LiveGravity"), "the window opened by itself"

    subprocess.run(["taskkill", "/f", "/im", "LiveGravity.exe"], check=False)
    subprocess.run(["msiexec", "/x", str(new), "/qn", "/norestart"], check=True)
    assert not PROGRAM.exists() and (DATA / ".env").exists(), "removal must take the program and leave the data"
    assert not link.exists(), "removal must also take away the start with Windows"
    print("ALL OK")


if __name__ == "__main__":
    main()
