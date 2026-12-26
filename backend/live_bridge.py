from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from backend import app_guides, assistant_tools, memory, reminders
from backend.config import AUTO_MODEL, AppSettings, SafetyMode
from backend.journal import Journal
from backend.prompts import REMOTE_INSTRUCTIONS, SYSTEM_INSTRUCTIONS
from backend.tools import anchors, banner, browser_dom, desktop, grounding, office, pixels, recording, shell, skills, som, system, web, win32
from backend.verification import (
    MAX_CORRECTIONS,
    MAX_REFUSED,
    TaskTracker,
    announces_action,
    asks_to_remember,
    correction_message,
    halt_message,
    promise_message,
    restart_message,
)
from backend.voice_message import MAX_SECONDS as MAX_VOICE_SECONDS
from backend.voice_message import SpeechGate, closeness, says
from backend.work import jobs, servers

PREFIX_AUDIO = 0x01
PREFIX_VIDEO = 0x02
APPROVAL_TIMEOUT_SECONDS = 60.0
REMOTE_APPROVAL_SECONDS = 300.0  # a phone may be in a pocket
MAX_SEQUENCE_STEPS = 12
SHELL_QUEUE_SECONDS = 4.0  # a slower command goes on by itself and lets the other tools work
MAX_SCROLL_SCREENS = 20
MAX_TOOL_SECONDS = 90.0  # no tool may keep the mouse and the keyboard for longer, whatever happens to it
PROMISE_SECONDS = 2.5  # after "I'm scrolling down" with no action at all
SPEAK_SECONDS = 4.0  # to begin saying a voice message, before being reminded
STALL_SECONDS = 9.0  # silence after a tool result: the Live model sometimes forgets to go on
MAX_RECONNECTS = 4
# Quotas are counted per model: when the chosen one is exhausted the conversation continues on the next.
# With the "auto" setting it starts from the first one.
FALLBACK_LIVE_MODELS: tuple[str, ...] = (
    "gemini-live-1",
    "gemini-4-live",
    "gemini-3.8-live",
    "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-latest",
)
_MODEL_GONE_RE = re.compile(r"quota|is not found for api version|not supported for bidi|model.{0,40}no longer available", re.IGNORECASE)

# Tools that change what is on screen: a fresh frame follows each of them.
SCREEN_TOOLS: set[str] = desktop.MUTATING_DESKTOP_TOOLS | {
    "dom_click",
    "dom_fill",
    "dom_navigate",
    "dom_switch_tab",
    "desktop_click_mark",
    "desktop_fill_mark",
    "anchor_click",
    "desktop_run_sequence",
    "word_format",
    "word_edit",
    "office_command",
    "voice_message",
} | assistant_tools.SCREEN_TOOLS
ALL_MUTATING_TOOLS: set[str] = (SCREEN_TOOLS - {"dom_switch_tab"}) | {"work_start", "shell_run", "skill_save", "skill_delete"} | assistant_tools.MUTATING_TOOLS

HIGH_IMPACT_TOOLS: set[str] = {
    "shell_run",
    "work_start",
    "desktop_close_window",
    "desktop_open_app_or_url",
    "skill_delete",
}

# Long or passive tools may overlap; everything else shares one mouse, one keyboard and one screen.
UNQUEUED_TOOLS: set[str] = {
    "work_start",
    "work_status",
    "work_stop",
    "work_answer",
    "phone_send",
    "skill_list",
    "skill_read",
    "skill_save",
    "skill_delete",
    "anchor_list",
} | assistant_tools.UNQUEUED_TOOLS
ECHO_RESULT: dict[str, Any] = {
    "status": "not_repeated",
    "note": "You sent this same request twice before seeing the first result, so it was carried out only once. "
    "Read the result of the first one and go on from there.",
}
# Tools that act on the focused window and must not hit LiveGravity's own console.
FOCUS_TOOLS: set[str] = {
    "desktop_click_element",
    "desktop_click_mark",
    "desktop_fill_mark",
    "desktop_type_text",
    "desktop_press_hotkey",
    "desktop_som_snapshot",
    "desktop_read_screen",
    "desktop_run_sequence",
    "desktop_select_text",
    "office_command",
    "voice_message",
}
# Window tools are a poor substitute on a page that the browser bridge can drive.
WEB_REDIRECTED_TOOLS: set[str] = {"desktop_list_elements", "desktop_som_snapshot", "desktop_click_element"}
_SEND_RE = re.compile(r"^(?:text:)?\s*(?:invia|send|inoltra|forward)\b", re.IGNORECASE)
# Only a real click opens these: the browser ignores a scripted one.
_FILE_PICKER_RE = re.compile(r"\b(?:alleg|attach|carica|upload|sfoglia|browse|scegli file|choose file|importa|import)", re.IGNORECASE)
CLICK_TOOLS: set[str] = {
    "desktop_click",
    "desktop_click_element",
    "desktop_locate_and_click",
    "desktop_click_mark",
    "anchor_click",
}

# Whole words only: "Display", "Sender" or "Pagina" are harmless.
_COMMIT_RE = re.compile(
    r"\b(?:salva|salvare|save|elimina|eliminare|delete|cancella|cancellare|rimuovi|rimuovere|remove|svuota|"
    r"conferma|confermare|confirm|submit|scarica|download|invia|inviare|send|paga|pagare|pay|acquista|acquistare|"
    r"trasferisci|trasferire|transfer|bonifico|firma|firmare|sign(?! in)|prenota|prenotare|book now|disdici|disdire|abbonati|subscribe|"
    r"approva|approvare|approve|inoltra|inoltrare|forward|rispondi a tutti|reply all|archivia|archive|"
    r"compra|buy|registra|registrare|register|contabilizza|contabilizzare|ordina ora|place order|emetti|emettere|pubblica|pubblicare|publish|disinstalla|uninstall|formatta)\b",
    re.IGNORECASE,
)
_DESTRUCTIVE_RE = re.compile(
    r"\b(?:elimina|eliminare|delete|cancella|cancellare|rimuovi|rimuovere|remove|svuota|annulla ordine|formatta|disinstalla|uninstall)\b",
    re.IGNORECASE,
)
_COMMIT_HOTKEYS: tuple[frozenset[str], ...] = (
    frozenset({"alt", "f4"}),
    frozenset({"ctrl", "s"}),
    frozenset({"ctrl", "enter"}),
    frozenset({"shift", "delete"}),
)


def _is_commit_hotkey(keys: Any) -> bool:
    try:
        pressed = frozenset(desktop.normalize_keys(list(keys or [])))
    except (ValueError, TypeError):
        return False
    return any(combo <= pressed for combo in _COMMIT_HOTKEYS)


GUIDED_TOOLS: set[str] = {
    "dom_navigate", "dom_switch_tab", "browser_navigate", "desktop_open_app_or_url", "desktop_focus_window", "dom_list_elements",
    "dom_read_page",
}  # fmt: skip


