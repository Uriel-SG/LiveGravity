"""What the model is told on a Mac. The instructions stay those of the Windows version: here are only the points that differ, and
a test fails if one of them is no longer found there."""

from __future__ import annotations

from typing import Any

from google.genai import types

# They drive Microsoft Office through a Windows technology that does not exist here.
NOT_HERE = {
    "word_read", "word_format", "word_edit", "office_command", "excel_read", "excel_edit", "slides_read", "slides_edit",
}  # fmt: skip

_PROMPT: dict[str, tuple[tuple[str, str], ...]] = {
    "en": (
        ("sees the user's Windows screen", "sees the user's Mac screen"),
        (
            "5. Word: `word_read`, `word_format`, `word_edit`. They act on the document itself: never click, select or use shortcuts to write or format in Word. "
            "Excel: `excel_read`, `excel_edit`. PowerPoint: `slides_read`, `slides_edit`. Read first, then change. `office_command` only for what these cannot do.",
            "5. Commands of any program (save, export, new, find, insert, format): `app_menu`. It reads the menu bar and presses the command by name, so it is "
            "exact and works in every language. In Word, Excel, Pages and Numbers select the text or the cell first, then use it.",
        ),
        ("6. Other Windows app:", "6. Buttons and fields in a window:"),
        ("Volume, brightness, screenshot, Windows settings:", "Volume, brightness, screenshot, Mac settings:"),
        ('"Is my PC all right?"', '"Is my Mac all right?"'),
        ("never mute the PC for it", "never mute the Mac for it"),
        (
            "- Shortcuts change with the language of each program (in Italian Word Ctrl+B saves). Use the `shortcut` shown by `desktop_list_elements`, the caption, or "
            "`office_command`; do not assume the English ones.",
            "- This is a Mac: shortcuts use cmd, not ctrl (cmd+c, cmd+v, cmd+s, cmd+w closes the window, cmd+q quits the program). `app_menu` shows the real one next to "
            "each command. The Dock is at the bottom, the menus are at the top of the screen, closing a window does not quit its program.",
        ),
        ("first read the real state (`word_read`, `desktop_list_elements`, a fresh look)", "first read the real state (`desktop_list_elements`, a fresh look)"),
        ("- To lock the PC when the user asks: `desktop_press_hotkey` with win and l.", "- To lock the Mac when the user asks: `desktop_press_hotkey` with ctrl, cmd and q."),
    ),
    "it": (
        ("vede lo schermo Windows dell'utente", "vede lo schermo del Mac dell'utente"),
        (
            "5. Word: `word_read`, `word_format`, `word_edit`. Agiscono sul documento stesso: in Word non cliccare, non selezionare e non usare scorciatoie per scrivere o "
            "formattare. Excel: `excel_read`, `excel_edit`. PowerPoint: `slides_read`, `slides_edit`. Prima leggi, poi modifica. `office_command` solo per ciò che questi non fanno.",
            "5. Comandi di qualsiasi programma (salvare, esportare, nuovo, trovare, inserire, formattare): `app_menu`. Legge la barra dei menu e preme il comando per nome: "
            "è esatto e funziona in ogni lingua. In Word, Excel, Pages e Numbers prima seleziona il testo o la cella, poi usalo.",
        ),
        ("6. Altra app Windows:", "6. Pulsanti e campi in una finestra:"),
        ("Volume, luminosità, screenshot, impostazioni di Windows:", "Volume, luminosità, screenshot, impostazioni del Mac:"),
        ("«Il PC è a posto?»", "«Il Mac è a posto?»"),
        ("non togliere mai l'audio al PC per questo", "non togliere mai l'audio al Mac per questo"),
        (
            "- Le scorciatoie cambiano con la lingua di ogni programma (nel Word italiano Ctrl+B salva). Usa la `shortcut` indicata da `desktop_list_elements`, la scritta, "
            "oppure `office_command`; non dare per scontate quelle inglesi.",
            "- Questo è un Mac: le scorciatoie usano cmd, non ctrl (cmd+c, cmd+v, cmd+s, cmd+w chiude la finestra, cmd+q chiude il programma). `app_menu` mostra quella vera "
            "accanto a ogni comando. Il Dock è in basso, i menu sono in alto sullo schermo, chiudere una finestra non chiude il suo programma.",
        ),
        ("prima leggi lo stato reale (`word_read`, `desktop_list_elements`, un nuovo sguardo)", "prima leggi lo stato reale (`desktop_list_elements`, un nuovo sguardo)"),
        ("- Per bloccare il PC quando l'utente lo chiede: `desktop_press_hotkey` con win e l.", "- Per bloccare il Mac quando l'utente lo chiede: `desktop_press_hotkey` con ctrl, cmd e q."),
    ),
}

APP_MENU = types.FunctionDeclaration(
    name="app_menu",
    description="Commands of the menu bar of the program in front (File, Edit, View...). action='list' shows them with their shortcuts, filtered by "
    "filter_text; action='choose' presses the one given in command, such as 'File > Save' or 'Export as PDF'. First choice for save, open, "
    "export, print, find, format, new window.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "action": types.Schema(type=types.Type.STRING, enum=["list", "choose"]),
            "command": types.Schema(type=types.Type.STRING, description="Name or whole path of the command, in the language of the program"),
            "filter_text": types.Schema(type=types.Type.STRING, description="With list: only the commands containing this"),
        },
        required=["action"],
    ),
)


def prompt(text: str, language: str) -> str:
    for windows, mac in _PROMPT.get(language, _PROMPT["en"]):
        text = text.replace(windows, mac)
    return text


def missing(text: str, language: str) -> list[str]:
    """Points of the Windows instructions that this file no longer finds."""
    return [windows for windows, _mac in _PROMPT[language] if windows not in text]


def declarations(tools: list[types.FunctionDeclaration]) -> list[types.FunctionDeclaration]:
    from backend.tools.mac.system import SETTINGS_PAGES

    kept = [t for t in tools if t.name not in NOT_HERE]
    for tool in kept:
        fields: dict[str, Any] = (tool.parameters.properties if tool.parameters else None) or {}
        tool.description = (tool.description or "").replace("Windows apps", "Mac apps").replace("PowerShell", "zsh").replace("Windows", "macOS")
        if tool.name == "shell_run":
            fields["shell"].enum = ["zsh", "bash"]
            fields["shell"].description = "Shell type (default zsh)"
        elif tool.name == "desktop_press_hotkey":
            tool.description = "Presses a key or a combination of a Mac keyboard (e.g. ['cmd','s'], ['cmd','tab'], ['enter'])."
        elif tool.name == "system_control" and "page" in fields:
            fields["page"].enum = [*SETTINGS_PAGES]
    return [*kept, APP_MENU]
