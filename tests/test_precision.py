"""Regression tests for click precision, safety, learning and live-session behaviour (no real input is sent)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from starlette.websockets import WebSocketDisconnect

from backend.config import AppSettings
from backend.live_bridge import LiveBridgeSession, build_live_config
from backend.main import create_app
from backend.prompts import SYSTEM_INSTRUCTIONS
from backend.tools import anchors, browser_dom, desktop, grounding, recorder, skills, som, uia, win32


@pytest.fixture(autouse=True)
def _unlocked_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite must give the same result on a locked PC."""
    monkeypatch.setattr(win32, "is_session_locked", lambda: False)


class FakeWS:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_text(self, data: str) -> None:
        self.sent.append(json.loads(data))

    async def send_bytes(self, _data: bytes) -> None:
        pass


class FakeSession:
    async def send_tool_response(self, *, function_responses: Any) -> None:
        pass


def make_bridge(mode: str = "smart") -> LiveBridgeSession:
    return LiveBridgeSession(FakeWS(), AppSettings(gemini_api_key="dummy-key-123456", safety_mode=mode))  # type: ignore[arg-type]


def control(name: str, x: int, y: int, kind: str = "Button", **extra: Any) -> dict[str, Any]:
    return {
        "name": name, "type": kind, "automation_id": "", "x_px": x, "y_px": y, "x_norm": 0, "y_norm": 0,
        "rect": [x - 20, y - 10, x + 20, y + 10], "interactive": True, "enabled": True, **extra,
    }  # fmt: skip


# ------------------------------------------------------------------ matching


@pytest.mark.parametrize("title", ["Operazioni di magazzino - Gestionale", "Knowledge base - Word", "Cooperativa Rossi"])
def test_ordinary_windows_are_not_browsers(title: str) -> None:
    assert win32.is_browser_title(title) is False


@pytest.mark.parametrize("title", ["LinkedIn - Google Chrome", "X - Personale - Microsoft​ Edge", "A — Mozilla Firefox"])
def test_browser_titles(title: str) -> None:
    assert win32.is_browser_title(title) is True


def test_text_matching_prefers_whole_words() -> None:
    assert desktop.text_match_score("Quantità:", "quantita") == 100
    assert desktop.text_match_score("Book", "OK") == 0
    assert desktop.text_match_score("Salva con nome", "Salva") > desktop.text_match_score("Risalvataggio", "Salva")


def test_identical_controls_are_reported_not_guessed(monkeypatch: pytest.MonkeyPatch) -> None:
    twins = [control("Elimina", 100, 100), control("Elimina", 100, 200)]
    monkeypatch.setattr(desktop, "_collect_uia_elements", lambda **kw: twins)
    res = desktop.desktop_find_element("Elimina")
    assert res["found"] is False and res["ambiguous"] is True and len(res["candidates"]) == 2

    # The same control exposed twice (list item + inner text) is one target
    monkeypatch.setattr(desktop, "_collect_uia_elements", lambda **kw: [twins[0], control("Elimina", 102, 101, "ListItem")])
    assert desktop.desktop_find_element("Elimina")["found"] is True


def test_hidden_desktop_icon_is_not_clicked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop, "_collect_uia_elements", lambda **kw: [])
    monkeypatch.setattr(desktop, "_collect_desktop_icons", lambda **kw: [control("Report", 50, 50, covered=True)])
    res = desktop.desktop_find_element("Report")
    assert res["found"] is False and "desktop_open_app_or_url" in res["message"]


def test_near_miss_snaps_to_closest_control(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (1920, 1080))
    monkeypatch.setattr(win32, "root_hwnd_at", lambda *_: 7)
    monkeypatch.setattr(uia, "element_at", lambda *_: control("", 0, 0, "Pane"))
    monkeypatch.setattr(uia, "collect_window", lambda *a, **k: [control("Salva", 300, 300), control("Esci", 400, 300)])
    near = desktop.snap_to_control(324, 304)
    assert (near["x_px"], near["y_px"], near["snapped"], near["label"]) == (300, 300, True, "Salva")
    far = desktop.snap_to_control(350, 400)
    assert (far["x_px"], far["y_px"], far["snapped"]) == (350, 400, False)