def _message_shown(text: Any, result: dict[str, Any]) -> bool:
    shown = pixels.fold(" ".join(result.get("screen_now_shows") or []))
    return bool(shown) and pixels.fold(str(text or ""))[:60] in shown


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def build_tool_declarations() -> list[types.FunctionDeclaration]:
    return [
        types.FunctionDeclaration(
            name="desktop_get_info",
            description="Legge risoluzione del monitor primario, posizione attuale del cursore (pixel e 0..1000) e titolo della finestra attiva.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="desktop_list_elements",
            description="Lists the real controls of the active window (buttons, menus, fields with their current value, checkboxes with their state). Each id works directly with desktop_click_mark / desktop_fill_mark.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "filter_text": types.Schema(type=types.Type.STRING, description="Filtro testo opzionale sul nome del controllo"),
                    "max_elements": types.Schema(type=types.Type.INTEGER, description="Numero massimo elementi (default 40)"),
                    "scope": types.Schema(
                        type=types.Type.STRING,
                        description="Ambito ricerca: auto (finestra attiva + icone Desktop + taskbar), foreground, desktop_icons o desktop",
                        enum=["auto", "foreground", "desktop_icons", "desktop"],
                    ),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_click_element",
            description="First choice in Windows apps: finds a real control by its caption (e.g. 'Salva', 'Cerca') and clicks its exact centre. Returns 'ambiguous' with mark ids when several controls share the caption.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "name": types.Schema(type=types.Type.STRING, description="Nome o testo visibile del pulsante/controllo"),
                    "control_type": types.Schema(type=types.Type.STRING, description="Tipo opzionale (es. Button, Edit, MenuItem, TabItem, Hyperlink)"),
                    "button": types.Schema(type=types.Type.STRING, enum=["left", "right", "middle"]),
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Numero di clic (1..3)"),
                    "scope": types.Schema(type=types.Type.STRING, enum=["auto", "foreground", "desktop_icons", "desktop"]),
                },
                required=["name"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_locate_and_click",
            description="Visual fallback (~2 s): finds the described element on a full-resolution screenshot, zooms in to refine it and clicks its centre. Use when the element has no readable caption.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="Descrizione visiva precisa dell'elemento e della sua posizione (es. 'icona ingranaggio Impostazioni in alto a destra')"),
                    "button": types.Schema(type=types.Type.STRING, enum=["left", "right", "middle"]),
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Numero di clic (1..3)"),
                },
                required=["target"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_click",
            description="Last resort: clicks at normalized coordinates (0..1000) of the primary monitor. A near miss is corrected to the closest control.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "x": types.Schema(type=types.Type.INTEGER, description="Coordinata X normalizzata (0..1000)"),
                    "y": types.Schema(type=types.Type.INTEGER, description="Coordinata Y normalizzata (0..1000)"),
                    "button": types.Schema(
                        type=types.Type.STRING,
                        description="Pulsante mouse: left, right o middle",
                        enum=["left", "right", "middle"],
                    ),
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Numero di clic (1..3)"),
                },
                required=["x", "y"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_move",
            description="Sposta il cursore del mouse alle coordinate normalizzate (0..1000) senza cliccare.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "x": types.Schema(type=types.Type.INTEGER, description="Coordinata X normalizzata (0..1000)"),
                    "y": types.Schema(type=types.Type.INTEGER, description="Coordinata Y normalizzata (0..1000)"),
                },
                required=["x", "y"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_drag",
            description="Trascina con il pulsante sinistro da (from_x, from_y) a (to_x, to_y) in coordinate normalizzate (0..1000).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "from_x": types.Schema(type=types.Type.INTEGER),
                    "from_y": types.Schema(type=types.Type.INTEGER),
                    "to_x": types.Schema(type=types.Type.INTEGER),
                    "to_y": types.Schema(type=types.Type.INTEGER),
                    "duration": types.Schema(type=types.Type.NUMBER, description="Durata trascinamento in secondi (0.1..2.0)"),
                },
                required=["from_x", "from_y", "to_x", "to_y"],
            ),
        ),
        types.FunctionDeclaration(
            name="voice_message",
            description=(
                "Records and sends a voice message in the chat that is open, in Telegram, WhatsApp, Signal or any other chat program or page: "
                "presses the microphone button, records while someone speaks, sends at the end. speaker='assistant', the usual one ('send Anna a "
                "voice message saying...'): you say the message aloud right after the result, and the PC's microphone picks up your voice from "
                "the speakers. speaker='user', only if they want to dictate it with their own voice: it ends by itself when they pause. Open the "
                "right chat first; the message box must be empty. The user's microphone is switched off and on again by itself: do nothing about it."
            ),
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "speaker": types.Schema(type=types.Type.STRING, enum=["user", "assistant"], description="Whose voice is recorded"),
                    "text": types.Schema(
                        type=types.Type.STRING,
                        description="Required with speaker='assistant': the exact words of the message, addressed to who receives it. Say them right after the result",
                    ),
                    "target": types.Schema(type=types.Type.STRING, description="Only if the button is not found: what it looks like and where it is"),
                    "seconds": types.Schema(type=types.Type.NUMBER, description="Only for speaker='user' and if the user gave an exact length"),
                },
                required=["speaker"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_type_text",
            description="Inserts text (any Unicode) into the focused field and reads it back: check 'text_verified'.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "text": types.Schema(type=types.Type.STRING, description="Testo da inserire"),
                    "press_enter": types.Schema(type=types.Type.BOOLEAN, description="Premere Invio dopo il testo"),
                },
                required=["text"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_press_hotkey",
            description="Preme un tasto o combinazione di tasti (es. ['ctrl','s'], ['alt','tab'], ['enter']).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "keys": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(type=types.Type.STRING),
                        description="Lista di 1..4 nomi tasto",
                    ),
                },
                required=["keys"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_scroll",
            description="Scrolls the page or list under the mouse. down = towards the end of the page, up = back to the beginning. To reach a section or an item further on ('scroll down to the posts') make ONE call with until_text: it scrolls by itself until that text appears.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "direction": types.Schema(type=types.Type.STRING, enum=["down", "up"], description="down shows what comes after, up what comes before"),
                    "amount": types.Schema(type=types.Type.STRING, enum=["little", "page", "end"], description="little = a few lines, page = almost one screen (default), end = as far as possible"),
                    "until_text": types.Schema(type=types.Type.STRING, description="Keep scrolling until one of these words or titles appears, in the language of the page, alternatives separated by |. On a LinkedIn profile the posts are under 'Attività' / 'Activity': 'Post|Attività'"),
                    "x": types.Schema(type=types.Type.INTEGER, description="Coordinata X opzionale (0..1000)"),
                    "y": types.Schema(type=types.Type.INTEGER, description="Coordinata Y opzionale (0..1000)"),
                },
                required=["direction"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_open_app_or_url",
            description="Opens an http(s) URL, any installed app by name, a Desktop item by name, or an absolute path, and waits for its window.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="URL, app name, Desktop item name, or local path"),
                },
                required=["target"],
            ),
        ),
        types.FunctionDeclaration(
            name="browser_navigate",
            description="Reliably navigates the active browser to a URL (focuses browser, presses Ctrl+L, pastes URL, presses Enter, and verifies navigation). ALWAYS use this to open or return to a website instead of manually clicking the address bar.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "url": types.Schema(type=types.Type.STRING, description="Full URL to navigate to (e.g. 'https://www.linkedin.com')"),
                },
                required=["url"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_verify_screen",
            description="Mandatory before saying that a task is done. An independent inspector compares the screen before and after with what the user asked, side effects included. Returns achieved, actual_state, issue and suggested_next_step.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "expected_state": types.Schema(type=types.Type.STRING, description="Concrete description of what should now be visible on screen (e.g. 'LinkedIn search results for my profile are displayed')"),
                },
                required=["expected_state"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_list_windows",
            description="Lists all currently visible top-level Windows windows (apps, browsers, File Explorer folders) with hwnd, title, and active status.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "filter_text": types.Schema(type=types.Type.STRING, description="Optional title filter substring"),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_focus_window",
            description="Brings a specific open window (app, browser, folder) to the foreground by partial title match and verifies focus.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "title_query": types.Schema(type=types.Type.STRING, description="Partial window title to focus"),
                },
                required=["title_query"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_close_window",
            description="Reliably closes a specific open window (e.g. a File Explorer folder or app) by title using WM_CLOSE and VERIFIES whether it actually closed.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "title_query": types.Schema(type=types.Type.STRING, description="Partial title of the window/folder to close"),
                },
                required=["title_query"],
            ),
        ),
        types.FunctionDeclaration(
            name="shell_run",
            description="Runs a PowerShell or CMD command directly on Windows. Prefer this over GUI clicks for creating files/folders, moving/searching files, launching/stopping processes, or quick system tasks. If the program opens a window it returns at once with status running, the window title and the pid.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "command": types.Schema(type=types.Type.STRING, description="PowerShell or CMD command to execute"),
                    "shell": types.Schema(type=types.Type.STRING, enum=["powershell", "cmd"], description="Shell type (default powershell)"),
                    "working_dir": types.Schema(type=types.Type.STRING, description="Optional working directory"),
                },
                required=["command"],
            ),
        ),
        types.FunctionDeclaration(
            name="skill_list",
            description="Lists all saved custom skills (learned workflows in skills/*/SKILL.md) with their slug, name, description, and preferred mode.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="skill_read",
            description="Reads the full SKILL.md step-by-step instructions for a saved skill before executing that workflow.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "name": types.Schema(type=types.Type.STRING, description="Skill slug or name"),
                },
                required=["name"],
            ),
        ),
        types.FunctionDeclaration(
            name="skill_save",
            description="Saves a reusable procedure taught by the user, or updates the one with the same name.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "name": types.Schema(type=types.Type.STRING, description="Short skill title"),
                    "description": types.Schema(type=types.Type.STRING, description="1-line summary of when to use this skill"),
                    "content": types.Schema(type=types.Type.STRING, description="Markdown step-by-step procedure"),
                    "mode": types.Schema(type=types.Type.STRING, enum=["gui", "shell", "hybrid"]),
                },
                required=["name", "description", "content"],
            ),
        ),
        types.FunctionDeclaration(
            name="skill_delete",
            description="Forgets a saved procedure, when the user asks to forget or unlearn it.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={"name": types.Schema(type=types.Type.STRING, description="Name or slug, as in the index of saved skills")},
                required=["name"],
            ),
        ),
        types.FunctionDeclaration(
            name="dom_list_elements",
            description="Lists the visible inputs, buttons, links and selects of the current web page (iframes included) with stable ids. With filter_text it also finds elements that need scrolling.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "filter_text": types.Schema(type=types.Type.STRING, description="Optional substring filter on label/id"),
                    "max_elements": types.Schema(type=types.Type.INTEGER, description="Max elements (default 50)"),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="dom_click",
            description="Clicks a web page element by id (from dom_list_elements) or by its exact caption. Prefix a caption made only of digits with 'text:'.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="Element id (e.g. '12' or '7_12') or exact caption"),
                },
                required=["target"],
            ),
        ),
        types.FunctionDeclaration(
            name="dom_fill",
            description="Replaces the value of a web page input, textarea, select (by option text) or checkbox (true/false) and verifies it: check 'matched'.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="Element id or field label/placeholder"),
                    "value": types.Schema(type=types.Type.STRING, description="Value to write into the field"),
                    "press_enter": types.Schema(type=types.Type.BOOLEAN, description="Submit/press Enter after filling. In a chat it sends the message"),
                    "append": types.Schema(type=types.Type.BOOLEAN, description="true adds the text after what is already there (notes, documents) instead of replacing it"),
                },
                required=["target", "value"],
            ),
        ),
        types.FunctionDeclaration(
            name="dom_navigate",
            description="FAST navigates the active browser tab directly to a URL (via Chrome Extension in your logged-in Chrome or CDP).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "url": types.Schema(type=types.Type.STRING, description="Target URL"),
                },
                required=["url"],
            ),
        ),
        types.FunctionDeclaration(
            name="dom_list_tabs",
            description="Lists all open web tabs in the user's authenticated Chrome browser via the LiveGravity Chrome Extension.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="dom_switch_tab",
            description="Switches focus directly to an open Chrome tab matching a title/URL substring or numeric tab ID.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "query": types.Schema(type=types.Type.STRING, description="Tab ID or partial title/URL (e.g. 'LinkedIn')"),
                },
                required=["query"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_som_snapshot",
            description="Numbers the real controls [1..N] of the active Windows app, sends you the marked screenshot and returns the legend.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "scope": types.Schema(type=types.Type.STRING, enum=["foreground", "desktop"]),
                    "max_elements": types.Schema(type=types.Type.INTEGER),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_click_mark",
            description="Clicks a numbered control from desktop_som_snapshot, desktop_list_elements or an 'ambiguous' answer. Its position is re-checked first.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "mark_id": types.Schema(type=types.Type.INTEGER, description="Numeric mark ID from desktop_som_snapshot"),
                    "button": types.Schema(type=types.Type.STRING, enum=["left", "right", "middle"]),
                    "clicks": types.Schema(type=types.Type.INTEGER),
                },
                required=["mark_id"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_fill_mark",
            description="Replaces the text of a numbered input and reads it back: check 'text_verified'.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "mark_id": types.Schema(type=types.Type.INTEGER, description="Numeric mark ID from desktop_som_snapshot"),
                    "text": types.Schema(type=types.Type.STRING, description="Text to write"),
                    "press_enter": types.Schema(type=types.Type.BOOLEAN),
                },
                required=["mark_id", "text"],
            ),
        ),
        types.FunctionDeclaration(
            name="anchor_list",
            description="Lists saved visual template anchors (for legacy / Citrix / RDP apps without DOM or UIA).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="anchor_save",
            description="Saves a visual template crop from the screen at (x_norm, y_norm) as a reusable anchor for legacy/RDP/Citrix apps.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "name": types.Schema(type=types.Type.STRING, description="Anchor name (e.g. 'erp_qty_label')"),
                    "x_norm": types.Schema(type=types.Type.INTEGER, description="Normalized X (0..1000)"),
                    "y_norm": types.Schema(type=types.Type.INTEGER, description="Normalized Y (0..1000)"),
                    "radius_px": types.Schema(type=types.Type.INTEGER, description="Crop half-size in pixels (default 36)"),
                    "offset_x": types.Schema(type=types.Type.INTEGER, description="Default click X offset in pixels from anchor center"),
                    "offset_y": types.Schema(type=types.Type.INTEGER, description="Default click Y offset in pixels from anchor center"),
                },
                required=["name", "x_norm", "y_norm"],
            ),
        ),
        types.FunctionDeclaration(
            name="anchor_click",
            description="Finds a saved visual anchor on screen and clicks it (plus optional pixel offset).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "name": types.Schema(type=types.Type.STRING, description="Saved anchor name/slug"),
                    "offset_x": types.Schema(type=types.Type.INTEGER),
                    "offset_y": types.Schema(type=types.Type.INTEGER),
                    "clicks": types.Schema(type=types.Type.INTEGER),
                },
                required=["name"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_run_sequence",
            description="Runs up to 12 steps in one call and stops at the first failure. Fields per action: dom_fill{target,value,press_enter}, dom_click{target}, fill_mark{mark_id,value,press_enter}, click_mark{mark_id,clicks}, click_element{target}, anchor_click{target}, type{value,press_enter}, hotkey{keys}, scroll{direction,amount,x,y}, wait_ms{ms}.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "steps": types.Schema(
                        type=types.Type.ARRAY,
                        items=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "action": types.Schema(
                                    type=types.Type.STRING,
                                    enum=["dom_fill", "dom_click", "fill_mark", "click_mark", "click_element", "anchor_click", "type", "hotkey", "scroll", "wait_ms"],
                                ),
                                "target": types.Schema(type=types.Type.STRING),
                                "mark_id": types.Schema(type=types.Type.INTEGER),
                                "value": types.Schema(type=types.Type.STRING),
                                "keys": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                                "clicks": types.Schema(type=types.Type.INTEGER),
                                "direction": types.Schema(type=types.Type.STRING, enum=["down", "up"]),
                                "amount": types.Schema(type=types.Type.STRING, enum=["little", "page", "end"]),
                                "x": types.Schema(type=types.Type.INTEGER),
                                "y": types.Schema(type=types.Type.INTEGER),
                                "press_enter": types.Schema(type=types.Type.BOOLEAN),
                                "append": types.Schema(type=types.Type.BOOLEAN),
                                "ms": types.Schema(type=types.Type.INTEGER),
                            },
                            required=["action"],
                        ),
                    ),
                },
                required=["steps"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_read_screen",
            description="Reads all the text of the active window line by line, in 0.3 s: exact codes, quantities and messages, fields as [label = value]. Use it to look up data, to read tables, and after an action to see the program's answer. Works in Remote Desktop and Citrix too.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "filter_text": types.Schema(type=types.Type.STRING, description="Only the lines containing this text"),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_select_text",
            description="Selects an exact piece of text in the active window (editors, notes, browsers, ERP fields) and confirms what is selected. Use it before formatting, copying or overwriting text. In Word prefer word_format, which needs no selection.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "text": types.Schema(type=types.Type.STRING, description="Exact text to select"),
                    "occurrence": types.Schema(type=types.Type.INTEGER, description="Which match when the text repeats (default 1)"),
                },
                required=["text"],
            ),
        ),
        types.FunctionDeclaration(
            name="word_read",
            description="Reads the open Word document: numbered paragraphs with their style, bold, italic, underline, size, font. Call it before changing a document and whenever the user says something is wrong.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "start": types.Schema(type=types.Type.INTEGER, description="First paragraph (default 1)"),
                    "count": types.Schema(type=types.Type.INTEGER, description="How many (default 40)"),
                },
            ),
        ),
        types.FunctionDeclaration(
            name="word_format",
            description="Changes the look of exactly one part of the Word document, without selecting anything, and proves that the rest did not change. Pass only the properties to change: bold=true sets bold, bold=false removes it.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="'title', 'body' (all except the title), 'all', 'selection', a paragraph number '3', a range '2-5', or the exact text"),
                    "bold": types.Schema(type=types.Type.BOOLEAN),
                    "italic": types.Schema(type=types.Type.BOOLEAN),
                    "underline": types.Schema(type=types.Type.BOOLEAN),
                    "size": types.Schema(type=types.Type.NUMBER, description="Font size in points"),
                    "font": types.Schema(type=types.Type.STRING, description="Font name"),
                    "color": types.Schema(type=types.Type.STRING, description="Common colour name or RRGGBB"),
                    "align": types.Schema(type=types.Type.STRING, enum=["left", "center", "right", "justify"]),
                    "style": types.Schema(type=types.Type.STRING, description="'normal', 'title', 'subtitle', 'heading 1', 'heading 2', 'heading 3' or a style name"),
                    "occurrence": types.Schema(type=types.Type.INTEGER, description="Which match when the exact text repeats (1 = first)"),
                },
                required=["target"],
            ),
        ),
        types.FunctionDeclaration(
            name="word_edit",
            description="Writes in Word and reads the result back. new: blank document (optionally with text). insert: adds text at target ('end', 'start', 'after:title', 'after:3', 'before:2', 'cursor'). replace / delete: acts on target (as in word_format). undo: reverts the last steps. save: saves, with path for a new file.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "action": types.Schema(type=types.Type.STRING, enum=["new", "insert", "replace", "delete", "undo", "save"]),
                    "target": types.Schema(type=types.Type.STRING),
                    "text": types.Schema(type=types.Type.STRING, description="Text; a newline starts a new paragraph"),
                    "path": types.Schema(type=types.Type.STRING, description="Absolute path, only to save a new file"),
                    "occurrence": types.Schema(type=types.Type.INTEGER),
                    "steps": types.Schema(type=types.Type.INTEGER, description="Steps to undo (default 1)"),
                },
                required=["action"],
            ),
        ),
        types.FunctionDeclaration(
            name="office_command",
            description="Runs a command on the current selection in Word, Excel or PowerPoint, whatever their interface language. Use it instead of shortcuts, which change with the language.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "command": types.Schema(type=types.Type.STRING, enum=office.OFFICE_COMMANDS),
                    "on": types.Schema(type=types.Type.BOOLEAN, description="For bold, italic, underline, alignment...: true sets it (default), false removes it"),
                },
                required=["command"],
            ),
        ),
        types.FunctionDeclaration(
            name="work_start",
            description="Starts a job that needs no screen and goes on by itself in the background: installing and configuring programs, scripts, many files, "
            "software projects, the user's servers (SSH), technical research. It returns at once; you are told when it ends. For one quick command use "
            "shell_run; for what must be seen or clicked use the desktop tools.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "task": types.Schema(
                        type=types.Type.STRING,
                        description="Everything the job needs, because whoever does it has not heard the conversation: what to obtain, where, the names and values the "
                        "user gave, how to know that it works. " + (f"Servers: {', '.join(servers.names())}." if servers.names() else ""),
                    ),
                    "level": types.Schema(
                        type=types.Type.STRING,
                        enum=jobs.LEVELS,
                        description="simple: a few known steps. complex: installing, configuring, several files, anything on a server. very_complex: writing or "
                        "changing a whole software project, or a server from scratch.",
                    ),
                    "folder": types.Schema(type=types.Type.STRING, description="Absolute path, only if the user named one"),
                },
                required=["task", "level"],
            ),
        ),
        types.FunctionDeclaration(
            name="work_status",
            description="How the jobs in the background are going: who is doing them, the last steps, the report of those that have ended.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="work_stop",
            description="Stops a job in the background. Without job, the latest one.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"job": types.Schema(type=types.Type.STRING)}),
        ),
        types.FunctionDeclaration(
            name="work_answer",
            description="Passes the user's answer to a job that asked something.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={"answer": types.Schema(type=types.Type.STRING)}, required=["answer"]),
        ),
        *assistant_tools.DECLARATIONS,
    ]


