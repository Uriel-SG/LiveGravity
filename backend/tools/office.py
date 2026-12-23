"""Microsoft Word through its object model: exact targets, one-step undo and a read-back of every change.

Driving Word with shortcuts is unreliable because they change with the interface language: in Italian
Word Ctrl+B saves the file and Ctrl+S underlines. Here a paragraph is addressed as a paragraph.
"""

from __future__ import annotations

import contextlib
import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from backend.tools import win32
from backend.tools.uia import norm_text

MAX_LISTED = 80
MAX_COMPARED = 250
_MIXED = 9999999  # wdUndefined: the range contains both values

_ALIGN = {"left": 0, "center": 1, "right": 2, "justify": 3}
_ALIGN_WORDS = {"sinistra": "left", "centro": "center", "centrato": "center", "destra": "right", "giustificato": "justify"}
# Built-in style ids work in every language, names do not.
_STYLES = {
    "normal": -1, "normale": -1, "heading 1": -2, "titolo 1": -2, "heading 2": -3, "titolo 2": -3,
    "heading 3": -4, "titolo 3": -4, "title": -63, "titolo": -63, "subtitle": -75, "sottotitolo": -75,
}  # fmt: skip
_COLORS = {
    "black": "000000", "nero": "000000", "white": "FFFFFF", "bianco": "FFFFFF", "red": "C00000", "rosso": "C00000",
    "blue": "1F4E9E", "blu": "1F4E9E", "green": "2E7D32", "verde": "2E7D32", "grey": "7F7F7F", "gray": "7F7F7F",
    "grigio": "7F7F7F", "orange": "ED7D31", "arancione": "ED7D31", "yellow": "FFC000", "giallo": "FFC000",
    "purple": "7030A0", "viola": "7030A0",
}  # fmt: skip
_TITLE_WORDS = {"title", "titolo", "the title", "il titolo", "heading", "intestazione"}
_ALL_WORDS = {"all", "tutto", "document", "documento", "everything"}
_BODY_WORDS = {"body", "corpo", "rest", "resto", "testo", "il resto"}
_SELECTION_WORDS = {"selection", "selezione"}

# What each shortcut means in English, to catch the ones that do something else in the installed language.
_ENGLISH_SHORTCUTS = {
    "a": "EditSelectAll", "b": "Bold", "e": "CenterPara", "f": "NavPaneSearch", "h": "EditReplace", "i": "Italic",
    "j": "JustifyPara", "l": "LeftPara", "n": "FileNewDefault", "o": "FileOpen", "r": "RightPara", "s": "FileSave",
    "u": "Underline",
}  # fmt: skip


class WordError(RuntimeError):
    """Explains to the model why Word cannot be used right now."""


def _connect(create: bool = False) -> Any:
    import comtypes.client

    try:
        return comtypes.client.GetActiveObject("Word.Application", dynamic=True)
    except OSError:
        if not create:
            raise WordError("Word is not open. Use word_edit(action='new') or open the document first.") from None
    app = comtypes.client.CreateObject("Word.Application", dynamic=True)
    app.Visible = True
    return app


@contextlib.contextmanager
def _word(create: bool = False) -> Iterator[Any]:
    """COM must be initialised in each worker thread. Word refuses calls while a dialog is open."""
    if not win32.IS_WINDOWS:
        raise WordError("Word automation is only available on Windows.")
    import comtypes

    comtypes.CoInitialize()
    try:
        yield _connect(create)
    except comtypes.COMError as exc:
        text = " ".join(str(part) for part in (exc.text, (exc.details or [""])[0]) if part)
        if exc.hresult in (-2147418111, -2147417846):  # RPC_E_CALL_REJECTED, RPC_E_SERVERCALL_RETRYLATER
            text = "Word is busy or shows a dialog box: close it first."
        raise WordError(f"Word refused the operation. {text}".strip()) from exc
    finally:
        comtypes.CoUninitialize()


def _document(app: Any) -> Any:
    if app.Documents.Count == 0:
        raise WordError("Word is open without an editable document. Use word_edit(action='new') or open one.")
    return app.ActiveDocument


