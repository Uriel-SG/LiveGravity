"""Keeps the assistant honest: nothing counts as done until something other than its own word proves it.

The Live model tends to say "done" right after acting. The tracker remembers what the user asked, what was
done and whether a proof exists. When a turn ends without one, the bridge runs an independent check and, if
the result is wrong, sends the model back to fix it before the user has to point it out.
"""

from __future__ import annotations

import json
import re
from typing import Any

from backend.tools.uia import norm_text

MAX_CORRECTIONS = 2
MAX_ACTIONS = 45  # one spoken request never needs more: beyond this the assistant is lost
MAX_LOOKS = 60
MAX_REPEATS = 4
MAX_FAILURES = 3  # the same tool failing in a row, whatever it was asked
MAX_SAME_LOOK = 8  # the same question to the screen, over and over, gives the same answer
MAX_REFUSED = 8

# Tools that prepare the ground but are never the result the user asked for.
_NEUTRAL_TOOLS = {"desktop_scroll", "desktop_move", "desktop_focus_window", "dom_switch_tab"}
_MUST_VERIFY = (
    "NOT VERIFIED YET. Do not tell the user it is done: finish the remaining steps, then call desktop_verify_screen "
    "with the result the user asked for, including what must have stayed unchanged."
)


def is_proven(result: dict[str, Any], args: dict[str, Any]) -> bool:
    """True when the tool itself read the outcome back from the application."""
    if any(result.get(key) is True for key in ("verified", "verified_closed", "verified_active", "window_ready")):
        return True
    if result.get("loaded") is True:
        return True
    # A field that contains the text is proof of typing, not of what Enter triggered afterwards.
    return not args.get("press_enter") and (result.get("text_verified") is True or result.get("matched") is True)