def test_screen_corners_never_trigger_the_failsafe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (1920, 1080))
    assert desktop._safe_px(0, 0) == (1, 1)
    assert desktop._safe_px(5000, 5000) == (1918, 1078)


def test_small_local_change_is_detected() -> None:
    before = Image.new("RGB", (1920, 1080), "white")
    after = before.copy()
    after.paste((0, 0, 0), (500, 500, 512, 512))  # a checkbox tick
    global_pct = desktop.compute_diff_pct(desktop._thumb(before), desktop._thumb(after))
    assert global_pct < 0.12
    assert desktop._changed(global_pct, desktop.local_diff_pct(before, after, (506, 506))) is True


def test_nameless_field_gets_its_caption() -> None:
    texts = [{"name": "Quantità:", "rect": (20, 50, 90, 70)}, {"name": "Totale", "rect": (20, 90, 90, 110)}]
    assert uia.infer_label((110, 48, 270, 70), texts) == "Quantità"


# ------------------------------------------------------------------ marks


def test_stale_mark_is_refused_and_moved_mark_is_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (1920, 1080))
    monkeypatch.setattr(win32, "window_rect", lambda _h: (0, 0, 800, 600))
    monkeypatch.setattr(win32, "window_gone", lambda _h: False)
    monkeypatch.setattr(win32, "foreground_hwnd", lambda: 7)
    monkeypatch.setattr(uia, "element_at", lambda *_: control("Altro", 0, 0))
    som.register_marks([control("Salva", 100, 100, hwnd=7)])

    monkeypatch.setattr(uia, "collect_window", lambda *a, **k: [control("Salva", 100, 340)])
    assert som.resolve_mark(1)["element"]["y_px"] == 340
    monkeypatch.setattr(uia, "collect_window", lambda *a, **k: [control("Annulla", 100, 100)])
    assert som.resolve_mark(1)["status"] == "stale"


# ------------------------------------------------------------------ vision


def _vision(monkeypatch: pytest.MonkeyPatch, answers: list[dict[str, Any]]) -> dict[str, Any]:
    pending = list(answers)
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (1920, 1080))
    monkeypatch.setattr(desktop, "grab_screen", lambda: Image.new("RGB", (1920, 1080)))
    monkeypatch.setattr(win32, "taskbar_rect", lambda: (0, 1020, 1920, 1080))
    monkeypatch.setattr(grounding, "_get_client", lambda *_a, **_k: None)
    monkeypatch.setattr(grounding, "_call_box_model", lambda *a, **k: pending.pop(0))
    return grounding.locate_target_on_screen("pulsante Salva", "key")


def hit(*box: int) -> dict[str, Any]:
    return {"found": True, "label": "x", "box_2d": list(box), "confidence": 0.9}


def test_vision_refines_and_confirms_large_corrections(monkeypatch: pytest.MonkeyPatch) -> None:
    res = _vision(monkeypatch, [hit(490, 490, 510, 510), hit(490, 490, 510, 510)])
    assert res["zoom_refined"] and abs(res["x_px"] - 960) <= 2 and abs(res["y_px"] - 540) <= 2
    # The zoom answers far from the first estimate: a third look must confirm it
    res = _vision(monkeypatch, [hit(490, 490, 510, 510), hit(490, 890, 510, 910), hit(490, 490, 510, 510)])
    assert res["found"] and res["x_px"] > 1100
    res = _vision(monkeypatch, [hit(490, 490, 510, 510), {"found": False}, {"found": False}])
    assert res["found"] is False


def test_vision_never_clicks_empty_box_or_taskbar(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _vision(monkeypatch, [hit(0, 0, 0, 0)])["found"] is False
    on_bar = _vision(monkeypatch, [hit(970, 495, 990, 505), hit(920, 490, 940, 510)])
    assert on_bar["found"] is False and "taskbar" in on_bar["message"]
    assert grounding._is_taskbar_target("pulsante Get started") is False
    assert grounding._is_taskbar_target("menu Start") is True


def test_vision_fails_over_to_another_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grounding, "_resting_until", {})
    calls: list[str] = []

    class QuotaError(Exception):
        code = 429

    def generate_content(*, model: str, **_k: Any) -> Any:
        calls.append(model)
        if len(calls) == 1:
            raise QuotaError()
        return SimpleNamespace(text="{}")

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    assert grounding._generate(client, "main-model", [], None) == "{}"  # type: ignore[arg-type]
    grounding._generate(client, "main-model", [], None)  # type: ignore[arg-type]
    assert calls[0] == "main-model" and "main-model" not in calls[1:]


