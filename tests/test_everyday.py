"""Everyday office work: mails, chats, meetings, files, Office, Windows, memory, reminders."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from backend import app_guides, assistant_tools, memory, reminders
from backend.config import AppSettings
from backend.live_bridge import LiveBridgeSession, build_live_config, build_tool_declarations
from backend.tools import banner, browser_dom, desktop, files, spreadsheet, system, web, win32
from backend.tools.mac.wording import NOT_HERE


def smart() -> LiveBridgeSession:
    return LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456", safety_mode="smart"))  # type: ignore[arg-type]


# ------------------------------------------------------------------ messages reach other people


def test_enter_in_a_chat_asks_and_in_its_search_box_does_not(monkeypatch: pytest.MonkeyPatch) -> None:
    ask = smart().requires_approval
    browser_dom._page.update(url="https://web.whatsapp.com/", title="WhatsApp")
    assert ask("dom_fill", {"target": "Scrivi un messaggio", "value": "Ciao", "press_enter": True}) is True
    assert ask("dom_fill", {"target": "Scrivi un messaggio", "value": "Ciao"}) is False
    assert ask("dom_fill", {"target": "Cerca o inizia una nuova chat", "value": "Mario", "press_enter": True}) is False
    browser_dom._page.update(url="https://www.google.com/", title="Google")
    assert ask("dom_fill", {"target": "Cerca", "value": "meteo", "press_enter": True}) is False

    monkeypatch.setattr(win32, "target_hwnd", lambda: 7)
    monkeypatch.setattr(win32, "window_title", lambda _h: "Telegram")
    monkeypatch.setattr(win32, "process_name", lambda _h: "telegram.exe")
    monkeypatch.setattr(desktop, "get_focused_control_info", lambda: {"name": "", "type": "Pane"})
    assert ask("desktop_type_text", {"text": "Ciao", "press_enter": True}) is True
    assert ask("desktop_press_hotkey", {"keys": ["enter"]}) is True
    assert ask("desktop_run_sequence", {"steps": [{"action": "type", "value": "Ciao", "press_enter": True}]}) is True
    monkeypatch.setattr(win32, "window_title", lambda _h: "Gestionale")
    monkeypatch.setattr(win32, "process_name", lambda _h: "erp.exe")
    assert ask("desktop_press_hotkey", {"keys": ["enter"]}) is False


def test_delete_key_asks_only_outside_a_text(monkeypatch: pytest.MonkeyPatch) -> None:
    ask = smart().requires_approval
    monkeypatch.setattr(desktop, "get_focused_control_info", lambda: {"type": "ListItem"})
    assert ask("desktop_press_hotkey", {"keys": ["Delete"]}) is True
    monkeypatch.setattr(desktop, "get_focused_control_info", lambda: {"type": "Edit"})
    assert ask("desktop_press_hotkey", {"keys": ["Delete"]}) is False


def test_new_tools_ask_for_what_cannot_be_undone() -> None:
    ask = smart().requires_approval
    assert ask("excel_edit", {"action": "write"}) is False
    assert ask("excel_edit", {"action": "delete_rows"}) is True
    assert ask("excel_edit", {"action": "save"}) is True
    assert ask("excel_edit", {"action": "save", "path": "documents/a.xlsx"}) is False
    assert ask("slides_edit", {"action": "delete_slide"}) is True
    assert ask("file_dialog", {"folder": "desktop"}) is False
    assert ask("file_dialog", {"folder": "desktop", "overwrite": True}) is True
    assert ask("open_draft", {"kind": "email"}) is False
    assert ask("open_draft", {"kind": "meet_now"}) is True
    assert ask("desktop_click_element", {"name": "Sign in"}) is False
    assert ask("desktop_click_element", {"name": "Trasferisci"}) is True


def test_sent_message_is_its_own_proof(monkeypatch: pytest.MonkeyPatch) -> None:
    bridge = LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456", safety_mode="auto"))  # type: ignore[arg-type]
    monkeypatch.setattr(win32, "is_session_locked", lambda: False)
    monkeypatch.setattr(desktop, "grab_screen", lambda: None)
    monkeypatch.setattr(desktop, "capture_live_jpeg_bytes", lambda: None)
    shown = ["Alle 15 va bene 12:30"]

    async def fill(*_a: Any, **_k: Any) -> dict[str, Any]:
        return {"status": "ok", "matched": True, "field_now_empty": True, "screen_now_shows": list(shown)}

    async def report(*_a: Any) -> None: ...

    monkeypatch.setattr(browser_dom, "dom_fill", fill)
    args = {"target": "Messaggio", "value": "Alle 15 va bene", "press_enter": True}
    _, sent = asyncio.run(bridge._run_tool(None, "1", "dom_fill", args, report))
    assert sent["verified"] is True and not bridge.tracker.pending
    shown[:] = ["Messaggio non inviato"]
    _, failed = asyncio.run(bridge._run_tool(None, "2", "dom_fill", args, report))
    assert "verified" not in failed and bridge.tracker.pending


def test_actions_are_described_in_words() -> None:
    assert banner.describe("file_dialog", {"folder": "desktop", "name": "a.txt", "overwrite": True}, None, "it") == "Sostituire il file «desktop/a.txt»"
    assert "videochiamata" in banner.describe("open_draft", {"kind": "meet_now"}, None, "it")
    for name in assistant_tools.MUTATING_TOOLS:
        assert not banner.describe(name, {"action": "save", "note": "x"}, None, "it").startswith(name)


# ------------------------------------------------------------------ drafts


def test_mail_draft_carries_everything_exactly() -> None:
    link, summary = web.draft_link("email", to="Anna <anna@esempio.it>; b@c.it", subject="Preventivo & sconto", text="Ciao,\nà presto?")
    query = parse_qs(urlsplit(link).query)
    assert query["to"] == ["anna@esempio.it,b@c.it"] and query["su"] == ["Preventivo & sconto"] and query["body"] == ["Ciao,\nà presto?"]
    assert summary["to"] == "anna@esempio.it,b@c.it"
    with pytest.raises(ValueError, match="not a mail address"):
        web.draft_link("email", to="Anna Bianchi")


def test_meeting_needs_a_future_date_and_says_the_weekday() -> None:
    day = (datetime.now() + timedelta(days=30)).replace(hour=15, minute=0, second=0, microsecond=0)
    link, summary = web.draft_link("meeting", subject="Budget", start=day.isoformat(), minutes=45, to="a@b.it", language="it")
    query = parse_qs(urlsplit(link).query)
    assert query["dates"] == [f"{day:%Y%m%dT%H%M%S}/{day + timedelta(minutes=45):%Y%m%dT%H%M%S}"] and query["add"] == ["a@b.it"]
    assert summary["when"].split()[0] == web._DAYS["it"][day.weekday()]
    teams, _ = web.draft_link("meeting", service="teams", subject="Budget", start=day.isoformat())
    assert datetime.fromisoformat(parse_qs(urlsplit(teams).query)["startTime"][0]).timestamp() == day.timestamp()
    with pytest.raises(ValueError, match="past"):
        web.draft_link("meeting", start="2020-01-01T10:00")
    with pytest.raises(ValueError, match="start is missing"):
        web.draft_link("meeting", subject="x")


def test_chat_links_need_a_real_number_or_username() -> None:
    assert web.draft_link("whatsapp", to="+39 333 1234567", text="Ciao")[0] == "whatsapp://send?phone=393331234567&text=Ciao"
    assert web.draft_link("telegram", to="@mario_rossi", text="Ciao a tutti")[0] == "tg://resolve?domain=mario_rossi&text=Ciao%20a%20tutti"
    for kind in ("whatsapp", "telegram"):
        with pytest.raises(ValueError):
            web.draft_link(kind, to="Mario")


# ------------------------------------------------------------------ guides, prompt, declarations


def test_guide_is_given_once_and_only_for_known_programs() -> None:
    known: set[str] = set()
    assert "Gmail" in app_guides.guide_for("https://mail.google.com/mail/u/0", "Posta in arrivo", known=known)
    assert app_guides.guide_for("https://mail.google.com/mail/u/0", known=known) == ""
    assert app_guides.guide_for("https://www.corriere.it", "Notizie") == ""


def test_model_knows_the_date_and_every_tool_is_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(memory, "notes", lambda path=None: ["Usa Outlook {per} lavoro"])
    text = str(build_live_config(AppSettings(gemini_api_key="k", language="it")).system_instruction)
    assert str(datetime.now().year) in text and "Usa Outlook {per} lavoro" in text
    names = [d.name for d in build_tool_declarations()]
    assert len(names) == len(set(names)) and assistant_tools.NAMES - (NOT_HERE if win32.IS_MAC else set()) <= set(names)
    json.dumps([d.model_dump(mode="json", exclude_none=True) for d in assistant_tools.DECLARATIONS])


# ------------------------------------------------------------------ files


def test_folders_in_both_languages_and_nested(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files, "known_folder", lambda name: tmp_path / name)
    assert files.resolve_folder("Documenti/Fatture 2026") == tmp_path / "Documenti" / "Fatture 2026"
    assert files.resolve_folder(str(tmp_path)) == tmp_path
    with pytest.raises(ValueError):
        files.resolve_folder("")


def test_search_falls_back_to_the_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "Fatture").mkdir()
    (tmp_path / "Fatture" / "Fattura Rossi.pdf").write_text("x")
    (tmp_path / "fattura.txt").write_text("x")

    def no_index(*_a: Any) -> list[Path]:
        raise OSError

    monkeypatch.setattr(files, "_indexed", no_index)
    found = files.file_search("fattura rossi", folder=str(tmp_path))
    assert [Path(f["path"]).name for f in found["files"]] == ["Fattura Rossi.pdf"] and found["searched"] == "disk"
    assert files.file_search(kind="folder", folder=str(tmp_path))["count"] == 1
    assert files.file_search("assente", folder=str(tmp_path))["status"] == "not_found"


# ------------------------------------------------------------------ Excel


def test_cells_keep_codes_and_read_numbers() -> None:
    assert spreadsheet.to_cell("12.5") == ("value", 12.5)
    assert spreadsheet.to_cell("00123") == ("value", "'00123")
    assert spreadsheet.to_cell("+393331234567") == ("value", "'+393331234567")
    assert spreadsheet.to_cell("=SUM(A1:A3)")[0] == "formula"
    assert spreadsheet.to_cell("12,50")[0] == "typed" and spreadsheet.to_cell("24/12/2026")[0] == "typed"


def test_addresses() -> None:
    assert spreadsheet.split_address("$B$2:$AA$10") == (2, 2, 10, 27)
    assert spreadsheet.column_letters(27) == "AA" and spreadsheet.column_letters(702) == "ZZ"
    assert spreadsheet._address(2, 2, 2, 2) == "B2"
    with pytest.raises(spreadsheet.ExcelError):
        spreadsheet.split_address("B2;C3")


# ------------------------------------------------------------------ Windows


def test_apps_are_found_by_everyday_names() -> None:
    apps = [("Impostazioni", "s"), ("Microsoft Teams", "t"), ("Excel", "x"), ("Outlook", "o"), ("Disinstalla Teams", "u"), ("Excel Viewer", "v")]
    assert system.match_app("settings", apps) == apps[0]
    assert system.match_app("Teams", apps) == apps[1]
    assert system.match_app("excel", apps) == apps[2]
    assert system.match_app("la posta", apps) == apps[3]
    assert system.match_app("pippo", apps) is None


def test_health_check_names_the_problems() -> None:
    healthy = {
        "network": {"internet": True, "names": True}, "disks": [{"name": "SSD", "health": "Healthy"}],
        "drives": [{"name": "C:", "free_gb": 200, "total_gb": 500}], "antivirus": {"real_time": True, "definitions_age_days": 1},
        "memory_total_gb": 16, "memory_free_gb": 8, "sound_devices": 1, "uptime_hours": 5,
    }  # fmt: skip
    assert system.find_problems(healthy, "it") == []
    sick = {**healthy, "network": {"internet": False}, "drives": [{"name": "C:", "free_gb": 3, "total_gb": 500}], "restart_pending": True}
    found = system.find_problems(sick, "it")
    assert len(found) == 3 and "Internet" in found[0]
    other_antivirus = {**healthy, "antivirus": {"real_time": False}, "antivirus_products": ["Windows Defender", "McAfee"]}
    assert system.find_problems(other_antivirus) == []


# ------------------------------------------------------------------ memory and reminders


def test_memory_is_a_file_the_user_can_edit(tmp_path: Path) -> None:
    path = tmp_path / "memory.md"
    memory.remember("Usa Outlook per la posta", path=path)
    assert memory.remember("usa outlook per la posta", path=path)["already_known"]
    memory.remember("Le fatture vanno in Documenti/Fatture", path=path)
    memory.remember("Usa Gmail per la posta", replaces="Outlook posta", path=path)
    assert memory.notes(path) == ["Usa Gmail per la posta", "Le fatture vanno in Documenti/Fatture"]
    path.write_text(path.read_text(encoding="utf-8") + "- Aggiunta a mano\n", encoding="utf-8")
    assert "Aggiunta a mano" in memory.for_prompt(path)
    assert memory.forget("fatture", path)["forgotten"].startswith("Le fatture")
    assert memory.forget("inesistente", path)["status"] == "not_found"


@pytest.mark.parametrize("note", ["La password del wifi è pippo", "Carta 4111 1111 1111 1111", "PIN 1234"])
def test_secrets_are_never_remembered(tmp_path: Path, note: str) -> None:
    assert memory.remember(note, path=tmp_path / "m.md")["status"] == "error"
    assert not (tmp_path / "m.md").exists()


def test_reminders_survive_a_restart_and_are_said_once(tmp_path: Path) -> None:
    path = tmp_path / "r.json"
    reminders.add("Chiamare Marco", minutes=30, path=path)
    past = {"at": (datetime.now() - timedelta(minutes=1)).isoformat(timespec="seconds"), "text": "Bere acqua"}
    path.write_text(json.dumps([past, *json.loads(path.read_text(encoding="utf-8"))]), encoding="utf-8")
    assert [r["text"] for r in reminders.due(path)] == ["Bere acqua"] and reminders.due(path) == []
    assert reminders.cancel("Marco", path)["status"] == "ok" and reminders.listing(path) == []
    with pytest.raises(ValueError, match="past"):
        reminders.add("x", at="2020-01-01T10:00", path=path)


# ------------------------------------------------------------------ voice, model, screen


def test_voice_speed_and_automatic_model(tmp_path: Path) -> None:
    from backend.config import PRESET_VOICES, load_settings, save_settings

    env = tmp_path / ".env"
    assert load_settings(env).gemini_live_model == "auto" and load_settings(env).speech_speed == 1.0
    assert save_settings({"speech_speed": 1.25}, env).speech_speed == 1.25
    assert save_settings({"speech_speed": 9}, env).speech_speed == 1.6
    env.write_text("SPEECH_SPEED=veloce\n", encoding="utf-8")
    assert load_settings(env).speech_speed == 1.0
    samples = {f.stem for f in Path("static/voices").glob("*.wav")}
    assert samples == set(PRESET_VOICES) and PRESET_VOICES[0] == "Kore" and len(PRESET_VOICES) == 30


def test_missing_model_is_replaced_like_an_exhausted_one(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend import live_bridge

    errors = ["1008 None. models/gemini-live-1 is not found for API version v1beta", "1011 You exceeded your current quota"]
    assert all(live_bridge._MODEL_GONE_RE.search(e) for e in errors)
    assert not live_bridge._MODEL_GONE_RE.search("1008 session not found")
    bridge = LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456"))  # type: ignore[arg-type]
    assert bridge._model == live_bridge.FALLBACK_LIVE_MODELS[0]
    assert asyncio.run(bridge._switch_model()) and bridge._model == live_bridge.FALLBACK_LIVE_MODELS[1]


def test_screen_is_sent_when_it_changes_and_stops_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import Image

    frames = [Image.new("RGB", (640, 400), c) for c in ("white", "white", "black", "black", "black")]
    sent: list[bytes] = []

    class Page:
        async def send_bytes(self, data: bytes) -> None:
            sent.append(data)

    async def scenario() -> int:
        bridge = LiveBridgeSession(websocket=Page(), settings=AppSettings(gemini_api_key="dummy-key-123456"))  # type: ignore[arg-type]
        to_gemini: list[bytes] = []

        async def frame(_session: Any, jpeg: bytes) -> None:
            to_gemini.append(jpeg)

        monkeypatch.setattr(desktop, "grab_screen", lambda: frames.pop(0) if frames else None)
        monkeypatch.setattr(bridge, "_send_frame", frame)
        bridge.stream_screen(True, fps=2)
        monkeypatch.setattr(asyncio, "sleep", _quick(asyncio.sleep))
        for _ in range(200):
            if not frames:
                break
            await asyncio.sleep(0.01)
        bridge.stream_screen(False)
        assert bridge._screen_task is None and [d[0] for d in sent] == [2, 2]
        return len(to_gemini)

    assert asyncio.run(scenario()) == 2  # white, then black: identical frames are skipped


def _quick(real: Any) -> Any:
    return lambda seconds: real(min(seconds, 0.01))


def test_memory_can_be_edited_from_the_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from backend.main import create_app

    monkeypatch.setattr(memory, "MEMORY_FILE", tmp_path / "memory.md")
    client = TestClient(create_app(env_path=tmp_path / ".env"))
    assert client.post("/api/memory", json={"text": "Uso Outlook\n\n- Fatture in Documenti\n"}).json()["notes"] == ["Uso Outlook", "Fatture in Documenti"]
    assert client.get("/api/memory").json()["notes"][0] == "Uso Outlook"
    assert client.post("/api/open-folder", json={"what": "C:/Windows"}).status_code == 422


# ------------------------------------------------------------------ the right person, and knowing when to stop


def test_message_waits_when_the_name_fits_two_people(monkeypatch: pytest.MonkeyPatch) -> None:
    bridge = LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456", safety_mode="auto"))  # type: ignore[arg-type]
    monkeypatch.setattr(win32, "is_session_locked", lambda: False)
    monkeypatch.setattr(desktop, "grab_screen", lambda: None)
    monkeypatch.setattr(desktop, "capture_live_jpeg_bytes", lambda: None)
    browser_dom._page.update(url="https://web.whatsapp.com/", title="WhatsApp")
    sent: list[str] = []

    async def click(target: str, **_k: Any) -> dict[str, Any]:
        others = {"Mario Rossi": ["Mario Rossini"], "Mario Rossini": ["Mario Rossi"], "Lucia": []}[target]
        return {"status": "ok", "entry": target, "similar_entries": others}

    async def fill(target: str, value: str, *_a: Any, **_k: Any) -> dict[str, Any]:
        sent.append(value)
        return {"status": "ok", "matched": True}

    async def report(*_a: Any) -> None: ...

    monkeypatch.setattr(browser_dom, "dom_click", click)
    monkeypatch.setattr(browser_dom, "dom_fill", fill)

    def write_to(name: str) -> dict[str, Any]:
        asyncio.run(bridge._run_tool(None, "c", "dom_click", {"target": name}, report))
        args = {"target": "Scrivi un messaggio", "value": f"a {name}", "press_enter": True}
        return asyncio.run(bridge._run_tool(None, "f", "dom_fill", args, report))[1]

    bridge.tracker.user_said("Scrivi a Mario che arrivo tardi")
    assert write_to("Mario Rossi")["status"] == "ask_the_user" and sent == []
    bridge.tracker.assistant_said("Rossi o Rossini?")
    bridge.tracker.user_said("A Rossini")
    assert write_to("Mario Rossini")["status"] == "ok"
    bridge.tracker.turn_ended()
    bridge.tracker.user_said("Scrivi a Lucia ciao")
    assert write_to("Lucia")["status"] == "ok" and sent == ["a Mario Rossini", "a Lucia"]


def test_tool_that_keeps_failing_is_not_insisted_upon() -> None:
    from backend.verification import MAX_FAILURES, TaskTracker

    tracker = TaskTracker()
    tracker.user_said("A che ora apre il museo?")
    for i in range(MAX_FAILURES):
        assert tracker.refusal("web_search", {"query": str(i)}, acts=False) == ""
        tracker.outcome("web_search", True)
    assert "failed" in tracker.refusal("web_search", {"query": "altra"}, acts=False)
    tracker.turn_ended()
    tracker.user_said("Riprova")
    assert tracker.refusal("web_search", {"query": "altra"}, acts=False) == ""
