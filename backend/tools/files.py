"""Finding files and answering the standard Open / Save as dialogs of Windows.

The dialog is driven through its own controls and not with the mouse: it works in any language and the file is then
looked for on disk, so "saved" is a fact.
"""

from __future__ import annotations

import ctypes
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.tools import win32
from backend.tools.uia import norm_text

_FOLDER_IDS = {
    "desktop": "B4BFCC3A-DB2C-424C-B029-7FE99A87C641",
    "documents": "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "downloads": "374DE290-123F-4565-9164-39C4925E467B",
    "pictures": "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "music": "4BD8D571-6D19-48D3-BE97-422220080E43",
    "videos": "18989B1D-99B5-455B-841C-AB7C74E4DDFC",
}
_FOLDER_NAMES = {
    "scrivania": "desktop", "documenti": "documents", "download": "downloads", "scaricati": "downloads", "immagini": "pictures",
    "foto": "pictures", "musica": "music", "video": "videos",
}  # fmt: skip
KINDS: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "document": (".docx", ".doc", ".odt", ".rtf", ".txt", ".md", ".pdf"),
    "spreadsheet": (".xlsx", ".xls", ".xlsm", ".csv", ".ods"),
    "presentation": (".pptx", ".ppt", ".odp"),
    "image": (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"),
    "video": (".mp4", ".mkv", ".mov", ".avi", ".webm"),
    "audio": (".mp3", ".wav", ".m4a", ".flac", ".ogg"),
    "archive": (".zip", ".rar", ".7z"),
    "folder": (),
}
_SKIPPED_DIRS = {"node_modules", ".git", ".venv", "venv", "__pycache__", "appdata", "$recycle.bin"}


class _Guid(ctypes.Structure):
    _fields_ = [("bytes", ctypes.c_ubyte * 16)]


def known_folder(name: str) -> Path:
    """Real position of a user folder: OneDrive often moves Desktop and Documents."""
    import uuid

    key = norm_text(name)
    key = _FOLDER_NAMES.get(key, key)
    if key in {"home", "user", "utente"}:
        return Path.home()
    if key not in _FOLDER_IDS:
        raise ValueError(f"Unknown folder '{name}'. Use {', '.join(_FOLDER_IDS)} or an absolute path.")
    if win32.IS_WINDOWS:
        guid = _Guid((ctypes.c_ubyte * 16)(*uuid.UUID(_FOLDER_IDS[key]).bytes_le))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0 and out.value:
            path = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
            return path
    return Path.home() / ("Movies" if win32.IS_MAC and key == "videos" else key.capitalize())


def resolve_folder(folder: str) -> Path:
    """'desktop', 'Documenti/Fatture' or an absolute path."""
    raw = (folder or "").strip().strip('"')
    if not raw:
        raise ValueError("folder is empty: ask the user where to save.")
    path = Path(os.path.expandvars(raw)).expanduser()
    if path.is_absolute():
        return path
    first, *rest = re.split(r"[\\/]+", raw)
    return known_folder(first).joinpath(*rest)


# ------------------------------------------------------------------ search


