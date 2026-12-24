"""Learning mode in windows made only of pixels, and the diary on disk."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend.journal import Journal
from backend.tools import pixels, recorder

FIELD = {"type": "Edit", "name": "Ragione sociale", "rect": [10, 10, 200, 30]}


def _typed(*changes: tuple[str, str], window: str = "ERP") -> dict[str, Any]:
    return {"n": 0, "t": 1.0, "action": "typed", "window": window, "changes": list(changes)}


def test_typed_value_is_the_final_one_and_numbers_follow() -> None:
    click = {"n": 1, "t": 0.5, "action": "click_left", "window": "ERP"}
    after = {"n": 4, "t": 2.0, "action": "click_left", "window": "ERP"}
    events = recorder.settle_picture_events(
        [click, _typed(("Nome", "Bianchi")), _typed(), _typed(("Nome", "Bianchi Spa")), after]
    )
    assert [e["action"] for e in events] == ["click_left", "type_text", "click_left"]
    assert events[1]["text"] == "Bianchi Spa" and [e["n"] for e in events] == [1, 2, 3]


@pytest.mark.parametrize("value", ["••••••", "********", "ooooo", "", "   "])
def test_masked_or_empty_fields_are_not_learned(value: str) -> None:
    assert recorder._changed_fields([{**FIELD, "value": ""}], [{**FIELD, "value": value}]) == []


def test_only_changed_fields_are_learned() -> None:
    other = {"type": "Edit", "name": "Città", "rect": [10, 50, 200, 70], "value": "Torino"}
    before = [{**FIELD, "value": ""}, other]
    assert recorder._changed_fields(before, [{**FIELD, "value": "Rossi Srl"}, other]) == [("Ragione sociale", "Rossi Srl")]


def test_click_in_a_picture_gets_its_caption_and_row(monkeypatch: pytest.MonkeyPatch) -> None:
    found = [
        {"type": "Button", "name": "Salva", "rect": [100, 100, 160, 124]},
        {"type": "Text", "name": "C002", "rect": [10, 200, 50, 214], "row": "C002 | Rossi Srl"},
    ]
    monkeypatch.setattr(pixels, "snapshot", lambda *_: ("image", (0, 0, 1, 1)))
    monkeypatch.setattr(pixels, "read_snapshot", lambda *_: found)
    monkeypatch.setattr(recorder.desktop, "_screen_rect", lambda: (0, 0, 1000, 1000))
    reader = recorder._PictureReader()
    button: dict[str, Any] = {"action": "click_left", "window": "ERP"}
    cell: dict[str, Any] = {"action": "click_left", "window": "ERP"}
    reader.add("click", button, 1, (130, 110))
    reader.add("click", cell, 1, (30, 217))
    reader.finish()
    assert button["element_name"] == "Salva"
    assert "Rossi Srl" in recorder.describe_event(cell)


def test_diary_joins_speech_and_hides_secrets(tmp_path: Path) -> None:
    diary = Journal(tmp_path)
    for piece in ("Apri ", "Gma", "il"):
        diary.note({"type": "transcript", "role": "user", "text": piece})
    diary.note({"type": "tool_event", "tool": "dom_fill", "status": "running", "args": {}})
    fill = {"target": "Password", "value": "hunter2"}
    diary.note({"type": "tool_event", "tool": "dom_fill", "status": "completed", "duration_ms": 5, "args": fill, "result": {"status": "ok"}})
    diary.note({"type": "approval_request", "tool": "dom_click", "args": {}, "preview_image": "x" * 5000})
    diary.note({"type": "transcript", "role": "model", "text": "Fatto"})
    diary.close()
    text = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    lines = [json.loads(line) for line in text.splitlines()]
    assert lines[0]["said"] == "Apri Gmail" and lines[-1]["said"] == "Fatto" and len(lines) == 4
    assert "hunter2" not in text and "xxxx" not in text


def test_old_diaries_are_removed_and_it_can_be_disabled(tmp_path: Path) -> None:
    (tmp_path / "2020-01-01.jsonl").write_text("{}\n", encoding="utf-8")
    Journal(tmp_path, enabled=False).note({"type": "error", "message": "x"})
    assert [f.name for f in tmp_path.iterdir()] == ["2020-01-01.jsonl"]
    Journal(tmp_path)
    assert not list(tmp_path.iterdir())