class TaskTracker:
    def __init__(self) -> None:
        self._utterances: list[str] = []
        self._listening = False
        self.reply = ""
        self.actions: list[str] = []
        self.before: Any = None
        self.pending = False
        self.corrections = 0
        self.failed_checks = 0
        self.declined = False  # the user said no: final until they speak again
        self.refused = 0  # calls turned down in this request
        self._calls: dict[str, int] = {}
        self._acts = self._looks = 0
        self._failures: dict[str, int] = {}
        self.contact: dict[str, Any] = {}  # conversation opened last, and the entries with a similar name
        self._asked_contact = ""
        self._same_looks: dict[str, int] = {}  # since the last action that worked: after it the screen is another one
        self._commands: set[str] = set()  # shell commands already carried out in this session
        self._switched: dict[str, bool] = {}  # checkboxes clicked in this request and their state

    @property
    def request(self) -> str:
        """Last things the user said: a correction such as 'no, only the title' needs what came before it."""
        return " / ".join(u.strip() for u in self._utterances[-3:] if u.strip())

    @property
    def worked(self) -> bool:
        """At least one tool was called since the user last spoke."""
        return bool(self._calls)

    @property
    def latest(self) -> str:
        return self._utterances[-1].strip() if self._utterances else ""

    @property
    def request_to_judge(self) -> str:
        """For the inspector: an earlier request, already dealt with, must not be found "undone" by a later one."""
        *earlier, latest = [u.strip() for u in self._utterances[-3:] if u.strip()] or [""]
        if not earlier:
            return latest
        return f"{latest}\n(Said before, only to understand the request above, NOT to be judged: {' / '.join(earlier)})"

    def user_said(self, text: str) -> None:
        if not self._listening:  # first words of a new request
            self._listening = True
            self._utterances = [*self._utterances[-2:], ""]
            self.corrections = 0
            self.failed_checks = 0
            self.declined = False
            self.refused = 0
            self._calls.clear()
            self._same_looks.clear()
            self._failures.clear()
            self._switched.clear()
            self._acts = self._looks = 0
            self.reply = ""
            if not self.pending:
                self.actions.clear()
                self.before = None
        self._utterances[-1] += text

    def assistant_said(self, text: str) -> None:
        self._listening = False
        self.reply = (self.reply + text)[-600:]

    def turn_ended(self) -> None:
        self._listening = False

    @staticmethod
    def _key(name: str, args: dict[str, Any]) -> str:
        return f"{name} {json.dumps(args, sort_keys=True, ensure_ascii=False)}"

    def already_switched(self, name: str, args: dict[str, Any]) -> bool | None:
        """State of a checkbox this request already clicked: a second click would undo the first."""
        return self._switched.get(self._key(name, args))

    def refusal(self, name: str, args: dict[str, Any], acts: bool) -> str:
        """Circuit breaker: a confused assistant that keeps clicking in an ERP is worse than one that gives up."""
        self._acts += acts
        self._looks += not acts
        key = self._key(name, args)
        self._calls[key] = self._calls.get(key, 0) + 1
        if self._acts > MAX_ACTIONS or self._looks > MAX_LOOKS:
            self.pending = False
            self.refused += 1
            return (
                "STOP: too many actions for one request, you are going round in circles. Do nothing else. Tell the user what "
                "is certainly done, what is not, and ask how to proceed."
            )
        if not acts:
            self._same_looks[key] = self._same_looks.get(key, 0) + 1
        if not acts and name != "desktop_verify_screen" and self._same_looks[key] > MAX_SAME_LOOK:
            self.refused += 1
            return (
                "You have already looked at this several times in this request: looking again will not help. Try a really different way, "
                "once, or tell the user in one sentence what is done and what is missing."
            )
        if self._failures.get(name, 0) >= MAX_FAILURES and "click" not in name:
            self.refused += 1
            return (
                f"'{name}' has just failed {MAX_FAILURES} times in a row: it does not work now, whatever you ask it. Do not call it again "
                "in this request. Use another tool once, or tell the user in one sentence what could not be done."
            )
        if name == "shell_run" and self.failed_checks and str(args.get("command", "")).strip() in self._commands:
            self.refused += 1
            return "This command has already been run: a correction never runs it again. If the user wants it repeated, ask."
        if acts and name != "desktop_scroll" and self._calls[key] > MAX_REPEATS:  # a long page takes many equal scrolls
            self.refused += 1
            return "You already made this exact call several times in this request without progress. Change approach or ask the user."
        return ""

    def outcome(self, name: str, failed: bool) -> None:
        self._failures[name] = self._failures.get(name, 0) + 1 if failed else 0

    def opened(self, result: dict[str, Any]) -> None:
        """A row was clicked: if it is a conversation, the next message goes there."""
        if result.get("entry"):
            self.contact = {"name": str(result["entry"]), "similar": [str(s) for s in result.get("similar_entries") or []]}

    def doubtful_recipient(self) -> str:
        """The user said 'Mario' and there are Mario Rossi and Mario Rossini: a message to the wrong one cannot be taken
        back. Asked once: after the answer the choice is theirs."""
        name, similar = self.contact.get("name", ""), self.contact.get("similar") or []
        if not similar or self._asked_contact == name:
            return ""
        said = set(re.findall(r"\w+", norm_text(self.request)))
        others = set(re.findall(r"\w+", norm_text(" ".join(similar))))
        telling = set(re.findall(r"\w+", norm_text(name))) - others
        if telling & said:
            return ""
        self._asked_contact = name
        self.refused += 1
        return (
            f"NOT SENT. The user did not say which one: this conversation is '{name}', but there are also {', '.join(similar)}. "
            "Do not send anything now. Ask the user which of them they mean, naming them, and wait for the answer."
        )

    @property
    def first_action(self) -> bool:
        return self._acts == 0

    def ran(self, args: dict[str, Any], result: dict[str, Any]) -> None:
        """A shell command: its result is its own proof, but the inspector must know that it happened."""
        command = str(args.get("command", "")).strip()
        if result.get("status") in {"ok", "running"}:
            self._commands.add(command)
        opened = ", ".join(w["title"] for w in result.get("windows") or [])
        line = f"{len(self.actions) + 1}. shell_run({command[:220]}) -> {result.get('status')}"
        self.actions.append(line + (f", opened the window '{opened}'" if opened else ""))
        del self.actions[:-15]

    def acted(self, name: str, args: dict[str, Any], result: dict[str, Any], failed: bool, before: Any) -> None:
        """Records an action and, when it has no proof, tells the model so inside the tool result."""
        self._listening = False
        if not failed:
            self._same_looks.clear()
        if name in _NEUTRAL_TOOLS:
            return
        if self.before is None:
            self.before = before
        if isinstance(result.get("checked_now"), bool):
            self._switched[self._key(name, args)] = result["checked_now"]
        proven = not failed and is_proven(result, args)
        outcome = "failed" if failed else "confirmed by the app" if proven else "no proof"
        line = f"{len(self.actions) + 1}. {name}({json.dumps(args, ensure_ascii=False)[:220]})"
        if result.get("label"):
            line += f" on '{str(result['label'])[:80]}'"
        if result.get("row"):
            line += f", row: {str(result['row'])[:120]}"
        line += f" -> {outcome}"
        if result.get("window_closed"):
            line += "; the window it acted on closed right after"
        if result.get("screen_now_shows"):
            line += f"; new text on screen: {' / '.join(result['screen_now_shows'])[:420]}"
        self.actions.append(line)
        del self.actions[:-15]
        self.reply = ""  # what it said before acting is not a claim about the result
        if not failed and not proven:
            self.pending = True
            result["next_step"] = _MUST_VERIFY

    def check_failed(self) -> None:
        self.failed_checks += 1

    def verified(self) -> None:
        self.pending = False
        self.corrections = 0


