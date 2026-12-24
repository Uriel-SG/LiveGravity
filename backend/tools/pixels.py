"""Reads windows that are only a picture: Remote Desktop, Citrix, custom-drawn legacy ERPs.

There UI Automation finds nothing, so the controls are rebuilt from the pixels: texts with the OCR built
into Windows (local, 0.1-0.4 s, no data leaves the PC), fields, buttons and checkboxes from their shape.
The result has the same format as uia.collect_window, so every other tool works unchanged.
"""

from __future__ import annotations

import asyncio
import re
import threading
from typing import Any

import cv2
import numpy as np

from backend.tools import win32
from backend.tools.uia import clip_rect, infer_label, norm_text

try:
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.security.cryptography import CryptographicBuffer
except Exception:  # not on Windows, or the optional packages are missing
    OcrEngine = None  # type: ignore[assignment,misc]

REMOTE_PROCESSES = {
    "mstsc.exe", "msrdc.exe", "wfica32.exe", "cdviewer.exe", "vmware-view.exe", "vmconnect.exe", "anydesk.exe",
    "teamviewer.exe", "rustdesk.exe", "parallelsclient.exe", "2xclient.exe",
}  # fmt: skip

Rect = tuple[int, int, int, int]
_engine: Any = None
_engine_lock = threading.Lock()


def available() -> bool:
    return win32.IS_MAC or OcrEngine is not None and _get_engine() is not None


def _get_engine() -> Any:
    """OCR in the languages of the user's Windows profile."""
    global _engine
    with _engine_lock:
        if _engine is None and OcrEngine is not None:
            _engine = OcrEngine.try_create_from_user_profile_languages()
            if _engine is None:
                tags = [lang.language_tag for lang in OcrEngine.available_recognizer_languages]
                _engine = OcrEngine.try_create_from_language(Language(tags[0])) if tags else None
        return _engine


# ------------------------------------------------------------------ text


def _fix_code(token: str) -> str:
    """OCR confuses O/0 and I/1. Inside codes and numbers only digits make sense."""
    match = re.fullmatch(r"([A-Za-z]{1,4}-|\(?[FM])([0-9OoIlSB|]{2,}\)?(?:[x×][0-9OoIl]+)?[.,;:?]?)", token)
    if match and match.group(1) == "M" and not any(c.isdigit() for c in token):
        return token  # "MIO" is a word; "MIOx50" is a thread size
    prefix, body = (match.group(1), match.group(2)) if match else ("", token)
    digits = sum(c.isdigit() for c in body)
    if not match and not (digits and re.fullmatch(r"[0-9OoIl|.,/]+", body)):
        return token
    return prefix + body.translate(str.maketrans("OoIl|SB", "0011158"))


def fold(text: str) -> str:
    """Comparison form that ignores spaces and the characters OCR mixes up."""
    return re.sub(r"\s+", "", norm_text(text)).translate(str.maketrans("oil|b", "01118"))


def read_words(rgb: np.ndarray, scale: float = 2.0) -> list[dict[str, Any]]:
    """Words with their box, in the pixels of the given image."""
    engine = _get_engine()
    if engine is None:
        return []
    height, width = rgb.shape[:2]
    scale = min(scale, OcrEngine.max_image_dimension / max(width, height))
    big = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    bgra = cv2.cvtColor(big, cv2.COLOR_RGB2BGRA)

    async def run() -> Any:
        data = CryptographicBuffer.create_from_byte_array(bgra.tobytes())
        bitmap = SoftwareBitmap.create_copy_from_buffer(data, BitmapPixelFormat.BGRA8, big.shape[1], big.shape[0])
        return await engine.recognize_async(bitmap)

    words: list[dict[str, Any]] = []
    for line in asyncio.run(run()).lines:
        for word in line.words:
            box = word.bounding_rect
            words.append(
                {
                    "text": _fix_code(word.text),
                    "rect": (
                        round(box.x / scale),
                        round(box.y / scale),
                        round((box.x + box.width) / scale),
                        round((box.y + box.height) / scale),
                    ),
                }
            )
    return words


