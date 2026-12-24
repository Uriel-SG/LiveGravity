"""Approvals asked outside the web page."""

from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend import live_bridge
from backend.config import AppSettings
from backend.live_bridge import LiveBridgeSession
from backend.tools import banner, browser_dom, shell


class FakeBanner:
    def __init__(self) -> None:
        self.asked: dict[str, tuple[str, Callable[[bool], None], dict[str, Any]]] = {}
        self.dismissed: list[str] = []

    def ask(self, ask_id: str, action: str, on_answer: Callable[[bool], None], **more: Any) -> bool:
        self.asked[ask_id] = (action, on_answer, more)
        return True

    def dismiss(self, ask_id: str) -> None:
        self.dismissed.append(ask_id)

    def wait_hidden(self) -> None:
        pass


class FakeSocket:
    async def send_text(self, _data: str) -> None:
        pass


@pytest.fixture
def shown(monkeypatch: pytest.MonkeyPatch) -> FakeBanner:
    monkeypatch.setattr("backend.tools.win32.is_session_locked", lambda: False)
    monkeypatch.setattr("backend.tools.win32.target_hwnd", lambda: 0)
    return FakeBanner()


def bridge_with(shown: FakeBanner) -> LiveBridgeSession:
    settings = AppSettings(gemini_api_key="dummy-key-123456", safety_mode="smart", language="it")
    return LiveBridgeSession(websocket=FakeSocket(), settings=settings, approval_banner=shown)  # type: ignore[arg-type]


async def until(condition: Callable[[], Any]) -> None:
    for _ in range(200):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


@pytest.mark.parametrize("answer", [True, False])
def test_answer_given_on_the_banner(shown: FakeBanner, monkeypatch: pytest.MonkeyPatch, answer: bool) -> None:
    done: list[str] = []

    async def scenario() -> None:
        bridge = bridge_with(shown)

        async def dispatch(_id: str, name: str, *_a: Any, **_k: Any) -> dict[str, Any]:
            done.append(name)
            return {"status": "ok"}

        monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
        call = SimpleNamespace(id="s", name="shell_run", args={"command": "dir"})
        task = asyncio.create_task(bridge.execute_tool_call(None, call))
        await until(lambda: "s" in shown.asked)
        action, reply, more = shown.asked["s"]
        assert action == "Eseguire il comando: dir" and more["language"] == "it" and done == []
        await asyncio.to_thread(reply, answer)  # the banner answers from its own thread
        result = await task
        assert result["status"] == ("ok" if answer else "rejected_by_user")

    asyncio.run(scenario())
    assert done == (["shell_run"] if answer else []) and shown.dismissed == ["s"]


