"""Tools for everyday office work: declarations for the model and the functions behind them.

They act through the program's own interfaces (Office, Windows, service addresses) instead of clicks, so they are exact,
fast and give back proof of what happened.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from google.genai import types

from backend import memory, presence, reminders
from backend.config import AppSettings
from backend.plans import calendars, mail, store
from backend.tools import desktop, files, slides, spreadsheet, system, web, win32

_TYPES = {
    "str": types.Type.STRING, "int": types.Type.INTEGER, "num": types.Type.NUMBER, "bool": types.Type.BOOLEAN,
}  # fmt: skip


def _schema(kind: str, about: str = "", choices: list[str] | None = None) -> types.Schema:
    if kind == "rows":
        cells = types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING))
        return types.Schema(type=types.Type.ARRAY, items=cells, description=about)
    return types.Schema(type=_TYPES[kind], description=about or None, enum=choices)


def _tool(name: str, about: str, required: list[str] | None = None, /, **fields: Any) -> types.FunctionDeclaration:
    properties = {key: _schema(*(value if isinstance(value, tuple) else (value,))) for key, value in fields.items()}
    return types.FunctionDeclaration(
        name=name,
        description=about,
        parameters=types.Schema(type=types.Type.OBJECT, properties=properties, required=required or None),
    )


DECLARATIONS: list[types.FunctionDeclaration] = [
    _tool(
        "web_search",
        "Searches the web and returns the answer or the text of the results, in 2-4 s. First choice for questions about facts, news, "
        "prices, opening hours, and whenever the user asks to look something up. It may open a new tab, never the page in use.",
        ["query"],
        query=("str", "What to find, with names, place and period when they matter"),
    ),
    _tool(
        "dom_read_page",
        "Reads the text of the web page in front (a mail, an article, a chat, search results), without menus. Use it to read, summarise or "
        "find something in a page; dom_list_elements is for clicking.",
        filter_text=("str", "Only the lines around this text"),
        start=("int", "Where to continue: the value of more_from"),
    ),
    _tool(
        "open_draft",
        "Opens a mail, a chat message or a meeting already filled in, exactly, without sending anything. Use it for every new mail and "
        "every new event. meet_now starts a video call at once.",
        ["kind"],
        kind=("str", "", web.DRAFT_KINDS),
        service=("str", "email: gmail (default), outlook_web, outlook_work, mail_app. meeting: google_calendar (default), outlook_calendar, teams. whatsapp/telegram: app (default), web", web.DRAFT_SERVICES),
        to=("str", "Mail addresses separated by commas; for whatsapp the number with country code; for telegram the @username. Never invented"),
        cc="str",
        subject=("str", "Subject of the mail or title of the meeting"),
        text=("str", "Body of the mail, message, or notes of the meeting"),
        start=("str", "Meeting only: local date and time, 2026-03-31T15:00"),
        minutes=("int", "Meeting only: length (default 60)"),
        place="str",
    ),
    _tool(
        "file_search",
        "Finds files and folders by name, kind and place, the newest first, in a moment. Use it instead of shell_run to look for files.",
        name=("str", "Words of the name"),
        kind=("str", "", list(files.KINDS)),
        folder=("str", "desktop, documents, downloads, pictures, 'documents/Fatture' or an absolute path. Empty: everywhere"),
        limit="int",
    ),
    _tool(
        "file_dialog",
        "Completes the Windows 'Save as' or 'Open' window that is on screen: writes folder and name, confirms, and checks the file on disk. "
        "If the user did not say where to save, ask them first.",
        ["folder"],
        folder=("str", "desktop, documents, downloads, pictures, 'documents/Fatture' or an absolute path"),
        name=("str", "File name; empty keeps the one suggested"),
        overwrite=("bool", "true only after the user agreed to replace the existing file"),
    ),
    _tool(
        "excel_read",
        "Reads the open Excel workbook: cells as shown, sheets, selection. Call it before changing anything.",
        range=("str", "Such as A1:F40; empty: the whole sheet"),
        sheet=("str", "Empty: the one in front"),
        find=("str", "Only the rows containing this text, with the headings"),
    ),
    _tool(
        "excel_edit",
        "Changes the open Excel workbook and reads the result back. write: values from the cell in range. append_row: new rows under the "
        "table. clear, insert_rows, delete_rows, format, sort (column), chart (range), add_sheet, rename_sheet, go_to, new, undo (your own "
        "changes: Ctrl+Z does not work on them), save (path only for a new file; .pdf exports).",
        ["action"],
        action=("str", "", spreadsheet.EXCEL_ACTIONS),
        range=("str", "Cell or range, such as B2 or A2:D9; for rows the row number"),
        values=("rows", "Rows of cells. Formulas start with = and use English names and commas"),
        sheet="str",
        name=("str", "Name of the sheet, or title of the chart"),
        column=("str", "sort: heading or letter"),
        descending="bool",
        count=("int", "How many rows to insert or delete"),
        path=("str", "save: folder and name, such as documents/conti.xlsx"),
        number_format=("str", "currency, percent, date, integer, decimal, text or an Excel code"),
        bold="bool",
        color=("str", "Text colour, name or RRGGBB"),
        fill=("str", "Cell colour"),
        align=("str", "", ["left", "center", "right"]),
        chart_type=("str", "", ["column", "bar", "line", "pie"]),
    ),
    _tool(
        "slides_read",
        "Reads the open PowerPoint presentation: numbered slides and boxes with their text. Call it before changing anything.",
        slide=("int", "One slide in full, with notes; empty: all in short"),
    ),
    _tool(
        "slides_edit",
        "Changes the open PowerPoint presentation and reads the result back. add_slide (title, text with one line per point, layout, "
        "position), set_text (slide, box, text), replace_text (find, text), format, add_text_box, add_image (path), set_notes, delete_shape, "
        "duplicate_slide, move_slide (position), delete_slide, undo, show, end_show, new, save (path only for a new file; .pdf exports).",
        ["action"],
        action=("str", "", slides.SLIDES_ACTIONS),
        slide=("int", "Slide number; empty: the one in front"),
        box=("str", "Number from slides_read, or title, body, subtitle"),
        title="str",
        text="str",
        find="str",
        layout=("str", "", ["title", "content", "two_columns", "section", "title_only", "blank"]),
        position="int",
        path="str",
        bold="bool",
        italic="bool",
        size="num",
        color="str",
        align=("str", "", ["left", "center", "right", "justify"]),
    ),
    _tool(
        "pc_check",
        "Health check of the PC in 3 s, reading only: disks, space, memory, network, antivirus, firewall, devices, crashes, updates, battery.",
    ),
    _tool(
        "system_control",
        "Volume, brightness, media keys, dark or light theme, screenshot to file, show the desktop, open a page of Windows Settings. "
        "volume and brightness without value only read it.",
        ["action"],
        action=("str", "", system.SYSTEM_ACTIONS),
        value=("int", "0-100 for volume and brightness; the step for volume_up and volume_down"),
        page=("str", "open_settings only", list(system.SETTINGS_PAGES)),
    ),
    _tool(
        "window_arrange",
        "Maximizes, minimizes, restores a window or puts it on one half of the screen. Two windows side by side: one call with left, one with right.",
        ["layout"],
        layout=("str", "", system.LAYOUTS),
        title=("str", "Part of the window title; empty: the one in front"),
    ),
    _tool(
        "memory_update",
        "Remembers or forgets one lasting fact about the user: preferences, usual folders, who is who, which program they mean. Use it when "
        "they say 'remember', correct a habit of yours, or state a preference. Never passwords or bank data.",
        ["action"],
        action=("str", "", ["remember", "forget"]),
        note=("str", "One short sentence; for forget, words of the note"),
        replaces=("str", "remember: words of the old note this one corrects"),
    ),
    _tool(
        "reminder",
        "Sets, lists or cancels reminders and timers, said aloud when due.",
        ["action"],
        action=("str", "", ["set", "list", "cancel"]),
        text=("str", "What to remind"),
        minutes=("num", "From now"),
        at=("str", "Or local date and time, 2026-03-31T15:00"),
    ),
    _tool(
        "calendar_read",
        "Reads the user's appointments in a moment, without opening anything. First choice for 'what do I have today', 'am I free on Thursday', 'when is the meeting with...'.",
        start=("str", "First day, 2026-03-31; empty: today"),
        days=("int", "How many days from there: 1 (default) to 62"),
    ),
    _tool(
        "schedule",
        "What LiveGravity does by itself at a given time, once or repeatedly, also while nobody is there. what: report (appointments, reminders and whatever else is asked in "
        "text, such as weather or news), reminder (says or writes text), job (does the technical work described in text, like work_start: no screen, no mouse). "
        "A one-off reminder is the tool reminder.",
        ["action"],
        action=("str", "", ["set", "list", "cancel", "pause", "resume", "run_now"]),
        what=("str", "", store.WHAT),
        text=("str", "job: everything that is needed, because whoever does it has not heard the user. reminder: the words to say, such as 'Pay the rent'. report: only what is wanted "
              "besides appointments and reminders, which are always there, such as 'weather in Rome'; empty if nothing else"),
        time=("str", "Local time, 08:00"),
        days=("str", "every_day (default), weekdays, weekend, or mon,tue,wed,thu,fri,sat,sun"),
        month_day=("int", "Instead of days: the day of every month"),
        date=("str", "Instead of days: only once, 2026-03-31"),
        deliver=("str", "Where the result goes: telegram, email, here, or two separated by a comma. Empty: Telegram if connected, then e-mail, then here"),
        about=("str", "report: which day it is about", ["today", "tomorrow"]),
        level=("str", "job: as in work_start", ["simple", "complex", "very_complex"]),
        only_on_time=("bool", "true: not done at all if the PC was off at that time. Default: done as soon as possible"),
        which=("str", "cancel, pause, resume, run_now: its id, or words of it"),
    ),
]
NAMES: set[str] = {d.name or "" for d in DECLARATIONS}

# Change what is on screen: a fresh frame and a check follow them.
SCREEN_TOOLS: set[str] = {"open_draft", "file_dialog", "excel_edit", "slides_edit", "window_arrange"}
MUTATING_TOOLS: set[str] = SCREEN_TOOLS | {"system_control", "memory_update", "schedule"}
# They use neither the mouse nor the window in front.
UNQUEUED_TOOLS: set[str] = {"file_search", "pc_check", "memory_update", "reminder", "calendar_read", "schedule"}
# They depend on what may have been connected in the settings a moment ago.
NEED_FRESH_SETTINGS: set[str] = {"calendar_read", "schedule"}

# They talk to the program itself: a locked screen is no obstacle.
WORK_WHEN_LOCKED: set[str] = {"web_search", "excel_read", "excel_edit", "slides_read", "slides_edit", "system_control"}


def needs_approval(name: str, args: dict[str, Any]) -> bool:
    """Smart mode: what cannot be taken back, or is noticed by other people."""
    action = str(args.get("action") or "")
    if name == "excel_edit":
        return action in {"delete_rows", "clear"} or (action == "save" and not args.get("path"))
    if name == "slides_edit":
        return action == "delete_slide" or (action == "save" and not args.get("path"))
    if name == "schedule":  # it will be done while nobody is watching
        return action == "set" and args.get("what") == "job" and not store.already(args)
    if name == "file_dialog":
        return bool(args.get("overwrite"))
    return name == "open_draft" and args.get("kind") == "meet_now"


def _arrange(title: str, layout: str) -> dict[str, Any]:
    if title.strip():
        matches = desktop._match_windows(title)
        if not matches:
            return {"status": "not_found", "query": title, "open_windows": desktop._open_titles()}
        hwnd = matches[0]["hwnd"]
    else:
        hwnd = win32.target_hwnd()
    return {**system.arrange_window(hwnd, layout), "window": win32.window_title(hwnd)}


def _remember(args: dict[str, Any]) -> dict[str, Any]:
    note = str(args.get("note") or "")
    if args.get("action") == "forget":
        return memory.forget(note)
    return memory.remember(note, str(args.get("replaces") or ""))


def _remind(args: dict[str, Any], language: str) -> dict[str, Any]:
    action = args.get("action")
    if action == "list":
        return {"status": "ok", "reminders": reminders.listing()}
    if action == "cancel":
        return reminders.cancel(str(args.get("text") or ""))
    return reminders.add(str(args.get("text") or ""), str(args.get("at") or ""), float(args.get("minutes") or 0), language)


def _missing(ways: list[str], settings: AppSettings) -> str:
    if "telegram" in ways and not (settings.telegram_token and settings.telegram_chat):
        return "Telegram is not connected: the user can connect it in Settings, under 'From your phone'. Offer another way meanwhile."
    if "email" in ways and not mail.ready(settings):
        return "The user's e-mail is not set: they can add it in Settings, under Scheduled. Offer another way meanwhile."
    return ""


def _schedule(args: dict[str, Any], settings: AppSettings) -> dict[str, Any]:
    action, language = str(args.get("action") or ""), settings.language
    keep = ("id", "what", "text", "when", "next", "on", "deliver")
    if action == "list":
        return {"status": "ok", "plans": [{**{k: p[k] for k in keep}, "last_outcome": (p.get("outcome") or {}).get("text", "")[:200]} for p in store.shown(language)]}
    if action == "set":
        plan = store.add(
            str(args.get("what") or "job"), str(args.get("text") or ""), str(args.get("time") or ""), str(args.get("days") or ""), int(args.get("month_day") or 0),
            str(args.get("date") or ""), str(args.get("deliver") or ""), str(args.get("about") or "today"), str(args.get("level") or "complex"), bool(args.get("only_on_time")),
            refuse=lambda p: _missing(p["deliver"], settings),
        )  # fmt: skip
        shown = next(p for p in store.shown(language) if p["id"] == plan["id"])
        ways = plan["deliver"] or (["telegram"] if not _missing(["telegram"], settings) else ["email"] if mail.ready(settings) else ["here"])
        notes = []
        if not presence.silent:
            notes.append("It is done only while LiveGravity is running: tell the user that Silent mode, in Settings, keeps it running with the window closed.")
        if plan["what"] == "report" and not settings.calendar_addresses:
            notes.append("No calendar is connected yet, so the appointments would be missing: tell the user to add it in Settings, under Scheduled.")
        return {"status": "ok", "verified": True, "plan": {k: shown[k] for k in keep}, "result_goes": ways, **({"notes": notes} if notes else {})}
    plan_found = store.find(str(args.get("which") or args.get("text") or ""))
    if plan_found is None:
        return {"status": "not_found", "error": "No single plan matches.", "plans": [{k: p[k] for k in keep} for p in store.shown(language)]}
    if action == "cancel":
        store.remove(plan_found["id"])
    elif action == "run_now":
        store.change(plan_found["id"], asked=True)
        return {"status": "ok", "note": "It starts within a few seconds, and the result arrives as usual. Do not wait for it."}
    else:
        store.change(plan_found["id"], on=action == "resume")
    return {"status": "ok", "verified": True, action: {k: plan_found[k] for k in ("id", "what", "text", "time")}}


async def run(name: str, args: dict[str, Any], settings: AppSettings, quiet: bool = False) -> dict[str, Any]:
    """`quiet`: the user is not in front of the screen, so nothing is opened only to look something up."""
    clean = {k: v for k, v in args.items() if v is not None}
    in_thread: dict[str, Callable[[], dict[str, Any]]] = {
        "file_search": lambda: files.file_search(**clean),
        "file_dialog": lambda: files.file_dialog(**clean),
        "excel_read": lambda: spreadsheet.excel_read(**clean),
        "excel_edit": lambda: spreadsheet.excel_edit(**clean),
        "slides_read": lambda: slides.slides_read(int(clean.get("slide") or 0)),
        "slides_edit": lambda: slides.slides_edit(**clean),
        "pc_check": lambda: system.pc_check(settings.language),
        "system_control": lambda: system.system_control(**clean),
        "window_arrange": lambda: _arrange(str(clean.get("title") or ""), str(clean.get("layout") or "")),
        "memory_update": lambda: _remember(clean),
        "reminder": lambda: _remind(clean, settings.language),
        "calendar_read": lambda: calendars.for_model(settings.calendar_addresses, str(clean.get("start") or ""), int(clean.get("days") or 1), settings.language),
        "schedule": lambda: _schedule(clean, settings),
    }
    direct: dict[str, Callable[[], Awaitable[dict[str, Any]]]] = {
        "dom_read_page": lambda: web.browser_dom.dom_read_page(int(clean.get("start") or 0), str(clean.get("filter_text") or ""), settings.cdp_port),
        "web_search": lambda: web.web_search(
            str(clean.get("query") or ""), settings.gemini_api_key, settings.gemini_grounding_model, settings.language, settings.cdp_port, quiet
        ),
        "open_draft": lambda: web.open_draft(language=settings.language, port=settings.cdp_port, **clean),
    }
    if name in direct:
        return await direct[name]()
    return await asyncio.to_thread(in_thread[name])
