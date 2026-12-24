"""Microsoft Excel through its object model: exact cells, values read back, and an undo of its own.

Excel forgets its Undo list whenever another program changes a cell, so every change keeps the previous content here.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from backend.tools import office
from backend.tools.files import resolve_folder
from backend.tools.system import com
from backend.tools.uia import norm_text

MAX_ROWS = 60
MAX_COLS = 24
MAX_CELLS = 2000
_ERRORS = {
    -2146826281: "#DIV/0!", -2146826246: "#N/A", -2146826259: "#NAME?", -2146826288: "#NULL!", -2146826252: "#NUM!",
    -2146826265: "#REF!", -2146826273: "#VALUE!",
}  # fmt: skip
EXCEL_ACTIONS = [
    "new", "write", "append_row", "clear", "insert_rows", "delete_rows", "format", "sort", "chart", "add_sheet", "rename_sheet",
    "go_to", "undo", "save",
]  # fmt: skip
_CHARTS = {"column": 51, "bar": 57, "line": 4, "pie": 5}
_history: list[tuple[str, str, str, Any]] = []  # workbook, sheet, address, formulas before the change


class ExcelError(RuntimeError):
    """Explains to the model why Excel cannot be used right now."""


@contextlib.contextmanager
def _excel(create: bool = False) -> Iterator[Any]:
    with com() as comtypes:
        try:
            try:
                app = comtypes.client.GetActiveObject("Excel.Application", dynamic=True)
            except OSError:
                if not create:
                    raise ExcelError("Excel is not open. Open the file with desktop_open_app_or_url, or use excel_edit(action='new').") from None
                app = comtypes.client.CreateObject("Excel.Application", dynamic=True)
                app.Visible = True
                app.UserControl = True  # it stays open when we let it go
            if not app.Visible:  # left behind by some other program: the user would see nothing
                app.Visible = True
            yield app
        except comtypes.COMError as exc:
            detail = " ".join(str(p) for p in (exc.text, (exc.details or [""])[0]) if p)
            if exc.hresult & 0xFFFFFFFF in (0x800AC472, 0x80010001, 0x8001010A):
                detail = "A cell is being edited or a dialog box is open: press Enter or Esc there first."
            raise ExcelError(f"Excel refused the operation. {detail}".strip()) from exc


def _book(app: Any) -> Any:
    if app.Workbooks.Count == 0 or app.ActiveWorkbook is None:
        raise ExcelError("Excel is open without a workbook. Use action='new' or open a file.")
    return app.ActiveWorkbook


def _sheet(book: Any, name: str) -> Any:
    if not name:
        return book.ActiveSheet
    names = [book.Worksheets.Item(i).Name for i in range(1, book.Worksheets.Count + 1)]
    for sheet in names:
        if norm_text(sheet) == norm_text(name):
            return book.Worksheets.Item(sheet)
    raise ExcelError(f"No sheet named '{name}'. Sheets: {', '.join(names)}.")


def column_letters(number: int) -> str:
    out = ""
    while number:
        number, rest = divmod(number - 1, 26)
        out = chr(65 + rest) + out
    return out


def column_number(letters: str) -> int:
    total = 0
    for char in letters.upper():
        total = total * 26 + ord(char) - 64
    return total


def split_address(address: str) -> tuple[int, int, int, int]:
    """'$B$2:$D$9' -> (row, column, last row, last column)."""
    match = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?", address.strip())
    if not match:
        raise ExcelError(f"'{address}' is not a cell or a range such as B2 or B2:D9.")
    col, row = column_number(match.group(1)), int(match.group(2))
    return row, col, int(match.group(4) or row), column_number(match.group(3) or match.group(1))


def _address(row: int, col: int, last_row: int, last_col: int) -> str:
    first = f"{column_letters(col)}{row}"
    return first if (row, col) == (last_row, last_col) else f"{first}:{column_letters(last_col)}{last_row}"


def _plain(value: Any) -> Any:
    """Errors and empty cells arrive wrapped in a VARIANT."""
    if not type(value).__name__.endswith("VARIANT"):
        return value
    return int(value._.VT_I4) if value.vt == 10 else value.value  # 10 = VT_ERROR


def _grid(value: Any) -> list[list[Any]]:
    """Excel gives a bare value for one cell and tuples of tuples for more."""
    if isinstance(value, tuple):
        return [[_plain(v) for v in row] if isinstance(row, tuple) else [_plain(row)] for row in value]
    return [[_plain(value)]]


def _where(area: Any) -> str:
    return str(area.Address()).replace("$", "").split(",")[0]


def _shown(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int) and value in _ERRORS:
        return _ERRORS[value]
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else f"{value:.10g}"
    return str(value).strip()


def _text(cell: Any, value: float) -> str:
    """What the cell displays, also when its column is too narrow and Excel draws only ####."""
    text = str(cell.Text).strip()
    if not text.startswith("##"):
        return text
    if re.search(r"[ydgam]{2}", re.sub(r'"[^"]*"|\[[^\]]*\]', "", str(cell.NumberFormat)).lower()) and 0 < value < 2_958_466:
        moment = datetime(1899, 12, 30) + timedelta(days=value)
        return moment.strftime("%d/%m/%Y") if float(value).is_integer() else moment.strftime("%d/%m/%Y %H:%M")
    return _shown(value)