# ------------------------------------------------------------------ reading


def _flag(value: Any) -> bool | str:
    return "mixed" if value == _MIXED else bool(value)


def _text_range(paragraph: Any) -> Any:
    """Paragraph without its closing mark, whose own formatting is invisible and only confuses checks."""
    rng = paragraph.Range.Duplicate
    if rng.End - rng.Start > 1:
        rng.MoveEnd(1, -1)
    return rng


def _look(rng: Any) -> dict[str, Any]:
    font = rng.Font
    return {
        "bold": _flag(font.Bold),
        "italic": _flag(font.Italic),
        "underline": _flag(font.Underline),
        "size": "mixed" if font.Size == _MIXED else font.Size,
        "font": font.Name or "mixed",
        "color": font.Color,
        "align": next((k for k, v in _ALIGN.items() if v == rng.ParagraphFormat.Alignment), "other"),
    }


def _describe(doc: Any, index: int) -> dict[str, Any]:
    paragraph = doc.Paragraphs.Item(index)
    rng = _text_range(paragraph)
    text = (rng.Text or "").strip("\r\n\x07 ")
    info: dict[str, Any] = {"n": index, "text": text[:160], "style": paragraph.Style.NameLocal, **_look(rng)}
    if len(text) > 160:
        info["chars"] = len(text)
    return info


def _compact(info: dict[str, Any]) -> dict[str, Any]:
    """Leaves out the values that are at their default, to keep the answer short."""
    return {k: v for k, v in info.items() if v is not False and not (k == "align" and v == "left") and k != "color"}


def _title_index(doc: Any) -> int:
    first = 0
    for i in range(1, min(doc.Paragraphs.Count, 40) + 1):
        paragraph = doc.Paragraphs.Item(i)
        if not (paragraph.Range.Text or "").strip():
            continue
        first = first or i
        if paragraph.OutlineLevel == 1 or paragraph.Style.NameLocal in {"Titolo", "Title"}:
            return i
    if not first:
        raise WordError("The document is empty.")
    return first


def word_read(start: int = 1, count: int = 40) -> dict[str, Any]:
    with _word() as app:
        doc = _document(app)
        total = doc.Paragraphs.Count
        first = max(1, int(start))
        last = min(total, first + max(1, min(MAX_LISTED, int(count))) - 1)
        paragraphs = [_compact(_describe(doc, i)) for i in range(first, last + 1)]
        selection = app.Selection
        chosen = (selection.Text or "").strip("\r\x07") if selection.End > selection.Start else ""
        result: dict[str, Any] = {
            "status": "ok",
            "document": doc.Name,
            "saved": bool(doc.Saved),
            "paragraph_count": total,
            "paragraphs": [p for p in paragraphs if p["text"]],
        }
        if chosen:
            result["selection"] = chosen[:200]
        if last < total:
            result["more_from"] = last + 1
        return result


def word_facts() -> str:
    """Formatting of the document in front, as evidence for the verifier. Empty when Word is not in use."""
    if win32.process_name(win32.target_hwnd()) != "winword.exe":
        return ""
    try:
        data = word_read(1, 30)
    except Exception:
        return ""
    lines = [f"Facts read from the Word document '{data['document']}' (more reliable than the image):"]
    for p in data["paragraphs"]:
        marks = ", ".join(f"{k}={p[k]}" for k in ("bold", "italic", "underline", "align") if k in p) or "no bold/italic/underline"
        lines.append(f"- paragraph {p['n']} \"{p['text'][:70]}\": {marks}, size={p['size']}, font={p['font']}")
    return "\n".join(lines)


# ------------------------------------------------------------------ targets


def _find_all(doc: Any, text: str) -> list[Any]:
    found: list[Any] = []
    rng = doc.Content.Duplicate
    while len(found) < 20 and rng.Find.Execute(text[:255].replace("^", "^^"), False, False, False):
        found.append(rng.Duplicate)
        rng.Collapse(0)
        rng.End = doc.Content.End
    return found