_ANNOUNCES_RE = re.compile(
    r"(?:^|[.!:;,]\s*|\b(?:ora|adesso|subito|ok|bene)\s+)(?:"
    r"(?:mi sposto|scorro|scrollo|scendo|salgo|risalgo|torno|vado|apro|chiudo|clicco|premo|cerco|scrivo|inserisco|compilo|"
    r"seleziono|eseguo|avvio|lancio|creo|salvo|elimino|sposto|copio|incollo|modifico|aggiungo|registro|confermo|annullo|"
    r"invio|mando|rispondo|inoltro|organizzo|preparo|programmo|memorizzo|annoto|segno|prendo nota|alzo|abbasso|affianco|massimizzo|"
    r"imposto|ingrandisco|zoomo|controllo|verifico|leggo|provo|riprovo|procedo|continuo|proseguo)\b"
    r"|(?:i'll|i will|i'm going to|let me|scrolling|opening|closing|clicking|searching|typing|going|trying|verifying|checking|creating|saving|running|starting|looking|sending|replying|adding|setting|remembering|noting)\b)",
    re.IGNORECASE,
)


_REMEMBER_RE = re.compile(
    r"(?<!ti )(?<!mi )\b(?:ricordati|ricorda (?:che|questo|di)|ricordatelo|tieni a mente|memorizza|annotati|annota (?:che|questo)|"
    r"segnati|remember (?:that|this|to)|keep in mind|make a note)\b",
    re.IGNORECASE,
)


def asks_to_remember(request: str) -> bool:
    """Saying 'noted' is not remembering: without a tool nothing is left at the next session."""
    return bool(_REMEMBER_RE.search(request)) and "do you remember" not in request.lower()


def announces_action(text: str) -> bool:
    """"I'm scrolling down." is a promise: when nothing followed it, the user is left waiting for something never done."""
    return "?" not in text and bool(_ANNOUNCES_RE.search(text.strip().replace("\u2019", "'")))


def promise_message(language: str, said: str) -> str:
    said = said.strip()[-200:]
    if language == "it":
        return (
            f"[CONTROLLO AUTOMATICO, non parla l'utente] Hai detto «{said}» ma non hai usato nessuno strumento, quindi non è "
            "successo nulla. Fallo adesso, senza annunciarlo di nuovo, poi di' l'esito in poche parole."
        )
    return (
        f"[AUTOMATIC CHECK, this is not the user] You said \"{said}\" but used no tool, so nothing happened. Do it now "
        "without announcing it again, then give the outcome in a few words."
    )


