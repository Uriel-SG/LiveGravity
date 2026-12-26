"""Asks for approvals outside the web page: drives the always-on-top banner (`backend/banner_window.py`)."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import Any

from backend.config import PROJECT_ROOT, module_command
from backend.tools import browser_dom, som

MAX_TEXT = 260

_IT = {
    "title": "LiveGravity chiede conferma", "yes": "Sì, procedi", "no": "No", "where": "Finestra: {}",
    "click": "Fare clic su «{}»", "point": "Fare clic nel punto indicato", "unknown": "un elemento non identificato",
    "keys": "Premere {}", "type": "Scrivere «{}»", "fill": "Scrivere «{}» in «{}»", "enter": " e premere Invio",
    "shell": "Eseguire il comando: {}", "agent": "Lavorare in autonomia: {}", "step": "Il lavoro in corso vuole eseguire: {}", "open": "Aprire «{}»",
    "close": "Chiudere la finestra «{}»", "focus": "Passare alla finestra «{}»", "save": "Salvare il documento",
    "delete": "Eliminare «{}» dal documento", "word": "Modificare il documento", "skill": "Memorizzare la procedura «{}»",
    "move": "Spostare il mouse", "unlearn": "Dimenticare la procedura «{}»", "voice": "Registrare e inviare un messaggio vocale: «{}»", "drag": "Trascinare un elemento", "scroll": "Scorrere la finestra",
    "send": "Inviare «{}»", "excel": "Excel, {}: {}", "slides": "PowerPoint, {}: diapositiva {}", "replace": "Sostituire il file «{}»",
    "meet": "Avviare subito una videochiamata", "draft": "Aprire una bozza: {}", "arrange": "Disporre la finestra «{}»",
    "system": "Impostazioni di Windows: {}", "remember": "Ricordare: {}", "forget": "Dimenticare: {}",
    "office": "Usare il comando di Office «{}»", "steps": "Eseguire {} passaggi: {}", "plan": "Farlo da solo, {}: {}", "cut": "… (testo completo nella pagina)",
}  # fmt: skip
_EN = {
    "title": "LiveGravity needs your approval", "yes": "Yes, go ahead", "no": "No", "where": "Window: {}",
    "click": "Click “{}”", "point": "Click the marked point", "unknown": "an unidentified element",
    "keys": "Press {}", "type": "Type “{}”", "fill": "Type “{}” in “{}”", "enter": " and press Enter",
    "shell": "Run the command: {}", "agent": "Work on its own: {}", "step": "The job in progress wants to run: {}", "open": "Open “{}”",
    "close": "Close the window “{}”", "focus": "Switch to the window “{}”", "save": "Save the document",
    "delete": "Delete “{}” from the document", "word": "Edit the document", "skill": "Remember the procedure “{}”",
    "move": "Move the mouse", "unlearn": "Forget the procedure “{}”", "voice": "Record and send a voice message: “{}”", "drag": "Drag an element", "scroll": "Scroll the window",
    "send": "Send “{}”", "excel": "Excel, {}: {}", "slides": "PowerPoint, {}: slide {}", "replace": "Replace the file “{}”",
    "meet": "Start a video call now", "draft": "Open a draft: {}", "arrange": "Arrange the window “{}”",
    "system": "Windows settings: {}", "remember": "Remember: {}", "forget": "Forget: {}",
    "office": "Use the Office command “{}”", "steps": "Perform {} steps: {}", "plan": "Do it by itself, {}: {}", "cut": "… (full text in the page)",
}  # fmt: skip
_SIMPLE = {
    "shell_run": ("shell", "command"), "work_start": ("agent", "task"), "skill_save": ("skill", "name"),
    "desktop_open_app_or_url": ("open", "target"), "browser_navigate": ("open", "url"), "dom_navigate": ("open", "url"),
    "window_arrange": ("arrange", "title"), "system_control": ("system", "action"),
    "desktop_close_window": ("close", "title_query"), "desktop_focus_window": ("focus", "title_query"),
    "word_format": ("word", ""), "desktop_move": ("move", ""), "desktop_drag": ("drag", ""), "voice_message": ("voice", "text"), "skill_delete": ("unlearn", "name"), "desktop_scroll": ("scroll", ""),
}  # fmt: skip


def _mark(mark_id: Any, words: dict[str, str]) -> str:
    try:
        return (som.get_som_mark(int(mark_id)) or {}).get("name") or words["unknown"]
    except (TypeError, ValueError):
        return words["unknown"]


def _dom(target: Any, words: dict[str, str]) -> str:
    text = str(target or "").strip()
    return browser_dom.caption_for(text) or (words["unknown"] if text.replace("_", "").isdigit() else text)


def _keys(keys: Any) -> str:
    return "+".join(str(k).capitalize() for k in keys or [])


def _step(step: Any, words: dict[str, str]) -> str:
    if not isinstance(step, dict):
        return "?"
    action, target = str(step.get("action", "")).lower(), step.get("target", "")
    if action == "hotkey":
        return words["keys"].format(_keys(step.get("keys")))
    if action == "click_mark":
        return words["click"].format(_mark(step.get("mark_id"), words))
    if action == "dom_click":
        return words["click"].format(_dom(target, words))
    if "click" in action:
        return words["click"].format(target or words["unknown"])
    value = step.get("text") or step.get("value")
    if value and action in {"fill_mark", "dom_fill"}:
        return words["fill"].format(value, _mark(step.get("mark_id"), words) if action == "fill_mark" else _dom(target, words))
    return words["type"].format(value) if value else action


def describe(name: str, args: dict[str, Any], resolved: dict[str, Any] | None, language: str, limit: int = MAX_TEXT) -> str:
    """What is about to happen, in the user's words instead of a tool name and its JSON."""
    w = _IT if language == "it" else _EN
    enter = w["enter"] if args.get("press_enter") else ""
    label = (resolved or {}).get("element_name") or (resolved or {}).get("label")
    if name == "desktop_click":
        text = w["click"].format(label) if label and not str(label).startswith("(") else w["point"]
    elif name in {"desktop_click_element", "desktop_locate_and_click", "anchor_click"}:
        text = w["click"].format(label or args.get("name") or args.get("target") or w["unknown"])
    elif name == "desktop_click_mark":
        text = w["click"].format(label or _mark(args.get("mark_id"), w))
    elif name == "dom_click":
        text = w["click"].format(_dom(args.get("target"), w))
    elif name == "dom_fill":
        text = w["fill"].format(args.get("value", ""), _dom(args.get("target"), w)) + enter
    elif name == "desktop_fill_mark":
        text = w["fill"].format(args.get("text", ""), label or _mark(args.get("mark_id"), w)) + enter
    elif name == "desktop_type_text":
        text = w["type"].format(args.get("text", "")) + enter
    elif name == "desktop_press_hotkey":
        text = w["keys"].format(_keys(args.get("keys")))
    elif name == "desktop_run_sequence":
        pauses = {"wait", "wait_ms"}
        steps = [_step(s, w) for s in args.get("steps") or [] if not (isinstance(s, dict) and s.get("action") in pauses)]
        text = w["steps"].format(len(steps), "; ".join(steps))
    elif name == "word_edit":
        action = args.get("action")
        text = w["save"] if action == "save" else w["delete"].format(args.get("target", "")) if action == "delete" else w["word"]
    elif name == "office_command":
        text = w["save"] if args.get("command") == "save" else w["office"].format(args.get("command", ""))
    elif name == "excel_edit":
        text = w["save"] if args.get("action") == "save" else w["excel"].format(args.get("action", ""), args.get("range") or args.get("sheet") or "")
    elif name == "slides_edit":
        text = w["save"] if args.get("action") == "save" else w["slides"].format(args.get("action", ""), args.get("slide") or "")
    elif name == "file_dialog":
        path = "/".join(str(args.get(k)) for k in ("folder", "name") if args.get(k))
        text = w["replace" if args.get("overwrite") else "open"].format(path)
    elif name == "open_draft":
        text = w["meet"] if args.get("kind") == "meet_now" else w["draft"].format(args.get("subject") or args.get("to") or args.get("kind", ""))
    elif name == "memory_update":
        text = w["forget" if args.get("action") == "forget" else "remember"].format(args.get("note", ""))
    elif name == "schedule":
        from backend.plans import store

        text = w["plan"].format(store.spoken_request(args, language), args.get("text") or args.get("what") or args.get("which") or args.get("action", ""))
    elif name == "voice_message" and not args.get("text"):
        text = w["voice"].split(":")[0]
    elif name in _SIMPLE:
        key, arg = _SIMPLE[name]
        text = w[key].format(args.get(arg, ""))
    else:
        text = f"{name} {json.dumps(args, ensure_ascii=False)}"
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + (w["cut"] if limit == MAX_TEXT else "…")