def _resolve(app: Any, doc: Any, target: str, occurrence: int = 0) -> tuple[Any, list[int]]:
    """Returns (range, paragraph numbers it touches)."""
    raw = str(target or "").strip()
    key = norm_text(raw)
    total = doc.Paragraphs.Count
    if not key:
        raise WordError("target is empty. Use 'title', 'body', 'all', 'selection', a paragraph number, '2-5' or the exact text.")
    if key in _ALL_WORDS:
        return doc.Content.Duplicate, list(range(1, total + 1))
    if key in _TITLE_WORDS:
        index = _title_index(doc)
        return _text_range(doc.Paragraphs.Item(index)), [index]
    if key in _BODY_WORDS:
        index = _title_index(doc)
        if index >= total:
            raise WordError("There is no text after the title.")
        return doc.Range(doc.Paragraphs.Item(index).Range.End, doc.Content.End), list(range(index + 1, total + 1))
    span = re.fullmatch(r"(?:(?:paragraph|paragrafo)\s*)?(\d+)(?:\s*-\s*(\d+))?", key)
    if span:
        first, last = int(span.group(1)), int(span.group(2) or span.group(1))
        if not 1 <= first <= last <= total:
            raise WordError(f"The document has {total} paragraphs.")
        if first == last:
            return _text_range(doc.Paragraphs.Item(first)), [first]
        return doc.Range(doc.Paragraphs.Item(first).Range.Start, doc.Paragraphs.Item(last).Range.End), list(range(first, last + 1))

    if key in _SELECTION_WORDS:
        selection = app.Selection
        if selection.End <= selection.Start:
            raise WordError("Nothing is selected in Word.")
        rng = selection.Range
    else:
        matches = _find_all(doc, raw)
        if not matches:
            raise WordError(f"The text '{raw[:60]}' is not in the document. Call word_read to see the paragraphs.")
        if len(matches) > 1 and not occurrence:
            raise WordError(f"'{raw[:60]}' appears {len(matches)} times: pass occurrence (1 = first) or a paragraph number.")
        if occurrence > len(matches):
            raise WordError(f"'{raw[:60]}' appears only {len(matches)} times.")
        rng = matches[max(0, occurrence - 1)]
    first = doc.Range(0, rng.Start + 1).Paragraphs.Count
    return rng, list(range(first, first + rng.Paragraphs.Count))


def _colour(value: str) -> int:
    text = value.strip().lower().lstrip("#")
    text = _COLORS.get(text, text)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        raise WordError(f"Unknown colour '{value}'. Use a common name or RRGGBB.")
    red, green, blue = (int(text[i : i + 2], 16) for i in (0, 2, 4))
    return red | green << 8 | blue << 16


@contextlib.contextmanager
def _one_undo_step(app: Any) -> Iterator[None]:
    app.UndoRecord.StartCustomRecord("LiveGravity")
    try:
        yield
    finally:
        app.UndoRecord.EndCustomRecord()


