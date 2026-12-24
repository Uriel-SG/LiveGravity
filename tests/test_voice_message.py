"""Voice messages: who speaks, when it ends, and that the recording never stays on."""

from __future__ import annotations

import array
import asyncio
import time
from typing import Any

import pytest

from backend import app_guides, live_bridge
from backend.config import AppSettings
from backend.live_bridge import LiveBridgeSession
from backend.tools import browser_dom, recording
from backend.voice_message import SpeechGate

SPOT = {"x_px": 900, "y_px": 700, "hwnd": 7, "label": "mic"}


def _audio(level: int, seconds: float) -> list[bytes]:
    return [array.array("h", [level, -level] * 800).tobytes()] * round(seconds * 10)


def _feed(gate: SpeechGate, *parts: tuple[int, float]) -> SpeechGate:
    for level, seconds in parts:
        for chunk in _audio(level, seconds):
            gate.feed(chunk)
    return gate


def test_the_message_ends_after_a_pause_and_not_at_a_breath() -> None:
    gate = _feed(SpeechGate(), (60, 1), (4000, 2), (60, 1.5), (4000, 1))
    assert gate.started and not gate.finished
    assert _feed(gate, (60, 2.6)).finished


def test_noise_is_not_speech() -> None:
    assert _feed(SpeechGate(), (300, 11)).silent
    assert not _feed(SpeechGate(), (60, 1), (9000, 0.1), (60, 5)).started  # a knock
    assert _feed(SpeechGate(), (450, 1), (4000, 1), (450, 2.6)).finished  # a noisy room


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


class _Socket:
    async def send_text(self, _text: str) -> None: ...

    async def send_bytes(self, _data: bytes) -> None: ...


@pytest.fixture
def ends(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    done: list[bool] = []
    monkeypatch.setattr(recording, "start_tone", lambda: None)
    monkeypatch.setattr(recording, "start", lambda x, y, hwnd=0: {"status": "ok", "how": "hold", "x_px": x, "y_px": y, "hwnd": hwnd})
    monkeypatch.setattr(recording, "end", lambda begun, send, send_at=None: done.append(send) or True)
    return done


def _bridge(monkeypatch: pytest.MonkeyPatch) -> tuple[LiveBridgeSession, list[str]]:
    bridge = LiveBridgeSession(websocket=_Socket(), settings=AppSettings(gemini_api_key="dummy-key-123456"))  # type: ignore[arg-type]
    sent: list[str] = []

    async def forward(_method: str, **payload: Any) -> None:
        sent.append(str(payload))

    monkeypatch.setattr(bridge, "_forward", forward)
    return bridge, sent


@pytest.mark.parametrize(("level", "sent"), [(4000, True), (60, False)])
def test_the_users_voice_is_sent_only_if_heard(monkeypatch: pytest.MonkeyPatch, ends: list[bool], level: int, sent: bool) -> None:
    async def scenario() -> dict[str, Any]:
        bridge, _ = _bridge(monkeypatch)
        bridge._mic_at = time.monotonic()
        task = asyncio.create_task(bridge._voice_message({"speaker": "user"}, SPOT))
        while bridge._gate is None:
            await asyncio.sleep(0.01)
        assert bridge._recording == "user"
        bridge._mic_at = time.monotonic()
        _feed(bridge._gate, (60, 1), (level, 9.5), (60, 2.6))
        result = await task
        assert not bridge._recording
        return result

    assert (asyncio.run(scenario())["status"] == "ok") is sent
    assert ends == [sent]


def test_with_the_microphone_off_nothing_is_recorded(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    bridge, _ = _bridge(monkeypatch)
    bridge._mic_at = time.monotonic() - 60
    assert asyncio.run(bridge._voice_message({"speaker": "user"}, SPOT))["status"] == "error"
    assert ends == []


def test_the_assistants_voice_is_sent_when_it_has_really_been_played(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    async def scenario() -> None:
        bridge, sent = _bridge(monkeypatch)
        result = await bridge._voice_message({"speaker": "assistant"}, SPOT)
        assert result["status"] == "recording"
        await asyncio.sleep(0.1)
        bridge._speaking = True
        await asyncio.sleep(0.1)
        bridge._turn_text = "Apro la porta alle dieci."  # sounds like a promise, but it is the message
        bridge._turn_finished()
        assert bridge._promise_task is None
        await asyncio.sleep(0.9)
        assert ends == []  # Gemini has finished, the speakers have not
        bridge._speaking = False
        assert bridge._voice_task is not None
        await bridge._voice_task
        assert ends == [True] and any("recorded and sent" in s for s in sent)

    asyncio.run(scenario())


def test_an_emergency_stop_throws_the_recording_away(monkeypatch: pytest.MonkeyPatch, ends: list[bool]) -> None:
    async def scenario() -> None:
        bridge, _ = _bridge(monkeypatch)
        await bridge._voice_message({"speaker": "assistant"}, SPOT)
        await asyncio.sleep(0.05)
        await bridge.emergency_stop()
        await asyncio.sleep(0.05)
        assert ends == [False] and not bridge._recording

    asyncio.run(scenario())


def test_a_voice_message_needs_a_yes_in_smart_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    bridge, _ = _bridge(monkeypatch)
    bridge.safety_mode = "smart"
    assert bridge.requires_approval("voice_message", {"speaker": "assistant"})
    assert "voice_message" in {t.name for t in live_bridge.build_tool_declarations()}


def test_signal_has_its_note() -> None:
    assert app_guides.guide_for("Signal", "signal.exe").startswith("Signal.")


@pytest.mark.parametrize("address", ["file:///C:/Users/x/index.html", r"C:/Users/x/index.html".replace("/", chr(92)), "c:/x/index.html"])
def test_a_local_file_is_not_opened_as_a_site(address: str) -> None:
    assert asyncio.run(browser_dom.dom_navigate(address))["status"] == "error"