def test_slow_model_is_overtaken_by_a_faster_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grounding, "_resting_until", {})

    def generate_content(*, model: str, **_k: Any) -> Any:
        if model == "main-model":
            time.sleep(0.6)
        return SimpleNamespace(text=model)

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    started = time.perf_counter()
    answer = grounding._generate(client, "main-model", [], None, hedge_after=0.05)  # type: ignore[arg-type]
    assert answer == grounding.FALLBACK_MODELS[0] and time.perf_counter() - started < 0.4


def test_row_text_and_far_icon_are_shown_side_by_side(monkeypatch: pytest.MonkeyPatch) -> None:
    source = Image.new("RGB", (1920, 1200))
    look = grounding._RowLook.build(source, 1428, {**hit(290, 740, 300, 748), "row_text_box_2d": [290, 10, 300, 44]})
    assert look is not None
    # The answer points at the middle of the right-hand part: it must map back to the icon column and row height
    centre = (look.text_width + look.GAP + 120) / look.image.width * 1000
    monkeypatch.setattr(grounding, "_call_box_model", lambda *a, **k: hit(490, round(centre) - 5, 510, round(centre) + 5))
    x, y = look.locate(None, "m", "icona") or (0, 0)  # type: ignore[arg-type]
    assert abs(x - 1428) <= 2 and abs(y - 354) <= 2
    # Text and element on different rows: refuse instead of acting on the wrong record
    wrong_row = {**hit(490, round(centre) - 5, 510, round(centre) + 5), "row_text_box_2d": [310, 10, 340, 200]}
    monkeypatch.setattr(grounding, "_call_box_model", lambda *a, **k: wrong_row)
    assert look.locate(None, "m", "icona") is None  # type: ignore[arg-type]
    # An answer on the text side is not the target
    monkeypatch.setattr(grounding, "_call_box_model", lambda *a, **k: hit(490, 10, 510, 40))
    assert look.locate(None, "m", "icona") is None  # type: ignore[arg-type]


# ------------------------------------------------------------------ anchors


def test_anchor_picks_nearest_twin_and_keeps_edge_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rng = np.random.default_rng(1)
    screen = np.full((600, 800, 3), 200, dtype=np.uint8)
    patch = rng.integers(0, 255, (40, 40, 3), dtype=np.uint8)
    for top in (100, 300, 500):
        screen[top : top + 40, 0:40] = patch
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (800, 600))
    monkeypatch.setattr(anchors, "_grab_rgb", lambda: screen)
    nx, ny = desktop.screen_to_norm(8, 320)
    anchors.anchor_save("Però riga 2", nx, ny, radius_px=30, anchors_dir=tmp_path)
    loc = anchors.anchor_locate("però riga 2", anchors_dir=tmp_path)
    assert loc["found"] and abs(loc["x_px"] - 8) <= 1 and abs(loc["y_px"] - 320) <= 1

    with pytest.raises(ValueError):
        anchors.anchor_save("vuoto", 900, 500, anchors_dir=tmp_path)


# ------------------------------------------------------------------ safety


def test_smart_mode_asks_for_the_right_things() -> None:
    ask = make_bridge("smart").requires_approval
    assert ask("desktop_type_text", {"text": "please send me the invoice"}) is False
    assert ask("desktop_click_element", {"name": "Display"}) is False
    assert ask("desktop_click", {"x": 1, "y": 1}, {"label": "Elimina"}) is True
    assert ask("desktop_press_hotkey", {"keys": ["alt", "F4"]}) is True
    assert ask("desktop_press_hotkey", {"keys": ["ctrl", "c"]}) is False

    browser_dom._remember({"doc": "a", "elements": [{"id": 3, "label": "Elimina", "type": ""}, {"id": 4, "label": "Apri"}]})
    som.register_marks([control("Conferma ordine", 10, 10)])
    assert ask("dom_click", {"target": "3"}) is True
    assert ask("dom_click", {"target": "4"}) is False
    assert ask("dom_click", {"target": "99"}) is True  # unknown id: do not assume it is harmless
    assert ask("desktop_run_sequence", {"steps": [{"action": "click_mark", "mark_id": 1}]}) is True
    assert ask("desktop_run_sequence", {"steps": [{"action": "dom_fill", "target": "Qta", "value": "send"}]}) is False


