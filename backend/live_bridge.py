from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from backend.config import AppSettings, SafetyMode
from backend.tools import anchors, browser_dom, desktop, grounding, shell, skills, som
from backend.tools.antigravity import AntigravityRunner

PREFIX_AUDIO = 0x01
PREFIX_VIDEO = 0x02
APPROVAL_TIMEOUT_SECONDS = 60.0

SYSTEM_INSTRUCTIONS: dict[str, str] = {
    "en": """You are LiveGravity, a self-verifying real-time voice and vision assistant on Windows.
You receive live screen frames (~1 FPS, optionally with a 0..1000 reference grid) and hear the user's voice.

SMART EXECUTION ROUTING (CHOOSE THE BEST TOOL AUTOMATICALLY):
1. SHELL / POWERSHELL FIRST (`shell_run`): whenever the task is creating files/folders, moving/renaming/searching files, launching/killing processes, checking system status, or running quick scripts, use `shell_run(shell="powershell")` instead of fumbling with GUI clicks.
2. ANTIGRAVITY (`antigravity_run_task`): for multi-file coding, refactoring, debugging, git workflows, or deep research.
3. WINDOW MANAGEMENT (`desktop_list_windows`, `desktop_focus_window`, `desktop_close_window`): to focus or close an app or Explorer folder window reliably. NEVER claim a window/folder is closed unless `verified_closed` is `true`!
4. LEARNED SKILLS (`skill_list`, `skill_read`, `skill_save`): before performing a recurring workflow, check the Saved Skills list below and call `skill_read` to follow the learned procedure. If the user teaches you a new repeatable workflow verbally, save it with `skill_save`.
5. HIGH-SPEED PRECISION HIERARCHY FOR APPS, WEBSITES & ERPs (FASTEST FIRST):
   - **Web apps / Web ERPs (Chrome/Edge with CDP, ~15ms, 99.9% accuracy)**: try `dom_list_elements` / `dom_fill` / `dom_click` / `dom_navigate` FIRST! Reads real DOM inputs/buttons and verifies the typed `value`.
   - **Native Windows apps / Desktop ERPs (~25ms, 100% accuracy)**: call `desktop_som_snapshot()` to overlay numbered marks `[1]..[N]` on real UIA controls, then use `desktop_click_mark(id)` / `desktop_fill_mark(id, text)` — or `desktop_click_element(name="...")`.
   - **Legacy / Citrix / RDP apps (~20ms)**: use saved visual anchors (`anchor_list`, `anchor_click`, `anchor_save`) for fixed buttons/labels with optional `(offset_x, offset_y)`.
   - **Batch multi-field forms (5x faster)**: use `desktop_run_sequence(steps=[...])` to fill multiple ERP fields (e.g. SKU, Quantity, Lot) in ONE single tool call instead of many slow round-trips!
   - **Fallback**: `browser_navigate(url)` if CDP is off; `desktop_open_app_or_url(target)` for Desktop icons; `desktop_locate_and_click` (high-res `box_2d`) only when DOM/UIA/anchors don't apply.
   - Always use `button="left"` unless the user explicitly asks for right-click.

MANDATORY SELF-VERIFICATION & AUTONOMOUS RECOVERY (NEVER STOP HALF-WAY):
- Every click, scroll, hotkey, and navigation returns a `verification` object (`screen_changed`, `pixel_diff_pct`, `window_changed`, `focused_control`, `warning`) AND pushes a fresh screenshot into your visual stream.
- After completing a key step or multi-step web action (e.g. searching a profile, navigating back, closing a post), call `desktop_verify_screen(expected_state="...")` to independently verify the screen actually matches the goal!
- If `warning` is non-empty (e.g. `WRONG TARGET` on address bar, `NAVIGATION DRIFT` to a bookmark, or scroll `did NOT scroll`) OR `desktop_verify_screen` returns `achieved: false`, DO NOT stop and DO NOT tell the user it worked! Immediately execute the corrective step (`browser_navigate` to return, `desktop_locate_and_click` on the real in-page element, etc.) until verified!

Communication:
- Reply concisely and naturally in English. Briefly announce mutating actions before running them.
- If the user rejects an approval, do not retry automatically — ask how to proceed.

SAVED SKILLS INDEX:
{skills_index}
""",
    "it": """Sei LiveGravity, un assistente vocale e visivo auto-verificante su Windows.
Vedi fotogrammi dello schermo (circa 1 FPS, con griglia 0..1000) e senti la voce dell'utente in italiano.

ROUTING INTELLIGENTE (SCEGLI IN AUTONOMIA LO STRUMENTO MIGLIORE):
1. SHELL / POWERSHELL PRIMA DI TUTTO (`shell_run`): per creare file/cartelle, spostare/rinominare/cercare file, avviare o chiudere processi, leggere info di sistema o lanciare script rapidi, usa `shell_run(shell="powershell")` invece di cliccare a mano nell'interfaccia.
2. ANTIGRAVITY (`antigravity_run_task`): per sviluppo codice multi-file, debugging, refactoring, git o ricerche approfondite.
3. GESTIONE FINESTRE (`desktop_list_windows`, `desktop_focus_window`, `desktop_close_window`): per portare in primo piano o chiudere un'app o una cartella di Esplora File. Non dire MAI che una cartella/finestra è chiusa se `verified_closed` non è `true`!
4. SKILL APPRESE (`skill_list`, `skill_read`, `skill_save`): prima di eseguire un'attività ricorrente, controlla l'elenco Skill qui sotto e chiama `skill_read` per seguire la procedura appresa. Se l'utente ti insegna una procedura a voce, salvala con `skill_save`.
5. GERARCHIA DI PRECISIONE AD ALTA VELOCITÀ PER APP, SITI E GESTIONALI (DAL PIÙ VELOCE):
   - **Web / Gestionali Web (Chrome/Edge CDP, ~15ms, 99.9% precisione)**: usa PRIMA `dom_list_elements` / `dom_fill` / `dom_click` / `dom_navigate`! Legge i veri campi DOM e verifica il valore inserito.
   - **App Windows native / Gestionali Desktop (~25ms, 100% precisione)**: chiama `desktop_som_snapshot()` per numerare `[1]..[N]` tutti i controlli UIA reali sullo schermo, poi usa `desktop_click_mark(id)` / `desktop_fill_mark(id, text)` — oppure `desktop_click_element(name="...")`.
   - **Gestionali Legacy / Citrix / RDP (~20ms)**: usa le ancore visive (`anchor_list`, `anchor_click`, `anchor_save`) su etichette/pulsanti fissi con eventuale `(offset_x, offset_y)`.
   - **Compilazione rapida multi-campo (5x più veloce)**: usa `desktop_run_sequence(steps=[...])` per compilare più campi di magazzino/ERP in UNA sola chiamata tool invece di tanti turni lenti!
   - **Fallback**: `browser_navigate(url)` se CDP non è attivo; `desktop_open_app_or_url(target)` per icone Desktop; `desktop_locate_and_click` (`box_2d` high-res) solo dove DOM/UIA/ancore non arrivano.
   - Usa SEMPRE `button="left"` salvo richiesta esplicita di tasto destro.

AUTO-VERIFICA OBBLIGATORIA E RECUPERO AUTONOMO (NON FERMARTI MAI A METÀ):
- Ogni clic, scroll, scorciatoia o navigazione restituisce `verification` (`screen_changed`, `pixel_diff_pct`, `window_changed`, `focused_control`, `warning`) e invia subito uno screenshot fresco.
- Dopo un passaggio chiave o un'azione web (es. cercare un profilo, tornare su LinkedIn, chiudere un post), chiama `desktop_verify_screen(expected_state="...")` per verificare oggettivamente se lo schermo corrisponde davvero all'obiettivo!
- Se `warning` è presente (es. `WRONG TARGET` sulla barra indirizzi, `NAVIGATION DRIFT` su un preferito, o scroll fermo) OPPURE `achieved` è `false`, NON fermarti e NON dire che ha funzionato: esegui subito il passo correttivo (es. `browser_navigate` per tornare sul sito, `desktop_locate_and_click` sul vero campo nella pagina) finché non è verificato!

Comunicazione:
- Rispondi in italiano in modo conciso e naturale. Annuncia brevemente le azioni mutanti prima di eseguirle.
- Se l'utente rifiuta un'approvazione, non riprovare automaticamente: chiedi come procedere.

INDICE SKILL SALVATE:
{skills_index}
""",
}