def _used(sheet: Any) -> tuple[int, int, int, int]:
    return split_address(_where(sheet.UsedRange))


def _rows(sheet: Any, box: tuple[int, int, int, int]) -> list[tuple[int, list[str]]]:
    """Cells as the user sees them: dates and currencies need the displayed text, which is only given cell by cell."""
    row, col, last_row, last_col = box
    area = sheet.Range(_address(*box))
    values = _grid(area.Value2)
    out = []
    formats: dict[int, str] = {}
    for c in range(col, last_col + 1):  # one format per column is asked instead of one per cell
        formats[c] = str(sheet.Range(_address(row, c, last_row, c)).NumberFormat or "mixed")
    for r, cells in enumerate(values, start=row):
        line = []
        for c, value in enumerate(cells, start=col):
            special = isinstance(value, float) and formats[c] != "General"
            line.append(_text(sheet.Range(_address(r, c, r, c)), value) if special else _shown(value))
        out.append((r, line))
    return out


def excel_read(range: str = "", sheet: str = "", find: str = "") -> dict[str, Any]:  # noqa: A002 - name seen by the model
    with _excel() as app:
        book = _book(app)
        page = _sheet(book, sheet)
        used = _used(page)
        box = split_address(range) if range.strip() else used
        limited = (box[0], box[1], min(box[2], box[0] + (400 if find else MAX_ROWS) - 1), min(box[3], box[1] + MAX_COLS - 1))
        rows = _rows(page, limited)
        if find:
            needle = norm_text(find)
            heading = rows[0]
            rows = [heading, *[r for r in rows[1:] if any(needle in norm_text(c) for c in r[1])][:MAX_ROWS]]
        result: dict[str, Any] = {
            "status": "ok",
            "workbook": book.Name,
            "saved": bool(book.Saved),
            "sheet": page.Name,
            "sheets": [book.Worksheets.Item(i).Name for i in _numbers(book.Worksheets.Count)],
            "used_range": _address(*used),
            "columns": " | ".join(column_letters(c) for c in _numbers(limited[3], limited[1])),
            "rows": [f"{n}: {' | '.join(cells)}" for n, cells in rows if any(cells)],
        }
        with contextlib.suppress(Exception):
            result["selected"] = _where(app.Selection)
        if limited[2] < box[2] or limited[3] < box[3]:
            result["more"] = f"Only {_address(*limited)} of {_address(*box)} is shown: ask for another range."
        if find and len(rows) == 1:
            result["message"] = f"'{find}' was not found."
        return result


def _numbers(last: int, first: int = 1) -> Any:
    import builtins

    return builtins.range(first, last + 1)


# ------------------------------------------------------------------ writing


