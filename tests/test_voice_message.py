"""Voice messages: who speaks, when it ends, and that the recording never stays on."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from backend import app_guides, live_bridge
from backend.config import AppSettings
from backend.live_bridge import LiveBridgeSession
from backend.tools import browser_dom, desktop, recording, system
from backend.voice_message import SpeechGate, says

SPOT = {"x_px": 900, "y_px": 700, "hwnd": 7, "label": "mic"}


def _feed(gate: SpeechGate, *parts: tuple[float, float]) -> SpeechGate:
    for level, seconds in parts:
        for _ in range(round(seconds * 20)):
            gate.level(level, 0.05)
    return gate


def test_the_message_ends_after_a_pause_and_not_at_a_breath() -> None:
    gate = _feed(SpeechGate(), (0.003, 1), (0.2, 2), (0.003, 1.5), (0.2, 1))
    assert gate.started and not gate.finished
    assert _feed(gate, (0.003, 2.6)).finished


def test_noise_is_not_speech() -> None:
    assert _feed(SpeechGate(), (0.008, 11)).silent
    assert not _feed(SpeechGate(), (0.003, 1), (0.5, 0.1), (0.003, 5)).started  # a knock
    assert _feed(SpeechGate(), (0.02, 1), (0.2, 1), (0.02, 2.6)).finished  # a noisy room
    assert _feed(SpeechGate(), (0.004, 2)).faint and not _feed(SpeechGate(), (0.0, 2)).faint
    assert _feed(SpeechGate(), (0.0, 4)).deaf and not _feed(SpeechGate(), (0.002, 4)).deaf


@pytest.mark.parametrize(
    ("heard", "right"),
    [
        ("Ciao, sono LiveGravity.", True),
        ("ciao sono Live Gravity", True),
        ("", True),  # no transcript from this model
        ("Registra pure il messaggio vocale.", False),
        ("risulta comunque inaccessibile per registrare su Telegram in questo modo.", False),
        ("Sto registrando il messaggio vocale su Telegram.", False),
    ],
)
def test_only_the_right_words_are_sent(heard: str, right: bool) -> None:
    assert says(heard, "Ciao, sono LiveGravity") is right


def _button(name: str, x: int, y: int, kind: str = "Button") -> dict[str, Any]:
    return {"name": name, "type": kind, "enabled": True, "x_px": x, "y_px": y}


@pytest.mark.parametrize(
    "caption", ["Registra messaggio vocale", "Record voice message", "Messaggio vocale", "Voice message", "Start recording voice message"]
)
def test_finds_the_microphone_and_not_the_messages_already_received(caption: str) -> None:
    controls = [
        _button("Riproduci messaggio vocale", 500, 400),
        _button("Messaggio vocale", 500, 300),
        _button("Microfono (Ctrl+Maiusc+M)", 800, 20),
        _button(caption, 900, 700),
        _button("Allega", 100, 700),
    ]
    assert recording.pick_button(controls, "record") is controls[3]


def test_send_and_discard_are_looked_for_beside_the_microphone_only() -> None:
    controls = [_button("Elimina chat", 900, 40), _button("Elimina", 600, 702), _button("Invia", 905, 700), _button("Invia file", 900, 300)]
    assert recording.pick_button(controls, "send", (900, 700)) is controls[2]
    assert recording.pick_button(controls, "discard", (900, 700)) is controls[1]
    assert recording.pick_button(controls[:1], "discard", (900, 700)) is None


class _Page:
    """The page of the console: lends the microphone when asked."""

    def __init__(self) -> None:
        self.bridge: LiveBridgeSession | None = None
        self.microphone: list[bool] = []

    async def send_text(self, text: str) -> None:
        message = json.loads(text)
        if message["type"] == "microphone":
            self.microphone.append(message["on"])
            if not message["on"] and self.bridge is not None:
                self.bridge._mic_free.set()

    async def send_bytes(self, _data: bytes) -> None: ...


class _Meter:
    level: tuple[tuple[float, float], ...] = ()

    def __init__(self, tell: Any) -> None:
        self.tell = tell

    def start(self) -> None:
        for level, seconds in self.level:
            for _ in range(round(seconds * 20)):
                self.tell(level, 0.05)

    def stop(self) -> None: ...


levels: list[float | None] = []


@pytest.fixture
def ends(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    done: list[bool] = []
    monkeypatch.setattr(recording, "start_tone", lambda: None)
    monkeypatch.setattr(recording, "start", lambda x, y, hwnd=0: {"status": "ok", "how": "hold", "x_px": x, "y_px": y, "hwnd": hwnd})
    monkeypatch.setattr(recording, "end", lambda begun, send, locate=None: done.append(send) or True)
    monkeypatch.setattr(recording, "release", lambda begun, send: done.append(send))
    monkeypatch.setattr(recording, "is_over", lambda begun: True)
    monkeypatch.setattr(system, "unmute", lambda: None)
    levels.clear()
    monkeypatch.setattr(system, "microphone_level", lambda level=None: levels.append(level) or 0.7)
    monkeypatch.setattr(system, "MicrophoneMeter", _Meter)
    monkeypatch.setattr(_Meter, "level", ())
    return done


def _bridge(monkeypatch: pytest.MonkeyPatch) -> tuple[LiveBridgeSession, list[str], _Page]:
    page = _Page()
    bridge = page.bridge = LiveBridgeSession(websocket=page, settings=AppSettings(gemini_api_key="dummy-key-123456"))  # type: ignore[arg-type]
    sent: list[str] = []

    async def forward(_method: str, **payload: Any) -> None:
        sent.append(str(payload))

    monkeypatch.setattr(bridge, "_forward", forward)
    return bridge, sent, page


@pytest.mark.parametrize(
    ("levels", "sent", "why"),
    [
        (((0.003, 1), (0.2, 3), (0.003, 2.6)), True, ""),
        (((0.003, 11),), False, "No voice"),
        (((0.0, 4),), False, "seconds"),  # Windows measures nothing: better ask than guess
    ],
)
def test_the_users_voice_is_sent_only_if_heard(
    monkeypatch: pytest.MonkeyPatch, ends: list[bool], levels: tuple[tuple[float, float], ...], sent: bool, why: str
) -> None:
    monkeypatch.setattr(_Meter, "level", levels)

    async def scenario() -> None:
        bridge, _, page = _bridge(monkeypatch)
        result = await bridge._voice_message({"speaker": "user"}, SPOT)
        await asyncio.sleep(0.02)
        assert (result["status"] == "ok") is sent and why in result.get("error", "")
        assert ends == [sent] and page.microphone == [False, True] and not bridge._recording

    asyncio.run(scenario())


async def _say(bridge: LiveBridgeSession, words: str, seconds: float = 0.2) -> None:
    bridge._speaking = True
    bridge._recorded_words += words
    await asyncio.sleep(seconds)
    bridge._turn_text = words
    bridge._turn_finished()


def test_the_assistants_voice_is_sent_when_it_has_really_been_played(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    async def scenario() -> None:
        bridge, sent, page = _bridge(monkeypatch)
        result = await bridge._voice_message({"speaker": "assistant", "text": "Apro la porta alle dieci."}, SPOT)
        assert result["status"] == "recording" and result["say_now"] == "Apro la porta alle dieci."
        assert page.microphone == [False]  # ours is off before the chat program records
        await _say(bridge, "Apro la porta alle dieci.")  # sounds like a promise, but it is the message
        assert bridge._promise_task is None
        await asyncio.sleep(0.9)
        assert ends == []  # Gemini has finished, the speakers have not
        bridge._speaking = False
        assert bridge._voice_task is not None
        await bridge._voice_task
        await asyncio.sleep(0.02)
        assert ends == [True] and page.microphone == [False, True] and any("recorded and sent" in s for s in sent)
        assert levels == [1.0, 0.7]  # raised for the message, then as the user had it

    asyncio.run(scenario())


def test_the_wrong_words_are_thrown_away_and_tried_again_once(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    async def scenario() -> None:
        bridge, sent, _ = _bridge(monkeypatch)
        for _attempt in range(2):
            await bridge._voice_message({"speaker": "assistant", "text": "Ciao, sono LiveGravity"}, SPOT)
            await _say(bridge, "Registra pure il messaggio vocale.")
            bridge._speaking = False
            assert bridge._voice_task is not None
            await bridge._voice_task
        assert ends == [False, False]
        assert "call voice_message again" in sent[0] and "do not try again" in sent[1]

    asyncio.run(scenario())


def test_the_message_is_not_said_twice(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    """On WhatsApp its turn went on and the same words were recorded again."""

    async def scenario() -> None:
        bridge, _, _ = _bridge(monkeypatch)
        await bridge._voice_message({"speaker": "assistant", "text": "Ciao, sono LiveGravity"}, SPOT)
        bridge._speaking = True
        bridge._recorded_words = "Ciao, sono LiveGravity."
        await asyncio.sleep(0.2)
        bridge._speaking = False  # said, but the turn is still open
        assert bridge._voice_task is not None
        await bridge._voice_task
        assert ends == [True] and bridge._hush_until > 0
        bridge._turn_finished()
        assert bridge._hush_until == 0

    asyncio.run(scenario())


def test_a_permission_request_is_reported_to_the_user(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    monkeypatch.setattr(recording, "start", lambda x, y, hwnd=0: {"status": "error", "error": "nothing started"})
    monkeypatch.setattr(live_bridge.grounding, "locate_target_on_screen", lambda *a: {"found": True, "x_px": 1, "y_px": 1})
    bridge, _, _ = _bridge(monkeypatch)
    result = asyncio.run(bridge._voice_message({"speaker": "assistant", "text": "Ciao"}, SPOT))
    assert result["permission_needed"] and "ask" in result["error"] and ends == []


class _Chat:
    """A chat program's bar: what stands in the microphone's place, and what a press on it does."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, while_recording: str, send_at: tuple[int, int] | None, named: bool = True) -> None:
        self.recording, self.presses, self.sent = True, 0, False
        self.send_at = send_at or (900, 700)
        monkeypatch.setattr(recording, "is_over", lambda r, seconds=0: not self.recording)
        monkeypatch.setattr(recording, "_name_at", lambda spot: (while_recording if self.recording else "Messaggio vocale") if named else "")
        monkeypatch.setattr(recording, "find_button", lambda hwnd, kind, near=None: self._find(kind) if named else None)
        monkeypatch.setattr(recording, "_press", self._press)
        monkeypatch.setattr(recording, "release", lambda r, send: None)

    def _find(self, kind: str) -> dict[str, Any] | None:
        return {"x_px": self.send_at[0], "y_px": self.send_at[1]} if self.recording and kind == "send" else None

    def _press(self, x: int, y: int) -> None:
        self.presses += 1
        if (x, y) == self.send_at:
            self.recording, self.sent = not self.recording, True