def _describe(path: Path) -> dict[str, Any] | None:
    try:
        info = path.stat()
    except OSError:
        return None
    entry: dict[str, Any] = {"path": str(path), "modified": datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M")}
    if path.is_file():
        entry["kb"] = max(1, round(info.st_size / 1024))
    return entry


def _indexed(words: list[str], extensions: tuple[str, ...], folder: Path | None, only_folders: bool, limit: int) -> list[Path]:
    """Asks the Windows search index: a tenth of a second for the whole user profile."""
    from backend.tools.system import com

    where = [f"System.FileName LIKE '%{w}%'" for w in words]
    if extensions:
        where.append("(" + " OR ".join(f"System.FileExtension = '{e}'" for e in extensions) + ")")
    if only_folders:
        where.append("System.ItemType = 'Directory'")
    scope = str(folder or Path.home()).replace("'", "''")
    where.append(f"SCOPE='file:{scope}'")
    where.append("NOT System.ItemUrl LIKE '%/AppData/%'")
    sql = f"SELECT TOP {limit} System.ItemUrl FROM SYSTEMINDEX WHERE {' AND '.join(where)} ORDER BY System.DateModified DESC"
    with com() as comtypes:
        link = comtypes.client.CreateObject("ADODB.Connection", dynamic=True)
        link.Open("Provider=Search.CollatorDSO;Extended Properties='Application=Windows';")
        try:
            rows = comtypes.client.CreateObject("ADODB.Recordset", dynamic=True)
            rows.Open(sql, link)
            found = []
            while not rows.EOF:
                url = str(rows.Fields.Item(0).Value)  # the "display" path is translated: C:\\Utenti does not exist
                found.append(Path(url.removeprefix("file:").lstrip("/").replace("/", "\\")))
                rows.MoveNext()
            return found
        finally:
            link.Close()


def _walk(words: list[str], extensions: tuple[str, ...], roots: list[Path], only_folders: bool, seconds: float) -> list[Path]:
    deadline = time.monotonic() + seconds
    found: list[Path] = []
    for root in roots:
        for base, folders, names in os.walk(root):
            folders[:] = [f for f in folders if f.lower() not in _SKIPPED_DIRS and not f.startswith(".")]
            for name in folders if only_folders else names:
                plain = norm_text(name)
                if all(w in plain for w in words) and (not extensions or name.lower().endswith(extensions)):
                    found.append(Path(base) / name)
            if time.monotonic() > deadline or len(found) > 3000:
                return found
    return found


def file_search(name: str = "", kind: str = "", folder: str = "", limit: int = 10) -> dict[str, Any]:
    """Files by name, kind and place, the most recent first."""
    key = norm_text(kind)
    if key and key not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}.")
    words = [w for w in re.split(r"[^\w.\-]+", norm_text(name)) if w and w != "*"]
    if not words and not key and not folder:
        raise ValueError("Pass a name, a kind or a folder.")
    place = resolve_folder(folder) if folder.strip() else None
    if place is not None and not place.is_dir():
        return {"status": "not_found", "error": f"The folder '{place}' does not exist."}
    extensions, only_folders = KINDS.get(key, ()), key == "folder"
    top = max(1, min(30, int(limit or 10)))

    found: list[Path] = []
    source = "index"
    try:
        found = _indexed([w.replace("'", "''").replace("%", "").replace("_", "[_]") for w in words], extensions, place, only_folders, top)
    except Exception:
        source = "disk"
    if not found:  # the index may be off, incomplete or not cover that folder
        source = "disk"
        roots = [place] if place else [known_folder(f) for f in ("desktop", "downloads", "documents", "pictures")]
        found = _walk(words, extensions, roots, only_folders, 4.0)
    seen: dict[str, dict[str, Any]] = {}
    for path in found:
        entry = _describe(path)
        if entry:
            seen[str(path).lower()] = entry
    files = sorted(seen.values(), key=lambda e: e["modified"], reverse=True)[:top]
    result: dict[str, Any] = {"status": "ok" if files else "not_found", "count": len(files), "files": files, "searched": source}
    if files:
        result["note"] = "Newest first. Open one with desktop_open_app_or_url(path). If several fit the request, ask which one."
    return result


# ------------------------------------------------------------------ Open / Save as dialogs


def _children(hwnd: int) -> list[int]:
    from ctypes import wintypes

    found: list[int] = []

    def _cb(child: int, _lparam: int) -> bool:
        found.append(int(child))
        return True

    win32._user32.EnumChildWindows(wintypes.HWND(hwnd), win32._ENUMPROC(_cb), 0)
    return found


def _control_text(hwnd: int) -> str:
    length = win32._send(hwnd, 0x000E, None, None)
    if not 0 < length < 5000:
        return ""
    buf = ctypes.create_unicode_buffer(length + 2)
    win32._send(hwnd, 0x000D, ctypes.c_size_t(length + 1), buf)
    return buf.value


def _name_field(dialog: int) -> int:
    """The file name box: the only Edit inside a combo box that sits at the bottom of the dialog."""
    boxes = []
    for child in _children(dialog):
        if win32.window_class(child) != "Edit" or not win32._user32.IsWindowVisible(child):
            continue
        rect = win32.window_rect(child)
        parent = int(win32._user32.GetAncestor(child, 1) or 0)
        if rect and win32.window_class(parent) in {"ComboBox", "FloatNotifySink", "ComboBoxEx32"}:
            boxes.append((rect[1], child))
    return max(boxes)[1] if boxes else 0


def find_dialog() -> int:
    """The Open / Save as dialog on screen, if there is one."""
    for hwnd in win32.top_level_windows():
        if win32.window_class(hwnd) == "#32770" and _name_field(hwnd):
            return hwnd
    return 0


def _message_box(owner_pid: int, not_this: int) -> tuple[int, str]:
    """A question or an error shown by the same program ('already exists, replace it?')."""
    for hwnd in win32.top_level_windows():
        if hwnd == not_this or win32.window_pid(hwnd) != owner_pid or win32.window_class(hwnd) != "#32770":
            continue
        texts = [_control_text(c) for c in _children(hwnd) if win32.window_class(c) == "Static"]
        text = " ".join(t for t in texts if t.strip()) or win32.window_title(hwnd)
        return hwnd, " ".join(text.split())
    return 0, ""