def to_cell(text: Any) -> tuple[str, Any]:
    """('formula' | 'value' | 'typed', content): how a text given by the model goes into a cell."""
    raw = "" if text is None else str(text).strip()
    if raw.startswith("="):
        return "formula", raw
    if re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", raw) and len(raw.lstrip("-").replace(".", "")) <= 15:
        return "value", float(raw)
    if re.fullmatch(r"[0+]\d+", raw) or re.fullmatch(r"\d{16,}", raw):
        return "value", f"'{raw}"  # codes, phone and card numbers keep their digits
    return "typed", raw  # "12,50 €", "24/12/2026": Excel reads it as if the user had typed it


def _put(cell: Any, text: Any) -> None:
    kind, content = to_cell(text)
    if kind == "value":
        cell.Value2 = content
    elif kind == "typed":
        cell.FormulaLocal = content
    else:
        try:
            cell.Formula = content
        except Exception:
            cell.FormulaLocal = content
            return
        if _plain(cell.Value2) == -2146826259:  # #NAME?: probably written with the local function names, such as SOMMA
            with contextlib.suppress(Exception):
                cell.FormulaLocal = content


def _contents(sheet: Any, address: str) -> list[list[Any]]:
    """What to write to get the same cells back: formulas, numbers, and texts that must not turn into numbers."""
    area = sheet.Range(address)
    out = []
    for formulas, values in zip(_grid(area.Formula), _grid(area.Value2), strict=True):
        line = []
        for formula, value in zip(formulas, values, strict=True):
            if isinstance(formula, str) and formula.startswith("=") and value != formula:
                line.append(formula)
            elif isinstance(value, str) and value:
                line.append(f"'{value}")
            else:
                line.append(value)
        out.append(line)
    return out


def _restore(sheet: Any, address: str, contents: list[list[Any]]) -> bool:
    """One rectangular block at a time, then compared: an undo that loses data would be worse than none."""
    import numpy as np

    row, col, last_row, last_col = split_address(address)
    block = np.empty((last_row - row + 1, last_col - col + 1), dtype=object)
    for r, line in enumerate(contents):
        for c, value in enumerate(line):
            block[r, c] = value
    area = sheet.Range(address)
    try:
        import comtypes.npsupport

        comtypes.npsupport.enable()
        area.Formula = block if block.size > 1 else block[0, 0]
    except Exception:
        pass
    if _contents(sheet, address) != contents:
        for r, line in enumerate(contents, start=row):
            for c, value in enumerate(line, start=col):
                sheet.Range(_address(r, c, r, c)).Formula = "" if value is None else value
    return _contents(sheet, address) == contents


def _remember(book: Any, sheet: Any, address: str) -> None:
    _history.append((book.Name, sheet.Name, address, _contents(sheet, address)))
    del _history[:-20]


def _write(book: Any, sheet: Any, start: str, values: list[list[Any]]) -> dict[str, Any]:
    row, col, *_ = split_address(start)
    width = max(len(line) for line in values)
    if len(values) * width > MAX_CELLS:
        raise ExcelError(f"Too many cells in one go: at most {MAX_CELLS}.")
    address = _address(row, col, row + len(values) - 1, col + width - 1)
    before = _rows(sheet, split_address(address)) if len(values) * width <= 60 else []
    _remember(book, sheet, address)
    for r, line in enumerate(values, start=row):
        for c, text in enumerate(line, start=col):
            _put(sheet.Range(_address(r, c, r, c)), text)
    for c in _numbers(col + width - 1, col):  # a number or a date that does not fit is shown as ####
        column = sheet.Range(_address(row, c, row + len(values) - 1, c))
        if any(str(column.Cells.Item(i).Text).startswith("##") for i in _numbers(min(len(values), 60))):
            column.EntireColumn.AutoFit()
    now = _rows(sheet, split_address(address))
    wrong = []
    for (r, shown), line in zip(now, values, strict=True):
        for i, text in enumerate(line):
            if shown[i] in _ERRORS.values() or (str(text or "").strip() and not shown[i] and not str(text).startswith("=")):
                wrong.append(f"{column_letters(col + i)}{r}: {shown[i] or 'empty'}")
    result: dict[str, Any] = {
        "status": "error" if wrong else "ok",
        "verified": not wrong,
        "sheet": sheet.Name,
        "range": address,
        "now": [f"{n}: {' | '.join(cells)}" for n, cells in now[:15]],
    }
    replaced = [f"{n}: {' | '.join(cells)}" for n, cells in before if any(cells)]
    if replaced:
        result["replaced"] = replaced[:15]
    if wrong:
        result["error"] = f"These cells show an error: {', '.join(wrong[:8])}. Correct them or use action='undo'."
    return result


