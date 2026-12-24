"""Commands of the menu bar, read and pressed by name. On a Mac nearly everything a program can do is there, and this works in
every language, without the mouse and without knowing the shortcuts."""

from __future__ import annotations

import time
from typing import Any

from backend.tools import win32
from backend.tools.mac import ax
from backend.tools.uia import norm_text

MAX_LISTED = 60
_SERVICES = {"services", "servizi", "dienste", "servicios", "servicos"}  # dozens of commands of other programs
_READ = ["AXRole", "AXTitle", "AXEnabled", "AXMenuItemCmdChar", "AXMenuItemCmdModifiers", "AXMenuItemMarkChar"]


def _shortcut(got: dict[str, Any]) -> str:
    key = str(got.get("AXMenuItemCmdChar") or "")
    if not key:
        return ""
    held = int(got.get("AXMenuItemCmdModifiers") or 0)
    names = [name for bit, name in ((4, "ctrl"), (2, "alt"), (1, "shift")) if held & bit]
    return "+".join([*([] if held & 8 else ["cmd"]), *names, key.lower()])


def commands(pid: int) -> list[dict[str, Any]]:
    """Every command, with the path that leads to it ('File > Export as PDF…')."""
    until = time.monotonic() + 3
    bar = ax.get(ax.application(pid), "AXMenuBar")
    out: list[dict[str, Any]] = []

    def visit(menu: Any, path: tuple[str, ...]) -> None:
        for item in ax.children(menu):
            if time.monotonic() > until:
                return
            got = ax.read_many(item, _READ)
            title = str(got.get("AXTitle") or "")
            if not title:
                continue  # a separator
            if len(path) == 1 and norm_text(title) in _SERVICES:
                continue
            inside = ax.children(item)
            if inside:
                for part in inside:
                    visit(part, (*path, title))
                continue
            entry = {"path": " > ".join((*path, title)), "enabled": got.get("AXEnabled") is not False, "element": item}
            if short := _shortcut(got):
                entry["shortcut"] = short
            if got.get("AXMenuItemMarkChar"):
                entry["checked"] = True
            out.append(entry)

    for top in ax.children(bar)[1:] if bar is not None else []:  # the first one is the Apple menu
        name = str(ax.get(top, "AXTitle") or "")
        for menu in ax.children(top):
            visit(menu, (name,))
    return out


def match(found: list[dict[str, Any]], wanted: str) -> list[dict[str, Any]]:
    """The whole path first, then the last name of it, then a part of that name."""
    parts = [norm_text(p) for p in wanted.replace("→", ">").replace("/", ">").split(">") if p.strip()]
    if not parts:
        return []
    paths = [(c, [norm_text(p) for p in c["path"].split(" > ")]) for c in found]
    for fits in (
        lambda p: p == parts,
        lambda p: p[-1] == parts[-1] and all(x in p for x in parts),
        lambda p: parts[-1] in p[-1] and all(any(x in y for y in p) for x in parts),
    ):
        hits = [c for c, path in paths if fits(path)]
        if hits:
            return hits
    return []


def _shown(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if k != "element" and not (k == "enabled" and v)}


def app_menu(action: str = "list", command: str = "", filter_text: str = "") -> dict[str, Any]:
    hwnd = win32.target_hwnd()
    pid = win32.window_pid(hwnd) or ax.front_pid()
    if not pid:
        return {"status": "error", "error": "No program is in front."}
    app = win32.window_title(hwnd)
    if action not in {"list", "choose"}:
        raise ValueError("action must be 'list' or 'choose'.")
    found = commands(pid)
    if not found:
        return {"status": "error", "error": "This program shows no menus.", "window": app}
    if action == "list":
        needle = norm_text(filter_text or command)
        fitting = [c for c in found if needle in norm_text(c["path"])]
        result: dict[str, Any] = {"status": "ok", "window": app, "count": len(fitting), "commands": [_shown(c) for c in fitting[:MAX_LISTED]]}
        if len(fitting) > MAX_LISTED:
            result["note"] = "There are more: pass filter_text."
        return result
    hits = match(found, command)
    if not hits:
        return {"status": "not_found", "command": command, "menus": sorted({c["path"].split(" > ")[0] for c in found}), "note": "List them with a filter_text."}
    if len(hits) > 1:
        return {"status": "ambiguous", "message": "Nothing was pressed: pass the whole path of one of these.", "candidates": [_shown(c) for c in hits[:10]]}
    chosen = hits[0]
    if not chosen["enabled"]:
        return {"status": "error", "error": f"'{chosen['path']}' is not available now: select something first, or the document does not allow it."}
    if hwnd:
        win32.force_foreground(hwnd)
    if not ax.act(chosen["element"]):
        return {"status": "error", "error": f"The program did not accept '{chosen['path']}'."}
    time.sleep(0.25)
    return {"status": "ok", "command": chosen["path"], "window_now": win32.window_title(win32.foreground_hwnd())}