PHONE_SEND = types.FunctionDeclaration(
    name="phone_send",
    description="Sends something to the user's own phone, in their private chat with LiveGravity on Telegram: a file, a picture of the screen, or a text. Use it when "
    "they say 'send it to my phone', or 'on Telegram' without naming anybody. It never reaches other people: to write to somebody use the chat program.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "text": types.Schema(type=types.Type.STRING, description="Text, or the caption of the file"),
            "path": types.Schema(type=types.Type.STRING, description="Absolute path of the file, up to 50 MB"),
            "screenshot": types.Schema(type=types.Type.BOOLEAN, description="true: the whole screen as it is now"),
        },
    ),
)


def build_live_config(settings: AppSettings, resume_handle: str | None = None, phone: bool = False, remote: bool = False) -> types.LiveConnectConfig:
    template = SYSTEM_INSTRUCTIONS.get(settings.language, SYSTEM_INSTRUCTIONS["en"])
    if remote:
        template = template.replace("{memory}", "{memory}\n\n" + REMOTE_INSTRUCTIONS.get(settings.language, REMOTE_INSTRUCTIONS["en"]))
    instruction = template.format(
        skills_index=skills.format_skills_index_for_prompt(),
        memory=memory.for_prompt(),
        now=web.now_line(settings.language),
    )
    return types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=instruction,
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=settings.gemini_voice or "Kore",
                )
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=[*build_tool_declarations(), *([PHONE_SEND] if phone or remote else [])])],
        # Screen video fills the context in minutes: slide the window instead of ending the session,
        # and keep a handle so a dropped connection resumes the same conversation.
        context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
        session_resumption=types.SessionResumptionConfig(handle=resume_handle),
    )


