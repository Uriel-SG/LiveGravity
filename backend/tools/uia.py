"""Fast UI Automation reader.

One cached cross-process query returns every visible control of a window (any depth) instead of
several COM round-trips per node, which was both slow and limited to the first few tree levels.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from backend.tools import win32

try:
    import uiautomation as auto  # type: ignore[import-untyped]
except Exception:
    auto = None

Rect = tuple[int, int, int, int]

CONTROL_TYPES: dict[int, str] = {
    50000: "Button", 50002: "CheckBox", 50003: "ComboBox", 50004: "Edit", 50005: "Hyperlink",
    50006: "Image", 50007: "ListItem", 50008: "List", 50009: "Menu", 50010: "MenuBar",
    50011: "MenuItem", 50012: "ProgressBar", 50013: "RadioButton", 50014: "ScrollBar",
    50015: "Slider", 50016: "Spinner", 50017: "StatusBar", 50018: "Tab", 50019: "TabItem",
    50020: "Text", 50021: "ToolBar", 50022: "ToolTip", 50023: "Tree", 50024: "TreeItem",
    50025: "Custom", 50026: "Group", 50027: "Thumb", 50028: "DataGrid", 50029: "DataItem",
    50030: "Document", 50031: "SplitButton", 50032: "Window", 50033: "Pane", 50034: "Header",
    50035: "HeaderItem", 50036: "Table", 50037: "TitleBar", 50038: "Separator",
}  # fmt: skip

INTERACTIVE_TYPES: set[str] = {
    "Button", "Edit", "MenuItem", "TabItem", "Hyperlink", "ListItem", "CheckBox", "RadioButton",
    "ComboBox", "TreeItem", "SplitButton", "DataItem", "HeaderItem",
}  # fmt: skip
NON_EDITABLE_FOCUS: set[str] = {
    "Button", "MenuItem", "TabItem", "Hyperlink", "List", "ListItem", "CheckBox", "RadioButton",
    "Tree", "TreeItem", "ToolBar", "Window",
}  # fmt: skip

_P_CONTROL_TYPE, _P_NAME, _P_AUTOMATION_ID, _P_RECT = 30003, 30005, 30011, 30001
_P_ENABLED, _P_OFFSCREEN, _P_PASSWORD = 30010, 30022, 30019
_P_VALUE, _P_TOGGLE, _P_SELECTED = 30045, 30086, 30079
_P_ACCELERATOR = 30006  # the shortcut the app itself declares, already in its own language
_CACHED = (
    _P_CONTROL_TYPE, _P_NAME, _P_AUTOMATION_ID, _P_RECT, _P_ENABLED, _P_OFFSCREEN, _P_PASSWORD,
    _P_VALUE, _P_TOGGLE, _P_SELECTED, _P_ACCELERATOR,
)  # fmt: skip
_DESCENDANTS = 4
_CHILDREN = 2


def norm_text(text: str) -> str:
    """Accent-, case- and ellipsis-insensitive form: 'Quantità:' == 'quantita', 'Salva…' == 'salva'."""
    folded = unicodedata.normalize("NFKD", text or "").casefold()
    folded = "".join(ch for ch in folded if not unicodedata.combining(ch))
    folded = re.sub("[​‎‏­]", "", folded)
    folded = re.sub(r"\s+", " ", folded).strip()
    return folded.rstrip(".:*").strip() or folded


def _ia() -> Any:
    return auto.uiautomation._AutomationClient.instance().IUIAutomation


def _cache_request(ia: Any) -> Any:
    request = ia.CreateCacheRequest()
    for prop in _CACHED:
        request.AddProperty(prop)
    return request


def clip_rect(rect: Rect, bounds: Rect) -> Rect | None:
    left, top = max(rect[0], bounds[0]), max(rect[1], bounds[1])
    right, bottom = min(rect[2], bounds[2]), min(rect[3], bounds[3])
    return (left, top, right, bottom) if right - left > 2 and bottom - top > 2 else None


def _read(el: Any) -> dict[str, Any]:
    r = el.CachedBoundingRectangle
    ctype = CONTROL_TYPES.get(int(el.CachedControlType), "Custom")
    item: dict[str, Any] = {
        "name": (el.CachedName or "").strip()[:120],
        "type": ctype,
        "automation_id": (el.CachedAutomationId or "").strip()[:60],
        "rect": (int(r.left), int(r.top), int(r.right), int(r.bottom)),
        "enabled": bool(el.CachedIsEnabled),
    }
    if ctype in {"Button", "MenuItem", "SplitButton", "CheckBox"} and el.CachedAcceleratorKey:
        item["shortcut"] = el.CachedAcceleratorKey[:30]
    if ctype in {"Edit", "ComboBox", "Document", "Spinner"}:
        if el.CachedIsPassword:
            item["password"] = True
        else:
            value = el.GetCachedPropertyValue(_P_VALUE)
            if isinstance(value, str) and value:
                item["value"] = value[:200]
    elif ctype == "CheckBox":
        toggle = el.GetCachedPropertyValue(_P_TOGGLE)
        if isinstance(toggle, int):
            item["checked"] = toggle == 1
    elif ctype in {"RadioButton", "TabItem", "ListItem"}:
        if el.GetCachedPropertyValue(_P_SELECTED) is True:
            item["selected"] = True
    return item


def infer_label(field_rect: Rect, texts: list[dict[str, Any]]) -> str:
    """Legacy forms expose nameless inputs: use the caption printed on the left or just above."""
    left, top, right, bottom = field_rect
    mid = (top + bottom) / 2
    best, best_dist = "", 1e9
    for text in texts:
        tl, tt, tr, tb = text["rect"]
        if tr <= left + 6 and tt - 6 <= mid <= tb + 6:
            dist, limit = float(left - tr), 260
        elif tb <= top + 6 and tl < right and tr > left:
            dist, limit = (top - tb) * 3 + abs(tl - left) * 0.2, 90
        else:
            continue
        if dist < best_dist and dist <= limit:
            best, best_dist = text["name"], dist
    return best.strip().rstrip(":*").strip()


def _web_parts(ia: Any, root: Any, hwnd: int) -> list[Any]:
    """WhatsApp, Teams and the new Outlook are a web page inside a WinUI frame, and that frame contains itself: from the top
    Windows lists every control dozens of times (5,323 instead of 68, in 11 seconds). From the page it takes 0.1."""
    if win32.window_class(hwnd) != "WinUIDesktopWin32WindowClass":
        return []
    pages = win32.child_windows(hwnd, "Chrome_WidgetWin_")
    if not pages:
        return []
    title_bar = root.FindFirst(_CHILDREN, ia.CreatePropertyCondition(_P_CONTROL_TYPE, 50037))
    return [ia.ElementFromHandle(page) for page in pages] + ([title_bar] if title_bar else [])


def collect_window(hwnd: int, screen: Rect, include_text: bool = False) -> list[dict[str, Any]]:
    """Visible controls of one window, with rects clipped to what is really on screen."""
    if auto is None or not hwnd:
        return []
    win_rect = win32.window_rect(hwnd)
    bounds = clip_rect(win_rect, screen) if win_rect else None
    if win_rect is None or bounds is None:
        return []
    is_browser = win32.is_browser_hwnd(hwnd)
    inside_page = False
    raw: list[dict[str, Any]] = []

    with auto.UIAutomationInitializerInThread():
        ia = _ia()
        root = ia.ElementFromHandle(hwnd)
        if is_browser:
            doc = root.FindFirst(_DESCENDANTS, ia.CreatePropertyCondition(_P_CONTROL_TYPE, 50030))
            if doc:
                r = doc.CurrentBoundingRectangle
                page = clip_rect((r.left, r.top, r.right, r.bottom), bounds)
                if page:
                    root, bounds, inside_page = doc, page, True

        visible = ia.CreatePropertyCondition(_P_OFFSCREEN, False)
        seen: set[tuple[Any, ...]] = set()
        for part in _web_parts(ia, root, hwnd) or [root]:
            found = part.FindAllBuildCache(_DESCENDANTS, visible, _cache_request(ia))
            for i in range(found.Length):
                try:
                    el = _read(found.GetElement(i))
                except Exception:
                    continue
                key = (el["type"], el["name"], tuple(el["rect"]), el["automation_id"])
                if key not in seen:
                    seen.add(key)
                    raw.append(el)

    texts = [e for e in raw if e["type"] == "Text" and e["name"]]
    out: list[dict[str, Any]] = []
    for el in raw:
        interactive = el["type"] in INTERACTIVE_TYPES or (el["type"] == "Document" and not is_browser)
        if not interactive and not (include_text and el["name"]):
            continue
        rect = clip_rect(el["rect"], bounds)
        if rect is None:
            continue
        if not el["name"] and el["type"] in {"Edit", "ComboBox", "Document", "CheckBox"}:
            el["name"] = (
                infer_label(el["rect"], texts)
                or ("" if el["automation_id"].isdigit() else el["automation_id"])  # digits are just a window handle
                or ("(password field)" if el.get("password") else f"({el['type']})")
            )
        if not el["name"]:
            continue
        el.update(
            rect=list(rect),
            x_px=(rect[0] + rect[2]) // 2,
            y_px=(rect[1] + rect[3]) // 2,
            interactive=interactive,
            hwnd=hwnd,
            in_browser_chrome=is_browser and not inside_page and rect[1] - win_rect[1] <= 135,
        )
        out.append(el)
    return out


def _single(getter: str, *args: Any) -> dict[str, Any] | None:
    if auto is None or not win32.IS_WINDOWS:
        return None
    try:
        with auto.UIAutomationInitializerInThread():
            ia = _ia()
            item = _read(getattr(ia, getter)(*args, _cache_request(ia)))
            item["rect"] = list(item["rect"])
            return item
    except Exception:
        return None


def element_at(px: int, py: int) -> dict[str, Any] | None:
    """Control that would receive a click at the pixel."""
    if not win32.IS_WINDOWS:
        return None
    from ctypes import wintypes

    return _single("ElementFromPointBuildCache", wintypes.POINT(int(px), int(py)))


def focused_element() -> dict[str, Any] | None:
    return _single("GetFocusedElementBuildCache")


def select_text(hwnd: int, text: str, occurrence: int = 1) -> dict[str, Any]:
    """Selects an exact piece of text in any app that exposes its text (editors, notes, browsers, ERPs)."""
    if auto is None or not hwnd:
        return {"status": "error", "error": "Text selection is not available."}
    with auto.UIAutomationInitializerInThread():
        ia = _ia()
        core = auto.uiautomation._AutomationClient.instance().UIAutomationCore
        root = ia.ElementFromHandle(hwnd)
        has_text = ia.CreatePropertyCondition(30040, True)  # IsTextPatternAvailable
        candidates = [ia.GetFocusedElement()]
        found = root.FindAll(_DESCENDANTS, has_text)
        candidates += [found.GetElement(i) for i in range(min(found.Length, 12))]
        readable = False
        for element in candidates:
            pattern = element.GetCurrentPattern(10014)
            if not pattern:
                continue
            readable = True
            pattern = pattern.QueryInterface(core.IUIAutomationTextPattern)
            area = pattern.DocumentRange
            hit = None
            for _ in range(max(1, occurrence)):
                hit = area.FindText(text, False, True)
                if not hit:
                    break
                area.MoveEndpointByRange(0, hit, 1)  # continue the search after this hit
            if not hit:
                continue
            element.SetFocus()
            hit.Select()
            hit.ScrollIntoView(True)
            chosen = pattern.GetSelection()
            selected = chosen.GetElement(0).GetText(300) if chosen and chosen.Length else ""
            ok = norm_text(selected) == norm_text(text)
            return {"status": "ok" if ok else "error", "selected_text": selected, "selection_confirmed": ok}
        for control in win32.edit_controls(hwnd):
            chosen_text = win32.select_in_edit(control, text, max(1, occurrence))
            if chosen_text is None:
                readable = True
                continue
            ia.ElementFromHandle(control).SetFocus()
            ok = norm_text(chosen_text) == norm_text(text)
            return {"status": "ok" if ok else "error", "selected_text": chosen_text, "selection_confirmed": ok}
    if not readable:
        return {"status": "error", "error": "This app does not expose its text: select it by dragging or with the keyboard."}
    return {"status": "not_found", "message": f"'{text[:60]}' was not found in this window."}


if win32.IS_MAC:
    from backend.tools.mac import controls as _mac

    auto = _mac  # tells the rest of the program that controls can be read
    collect_window, element_at, focused_element, select_text = _mac.collect_window, _mac.element_at, _mac.focused_element, _mac.select_text