def _table_box(sheet: Any, column: str = "") -> tuple[int, int, int, int]:
    """The block of data: from the headings to the last filled row."""
    row, col, last_row, last_col = _used(sheet)
    if column:
        region = sheet.Range(f"{column}{row}").CurrentRegion
        return split_address(_where(region))
    return row, col, last_row, last_col


def _append(book: Any, sheet: Any, values: list[list[Any]]) -> dict[str, Any]:
    row, col, last_row, last_col = _table_box(sheet)
    rows = _rows(sheet, (row, col, last_row, last_col)) if last_row - row < 5000 else _rows(sheet, (last_row, col, last_row, last_col))
    filled = [n for n, cells in rows if any(cells)]
    target = (filled[-1] + 1) if filled else row
    width = last_col - col + 1
    if filled and any(len(line) > width for line in values):
        heading = " | ".join(rows[0][1])
        raise ExcelError(f"The table has {width} columns ({heading}): pass one value per column, empty text for the missing ones.")
    result = _write(book, sheet, f"{column_letters(col)}{target}", values)
    if filled and rows[0][0] == row:
        result["headings"] = " | ".join(rows[0][1])
    return result


def _undo(app: Any) -> dict[str, Any]:
    if not _history:
        raise ExcelError("Nothing to undo: only the changes made by you in this session can be undone here.")
    name, page, address, formulas = _history[-1]
    book = next((app.Workbooks.Item(i) for i in _numbers(app.Workbooks.Count) if app.Workbooks.Item(i).Name == name), None)
    if book is None:
        raise ExcelError(f"The workbook '{name}' is no longer open.")
    sheet = _sheet(book, page)
    ok = True
    if address.startswith("row"):
        _, first, count = address.split(":")
        rows = sheet.Range(f"{first}:{int(first) + int(count) - 1}")
        if formulas is None:
            rows.Delete()
        else:
            rows.Insert()
            ok = _restore(sheet, *formulas)
    else:
        ok = _restore(sheet, address, formulas)
    _history.pop()
    result = {"status": "ok" if ok else "error", "verified": ok, "restored": address, "sheet": page, "undo_left": len(_history)}
    if not ok:
        result["error"] = "Some cells did not come back exactly as before: read the range and tell the user."
    return result


def _sorting(book: Any, sheet: Any, column: str, descending: bool) -> dict[str, Any]:
    box = _table_box(sheet)
    letters = column.strip()
    headings = _rows(sheet, (box[0], box[1], box[0], box[3]))[0][1]
    if not re.fullmatch(r"[A-Za-z]{1,2}", letters) or norm_text(letters) in {norm_text(h) for h in headings}:
        match = [i for i, h in enumerate(headings) if norm_text(h) == norm_text(column)]
        if not match:
            raise ExcelError(f"No column '{column}'. Headings: {' | '.join(headings)}.")
        letters = column_letters(box[1] + match[0])
    address = _address(*box)
    _remember(book, sheet, address)
    area = sheet.Range(address)
    before = sorted(map(str, _grid(area.Value2)[1:]))
    # Key1, Order1, Key2, Type, Order2, Key3, Order3, Header=xlYes
    area.Sort(sheet.Range(f"{letters}{box[0]}"), 2 if descending else 1, None, None, 1, None, 1, 1)
    same = sorted(map(str, _grid(area.Value2)[1:])) == before
    top = _rows(sheet, (box[0], box[1], min(box[2], box[0] + 8), box[3]))
    return {"status": "ok" if same else "error", "verified": same, "sorted_by": letters, "first_rows": [f"{n}: {' | '.join(c)}" for n, c in top]}