def _snapshot(doc: Any, touched: list[int]) -> dict[int, dict[str, Any]]:
    """Look of the paragraphs around the target, to prove that nothing else changed."""
    low = max(1, touched[0] - MAX_COMPARED // 2)
    high = min(doc.Paragraphs.Count, touched[-1] + MAX_COMPARED // 2)
    skip = set(touched)
    return {i: _look(_text_range(doc.Paragraphs.Item(i))) for i in range(low, high + 1) if i not in skip}


# ------------------------------------------------------------------ changing


def word_format(
    target: str,
    bold: bool | None = None,
    italic: bool | None = None,
    underline: bool | None = None,
    size: float | None = None,
    font: str | None = None,
    color: str | None = None,
    align: str | None = None,
    style: str | None = None,
    occurrence: int = 0,
) -> dict[str, Any]:
    wanted = {"bold": bold, "italic": italic, "underline": underline, "size": size, "font": font, "color": color, "align": align}
    wanted = {k: v for k, v in wanted.items() if v is not None and v != ""}
    if not wanted and not style:
        raise WordError("Nothing to change: pass at least one of bold, italic, underline, size, font, color, align, style.")
    if "align" in wanted:
        wanted["align"] = _ALIGN_WORDS.get(str(align).lower(), str(align).lower())
        if wanted["align"] not in _ALIGN:
            raise WordError("align must be left, center, right or justify.")
    if "color" in wanted:
        wanted["color"] = _colour(str(color))
    if "size" in wanted:
        wanted["size"] = float(wanted["size"])

    with _word() as app:
        doc = _document(app)
        rng, touched = _resolve(app, doc, target, int(occurrence or 0))
        before = _snapshot(doc, touched)
        with _one_undo_step(app):
            if style:
                rng.Style = _STYLES.get(norm_text(style), style)
            for key, value in wanted.items():
                if key == "align":
                    rng.ParagraphFormat.Alignment = _ALIGN[value]
                elif key in {"bold", "italic", "underline"}:
                    setattr(rng.Font, key.capitalize(), 1 if value else 0)
                else:
                    setattr(rng.Font, {"size": "Size", "font": "Name", "color": "Color"}[key], value)

        now = _look(rng)
        wrong = {k: now[k] for k, v in wanted.items() if now[k] != v}
        after = _snapshot(doc, touched)
        side_effects = [i for i in before if before[i] != after.get(i)]
        with contextlib.suppress(Exception):
            app.ActiveWindow.ScrollIntoView(rng, True)
        result: dict[str, Any] = {
            "status": "ok" if not wrong and not side_effects else "error",
            "verified": not wrong and not side_effects,
            "changed_text": (rng.Text or "").strip("\r\x07")[:120],
            "paragraphs": touched if len(touched) <= 12 else f"{touched[0]}-{touched[-1]}",
            "now": {k: v for k, v in now.items() if k != "color"},
            "other_paragraphs_unchanged": not side_effects,
        }
        if wrong:
            result["error"] = f"Word did not apply: {wrong}"
        if side_effects:
            result["error"] = f"Paragraphs {side_effects[:10]} changed too. Undo with word_edit(action='undo')."
        return result


def _insert(app: Any, doc: Any, where: str, text: str) -> tuple[int, int]:
    """Inserts paragraphs and returns the position (start, end) of the new text."""
    clean = text.replace("\r\n", "\n").strip("\n").replace("\n", "\r")
    key = norm_text(where) or "end"
    if key in {"cursor", "cursore", *_SELECTION_WORDS}:
        rng = app.Selection.Range
        rng.Text = clean
        app.Selection.SetRange(rng.End, rng.End)
        return rng.Start, rng.End

    empty = not (doc.Content.Text or "").strip()
    if empty:
        rng = doc.Range(0, 0)
        rng.InsertBefore(clean)
        return 0, len(clean)

    spot = re.fullmatch(r"(after|before|dopo|prima)\s*:?\s*(\d+|title|titolo)", key)
    total = doc.Paragraphs.Count
    if key in {"start", "inizio"}:
        index, before = 1, True
    elif key in {"end", "fine"}:
        index, before = total, False
    elif spot:
        index = int(spot.group(2)) if spot.group(2).isdigit() else _title_index(doc)
        before = spot.group(1) in {"before", "prima"}
        if not 1 <= index <= total:
            raise WordError(f"The document has {total} paragraphs.")
    else:
        raise WordError("where must be 'end', 'start', 'cursor', 'after:N', 'before:N' or 'after:title'.")

    neighbour = doc.Paragraphs.Item(index)
    if before:
        start = neighbour.Range.Start
        neighbour.Range.InsertBefore(clean + "\r")
    elif not (neighbour.Range.Text or "").strip():
        start = neighbour.Range.Start  # fill the empty last paragraph instead of leaving a gap
        neighbour.Range.InsertBefore(clean)
    else:
        start = neighbour.Range.End
        neighbour.Range.InsertParagraphAfter()
        doc.Range(start, start).InsertBefore(clean) if index < total else doc.Range(start, start).InsertAfter(clean)
    end = start + len(clean)
    if not before and index == _title_index(doc):
        rng = doc.Range(start, end)  # text placed under the title must not inherit its look
        rng.Style = _STYLES["normal"]
        rng.ParagraphFormat.Reset()
        rng.Font.Reset()
    return start, end


def word_edit(
    action: str,
    target: str = "",
    text: str = "",
    path: str = "",
    occurrence: int = 0,
    steps: int = 1,
) -> dict[str, Any]:
    act = (action or "").strip().lower()
    with _word(create=act == "new") as app:
        if act == "new":
            app.Visible = True
            doc = app.Documents.Add()
            app.Activate()
            if text:
                _insert(app, doc, "end", text)
            return {"status": "ok", "verified": True, "document": doc.Name, "paragraph_count": doc.Paragraphs.Count}

        doc = _document(app)
        if act == "undo":
            done = 0
            while done < max(1, min(20, int(steps or 1))) and doc.Undo(1):
                done += 1
            return {
                "status": "ok" if done else "error",
                "verified": bool(done),
                "undone_steps": done,
                "paragraphs": [_compact(_describe(doc, i)) for i in range(1, min(doc.Paragraphs.Count, 12) + 1)],
            }
        if act == "save":
            if path:
                destination = Path(path).expanduser()
                if not destination.is_absolute():
                    raise WordError("path must be absolute.")
                if destination.exists():
                    raise WordError(f"'{destination}' already exists: ask the user before replacing it, then use another name.")
                doc.SaveAs2(str(destination))
            elif not doc.Path:
                raise WordError("This document was never saved: ask the user where to save it and pass path.")
            else:
                doc.Save()
            return {"status": "ok" if doc.Saved else "error", "verified": bool(doc.Saved), "file": doc.FullName}

        if act == "insert":
            if not text.strip():
                raise WordError("text is empty.")
            with _one_undo_step(app):
                start, end = _insert(app, doc, target, text)
            written = doc.Range(start, end)
            ok = norm_text(written.Text or "") == norm_text(text)
        elif act in {"replace", "delete"}:
            rng, _ = _resolve(app, doc, target, int(occurrence or 0))
            if act == "replace" and not text:
                raise WordError("text is empty: use action='delete' to remove text.")
            length = doc.Content.End
            removed = rng.End - rng.Start
            with _one_undo_step(app):
                if act == "delete":
                    whole = re.fullmatch(r"\d+(-\d+)?", target.strip()) is not None
                    if whole:
                        rng = rng.Paragraphs.Item(1).Range if "-" not in target else rng
                        removed = rng.End - rng.Start
                    rng.Delete()
                else:
                    rng.Text = text.replace("\r\n", "\n").replace("\n", "\r")
            written = rng
            if act == "delete":
                ok = doc.Content.End < length and length - doc.Content.End >= removed - 1
            else:
                ok = norm_text(rng.Text or "") == norm_text(text)
        else:
            raise WordError("action must be new, insert, replace, delete, undo or save.")

        with contextlib.suppress(Exception):
            app.ActiveWindow.ScrollIntoView(written, True)
        around = doc.Range(0, max(1, written.Start + 1)).Paragraphs.Count
        nearby = range(max(1, around - 1), min(doc.Paragraphs.Count, around + 4) + 1)
        return {
            "status": "ok" if ok else "error",
            "verified": ok,
            "paragraph_count": doc.Paragraphs.Count,
            "paragraphs_around": [_compact(_describe(doc, i)) for i in nearby],
        }


# ------------------------------------------------------------------ any Office app, any language

_OFFICE_APPS = {
    "winword.exe": "Word.Application",
    "excel.exe": "Excel.Application",
    "powerpnt.exe": "PowerPoint.Application",
}
# Office's internal command names are the same in every interface language.
_COMMANDS = {
    "bold": "Bold", "italic": "Italic", "underline": "Underline", "strikethrough": "Strikethrough",
    "align_left": "AlignLeft", "align_center": "AlignCenter", "align_right": "AlignRight", "justify": "AlignJustify",
    "select_all": "SelectAll", "copy": "Copy", "cut": "Cut", "paste": "Paste", "undo": "Undo", "redo": "Redo",
    "save": "FileSave", "new": "FileNewDefault", "open": "FileOpen", "replace": "ReplaceDialog",
    "format_painter": "FormatPainter", "wrap_text": "WrapText", "merge_center": "MergeCenter",
    "sort_ascending": "SortAscendingExcel", "autosum": "AutoSum",
}  # fmt: skip
OFFICE_COMMANDS = sorted(_COMMANDS)
_TOGGLES = {"bold", "italic", "underline", "strikethrough", "align_left", "align_center", "align_right", "justify", "wrap_text"}


@contextlib.contextmanager
def _front_office_app() -> Iterator[tuple[str, Any]]:
    exe = win32.process_name(win32.target_hwnd())
    prog_id = _OFFICE_APPS.get(exe)
    if prog_id is None:
        raise WordError("The window in front is not Word, Excel or PowerPoint: focus it first.")
    if exe == "winword.exe":
        with _word() as app:
            yield exe, app
        return
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    try:
        yield exe, comtypes.client.GetActiveObject(prog_id, dynamic=True)
    except (comtypes.COMError, OSError) as exc:
        raise WordError(f"{exe} refused the operation: it may be editing a cell or showing a dialog box. ({exc})") from exc
    finally:
        comtypes.CoUninitialize()


def office_command(command: str, on: bool | None = None) -> dict[str, Any]:
    """Runs a ribbon command on the current selection. Toggles are set to the wanted state, not flipped."""
    key = norm_text(command).replace(" ", "_")
    if key not in _COMMANDS:
        raise WordError(f"Unknown command. Available: {', '.join(OFFICE_COMMANDS)}.")
    mso = _COMMANDS[key]
    with _front_office_app() as (exe, app):
        bars = app.CommandBars
        if not bars.GetEnabledMso(mso):
            raise WordError(f"'{bars.GetLabelMso(mso)}' is not available now: select the text or cells first.")
        result: dict[str, Any] = {"status": "ok", "app": exe, "command": bars.GetLabelMso(mso)}
        if key not in _TOGGLES:
            bars.ExecuteMso(mso)
            return result
        wanted = True if on is None else bool(on)
        active = bool(bars.GetPressedMso(mso))
        if active != wanted:
            bars.ExecuteMso(mso)
            for _ in range(20):  # the ribbon refreshes a moment later
                time.sleep(0.05)
                active = bool(bars.GetPressedMso(mso))
                if active == wanted:
                    break
        result.update(active=active, applies_to="current selection only")
        if active != wanted:
            result.update(status="error", error="The command did not take effect.")
        return result


def _reads_english(app: Any) -> bool:
    try:
        return int(app.LanguageSettings.LanguageID(2)) & 0x3FF == 9  # primary language id of the interface
    except Exception:
        return True


def shortcut_conflict(keys: list[str]) -> str:
    """Reason why a shortcut must not be sent to Office, or '' when it does what its English meaning says."""
    if len(keys) != 2 or keys[0] != "ctrl" or keys[1] not in _ENGLISH_SHORTCUTS:
        return ""
    if win32.process_name(win32.target_hwnd()) not in _OFFICE_APPS:
        return ""
    meaning = _ENGLISH_SHORTCUTS[keys[1]]
    advice = "Use office_command (bold, underline, save...), which works in every language"
    combo = f"Ctrl+{keys[1].upper()}"
    try:
        with _front_office_app() as (exe, app):
            if exe != "winword.exe":  # only Word can tell what a key does; elsewhere trust the language
                if _reads_english(app):
                    return ""
                return f"Not pressed: this Office is not in English, so {combo} may not mean '{meaning}'. {advice}."
            actual = app.FindKey(app.BuildKeyCode(512, ord(keys[1].upper()))).Command
    except Exception:
        return ""
    if not actual or actual == meaning or meaning == "NavPaneSearch":
        return ""
    return f"Not pressed: in this language of Word {combo} runs '{actual}', not '{meaning}'. {advice}, or word_format / word_edit."
