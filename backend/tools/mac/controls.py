"""The functions of `uia` on a Mac: windows, open menus, the menu bar, the Dock and the icons of the Desktop."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from AppKit import NSRunningApplication

from backend.tools import uia, win32
from backend.tools.mac import ax, windows

Rect = tuple[int, int, int, int]


def _finish(raw: Iterable[dict[str, Any]], bounds: Rect, hwnd: int, include_text: bool = False) -> list[dict[str, Any]]:
    raw = list(raw)
    texts = [e for e in raw if e["type"] == "Text" and e["name"]]
    out: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for el in raw:
        interactive = el["type"] in uia.INTERACTIVE_TYPES
        if not interactive and not (include_text and el["name"]):
            continue
        rect = uia.clip_rect(el["rect"], bounds)
        if rect is None:
            continue
        if not el["name"] and el["type"] in {"Edit", "ComboBox", "CheckBox"}:
            fallback = "(password field)" if el.get("password") else f"({el['type']})"
            el["name"] = uia.infer_label(el["rect"], texts) or el["automation_id"] or fallback
        elif not el["name"] and el["type"] == "Button":
            el["name"] = el["automation_id"]
        key = (el["type"], el["name"], rect)
        if not el["name"] or key in seen:
            continue
        seen.add(key)
        el.update(rect=list(rect), x_px=(rect[0] + rect[2]) // 2, y_px=(rect[1] + rect[3]) // 2)
        el.update(interactive=interactive, hwnd=hwnd, in_browser_chrome=False)
        out.append(el)
    return out


def _menu_bar(pid: int, screen: Rect, hwnd: int) -> list[dict[str, Any]]:
    bar = ax.get(ax.application(pid), "AXMenuBar")
    names = []
    for item in ax.children(bar)[1:] if bar is not None else []:  # the first one is the Apple menu
        got = ax.read_many(item, ["AXTitle", "AXFrame"])
        if got.get("AXTitle") and isinstance(got.get("AXFrame"), tuple):
            names.append({"name": got["AXTitle"], "type": "MenuItem", "automation_id": "menubar", "rect": got["AXFrame"], "enabled": True})
    return _finish(names, screen, hwnd)


def _open_menu(rect: Rect) -> Any:
    """A menu on screen is not listed among the windows of its program: it is found from a point inside it."""
    element = ax.at((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
    for _ in range(6):
        if element is None or ax.get(element, "AXRole") == "AXMenu":
            return element
        element = ax.get(element, "AXParent")
    return None


def _desktop_icons(screen: Rect) -> list[dict[str, Any]]:
    out = []
    for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_("com.apple.finder"):
        for area in ax.children(ax.application(app.processIdentifier())):
            if ax.get(area, "AXRole") == "AXScrollArea":
                out += [{**i, "type": "ListItem"} for i in ax.walk(area, screen) if i["type"] in {"Image", "Text"} and i["name"]]
    return _finish(out, screen, windows.DESKTOP)


def collect_window(hwnd: int, screen: Rect, include_text: bool = False) -> list[dict[str, Any]]:
    if not hwnd or not ax.allowed():
        return []
    if hwnd == windows.DESKTOP:
        return _desktop_icons(screen)
    if hwnd == windows.DOCK:
        dock = windows.dock_list()
        return _finish(ax.walk(dock, screen), screen, hwnd) if dock is not None else []
    info = windows.info_of(hwnd)
    rect = windows.rect_of(info) if info is not None else None
    bounds = uia.clip_rect(rect, screen) if rect else None
    if rect is None or bounds is None:
        return []
    pid = int(info["kCGWindowOwnerPID"])
    browser = win32.is_browser_hwnd(hwnd)
    window = ax.window_element(pid, hwnd)
    ax.wake(pid, browser, window)
    if window is None:
        menu = _open_menu(rect) if info["kCGWindowLayer"] > 0 else None
        return _finish(ax.walk(menu, bounds), bounds, hwnd, include_text) if menu is not None else []
    page = ax.first(window, "AXWebArea") if browser else None
    page_box = uia.clip_rect(ax.frame(page) or (0, 0, 0, 0), bounds) if page is not None else None
    if page_box:
        found = _finish(ax.walk(page, page_box), page_box, hwnd, include_text)
    else:
        found = _finish(ax.walk(window, bounds), bounds, hwnd, include_text)
        for el in found:
            el["in_browser_chrome"] = browser and el["rect"][1] - rect[1] <= 135
    return found + (_menu_bar(pid, screen, hwnd) if ax.front_pid() == pid else [])


def element_at(px: int, py: int) -> dict[str, Any] | None:
    return ax.element_at(px, py, uia.INTERACTIVE_TYPES)


def focused_element() -> dict[str, Any] | None:
    return ax.focused_element()


def select_text(hwnd: int, text: str, occurrence: int = 1) -> dict[str, Any]:
    return ax.select_text(ax.window_element(win32.window_pid(hwnd), hwnd), text, max(1, occurrence))