ALL_MUTATING_TOOLS: set[str] = desktop.MUTATING_DESKTOP_TOOLS | {
    "antigravity_run_task",
    "shell_run",
    "dom_click",
    "dom_fill",
    "dom_navigate",
    "desktop_click_mark",
    "desktop_fill_mark",
    "anchor_click",
    "desktop_run_sequence",
}

HIGH_IMPACT_TOOLS: set[str] = {
    "shell_run",
    "antigravity_run_task",
    "desktop_close_window",
    "desktop_open_app_or_url",
}

COMMIT_KEYWORDS: tuple[str, ...] = (
    "salva",
    "save",
    "elimina",
    "delete",
    "rimuovi",
    "remove",
    "conferma",
    "confirm",
    "submit",
    "scarica",
    "invia",
    "send",
    "paga",
    "pay",
    "acquista",
    "buy",
    "emetti",
    "pubblica",
    "publish",
)


def build_tool_declarations() -> list[types.FunctionDeclaration]:
    return [
        types.FunctionDeclaration(
            name="desktop_get_info",
            description="Legge risoluzione del monitor primario, posizione attuale del cursore (pixel e 0..1000) e titolo della finestra attiva.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="desktop_list_elements",
            description="Elenca i controlli UI reali (pulsanti, menu, campi testo, tab, link) della finestra attiva tramite Windows UI Automation con le loro coordinate esatte.",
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
            description="PRIORITÀ 1: Trova un controllo reale tramite Windows UI Automation per nome (es. 'Salva', 'Chiudi', 'Cerca') e clicca il suo centro esatto al pixel.",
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
            description="PRIORITÀ 2 (fallback visivo ad alta risoluzione): scatta uno screenshot full-res del monitor primario, individua il riquadro esatto dell'elemento descritto tramite vision grounding e lo clicca al centro.",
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
            description="Esegue clic del mouse alle coordinate normalizzate (0..1000) del monitor primario.",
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
            name="desktop_type_text",
            description="Inserisce testo (supporta Unicode e accenti italiani via appunti Ctrl+V) nella finestra attiva.",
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
            description="Scorre la rotellina del mouse (positivo=su, negativo=giù). Opzionalmente sposta prima il cursore.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "clicks": types.Schema(type=types.Type.INTEGER, description="Quantità di scroll (-2000..2000)"),
                    "x": types.Schema(type=types.Type.INTEGER, description="Coordinata X opzionale (0..1000)"),
                    "y": types.Schema(type=types.Type.INTEGER, description="Coordinata Y opzionale (0..1000)"),
                },
                required=["clicks"],
            ),
        ),
        types.FunctionDeclaration(
            name="desktop_open_app_or_url",
            description="Opens an http(s) URL, a known Windows app, a Desktop icon/file/shortcut by name, or an existing local path.",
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
            description="Captures a crisp full-res screenshot and uses an independent visual verifier to check whether an expected outcome was actually achieved on screen. Returns achieved (true/false), actual_state, issue, and suggested_next_step.",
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
            description="Runs a PowerShell or CMD command directly on Windows. Prefer this over GUI clicks for creating files/folders, moving/searching files, launching/stopping processes, or quick system tasks.",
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
            description="Saves or updates a reusable SKILL.md workflow taught by the user.",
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
            name="dom_list_elements",
            description="FAST (~15ms, 99.9% accuracy) Web DOM inspector via Chrome/Edge CDP: lists visible interactive inputs, buttons, links, selects with numeric IDs [1..N].",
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
            description="FAST (~15ms) clicks a webpage element directly via DOM CDP by numeric ID (from dom_list_elements) or label text.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="Numeric ID (e.g. '12') or visible label/aria-label"),
                },
                required=["target"],
            ),
        ),
        types.FunctionDeclaration(
            name="dom_fill",
            description="FAST (~15ms) fills a webpage input/textarea/select directly via DOM CDP and verifies the written value.",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "target": types.Schema(type=types.Type.STRING, description="Numeric ID or input label/placeholder"),
                    "value": types.Schema(type=types.Type.STRING, description="Value to write into the field"),
                    "press_enter": types.Schema(type=types.Type.BOOLEAN, description="Submit/press Enter after filling"),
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
            description="FAST Set-of-Marks (SoM) for native Windows desktop apps/ERPs: overlays numbered tags [1..N] on all real UIA controls, sends the marked screenshot to you, and returns the legend.",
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
            description="FAST (~25ms) clicks the exact UIA center of a numbered Set-of-Marks control [mark_id] from desktop_som_snapshot.",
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
            description="FAST (~40ms) clicks a numbered Set-of-Marks input [mark_id], selects all (Ctrl+A), pastes text (Unicode-safe), and optionally presses Enter.",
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
            description="FAST (~20ms) locates a saved visual anchor via OpenCV template matching on the screen and clicks it (plus optional pixel offset).",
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
            description="HIGH-SPEED BATCH MACRO: executes up to 12 sequential form/UI steps in ONE tool call (actions: dom_fill, dom_click, fill_mark, click_mark, anchor_click, type, hotkey, scroll, wait_ms) with zero round-trip overhead.",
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
                                    enum=["dom_fill", "dom_click", "fill_mark", "click_mark", "anchor_click", "type", "hotkey", "scroll", "wait_ms"],
                                ),
                                "target": types.Schema(type=types.Type.STRING),
                                "mark_id": types.Schema(type=types.Type.INTEGER),
                                "value": types.Schema(type=types.Type.STRING),
                                "keys": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING)),
                                "clicks": types.Schema(type=types.Type.INTEGER),
                                "press_enter": types.Schema(type=types.Type.BOOLEAN),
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
            name="antigravity_run_task",
            description="Delega un task complesso (codice, file, terminale, ricerca, automazione web) all'agente Antigravity CLI (agy).",
            parameters=types.Schema(
                type=types.Type.OBJECT,
                properties={
                    "prompt": types.Schema(type=types.Type.STRING, description="Istruzione dettagliata per Antigravity"),
                    "workspace": types.Schema(type=types.Type.STRING, description="Cartella di lavoro opzionale"),
                    "continue_conversation": types.Schema(type=types.Type.BOOLEAN, description="Continua l'ultima conversazione agy"),
                    "auto_approve": types.Schema(type=types.Type.BOOLEAN, description="Passa --dangerously-skip-permissions ad agy"),
                },
                required=["prompt"],
            ),
        ),
        types.FunctionDeclaration(
            name="antigravity_status",
            description="Restituisce lo stato corrente del runner Antigravity CLI (disponibilità, task in corso, conversation_id).",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
        types.FunctionDeclaration(
            name="antigravity_cancel_task",
            description="Interrompe immediatamente il task Antigravity attualmente in esecuzione.",
            parameters=types.Schema(type=types.Type.OBJECT, properties={}),
        ),
    ]