def test_foreign_websites_cannot_drive_the_pc(tmp_path: Path) -> None:
    client = TestClient(create_app(env_path=tmp_path / ".env", skills_dir=tmp_path / "skills"))
    evil = {"origin": "https://evil.example"}
    for path in ("/ws/live", "/ws/extension"):
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(path, headers=evil) as ws:
            ws.receive_text()
    assert client.post("/api/config", json={"safety_mode": "auto"}, headers=evil).status_code == 403
    assert client.get("/api/skills", headers={"host": "rebind.example"}).status_code == 403
    assert client.get("/api/skills", headers={"origin": "http://127.0.0.1:8765"}).status_code == 200
    with client.websocket_connect("/ws/extension", headers={"origin": "chrome-extension://abc"}) as ws:
        ws.send_text('{"type":"ping"}')
        assert json.loads(ws.receive_text())["type"] == "pong"


# ------------------------------------------------------------------ live session


def test_parallel_ui_calls_run_one_at_a_time_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        bridge = make_bridge("auto")
        running = 0
        log: list[str] = []

        async def dispatch(_cid: str, _name: str, args: dict[str, Any], **_k: Any) -> dict[str, Any]:
            nonlocal running
            running += 1
            assert running == 1
            await asyncio.sleep(0.01)
            running -= 1
            log.append(args["target"])
            return {"status": "ok"}

        monkeypatch.setattr(bridge, "_dispatch_tool", dispatch)
        monkeypatch.setattr(desktop, "capture_live_jpeg_bytes", lambda: None)
        calls = [SimpleNamespace(id=f"c{i}", name="dom_click", args={"target": f"t{i}"}) for i in range(5)]
        bridge._spawn_tool_calls(FakeSession(), calls)
        await asyncio.gather(*list(bridge.active_tool_tasks.values()))
        assert log == [f"t{i}" for i in range(5)] and not bridge.active_tool_tasks

    asyncio.run(scenario())


def test_opening_an_already_open_window_focuses_it(monkeypatch: pytest.MonkeyPatch) -> None:
    window = {"hwnd": 7, "title": "Operazioni ZZTEST", "is_active": False, "minimized": False, "rect": [0, 0, 9, 9]}
    monkeypatch.setattr(win32, "app_windows", lambda: [window])
    monkeypatch.setattr(win32, "is_console_window", lambda _h: False)
    monkeypatch.setattr(win32, "force_foreground", lambda _h: True)
    assert desktop.desktop_open_app_or_url("Operazioni ZZTEST")["verified_active"] is True


def test_locked_pc_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(win32, "is_session_locked", lambda: True)
    call = SimpleNamespace(id="c", name="desktop_click", args={"x": 1, "y": 1})
    result = asyncio.run(make_bridge("auto").execute_tool_call(FakeSession(), call))
    assert "locked" in result["error"]


def test_guard_reason_reaches_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    async def scenario() -> None:
        bridge = make_bridge("auto")
        monkeypatch.setattr(desktop, "ensure_target_foreground", lambda: 0)
        monkeypatch.setattr(desktop, "desktop_find_element", lambda *a: {"found": False, "message": "Blocked: titlebar"})
        call = SimpleNamespace(id="c", name="desktop_click_element", args={"name": "Chiudi"})
        assert (await bridge.execute_tool_call(FakeSession(), call))["message"] == "Blocked: titlebar"

    asyncio.run(scenario())