def _local_format(app: Any, code: str) -> str:
    """Excel reads format codes with the separators and the date letters of its own language."""
    decimal, thousands = str(app.International(3)), str(app.International(4))
    out = code.replace(",", "~").replace(".", decimal).replace("~", thousands)
    if re.search(r"y|d", code):
        for letter, index in (("y", 19), ("m", 20), ("d", 21)):
            out = out.replace(letter, str(app.International(index)))
    return out


def _format(app: Any, sheet: Any, address: str, options: dict[str, Any]) -> dict[str, Any]:
    area = sheet.Range(address)
    done: dict[str, Any] = {}
    for name, prop in (("bold", "Bold"), ("italic", "Italic"), ("size", "Size")):
        if options.get(name) is not None:
            setattr(area.Font, prop, options[name])
            done[name] = getattr(area.Font, prop) == options[name]
    if options.get("color"):
        wanted = office._colour(str(options["color"]))
        area.Font.Color = wanted
        done["color"] = int(area.Font.Color) == wanted
    if options.get("fill"):
        wanted = office._colour(str(options["fill"]))
        area.Interior.Color = wanted
        done["fill"] = int(area.Interior.Color) == wanted
    if options.get("number_format"):
        named = {"currency": "#,##0.00 €", "euro": "#,##0.00 €", "percent": "0.0%", "date": "dd/mm/yyyy", "integer": "#,##0", "decimal": "#,##0.00", "text": "@"}
        area.NumberFormat = _local_format(app, named.get(norm_text(options["number_format"]), options["number_format"]))
        done["number_format"] = True
    if options.get("align"):
        code = {"left": -4131, "center": -4108, "right": -4152}.get(str(options["align"]).lower())
        if code is None:
            raise ExcelError("align must be left, center or right.")
        area.HorizontalAlignment = code
        done["align"] = area.HorizontalAlignment == code
    if options.get("autofit") or not done:
        area.EntireColumn.AutoFit()
        done["autofit"] = True
    return {"status": "ok" if all(done.values()) else "error", "verified": all(done.values()), "range": address, "applied": list(done)}


