"""What can be checked of the Mac version on any computer. The rest is in mac_live.py, which needs a real Mac."""

from __future__ import annotations

import sys

import pytest

from backend.live_bridge import LiveBridgeSession, _is_commit_hotkey, build_tool_declarations
from backend.prompts import SYSTEM_INSTRUCTIONS
from backend.tools import desktop
from backend.tools.mac import wording


@pytest.mark.parametrize("language", ["en", "it"])
def test_every_mac_correction_still_finds_its_place(language: str) -> None:
    text = SYSTEM_INSTRUCTIONS[language]
    assert wording.missing(text, language) == []
    mac = wording.prompt(text, language)
    for gone in ("word_read", "excel_edit", "office_command", "Ctrl+B", "Windows"):
        assert gone not in mac, gone
    assert "app_menu" in mac and "{skills_index}" in mac and "{memory}" in mac and "{now}" in mac


@pytest.mark.skipif(sys.platform != "darwin", reason="Mac only")
def test_the_model_is_offered_only_what_works_here() -> None:
    tools = {t.name: t for t in build_tool_declarations()}
    assert "app_menu" in tools and not wording.NOT_HERE & set(tools)
    assert tools["shell_run"].parameters.properties["shell"].enum == ["zsh", "bash"]
    assert not [n for n, t in tools.items() if "Windows" in (t.description or "")]


@pytest.mark.skipif(sys.platform != "darwin", reason="Mac only")
def test_dangerous_shortcuts_are_recognised() -> None:
    for keys in (["cmd", "q"], ["ctrl", "s"], ["cmd", "delete"], ["command", "enter"]):
        assert _is_commit_hotkey(keys), keys
    assert not _is_commit_hotkey(["cmd", "c"])


@pytest.mark.parametrize(
    ("args", "asks"),
    [
        ({"action": "list", "filter_text": "Elimina"}, False),
        ({"action": "choose", "command": "File > Nuovo"}, False),
        ({"action": "choose", "command": "File > Salva"}, True),
        ({"action": "choose", "command": "Modifica > Elimina"}, True),
    ],
)
def test_menu_commands_that_cannot_be_taken_back_ask_first(args: dict[str, str], asks: bool) -> None:
    session = LiveBridgeSession.__new__(LiveBridgeSession)
    session.safety_mode = "smart"
    assert session.requires_approval("app_menu", args) is asks
    assert session._is_destructive("app_menu", args, None) is ("Elimina" in args.get("command", ""))


def test_what_the_user_copies_right_after_a_paste_is_not_lost(monkeypatch: pytest.MonkeyPatch) -> None:
    board = {"text": "the user's"}
    monkeypatch.setattr(desktop.pyperclip, "paste", lambda: board["text"])
    monkeypatch.setattr(desktop.pyperclip, "copy", lambda text: board.update(text=text))
    guard = desktop._ClipboardGuard()
    guard.put("first")
    guard.schedule_restore()
    guard.put("second")  # two pastes in a row: the user's own content is still the one from before
    guard.schedule_restore()
    guard._restore(guard._generation)
    assert board["text"] == "the user's"
    guard.put("third")
    guard.schedule_restore()
    board["text"] = "copied in the meantime"
    guard.put("fourth")
    guard.schedule_restore()
    guard._restore(guard._generation)
    assert board["text"] == "copied in the meantime"