@pytest.mark.parametrize("how", ["click", "hold"])  # "hold": it began when the button went down and does not stop when it goes up
@pytest.mark.parametrize(
    ("label", "send_at", "named"),
    [("Invia", None, True), ("Annulla", (980, 700), True), ("", None, False)],  # in the same place, beside it, without any name
)
def test_the_send_button_is_found_and_pressed_once(
    monkeypatch: pytest.MonkeyPatch, how: str, label: str, send_at: tuple[int, int] | None, named: bool
) -> None:
    chat = _Chat(monkeypatch, label, send_at, named)
    assert recording.end({"how": how, "x_px": 900, "y_px": 700, "hwnd": 7}, True) is True
    assert chat.sent and not chat.recording and chat.presses == 1


def test_a_sent_message_is_never_followed_by_a_new_recording(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = _Chat(monkeypatch, "Invia", None)
    monkeypatch.setattr(recording, "is_over", lambda r, seconds=0: False)  # the bar looks different from before
    assert recording.end({"how": "click", "x_px": 900, "y_px": 700, "hwnd": 7}, True) is True
    assert chat.presses == 1 and not chat.recording


def test_a_silent_assistant_is_reminded_of_the_words(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    monkeypatch.setattr(live_bridge, "SPEAK_SECONDS", 0.1)

    async def scenario() -> None:
        bridge, sent, _ = _bridge(monkeypatch)
        await bridge._voice_message({"speaker": "assistant", "text": "Arrivo alle dieci"}, SPOT)
        await asyncio.sleep(0.3)
        assert len(sent) == 1 and "Arrivo alle dieci" in sent[0]
        await _say(bridge, "Arrivo alle dieci")
        bridge._speaking = False
        assert bridge._voice_task is not None
        await bridge._voice_task
        assert ends == [True]

    asyncio.run(scenario())


def test_without_its_words_nothing_is_recorded(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    bridge, _, page = _bridge(monkeypatch)
    assert asyncio.run(bridge._voice_message({"speaker": "assistant"}, SPOT))["status"] == "error"
    assert ends == [] and page.microphone == []


def test_an_emergency_stop_throws_the_recording_away(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    async def scenario() -> None:
        bridge, _, _ = _bridge(monkeypatch)
        await bridge._voice_message({"speaker": "assistant", "text": "Arrivo"}, SPOT)
        await asyncio.sleep(0.05)
        await bridge.emergency_stop()
        await asyncio.sleep(0.05)
        assert ends == [False] and not bridge._recording

    asyncio.run(scenario())


def test_a_procedure_can_be_forgotten(monkeypatch: pytest.MonkeyPatch) -> None:
    gone: list[str] = []
    monkeypatch.setattr(live_bridge.skills, "skill_delete", lambda name: gone.append(name) or {"status": "deleted", "slug": name})
    bridge, _, _ = _bridge(monkeypatch)
    assert bridge.requires_approval("skill_delete", {"name": "Gestione microfono"})
    assert asyncio.run(bridge._dispatch_tool("c", "skill_delete", {"name": "Gestione microfono"}))["status"] == "ok"
    assert gone == ["Gestione microfono"]


def test_a_chat_program_is_found_by_its_own_name(monkeypatch: pytest.MonkeyPatch) -> None:
    chat = {"hwnd": 5, "title": "Gio (3)", "is_active": False, "minimized": False}
    monkeypatch.setattr(desktop, "desktop_list_windows", lambda filter_text="": {"windows": []})
    monkeypatch.setattr(desktop.win32, "app_windows", lambda: [chat, {**chat, "hwnd": 6}])
    monkeypatch.setattr(desktop.win32, "process_name", lambda hwnd: "telegram.exe" if hwnd == 5 else "notepad.exe")
    assert desktop._match_windows("Telegram") == [chat]


def test_a_voice_message_needs_a_yes_in_smart_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    bridge, _, _ = _bridge(monkeypatch)
    bridge.safety_mode = "smart"
    assert bridge.requires_approval("voice_message", {"speaker": "assistant"})
    assert "voice_message" in {t.name for t in live_bridge.build_tool_declarations()}


def test_signal_has_its_note() -> None:
    assert app_guides.guide_for("Signal", "signal.exe").startswith("Signal.")


@pytest.mark.parametrize("address", ["file:///C:/Users/x/index.html", r"C:/Users/x/index.html".replace("/", chr(92)), "c:/x/index.html"])
def test_a_local_file_is_not_opened_as_a_site(address: str) -> None:
    assert asyncio.run(browser_dom.dom_navigate(address))["status"] == "error"
