"""Reads the controls of a window through the Accessibility API, in the same form as `uia` does on Windows."""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

import objc
from ApplicationServices import (
    AXIsProcessTrusted,
    AXIsProcessTrustedWithOptions,
    AXUIElementCopyAttributeValue,
    AXUIElementCopyElementAtPosition,
    AXUIElementCopyMultipleAttributeValues,
    AXUIElementCreateApplication,
    AXUIElementCreateSystemWide,
    AXUIElementGetPid,
    AXUIElementPerformAction,
    AXUIElementSetAttributeValue,
    AXUIElementSetMessagingTimeout,
    AXValueCreate,
    AXValueGetType,
    AXValueGetValue,
    kAXTrustedCheckOptionPrompt,
)

Rect = tuple[int, int, int, int]
_RECT, _RANGE, _ERROR = 3, 4, 5  # kAXValueCGRectType, kAXValueCFRangeType, kAXValueAXErrorType
_NO_ANSWER_YET = -25204  # kAXErrorCannotComplete

_functions: dict[str, Any] = {}
objc.loadBundleFunctions(
    objc.loadBundle(
        "HIServices", {}, "/System/Library/Frameworks/ApplicationServices.framework/Frameworks/HIServices.framework", scan_classes=False
    ),
    _functions,
    [("_AXUIElementGetWindow", b"i^{__AXUIElement=}o^I")],
)

ROLES: dict[str, str] = {
    "AXButton": "Button", "AXMenuButton": "Button", "AXDisclosureTriangle": "Button", "AXCheckBox": "CheckBox",
    "AXRadioButton": "RadioButton", "AXPopUpButton": "ComboBox", "AXComboBox": "ComboBox", "AXTextField": "Edit",
    "AXTextArea": "Edit", "AXLink": "Hyperlink", "AXMenuItem": "MenuItem", "AXMenuBarItem": "MenuItem", "AXStaticText": "Text",
    "AXHeading": "Text", "AXImage": "Image", "AXRow": "DataItem", "AXSlider": "Slider", "AXIncrementor": "Spinner",
    "AXWebArea": "Document", "AXWindow": "Window", "AXSheet": "Window", "AXDockItem": "Button", "AXColorWell": "Button",
    "AXList": "List", "AXGroup": "Group", "AXToolbar": "ToolBar", "AXProgressIndicator": "ProgressBar", "AXScrollBar": "ScrollBar",
    "AXTabGroup": "Tab", "AXOutline": "Tree", "AXTable": "Table",
}  # fmt: skip
_TITLE_BAR = {
    "AXCloseButton": ("Close", "close"), "AXMinimizeButton": ("Minimize", "minimize"), "AXZoomButton": ("Zoom", "maximize"),
    "AXFullScreenButton": ("Full screen", "maximize"),
}  # fmt: skip
_READ = [
    "AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXIdentifier", "AXFrame", "AXEnabled", "AXSelected",
    "AXPlaceholderValue", "AXHelp",
]  # fmt: skip
_LEAVES = {"AXStaticText", "AXButton", "AXCheckBox", "AXTextField", "AXTextArea", "AXImage", "AXSlider", "AXScrollBar", "AXPopUpButton"}
MAX_CONTROLS, MAX_SECONDS = 4000, 2.5

_everywhere = AXUIElementCreateSystemWide()
AXUIElementSetMessagingTimeout(_everywhere, 1.5)  # a frozen program must not freeze us
_woken: set[int] = set()
_asked: dict[int, float] = {}


def allowed() -> bool:
    return bool(AXIsProcessTrusted())


def ask() -> None:
    AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})


# ------------------------------------------------------------------ single values


def get(element: Any, name: str) -> Any:
    error, value = AXUIElementCopyAttributeValue(element, name, None)
    return value if error == 0 else None


def children(element: Any, name: str = "AXChildren") -> list[Any]:
    return list(get(element, name) or [])


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        kind = AXValueGetType(value)
    except (TypeError, ValueError):
        return value
    if kind == _RECT:
        r = AXValueGetValue(value, _RECT, None)[1]
        return round(r.origin.x), round(r.origin.y), round(r.origin.x + r.size.width), round(r.origin.y + r.size.height)
    return None if kind == _ERROR else value


def read_many(element: Any, names: list[str]) -> dict[str, Any]:
    error, values = AXUIElementCopyMultipleAttributeValues(element, names, 0, None)
    return dict(zip(names, (_plain(v) for v in values), strict=True)) if error == 0 and values else {}