def restart_message(language: str, request: str, new_model: bool = False) -> str:
    """First words of a conversation that replaces a lost one: the user may not be looking at the page."""
    if language == "it":
        why = "la quota del modello Gemini in uso è finita e ora risponde un altro modello" if new_model else "la connessione si era interrotta"
        text = (
            "[MESSAGGIO DI SISTEMA, non parla l'utente] La conversazione precedente non è più disponibile. "
            f"Motivo da dire all'utente: {why}. Non usare strumenti adesso. "
        )
        if not request:
            return text + "Dillo in una frase breve."
        return text + (
            f"Ultima richiesta dell'utente: «{request}». Di' il motivo in una frase breve e chiedi se deve completare quella "
            "richiesta. Se risponde di sì, prima guarda lo stato reale: una parte può essere già fatta e non va ripetuta."
        )
    why = "the quota of the Gemini model in use ran out and another model is answering now" if new_model else "the connection had dropped"
    text = (
        "[SYSTEM MESSAGE, this is not the user] The previous conversation is gone. "
        f"Reason to tell the user: {why}. Use no tools now. "
    )
    if not request:
        return text + "Say it in one short sentence."
    return text + (
        f'The user\'s last request: "{request}". Give the reason in one short sentence and ask whether to complete that request. '
        "If the answer is yes, look at the real state first: part of it may already be done and must not be repeated."
    )


def halt_message(language: str) -> str:
    """Sent as a new turn, which interrupts a model that keeps repeating refused calls."""
    if language == "it":
        return (
            "[CONTROLLO AUTOMATICO, non parla l'utente] Stai ripetendo comandi già rifiutati. Non usare altri strumenti: di' "
            "in una o due frasi che cosa risulta fatto e che cosa no, poi aspetta l'utente."
        )
    return (
        "[AUTOMATIC CHECK, this is not the user] You keep repeating refused calls. Use no more tools: say in one or two "
        "sentences what is done and what is not, then wait for the user."
    )


def correction_message(language: str, request: str, check: dict[str, Any], last_chance: bool) -> str:
    state = check.get("actual_state") or "?"
    issue = check.get("issue") or "?"
    hint = check.get("suggested_next_step") or ""
    if language == "it":
        text = (
            f"[CONTROLLO AUTOMATICO, non parla l'utente] La richiesta «{request}» NON risulta eseguita correttamente.\n"
            f"Stato reale: {state}\nProblema: {issue}\n"
        )
        if last_chance:
            return text + "Hai già provato a correggere. Fermati e di' all'utente in una frase che cosa non è riuscito e perché."
        return text + (
            "Se è stato il programma a rifiutare l'operazione, non c'è nulla da correggere: riferisci il rifiuto e fermati, senza "
            "modificare altri dati per aggirarlo. Altrimenti:\n"
            f"Suggerimento: {hint}\nCorreggi adesso con gli strumenti, senza chiedere conferma e partendo dallo stato reale. "
            "Prima rileggi lo schermo: il controllo può sbagliare, e se la richiesta risulta già eseguita non rifare nulla. "
            "Non eliminare né confermare altro rispetto a ciò che l'utente ha nominato. "
            "Poi verifica e di' in una frase che cosa non andava e com'è ora."
        )
    text = (
        f"[AUTOMATIC CHECK, this is not the user] The request \"{request}\" is NOT correctly done.\n"
        f"Actual state: {state}\nProblem: {issue}\n"
    )
    if last_chance:
        return text + "You already tried to fix it. Stop and tell the user in one sentence what did not work and why."
    return text + (
        "If the program itself refused the operation there is nothing to fix: report the refusal and stop, without changing "
        "other data to get around it. Otherwise:\n"
        f"Hint: {hint}\nFix it now with the tools, without asking, starting from the actual state. "
        "First read the screen again: the check can be wrong, and if the request is already done do not repeat anything. "
        "Never delete or confirm anything other than what the user named. "
        "Then verify and say in one sentence what was wrong and how it is now."
    )