def test_page_answer_and_timeout_remove_the_banner(shown: FakeBanner, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        bridge = bridge_with(shown)
        asked = asyncio.create_task(bridge._request_approval("page", "shell_run", {"command": "dir"}))
        await until(lambda: "page" in shown.asked)
        assert bridge.resolve_approval("page", True) and await asked is True
        shown.asked["page"][1](True)  # a late click on the banner has no effect
        monkeypatch.setattr(live_bridge, "APPROVAL_TIMEOUT_SECONDS", 0.05)
        assert await bridge._request_approval("late", "shell_run", {"command": "dir"}) is False

    asyncio.run(scenario())
    assert shown.dismissed == ["page", "late"]


def test_mouse_is_still_while_the_banner_is_up(shown: FakeBanner) -> None:
    async def scenario() -> None:
        bridge = bridge_with(shown)
        call = SimpleNamespace(id="a", name="work_start", args={"task": "x", "level": "simple"})
        task = asyncio.create_task(bridge.execute_tool_call(None, call))
        await until(lambda: "a" in shown.asked)
        assert bridge._ui_lock.locked()
        bridge.resolve_approval("a", False)
        await task
        assert not bridge._ui_lock.locked()

    asyncio.run(scenario())


def test_no_is_final_until_the_user_speaks_again(shown: FakeBanner) -> None:
    async def scenario() -> None:
        bridge = bridge_with(shown)

        async def run(ask_id: str) -> dict[str, Any]:
            call = SimpleNamespace(id=ask_id, name="shell_run", args={"command": "dir"})
            return await bridge.execute_tool_call(None, call)

        bridge.tracker.user_said("Lancia dir")
        first = asyncio.create_task(run("1"))
        await until(lambda: "1" in shown.asked)
        bridge.tracker.pending = True
        bridge.resolve_approval("1", False)
        await first
        assert (await run("2"))["status"] == "rejected_by_user" and "2" not in shown.asked
        bridge._schedule_check()
        assert bridge._check_task is None  # no automatic correction pushes the assistant to insist

        # New turn: it can only come from the user
        again = asyncio.create_task(run("3"))
        await until(lambda: "3" in shown.asked)
        bridge.resolve_approval("3", False)
        await again

    asyncio.run(scenario())


def test_echoed_calls_run_once(shown: FakeBanner, monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []

    async def scenario() -> None:
        bridge = bridge_with(shown)

        async def dispatch(_id: str, _name: str, args: dict[str, Any], **_k: Any) -> dict[str, Any]:
            await asyncio.sleep(0.01)
            done.append(str(args.get("value") or args["target"]))
            return {"status": "ok"}

        async def send(*calls: tuple[str, dict[str, Any]]) -> None:
            batch = [SimpleNamespace(id=f"{len(done)}-{i}", name=n, args=a) for i, (n, a) in enumerate(calls)]
            bridge._spawn_tool_calls(None, batch)
            await until(lambda: not bridge.active_tool_tasks)

        monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
        monkeypatch.setattr("backend.tools.desktop.grab_screen", lambda: None)
        add = ("dom_click", {"target": "Aggiungi riga"})

        def line(code: str) -> list[tuple[str, dict[str, Any]]]:
            return [("dom_fill", {"target": "Articolo", "value": code}), ("dom_fill", {"target": "Quantità", "value": "5"}), add]

        await send(*line("A"), *line("B"), *line("B"))
        assert done.count("Aggiungi riga") == 2  # two lines, not three
        done.clear()
        await send(("dom_click", {"target": "+"}), ("dom_click", {"target": "+"}))
        assert done == ["+", "+"]
        done.clear()
        await send(add)
        await send(add)  # after seeing the result it is a decision, not an echo
        assert done == ["Aggiungi riga"] * 2
        done.clear()

        confirm = ("dom_click", {"target": "Conferma ordine"})
        sending = asyncio.create_task(send(confirm, confirm, confirm))
        await until(lambda: shown.asked)
        bridge.resolve_approval(next(iter(shown.asked)), True)
        await sending
        assert done == ["Conferma ordine"] and len(shown.asked) == 1

    asyncio.run(scenario())


def test_endless_repetition_is_cut_off(shown: FakeBanner, monkeypatch: pytest.MonkeyPatch) -> None:
    answered: list[str] = []
    sent: list[str] = []

    async def scenario() -> None:
        bridge = bridge_with(shown)

        async def respond(_session: Any, _id: str, _name: str, result: dict[str, Any]) -> None:
            answered.append(result["status"])

        async def forward(_method: str, **payload: Any) -> None:
            sent.append(payload["turns"]["parts"][0]["text"])

        async def dispatch(*_a: Any, **_k: Any) -> dict[str, Any]:
            return {"status": "ok", "checked_now": True}

        monkeypatch.setattr(bridge, "_send_tool_response", respond)
        monkeypatch.setattr(bridge, "_forward", forward)
        monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
        monkeypatch.setattr("backend.tools.desktop.grab_screen", lambda: None)
        for i in range(60):
            await bridge.execute_tool_call(None, SimpleNamespace(id=str(i), name="dom_click", args={"target": "Urgente"}))

    asyncio.run(scenario())
    assert len(answered) < 15 and len(sent) == 1 and "CONTROLLO AUTOMATICO" in sent[0]


def test_slow_command_does_not_block_the_other_tools(shown: FakeBanner, monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []

    async def scenario() -> None:
        bridge = bridge_with(shown)
        bridge.safety_mode = "auto"

        async def dispatch(_id: str, name: str, *_a: Any, **_k: Any) -> dict[str, Any]:
            if name == "shell_run":
                await asyncio.sleep(0.4)
            order.append(name)
            return {"status": "ok"}

        monkeypatch.setattr(live_bridge, "SHELL_QUEUE_SECONDS", 0.05)
        monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
        bridge._spawn_tool_calls(
            None,
            [
                SimpleNamespace(id="1", name="shell_run", args={"command": "x"}),
                SimpleNamespace(id="2", name="dom_list_elements", args={}),
            ],
        )
        await until(lambda: not bridge.active_tool_tasks)
        assert not bridge._ui_lock.locked()

    asyncio.run(scenario())
    assert order == ["dom_list_elements", "shell_run"]


def test_stuck_tool_gives_the_screen_back(shown: FakeBanner, monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        bridge = bridge_with(shown)

        async def dispatch(*_a: Any, **_k: Any) -> dict[str, Any]:
            await asyncio.sleep(60)
            return {}

        monkeypatch.setattr(live_bridge, "MAX_TOOL_SECONDS", 0.05)
        monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
        result = await bridge.execute_tool_call(None, SimpleNamespace(id="1", name="dom_list_elements", args={}))
        assert result["status"] == "error" and not bridge._ui_lock.locked()

    asyncio.run(scenario())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows processes")
def test_command_that_leaves_a_program_running_still_returns(tmp_path: Path) -> None:
    """The program inherits the output of the shell: waiting for it to close blocked the assistant for good."""
    (tmp_path / "slow.py").write_text("import time; print('via', flush=True); time.sleep(25)", encoding="utf-8")
    started = time.monotonic()
    result = asyncio.run(shell.shell_run(f'& "{sys.executable}" slow.py', "powershell", str(tmp_path), 3))
    assert time.monotonic() - started < 12
    assert "timed out" in result["error"] and result["stdout"] == "via"


def test_action_is_described_in_plain_words() -> None:
    browser_dom._remember({"elements": [{"id": "7", "label": "Elimina", "type": "button", "context": "C002 Rossi Spa Elimina"}]})
    say = lambda name, args, resolved=None: banner.describe(name, args, resolved, "it")  # noqa: E731
    assert say("dom_click", {"target": "7"}) == "Fare clic su «Elimina (C002 Rossi Spa Elimina)»"
    assert say("dom_click", {"target": "999"}) == "Fare clic su «un elemento non identificato»"
    assert say("desktop_press_hotkey", {"keys": ["ctrl", "s"]}) == "Premere Ctrl+S"
    assert say("desktop_click", {}, {"label": "(10, 20)"}) == "Fare clic nel punto indicato"
    assert say("word_edit", {"action": "delete", "target": "Nota"}) == "Eliminare «Nota» dal documento"
    steps = [{"action": "type", "text": "5"}, {"action": "wait_ms", "ms": 300}, {"action": "hotkey", "keys": ["ctrl", "s"]}]
    assert say("desktop_run_sequence", {"steps": steps}) == "Eseguire 2 passaggi: Scrivere «5»; Premere Ctrl+S"
    assert say("shell_run", {"command": "x" * 900}).endswith("(testo completo nella pagina)")
    for tool in live_bridge.ALL_MUTATING_TOOLS:
        assert "{" not in say(tool, {}) and tool not in say(tool, {}), tool