def frame(element: Any) -> Rect | None:
    found = _plain(get(element, "AXFrame"))
    return found if isinstance(found, tuple) else None


def application(pid: int) -> Any:
    return AXUIElementCreateApplication(pid)


def pid_of(element: Any) -> int:
    error, pid = AXUIElementGetPid(element, None)
    return int(pid) if error == 0 else 0


def window_id(element: Any) -> int:
    """The number the rest of macOS gives to this window."""
    error, number = _functions["_AXUIElementGetWindow"](element, None)
    return int(number) if error == 0 else 0


def window_element(pid: int, number: int) -> Any:
    app = application(pid)
    for window in children(app, "AXWindows"):
        if window_id(window) == number:
            return window
    focused = get(app, "AXFocusedWindow")
    return focused if focused is not None and window_id(focused) == number else None


def focused_window(pid: int) -> Any:
    app = application(pid)
    return get(app, "AXFocusedWindow") or get(app, "AXMainWindow")


def front_pid() -> int:
    app = get(_everywhere, "AXFocusedApplication")
    return pid_of(app) if app is not None else 0


def act(element: Any, action: str = "AXPress") -> bool:
    # A command that opens a dialog answers only when the dialog closes: "no answer in time" is a yes
    return AXUIElementPerformAction(element, action) in (0, _NO_ANSWER_YET)


def put(element: Any, name: str, value: Any) -> bool:
    return AXUIElementSetAttributeValue(element, name, value) == 0


# ------------------------------------------------------------------ controls


def ask_for_content(pid: int, is_browser: bool) -> bool:
    """Chrome and the programs made with it describe their content only to those who ask, and Chrome waits two seconds before
    believing it. True when this program is one of them."""
    if pid not in _asked:
        app = application(pid)
        yes = put(app, "AXManualAccessibility", True)
        if is_browser:
            put(app, "AXEnhancedUserInterface", True)
            yes = True  # whatever it answers
        _asked[pid] = time.monotonic() if yes else 0.0
    return _asked[pid] > 0


def wake(pid: int, is_browser: bool, window: Any) -> None:
    """Waits for that content, once for each program."""
    if pid in _woken or not ask_for_content(pid, is_browser):
        return
    _woken.add(pid)
    while time.monotonic() - _asked[pid] < 5:
        page = first(window, "AXWebArea") if window is not None else None
        if page is not None and children(page):
            return
        time.sleep(0.15)


def _text(value: Any) -> str:
    return " ".join(str(value).replace("‎", "").replace("‏", "").split()) if isinstance(value, str) else ""


def describe(got: dict[str, Any]) -> dict[str, Any]:
    role, sub = str(got.get("AXRole") or ""), str(got.get("AXSubrole") or "")
    kind = ROLES.get(role, "Custom")
    value = got.get("AXValue")
    name = _text(got.get("AXTitle")) or _text(got.get("AXDescription"))
    identifier = _text(got.get("AXIdentifier"))
    if sub in _TITLE_BAR:
        name, identifier = name or _TITLE_BAR[sub][0], _TITLE_BAR[sub][1]
    if sub == "AXTabButton":
        kind = "TabItem"
    elif sub == "AXOutlineRow":
        kind = "TreeItem"
    if kind == "Text":
        name = _text(value) or name
    elif kind in {"Edit", "ComboBox"}:
        name = name or _text(got.get("AXPlaceholderValue"))
    if not name and kind in {"Button", "CheckBox", "ComboBox", "Edit", "Image", "RadioButton"}:
        name = _text(got.get("AXHelp"))
    item: dict[str, Any] = {
        "name": name[:120], "type": kind, "automation_id": identifier[:60], "rect": got.get("AXFrame") or (0, 0, 0, 0),
        "enabled": got.get("AXEnabled") is not False,
    }  # fmt: skip
    if kind in {"Edit", "ComboBox"}:
        if sub == "AXSecureTextField":
            item["password"] = True
        elif isinstance(value, str) and value:
            item["value"] = value[:200]
    elif kind == "CheckBox":
        item["checked"] = value == 1
    elif (kind in {"RadioButton", "TabItem"} and value == 1) or (kind in {"DataItem", "TreeItem"} and got.get("AXSelected")):
        item["selected"] = True
    return item