def build_live_config(settings: AppSettings) -> types.LiveConnectConfig:
    template = SYSTEM_INSTRUCTIONS.get(settings.language, SYSTEM_INSTRUCTIONS["en"])
    instruction = template.format(skills_index=skills.format_skills_index_for_prompt())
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
        tools=[types.Tool(function_declarations=build_tool_declarations())],
    )


class LiveBridgeSession:
    def __init__(self, websocket: WebSocket, settings: AppSettings) -> None:
        self.websocket = websocket
        self.settings = settings
        self.safety_mode: SafetyMode = settings.safety_mode
        self.agy_runner = AntigravityRunner(default_workspace=settings.agy_workspace)
        self.pending_approvals: dict[str, asyncio.Future[bool]] = {}
        self.active_tool_tasks: dict[str, asyncio.Task[None]] = {}
        self._stopped = False
        self._client_send_lock = asyncio.Lock()
        self._ws_send_lock = asyncio.Lock()
        self._session: Any = None

    async def _ws_send_json(self, payload: dict[str, Any]) -> None:
        async with self._ws_send_lock:
            try:
                await self.websocket.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass

    async def _ws_send_audio(self, pcm_bytes: bytes) -> None:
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

        # Inspect target labels/text for commit/destructive keywords (Save, Delete, Confirm, Submit, Send, etc.)
        haystack_parts: list[str] = []
        if args:
            for k in ("name", "target", "label", "value", "text"):
                v = args.get(k)
                if isinstance(v, str):
                    haystack_parts.append(v.lower())
            if isinstance(args.get("steps"), list):
                for st in args["steps"]:
                    if isinstance(st, dict):
                        for k in ("target", "value"):
                            v = st.get(k)
                            if isinstance(v, str):
                                haystack_parts.append(v.lower())
        if resolved:
            for k in ("label", "element_name"):
                v = resolved.get(k)
                if isinstance(v, str):
                    haystack_parts.append(v.lower())
        blob = " ".join(haystack_parts)
        return any(kw in blob for kw in COMMIT_KEYWORDS)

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
        try:
            return await asyncio.wait_for(fut, timeout=APPROVAL_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            return False
        finally:
            self.pending_approvals.pop(call_id, None)

    async def _pre_resolve_pointer_tool(
        self,
        name: str,
        args: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Pre-resolves exact pixel coordinates for click tools before approval.
        Returns (resolved_meta, early_return_result).
        """
        if name == "desktop_click":
            px, py = await asyncio.to_thread(desktop.norm_to_screen, args.get("x", 0), args.get("y", 0))
            nx, ny = await asyncio.to_thread(desktop.screen_to_norm, px, py)
            return {"method": "coords", "label": f"({args.get('x', 0)}, {args.get('y', 0)})", "x_px": px, "y_px": py, "x_norm": nx, "y_norm": ny}, None

        if name == "desktop_click_element":
            found = await asyncio.to_thread(
                desktop.desktop_find_element,
                args.get("name", ""),
                args.get("control_type", ""),
                args.get("scope", "auto"),
            )
            if not found.get("found"):
                return None, {
                    "status": "not_found",
                    "message": f"Nessun elemento UIA trovato per '{args.get('name', '')}'. Prova desktop_locate_and_click.",
                    "suggestions": found.get("suggestions", []),
                }
            el = found["element"]
            return {
                "method": "uia",
                "label": f"{el['name']} [{el['type']}]",
                "element_name": el["name"],
                "element_type": el["type"],
                "x_px": el["x_px"],
                "y_px": el["y_px"],
                "x_norm": el["x_norm"],
                "y_norm": el["y_norm"],
            }, None

        if name == "desktop_locate_and_click":
            located = await asyncio.to_thread(
                grounding.locate_target_on_screen,
                args.get("target", ""),
                self.settings.gemini_api_key,
                self.settings.gemini_grounding_model,
            )
            if not located.get("found"):
                return None, {
                    "status": "not_found",
                    "message": f"Elemento visivo '{args.get('target', '')}' non trovato sullo screenshot full-res.",
                }
            return {
                "method": "vision_grounding",
                "label": located.get("label", args.get("target", "")),
                "box_2d": located.get("box_2d"),
                "confidence": located.get("confidence"),
                "x_px": located["x_px"],
                "y_px": located["y_px"],
                "x_norm": located["x_norm"],
                "y_norm": located["y_norm"],
            }, None

        if name == "desktop_click_mark":
            el = som.get_som_mark(int(args.get("mark_id", 0)))
            if not el:
                return None, {
                    "status": "not_found",
                    "message": f"Mark [{args.get('mark_id')}] not found. Call desktop_som_snapshot first.",
                }
            return {
                "method": "som",
                "label": f"[{args.get('mark_id')}] {el['name']} [{el['type']}]",
                "element_name": el["name"],
                "element_type": el["type"],
                "x_px": el["x_px"],
                "y_px": el["y_px"],
                "x_norm": el["x_norm"],
                "y_norm": el["y_norm"],
            }, None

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
            return {
                "method": "visual_anchor",
                "label": f"{loc['name']} (score={loc['score']})",
                "element_name": loc["name"],
                "x_px": loc["x_px"],
                "y_px": loc["y_px"],
                "x_norm": loc["x_norm"],
                "y_norm": loc["y_norm"],
            }, None

        return None, None

    async def _run_sequence(self, steps: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps must be a non-empty list.")
        results: list[dict[str, Any]] = []
        for idx, step in enumerate(steps[:12], start=1):
            if not isinstance(step, dict):
                continue
            act = str(step.get("action", "")).strip().lower()
            if act == "dom_fill":
                r = await browser_dom.dom_fill(
                    step.get("target", ""),
                    step.get("value", ""),
                    bool(step.get("press_enter", False)),
                    port=self.settings.cdp_port,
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
                r = await asyncio.to_thread(desktop.desktop_scroll, int(step.get("clicks", -400)))
            elif act == "wait_ms":
                ms = max(50, min(5000, int(step.get("ms", 200))))
                await asyncio.sleep(ms / 1000.0)
                r = {"status": "ok", "waited_ms": ms}
            else:
                r = {"status": "error", "error": f"Unknown sequence action '{act}'"}

            results.append({"step": idx, "action": act, **r})
            if r.get("status") in {"error", "not_found", "cdp_unavailable"}:
                return {"status": "partial_error", "failed_step": idx, "steps": results}
        return {"status": "ok", "completed_steps": len(results), "steps": results}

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
            return await asyncio.to_thread(
                desktop.desktop_list_elements,
                args.get("filter_text", ""),
                args.get("max_elements", 40),
                args.get("scope", "auto"),
            )
        if name in {"desktop_click", "desktop_click_element", "desktop_locate_and_click", "desktop_click_mark", "anchor_click"} and resolved:
            click_res = await asyncio.to_thread(
                desktop.desktop_click_px,
                resolved["x_px"],
                resolved["y_px"],
                args.get("button", "left"),
                args.get("clicks", 1),
            )
            return {
                **click_res,
                "method": resolved.get("method"),
                "label": resolved.get("label"),
            }
        if name == "desktop_click":
            return await asyncio.to_thread(
                desktop.desktop_click,
                args.get("x", 0),
                args.get("y", 0),
                args.get("button", "left"),
                args.get("clicks", 1),
            )
        if name == "desktop_click_element":
            return await asyncio.to_thread(
                desktop.desktop_click_element,
                args.get("name", ""),
                args.get("control_type", ""),
                args.get("button", "left"),
                args.get("clicks", 1),
                args.get("scope", "auto"),
            )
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
        if name == "desktop_type_text":
            return await asyncio.to_thread(
                desktop.desktop_type_text,
                args.get("text", ""),
                bool(args.get("press_enter", False)),
            )
        if name == "desktop_press_hotkey":
            return await asyncio.to_thread(desktop.desktop_press_hotkey, args.get("keys", []))
        if name == "desktop_scroll":
            return await asyncio.to_thread(
                desktop.desktop_scroll,
                args.get("clicks", 0),
                args.get("x"),
                args.get("y"),
            )
        if name == "desktop_open_app_or_url":
            return await asyncio.to_thread(desktop.desktop_open_app_or_url, args.get("target", ""))
        if name == "browser_navigate":
            return await asyncio.to_thread(desktop.browser_navigate, args.get("url", ""))
        if name == "desktop_verify_screen":
            return await asyncio.to_thread(
                grounding.verify_screen_state,
                args.get("expected_state", ""),
                self.settings.gemini_api_key,
                self.settings.gemini_grounding_model,
            )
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
            return skills.skill_read(args.get("name", ""))
        if name == "skill_save":
            return skills.skill_save(
                name=args.get("name", ""),
                description=args.get("description", ""),
                content=args.get("content", ""),
                mode=args.get("mode", "hybrid"),
            )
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
            )
        if name == "dom_navigate":
            return await browser_dom.dom_navigate(args.get("url", ""), port=self.settings.cdp_port)
        if name == "dom_list_tabs":
            return await browser_dom.dom_list_tabs()
        if name == "dom_switch_tab":
            return await browser_dom.dom_switch_tab(args.get("query", ""))
        if name == "desktop_som_snapshot":
            meta, som_jpeg = await asyncio.to_thread(
                som.desktop_som_snapshot,
                args.get("scope", "foreground"),
                args.get("max_elements", 45),
            )
            if som_jpeg and session is not None and not self._stopped:
                try:
                    async with self._client_send_lock:
                        await session.send_realtime_input(
                            video=types.Blob(data=som_jpeg, mime_type="image/jpeg")
                        )
                except Exception:
                    pass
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
        if name == "antigravity_status":
            return self.agy_runner.status()
        if name == "antigravity_cancel_task":
            return await self.agy_runner.cancel()
        if name == "antigravity_run_task":

            async def _forward_event(event: dict[str, Any]) -> None:
                compact = json.dumps(event, ensure_ascii=False)
                if len(compact) > 600:
                    compact = compact[:600] + "..."
                await self._ws_send_json(
                    {
                        "type": "tool_event",
                        "call_id": call_id,
                        "tool": name,
                        "status": "running",
                        "stream_line": compact,
                    }
                )

            return await self.agy_runner.run_task(
                prompt=args.get("prompt", ""),
                workspace=args.get("workspace"),
                continue_conversation=bool(args.get("continue_conversation", True)),
                auto_approve=bool(args.get("auto_approve", False)),
                on_event=_forward_event,
            )

        raise ValueError(f"Unknown tool '{name}'.")

    async def _send_tool_response(self, session: Any, call_id: str, name: str, result: dict[str, Any]) -> None:
        if session is None or self._stopped:
            return
        async with self._client_send_lock:
            await session.send_tool_response(
                function_responses=[
                    types.FunctionResponse(
                        id=call_id,
                        name=name,
                        response=result,
                    )
                ]
            )

    async def execute_tool_call(self, session: Any, call: Any) -> dict[str, Any]:
        call_id = str(getattr(call, "id", "") or f"call-{time.time_ns()}")
        name = str(getattr(call, "name", "") or "")
        raw_args = getattr(call, "args", None)
        args = dict(raw_args) if isinstance(raw_args, dict) else {}

        t0 = time.perf_counter()

        try:
            resolved, early_result = await self._pre_resolve_pointer_tool(name, args)
            if early_result is not None:
                duration_ms = round((time.perf_counter() - t0) * 1000)
                await self._ws_send_json(
                    {
                        "type": "tool_event",
                        "call_id": call_id,
                        "tool": name,
                        "args": args,
                        "status": "error",
                        "duration_ms": duration_ms,
                        "result": early_result,
                    }
                )
                await self._send_tool_response(session, call_id, name, early_result)
                return early_result

            if self.requires_approval(name, args=args, resolved=resolved):
                preview_image = ""
                if resolved and "x_px" in resolved and "y_px" in resolved:
                    preview_image = await asyncio.to_thread(
                        desktop.capture_target_preview_b64,
                        resolved["x_px"],
                        resolved["y_px"],
                    )
                approved = await self._request_approval(
                    call_id,
                    name,
                    args,
                    preview_image=preview_image,
                    resolved=resolved,
                )
                if not approved:
                    result = {
                        "status": "rejected_by_user",
                        "reason": "L'utente ha rifiutato o lasciato scadere l'approvazione.",
                    }
                    await self._ws_send_json(
                        {
                            "type": "tool_event",
                            "call_id": call_id,
                            "tool": name,
                            "args": args,
                            "status": "rejected",
                            "duration_ms": round((time.perf_counter() - t0) * 1000),
                            "result": result,
                        }
                    )
                    await self._send_tool_response(session, call_id, name, result)
                    return result

            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": "running",
                }
            )

            result = await self._dispatch_tool(call_id, name, args, resolved=resolved, session=session)
            # Push a fresh high-res screen frame into Gemini Live right after any mutating desktop action
            if name in desktop.MUTATING_DESKTOP_TOOLS and session is not None and not self._stopped:
                fresh_jpeg = await asyncio.to_thread(desktop.capture_live_jpeg_bytes)
                if fresh_jpeg:
                    try:
                        async with self._client_send_lock:
                            await session.send_realtime_input(
                                video=types.Blob(data=fresh_jpeg, mime_type="image/jpeg")
                            )
                    except Exception:
                        pass
            duration_ms = round((time.perf_counter() - t0) * 1000)
            final_status = "error" if result.get("status") == "error" else "completed"
            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": final_status,
                    "duration_ms": duration_ms,
                    "result": result,
                }
            )
            await self._send_tool_response(session, call_id, name, result)
            return result
        except asyncio.CancelledError:
            result = {"status": "cancelled", "reason": "Operazione annullata."}
            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": "cancelled",
                    "duration_ms": round((time.perf_counter() - t0) * 1000),
                    "result": result,
                }
            )
            raise
        except Exception as exc:
            result = {"status": "error", "error": str(exc)}
            await self._ws_send_json(
                {
                    "type": "tool_event",
                    "call_id": call_id,
                    "tool": name,
                    "args": args,
                    "status": "error",
                    "duration_ms": round((time.perf_counter() - t0) * 1000),
                    "result": result,
                }
            )
            await self._send_tool_response(session, call_id, name, result)
            return result
        finally:
            self.active_tool_tasks.pop(call_id, None)

    def _spawn_tool_calls(self, session: Any, function_calls: list[Any]) -> None:
        for call in function_calls:
            call_id = str(getattr(call, "id", "") or f"call-{time.time_ns()}")
            task = asyncio.create_task(self.execute_tool_call(session, call))
            self.active_tool_tasks[call_id] = task

    async def emergency_stop(self) -> None:
        self._stopped = True
        for call_id, fut in list(self.pending_approvals.items()):
            if not fut.done():
                fut.set_result(False)
            self.pending_approvals.pop(call_id, None)

        for call_id, task in list(self.active_tool_tasks.items()):
            if not task.done():
                task.cancel()
            self.active_tool_tasks.pop(call_id, None)

        await self.agy_runner.cancel()

    async def _receive_from_gemini(self, session: Any) -> None:
        while not self._stopped:
            async for response in session.receive():
                if self._stopped:
                    return

                server_content = getattr(response, "server_content", None)
                if server_content is not None:
                    if getattr(server_content, "interrupted", False):
                        await self._ws_send_json({"type": "interrupted"})

                    input_tr = getattr(server_content, "input_transcription", None)
                    if input_tr and getattr(input_tr, "text", None):
                        await self._ws_send_json(
                            {"type": "transcript", "role": "user", "text": input_tr.text}
                        )

                    output_tr = getattr(server_content, "output_transcription", None)
                    if output_tr and getattr(output_tr, "text", None):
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

                    if getattr(server_content, "turn_complete", False):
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

    async def _receive_from_browser(self, session: Any) -> None:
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
                    async with self._client_send_lock:
                        await session.send_realtime_input(
                            audio=types.Blob(data=payload, mime_type="audio/pcm;rate=16000")
                        )
                elif prefix == PREFIX_VIDEO:
                    async with self._client_send_lock:
                        await session.send_realtime_input(
                            video=types.Blob(data=payload, mime_type="image/jpeg")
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
                    async with self._client_send_lock:
                        await session.send_client_content(
                            turns={"role": "user", "parts": [{"text": text}]},
                            turn_complete=True,
                        )
            elif action == "approval_decision":
                self.resolve_approval(str(data.get("call_id", "")), bool(data.get("approved", False)))
            elif action == "set_safety_mode":
                raw_m = str(data.get("mode", "")).lower()
                mode: SafetyMode = raw_m if raw_m in {"confirm", "smart", "auto"} else "smart"  # type: ignore[assignment]
                self.safety_mode = mode
                await self._ws_send_json({"type": "safety_mode_updated", "mode": mode})
            elif action == "emergency_stop":
                await self.emergency_stop()
                return

    async def run(self) -> None:
        client = genai.Client(
            api_key=self.settings.gemini_api_key,
            http_options={"api_version": "v1beta"},
        )
        config = build_live_config(self.settings)

        try:
            async with client.aio.live.connect(model=self.settings.gemini_live_model, config=config) as session:
                self._session = session
                await self._ws_send_json(
                    {
                        "type": "ready",
                        "model": self.settings.gemini_live_model,
                        "voice": self.settings.gemini_voice,
                        "safety_mode": self.safety_mode,
                    }
                )

                recv_gemini = asyncio.create_task(self._receive_from_gemini(session))
                recv_browser = asyncio.create_task(self._receive_from_browser(session))

                done, pending = await asyncio.wait(
                    {recv_gemini, recv_browser},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                self._stopped = True
                for task in pending:
                    task.cancel()
                for task in done:
                    exc = task.exception()
                    if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                        await self._ws_send_json({"type": "error", "message": str(exc)})
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            await self._ws_send_json({"type": "error", "message": f"Connessione Gemini Live fallita: {exc}"})
        finally:
            await self.emergency_stop()
            self._session = None
