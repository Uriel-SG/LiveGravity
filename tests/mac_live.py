"""Uses real programs on a real Mac: `python tests/mac_live.py`. It opens windows, types and saves files on the Desktop, so it is
meant for the Macs of GitHub Actions and not for the one you are working on. Screenshots of every step go to out/."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any

if os.environ.get("CI") != "true" and "--yes" not in sys.argv:
    sys.exit("This takes over mouse and keyboard for a few minutes. Add --yes to run it anyway.")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend.tools import desktop, files, pixels, shell, som, system, uia, win32  # noqa: E402
from backend.tools.banner import ApprovalBanner  # noqa: E402
from backend.tools.mac import ax, capture, clipboard, menus, pointer, windows  # noqa: E402

OUT = Path("out")
OUT.mkdir(exist_ok=True)
DESK = Path.home() / "Desktop"
results: list[tuple[str, bool]] = []
# "[only web page, banner]" in the message of a commit runs just the steps containing those words
_only = re.search(r"\[only (.+?)\]", os.environ.get("LIVE_ONLY", ""))
ONLY = [w.strip() for w in _only.group(1).split(",")] if _only else []


def step(name: str) -> Callable[[Callable[[], Any]], None]:
    def run(check: Callable[[], Any]) -> None:
        if ONLY and not any(w in name for w in ONLY):
            return
        started = time.perf_counter()
        try:
            said, ok = check(), True
        except Exception as exc:
            where = traceback.extract_tb(exc.__traceback__)[-1]
            said, ok = f"{type(exc).__name__}: {str(exc)[:600]} ({Path(where.filename).name}:{where.lineno})", False
        results.append((name, ok))
        print(f"{'ok  ' if ok else 'FAIL'} {name} [{(time.perf_counter() - started) * 1000:.0f} ms] {str(said)[:700]}", flush=True)
        image = capture.grab()
        if image:
            image.save(OUT / f"{len(results):02d}_{name.replace(' ', '_')}.png")

    return run


def wait(condition: Callable[[], Any], seconds: float = 8) -> Any:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if found := condition():
            return found
        time.sleep(0.1)
    raise AssertionError("it did not happen in time")


def new_document() -> None:
    desktop.desktop_open_app_or_url("TextEdit")
    menus.app_menu("choose", "File > New")
    wait(lambda: (uia.focused_element() or {}).get("type") == "Edit")


def text_now() -> str:
    return str(ax.get(ax.focused(), "AXValue") or "")


@step("permissions")
def _() -> Any:
    assert ax.allowed() and capture.allowed()
    return pointer.size(), len(pointer._keyboard_in_use())


@step("open TextEdit")
def _() -> Any:
    opened = desktop.desktop_open_app_or_url("TextEdit")
    assert opened["window_ready"], opened
    return opened, [w["title"] for w in win32.app_windows()]


@step("new document from the menu")
def _() -> Any:
    new_document()
    assert win32.process_name(win32.target_hwnd()) == "textedit", win32.process_name(win32.target_hwnd())
    return uia.focused_element()


@step("type accents and emoji")
def _() -> Any:
    said = "Perché no? È già lunedì: 25 € 🚀"
    done = desktop.desktop_type_text(said)
    assert said in text_now(), text_now()
    assert done.get("text_verified"), done
    return done


@step("type without clipboard")
def _() -> Any:
    pointer.type_unicode("\nSeconda riga, più lunga di trentadue caratteri 🎉 fine")
    wait(lambda: "🎉 fine" in text_now(), 3)
    return text_now()


@step("clipboard is given back")
def _() -> Any:
    clipboard.copy("mio testo")
    desktop.desktop_type_text(" ok")
    wait(lambda: clipboard.paste() == "mio testo", 5)
    return clipboard.paste()


@step("select a piece of text")
def _() -> Any:
    done = desktop.desktop_select_text("lunedì")
    assert done["status"] == "ok", done
    return done


@step("Windows shortcut becomes the Mac one")
def _() -> Any:
    done = desktop.desktop_press_hotkey(["ctrl", "c"])
    assert done["keys"] == ["cmd", "c"], done
    wait(lambda: clipboard.paste() == "lunedì", 3)
    return clipboard.paste()


@step("menu with shortcuts")
def _() -> Any:
    found = menus.app_menu("list", filter_text="File")
    assert any(c.get("shortcut") == "cmd+s" for c in found["commands"]), found
    return found["commands"][:8]


@step("bold from the menu")
def _() -> Any:
    done = menus.app_menu("choose", "Bold")
    assert done["status"] in {"ok", "ambiguous"}, done
    return done


@step("save in a chosen folder")
def _() -> Any:
    target = DESK / "Prova LiveGravity.rtf"
    target.unlink(missing_ok=True)
    menus.app_menu("choose", "File > Save…")
    wait(lambda: files._mac._panel(), 6)
    done = files.file_dialog("desktop", "Prova LiveGravity")
    assert done["status"] == "ok" and done["verified"], done
    assert Path(done["saved"]).is_file()
    return done


@step("a file that exists is not replaced")
def _() -> Any:
    new_document()
    desktop.desktop_type_text("altro contenuto")
    menus.app_menu("choose", "File > Save…")
    wait(lambda: files._mac._panel(), 6)
    refused = files.file_dialog("desktop", "Prova LiveGravity.rtf")
    assert refused["status"] == "exists", refused
    done = files.file_dialog("desktop", "Prova LiveGravity.rtf", overwrite=True)
    assert done["status"] == "ok" and done.get("replaced"), done
    assert "altro contenuto" in Path(done["saved"]).read_text(errors="replace")
    return done


@step("open a file from the window")
def _() -> Any:
    (DESK / "da aprire.txt").write_text("contenuto da leggere", encoding="utf-8")
    desktop.desktop_focus_window("TextEdit")
    menus.app_menu("choose", "File > Open…")
    wait(lambda: files._mac._panel(), 6)
    done = files.file_dialog("desktop", "da aprire.txt")
    assert done["status"] == "ok", done
    wait(lambda: any("da aprire" in w["title"] for w in win32.app_windows()))
    return done


@step("calculator by button names")
def _() -> Any:
    opened = desktop.desktop_open_app_or_url("Calcolatrice")
    system.arrange_window(win32.target_hwnd(), "top")  # on a small screen its last row is under the Dock
    listed = desktop.desktop_list_elements()
    names = [e["name"] for e in listed["elements"]]
    for name in ("7", "Multiply", "6", "Equals"):
        done = desktop.desktop_click_element(name)
        assert done["status"] == "ok", (name, done, names)
    lines = desktop.desktop_read_screen()["lines"]
    assert any("42" in line for line in lines), lines
    return opened, names[:40], lines[:6]


@step("numbered snapshot and click")
def _() -> Any:
    shot, jpeg = som.desktop_som_snapshot()
    (OUT / "marks.jpg").write_bytes(jpeg or b"")
    mark = next(e for e in shot["marks"] if e["name"] in {"All Clear", "Clear", "Delete"})
    done = som.desktop_click_mark(mark["id"])
    assert done["status"] == "ok", done
    return shot["count"], shot["marks"][:3], done["status"]


@step("text recognition")
def _() -> Any:
    import cv2
    import numpy as np

    image = np.full((90, 640, 3), 255, np.uint8)
    cv2.putText(image, "Fattura FT-2026/0042  EUR 1250,00", (10, 55), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    words = pixels.read_words(image)
    said = " ".join(w["text"] for w in words)
    assert "FT-2026/0042" in said and "1250,00" in said, said
    first = words[0]["rect"]
    assert 0 <= first[0] <= 30 and 20 <= first[1] <= 45, first
    return said, first


@step("two windows side by side")
def _() -> Any:
    left = win32.app_windows()
    text = next(w for w in left if w["app"] == "TextEdit" and not w["minimized"])
    done = system.arrange_window(text["hwnd"], "left")
    assert done["status"] == "ok", (done, win32.window_rect(text["hwnd"]))
    return done, win32.window_rect(text["hwnd"])


@step("minimize and bring back")
def _() -> Any:
    text = next(w for w in win32.app_windows() if w["app"] == "TextEdit" and not w["minimized"])
    assert system.arrange_window(text["hwnd"], "minimize")["verified"]
    time.sleep(2.1)
    away = next(w for w in win32.app_windows() if w["hwnd"] == text["hwnd"])
    assert away["minimized"], away
    assert win32.force_foreground(text["hwnd"], 3), win32.window_title(win32.foreground_hwnd())
    return away["title"]


@step("program found by its name")
def _() -> Any:
    done = desktop.desktop_focus_window("Calculator")
    assert done["verified_active"], done
    done = desktop.desktop_focus_window("textedit")
    assert done["verified_active"], done
    return done


@step("covered window is not clicked by mistake")
def _() -> Any:
    x, y = 10, 10  # the menu bar belongs to the program in front
    assert win32.root_hwnd_at(x, y) == win32.foreground_hwnd()
    dock = win32.taskbar_rect()
    assert dock and win32.root_hwnd_at((dock[0] + dock[2]) // 2, (dock[1] + dock[3]) // 2) == win32.taskbar_hwnd(), dock
    return dock


@step("Dock and Desktop")
def _() -> Any:
    dock = desktop._collect_taskbar_elements()
    assert any(e["name"] == "Finder" for e in dock), dock[:4]
    icons = desktop._collect_desktop_icons()
    assert any("da aprire" in i["name"] for i in icons), [i["name"] for i in icons]
    return [e["name"] for e in dock][:8], [(i["name"], i["covered"]) for i in icons]


@step("open menu is read")
def _() -> Any:
    desktop.desktop_focus_window("TextEdit")
    done = desktop.desktop_click_element("Format")
    assert done["status"] == "ok", done
    time.sleep(0.6)
    items = [e["name"] for e in desktop.desktop_list_elements()["elements"] if e["type"] == "MenuItem"]
    pointer.press("esc")
    assert "Font" in items, items
    return items


@step("Finder list and scrolling")
def _() -> Any:
    desktop.desktop_open_app_or_url("/System/Library")
    menus.app_menu("choose", "as List")
    time.sleep(1)
    rows = [e["name"] for e in desktop.desktop_list_elements(max_elements=100)["elements"] if e["type"] in {"DataItem", "TreeItem"}]
    assert len(rows) > 5, rows
    down = desktop.desktop_scroll("down")
    assert down["moved"], down
    return rows[:6], down["amount"]


@step("close a window")
def _() -> Any:
    done = desktop.desktop_close_window("Library")
    assert done["verified_closed"], done
    return done["message"]


@step("shell")
def _() -> Any:
    done = asyncio.run(shell.shell_run("echo $0; echo è; pwd; sw_vers -productVersion"))
    assert done["status"] == "ok" and "è" in done["stdout"], done
    late = asyncio.run(shell.shell_run("sleep 30", timeout_sec=3))
    assert late["status"] == "error" and "timed out" in late["error"], late
    return done["stdout"]


@step("file search")
def _() -> Any:
    found = files.file_search("Prova LiveGravity")
    assert found["status"] == "ok", found
    return found


@step("sound")
def _() -> Any:
    before = system.system_control("volume")
    done = system.system_control("volume", 40)
    muted = system.system_control("mute")
    back = system.system_control("unmute")
    system.system_control("volume", before["volume"])
    assert done["volume"] in range(36, 45) and muted["muted"] and not back["muted"], (done, muted, back)
    level = system.microphone_level(0.5)
    again = system.microphone_level(level)
    return before["volume"], level, again


@step("theme")
def _() -> Any:
    done = [system.system_control(t) for t in ("dark_theme", "light_theme")]
    assert all(d["verified"] for d in done), done
    return done


@step("brightness")
def _() -> Any:
    return system.system_control("brightness")


@step("settings page")
def _() -> Any:
    done = system.system_control("open_settings", page="accessibility_privacy")
    assert done["window_ready"], done
    time.sleep(2)
    return done, desktop.desktop_read_screen()["lines"][:12]


@step("health check")
def _() -> Any:
    done = system.pc_check("it")
    assert done["status"] == "ok" and done["facts"]["memory_total_gb"], done
    return json.dumps(done, ensure_ascii=False)[:1500]


@step("banner process alone")
def _() -> Any:
    alone = subprocess.Popen(
        [sys.executable, "-m", "backend.banner_window_mac", "--capturable"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    alone.stdin.write(json.dumps({"ask": {"id": "x", "title": "t", "action": "a", "yes": "Sì", "no": "No", "seconds": 5}}) + "\n")
    alone.stdin.flush()
    time.sleep(6)
    alive = alone.poll() is None
    capture.grab().save(OUT / "banner_alone.png")
    alone.kill()
    said = alone.communicate()[1][-1500:]
    assert alive, said
    return said


@step("approval banner")
def _() -> Any:
    desktop.desktop_focus_window("TextEdit")
    front = win32.foreground_hwnd()
    banner, answers = ApprovalBanner(("--capturable",)), []
    assert banner.start()
    preview = desktop.capture_target_preview_b64(300, 300)
    asked = {"language": "it", "window": "TextEdit", "image": preview, "danger": True, "seconds": 30}
    time.sleep(3)
    began = time.monotonic()
    assert banner.ask("a1", "Eliminare «Rossi Srl» dal documento", answers.append, **asked)
    shown = wait(lambda: next((w for w in windows.listing() if w["kCGWindowLayer"] == 25 and w["kCGWindowBounds"]["Width"] == 560), None), 20)
    box = shown["kCGWindowBounds"]
    yes = (int(box["X"]) + 18 + 150 + 16 + 40, int(box["Y"] + box["Height"]) - 34)
    pointer.click(*yes)
    early = time.monotonic() - began < 0.6  # on a slow Mac it may already be too late to try
    time.sleep(0.2)
    assert not (early and answers), "a click in the first moments counted"
    time.sleep(0.7)
    capture.grab().save(OUT / "banner.png")
    if not answers:
        pointer.click(*yes)
    wait(lambda: answers == [True], 3)
    assert win32.foreground_hwnd() == front, "the banner took the focus"
    banner.ask("a2", "Seconda domanda", answers.append, language="it")
    time.sleep(0.4)
    banner.dismiss("a2")
    banner.wait_hidden()
    banner.stop()
    return answers, "early click tried" if early else "too slow for the early click"


@step("the banner stays out of screenshots")
def _() -> Any:
    banner = ApprovalBanner()
    banner.start()
    banner.ask("b1", "ZZQQ non deve comparire", lambda _a: None, language="it")
    wait(lambda: any(w["kCGWindowLayer"] == 25 and w["kCGWindowBounds"]["Width"] == 560 for w in windows.listing()), 20)
    time.sleep(0.5)
    lines = " ".join(w["text"] for w in pixels.read_words(__import__("numpy").asarray(capture.grab()), 1.0))
    banner.stop()
    return "hidden" if "ZZQQ" not in lines else "VISIBLE in screenshots: macOS ignored the request"


@step("panic key")
def _() -> Any:
    pressed: list[int] = []
    panic = win32.PanicHotkey(lambda: pressed.append(1))
    panic.start()
    pointer.hotkey("esc")
    time.sleep(0.3)
    assert not pressed
    pointer.hotkey("shift", "esc")
    wait(lambda: pressed, 2)
    panic.stop()
    return len(pressed)


@step("demonstration is recorded")
def _() -> Any:
    from backend.tools.recorder import SkillRecorder

    new_document()
    recorder = SkillRecorder()
    assert recorder.start("prova")["status"] == "recording"
    pointer.type_unicode("cliente Rossi")
    time.sleep(0.8)
    pointer.hotkey("cmd", "a")
    time.sleep(0.4)
    desktop.desktop_click_element("Format")
    time.sleep(0.4)
    pointer.press("esc")
    time.sleep(0.5)
    events = recorder.stop()["events"]
    actions = [e["action"] for e in events]
    assert "hotkey" in actions and "click_left" in actions, events
    return [{k: e[k] for k in ("action", "keys", "element_name", "value", "text") if k in e} for e in events]


@step("web page through Chrome")
def _() -> Any:
    from backend.tools import browser_dom

    started = browser_dom.launch_debug_browser(9333, "about:blank")
    assert started["status"] == "ok", started
    import httpx

    def answers() -> bool:
        try:
            return httpx.get("http://127.0.0.1:9333/json/version", timeout=2).status_code == 200
        except httpx.HTTPError:
            return False

    wait(answers, 45)
    time.sleep(2)

    async def visit() -> Any:
        page = await browser_dom.dom_navigate("https://www.iana.org/domains", 9333)
        assert page["status"] == "ok", page
        listed = await browser_dom.dom_list_elements("", 20, 9333)
        assert listed["elements"], listed
        clicked = await browser_dom.dom_click("Overview", 9333)
        await browser_dom.dom_navigate("https://example.com", 9333)
        return page.get("title"), listed["elements"][:2], clicked["status"]

    return asyncio.run(visit())


@step("web page answers to Accessibility")
def _() -> Any:
    desktop.desktop_focus_window("Example Domain")
    hwnd = win32.target_hwnd()
    pid = win32.window_pid(hwnd)
    app, window = ax.application(pid), ax.window_element(pid, hwnd)
    said = [ax.AXUIElementSetAttributeValue(app, name, True) for name in ("AXManualAccessibility", "AXEnhancedUserInterface")]
    began, page = time.monotonic(), None
    while page is None and time.monotonic() - began < 20:
        page = ax.first(window, "AXWebArea", 1500)
        time.sleep(0.1)
    took = round(time.monotonic() - began, 1)
    roles: dict[str, int] = {}
    queue = [window]
    while queue and sum(roles.values()) < 1500:
        element = queue.pop(0)
        role = str(ax.get(element, "AXRole"))
        roles[role] = roles.get(role, 0) + 1
        queue += ax.children(element)
    assert page is not None, (win32.process_name(hwnd), win32.window_title(hwnd), said, roles)
    return said, took, len(ax.children(page)), roles


@step("web page read without the bridge")
def _() -> Any:
    desktop.desktop_focus_window("Example Domain")
    done = desktop.browser_navigate("https://www.iana.org/help/example-domains")
    time.sleep(3)
    listed = desktop.desktop_list_elements(max_elements=100)
    names = [e["name"] for e in listed["elements"] if e["type"] == "Hyperlink"]
    assert names, (done, listed)
    for w in win32.app_windows():
        if win32.is_browser_hwnd(w["hwnd"]):
            win32.close_window(w["hwnd"])
    return done["method"], names[:8]


@step("the page in its own window")
def _() -> Any:
    folder = Path(tempfile.mkdtemp())
    (folder / ".env").write_text("GEMINI_API_KEY=\nAPP_LANGUAGE=it\nPORT=8799\nUPDATE_CHECK=off\n")
    root = Path(__file__).resolve().parent.parent
    env = {**os.environ, "LIVEGRAVITY_DATA": str(folder)}
    program = subprocess.Popen([sys.executable, str(root / "launcher.py")], cwd=root, env=env)
    try:
        shown = wait(lambda: next((w for w in win32.app_windows() if win32.is_console_window(w["hwnd"])), None), 60)
        time.sleep(4)
        capture.grab().save(OUT / "page.png")
        import httpx

        status = httpx.get("http://127.0.0.1:8799/api/status", timeout=10).json()
        assert httpx.get("http://127.0.0.1:8799/api/permissions", timeout=10).json() == {"missing": []}
        assert win32.target_hwnd() != shown["hwnd"], "our own window must never be the one to act on"
        win32.close_window(shown["hwnd"])
        program.wait(timeout=20)
        return shown["title"], status["screen"], "closed with its window"
    finally:
        if program.poll() is None:
            program.kill()


failed = [name for name, ok in results if not ok]
print(f"\n{len(results) - len(failed)} of {len(results)} ok", "- failed: " + ", ".join(failed) if failed else "")
sys.exit(bool(failed))