def excel_edit(
    action: str,
    range: str = "",  # noqa: A002
    values: list[Any] | None = None,
    sheet: str = "",
    name: str = "",
    path: str = "",
    column: str = "",
    descending: bool = False,
    count: int = 1,
    **options: Any,
) -> dict[str, Any]:
    act = norm_text(action).replace(" ", "_")
    if act not in EXCEL_ACTIONS:
        raise ExcelError(f"action must be one of {', '.join(EXCEL_ACTIONS)}.")
    grid = [line if isinstance(line, list) else [line] for line in values or []]
    if act == "append_row" and values and not any(isinstance(v, list) for v in values):
        grid = [list(values)]

    with _excel(create=act == "new") as app:
        if act == "new":
            app.Visible = True
            book = app.Workbooks.Add()
            result = {"status": "ok", "verified": True, "workbook": book.Name, "sheet": book.ActiveSheet.Name}
            if grid:
                result.update(_write(book, book.ActiveSheet, range or "A1", grid))
            return result
        if act == "undo":
            return _undo(app)
        book = _book(app)
        if act == "save":
            return _save(app, book, path)
        if act == "add_sheet":
            page = book.Worksheets.Add(None, book.Worksheets.Item(book.Worksheets.Count))
            if name:
                page.Name = name[:31]
            result = {"status": "ok", "verified": not name or page.Name == name[:31], "sheet": page.Name}
            if grid:
                result.update(_write(book, page, range or "A1", grid))
            return result

        page = _sheet(book, sheet)
        if act == "rename_sheet":
            page.Name = name[:31]
            return {"status": "ok", "verified": page.Name == name[:31], "sheet": page.Name}
        if act == "append_row":
            if not grid:
                raise ExcelError("values is empty.")
            result = _append(book, page, grid)
        elif act == "write":
            if not range or not grid:
                raise ExcelError("write needs range (first cell) and values (rows of cells).")
            result = _write(book, page, range.split(":")[0], grid)
        elif act == "sort":
            result = _sorting(book, page, column or name, descending)
        elif act == "go_to":
            result = {"status": "ok", "verified": True, "range": range or "A1"}
        elif act == "clear":
            split_address(range)
            _remember(book, page, range)
            page.Range(range).ClearContents()
            empty = not any(any(_shown(v) for v in line) for line in _grid(page.Range(range).Value2))
            result = {"status": "ok" if empty else "error", "verified": empty, "cleared": range}
        elif act in {"insert_rows", "delete_rows"}:
            first, *_ = split_address(range if re.search(r"[A-Za-z]", range) else f"A{range}")
            how_many = max(1, min(200, int(count or 1)))
            rows = page.Range(f"{first}:{first + how_many - 1}")
            box = _used(page)
            address = _address(first, box[1], first + how_many - 1, box[3])
            gone = [f"{n}: {' | '.join(c)}" for n, c in _rows(page, split_address(address)) if any(c)][:15]
            saved = (address, _contents(page, address)) if act == "delete_rows" else None
            _history.append((book.Name, page.Name, f"row:{first}:{how_many}", saved))
            rows.Delete() if act == "delete_rows" else rows.Insert()
            result = {"status": "ok", "verified": True, "rows": f"{first}-{first + how_many - 1}"}
            if act == "delete_rows":
                result["deleted"] = gone
        elif act == "format":
            result = _format(app, page, range or _address(*_used(page)), options)
        else:  # chart
            box = split_address(range) if range else _table_box(page)
            area = page.Range(_address(*box))
            kind = _CHARTS.get(norm_text(str(options.get("chart_type") or "column")), 51)
            anchor = page.Range(f"{column_letters(box[3] + 2)}{box[0]}")
            shape = page.Shapes.AddChart2(-1, kind, anchor.Left, anchor.Top, 480, 288)
            shape.Chart.SetSourceData(area)
            if name:
                shape.Chart.HasTitle = True
                shape.Chart.ChartTitle.Text = name
            result = {"status": "ok", "verified": shape.Chart.SeriesCollection().Count > 0, "chart": shape.Name, "from": _address(*box)}
        with contextlib.suppress(Exception):  # show the user what changed
            page.Activate()
            app.Goto(page.Range(str(result.get("range") or range or "A1").split(":")[0]))
        return result


def _save(app: Any, book: Any, path: str) -> dict[str, Any]:
    if path:
        target = Path(path).expanduser()
        if not target.is_absolute():
            target = resolve_folder(str(target.parent)) / target.name if target.parent != Path(".") else target
        if not target.is_absolute():
            raise ExcelError("path must contain the folder: ask the user where to save.")
        if not target.suffix:
            target = target.with_suffix(".xlsx")
        if target.exists():
            raise ExcelError(f"'{target}' already exists: ask the user before replacing it, then use another name.")
        formats = {".xlsx": 51, ".xlsm": 52, ".csv": 62, ".xls": 56}
        if target.suffix.lower() == ".pdf":
            book.ExportAsFixedFormat(0, str(target))
        elif target.suffix.lower() in formats:
            book.SaveAs(str(target), formats[target.suffix.lower()])
        else:
            raise ExcelError("Use .xlsx, .xlsm, .csv or .pdf.")
        return {"status": "ok" if target.exists() else "error", "verified": target.exists(), "file": str(target)}
    if not book.Path:
        raise ExcelError("This workbook was never saved: ask the user where to save it and pass path.")
    book.Save()
    return {"status": "ok" if book.Saved else "error", "verified": bool(book.Saved), "file": book.FullName}


def sheet_facts() -> str:
    """Content of the sheet in front, as evidence for the verifier."""
    try:
        data = excel_read()
    except Exception:
        return ""
    lines = "\n".join(data["rows"][:40])
    return f"Facts read from the Excel sheet '{data['sheet']}' of '{data['workbook']}' (more reliable than the image), columns {data['columns']}:\n{lines}"