def _row_text(row: Any, depth: int = 0) -> list[str]:
    out: list[str] = []
    for part in children(row)[:12]:
        got = read_many(part, ["AXRole", "AXValue", "AXTitle", "AXDescription"])
        text = _text(got.get("AXValue")) or _text(got.get("AXTitle")) or _text(got.get("AXDescription"))
        if text and got.get("AXRole") != "AXImage":
            out.append(text)
        elif depth < 3:
            out += _row_text(part, depth + 1)
    return out


def walk(root: Any, bounds: Rect | None) -> Iterator[dict[str, Any]]:
    """Everything inside, from the top. What lies entirely outside the bounds is skipped with all it contains."""
    until, seen = time.monotonic() + MAX_SECONDS, 0
    queue: list[tuple[Any, bool]] = [(c, False) for c in reversed(children(root))]
    while queue and seen < MAX_CONTROLS and time.monotonic() < until:
        element, in_row = queue.pop()
        got = read_many(element, _READ)
        if not got:
            continue
        seen += 1
        role, box = got.get("AXRole"), got.get("AXFrame")
        if bounds and isinstance(box, tuple) and box[2] > box[0] and box[3] > box[1]:
            if box[0] >= bounds[2] or box[2] <= bounds[0] or box[1] >= bounds[3] or box[3] <= bounds[1]:
                continue
        item = describe(got)
        if role == "AXRow":
            item["name"] = item["name"] or " | ".join(_row_text(element))[:120]
            in_row = True
        elif in_row and item["type"] == "Edit":  # the name of a file in a list is written in a field
            item.update(type="Text", name=item.get("value") or item["name"])
        yield item
        if role in _LEAVES:
            continue
        inside = children(element, "AXVisibleRows") if role in {"AXTable", "AXOutline"} else []
        queue += [(c, in_row) for c in reversed(inside or children(element))]


def first(root: Any, role: str, limit: int = 400) -> Any:
    """The nearest element with that role."""
    level = [root]
    while level and limit > 0:
        below: list[Any] = []
        for element in level:
            limit -= 1
            if get(element, "AXRole") == role:
                return element
            below += children(element)
        level = below
    return None


def at(x: int, y: int) -> Any:
    error, element = AXUIElementCopyElementAtPosition(_everywhere, float(x), float(y), None)
    return element if error == 0 else None


def element_at(x: int, y: int, interactive: set[str]) -> dict[str, Any] | None:
    element, innermost = at(x, y), None
    for _ in range(4):  # the text of a button is an element of its own
        if element is None:
            break
        item = describe(read_many(element, _READ))
        item["rect"] = list(item["rect"])
        if item["type"] in interactive:
            return item
        innermost = innermost or item
        element = get(element, "AXParent")
    return innermost


def focused() -> Any:
    found = get(_everywhere, "AXFocusedUIElement")
    if found is None and (pid := front_pid()):
        found = get(application(pid), "AXFocusedUIElement")
    return found


def focused_element() -> dict[str, Any] | None:
    element = focused()
    if element is None:
        return None
    item = describe(read_many(element, _READ))
    item["rect"] = list(item["rect"])
    return item


# ------------------------------------------------------------------ text


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def select_text(window: Any, text: str, occurrence: int = 1) -> dict[str, Any]:
    fields = [focused()]
    queue, seen = [window] if window is not None else [], 0
    while queue and seen < 600:
        element = queue.pop(0)
        seen += 1
        if get(element, "AXRole") in {"AXTextArea", "AXTextField"}:
            fields.append(element)
        queue += children(element)
    readable = False
    for field in fields:
        content = get(field, "AXValue") if field is not None else None
        if not isinstance(content, str) or get(field, "AXSelectedTextRange") is None:
            continue
        readable = True
        start = -1
        for _ in range(occurrence):
            start = content.lower().find(text.lower(), start + 1)
            if start < 0:
                break
        if start < 0:
            continue
        put(field, "AXFocused", True)
        put(field, "AXSelectedTextRange", AXValueCreate(_RANGE, (_units(content[:start]), _units(content[start : start + len(text)]))))
        chosen = str(get(field, "AXSelectedText") or "")
        ok = chosen.casefold() == text.casefold()
        return {"status": "ok" if ok else "error", "selected_text": chosen, "selection_confirmed": ok}
    if not readable:
        return {"status": "error", "error": "This app does not expose its text: select it by dragging or with the keyboard."}
    return {"status": "not_found", "message": f"'{text[:60]}' was not found in this window."}
