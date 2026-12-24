"""Microsoft PowerPoint through its object model: slides and boxes are addressed by number, every change is read back."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from backend.tools import office
from backend.tools.files import resolve_folder
from backend.tools.system import com
from backend.tools.uia import norm_text

SLIDES_ACTIONS = [
    "new", "add_slide", "set_text", "replace_text", "format", "add_text_box", "add_image", "set_notes", "delete_shape",
    "duplicate_slide", "move_slide", "delete_slide", "undo", "show", "end_show", "save",
]  # fmt: skip
_LAYOUTS = {"title": 1, "content": 2, "two_columns": 29, "section": 33, "title_only": 11, "blank": 12}
_KINDS = {1: "shape", 3: "chart", 13: "image", 14: "placeholder", 17: "text box", 19: "table", 16: "media", 6: "group", 9: "line"}
_PLACES = {1: "title", 2: "body", 3: "title", 4: "subtitle", 7: "content", 13: "slide number", 15: "footer", 16: "date"}
_ALIGN = {"left": 1, "center": 2, "right": 3, "justify": 4}


class SlidesError(RuntimeError):
    """Explains to the model why PowerPoint cannot be used right now."""


@contextlib.contextmanager
def _powerpoint(create: bool = False) -> Iterator[Any]:
    with com() as comtypes:
        try:
            try:
                app = comtypes.client.GetActiveObject("PowerPoint.Application", dynamic=True)
            except OSError:
                if not create:
                    raise SlidesError("PowerPoint is not open. Open the file with desktop_open_app_or_url, or use action='new'.") from None
                app = comtypes.client.CreateObject("PowerPoint.Application", dynamic=True)
                app.Visible = True
            yield app
        except comtypes.COMError as exc:
            detail = " ".join(str(p) for p in (exc.text, (exc.details or [""])[0]) if p)
            if exc.hresult & 0xFFFFFFFF in (0x80010001, 0x8001010A):
                detail = "A dialog box is open: close it first."
            raise SlidesError(f"PowerPoint refused the operation. {detail}".strip()) from exc


def _deck(app: Any) -> Any:
    if app.Presentations.Count == 0:
        raise SlidesError("PowerPoint is open without a presentation. Use action='new' or open a file.")
    try:
        return app.ActivePresentation
    except Exception:
        return app.Presentations.Item(1)


def _current(app: Any) -> int:
    with contextlib.suppress(Exception):
        return int(app.ActiveWindow.View.Slide.SlideIndex)
    return 1


def _slide(app: Any, deck: Any, number: int) -> Any:
    total = deck.Slides.Count
    if not total:
        raise SlidesError("The presentation has no slides: use action='add_slide'.")
    index = int(number or 0) or _current(app)
    if not 1 <= index <= total:
        raise SlidesError(f"The presentation has {total} slides.")
    return deck.Slides.Item(index)


def _text(shape: Any) -> str:
    if not shape.HasTextFrame:
        return ""
    return str(shape.TextFrame.TextRange.Text or "").replace("\r", "\n").replace("\x0b", "\n")


def _place(shape: Any) -> str:
    if shape.Type == 14:
        return _PLACES.get(int(shape.PlaceholderFormat.Type), "placeholder")
    return _KINDS.get(int(shape.Type), "object")


def _describe(slide: Any, full: bool) -> dict[str, Any]:
    boxes = []
    for i in range(1, slide.Shapes.Count + 1):
        shape = slide.Shapes.Item(i)
        box: dict[str, Any] = {"n": i, "kind": _place(shape), "text": _text(shape)[: 900 if full else 200]}
        if full and shape.HasTextFrame and box["text"]:
            font = shape.TextFrame.TextRange.Font
            box["size"] = font.Size if font.Size > 0 else "mixed"
            if font.Bold == -1:
                box["bold"] = True
        boxes.append(box)
    out: dict[str, Any] = {"slide": slide.SlideIndex, "boxes": boxes}
    notes = _notes_box(slide)
    if full and notes is not None and _text(notes):
        out["notes"] = _text(notes)[:600]
    return out


def _notes_box(slide: Any) -> Any:
    with contextlib.suppress(Exception):
        shapes = slide.NotesPage.Shapes
        for i in range(1, shapes.Count + 1):
            shape = shapes.Item(i)
            if shape.Type == 14 and int(shape.PlaceholderFormat.Type) == 2:
                return shape
    return None


def slides_read(slide: int = 0) -> dict[str, Any]:
    """All the slides in short, or one in full."""
    with _powerpoint() as app:
        deck = _deck(app)
        total = deck.Slides.Count
        result: dict[str, Any] = {"status": "ok", "presentation": deck.Name, "saved": bool(deck.Saved), "slide_count": total, "current_slide": _current(app) if total else 0}
        if slide:
            result["slides"] = [_describe(_slide(app, deck, slide), True)]
        else:
            result["slides"] = [_describe(deck.Slides.Item(i), False) for i in range(1, min(total, 40) + 1)]
        return result


def _find_box(slide: Any, box: str) -> Any:
    """By number, by role ('title', 'body') or by the text it contains."""
    key = norm_text(str(box or ""))
    shapes = [slide.Shapes.Item(i) for i in range(1, slide.Shapes.Count + 1)]
    if key.isdigit():
        if not 1 <= int(key) <= len(shapes):
            raise SlidesError(f"Slide {slide.SlideIndex} has {len(shapes)} boxes.")
        return shapes[int(key) - 1]
    role = {"titolo": "title", "corpo": "body", "contenuto": "body", "testo": "body", "content": "body", "sottotitolo": "subtitle"}.get(key, key)
    wanted = {"body": {"body", "content", "subtitle"}}.get(role, {role})
    found = [s for s in shapes if _place(s) in wanted]
    if not found and key:
        found = [s for s in shapes if key in norm_text(_text(s))]
    if len(found) == 1:
        return found[0]
    listing = "; ".join(f"{i}: {_place(s)} '{_text(s)[:40]}'" for i, s in enumerate(shapes, start=1))
    raise SlidesError(f"{'Several boxes match' if found else 'No box matches'} '{box}' on slide {slide.SlideIndex}. Choose a number: {listing}")


def _set(shape: Any, text: str) -> bool:
    if not shape.HasTextFrame:
        raise SlidesError("That box cannot contain text.")
    clean = text.replace("\r\n", "\n").strip("\n")
    shape.TextFrame.TextRange.Text = clean.replace("\n", "\r")
    return norm_text(_text(shape)) == norm_text(clean)


def _overflow(shape: Any, slide_height: float) -> str:
    """Text longer than its box is the typical flaw of slides made by a program."""
    with contextlib.suppress(Exception):
        bottom = shape.Top + shape.TextFrame.TextRange.BoundHeight
        if shape.TextFrame.TextRange.BoundHeight > shape.Height + 6 or bottom > slide_height:
            return "The text does not fit in its box: shorten it, reduce its size or split it over two slides."
    return ""


def slides_edit(
    action: str,
    slide: int = 0,
    box: str = "",
    title: str = "",
    text: str = "",
    find: str = "",
    layout: str = "",
    path: str = "",
    position: int = 0,
    steps: int = 1,
    **options: Any,
) -> dict[str, Any]:
    act = norm_text(action).replace(" ", "_")
    if act not in SLIDES_ACTIONS:
        raise SlidesError(f"action must be one of {', '.join(SLIDES_ACTIONS)}.")
    with _powerpoint(create=act == "new") as app:
        if act == "new":
            app.Visible = True
            deck = app.Presentations.Add(-1)
            first = _add(app, deck, "title" if not layout else layout, title, text, 1)
            return {**first, "presentation": deck.Name}
        deck = _deck(app)
        if act == "save":
            return _save(deck, path)
        if act == "undo":
            return _undo(app, deck, max(1, min(20, int(steps or 1))))
        with contextlib.suppress(Exception):
            app.StartNewUndoEntry()  # each request can be undone on its own
        if act == "add_slide":
            return _add(app, deck, layout or "content", title, text, int(position or 0) or deck.Slides.Count + 1)
        if act == "show":
            deck.SlideShowSettings.Run()
            return {"status": "ok", "verified": app.SlideShowWindows.Count > 0}
        if act == "end_show":
            while app.SlideShowWindows.Count:
                app.SlideShowWindows.Item(1).View.Exit()
            return {"status": "ok", "verified": True}
        if act == "replace_text":
            return _replace(app, deck, find, text, slide)

        page = _slide(app, deck, slide)
        index = page.SlideIndex
        ok, extra = True, {}
        if act == "set_text":
            shape = _find_box(page, box or "body")
            ok = _set(shape, text)
            extra = {"warning": w} if (w := _overflow(shape, deck.PageSetup.SlideHeight)) else {}
        elif act == "add_text_box":
            width, height = deck.PageSetup.SlideWidth, deck.PageSetup.SlideHeight
            shape = page.Shapes.AddTextbox(1, width * 0.1, height * 0.75, width * 0.8, 40)
            ok = _set(shape, text)
        elif act == "add_image":
            extra = _image(page, deck, path)
        elif act == "set_notes":
            notes = _notes_box(page)
            if notes is None:
                raise SlidesError("This slide has no notes area.")
            ok = _set(notes, text)
        elif act == "format":
            shape = _find_box(page, box or "body")
            done = _format(shape, options)
            ok, extra = all(done.values()), {"applied": list(done)}
        elif act == "delete_shape":
            shape = _find_box(page, box)
            count = page.Shapes.Count
            extra = {"deleted": _text(shape)[:120] or _place(shape)}
            shape.Delete()
            ok = page.Shapes.Count == count - 1
        elif act == "duplicate_slide":
            index = page.Duplicate().SlideIndex
        elif act == "move_slide":
            index = max(1, min(deck.Slides.Count, int(position)))
            page.MoveTo(index)
            ok = page.SlideIndex == index
        elif act == "delete_slide":
            if not slide:
                raise SlidesError("Say which slide to delete.")
            total = deck.Slides.Count
            extra = {"deleted_slide": _describe(page, False)}
            page.Delete()
            ok = deck.Slides.Count == total - 1
            return {"status": "ok" if ok else "error", "verified": ok, "slide_count": deck.Slides.Count, **extra}
        _show(app, index)
        return {"status": "ok" if ok else "error", "verified": ok, **extra, "now": _describe(deck.Slides.Item(index), True)}


def _show(app: Any, index: int) -> None:
    with contextlib.suppress(Exception):
        app.ActiveWindow.View.GotoSlide(index)


def _add(app: Any, deck: Any, layout: str, title: str, text: str, position: int) -> dict[str, Any]:
    key = norm_text(layout).replace(" ", "_")
    if key not in _LAYOUTS:
        raise SlidesError(f"layout must be one of {', '.join(_LAYOUTS)}.")
    total = deck.Slides.Count
    page = deck.Slides.Add(max(1, min(total + 1, position)), _LAYOUTS[key])
    ok = deck.Slides.Count == total + 1
    warning = ""
    if title and page.Shapes.HasTitle:
        ok = _set(page.Shapes.Title, title) and ok
    if text:
        bodies = [s for i in range(1, page.Shapes.Count + 1) if _place(s := page.Shapes.Item(i)) in {"body", "content", "subtitle"}]
        if not bodies:
            raise SlidesError(f"The layout '{key}' has no text area: use layout 'content'.")
        ok = _set(bodies[0], text) and ok
        warning = _overflow(bodies[0], deck.PageSetup.SlideHeight)
    _show(app, page.SlideIndex)
    result: dict[str, Any] = {"status": "ok" if ok else "error", "verified": ok, "slide_count": deck.Slides.Count, "now": _describe(page, True)}
    if warning:
        result["warning"] = warning
    return result


def _replace(app: Any, deck: Any, find: str, text: str, slide: int) -> dict[str, Any]:
    if not find:
        raise SlidesError("Pass the text to look for in 'find'.")
    pages = [_slide(app, deck, slide)] if slide else [deck.Slides.Item(i) for i in range(1, deck.Slides.Count + 1)]
    changed: dict[int, int] = {}
    for page in pages:
        for i in range(1, page.Shapes.Count + 1):
            shape = page.Shapes.Item(i)
            if not shape.HasTextFrame:
                continue
            before = _text(shape)
            count = before.lower().count(find.lower())
            start = 0
            for _ in range(count):  # one at a time: Replace keeps the look of the text it touches
                hit = shape.TextFrame.TextRange.Replace(find, text, start, 0, 0)
                if hit is None:
                    break
                start = hit.Start + hit.Length - 1
                changed[page.SlideIndex] = changed.get(page.SlideIndex, 0) + 1
    if not changed:
        raise SlidesError(f"'{find}' is not in the presentation." if not slide else f"'{find}' is not on slide {slide}.")
    _show(app, min(changed))
    return {"status": "ok", "verified": True, "replaced": sum(changed.values()), "on_slides": changed}


def _image(page: Any, deck: Any, path: str) -> dict[str, Any]:
    file = Path(path).expanduser()
    if not file.is_file():
        raise SlidesError(f"The image '{path}' does not exist: look for it with file_search.")
    width, height = deck.PageSetup.SlideWidth, deck.PageSetup.SlideHeight
    picture = page.Shapes.AddPicture(str(file), 0, -1, 0, 0)
    picture.LockAspectRatio = -1
    scale = min(width * 0.45 / picture.Width, height * 0.6 / picture.Height)
    picture.Width = picture.Width * scale
    picture.Left, picture.Top = width * 0.95 - picture.Width, height * 0.95 - picture.Height
    return {"image": file.name, "box": page.Shapes.Count, "note": "Placed at the bottom right: check that it does not cover any text."}


def _format(shape: Any, options: dict[str, Any]) -> dict[str, bool]:
    if not shape.HasTextFrame:
        raise SlidesError("That box has no text.")
    area = shape.TextFrame.TextRange
    done: dict[str, bool] = {}
    for name, prop in (("bold", "Bold"), ("italic", "Italic"), ("underline", "Underline")):
        if options.get(name) is not None:
            setattr(area.Font, prop, -1 if options[name] else 0)
            done[name] = getattr(area.Font, prop) == (-1 if options[name] else 0)
    if options.get("size"):
        area.Font.Size = float(options["size"])
        done["size"] = area.Font.Size == float(options["size"])
    if options.get("font"):
        area.Font.Name = options["font"]
        done["font"] = area.Font.Name == options["font"]
    if options.get("color"):
        wanted = office._colour(str(options["color"]))
        area.Font.Color.RGB = wanted
        done["color"] = int(area.Font.Color.RGB) == wanted
    if options.get("align"):
        code = _ALIGN.get(str(options["align"]).lower())
        if code is None:
            raise SlidesError("align must be left, center, right or justify.")
        area.ParagraphFormat.Alignment = code
        done["align"] = area.ParagraphFormat.Alignment == code
    if not done:
        raise SlidesError("Nothing to change: pass bold, italic, underline, size, font, color or align.")
    return done


def _undo(app: Any, deck: Any, steps: int) -> dict[str, Any]:
    done = 0
    while done < steps and app.CommandBars.GetEnabledMso("Undo"):
        app.CommandBars.ExecuteMso("Undo")
        import time

        time.sleep(0.3)
        done += 1
    return {"status": "ok" if done else "error", "verified": bool(done), "undone_steps": done, "slides": [_describe(deck.Slides.Item(i), False) for i in range(1, min(deck.Slides.Count, 12) + 1)]}


def _save(deck: Any, path: str) -> dict[str, Any]:
    if path:
        target = Path(path).expanduser()
        if not target.is_absolute():
            if target.parent == Path("."):
                raise SlidesError("path must contain the folder: ask the user where to save.")
            target = resolve_folder(str(target.parent)) / target.name
        if not target.suffix:
            target = target.with_suffix(".pptx")
        if target.suffix.lower() not in {".pptx", ".pdf"}:
            raise SlidesError("Use .pptx or .pdf.")
        if target.exists():
            raise SlidesError(f"'{target}' already exists: ask the user before replacing it, then use another name.")
        if target.suffix.lower() == ".pdf":
            deck.SaveCopyAs(str(target), 32)
        else:
            deck.SaveAs(str(target), 24)
        return {"status": "ok" if target.exists() else "error", "verified": target.exists(), "file": str(target)}
    if not deck.Path:
        raise SlidesError("This presentation was never saved: ask the user where to save it and pass path.")
    deck.Save()
    return {"status": "ok" if deck.Saved else "error", "verified": bool(deck.Saved), "file": deck.FullName}


def deck_facts() -> str:
    """Content of the current slide, as evidence for the verifier."""
    try:
        data = slides_read()
    except Exception:
        return ""
    lines = [f"Facts read from the presentation '{data['presentation']}' ({data['slide_count']} slides, more reliable than the image):"]
    for page in data["slides"][:20]:
        lines.append(f"- slide {page['slide']}: " + " / ".join(f"{b['kind']}: {b['text'][:120]}" for b in page["boxes"] if b["text"]))
    return "\n".join(lines)
