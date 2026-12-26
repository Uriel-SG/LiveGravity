"""Checks that every part of the program works on this PC: `python -m backend.selftest`, or for the installed copy
`LiveGravity.exe --module backend.selftest`. It changes nothing. The outcome goes to logs/selftest.json.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from backend import __version__
from backend.config import DATA_DIR, FROZEN, PROJECT_ROOT


def _ocr() -> str:
    import cv2
    import numpy as np

    from backend.tools import pixels

    image = np.full((80, 420, 3), 255, np.uint8)
    cv2.putText(image, "LiveGravity 2026", (10, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    words = " ".join(w["text"] for w in pixels.read_words(image))
    assert "2026" in words, f"read '{words}'"
    return words


def _controls() -> str:
    from backend.tools import uia, win32

    found = uia.collect_window(win32.taskbar_hwnd(), (0, 0, 10_000, 10_000))
    assert found, "no control found on the taskbar"
    return f"{len(found)} controls on the taskbar"


def _screen() -> str:
    from backend.tools import desktop, win32

    if win32.is_session_locked():
        return "PC locked: not checked"
    image = desktop.grab_screen()
    assert image is not None, "no screenshot"
    return f"{image.size}, {len(desktop.live_jpeg(image, True)) // 1024} KB"


def _apps() -> str:
    from backend.tools import system

    return f"{len(system.installed_apps(refresh=True))} apps"


def _volume() -> str:
    from backend.tools import system

    return f"{system.system_control('volume')['volume']}%"


def _files() -> str:
    from backend.tools import files

    return f"{files.file_search(kind='document', limit=3)['count']} documents found, Desktop {files.known_folder('desktop').is_dir()}"


def _banner() -> str:
    from backend.tools.banner import ApprovalBanner

    banner = ApprovalBanner()
    assert banner.start(), "did not start"
    time.sleep(1.5)
    process = banner._process
    alive = process is not None and process.poll() is None
    banner.stop()
    assert alive, "the banner process ended by itself"
    return "starts and stops"


def _office() -> str:
    import winreg

    from backend.tools import slides, spreadsheet  # noqa: F401 - they must be importable

    found = []
    for name in ("Word", "Excel", "PowerPoint"):
        try:
            winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"{name}.Application"))
            found.append(name)
        except OSError:
            continue
    return ", ".join(found) or "not installed"


def _page() -> str:
    from backend.tools import browser_dom

    assert (PROJECT_ROOT / "static" / "index.html").is_file() and len(browser_dom._AGENT_JS) > 1000
    return f"{len(list((PROJECT_ROOT / 'static' / 'voices').glob('*.wav')))} voices"


def _gemini() -> str:
    from backend.live_bridge import build_live_config, build_tool_declarations
    from backend.config import load_settings

    build_live_config(load_settings())
    return f"{len(build_tool_declarations())} tools declared"


def _work() -> str:
    import threading

    from backend.work import commands, rules

    desk = commands.Desk(DATA_DIR, threading.Event())
    done = desk.run("echo perché")
    desk.close()
    assert done["status"] == "ok" and "perché" in done["output"], done
    assert rules.effect_of("Remove-Item x -Recurse") == "danger"
    from backend.config import find_agy_path

    return f"commands work, Antigravity {'found' if find_agy_path() else 'not installed'}"


def _tray() -> str:
    from backend.tray import Tray

    icon = Tray(lambda: None, lambda _ask: None, lambda: "en", lambda: "Self test")
    assert icon.show(), "the icon did not appear"
    icon.hide()
    assert not icon.visible
    return "icon shown and removed"


def _plans() -> str:
    from datetime import datetime

    from backend.plans import calendars, mail, store

    text = (
        "BEGIN:VCALENDAR\r\nX-WR-CALNAME:Test\r\nBEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Meeting\r\nDTSTART;TZID=Europe/Rome:20260105T090000\r\n"
        "DTEND;TZID=Europe/Rome:20260105T100000\r\nRRULE:FREQ=WEEKLY\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    found = calendars.between(calendars.parse(text), datetime(2026, 7, 6), datetime(2026, 7, 7))
    assert len(found) == 1, found
    assert calendars.parse(text).events[0].start.zone is not None, "time zones are missing"
    assert mail.unlock(mail.lock("prova è")) == "prova è"
    assert store.read_days("weekdays") == [0, 1, 2, 3, 4]
    return "calendar, time zones and locked password work"


CHECKS: dict[str, Callable[[], str]] = {
    "text recognition": _ocr, "window controls": _controls, "screen": _screen, "installed apps": _apps, "volume": _volume,
    "file search": _files, "approval banner": _banner, "Office": _office, "page and voices": _page, "background jobs": _work, "silent mode": _tray, "scheduled": _plans, "Gemini configuration": _gemini,
}  # fmt: skip


def run() -> dict[str, Any]:
    results: dict[str, Any] = {}
    for name, check in CHECKS.items():
        started = time.perf_counter()
        try:
            results[name] = {"ok": True, "detail": check()}
        except Exception as exc:
            results[name] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
        results[name]["ms"] = round((time.perf_counter() - started) * 1000)
    return {"version": __version__, "installed": FROZEN, "ok": all(r["ok"] for r in results.values()), "checks": results}


def main() -> None:
    report = run()
    folder = DATA_DIR / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, ensure_ascii=False, indent=1)
    (folder / "selftest.json").write_text(text, encoding="utf-8")
    try:
        print(text)
    except (AttributeError, OSError, ValueError):
        pass  # the installed copy has no console


if __name__ == "__main__":
    main()
