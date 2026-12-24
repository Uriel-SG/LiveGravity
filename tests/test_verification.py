"""The assistant must notice its own mistakes: nothing is 'done' without proof."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from backend import live_bridge
from backend.config import AppSettings
from backend.live_bridge import LiveBridgeSession
from backend.tools import desktop, grounding, office, win32
from backend.verification import MAX_CORRECTIONS, TaskTracker, announces_action, restart_message


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_text(self, data: str) -> None:
        self.sent.append(json.loads(data))

    async def send_bytes(self, _data: bytes) -> None:
        pass


class FakeSession:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.responses: list[dict[str, Any]] = []

    async def send_client_content(self, *, turns: Any, turn_complete: bool) -> None:
        self.messages.append(turns["parts"][0]["text"])

    async def send_tool_response(self, *, function_responses: Any) -> None:
        self.responses.append(function_responses[0].response)


@pytest.fixture()
def bridge(monkeypatch: pytest.MonkeyPatch) -> LiveBridgeSession:
    monkeypatch.setattr(win32, "is_session_locked", lambda: False)
    monkeypatch.setattr(desktop, "ensure_target_foreground", lambda: 0)
    monkeypatch.setattr(desktop, "grab_screen", lambda: None)
    monkeypatch.setattr(desktop, "capture_live_jpeg_bytes", lambda: None)
    session = LiveBridgeSession(FakeWS(), AppSettings(gemini_api_key="k" * 12, safety_mode="auto", language="it"))  # type: ignore[arg-type]
    session._session = FakeSession()
    return session


def verdict(achieved: bool, admits: bool = False) -> dict[str, Any]:
    return {
        "status": "ok", "achieved": achieved, "assistant_admits": admits, "actual_state": "tutto in grassetto",
        "issue": "" if achieved else "anche il testo è in grassetto", "suggested_next_step": "",
    }  # fmt: skip


async def act(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch, result: dict[str, Any]) -> dict[str, Any]:
    async def dispatch(*_a: Any, **_k: Any) -> dict[str, Any]:
        return dict(result)

    monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
    call = SimpleNamespace(id="c", name="desktop_press_hotkey", args={"keys": ["f5"]})
    return await bridge.execute_tool_call(bridge._session, call)


async def end_turn(bridge: LiveBridgeSession, said: str = "Ecco, ho fatto.") -> None:
    bridge.tracker.assistant_said(said)
    bridge.tracker.turn_ended()
    bridge._schedule_check()
    if bridge._check_task:
        await bridge._check_task


def test_false_done_is_caught_and_sent_back_for_correction(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[Any, ...]] = []

    def inspector(*args: Any) -> dict[str, Any]:
        seen.append(args)
        return verdict(False)

    monkeypatch.setattr(grounding, "verify_screen_state", inspector)

    async def scenario() -> None:
        bridge.tracker.user_said("Solo il titolo in grassetto")
        result = await act(bridge, monkeypatch, {"status": "ok"})
        assert "NOT VERIFIED YET" in result["next_step"]
        await end_turn(bridge)
        assert seen[0][3] == "Solo il titolo in grassetto" and "Ecco, ho fatto" in seen[0][5]
        messages = bridge._session.messages
        assert len(messages) == 1 and "CONTROLLO AUTOMATICO" in messages[0] and "anche il testo" in messages[0]
        # It keeps failing: a bounded number of corrections, then it must confess
        for _ in range(MAX_CORRECTIONS + 2):
            await end_turn(bridge)
        assert len(messages) == MAX_CORRECTIONS + 1 and "Fermati" in messages[-1]

    asyncio.run(scenario())


def test_no_nagging_when_correct_proven_or_admitted(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    answers = [verdict(True), verdict(False, admits=True)]
    monkeypatch.setattr(grounding, "verify_screen_state", lambda *a: answers.pop(0))

    async def scenario() -> None:
        bridge.tracker.user_said("Apri il menu")
        await act(bridge, monkeypatch, {"status": "ok"})
        await end_turn(bridge)
        await act(bridge, monkeypatch, {"status": "ok"})
        await end_turn(bridge, "Non ci sono riuscito, come procedo?")
        # The application itself confirmed the result: no extra call
        await act(bridge, monkeypatch, {"status": "ok", "verified": True})
        await end_turn(bridge)
        assert bridge._session.messages == [] and answers == []

    asyncio.run(scenario())


def test_user_speaking_stops_the_check(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grounding, "verify_screen_state", lambda *a: verdict(False))

    async def scenario() -> None:
        bridge.tracker.user_said("Apri il menu")
        await act(bridge, monkeypatch, {"status": "ok"})
        bridge.tracker.turn_ended()
        bridge._schedule_check()
        await asyncio.sleep(0.05)
        bridge._cancel_check()
        await asyncio.gather(bridge._check_task, return_exceptions=True)  # type: ignore[arg-type]
        assert bridge._session.messages == []

    asyncio.run(scenario())


def test_request_keeps_the_context_of_a_correction() -> None:
    tracker = TaskTracker()
    for text in ("Titolo in ", "grassetto"):
        tracker.user_said(text)
    tracker.turn_ended()
    tracker.user_said("No, solo il titolo")
    assert tracker.request == "Titolo in grassetto / No, solo il titolo"


@pytest.mark.parametrize(
    ("exe", "actual", "language", "blocked"),
    [
        ("winword.exe", "FileSave", 1040, True),  # Italian Word: Ctrl+B saves
        ("winword.exe", "Bold", 1033, False),
        ("excel.exe", "", 1031, True),  # German Excel
        ("excel.exe", "", 2057, False),  # British English
        ("notepad.exe", "", 1040, False),
    ],
)
def test_shortcuts_follow_the_language_of_the_program(
    monkeypatch: pytest.MonkeyPatch, exe: str, actual: str, language: int, blocked: bool
) -> None:
    app = SimpleNamespace(
        FindKey=lambda _code: SimpleNamespace(Command=actual),
        BuildKeyCode=lambda *_a: 0,
        LanguageSettings=SimpleNamespace(LanguageID=lambda _n: language),
    )

    class Front:
        def __enter__(self) -> tuple[str, Any]:
            return exe, app

        def __exit__(self, *_a: Any) -> None:
            pass

    monkeypatch.setattr(win32, "process_name", lambda _h: exe)
    monkeypatch.setattr(office, "_front_office_app", Front)
    assert bool(office.shortcut_conflict(["ctrl", "b"])) is blocked
    assert office.shortcut_conflict(["ctrl", "c"]) == ""


def test_lost_assistant_is_stopped() -> None:
    from backend.verification import MAX_ACTIONS, MAX_REPEATS, MAX_SAME_LOOK

    tracker = TaskTracker()
    tracker.user_said("Elimina Rossi Spa")
    answers = [tracker.refusal("desktop_click_element", {"name": "Clienti"}, acts=True) for _ in range(MAX_REPEATS + 1)]
    assert answers[:-1] == [""] * MAX_REPEATS and "exact call" in answers[-1]
    for i in range(MAX_ACTIONS):
        last = tracker.refusal("desktop_click_mark", {"mark_id": i}, acts=True)
    assert last.startswith("STOP")
    tracker.turn_ended()
    tracker.user_said("Riprova")
    assert tracker.refusal("desktop_click_mark", {"mark_id": 1}, acts=True) == ""
    # Looking again is harmless, going round in circles is not
    assert [tracker.refusal("dom_list_elements", {}, acts=False) for _ in range(MAX_SAME_LOOK)] == [""] * MAX_SAME_LOOK
    assert "already looked" in tracker.refusal("dom_list_elements", {}, acts=False)
    tracker.acted("dom_click", {"target": "1"}, {"status": "ok"}, False, None)
    assert tracker.refusal("dom_list_elements", {}, acts=False) == ""


def test_no_deletion_while_correcting_without_a_yes(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []
    done: list[str] = []

    async def approval(_cid: str, name: str, *_a: Any, **_k: Any) -> bool:
        asked.append(name)
        return False

    async def dispatch(_cid: str, name: str, *_a: Any, **_k: Any) -> dict[str, Any]:
        done.append(name)
        return {"status": "ok"}

    async def resolve(_name: str, args: dict[str, Any]) -> tuple[Any, None]:
        return {"x_px": 1, "y_px": 1, "label": args["name"]}, None

    monkeypatch.setattr(bridge, "_request_approval", approval)
    monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
    monkeypatch.setattr(bridge, "_pre_resolve_pointer_tool", resolve)
    monkeypatch.setattr(bridge, "_new_text_on_screen", lambda: [])
    monkeypatch.setattr(desktop, "capture_target_preview_b64", lambda *_a: "")

    async def click(name: str) -> dict[str, Any]:
        return await bridge.execute_tool_call(bridge._session, SimpleNamespace(id=name, name="desktop_click_element", args={"name": name}))

    async def scenario() -> None:
        bridge.tracker.user_said("Elimina Rossi Spa")
        await click("Elimina")  # auto mode: the first one runs
        assert asked == [] and done == ["desktop_click_element"]
        bridge.tracker.check_failed()
        await click("Trova")
        assert asked == []
        assert (await click("Elimina"))["status"] == "rejected_by_user"
        assert len(asked) == 1 and len(done) == 2

    asyncio.run(scenario())


def test_silent_model_is_woken_up(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("backend.live_bridge.STALL_SECONDS", 0.0)

    async def scenario() -> None:
        bridge.tracker.user_said("Sposta ART-1007")
        await bridge._send_tool_response(bridge._session, "c", "dom_click", {"status": "ok"})
        watch = asyncio.create_task(bridge._watch_stall())
        await asyncio.sleep(2.3)
        watch.cancel()
        messages = bridge._session.messages
        assert len(messages) == 1 and "Sposta ART-1007" in messages[0]

    asyncio.run(scenario())


def test_web_pages_are_driven_through_the_browser_bridge(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.tools import browser_dom

    async def status(_port: int) -> dict[str, Any]:
        return {"available": True, "active_tab_title": "Gestionale"}

    monkeypatch.setattr(browser_dom, "cdp_status", status)
    monkeypatch.setattr(win32, "target_hwnd", lambda: 7)
    monkeypatch.setattr(win32, "is_browser_hwnd", lambda _h: True)
    monkeypatch.setattr(win32, "window_title", lambda _h: "Gestionale - Google Chrome")
    call = SimpleNamespace(id="c", name="desktop_som_snapshot", args={})
    assert asyncio.run(bridge.execute_tool_call(bridge._session, call))["status"] == "use_dom_tools"


def test_checkbox_is_not_switched_back(bridge: LiveBridgeSession, monkeypatch: pytest.MonkeyPatch) -> None:
    clicks: list[int] = []

    async def dispatch(*_a: Any, **_k: Any) -> dict[str, Any]:
        clicks.append(1)
        return {"status": "ok", "checked_now": True}

    monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)

    async def scenario() -> None:
        bridge.tracker.user_said("Ordine urgente")
        for _ in range(3):
            result = await bridge.execute_tool_call(bridge._session, SimpleNamespace(id="c", name="dom_click", args={"target": "50"}))
            assert result["checked_now"] is True
        assert len(clicks) == 1

    asyncio.run(scenario())


def test_correction_never_reruns_a_command() -> None:
    tracker = TaskTracker()
    run = {"command": "python ciao.py"}
    tracker.user_said("Esegui ciao.py")
    assert tracker.refusal("shell_run", run, acts=False) == ""
    tracker.ran(run, {"status": "running", "windows": [{"title": "Ciao", "pid": 1}]})
    tracker.turn_ended()
    tracker.user_said("Clicca OK")
    assert tracker.request_to_judge.startswith("Clicca OK") and "NOT to be judged: Esegui ciao.py" in tracker.request_to_judge
    tracker.check_failed()
    assert "already been run" in tracker.refusal("shell_run", run, acts=False)
    tracker.turn_ended()
    tracker.user_said("Eseguilo di nuovo")
    assert tracker.refusal("shell_run", run, acts=False) == ""


@pytest.mark.parametrize(
    ("said", "promise"),
    [
        ("Scorro verso il basso.", True),
        ("Va bene. Torno leggermente indietro.", True),
        ("Ora apro la cartella.", True),
        ("I'll scroll down.", True),
        ("Verifying the desktop status.", True),
        ("Ho chiuso la cartella.", False),
        ("Vedo perfettamente il tuo desktop.", False),
        ("Apro il file di oggi o quello di ieri?", False),
        ("Sono le tre e dieci.", False),
    ],
)
def test_promise_is_recognised(said: str, promise: bool) -> None:
    assert announces_action(said) is promise


@pytest.mark.parametrize(
    ("request_", "wanted"),
    [
        ("Ricordati che il mio commercialista si chiama Marco.", True),
        ("remember that invoices go in Documents", True),
        ("Memorizza questo indirizzo", True),
        ("Ti ricordi che cosa ti ho chiesto ieri?", False),
        ("Do you remember that song?", False),
        ("Apri il blocco note", False),
    ],
)
def test_remembering_needs_more_than_words(request_: str, wanted: bool) -> None:
    from backend.verification import asks_to_remember

    assert asks_to_remember(request_) is wanted


def test_remembering_is_followed_up_only_when_nothing_was_saved(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> list[bool]:
        bridge = LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456"))  # type: ignore[arg-type]
        bridge.tracker.user_said("Ricordati che Marco è il commercialista")
        outcomes = []
        for calls in (0, 1):
            if calls:
                bridge.tracker.refusal("memory_update", {"note": "x"}, acts=False)
            bridge._promise_task = None
            bridge._turn_text = "Va bene, me ne ricordo."
            bridge._turn_finished()
            outcomes.append(bridge._promise_task is not None)
            if bridge._promise_task:
                bridge._promise_task.cancel()
        return outcomes

    assert asyncio.run(scenario()) == [True, False]


def test_promise_without_action_is_followed_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live_bridge, "PROMISE_SECONDS", 0.02)
    sent: list[str] = []

    async def scenario() -> None:
        bridge = LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456", language="it"))  # type: ignore[arg-type]

        async def forward(_method: str, **payload: Any) -> None:
            sent.append(payload["turns"]["parts"][0]["text"])

        monkeypatch.setattr(bridge, "_forward", forward)
        bridge._turn_text = "Scorro verso il basso."
        bridge._turn_finished()
        await asyncio.sleep(0.05)
        assert len(sent) == 1 and "non hai usato nessuno strumento" in sent[0]

        bridge._turn_text, bridge._turn_acted = "Scorro ancora.", True  # it did act in that turn
        bridge._turn_finished()
        bridge._turn_text = "Scorro."
        bridge._turn_finished()
        bridge._turn_acted = True  # the call arrived a moment later
        await asyncio.sleep(0.05)
        assert len(sent) == 1

    asyncio.run(scenario())


def test_restart_message_names_the_reason_and_the_request() -> None:
    switched = restart_message("it", "Crea l'ordine", new_model=True)
    assert "quota" in switched and "Crea l'ordine" in switched and "chiedi se" in switched
    assert "quota" not in restart_message("it", "Crea l'ordine")
    assert "last request" not in restart_message("en", "", new_model=True)


def test_new_conversation_drops_the_queue_and_keeps_what_is_running(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(win32, "is_session_locked", lambda: False)
    done: list[str] = []
    answers: list[str] = []
    notes: list[str] = []

    async def scenario() -> None:
        bridge = LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456", safety_mode="auto"))  # type: ignore[arg-type]

        async def dispatch(_id: str, name: str, *_a: Any, **_k: Any) -> dict[str, Any]:
            await asyncio.sleep(0.1)
            done.append(name)
            return {"status": "ok"}

        async def respond(_session: Any, call_id: str, *_a: Any) -> None:
            answers.append(call_id)

        async def note(text: str) -> None:
            notes.append(text)

        monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
        monkeypatch.setattr(bridge, "_send_tool_response", respond)
        monkeypatch.setattr(bridge, "add_context", note)
        calls = [SimpleNamespace(id=str(i), name=n, args={}) for i, n in enumerate(["dom_list_elements", "desktop_list_windows"])]
        bridge._spawn_tool_calls(None, calls)
        await asyncio.sleep(0.05)
        assert await bridge._switch_model()
        await asyncio.sleep(0.2)
        assert not bridge.active_tool_tasks and not bridge._ui_lock.locked()

    asyncio.run(scenario())
    assert done == ["dom_list_elements"] and answers == [] and len(notes) == 1