def group_phrases(words: list[dict[str, Any]], walls: list[Rect] | None = None) -> list[dict[str, Any]]:
    """Joins neighbouring words. A wide gap or the border of a control starts a new phrase (table columns)."""

    def owner(rect: Rect) -> int:
        cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
        for i, (left, top, right, bottom) in enumerate(walls or []):
            if left <= cx <= right and top <= cy <= bottom:
                return i
        return -1

    phrases: list[dict[str, Any]] = []
    for word in sorted(words, key=lambda w: (w["rect"][1] + w["rect"][3], w["rect"][0])):
        left, top, right, bottom = word["rect"]
        height, middle = bottom - top, (top + bottom) / 2
        word_owner = owner(word["rect"])
        best = None
        for phrase in phrases:
            pl, pt, pr, pb = phrase["rect"]
            if phrase["owner"] != word_owner or abs((pt + pb) / 2 - middle) > max(height, pb - pt) * 0.45:
                continue
            gap = max(left - pr, pl - right)
            if gap <= max(7, max(height, pb - pt, 13) * 0.55) and (best is None or gap < best[0]):
                best = (gap, phrase)
        if best is None:
            phrases.append({"words": [word], "rect": word["rect"], "owner": word_owner})
        else:
            phrase = best[1]
            phrase["words"].append(word)
            pl, pt, pr, pb = phrase["rect"]
            phrase["rect"] = (min(pl, left), min(pt, top), max(pr, right), max(pb, bottom))
    for phrase in phrases:
        phrase["text"] = " ".join(w["text"] for w in sorted(phrase.pop("words"), key=lambda w: w["rect"][0]))
    return phrases


# ------------------------------------------------------------------ shapes