class LiveBridgeSession:
    def __init__(
        self,
        websocket: WebSocket,
        settings: AppSettings,
        approval_banner: banner.ApprovalBanner | None = None,
        journal: Journal | None = None,
        work: jobs.Jobs | None = None,
        phone: Any = None,
        remote: bool = False,
        ui_lock: asyncio.Lock | None = None,
    ) -> None:
        self.journal = journal
        self.phone = phone  # the user's Telegram, when there is one
        self.remote = remote  # the user is writing from there: no page, no voice, nobody at the screen
        self.heard_at = 0.0  # when the user last spoke here
        self.work = work or jobs.Jobs(lambda: settings, approval_banner)
        self.websocket = websocket
        self.approval_banner = approval_banner
        self.settings = settings
        self.safety_mode: SafetyMode = settings.safety_mode
        self.pending_approvals: dict[str, asyncio.Future[bool]] = {}
        self.active_tool_tasks: dict[str, asyncio.Task[None]] = {}
        self._wave: list[tuple[str, str]] = []  # (call id, content) of the actions requested without waiting for results
        self._echoes: dict[str, str] = {}
        self._stopped = False
        self._client_send_lock = asyncio.Lock()
        self._ws_send_lock = asyncio.Lock()
        self._ui_lock = ui_lock or asyncio.Lock()  # shared: there is one mouse, whoever is asking
        self._release_ui: dict[str, Callable[[], None]] = {}
        self._conversation = 0  # grows when Gemini starts from scratch: older calls no longer mean anything to it
        self._executing: set[str] = set()
        self._guides_given: set[str] = set()
        self._session: Any = None
        self._resume_handle: str | None = None
        self._reconnects = 0
        self._going_away = False
        chosen = settings.gemini_live_model.strip()
        self._model = FALLBACK_LIVE_MODELS[0] if chosen.lower() in {"", AUTO_MODEL} else chosen
        self._screen_task: asyncio.Task[None] | None = None
        self._exhausted: set[str] = set()
        self.screen_surface = "monitor"
        self.tracker = TaskTracker()
        self._last_lines: list[str] = []
        self._waiting_since = 0.0
        self._nudges = 0
        self._check_task: asyncio.Task[None] | None = None
        self._promise_task: asyncio.Task[None] | None = None
        self._turn_text = ""
        self._turn_acted = False
        self._recording = ""  # whose voice is going into a voice message right now: "user", "assistant" or nobody
        self._recorded_words = ""
        self._hush_until = 0.0
        self._ending: asyncio.Future[bool] | None = None
        self._voice_retries = 0
        self._mic_free = asyncio.Event()
        self._mic_task: asyncio.Task[None] | None = None
        self._mic_level: float | None = None  # as the user had it, while it is raised for a voice message
        self._speaking = False  # the page is playing the assistant's voice
        self._turns = 0
        self._voice_task: asyncio.Task[None] | None = None

    async def _ws_send_json(self, payload: dict[str, Any]) -> None:
        if self.journal is not None:
            self.journal.note(payload)
        async with self._ws_send_lock:
            try:
                await self.websocket.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass

    async def _ws_send_audio(self, pcm_bytes: bytes) -> None:
        if self._recording == "user" or time.monotonic() < self._hush_until:
            return  # it would end up in the user's message, or say the message a second time
        async with self._ws_send_lock:
            try:
                await self.websocket.send_bytes(bytes([PREFIX_AUDIO]) + pcm_bytes)
            except Exception:
                pass

    def resolve_approval(self, call_id: str, approved: bool) -> bool:
        fut = self.pending_approvals.get(call_id)
        if fut and not fut.done():
            fut.set_result(bool(approved))
            return True
        return False

    def requires_approval(
        self,
        tool_name: str,
        args: dict[str, Any] | None = None,
        resolved: dict[str, Any] | None = None,
    ) -> bool:
        if self.safety_mode == "auto":
            return False
        if self.safety_mode == "confirm":
            return tool_name in ALL_MUTATING_TOOLS
        # "smart" selective mode: auto-run reversible UI/form actions, confirm high-impact or commit/destructive clicks
        if tool_name in HIGH_IMPACT_TOOLS:
            return True
        if tool_name not in ALL_MUTATING_TOOLS:
            return False
        args = args or {}
        if tool_name in assistant_tools.NAMES:
            return assistant_tools.needs_approval(tool_name, args)
        if self._sends_message(tool_name, args):
            return True
        if tool_name == "desktop_press_hotkey":
            return _is_commit_hotkey(args.get("keys")) or self._deletes_with_key(args.get("keys"))
        if tool_name == "office_command":
            return args.get("command") == "save"
        if tool_name == "word_edit":
            return args.get("action") in {"save", "delete"}
        if tool_name == "desktop_run_sequence":
            return self._sequence_needs_approval(args.get("steps"))
        if tool_name == "dom_click":
            return self._dom_click_needs_approval(args.get("target", ""))
        if tool_name not in CLICK_TOOLS:
            return False  # text being typed is not an action: "send" inside a sentence is harmless

        labels = [args.get(k) for k in ("name", "target", "label")]
        labels += [(resolved or {}).get(k) for k in ("label", "element_name")]
        return any(isinstance(v, str) and _COMMIT_RE.search(v) for v in labels)

    @staticmethod
    def _sends_message(name: str, args: dict[str, Any]) -> bool:
        """Enter in a chat or in a mail reaches other people, and there is no button whose name would tell."""
        if name == "voice_message":
            return True
        steps = args.get("steps") if name == "desktop_run_sequence" else None
        calls = [s for s in steps or [] if isinstance(s, dict)] or [{**args, "action": name}]
        for call in calls:
            action, field = str(call.get("action")), ""
            keys = [str(k).lower() for k in call.get("keys") or []]
            if not call.get("press_enter") and keys not in (["enter"], ["return"]):
                continue
            if action == "dom_fill":
                page = browser_dom.current_page()
                place = f"{page['url']} {page['title']}"
                field = browser_dom.label_for(call.get("target", "")) or str(call.get("target") or "")
            else:
                hwnd = win32.target_hwnd()
                place = f"{win32.window_title(hwnd)} {win32.process_name(hwnd)}"
                mark = som.get_som_mark(_int(call.get("mark_id"))) if call.get("mark_id") else None
                field = str(mark["name"] if mark else desktop.get_focused_control_info().get("name") or "")
            if app_guides.sends_a_message(place, field):
                return True
        return False

    @staticmethod
    def _presses_send(name: str, args: dict[str, Any]) -> bool:
        """The send button of a chat page."""
        if name != "dom_click":
            return False
        page = browser_dom.current_page()
        target = str(args.get("target") or "")
        label = browser_dom.label_for(target) or target
        return app_guides.sends_a_message(f"{page['url']} {page['title']}", label) and bool(_SEND_RE.search(label))

    @staticmethod
    def _deletes_with_key(keys: Any) -> bool:
        """Delete removes a character inside a field, and a file, a mail or a record anywhere else."""
        if [str(k).lower() for k in keys or []] not in (["delete"], ["del"], ["canc"]):
            return False
        return desktop.get_focused_control_info().get("type") not in {"Edit", "ComboBox", "Document"}

    def _is_destructive(self, tool_name: str, args: dict[str, Any], resolved: dict[str, Any] | None) -> bool:
        """Deletes something, whatever the tool used to press the button."""
        labels = [args.get("name"), args.get("target"), (resolved or {}).get("label")]
        if tool_name == "dom_click":
            labels.append(browser_dom.label_for(args.get("target", "")))
        if tool_name == "word_edit" and args.get("action") == "delete":
            return True
        if tool_name in assistant_tools.NAMES:
            return assistant_tools.needs_approval(tool_name, args) and args.get("action") != "save" and tool_name not in {"open_draft", "schedule"}
        for step in args.get("steps") or []:
            if isinstance(step, dict) and "click" in str(step.get("action")):
                mark = som.get_som_mark(_int(step.get("mark_id"))) or {}
                labels += [step.get("target"), mark.get("name"), browser_dom.label_for(step.get("target", ""))]
        is_click = "click" in tool_name or tool_name == "desktop_run_sequence"
        return is_click and any(isinstance(v, str) and _DESTRUCTIVE_RE.search(v) for v in labels)

    @staticmethod
    def _dom_click_needs_approval(target: Any) -> bool:
        text = str(target).strip()
        if re.fullmatch(r"(?:\d+_)?\d+", text):
            label = browser_dom.label_for(text)
            return label is None or bool(_COMMIT_RE.search(label)) or "submit" in label.lower()
        return bool(_COMMIT_RE.search(text))

    def _sequence_needs_approval(self, steps: Any) -> bool:
        for step in steps if isinstance(steps, list) else []:
            if not isinstance(step, dict):
                continue
            action = str(step.get("action", "")).lower()
            if action == "dom_click" and self._dom_click_needs_approval(step.get("target", "")):
                return True
            if action == "hotkey" and _is_commit_hotkey(step.get("keys")):
                return True
            if action in {"click_element", "anchor_click"} and _COMMIT_RE.search(str(step.get("target", ""))):
                return True
            if action == "click_mark":
                mark = som.get_som_mark(_int(step.get("mark_id")))
                if mark and _COMMIT_RE.search(mark["name"]):
                    return True
        return False

    async def _request_approval(
        self,
        call_id: str,
        tool_name: str,
        args: dict[str, Any],
        preview_image: str = "",
        resolved: dict[str, Any] | None = None,
    ) -> bool:
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[bool] = loop.create_future()
        self.pending_approvals[call_id] = fut
        payload: dict[str, Any] = {
            "type": "approval_request",
            "call_id": call_id,
            "tool": tool_name,
            "args": args,
        }
        if preview_image:
            payload["preview_image"] = preview_image
        if resolved:
            payload["resolved"] = resolved
        await self._ws_send_json(payload)
        shown = self.approval_banner  # the user is usually looking at another window, not at the page
        try:
            if shown is not None:
                window = win32.window_title(win32.target_hwnd()) if tool_name in SCREEN_TOOLS else ""
                await asyncio.to_thread(
                    shown.ask,
                    call_id,
                    banner.describe(tool_name, args, resolved, self.settings.language),
                    lambda yes: loop.call_soon_threadsafe(self.resolve_approval, call_id, yes),
                    language=self.settings.language,
                    window=window,
                    image=preview_image,
                    avoid=(resolved["x_px"], resolved["y_px"]) if resolved else None,
                    danger=self._is_destructive(tool_name, args, resolved),
                    seconds=APPROVAL_TIMEOUT_SECONDS,
                )
            approved = await asyncio.wait_for(fut, timeout=REMOTE_APPROVAL_SECONDS if self.remote else APPROVAL_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending_approvals.pop(call_id, None)
            if shown is not None:
                shown.dismiss(call_id)
        if shown is not None:
            await asyncio.to_thread(shown.wait_hidden)
        return approved

    async def _pre_resolve_pointer_tool(
        self,
        name: str,
        args: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Pre-resolves exact pixel coordinates for click tools before approval.
        Returns (resolved_meta, early_return_result).
        """
        if name == "desktop_click":
            if self.screen_surface != "monitor":
                return None, {
                    "status": "error",
                    "error": (
                        "The user is sharing a single window or tab, so video coordinates do not match the monitor. "
                        "Use desktop_click_element, desktop_som_snapshot or desktop_locate_and_click."
                    ),
                }
            px, py = desktop.norm_to_screen(args.get("x", 0), args.get("y", 0))
            snap = await asyncio.to_thread(desktop.snap_to_control, px, py)
            return self._resolved("coords", snap, snap.get("label") or f"({args.get('x', 0)}, {args.get('y', 0)})"), None

        if name == "desktop_click_element":
            found = await asyncio.to_thread(
                desktop.desktop_find_element,
                args.get("name", ""),
                args.get("control_type") or "",
                args.get("scope") or "auto",
            )
            if not found.get("found"):
                return None, self._not_found(found, args.get("name", ""))
            el = found["element"]
            return self._resolved("uia", el, f"{el['name']} [{el['type']}]", el["name"]), None

        if name == "voice_message" and not args.get("target"):
            button = await asyncio.to_thread(recording.find_button, win32.target_hwnd(), "record")
            if button:
                return self._resolved("uia", button, f"{button['name']} [Button]", button["name"]), None

        if name in {"desktop_locate_and_click", "voice_message"}:
            located = await asyncio.to_thread(
                grounding.locate_target_on_screen,
                args.get("target") or (recording.MICROPHONE if name == "voice_message" else ""),
                self.settings.gemini_api_key,
                self.settings.gemini_grounding_model,
            )
            if not located.get("found"):
                return None, {
                    "status": "not_found",
                    "message": located.get("message")
                    or f"'{args.get('target', '')}' is not visible on screen. Scroll, or describe it differently.",
                }
            snap = await asyncio.to_thread(desktop.snap_to_control, located["x_px"], located["y_px"], 8)
            meta = self._resolved("vision_grounding", snap, located.get("label") or args.get("target", ""), snap.get("label", ""))
            meta["confidence"] = located.get("confidence")
            return meta, None

        if name == "desktop_click_mark":
            found = await asyncio.to_thread(som.resolve_mark, _int(args.get("mark_id")))
            if found["status"] != "ok":
                return None, found
            el = found["element"]
            return self._resolved("som", el, f"[{args.get('mark_id')}] {el['name']} [{el['type']}]", el["name"]), None

        if name == "anchor_click":
            loc = await asyncio.to_thread(
                anchors.anchor_locate,
                args.get("name", ""),
                0.80,
                args.get("offset_x"),
                args.get("offset_y"),
            )
            if not loc.get("found"):
                return None, {"status": "not_found", **loc}
            return self._resolved("visual_anchor", loc, f"{loc['name']} (score={loc['score']})", loc["name"]), None

        return None, None

    @staticmethod
    def _resolved(method: str, spot: dict[str, Any], label: str, element_name: str = "") -> dict[str, Any]:
        px, py = int(spot["x_px"]), int(spot["y_px"])
        nx, ny = desktop.screen_to_norm(px, py)
        meta = {
            "method": method,
            "label": label,
            "x_px": px,
            "y_px": py,
            "x_norm": nx,
            "y_norm": ny,
            "hwnd": int(spot.get("hwnd") or 0),
        }
        if element_name:
            meta["element_name"] = element_name
        if spot.get("row"):
            meta["row"] = spot["row"]
        if spot.get("snapped"):
            meta["snapped"] = True
        return meta

    @staticmethod
    def _not_found(found: dict[str, Any], query: str) -> dict[str, Any]:
        """Keeps the reason (guard, hidden icon, twins...) so the model can correct itself."""
        if found.get("ambiguous"):
            return {
                "status": "ambiguous",
                "message": found["message"],
                "candidates": som.register_marks(found["candidates"]),
            }
        return {
            "status": "not_found",
            "message": found.get("message") or f"No control named '{query}' in the active window. Try desktop_locate_and_click.",
            "suggestions": found.get("suggestions", []),
        }

    async def _run_sequence(self, steps: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps must be a non-empty list.")
        results: list[dict[str, Any]] = []
        for idx, step in enumerate(steps[:MAX_SEQUENCE_STEPS], start=1):
            if not isinstance(step, dict):
                continue
            act = str(step.get("action", "")).strip().lower()
            if act == "dom_fill":
                r = await browser_dom.dom_fill(
                    step.get("target", ""),
                    step.get("value", ""),
                    bool(step.get("press_enter", False)),
                    port=self.settings.cdp_port,
                    append=bool(step.get("append", False)),
                )
            elif act == "dom_click":
                r = await browser_dom.dom_click(step.get("target", ""), port=self.settings.cdp_port)
            elif act == "fill_mark":
                r = await asyncio.to_thread(
                    som.desktop_fill_mark,
                    int(step.get("mark_id", 0)),
                    str(step.get("value", "")),
                    bool(step.get("press_enter", False)),
                )
            elif act == "click_mark":
                r = await asyncio.to_thread(
                    som.desktop_click_mark,
                    int(step.get("mark_id", 0)),
                    "left",
                    int(step.get("clicks", 1)),
                )
            elif act == "click_element":
                r = await asyncio.to_thread(desktop.desktop_click_element, str(step.get("target", "")))
                if r.get("candidates"):
                    r["candidates"] = som.register_marks(r["candidates"])
            elif act == "anchor_click":
                r = await asyncio.to_thread(
                    anchors.anchor_click,
                    str(step.get("target", "")),
                    None,
                    None,
                    "left",
                    int(step.get("clicks", 1)),
                )
            elif act == "type":
                r = await asyncio.to_thread(
                    desktop.desktop_type_text,
                    str(step.get("value", "")),
                    bool(step.get("press_enter", False)),
                )
            elif act == "hotkey":
                r = await asyncio.to_thread(desktop.desktop_press_hotkey, list(step.get("keys", [])))
            elif act == "scroll":
                r = await asyncio.to_thread(desktop.desktop_scroll, step.get("direction") or "down", step.get("amount") or "page", step.get("x"), step.get("y"))
            elif act == "wait_ms":
                ms = max(50, min(5000, int(step.get("ms", 200))))
                await asyncio.sleep(ms / 1000.0)
                r = {"status": "ok", "waited_ms": ms}
            else:
                r = {"status": "error", "error": f"Unknown sequence action '{act}'"}

            results.append({"step": idx, "action": act, **r})
            if r.get("status") not in {"ok", "warning"} or r.get("text_verified") is False or r.get("matched") is False:
                return {
                    "status": "partial_error",
                    "failed_step": idx,
                    "message": f"Stopped at step {idx}; the following steps were not executed.",
                    "steps": results,
                }
        out: dict[str, Any] = {"status": "ok", "completed_steps": len(results), "steps": results}
        if len(steps) > MAX_SEQUENCE_STEPS:
            out["status"] = "partial_error"
            out["message"] = f"Only the first {MAX_SEQUENCE_STEPS} steps were executed: send the remaining ones in a new call."
        return out

    async def _scroll_until(self, args: dict[str, Any]) -> dict[str, Any]:
        """Screen after screen until a text appears. Here and not in a thread, so that a stop takes effect at once."""
        wanted = [pixels.fold(w) for w in str(args["until_text"]).split("|") if w.strip()]
        words = re.compile("|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for w in wanted))
        # What is already on screen (a menu, a fixed bar) is not what the user is looking for further on.
        start = await asyncio.to_thread(desktop.desktop_read_screen)
        known = {pixels.fold(line) for line in start.get("lines") or []}
        result: dict[str, Any] = {}
        for screens in range(1, MAX_SCROLL_SCREENS + 1):
            result = await asyncio.to_thread(
                desktop.desktop_scroll, args.get("direction") or "down", "page", args.get("x"), args.get("y")
            )
            result["screens"] = screens
            if not result["moved"]:
                break
            fresh = [line for line in result["now_visible"] if pixels.fold(line) not in known]
            hit = next((line for line in fresh if words.search(pixels.fold(line))), None)
            if hit:
                return {**result, "found": True, "found_line": hit}
        result["found"] = False
        result["message"] = (
            f"'{args['until_text']}' did not appear in {result['screens']} screens. The section may have another title: read "
            "now_visible, or try other words separated by |. Tell the user what you see instead of guessing."
        )
        return result

    async def _dispatch_tool(
        self,
        call_id: str,
        name: str,
        args: dict[str, Any],
        resolved: dict[str, Any] | None = None,
        session: Any = None,
    ) -> dict[str, Any]:
        if name == "desktop_get_info":
            return await asyncio.to_thread(desktop.desktop_get_info)
        if name == "desktop_list_elements":
            listing = await asyncio.to_thread(
                desktop.desktop_list_elements,
                args.get("filter_text") or "",
                args.get("max_elements") or 40,
                args.get("scope") or "auto",
            )
            return {**listing, "elements": som.register_marks(listing["elements"])}
        if name in CLICK_TOOLS and resolved:
            click_res = await asyncio.to_thread(
                desktop.desktop_click_px,
                resolved["x_px"],
                resolved["y_px"],
                args.get("button") or "left",
                args.get("clicks") or 1,
                resolved.get("hwnd", 0),
            )
            if name == "desktop_click_mark" and click_res["status"] == "ok":
                checked = await asyncio.to_thread(som.checkbox_state, _int(args.get("mark_id")))
                if checked is not None:
                    click_res["checked_now"] = checked
            return {
                **click_res,
                "method": resolved.get("method"),
                "label": resolved.get("label"),
                **({"row": resolved["row"]} if resolved.get("row") else {}),
            }
        if name == "desktop_move":
            return await asyncio.to_thread(desktop.desktop_move, args.get("x", 0), args.get("y", 0))
        if name == "desktop_drag":
            return await asyncio.to_thread(
                desktop.desktop_drag,
                args.get("from_x", 0),
                args.get("from_y", 0),
                args.get("to_x", 0),
                args.get("to_y", 0),
                args.get("duration", 0.3),
            )
        if name == "voice_message" and self.remote:
            return {"status": "error", "error": "Nobody is at the PC to be heard: a voice message cannot be recorded from the phone. Offer to write it."}
        if name == "voice_message":
            return await self._voice_message(args, resolved or {})
        if name == "desktop_type_text":
            return await asyncio.to_thread(
                desktop.desktop_type_text,
                args.get("text", ""),
                bool(args.get("press_enter", False)),
            )
        if name == "desktop_press_hotkey":
            return await asyncio.to_thread(desktop.desktop_press_hotkey, args.get("keys", []))
        if name == "desktop_scroll" and str(args.get("until_text") or "").strip():
            return await self._scroll_until(args)
        if name == "desktop_scroll":
            return await asyncio.to_thread(
                desktop.desktop_scroll,
                args.get("direction") or "down",
                args.get("amount") or "page",
                args.get("x"),
                args.get("y"),
            )
        if name == "desktop_open_app_or_url":
            return await asyncio.to_thread(desktop.desktop_open_app_or_url, args.get("target", ""))
        if name == "browser_navigate":
            return await asyncio.to_thread(desktop.browser_navigate, args.get("url", ""))
        if name == "desktop_verify_screen":
            return await self._verify(args.get("expected_state", ""))
        if name == "desktop_read_screen":
            await asyncio.to_thread(self._new_text_on_screen)
            return await asyncio.to_thread(desktop.desktop_read_screen, args.get("filter_text") or "")
        if name == "desktop_select_text":
            return await asyncio.to_thread(desktop.desktop_select_text, args.get("text", ""), _int(args.get("occurrence"), 1))
        if name == "word_read":
            return await asyncio.to_thread(office.word_read, _int(args.get("start"), 1), _int(args.get("count"), 40))
        if name in {"word_format", "word_edit", "office_command"}:
            return await asyncio.to_thread(lambda: getattr(office, name)(**args))
        if name == "desktop_list_windows":
            return await asyncio.to_thread(desktop.desktop_list_windows, args.get("filter_text", ""))
        if name == "desktop_focus_window":
            return await asyncio.to_thread(desktop.desktop_focus_window, args.get("title_query", ""))
        if name == "desktop_close_window":
            return await asyncio.to_thread(desktop.desktop_close_window, args.get("title_query", ""))
        if name == "shell_run":
            return await shell.shell_run(
                command=args.get("command", ""),
                shell=args.get("shell", "powershell"),
                working_dir=args.get("working_dir", ""),
            )
        if name == "skill_list":
            return {"status": "ok", "skills": skills.skill_list()}
        if name == "skill_read":
            found = skills.skill_read(args.get("name", ""))
            found.pop("body", None)  # 'content' already includes it
            return found
        if name == "skill_save":
            return skills.skill_save(
                name=args.get("name", ""),
                description=args.get("description", ""),
                content=args.get("content", ""),
                mode=args.get("mode", "hybrid"),
            )
        if name == "skill_delete":
            gone = skills.skill_delete(str(args.get("name") or ""))
            return {**gone, "status": "ok", "verified": True} if gone["status"] == "deleted" else gone
        if name == "dom_list_elements":
            return await browser_dom.dom_list_elements(
                filter_text=args.get("filter_text", ""),
                max_elements=args.get("max_elements", 50),
                port=self.settings.cdp_port,
            )
        if name == "dom_click":
            return await browser_dom.dom_click(args.get("target", ""), port=self.settings.cdp_port)
        if name == "dom_fill":
            return await browser_dom.dom_fill(
                args.get("target", ""),
                args.get("value", ""),
                bool(args.get("press_enter", False)),
                port=self.settings.cdp_port,
                append=bool(args.get("append", False)),
            )
        if name in assistant_tools.NAMES:
            now = self.work.settings() if name in assistant_tools.NEED_FRESH_SETTINGS else self.settings
            return await assistant_tools.run(name, args, now, quiet=self.remote)
        if name == "dom_navigate":
            return await browser_dom.dom_navigate(args.get("url", ""), port=self.settings.cdp_port)
        if name == "dom_list_tabs":
            return await browser_dom.dom_list_tabs(self.settings.cdp_port)
        if name == "dom_switch_tab":
            return await browser_dom.dom_switch_tab(args.get("query", ""), self.settings.cdp_port)
        if name == "desktop_som_snapshot":
            meta, som_jpeg = await asyncio.to_thread(
                som.desktop_som_snapshot,
                args.get("scope", "foreground"),
                args.get("max_elements", 45),
            )
            await asyncio.to_thread(self._new_text_on_screen)
            if som_jpeg:
                await self._send_frame(session, som_jpeg)
            return meta
        if name == "desktop_fill_mark":
            return await asyncio.to_thread(
                som.desktop_fill_mark,
                int(args.get("mark_id", 0)),
                args.get("text", ""),
                bool(args.get("press_enter", False)),
            )
        if name == "anchor_list":
            return {"status": "ok", "anchors": anchors.anchor_list()}
        if name == "anchor_save":
            return await asyncio.to_thread(
                anchors.anchor_save,
                args.get("name", ""),
                int(args.get("x_norm", 0)),
                int(args.get("y_norm", 0)),
                int(args.get("radius_px", 36)),
                int(args.get("offset_x", 0)),
                int(args.get("offset_y", 0)),
            )
        if name == "desktop_run_sequence":
            return await self._run_sequence(args.get("steps", []))
        if name == "work_start":
            return await asyncio.to_thread(
                self.work.start, str(args.get("task") or ""), str(args.get("level") or "complex"), str(args.get("folder") or ""), self.safety_mode,
                "phone" if self.remote else "",
            )  # fmt: skip
        if name == "work_status":
            return self.work.state(str(args.get("job") or ""))
        if name == "work_stop":
            return self.work.stop(str(args.get("job") or ""))
        if name == "work_answer":
            return self.work.answer(str(args.get("answer") or ""))

        if name == "phone_send" and self.phone is not None:
            return await self.phone.send(str(args.get("text") or ""), str(args.get("path") or ""), bool(args.get("screenshot")))

        raise ValueError(f"Unknown tool '{name}'.")

    async def _send_frame(self, session: Any, jpeg: bytes) -> None:
        live = self._session or session
        if live is None or self._stopped or not hasattr(live, "send_realtime_input"):
            return
        try:
            async with self._client_send_lock:
                await live.send_realtime_input(video=types.Blob(data=jpeg, mime_type="image/jpeg"))
        except Exception:
            pass

    async def _send_tool_response(self, session: Any, call_id: str, name: str, result: dict[str, Any]) -> None:
        live = self._session or session
        if live is None or self._stopped:
            return
        try:
            async with self._client_send_lock:
                await live.send_tool_response(
                    function_responses=[types.FunctionResponse(id=call_id, name=name, response=result)]
                )
            self._waiting_since = time.monotonic()
        except Exception as exc:
            # The connection dropped mid-action: the receiver loop reconnects.
            await self._ws_send_json({"type": "warning", "message": f"Tool result not delivered: {exc}"})

    async def execute_tool_call(self, session: Any, call: Any, call_id: str = "") -> dict[str, Any]:
        call_id = call_id or str(getattr(call, "id", "") or f"call-{time.time_ns()}")
        name = str(getattr(call, "name", "") or "")
        raw_args = getattr(call, "args", None)
        args = dict(raw_args) if isinstance(raw_args, dict) else {}
        started = time.perf_counter()
        conversation = self._conversation

        async def report(status: str, result: dict[str, Any] | None = None) -> None:
            event: dict[str, Any] = {"type": "tool_event", "call_id": call_id, "tool": name, "args": args, "status": status}
            if result is not None:
                event.update(duration_ms=round((time.perf_counter() - started) * 1000), result=result)
            await self._ws_send_json(event)

        try:
            if name in UNQUEUED_TOOLS:
                status, result = await self._run_tool(session, call_id, name, args, report)
            else:
                # One mouse, one keyboard: parallel calls run strictly in the order they were requested.
                await self._ui_lock.acquire()
                held = [True]

                def release() -> None:
                    if held:
                        held.clear()
                        self._ui_lock.release()

                self._release_ui[call_id] = release
                try:
                    status, result = await self._run_tool(session, call_id, name, args, report)
                finally:
                    self._release_ui.pop(call_id, None)
                    release()
        except asyncio.CancelledError:
            await report("cancelled", {"status": "cancelled", "reason": "Operation cancelled."})
            raise
        except Exception as exc:
            status, result = "error", {"status": "error", "error": str(exc) or type(exc).__name__}
        finally:
            self.active_tool_tasks.pop(call_id, None)

        await report(status, result)
        if conversation != self._conversation:
            outcome = json.dumps(result, ensure_ascii=False, default=str)[:1500]
            await self.add_context(f"[LiveGravity] {name}, started before the restart, has ended: {outcome}")
        elif result.get("status") != "halted":  # an answer would feed the loop
            await self._send_tool_response(session, call_id, name, result)
        return result

    async def _run_tool(
        self,
        session: Any,
        call_id: str,
        name: str,
        args: dict[str, Any],
        report: Any,
    ) -> tuple[str, dict[str, Any]]:
        """Resolve target -> ask approval if needed -> act -> push a fresh frame."""
        if self.tracker.first_action:  # nothing done yet in this request
            await asyncio.to_thread(desktop.unpark_mouse)
        if name not in UNQUEUED_TOOLS and name not in assistant_tools.WORK_WHEN_LOCKED and name != "shell_run" and win32.is_session_locked():
            return "error", {
                "status": "error",
                "error": "The PC is locked, or Windows is asking for an administrator's permission: mouse, keyboard and screen are unavailable "
                "until the user deals with it in person. Tell the user.",
            }
        if self._recording == "assistant" and name not in UNQUEUED_TOOLS:
            note = "Your voice message is being recorded: say its text now, word for word and nothing else. Use tools only after."
            return "completed", {"status": "not_repeated" if name == "voice_message" else "wait", "note": note}
        echo = self._echoes.pop(call_id, "")
        if echo == "block":
            return "completed", dict(ECHO_RESULT)
        refusal = self.tracker.refusal(name, args, acts=name in SCREEN_TOOLS)
        if self.tracker.refused > MAX_REFUSED:
            if self.tracker.refused == MAX_REFUSED + 1:
                self.tracker.pending = False
                text = halt_message(self.settings.language)
                await self._forward("send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)
            return "error", {"status": "halted", "error": "Repeated refused calls: the assistant was stopped."}
        if refusal:
            return "error", {"status": "error", "error": refusal}
        state = self.tracker.already_switched(name, args)
        if state is not None:
            return "completed", {
                "status": "ok",
                "checked_now": state,
                "note": "Not clicked again: you already switched it in this request and a second click would undo it.",
            }
        target_window = 0
        if name in FOCUS_TOOLS:
            target_window = await asyncio.to_thread(desktop.ensure_target_foreground)

        picker = name == "desktop_click_element" and _FILE_PICKER_RE.search(str(args.get("name") or ""))
        if name in WEB_REDIRECTED_TOOLS and not picker and await self._web_page_in_front():
            return "error", {
                "status": "use_dom_tools",
                "message": (
                    "The window in front is a web page and the browser bridge controls it. Use dom_list_elements, dom_click and "
                    "dom_fill: they also reach what is scrolled out of view, dialogs and frames."
                ),
            }

        sending = await asyncio.to_thread(self._sends_message, name, args) or self._presses_send(name, args)
        doubt = self.tracker.doubtful_recipient() if sending else ""
        if doubt:
            return "error", {"status": "ask_the_user", "error": doubt}

        resolved, early_result = await self._pre_resolve_pointer_tool(name, args)
        if early_result is not None:
            return "error", early_result

        # While correcting itself the assistant may be confused: it never deletes without a yes, in any mode.
        correcting = self.tracker.failed_checks > 0 and self._is_destructive(name, args, resolved)
        if correcting or self.requires_approval(name, args=args, resolved=resolved):
            if self.tracker.declined:
                self.tracker.refused += 1
                return "rejected", {
                    "status": "rejected_by_user",
                    "reason": "The user has already said no in this request and was not asked again. Stop here, do not look for "
                    "another way: say in one sentence what was not done, then wait for the user.",
                }
            if echo:
                return "completed", dict(ECHO_RESULT)
            preview_image = ""
            if resolved:
                preview_image = await asyncio.to_thread(
                    desktop.capture_target_preview_b64, resolved["x_px"], resolved["y_px"]
                )
            if name in UNQUEUED_TOOLS:
                # Nothing may move the mouse while the banner is up: an automatic click could land on "yes".
                async with self._ui_lock:
                    approved = await self._request_approval(call_id, name, args)
            else:
                approved = await self._request_approval(call_id, name, args, preview_image=preview_image, resolved=resolved)
            if not approved:
                self.tracker.declined = True
                return "rejected", {
                    "status": "rejected_by_user",
                    "reason": "The user rejected the action or did not answer in time. Do not retry and do not look for another "
                    "way: say in one sentence what was not done, then wait for the user.",
                }
            # Approving in the page moved the focus to the console: give it back before typing or clicking.
            if target_window and win32.foreground_hwnd() != target_window:
                await asyncio.to_thread(win32.force_foreground, target_window)
                await asyncio.sleep(0.1)

        await report("running")
        before = None
        if name in SCREEN_TOOLS and self.tracker.before is None:
            before = await asyncio.to_thread(desktop.grab_screen)
        early = None
        if name == "shell_run" and call_id in self._release_ui:
            early = asyncio.get_running_loop().call_later(SHELL_QUEUE_SECONDS, self._release_ui[call_id])
        self._executing.add(call_id)
        try:
            limit = None if name in UNQUEUED_TOOLS | {"shell_run", "voice_message"} else MAX_TOOL_SECONDS  # these have their own
            async with asyncio.timeout(limit):
                result = await self._dispatch_tool(call_id, name, args, resolved=resolved, session=session)
        except TimeoutError:
            result = {"status": "error", "error": f"No answer after {MAX_TOOL_SECONDS:.0f}s. Look at the screen before going on."}
        finally:
            self._executing.discard(call_id)
            if early:
                early.cancel()

        if name == "shell_run":
            self.tracker.ran(args, result)
        if name == "dom_fill" and result.get("field_now_empty") and _message_shown(args.get("value"), result):
            result["verified"] = True  # the box is empty and the text is in the conversation: it was sent
        guide = await asyncio.to_thread(self._guide, name, result)
        if guide:
            result["guide"] = guide
        if name in SCREEN_TOOLS and target_window and win32.window_gone(target_window):
            result["window_closed"] = True

        # Push a fresh screen frame into Gemini Live right after any action that changes the screen
        if name in SCREEN_TOOLS and session is not None and not self._stopped:
            fresh_jpeg = await asyncio.to_thread(desktop.capture_live_jpeg_bytes)
            if fresh_jpeg:
                await self._send_frame(session, fresh_jpeg)
        if name == "dom_click" and result.get("status") == "ok":
            self._note_contact(result)
        failed = result.get("status") in {"error", "partial_error", "ambiguous", "stale", "covered", "occluded", "not_found"}
        self.tracker.outcome(name, failed)
        if name in SCREEN_TOOLS and name.startswith(("desktop_", "anchor_")):
            shown = await asyncio.to_thread(self._new_text_on_screen)
            if shown:
                result["screen_now_shows"] = shown
        if name in SCREEN_TOOLS:
            # A sequence that stopped half-way has still changed something
            self.tracker.acted(name, args, result, failed and result.get("status") != "partial_error", before)
        if result.get("status") == "recording":
            result["next_step"] = "Say `say_now` at once, word for word and nothing else, not even an introduction. The silence after it sends it."
        return ("error" if failed else "completed"), result

    async def _wait_until(self, condition: Callable[[], bool], seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while not condition():
            if self._stopped or time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    async def _voice_message(self, args: dict[str, Any], spot: dict[str, Any]) -> dict[str, Any]:
        speaker = "user" if args.get("speaker") == "user" else "assistant"
        text = " ".join(str(args.get("text") or "").split())
        if speaker == "assistant" and not text:
            return {"status": "error", "error": "Pass in `text` the exact words of the message: they are compared with what you will say."}
        try:
            seconds = max(0.0, min(MAX_VOICE_SECONDS, float(args.get("seconds") or 0)))
        except (TypeError, ValueError):
            seconds = 0.0
        await asyncio.sleep(0.3)
        await self._wait_quiet(0.5, 15)  # the end of your own sentence must stay out of the message
        self._recording, self._recorded_words = speaker, ""
        try:
            await self._borrow_microphone()
            if speaker == "user":
                await asyncio.to_thread(recording.start_tone)
            else:
                await asyncio.to_thread(system.unmute)
                self._mic_level = await asyncio.to_thread(system.microphone_level, 1.0)
            # Shielded: a stop arriving half-way must not lose track of a button that is being held down.
            starting = asyncio.ensure_future(
                asyncio.to_thread(recording.start, spot["x_px"], spot["y_px"], int(spot.get("hwnd") or 0) or win32.target_hwnd())
            )
            try:
                begun = await asyncio.shield(starting)
            except asyncio.CancelledError:
                starting.add_done_callback(lambda t: t.exception() or (t.result()["status"] == "ok" and recording.end(t.result(), False)))
                raise
        except BaseException:
            self._return_microphone()
            raise
        if begun["status"] != "ok":
            self._return_microphone()
            return await self._explain_no_recording(begun) if begun["status"] == "error" else begun
        if speaker == "assistant":
            self._voice_task = asyncio.create_task(self._speak_into_message(begun, text))
            return {"status": "recording", "label": spot.get("label", ""), "say_now": text}

        # The page's microphone is off: the level Windows measures for the chat program tells when the user has finished.
        started = time.monotonic()
        gate = SpeechGate()
        meter = system.MicrophoneMeter(gate.level)

        async def spoken() -> bool:
            if seconds:
                await self._wait_until(lambda: False, seconds)
                return True
            await self._wait_until(lambda: gate.finished or gate.silent or gate.deaf, MAX_VOICE_SECONDS)
            return gate.started

        meter.start()
        try:
            sent, ended = await self._finish_recording(begun, spoken)
        finally:
            meter.stop()
        if not ended:
            return {"status": "error", "error": self._still_recording(sent)}
        if not sent and gate.deaf:
            return {
                "status": "error",
                "error": "Windows does not tell the level of this microphone, so the end of the message cannot be heard: nothing was sent. Ask the "
                "user how many seconds to record and pass `seconds`.",
            }
        if not sent:
            return {"status": "error", "error": "No voice was heard: the recording was thrown away and nothing was sent."}
        return {
            "status": "ok",
            "verified": await asyncio.to_thread(recording.is_over, begun),
            "recorded_seconds": round(time.monotonic() - started, 1),
            "note": "Recorded and sent. The words in it were for the chat, not for you.",
        }

    async def _wait_quiet(self, pause: float, seconds: float) -> bool:
        """Until the speakers have been silent for a while: between two pieces of a sentence there are short holes."""
        since = 0.0

        def quiet() -> bool:
            nonlocal since
            since = 0.0 if self._speaking else since or time.monotonic()
            return bool(since) and time.monotonic() - since >= pause

        return await self._wait_until(quiet, seconds)

    async def _borrow_microphone(self) -> None:
        """While the page listens, Windows gives the other programs a recording almost without sound."""
        self._mic_free.clear()
        await self._ws_send_json({"type": "microphone", "on": False})
        try:
            await asyncio.wait_for(self._mic_free.wait(), 2.5)
            await asyncio.sleep(0.4)
        except TimeoutError:
            pass  # an older page still open: the recording is tried anyway

    def _return_microphone(self) -> None:
        """The page switches it on again only if it was on before."""
        self._recording = ""
        level, self._mic_level = self._mic_level, None

        async def give_back() -> None:
            if level is not None:
                await asyncio.to_thread(system.microphone_level, level)
            await self._ws_send_json({"type": "microphone", "on": True})

        self._mic_task = asyncio.create_task(give_back())

    async def _explain_no_recording(self, begun: dict[str, Any]) -> dict[str, Any]:
        """The first time, a chat program asks for the microphone, and everything stops until somebody answers."""
        asked = await asyncio.to_thread(
            grounding.locate_target_on_screen, recording.PERMISSION, self.settings.gemini_api_key, self.settings.gemini_grounding_model
        )
        if not asked.get("found"):
            return begun
        return {
            "status": "error",
            "permission_needed": True,
            "error": "NOTHING IS BEING RECORDED: the program is asking for permission to use the microphone, on the screen now. Tell the user, and ask "
            "whether to allow it. If they say yes, press that button with desktop_locate_and_click, then call voice_message again. Do not say the message.",
        }

    @staticmethod
    def _still_recording(sent: bool) -> str:
        wanted = "send" if sent else "discard"
        return f"The {wanted} button was not found: the program is STILL RECORDING. Look at the screen now and click the {wanted} button."

    async def _finish_recording(self, begun: dict[str, Any], spoken: Callable[[], Any]) -> tuple[bool, bool]:
        """Waits for the end of the speech, then sends or discards. The recording ends whatever happens. Returns (sent, ended)."""

        def locate() -> dict[str, Any] | None:
            seen = grounding.locate_target_on_screen(recording.SEND, self.settings.gemini_api_key, self.settings.gemini_grounding_model)
            return seen if seen.get("found") else None

        try:
            send = bool(await spoken()) and not self._stopped
        except BaseException:
            if begun["how"] == "hold":
                recording.release(begun, False)  # at once: the user has just asked to stop everything
            else:
                self._ending = asyncio.ensure_future(asyncio.to_thread(recording.end, begun, False))
            self._return_microphone()
            raise
        self._ending = asyncio.ensure_future(asyncio.to_thread(recording.end, begun, send, locate if send else None))
        try:
            return send, await asyncio.shield(self._ending)
        finally:
            self._return_microphone()

    async def _speak_into_message(self, begun: dict[str, Any], text: str) -> None:
        turns = self._turns
        gate = SpeechGate()
        meter = system.MicrophoneMeter(gate.level)
        say = f"[AUTOMATIC CHECK, this is not the user] The recording is on. Say now, word for word and nothing else: «{text}»"

        async def tell(message: str) -> None:
            await self._forward("send_client_content", turns={"role": "user", "parts": [{"text": message}]}, turn_complete=True)

        async def spoken() -> bool:
            if not await self._wait_until(lambda: self._speaking, SPEAK_SECONDS):
                await tell(say)
                if not await self._wait_until(lambda: self._speaking, 10):
                    return False
            # Its turn may go on and say the message again: once is enough
            said = await self._wait_until(lambda: self._turns != turns or closeness(self._recorded_words, text) >= 0.9, MAX_VOICE_SECONDS)
            finished = said and await self._wait_quiet(0.7, MAX_VOICE_SECONDS)
            if finished and self._turns == turns:
                self._hush_until = time.monotonic() + 4
            return finished and says(self._recorded_words, text)

        meter.start()
        try:
            sent, ended = await self._finish_recording(begun, spoken)
        finally:
            meter.stop()
        if self._stopped:
            return
        head = "[AUTOMATIC CHECK, this is not the user] "
        if not ended:
            await self._ws_send_json({"type": "warning", "message": self._still_recording(sent)})
            await tell(head + self._still_recording(sent))
            return
        if not sent:
            self.tracker.pending = False
            self._voice_retries += 1
            await self._ws_send_json({"type": "warning", "message": f"Voice message thrown away, not sent. Said: {self._recorded_words.strip() or '-'}"})
            await tell(
                head + "What was recorded was not the message, so it was thrown away: nothing was sent. "
                + (
                    "Without saying anything first, call voice_message again with the same text, then say only that text."
                    if self._voice_retries < 2
                    else "It is the second time: do not try again, tell the user in one sentence."
                )
            )
            return
        self._voice_retries = 0
        if await asyncio.to_thread(recording.is_over, begun):
            self.tracker.verified()
            faint = gate.faint
            await tell(
                head + "The voice message has been recorded and sent, and the user's microphone is on again as before. Say so in a few words."
                + (" The PC's microphone picked up very little, though: ask the user to listen to it, and suggest a higher volume." if faint else "")
            )
        else:
            self.tracker.pending = True
            self._schedule_check()

    def _note_contact(self, result: dict[str, Any]) -> None:
        page = browser_dom.current_page()
        place = f"{page['url']} {page['title']}"
        # Not in a mailbox: there the answer goes to whoever wrote the mail that was opened
        if app_guides.sends_a_message(place, "") and not re.search(r"mail|outlook|posta", place, re.IGNORECASE):
            self.tracker.opened(result)
            if result.get("similar_entries"):
                result["similar_note"] = "Others here have a similar name: if the user did not say which one, ask before writing."
                return
        result.pop("entry", None)
        result.pop("similar_entries", None)

    def _guide(self, name: str, result: dict[str, Any]) -> str:
        """What is worth knowing about the program just reached, once per conversation."""
        if name not in GUIDED_TOOLS or result.get("status") not in {"ok", "warning"}:
            return ""
        clues = [str(result.get(k) or "") for k in ("url", "title", "window", "focused_title")]
        if name.startswith("desktop_"):
            clues.append(win32.process_name(win32.target_hwnd()))
        return app_guides.guide_for(*clues, known=self._guides_given)

    async def _web_page_in_front(self) -> bool:
        hwnd = win32.target_hwnd()
        if not hwnd or not win32.is_browser_hwnd(hwnd):
            return False
        try:
            return await browser_dom.controls_window(win32.window_title(hwnd), self.settings.cdp_port)
        except Exception:
            return False

    async def _verify(self, expected: str = "") -> dict[str, Any]:
        """Independent check against the user's own words. A positive answer settles the task."""
        check = await asyncio.to_thread(
            grounding.verify_screen_state,
            expected,
            self.settings.gemini_api_key,
            self.settings.gemini_grounding_model,
            self.tracker.request_to_judge,
            list(self.tracker.actions),
            self.tracker.reply,
            self.tracker.before,
        )
        if check["achieved"]:
            self.tracker.verified()
        else:
            self.tracker.check_failed()
        return check

    def _new_text_on_screen(self) -> list[str]:
        """What the program answered. Only for windows read from pixels (RDP, old ERPs), where nothing else tells."""
        lines = desktop.picture_lines()
        if lines is None:
            return []
        known = {pixels.fold(line) for line in self._last_lines}
        self._last_lines = lines
        return [line for line in lines if pixels.fold(line) not in known][:14] if known else []

    def _schedule_check(self) -> None:
        if self._recording:
            return  # nothing to look at until the message is sent
        if self.tracker.declined:
            # Not done because the user said no: nothing to correct. The next turn starts from the user, whose words
            # may be transcribed after the assistant has already acted on them.
            self.tracker.pending = False
            self.tracker.declined = bool(self.active_tool_tasks)
            return
        if self.tracker.pending and not self.active_tool_tasks and (self._check_task is None or self._check_task.done()):
            self._check_task = asyncio.create_task(self._auto_check())

    def _turn_finished(self) -> None:
        said, acted = self._turn_text, self._turn_acted
        self._turn_text, self._turn_acted = "", False
        self._turns += 1
        self._hush_until = 0.0
        if self._recording:
            return  # those words were the message, not a promise
        promised = announces_action(said) or (
            asks_to_remember(self.tracker.latest) and not self.tracker.worked and "?" not in said and bool(said.strip())
        )
        if not acted and not self.active_tool_tasks and self._nudges < 2 and promised:
            self._promise_task = asyncio.create_task(self._hold_to_promise(said))

    async def _hold_to_promise(self, said: str) -> None:
        await asyncio.sleep(PROMISE_SECONDS)  # the action may simply arrive a little later
        if self._stopped or self._turn_acted or self._turn_text or self.active_tool_tasks or self.tracker.declined:
            return
        self._nudges += 1
        text = promise_message(self.settings.language, said)
        await self._forward("send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)

    def _cancel_check(self) -> None:
        if self._promise_task is not None and not self._promise_task.done():
            self._promise_task.cancel()
        if self._check_task is not None and not self._check_task.done():
            self._check_task.cancel()

    async def _auto_check(self) -> None:
        """Runs when the assistant ends its turn without proof. The user should never be the one who notices."""
        await asyncio.sleep(0.4)
        if self._stopped or self.active_tool_tasks or not self.tracker.pending:
            return
        call_id, started = f"check-{time.time_ns()}", time.perf_counter()
        event: dict[str, Any] = {"type": "tool_event", "call_id": call_id, "tool": "auto_check", "args": {"request": self.tracker.request}}
        await self._ws_send_json({**event, "status": "running"})
        try:
            async with self._ui_lock:
                check = await self._verify()
        except asyncio.CancelledError:
            await self._ws_send_json({**event, "status": "cancelled"})
            raise
        except Exception as exc:
            check = {"status": "error", "error": str(exc)}
        ok = check.get("achieved") is True
        elapsed = round((time.perf_counter() - started) * 1000)
        await self._ws_send_json({**event, "status": "completed" if ok else "error", "duration_ms": elapsed, "result": check})
        if ok or check.get("status") == "error":
            return
        if check["assistant_admits"] or self.tracker.corrections > MAX_CORRECTIONS:
            self.tracker.pending = False  # the user already knows
            return
        self.tracker.corrections += 1
        message = correction_message(
            self.settings.language, self.tracker.request, check, self.tracker.corrections > MAX_CORRECTIONS
        )
        self.tracker.reply = ""
        await self._forward(
            "send_client_content", turns={"role": "user", "parts": [{"text": message}]}, turn_complete=True
        )

    def _note_echo(self, call_id: str, name: str, args: Any) -> None:
        """Live models sometimes send the same block of calls twice before seeing any result: that would add an order
        line twice. "block": the click ends an exact copy of the actions before its twin. "repeat": the same click twice
        in a row, which is legitimate on a "+" button and is only suppressed when it needs an approval."""
        if name not in SCREEN_TOOLS:
            return
        if not self.active_tool_tasks:
            self._wave.clear()
        content = f"{name} {json.dumps(args if isinstance(args, dict) else {}, sort_keys=True, ensure_ascii=False)}"
        done = [c for _, c in self._wave]
        self._wave.append((call_id, content))
        if content not in done or "click" not in name:
            return
        twin = len(done) - 1 - done[::-1].index(content)
        between = done[twin + 1 :]
        if not between:
            if self._wave[twin][0] in self.active_tool_tasks:  # otherwise its result was known: it was a decision
                self._echoes[call_id] = "repeat"
        elif len(between) <= twin and done[twin - len(between) : twin] == between:
            self._echoes[call_id] = "block"

    def _spawn_tool_calls(self, session: Any, function_calls: list[Any]) -> None:
        self._turn_acted = True
        for call in function_calls:
            call_id = str(getattr(call, "id", "") or f"call-{time.time_ns()}")
            self._note_echo(call_id, str(getattr(call, "name", "") or ""), getattr(call, "args", None))
            task = asyncio.create_task(self.execute_tool_call(session, call, call_id))
            self.active_tool_tasks[call_id] = task

    async def notify_emergency(self) -> None:
        await self._ws_send_json({"type": "emergency_stopped"})

    async def emergency_stop(self) -> None:
        self._stopped = True
        self.stream_screen(False)
        self._cancel_check()
        if self._voice_task is not None and not self._voice_task.done():
            self._voice_task.cancel()  # throws the recording away
        for call_id, fut in list(self.pending_approvals.items()):
            if not fut.done():
                fut.set_result(False)
            self.pending_approvals.pop(call_id, None)

        for call_id, task in list(self.active_tool_tasks.items()):
            if not task.done():
                task.cancel()
            self.active_tool_tasks.pop(call_id, None)


    async def _receive_from_gemini(self, session: Any) -> None:
        while not self._stopped:
            async for response in session.receive():
                if self._stopped:
                    return

                update = getattr(response, "session_resumption_update", None)
                if update and getattr(update, "resumable", False) and getattr(update, "new_handle", None):
                    self._resume_handle = update.new_handle
                if getattr(response, "go_away", None):
                    self._going_away = True

                server_content = getattr(response, "server_content", None)
                if server_content is not None or getattr(response, "tool_call", None):
                    self._waiting_since = 0.0
                if server_content is not None:
                    if getattr(server_content, "interrupted", False):
                        await self._ws_send_json({"type": "interrupted"})

                    input_tr = getattr(server_content, "input_transcription", None)
                    if input_tr and getattr(input_tr, "text", None):
                        self._nudges = 0
                        self.heard_at = time.monotonic()
                        self._cancel_check()  # the user is speaking: listen instead of correcting
                        self.tracker.user_said(input_tr.text)
                        await self._ws_send_json(
                            {"type": "transcript", "role": "user", "text": input_tr.text}
                        )

                    output_tr = getattr(server_content, "output_transcription", None)
                    if output_tr and getattr(output_tr, "text", None):
                        self.tracker.assistant_said(output_tr.text)
                        self._turn_text += output_tr.text
                        if self._recording == "assistant":
                            self._recorded_words += output_tr.text
                        await self._ws_send_json(
                            {"type": "transcript", "role": "model", "text": output_tr.text}
                        )

                    model_turn = getattr(server_content, "model_turn", None)
                    if model_turn and getattr(model_turn, "parts", None):
                        for part in model_turn.parts:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                await self._ws_send_audio(inline.data)
                            text = getattr(part, "text", None)
                            if text:
                                await self._ws_send_json({"type": "model_text", "text": text})

                    if getattr(server_content, "generation_complete", False) and self.remote:
                        await self._ws_send_json({"type": "generation_complete"})  # the end of the turn waits for the voice to be heard

                    if getattr(server_content, "turn_complete", False):
                        self._reconnects = 0
                        self.tracker.turn_ended()
                        self._schedule_check()
                        self._turn_finished()
                        await self._ws_send_json({"type": "turn_complete"})

                tool_call = getattr(response, "tool_call", None)
                if tool_call and getattr(tool_call, "function_calls", None):
                    self._spawn_tool_calls(session, list(tool_call.function_calls))

                cancellation = getattr(response, "tool_call_cancellation", None)
                if cancellation and getattr(cancellation, "ids", None):
                    for cid in cancellation.ids:
                        task = self.active_tool_tasks.pop(str(cid), None)
                        if task and not task.done():
                            task.cancel()
                        fut = self.pending_approvals.pop(str(cid), None)
                        if fut and not fut.done():
                            fut.set_result(False)

                if self._going_away and self._resume_handle and not self.active_tool_tasks:
                    return  # the server announced it will close: move to a new connection between two turns

    async def _forward(self, method: str, **payload: Any) -> None:
        """Sends to the current Live connection; input arriving while it is being replaced is dropped."""
        session = self._session
        if session is None:
            return
        try:
            async with self._client_send_lock:
                await getattr(session, method)(**payload)
        except Exception:
            pass  # the Gemini receiver notices the broken connection and handles it

    async def add_context(self, text: str) -> None:
        """Tells the running conversation about something new without asking for a reply."""
        await self._forward(
            "send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=False
        )

    async def _receive_from_browser(self) -> None:
        while not self._stopped:
            message = await self.websocket.receive()
            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                self._stopped = True
                return

            raw_bytes = message.get("bytes")
            if raw_bytes and len(raw_bytes) > 1:
                prefix = raw_bytes[0]
                payload = raw_bytes[1:]
                if prefix == PREFIX_AUDIO:
                    if self._recording:
                        continue  # words meant for the chat are not a request
                    await self._forward(
                        "send_realtime_input", audio=types.Blob(data=payload, mime_type="audio/pcm;rate=16000")
                    )
                elif prefix == PREFIX_VIDEO:
                    await self._forward(
                        "send_realtime_input", video=types.Blob(data=payload, mime_type="image/jpeg")
                    )
                continue

            raw_text = message.get("text")
            if not raw_text:
                continue
            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError:
                continue

            action = data.get("type")
            if action == "text":
                text = str(data.get("text", "")).strip()
                if text:
                    self._nudges = 0
                    self.heard_at = time.monotonic()
                    self._cancel_check()
                    self.tracker.turn_ended()
                    self.tracker.user_said(text)
                    if self.journal is not None:
                        self.journal.note({"type": "transcript", "role": "user", "text": text})
                    await self._forward(
                        "send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True
                    )
            elif action == "approval_decision":
                call_id, yes = str(data.get("call_id", "")), bool(data.get("approved", False))
                if not self.resolve_approval(call_id, yes):
                    self.work.resolve(call_id, yes)
            elif action == "set_safety_mode":
                raw_m = str(data.get("mode", "")).lower()
                mode: SafetyMode = raw_m if raw_m in {"confirm", "smart", "auto"} else "smart"  # type: ignore[assignment]
                self.safety_mode = mode
                await self._ws_send_json({"type": "safety_mode_updated", "mode": mode})
            elif action == "screen_direct":
                self.stream_screen(bool(data.get("on")), float(data.get("fps") or 1), bool(data.get("grid")))
            elif action == "microphone_free":
                self._mic_free.set()
            elif action == "speaking":
                self._speaking = bool(data.get("on"))
            elif action == "screen_source":
                self.screen_surface = str(data.get("surface") or "monitor")
            elif action == "emergency_stop":
                await asyncio.to_thread(self.work.stop_all)
                await self.emergency_stop()
                return

    def stream_screen(self, on: bool, fps: float = 1.0, grid: bool = False) -> None:
        """The whole screen taken by the program itself: no window to choose, and coordinates always match the mouse."""
        if self._screen_task is not None:
            self._screen_task.cancel()
            self._screen_task = None
        if on:
            self.screen_surface = "monitor"
            self._screen_task = asyncio.create_task(self._stream_screen(max(0.25, min(2.0, fps)), grid))

    async def _stream_screen(self, fps: float, grid: bool) -> None:
        previous: Any = None
        sent_at = 0.0
        while not self._stopped:
            started = time.monotonic()
            image = await asyncio.to_thread(desktop.grab_screen)
            if image is not None:
                small = await asyncio.to_thread(desktop.frame_signature, image)
                # A still screen is sent every 4 seconds only, to save quota and context
                if previous is None or started - sent_at >= 4 or desktop.signature_changed(previous, small):
                    previous, sent_at = small, started
                    jpeg = await asyncio.to_thread(desktop.live_jpeg, image, grid)
                    await self._send_frame(None, jpeg)
                    async with self._ws_send_lock:
                        try:
                            await self.websocket.send_bytes(bytes([PREFIX_VIDEO]) + jpeg)
                        except Exception:
                            return  # the page is gone
            await asyncio.sleep(max(0.05, 1 / fps - (time.monotonic() - started)))

    async def _watch_reminders(self) -> None:
        """Says the reminders that are due, waiting for a pause so as not to talk over the user or an action."""
        while not self._stopped:
            await asyncio.sleep(2.0)
            if self._session is None or self.active_tool_tasks or self.pending_approvals or self._turn_text or self._recording:
                continue
            if self.remote or (self.phone is not None and self.phone.takes_over()):
                continue  # nobody is here to listen: the phone tells
            news = self.work.take_news()
            if news:
                await self._tell_news(news[0])
                continue
            ready = await asyncio.to_thread(reminders.due)
            if not ready:
                continue
            listing = "; ".join(f"{r['text']} ({r['at'].replace('T', ' ')[:16]})" for r in ready)
            await self._ws_send_json({"type": "reminder", "text": listing})
            text = (
                f"[MESSAGGIO DI SISTEMA, non parla l'utente] Promemoria scaduto: {listing}. Dillo all'utente in una frase, senza usare strumenti."
                if self.settings.language == "it"
                else f"[SYSTEM MESSAGE, this is not the user] Reminder due: {listing}. Tell the user in one sentence, using no tools."
            )
            await self._forward("send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)

    async def _tell_news(self, news: dict[str, Any]) -> None:
        """A job has ended, or needs to know something. What it reports was written by a model that read files and pages: it is told, not obeyed."""
        it = self.settings.language == "it"
        if news["type"] == "plan_ended":
            if not news.get("shown"):
                news["shown"] = True
                await self._ws_send_json({"type": "plan_ended", "title": news["task"], "text": news["report"], "ok": news["status"] == "done"})
            text = (
                f"[MESSAGGIO DI SISTEMA, non parla l'utente] È pronto ciò che l'utente aveva pianificato, «{news['task'][:160]}»: «{news['report'][:2500]}» Nella pagina il testo "
                "c'è già per intero: di' all'utente l'essenziale in poche frasi, con gli orari esatti, senza usare strumenti."
                if it
                else f"[SYSTEM MESSAGE, this is not the user] What the user had scheduled is ready, “{news['task'][:160]}”: “{news['report'][:2500]}” The page already shows the whole "
                "text: tell the user what matters in a few sentences, with the exact times, using no tools."
            )
        elif news["type"] == "job_question":
            text = (
                f"[MESSAGGIO DI SISTEMA, non parla l'utente] Il lavoro «{news['task'][:160]}» ha bisogno di sapere: {news['question'][:600]} Fai questa domanda "
                "all'utente e, quando risponde, passa la risposta con work_answer."
                if it
                else f"[SYSTEM MESSAGE, this is not the user] The job “{news['task'][:160]}” needs to know: {news['question'][:600]} Ask the user, and when they answer "
                "pass it on with work_answer."
            )
        else:
            notes = " ".join(news["notes"])
            text = (
                f"[MESSAGGIO DI SISTEMA, non parla l'utente] Il lavoro «{news['task'][:160]}» è terminato (esito: {news['status']}). Resoconto: «{news['report'][:1500]}» "
                f"{notes} Riferiscilo all'utente in poche frasi, compreso ciò che non è riuscito o che resta da fare a lui, senza usare strumenti."
                if it
                else f"[SYSTEM MESSAGE, this is not the user] The job “{news['task'][:160]}” has ended (outcome: {news['status']}). Report: “{news['report'][:1500]}” "
                f"{notes} Tell the user in a few sentences, including what did not work out or is left to them, using no tools."
            )
        await self._forward("send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)

    async def _watch_stall(self) -> None:
        """Wakes the model up when it received a tool result and then went silent, leaving the task half done."""
        while not self._stopped:
            await asyncio.sleep(1.0)
            waiting = self._waiting_since
            if not waiting or time.monotonic() - waiting < STALL_SECONDS or self.active_tool_tasks or self._nudges >= 2 or self._recording:
                continue
            self._nudges += 1
            self._waiting_since = 0.0
            await self._ws_send_json({"type": "warning", "message": "Gemini stalled after a tool result: asking it to continue."})
            request = self.tracker.request
            text = (
                f"[CONTROLLO AUTOMATICO, non parla l'utente] Ti sei fermato dopo l'ultimo risultato. Completa la richiesta «{request}», oppure di' che cosa manca."
                if self.settings.language == "it"
                else f"[AUTOMATIC CHECK, this is not the user] You stopped after the last result. Complete the request \"{request}\", or say what is missing."
            )
            if self.tracker.declined:
                text = (
                    "[CONTROLLO AUTOMATICO, non parla l'utente] L'utente ha detto no: di' in una frase che cosa non è stato fatto, senza riprovare."
                    if self.settings.language == "it"
                    else "[AUTOMATIC CHECK, this is not the user] The user said no: say in one sentence what was not done, without retrying."
                )
            await self._forward("send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)

    def _forget_conversation(self) -> None:
        """What waits in the queue or for a yes belongs to the lost conversation; what is already running finishes."""
        self._conversation += 1
        self._guides_given.clear()
        self._resume_handle = None
        self._waiting_since = 0.0
        self._cancel_check()
        self.tracker.pending = False
        for call_id, task in list(self.active_tool_tasks.items()):
            if call_id not in self._executing and not task.done():
                task.cancel()

    async def _switch_model(self) -> bool:
        """Moves to a model with quota left. The conversation restarts, because it belongs to the old model."""
        self._exhausted.add(self._model)
        following = next((m for m in FALLBACK_LIVE_MODELS if m not in self._exhausted), None)
        if following is None:
            return False
        await self._ws_send_json({"type": "model_switched", "from": self._model, "to": following})
        self._model, self._reconnects = following, 0
        self._forget_conversation()
        return True

    async def run(self) -> None:
        client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options={"api_version": "v1beta"},
        )
        recv_browser: asyncio.Task[None] | None = None
        restarted = ""
        stall_watch = asyncio.create_task(self._watch_stall())
        reminder_watch = asyncio.create_task(self._watch_reminders())
        loop = asyncio.get_running_loop()

        def from_job(event: dict[str, Any]) -> None:  # called by the threads of the jobs
            asyncio.run_coroutine_threadsafe(self._ws_send_json(event), loop)

        self.work.listeners.add(from_job)
        try:
            while not self._stopped:
                error: BaseException | None = None
                self._going_away = False
                config = build_live_config(self.settings, self._resume_handle, phone=self.phone is not None and self.phone.connected, remote=self.remote)
                try:
                    async with client.aio.live.connect(model=self._model, config=config) as session:
                        self._session = session
                        await self._ws_send_json(
                            {
                                "type": "resumed" if recv_browser else "ready",
                                "model": self._model,
                                "voice": self.settings.gemini_voice,
                                "safety_mode": self.safety_mode,
                            }
                        )
                        if recv_browser is None:
                            recv_browser = asyncio.create_task(self._receive_from_browser())
                        if restarted:
                            text = restart_message(self.settings.language, self.tracker.request, restarted == "model")
                            restarted = ""
                            await self._forward(
                                "send_client_content", turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True
                            )
                        recv_gemini = asyncio.create_task(self._receive_from_gemini(session))
                        await asyncio.wait({recv_gemini, recv_browser}, return_when=asyncio.FIRST_COMPLETED)
                        if recv_browser.done():
                            self._stopped = True
                            recv_gemini.cancel()
                            error = recv_browser.exception()
                        else:
                            error = recv_gemini.exception()
                except Exception as exc:
                    error = error or exc
                finally:
                    self._session = None

                if self._stopped:
                    if error and not isinstance(error, (WebSocketDisconnect, asyncio.CancelledError)):
                        await self._ws_send_json({"type": "error", "message": str(error)})
                    break
                if error is not None and _MODEL_GONE_RE.search(str(error)) and await self._switch_model():
                    if recv_browser is not None:  # otherwise nobody has spoken yet: the notice in the page is enough
                        restarted = "model"
                    continue
                self._reconnects += 1
                if self._resume_handle and re.search("session not found|expired", str(error), re.IGNORECASE):
                    # Gemini no longer knows the conversation: better a new one than a dead microphone.
                    self._forget_conversation()
                    if self._reconnects <= MAX_RECONNECTS:
                        restarted = "connection"
                        await self._ws_send_json({"type": "warning", "message": "Gemini lost the conversation: starting a new one."})
                        continue
                if not self._resume_handle or self._reconnects > MAX_RECONNECTS:
                    detail = str(error) if error else "connection closed by the server"
                    await self._ws_send_json({"type": "error", "message": f"Gemini Live connection failed: {detail}"})
                    break
                await asyncio.sleep(0.3 * (self._reconnects - 1))
        finally:
            self.work.listeners.discard(from_job)
            stall_watch.cancel()
            reminder_watch.cancel()
            self.stream_screen(False)
            if recv_browser is not None and not recv_browser.done():
                recv_browser.cancel()
            await self.emergency_stop()