def _press_ok(dialog: int) -> None:
    button = win32._user32.GetDlgItem(ctypes.c_void_p(dialog), 1)  # IDOK, whatever its caption says
    win32._user32.PostMessageW(dialog, 0x0111, 1, button or 0)  # WM_COMMAND


def file_dialog(folder: str, name: str = "", overwrite: bool = False) -> dict[str, Any]:
    """Completes the dialog in front with a full path and proves the outcome on disk."""
    dialog = find_dialog()
    if not dialog:
        return {
            "status": "not_found",
            "error": "No Open or Save as window is on screen. Open it first with the program's own command (Save as), or press "
            "the right button: Office programs show it with F12.",
        }
    field = _name_field(dialog)
    title = win32.window_title(dialog)
    suggested = _control_text(field).strip().strip('"')
    place = resolve_folder(folder)
    file_name = (name or "").strip().strip('"') or Path(suggested).name
    if not file_name:
        return {"status": "error", "error": "The dialog suggests no name: pass one."}
    if re.search(r'[<>:"/\\|?*]', file_name):
        return {"status": "error", "error": f"'{file_name}' is not a valid file name: these characters are not allowed: < > : \" / \\ | ? *"}
    if not place.is_dir():
        return {"status": "error", "error": f"The folder '{place}' does not exist. Create it with shell_run if the user wants, or ask."}
    if not Path(file_name).suffix and Path(suggested).suffix:
        file_name += Path(suggested).suffix
    path = place / file_name
    saving = _is_saving(dialog, title)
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

    pid = win32.window_pid(dialog)
    win32._send(field, 0x000C, None, ctypes.c_wchar_p(str(path)))  # WM_SETTEXT
    if _control_text(field) != str(path):
        return {"status": "error", "error": "The file name field did not accept the path."}
    _press_ok(dialog)

    deadline = time.monotonic() + 12
    confirmed = False
    while time.monotonic() < deadline:
        time.sleep(0.08)
        box, text = _message_box(pid, dialog)
        if box:
            if saving and overwrite and existed and not confirmed:
                confirmed = True
                win32.force_foreground(box)
                _confirm_replace(box)
                continue
            return {"status": "error", "error": f"The program answered: {text[:300]}", "note": "The message is still open: read it and choose with the user."}
        if win32.window_gone(dialog):
            break
    else:
        return {"status": "error", "error": "The dialog is still open: it did not accept the path."}
    if not saving:
        return {"status": "ok", "opened": str(path), "verified": True}

    while time.monotonic() < deadline:
        written = _existing(path)
        if written and (not existed or written.stat().st_mtime > before):
            return {"status": "ok", "verified": True, "saved": str(written), "replaced": bool(existed)}
        time.sleep(0.1)
    return {"status": "warning", "verified": False, "warning": f"The dialog closed but '{path}' is not on disk yet (a download may still be running)."}


def _existing(path: Path) -> Path | None:
    """The program may add its own extension to a name written without one."""
    if path.is_file():
        return path
    if path.suffix:
        return None
    return next((p for p in path.parent.glob(f"{path.name}.*") if p.stem == path.name), None)


_SAVE_RE = re.compile(r"\b(?:sav|salv|export|esport|stamp|print|scaric|download)", re.IGNORECASE)


def _is_saving(dialog: int, title: str) -> bool:
    """The button IDOK says Save or Open; the title helps where it is customised."""
    button = win32._user32.GetDlgItem(ctypes.c_void_p(dialog), 1)
    caption = _control_text(int(button or 0)).replace("&", "") if button else ""
    if re.search(r"\b(?:apri|open|seleziona|select|scegli|choose|carica|upload)", caption, re.IGNORECASE):
        return False
    return bool(_SAVE_RE.search(caption) or _SAVE_RE.search(title))


def _confirm_replace(box: int) -> None:
    """'Yes' of the replace question: IDYES (6), or the first button of the newer style."""
    for ident in (6, 1):
        button = win32._user32.GetDlgItem(ctypes.c_void_p(box), ident)
        if button:
            win32._user32.PostMessageW(int(button), 0x00F5, 0, 0)  # BM_CLICK
            return
    from backend.tools import uia

    for control in uia.collect_window(box, (0, 0, 100_000, 100_000)):
        if control["type"] == "Button" and norm_text(control["name"]) in {"si", "sì", "yes", "sostituisci", "replace"}:
            import pyautogui

            pyautogui.click(control["x_px"], control["y_px"])
            return


if win32.IS_MAC:
    from backend.tools.mac import files as _mac

    _indexed, file_dialog = _mac.indexed, _mac.file_dialog