def _boxes(rgb: np.ndarray) -> list[Rect]:
    """Axis-aligned rectangles the size of a field, a button or a checkbox."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    found: list[Rect] = []
    edges = cv2.Canny(gray, 12, 40)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    layers = [edges]
    for level in (250, 236):  # plain light fields without a visible border
        layers.append(cv2.inRange(gray, level, 255))
    for layer in layers:
        contours, _ = cv2.findContours(layer, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            small = 11 <= w <= 24 and 11 <= h <= 24 and 0.8 <= w / h <= 1.25
            wide = 34 <= w <= 1400 and 17 <= h <= 60 and w > h * 1.15
            if (small or wide) and cv2.contourArea(contour) >= w * h * (0.62 if small else 0.8):
                found.append((x, y, x + w, y + h))
    # The same control is found several times (outer/inner border): keep one box each
    found.sort(key=lambda r: (r[2] - r[0]) * (r[3] - r[1]), reverse=True)
    unique: list[Rect] = []
    for rect in found:
        if not any(all(abs(a - b) <= 7 for a, b in zip(rect, other, strict=True)) for other in unique):
            unique.append(rect)
    return unique


def _classify(gray: np.ndarray, rect: Rect, inside: list[dict[str, Any]]) -> str:
    left, top, right, bottom = rect
    core = gray[top + 3 : bottom - 3, left + 3 : right - 3]
    if core.size == 0:
        return ""
    background = float(np.median(core))
    ring = np.concatenate(
        [gray[max(0, top - 5) : max(1, top - 2), left:right].ravel(), gray[bottom + 2 : bottom + 5, left:right].ravel()]
    )
    outside = float(np.median(ring)) if ring.size else background
    if not inside:
        flat = float((np.abs(core.astype(np.int16) - background) < 12).mean())
        return "Edit" if background >= 225 and flat > 0.97 and background - outside > 4 else ""
    text = inside[0]["rect"]
    margin_left, margin_right = text[0] - left, right - text[2]
    centred = len(inside) == 1 and margin_left > 5 and abs(margin_left - margin_right) <= max(8, (right - left) * 0.12)
    if centred:
        return "Button"
    return "Edit" if background >= 225 and margin_left <= 14 and margin_right > margin_left else ""


# ------------------------------------------------------------------ window


def is_picture_only(hwnd: int, controls: list[dict[str, Any]]) -> bool:
    """True for remote sessions and for windows that expose nothing but their title bar."""
    if win32.process_name(hwnd) in REMOTE_PROCESSES:
        return True
    rect = win32.window_rect(hwnd)
    if rect is None or (rect[2] - rect[0]) * (rect[3] - rect[1]) < 60_000:
        return False
    if win32.IS_MAC:  # title bars are thinner there, and the menu bar is not in the window
        frame = {"menubar", "close", "minimize", "maximize"}
        return not any(c["interactive"] and c.get("automation_id") not in frame for c in controls)
    return not any(c["interactive"] and c["rect"][1] - rect[1] > 60 for c in controls)


def collect_image(rgb: np.ndarray, origin: tuple[int, int] = (0, 0)) -> list[dict[str, Any]]:
    """Controls and texts of an image, in reading order."""
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    words = read_words(rgb)
    boxes = _boxes(rgb)
    small = [b for b in boxes if b[2] - b[0] <= 24]
    wide = [b for b in boxes if b[2] - b[0] > 24]

    def inside(rect: Rect) -> list[dict[str, Any]]:
        return [
            p
            for p in rough
            if rect[0] - 2 <= p["rect"][0] and p["rect"][2] <= rect[2] + 2 and rect[1] - 3 <= p["rect"][1] and p["rect"][3] <= rect[3] + 3
        ]

    rough = group_phrases(words, wide)
    controls: list[dict[str, Any]] = []
    for rect in wide:
        content = sorted(inside(rect), key=lambda p: p["rect"][0])
        kind = _classify(gray, rect, content)
        if rect[2] - rect[0] > rgb.shape[1] * 0.75:
            continue  # a status bar or a table row, not a field
        if kind and not any(clip_rect(rect, c["rect"]) for c in controls):
            text = " ".join(p["text"] for p in content)
            controls.append({"type": kind, "rect": rect, "text": text})

    used = [c["rect"] for c in controls]
    texts = [p for p in rough if not any(clip_rect(p["rect"], r) for r in used)]
    labels = [{"name": p["text"], "rect": p["rect"]} for p in texts]

    out: list[dict[str, Any]] = []
    for control in controls:
        if control["type"] == "Button":
            out.append({"type": "Button", "name": control["text"], "rect": control["rect"]})
        else:
            label = infer_label(control["rect"], labels) or "(field)"
            out.append({"type": "Edit", "name": label, "rect": control["rect"], "value": control["text"]})
    letters = [w["rect"] for w in words if len(w["text"]) > 1]
    for rect in small:
        if any(clip_rect(rect, r) for r in letters):
            continue  # round letters look like tiny boxes
        middle = (rect[1] + rect[3]) / 2
        captions = [t for t in texts if 0 <= t["rect"][0] - rect[2] <= 16 and t["rect"][1] - 4 <= middle <= t["rect"][3] + 4]
        if not captions:
            continue
        caption = min(captions, key=lambda t: t["rect"][0])
        core = gray[rect[1] + 3 : rect[3] - 3, rect[0] + 3 : rect[2] - 3]
        marked = core.size > 0 and float((core < 130).mean()) > 0.08
        out.append({"type": "CheckBox", "name": caption["text"], "rect": rect, "checked": marked})
        texts.remove(caption)
    out += [{"type": "Text", "name": t["text"], "rect": t["rect"]} for t in texts]

    ox, oy = origin
    for el in out:
        left, top, right, bottom = el["rect"]
        el.update(
            rect=[left + ox, top + oy, right + ox, bottom + oy],
            x_px=(left + right) // 2 + ox,
            y_px=(top + bottom) // 2 + oy,
            automation_id="",
            enabled=True,
            interactive=True,  # a row or a tab is just text here, and it can be clicked
            source="pixels",
        )
    out.sort(key=lambda e: (e["rect"][1] // 12, e["rect"][0]))
    return out


_AS_DIGIT = {"O": "0", "o": "0", "Q": "0", "I": "1", "l": "1", "i": "1", "|": "1", "S": "5", "s": "5", "B": "8", "Z": "2"}
_AS_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z"}


def _shape(text: str) -> str:
    return "".join("9" if c.isdigit() else "A" if c.isalpha() else c for c in text)


def repair_columns(elements: list[dict[str, Any]]) -> None:
    """Codes in a table column share one shape: next to C002 and C003, 'cool' can only be C001."""
    texts = [e for e in elements if e["type"] == "Text"]
    for el in texts:
        column = [t for t in texts if t is not el and abs(t["rect"][0] - el["rect"][0]) <= 7]
        shapes = [_shape(t["name"]) for t in column if any(c.isdigit() for c in t["name"]) and " " not in t["name"]]
        if len(shapes) < 3:
            continue
        shape = max(set(shapes), key=shapes.count)
        if shapes.count(shape) < len(shapes) * 0.6 or len(shape) != len(el["name"]) or _shape(el["name"]) == shape:
            continue
        fixed = [
            _AS_DIGIT.get(c, c) if kind == "9" else _AS_LETTER.get(c, c) if kind == "A" else c
            for c, kind in zip(el["name"], shape, strict=True)
        ]
        candidate = "".join(fixed)
        if _shape(candidate) == shape:
            el["name"] = candidate.upper()


def add_rows(elements: list[dict[str, Any]]) -> None:
    """Gives every text the whole line it belongs to: 'C002' alone does not say who that customer is."""
    texts = [e for e in elements if e["type"] == "Text"]
    for el in texts:
        line = [t for t in texts if abs(t["y_px"] - el["y_px"]) <= 7]
        if len(line) > 1:
            el["row"] = " | ".join(t["name"] for t in sorted(line, key=lambda t: t["rect"][0]))


def _window_image(hwnd: int, screen: Rect) -> tuple[np.ndarray, Rect] | None:
    from backend.tools import desktop

    rect = win32.client_rect(hwnd)
    area = clip_rect(rect, screen) if rect else None
    frame = desktop.grab_screen() if area else None
    if frame is None or area is None:
        return None
    return np.asarray(frame)[area[1] : area[3], area[0] : area[2]], area


def snapshot(hwnd: int, screen: Rect) -> tuple[np.ndarray, Rect] | None:
    """Copy of a window to be read later: taking it is quick, reading it takes 0.3 s."""
    captured = _window_image(hwnd, screen)
    return (captured[0].copy(), captured[1]) if captured else None


def collect_window(hwnd: int, screen: Rect) -> list[dict[str, Any]]:
    captured = _window_image(hwnd, screen)
    return read_snapshot(captured, hwnd) if captured else []


def read_snapshot(captured: tuple[np.ndarray, Rect], hwnd: int) -> list[dict[str, Any]]:
    rgb, area = captured
    controls = collect_image(rgb, (area[0], area[1]))
    repair_columns(controls)
    add_rows(controls)
    for control in controls:
        control["hwnd"] = hwnd
        control["in_browser_chrome"] = False
    return controls


def read_text(rgb: np.ndarray, area: Rect | None = None) -> str:
    """Plain text of a region, e.g. the content of a field after typing."""
    if area is not None:
        left, top, right, bottom = area
        rgb = rgb[max(0, top) : bottom, max(0, left) : right]
    if rgb.size == 0:
        return ""
    padded = cv2.copyMakeBorder(rgb, 14, 14, 14, 14, cv2.BORDER_REPLICATE)
    return " ".join(p["text"] for p in sorted(group_phrases(read_words(padded, 3.0)), key=lambda p: (p["rect"][1] // 12, p["rect"][0])))


def as_table(elements: list[dict[str, Any]]) -> list[str]:
    """Screen as lines of text, cells separated by ' | ': exact data for the model to read."""
    rows: list[list[dict[str, Any]]] = []
    for el in sorted(elements, key=lambda e: e["y_px"]):
        height = el["rect"][3] - el["rect"][1]
        if rows and abs(rows[-1][0]["y_px"] - el["y_px"]) <= max(7, min(height, 24) * 0.4):
            rows[-1].append(el)
        else:
            rows.append([el])
    lines = []
    for row in rows:
        cells = []
        for el in sorted(row, key=lambda e: e["rect"][0]):
            if el["type"] == "Edit":
                cells.append(f"[{el['name']} = {el.get('value') or 'empty'}]")
            elif el["type"] == "CheckBox":
                cells.append(f"[{'x' if el['checked'] else ' '}] {el['name']}")
            elif el["type"] == "Button":
                cells.append(f"<{el['name']}>")
            else:
                cells.append(el["name"])
        lines.append(" | ".join(cells))
    return lines


if win32.IS_MAC:
    from backend.tools.mac.ocr import REMOTE_PROCESSES
    from backend.tools.mac.ocr import read_words as _mac_words

    def read_words(rgb: np.ndarray, scale: float = 2.0) -> list[dict[str, Any]]:
        return [{**w, "text": _fix_code(w["text"])} for w in _mac_words(rgb, scale)]