class ApprovalBanner:
    """One banner process shared by all sessions. Whatever goes wrong here, the web page still asks."""

    def __init__(self, options: tuple[str, ...] = ()) -> None:
        self._options = options
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._answers: dict[str, Callable[[bool], None]] = {}
        self._hidden = threading.Event()
        self._hidden.set()

    def start(self) -> bool:
        if sys.platform != "win32":
            return False
        with self._lock:
            if self._process and self._process.poll() is None:
                return True
            try:
                self._process = subprocess.Popen(
                    [*module_command("backend.banner_window"), *self._options],
                    cwd=str(PROJECT_ROOT),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    encoding="utf-8",
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except OSError:
                self._process = None
                return False
            threading.Thread(target=self._listen, args=(self._process,), daemon=True, name="approval-banner").start()
            return True

    def stop(self) -> None:
        with self._lock:
            process, self._process = self._process, None
        if process and process.stdin:
            try:
                process.stdin.close()  # the window ends by itself when its input closes
            except OSError:
                pass

    def _listen(self, process: subprocess.Popen[str]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("hidden"):
                self._hidden.set()
            callback = self._answers.pop(str(message.get("answer", "")), None)
            if callback:
                self._hidden.set()
                try:
                    callback(message.get("approved") is True)
                except RuntimeError:
                    continue  # the session closed in the meantime

    def _send(self, message: dict[str, Any]) -> bool:
        with self._lock:
            if not self._process or self._process.poll() is not None or not self._process.stdin:
                return False
            try:
                self._process.stdin.write(json.dumps(message) + "\n")
                self._process.stdin.flush()
                return True
            except (OSError, ValueError):
                return False

    def ask(
        self,
        ask_id: str,
        action: str,
        on_answer: Callable[[bool], None],
        *,
        language: str = "en",
        window: str = "",
        image: str = "",
        avoid: tuple[int, int] | None = None,
        danger: bool = False,
        seconds: float = 60,
        sound: bool = True,
    ) -> bool:
        words = _IT if language == "it" else _EN
        if not self.start():
            return False
        self._answers[ask_id] = on_answer
        request = {
            "id": ask_id,
            "title": words["title"],
            "action": action,
            "where": words["where"].format(window[:90]) if window else "",
            "yes": words["yes"],
            "no": words["no"],
            "image": image,
            "avoid": avoid,
            "danger": danger,
            "seconds": seconds,
            "sound": sound,
        }
        return self._send({"ask": request})

    def dismiss(self, ask_id: str) -> None:
        """Removes a request already settled elsewhere (page, timeout, stop)."""
        if self._answers.pop(ask_id, None) is not None:
            self._hidden.clear()
            if not self._send({"dismiss": ask_id}):
                self._hidden.set()

    def wait_hidden(self) -> None:
        """The banner must be off the screen before a click that could fall on it."""
        self._hidden.wait(0.5)