def test_dropped_connection_resumes_the_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    handles: list[Any] = []

    class LiveSession(FakeSession):
        def __init__(self, number: int) -> None:
            self.number = number

        async def receive(self) -> Any:
            if self.number == 1:
                yield SimpleNamespace(session_resumption_update=SimpleNamespace(resumable=True, new_handle="h1"))
                raise ConnectionError("dropped")
            await asyncio.sleep(30)
            yield None

    class Connection:
        def __init__(self, config: Any) -> None:
            handles.append(config.session_resumption.handle)

        async def __aenter__(self) -> LiveSession:
            return LiveSession(len(handles))

        async def __aexit__(self, *_a: Any) -> None:
            pass

    class BrowserWS(FakeWS):
        async def receive(self) -> dict[str, Any]:
            while len(handles) < 2:
                await asyncio.sleep(0.01)
            await asyncio.sleep(0.05)
            return {"type": "websocket.disconnect"}

    fake = SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=lambda model, config: Connection(config))))
    monkeypatch.setattr("backend.live_bridge.genai.Client", lambda **_k: fake)
    ws = BrowserWS()
    bridge = LiveBridgeSession(ws, AppSettings(gemini_api_key="dummy-key-123456"))  # type: ignore[arg-type]
    asyncio.run(asyncio.wait_for(bridge.run(), 5))
    assert handles == [None, "h1"]
    assert [m["type"] for m in ws.sent] == ["ready", "resumed"]


def test_exhausted_quota_moves_to_another_model(monkeypatch: pytest.MonkeyPatch) -> None:
    models: list[str] = []

    class Connection:
        async def __aenter__(self) -> Any:
            if len(models) == 1:
                raise ConnectionError("1011 None. You exceeded your current quota")
            return self

        async def __aexit__(self, *_a: Any) -> None:
            pass

        async def receive(self) -> Any:
            await asyncio.sleep(30)
            yield None

    class BrowserWS(FakeWS):
        async def receive(self) -> dict[str, Any]:
            await asyncio.sleep(0.05)
            return {"type": "websocket.disconnect"}

    def connect(model: str, config: Any) -> Connection:
        models.append(model)
        return Connection()

    fake = SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=connect)))
    monkeypatch.setattr("backend.live_bridge.genai.Client", lambda **_k: fake)
    ws = BrowserWS()
    bridge = LiveBridgeSession(ws, AppSettings(gemini_api_key="dummy-key-123456", gemini_live_model="main"))  # type: ignore[arg-type]
    asyncio.run(asyncio.wait_for(bridge.run(), 5))
    assert models[0] == "main" and models[1] != "main"
    assert [m["type"] for m in ws.sent] == ["model_switched", "ready"]


def test_live_config_keeps_long_sessions_alive() -> None:
    cfg = build_live_config(AppSettings(gemini_api_key="k"), "handle-1")
    assert cfg.context_window_compression is not None
    assert cfg.session_resumption is not None and cfg.session_resumption.handle == "handle-1"


def test_prompts_do_not_teach_filler_openings() -> None:
    for text in SYSTEM_INSTRUCTIONS.values():
        assert "{skills_index}" in text
        assert not any(word in text.lower() for word in ("certamente", "certainly", "of course"))


# ------------------------------------------------------------------ skills & learning


def test_skill_names_rename_and_no_overwrite(tmp_path: Path) -> None:
    first = skills.skill_save("Registra quantità", "d", "# A", skills_dir=tmp_path)
    assert first["slug"] == "registra-quantita"
    second = skills.skill_save("Registra quantità", "d", "# B", skills_dir=tmp_path, keep_existing=True)
    assert second["slug"] != first["slug"] and "# A" in skills.skill_read(first["slug"], tmp_path)["body"]
    skills.skill_save("Carico merce", "d", "# A", skills_dir=tmp_path, previous_slug=first["slug"])
    assert {s["slug"] for s in skills.skill_list(tmp_path)} == {"carico-merce", second["slug"]}
    assert skills.skill_read("carico della merce", tmp_path)["slug"] == "carico-merce"
    with pytest.raises(ValueError):
        skills.skill_save("Vuota", "d", "  ", skills_dir=tmp_path)


def test_frontmatter_survives_dashes_in_description(tmp_path: Path) -> None:
    skills.skill_save("Export", "da A --- a B", "# Titolo\n\n---\n\nfine", skills_dir=tmp_path)
    read = skills.skill_read("export", tmp_path)
    assert read["description"] == "da A --- a B" and read["body"].endswith("fine")


def test_second_start_does_not_freeze_the_server() -> None:
    rec = recorder.SkillRecorder()
    rec._running = True
    out: list[dict[str, Any]] = []
    worker = threading.Thread(target=lambda: out.append(rec.start("x")), daemon=True)
    worker.start()
    worker.join(2)
    assert out and out[0]["status"] == "already_recording"


