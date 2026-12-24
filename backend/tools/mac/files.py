"""Spotlight search and the standard Open / Save windows of macOS, driven through their own controls and checked on disk."""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from backend.tools import win32
from backend.tools.mac import ax, clipboard, pointer
from backend.tools.mac.system import run

_REPLACE = {"replace", "sostituisci", "remplacer", "ersetzen", "reemplazar"}


def indexed(words: list[str], extensions: tuple[str, ...], folder: Path | None, only_folders: bool, limit: int) -> list[Path]:
    clean = [re.sub(r"[\\\"'*]", "", w) for w in words]
    where = [f'kMDItemFSName == "*{w}*"cd' for w in clean if w]
    if extensions:
        where.append("(" + " || ".join(f'kMDItemFSName == "*{e}"c' for e in extensions) + ")")
    where.append(f'kMDItemContentType {"==" if only_folders else "!="} "public.folder"')
    found = run("/usr/bin/mdfind", "-onlyin", str(folder or Path.home()), " && ".join(where), timeout=6).splitlines()
    library = str(Path.home() / "Library")
    paths = [Path(p) for p in found if not p.startswith(library)]

    def changed(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(paths, key=changed, reverse=True)[:limit]


# ------------------------------------------------------------------ Open / Save windows


def _find(root: Any, fits: Any, limit: int = 700) -> Any:
    queue = [root]
    while queue and limit > 0:
        element = queue.pop(0)
        limit -= 1
        if fits(element):
            return element
        queue += ax.children(element)
    return None


def _panel() -> tuple[Any, bool] | None:
    """The Open or Save window of the program in front, and whether it saves. It may be a window or a sheet of one."""
    pid = win32.window_pid(win32.target_hwnd()) or ax.front_pid()
    app = ax.application(pid)
    places = []
    for window in ax.children(app, "AXWindows"):
        places += [window, *(c for c in ax.children(window) if ax.get(c, "AXRole") == "AXSheet")]
    for place in places:
        name = str(ax.get(place, "AXIdentifier") or "")
        if name in {"save-panel", "open-panel"}:
            return place, name == "save-panel"
    return None


def _button(panel: Any, identifier: str) -> Any:
    return _find(panel, lambda e: ax.get(e, "AXRole") == "AXButton" and ax.get(e, "AXIdentifier") == identifier)


def _wait(condition: Any, seconds: float) -> Any:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if found := condition():
            return found
        time.sleep(0.08)
    return None


def _go_to(place: Path) -> bool:
    """Cmd+Shift+G opens a small box where a path can be written: the only way that works from any folder."""
    pointer.hotkey("cmd", "shift", "g")

    def box() -> Any:
        field = ax.focused()
        return field if field is not None and "path" in str(ax.get(field, "AXIdentifier") or "").lower() else None

    field = _wait(box, 2.5)
    if field is None:
        return False
    kept = clipboard.paste() if clipboard.is_text_or_empty() else None
    ax.put(field, "AXValue", str(place))
    if str(ax.get(field, "AXValue") or "") != str(place):
        pointer.hotkey("cmd", "a")
        pointer.type_unicode(str(place))
    time.sleep(0.35)  # it looks for the folder while it is being written
    pointer.press("enter")
    gone = _wait(lambda: box() is None, 3) is not None
    if kept is not None and clipboard.paste() != kept:
        clipboard.copy(kept)
    time.sleep(0.3)
    return gone


def file_dialog(folder: str, name: str = "", overwrite: bool = False) -> dict[str, Any]:
    from backend.tools.files import _existing, resolve_folder

    found = _panel()
    if not found:
        return {
            "status": "not_found",
            "error": "No Open or Save window is in front. Open it first with the program's own command: app_menu, or cmd+shift+s / cmd+s / cmd+o.",
        }
    panel, saving = found
    place = resolve_folder(folder)
    field = _find(panel, lambda e: ax.get(e, "AXIdentifier") == "saveAsNameTextField") if saving else None
    suggested = str(ax.get(field, "AXValue") or "") if field is not None else ""
    file_name = (name or "").strip().strip('"') or suggested
    if not file_name:
        return {"status": "error", "error": "There is no name: pass one."}
    if re.search(r"[:/]", file_name):
        return {"status": "error", "error": f"'{file_name}' is not a valid file name: it cannot contain : or /."}
    if not place.is_dir():
        return {"status": "error", "error": f"The folder '{place}' does not exist. Create it with shell_run if the user wants, or ask."}
    path = place / file_name
    existed = _existing(path)
    if saving and existed and not overwrite:
        return {
            "status": "exists",
            "error": f"'{existed.name}' already exists in {place}. Nothing was saved: ask the user whether to replace it "
            "(then overwrite=true) or which other name to use.",
        }
    if not saving and not existed:
        return {"status": "not_found", "error": f"'{path}' does not exist: look for it with file_search."}
    before = existed.stat().st_mtime if existed else 0.0

    if not _go_to(place if saving else path):
        return {"status": "error", "error": "The window did not accept the folder: choose it by hand with the desktop tools."}
    found = _panel()
    if not found:
        return {"status": "error", "error": "The Open or Save window closed by itself: look at the screen."}
    panel = found[0]
    if saving:
        field = _find(panel, lambda e: ax.get(e, "AXIdentifier") == "saveAsNameTextField")
        if field is None or not ax.put(field, "AXValue", file_name) or str(ax.get(field, "AXValue") or "") != file_name:
            return {"status": "error", "error": "The name field did not accept the name."}
    confirm = _button(panel, "OKButton") or ax.get(panel, "AXDefaultButton")
    if confirm is None or ax.get(confirm, "AXEnabled") is False:
        return {"status": "error", "error": "The confirmation button cannot be pressed: this kind of file may not be accepted."}
    ax.act(confirm)  # its answer says little: when a question appears it is an error, although the button was pressed

    confirmed = False
    until = time.monotonic() + 12
    while time.monotonic() < until:
        time.sleep(0.12)
        now = _panel()
        if not now:
            break
        question = next((c for c in ax.children(now[0]) if ax.get(c, "AXRole") == "AXSheet"), None)
        if question is None:
            continue
        yes = _find(question, lambda e: ax.get(e, "AXRole") == "AXButton" and str(ax.get(e, "AXTitle") or "").lower() in _REPLACE)
        if saving and overwrite and existed and yes is not None and not confirmed:
            confirmed = True
            ax.act(yes)
            continue
        said = " ".join(i["name"] for i in ax.walk(question, None) if i["type"] == "Text")
        if not confirmed:
            return {"status": "error", "error": f"The program answered: {said[:300]}", "note": "The message is still open: read it and choose with the user."}
    else:
        return {"status": "error", "error": "The window is still open: it did not accept the choice."}
    if not saving:
        return {"status": "ok", "opened": str(path), "verified": True}
    while time.monotonic() < until:
        written = _existing(path)
        if written and (not existed or written.stat().st_mtime > before):
            return {"status": "ok", "verified": True, "saved": str(written), "replaced": bool(existed)}
        time.sleep(0.1)
    return {"status": "warning", "verified": False, "warning": f"The window closed but '{path}' is not on disk yet (a download may still be running)."}