def test_plain_typing_is_never_logged() -> None:
    assert recorder._shortcut(ord("A"), []) is None
    assert recorder._shortcut(ord("A"), ["shift"]) is None
    assert recorder._shortcut(ord("S"), ["ctrl"]) == ["ctrl", "s"]
    assert recorder._shortcut(0x0D, []) == ["enter"]
    assert recorder.SkillRecorder._is_text_field({"type": "Edit", "password": True}) is False


def test_recording_survives_a_failed_synthesis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = create_app(env_path=tmp_path / ".env", skills_dir=tmp_path / "skills")
    client = TestClient(app)
    event = {
        "n": 1, "t": 0.5, "action": "click_left", "window": "ERP", "element_name": "Salva",
        "element_type": "Button", "x_norm": 1, "y_norm": 2,
    }  # fmt: skip
    recording = {"goal": "Salvare", "events": [event], "keyframes": []}

    def quota_error(*_a: Any, **_k: Any) -> str:
        raise RuntimeError("quota")

    monkeypatch.setattr(app.state.skill_recorder, "stop", lambda: recording)
    monkeypatch.setattr(recorder, "synthesize_skill_from_recording", quota_error)
    data = client.post("/api/skills/record/stop", json={"goal": "Salvare"}).json()
    assert "Click 'Salva'" in data["content"] and "quota" in data["warning"] and data["skill"]["slug"] == "salvare"

    monkeypatch.setattr(app.state.skill_recorder, "stop", lambda: {**recording, "events": []})
    assert client.post("/api/skills/record/stop", json={}).status_code == 422


def test_scroll_direction_is_a_word_and_the_answer_names_the_edge(monkeypatch: pytest.MonkeyPatch) -> None:
    wheel: list[int] = []
    changed = {"screen_changed": True}
    monkeypatch.setattr(desktop.pyautogui, "scroll", wheel.append)
    monkeypatch.setattr(desktop.pyautogui, "moveTo", lambda *_a: None)
    monkeypatch.setattr(desktop, "grab_screen", lambda: None)
    monkeypatch.setattr(desktop, "_build_verification", lambda *_a, **_k: dict(changed))
    monkeypatch.setattr(desktop, "desktop_read_screen", lambda: {"lines": ["Post"]})
    down = desktop.desktop_scroll("down", x=500, y=500)
    assert down["moved"] is True and down["now_visible"] == ["Post"] and wheel[-1] < 0
    desktop.desktop_scroll("up", "little", 500, 500)
    assert 0 < wheel[-1] < 840
    changed["screen_changed"] = False
    assert "already the top" in desktop.desktop_scroll("up", "page", 500, 500)["note"]
    with pytest.raises(ValueError):
        desktop.desktop_scroll("1000", "page", 500, 500)


def test_scroll_until_a_text_appears(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = [["Menu Post"], ["Menu Post", "Esperienza"], ["Menu Post", "Poster e stampe"], ["Menu Post", "Attività"], ["Fine"]]
    at = [0]

    def scroll(*_a: Any) -> dict[str, Any]:
        moved = at[0] < len(pages) - 1
        at[0] += moved
        return {"moved": moved, "now_visible": pages[at[0]]}

    monkeypatch.setattr(desktop, "desktop_read_screen", lambda: {"lines": pages[0]})
    monkeypatch.setattr(desktop, "desktop_scroll", scroll)
    bridge = LiveBridgeSession(websocket=None, settings=AppSettings(gemini_api_key="dummy-key-123456"))  # type: ignore[arg-type]
    found = asyncio.run(bridge._scroll_until({"until_text": "Post|Attività"}))
    assert found["found_line"] == "Attività" and found["screens"] == 3
    assert asyncio.run(bridge._scroll_until({"until_text": "Lingue"}))["found"] is False


def test_lock_request_uses_the_windows_function(monkeypatch: pytest.MonkeyPatch) -> None:
    pressed: list[Any] = []
    monkeypatch.setattr(desktop.pyautogui, "hotkey", lambda *keys: pressed.append(keys))
    monkeypatch.setattr(win32, "lock_workstation", lambda: True)
    result = desktop.desktop_press_hotkey(["windows", "L"])
    assert result["status"] == "ok" and result["verified"] is True and pressed == []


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
