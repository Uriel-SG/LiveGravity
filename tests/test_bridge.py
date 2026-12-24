from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.config import AppSettings, load_settings, mask_api_key, save_settings
from backend.live_bridge import LiveBridgeSession, build_live_config, build_tool_declarations
from backend.main import create_app
from backend.tools import anchors, desktop, grounding, shell, skills, som
from backend.tools.antigravity import AntigravityRunner


@pytest.fixture(autouse=True)
def _unlocked_desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite must give the same result on a locked PC and must not move the focus."""
    monkeypatch.setattr("backend.tools.win32.is_session_locked", lambda: False)
    monkeypatch.setattr("backend.tools.desktop.ensure_target_foreground", lambda: 0)
    monkeypatch.setattr("backend.tools.win32.target_hwnd", lambda: 0)  # whatever window the developer has in front


async def _asked(bridge: LiveBridgeSession, call_id: str) -> None:
    for _ in range(1500):  # the first look at the screen is slow on a rented Mac
        if call_id in bridge.pending_approvals:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"{call_id}: approval never requested")


def test_mask_api_key() -> None:
    assert mask_api_key("") == ""
    assert mask_api_key("short") == "****"
    assert mask_api_key("TESTKEY_ABCDEF12345678") == "TEST...5678"


def test_load_and_save_settings_roundtrip(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    save_settings(
        {
            "gemini_api_key": "TESTKEY_1234567890",
            "gemini_live_model": "gemini-live-1",
            "gemini_voice": "Puck",
            "safety_mode": "auto",
            "agy_workspace": str(tmp_path),
        },
        env_file,
    )
    loaded = load_settings(env_file)
    assert loaded.gemini_api_key == "TESTKEY_1234567890"
    assert loaded.gemini_voice == "Puck"
    assert loaded.safety_mode == "auto"

    # Blank key must not wipe existing key
    save_settings({"gemini_api_key": "", "safety_mode": "confirm"}, env_file)
    reloaded = load_settings(env_file)
    assert reloaded.gemini_api_key == "TESTKEY_1234567890"
    assert reloaded.safety_mode == "confirm"


def test_norm_to_screen_clamping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (1920, 1080))
    assert desktop.norm_to_screen(0, 0) == (0, 0)
    assert desktop.norm_to_screen(1000, 1000) == (1919, 1079)
    assert desktop.norm_to_screen(-50, 1500) == (0, 1079)
    assert desktop.norm_to_screen(500, 500) == (960, 540)


def test_desktop_hotkey_and_click_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[tuple[str, tuple]] = []
    monkeypatch.setattr(desktop.pyautogui, "hotkey", lambda *args: called.append(("hotkey", args)))
    monkeypatch.setattr(desktop.pyautogui, "press", lambda key: called.append(("press", (key,))))
    monkeypatch.setattr(desktop.pyautogui, "moveTo", lambda *a, **k: None)
    monkeypatch.setattr(desktop.pyautogui, "click", lambda *a, **k: None)
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (1920, 1080))

    res = desktop.desktop_press_hotkey(["CONTROL", "Escape"])
    assert res["keys"] == ["ctrl", "esc"]
    assert called[0] == ("hotkey", ("ctrl", "esc"))

    with pytest.raises(ValueError):
        desktop.desktop_press_hotkey(["not_a_real_key_xyz"])

    with pytest.raises(ValueError):
        desktop.desktop_click(100, 100, button="banana")

    with pytest.raises(ValueError):
        desktop.desktop_click(100, 100, clicks=5)


def test_antigravity_build_command_and_ndjson(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runner = AntigravityRunner(default_workspace=str(tmp_path))
    monkeypatch.setattr(runner, "agy_path", lambda: r"C:\fake\agy.exe")
    runner.last_conversation_id = "conv-123"

    cmd = runner.build_command("List files", continue_conversation=True, auto_approve=True)
    assert cmd[0] == r"C:\fake\agy.exe"
    assert "-p" in cmd and "List files" in cmd
    assert "--output-format" in cmd and "stream-json" in cmd
    assert "--add-dir" in cmd and str(tmp_path) in cmd
    assert "--conversation" in cmd and "conv-123" in cmd
    assert "--dangerously-skip-permissions" in cmd

    assert AntigravityRunner.parse_ndjson_line('{"conversation_id":"abc","text":"hi"}') == {
        "conversation_id": "abc",
        "text": "hi",
    }
    assert AntigravityRunner.parse_ndjson_line("plain log line") == {"type": "log", "text": "plain log line"}
    assert AntigravityRunner.parse_ndjson_line("   ") is None


def test_live_config_and_tool_declarations() -> None:
    decls = build_tool_declarations()
    names = {d.name for d in decls}
    assert "desktop_click" in names
    assert "desktop_list_elements" in names
    assert "desktop_click_element" in names
    assert "desktop_locate_and_click" in names
    assert "desktop_list_windows" in names
    assert "desktop_focus_window" in names
    assert "desktop_close_window" in names
    assert "browser_navigate" in names
    assert "desktop_verify_screen" in names
    assert "shell_run" in names
    assert "skill_list" in names
    assert "skill_read" in names
    assert "skill_save" in names
    assert "dom_list_elements" in names
    assert "dom_click" in names
    assert "dom_fill" in names
    assert "dom_list_tabs" in names
    assert "dom_switch_tab" in names
    assert "desktop_som_snapshot" in names
    assert "desktop_click_mark" in names
    assert "anchor_click" in names
    assert "desktop_run_sequence" in names
    assert "desktop_type_text" in names
    assert "antigravity_run_task" in names
    cfg = build_live_config(AppSettings(gemini_api_key="dummy-key-123456", gemini_voice="Kore"))
    assert cfg.response_modalities == ["AUDIO"]
    assert cfg.tools is not None and len(cfg.tools) == 1


def test_box_2d_center_and_uia_scoring(monkeypatch: pytest.MonkeyPatch) -> None:
    # box_2d is strictly [ymin, xmin, ymax, xmax]
    cx, cy = grounding.parse_box_2d_center([100, 200, 300, 600])
    assert (cx, cy) == (400, 200)

    # Out-of-bounds clamping
    assert grounding.parse_box_2d_center([-20, 900, 20, 1200]) == (950, 10)

    exact = {"name": "Salva", "type": "Button", "automation_id": "", "interactive": True}
    partial = {"name": "Salva con nome", "type": "MenuItem", "automation_id": "", "interactive": True}
    assert desktop.score_uia_match(exact, "salva") > desktop.score_uia_match(partial, "salva")

    clicked: list[tuple[int, int]] = []
    monkeypatch.setattr(desktop, "_collect_uia_elements", lambda **kwargs: [
        {"name": "Salva", "type": "Button", "automation_id": "btnSave", "x_px": 512, "y_px": 240, "x_norm": 267, "y_norm": 200, "rect": [480, 220, 544, 260], "interactive": True}
    ])
    monkeypatch.setattr(desktop, "desktop_click_px", lambda px, py, **kw: (clicked.append((px, py)) or {"status": "ok", "x_px": px, "y_px": py}))

    res = desktop.desktop_click_element("Salva")
    assert res["status"] == "ok"
    assert res["method"] == "uia"
    assert clicked == [(512, 240)]


def test_approval_includes_preview_and_uses_preresolved_px(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _run() -> None:
        sent_ws: list[dict] = []
        clicked: list[tuple[int, int]] = []

        class FakeWS:
            async def send_text(self, data: str) -> None:
                import json

                sent_ws.append(json.loads(data))

            async def send_bytes(self, data: bytes) -> None:
                pass

        class FakeSession:
            async def send_tool_response(self, *, function_responses) -> None:
                pass

        monkeypatch.setattr(desktop, "desktop_find_element", lambda *a, **kw: {
            "found": True,
            "element": {"name": "Invia", "type": "Button", "x_px": 700, "y_px": 450, "x_norm": 365, "y_norm": 375},
        })
        monkeypatch.setattr(desktop, "capture_target_preview_b64", lambda px, py: f"data:image/jpeg;base64,FAKE_{px}_{py}")
        monkeypatch.setattr(desktop, "desktop_click_px", lambda px, py, *a, **kw: (clicked.append((px, py)) or {"status": "ok", "x_px": px, "y_px": py}))

        settings = AppSettings(gemini_api_key="dummy-key-123456", safety_mode="confirm")
        bridge = LiveBridgeSession(websocket=FakeWS(), settings=settings)  # type: ignore[arg-type]

        call = SimpleNamespace(id="c-uia", name="desktop_click_element", args={"name": "Invia"})
        task = asyncio.create_task(bridge.execute_tool_call(FakeSession(), call))
        await _asked(bridge, "c-uia")

        req = next(m for m in sent_ws if m.get("type") == "approval_request")
        assert req["preview_image"] == "data:image/jpeg;base64,FAKE_700_450"
        assert req["resolved"]["method"] == "uia"
        assert bridge.resolve_approval("c-uia", True) is True

        res = await task
        assert res["status"] == "ok"
        assert clicked == [(700, 450)]

    asyncio.run(_run())


def test_approval_gate_reject_and_approve(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(desktop, "capture_target_preview_b64", lambda px, py: "")

    async def _run() -> None:
        sent_ws: list[dict] = []
        sent_tool: list[dict] = []

        class FakeWS:
            async def send_text(self, data: str) -> None:
                import json

                sent_ws.append(json.loads(data))

            async def send_bytes(self, data: bytes) -> None:
                pass

        class FakeSession:
            async def send_tool_response(self, *, function_responses) -> None:
                sent_tool.append(function_responses[0].response)

        settings = AppSettings(gemini_api_key="dummy-key-123456", safety_mode="confirm")
        bridge = LiveBridgeSession(websocket=FakeWS(), settings=settings)  # type: ignore[arg-type]

        call_reject = SimpleNamespace(id="c-1", name="desktop_click", args={"x": 100, "y": 200})
        task = asyncio.create_task(bridge.execute_tool_call(FakeSession(), call_reject))
        await _asked(bridge, "c-1")
        assert bridge.resolve_approval("c-1", False) is True
        res = await task
        assert res["status"] == "rejected_by_user"
        assert sent_tool[-1]["status"] == "rejected_by_user"

        # Emergency stop cancels pending approval
        bridge.tracker.user_said("Riprova")
        call_stop = SimpleNamespace(id="c-2", name="desktop_click", args={"x": 50, "y": 50})
        task2 = asyncio.create_task(bridge.execute_tool_call(FakeSession(), call_stop))
        await _asked(bridge, "c-2")
        await bridge.emergency_stop()
        res2 = await task2
        assert res2["status"] == "rejected_by_user"

    asyncio.run(_run())


def test_fastapi_routes(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    app = create_app(env_path=env_file)
    client = TestClient(app)

    r_idx = client.get("/")
    assert r_idx.status_code == 200
    assert "LiveGravity" in r_idx.text

    r_save = client.post(
        "/api/config",
        json={"gemini_api_key": "TESTKEY_SuperSecret9876", "safety_mode": "confirm", "language": "it"},
    )
    assert r_save.status_code == 200
    data = r_save.json()
    assert data["has_api_key"] is True
    assert data["api_key_masked"] == "TEST...9876"
    assert data["language"] == "it"
    assert "TESTKEY_SuperSecret9876" not in r_save.text

    r_status = client.get("/api/status")
    assert r_status.status_code == 200
    assert "TESTKEY_SuperSecret9876" not in r_status.text

    r_desk = client.post("/api/desktop/test-info")
    assert r_desk.status_code == 200
    desk_data = r_desk.json()
    assert "width" in desk_data and "height" in desk_data

    r_stop = client.post("/api/emergency-stop")
    assert r_stop.status_code == 200
    assert r_stop.json()["status"] == "ok"

    # PWA routes
    assert client.get("/manifest.webmanifest").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/static/icon-192.png").status_code == 200
    assert client.get("/static/icon-512.png").status_code == 200


def test_titlebar_close_guard_and_scroll_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import Image

    # Identical thumbs -> 0.0% diff; different thumbs -> > 0% diff
    black = Image.new("L", (320, 200), 0)
    white = Image.new("L", (320, 200), 255)
    assert desktop.compute_diff_pct(black, black) == 0.0
    assert desktop.compute_diff_pct(black, white) == 100.0

    # Scroll warning when screen didn't move and focus is trapped in Edit control
    monkeypatch.setattr(desktop, "capture_screen_thumb", lambda: black)
    monkeypatch.setattr(desktop, "get_active_window_title", lambda: "LinkedIn - Chrome")
    monkeypatch.setattr(desktop, "get_focused_control_info", lambda: {"name": "Search", "type": "Edit"})
    ver = desktop._build_verification("scroll", "LinkedIn - Chrome", black, settle_sec=0)
    assert ver["screen_changed"] is False
    assert "did NOT scroll" in ver["warning"]
    assert "Search" in ver["warning"]

    # Titlebar Close button must be blocked by default to avoid closing whole browser
    monkeypatch.setattr(
        desktop,
        "_collect_uia_elements",
        lambda **kw: [
            {
                "name": "Chiudi",
                "type": "Button",
                "automation_id": "Close",
                "x_px": 1900,
                "y_px": 15,
                "x_norm": 990,
                "y_norm": 12,
                "rect": [1880, 0, 1920, 32],
                "interactive": True,
                "in_titlebar": True,
            }
        ],
    )
    monkeypatch.setattr(desktop, "_collect_desktop_icons", lambda **kw: [])
    monkeypatch.setattr(desktop, "_collect_taskbar_elements", lambda **kw: [])

    blocked = desktop.desktop_find_element("Chiudi")
    assert blocked["found"] is False
    assert blocked["blocked_titlebar_close"] is True

    allowed = desktop.desktop_find_element("Chiudi", allow_window_close=True)
    assert allowed["found"] is True

    # Browser Chrome Guard: searching "Cerca" must NOT click Chrome's Address/Search bar
    monkeypatch.setattr(
        desktop,
        "_collect_uia_elements",
        lambda **kw: [
            {
                "name": "Barra degli indirizzi e di ricerca",
                "type": "Edit",
                "automation_id": "",
                "x_px": 500,
                "y_px": 62,
                "x_norm": 260,
                "y_norm": 52,
                "rect": [180, 48, 900, 76],
                "interactive": True,
                "in_titlebar": False,
                "in_browser_chrome": True,
            }
        ],
    )
    blocked_omni = desktop.desktop_find_element("Cerca")
    assert blocked_omni["found"] is False
    assert blocked_omni["blocked_browser_chrome"] is True

    # Click verification flags WRONG TARGET (omnibox) and NAVIGATION DRIFT (bookmark click)
    monkeypatch.setattr(desktop, "capture_screen_thumb", lambda: white)
    monkeypatch.setattr(desktop, "get_active_window_title", lambda: "GitHub - Google Chrome")
    monkeypatch.setattr(
        desktop,
        "get_focused_control_info",
        lambda: {"name": "Barra degli indirizzi e di ricerca", "type": "Edit"},
    )
    v_click = desktop._build_verification("click", "LinkedIn - Google Chrome", black, settle_sec=0)
    assert "WRONG TARGET" in v_click["warning"]
    assert "NAVIGATION DRIFT" in v_click["warning"]


def test_shell_run_and_skills_crud(tmp_path: Path) -> None:
    res = asyncio.run(shell.shell_run("echo LIVEGRAVITY_SHELL_OK"))
    assert res["status"] == "ok"
    assert "LIVEGRAVITY_SHELL_OK" in res["stdout"]

    skills_dir = tmp_path / "skills"
    saved = skills.skill_save(
        name="Weekly Export",
        description="Exports weekly CSV report",
        content="# Weekly Export\n1. Open app\n2. Click Export",
        mode="hybrid",
        skills_dir=skills_dir,
    )
    assert saved["slug"] == "weekly-export"
    assert len(skills.skill_list(skills_dir)) == 1

    read = skills.skill_read("weekly-export", skills_dir)
    assert read["found"] is True
    assert "Click Export" in read["body"]

    app = create_app(env_path=tmp_path / ".env", skills_dir=skills_dir)
    client = TestClient(app)
    assert client.get("/api/skills").status_code == 200
    assert client.get("/api/skills/weekly-export").status_code == 200
    assert client.delete("/api/skills/weekly-export").json()["status"] == "deleted"
    assert skills.skill_list(skills_dir) == []


def test_smart_safety_visual_anchor_and_som(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import cv2
    import numpy as np

    # 1. Smart selective safety mode
    class DummyWS:
        async def send_text(self, _d: str) -> None:
            pass
        async def send_bytes(self, _d: bytes) -> None:
            pass

    bridge = LiveBridgeSession(
        websocket=DummyWS(),  # type: ignore[arg-type]
        settings=AppSettings(gemini_api_key="dummy-key-123456", safety_mode="smart"),
    )
    assert bridge.requires_approval("desktop_scroll", {"direction": "down"}) is False
    assert bridge.requires_approval("dom_fill", {"target": "Quantity", "value": "15"}) is False
    assert bridge.requires_approval("dom_click", {"target": "Salva Movimento"}) is True
    assert bridge.requires_approval("desktop_click_element", {"name": "Elimina riga"}) is True
    assert bridge.requires_approval("shell_run", {"command": "dir"}) is True

    # 2. OpenCV Visual Anchor template matching
    anchors_dir = tmp_path / "anchors"
    anchors_dir.mkdir()
    rng = np.random.default_rng(42)
    screen = rng.integers(0, 255, (300, 400, 3), dtype=np.uint8)
    tpl = screen[110:150, 200:240]  # center at (220, 130)
    cv2.imwrite(str(anchors_dir / "erp-qty.png"), cv2.cvtColor(tpl, cv2.COLOR_RGB2BGR))
    (anchors_dir / "erp-qty.json").write_text('{"slug":"erp-qty","name":"ERP Qty","offset_x":50,"offset_y":0}', encoding="utf-8")
    monkeypatch.setattr(desktop.pyautogui, "size", lambda: (400, 300))

    loc = anchors.anchor_locate("erp-qty", anchors_dir=anchors_dir, screen_rgb=screen)
    assert loc["found"] is True
    assert loc["score"] >= 0.99
    assert (loc["x_px"], loc["y_px"]) == (270, 130)  # 220 + offset_x=50

    # 3. Set-of-Marks cache
    monkeypatch.setattr(
        desktop,
        "_collect_uia_elements",
        lambda **kw: [
            {
                "name": "Quantità",
                "type": "Edit",
                "automation_id": "txtQty",
                "x_px": 300,
                "y_px": 180,
                "x_norm": 750,
                "y_norm": 600,
                "rect": [260, 165, 340, 195],
                "interactive": True,
                "in_titlebar": False,
                "in_browser_chrome": False,
            }
        ],
    )
    meta, _ = som.desktop_som_snapshot()
    assert meta["count"] == 1
    assert som.get_som_mark(1)["name"] == "Quantità"

    # 4. Taskbar exclusion & 2-stage zoom coordinate mapping
    assert grounding._is_taskbar_target("messaggio chat LinkedIn in basso a destra") is False
    assert grounding._is_taskbar_target("Windows Start button on taskbar") is True
    # Crop at (1440, 668) size 480x480; box_2d [400, 400, 600, 600] -> center 500,500 -> (1440+240, 668+240)
    assert grounding.map_crop_box_to_screen(1440, 668, 480, 480, [400, 400, 600, 600]) == (1680, 908)

    # scope="auto" must NOT fall back to Windows Taskbar when foreground app/browser is active
    monkeypatch.setattr(desktop, "_collect_uia_elements", lambda **kw: [])
    monkeypatch.setattr(desktop, "_collect_desktop_icons", lambda **kw: [])
    monkeypatch.setattr(
        desktop,
        "_collect_taskbar_elements",
        lambda **kw: [{"name": "Notifiche", "type": "TaskbarButton", "x_px": 1880, "y_px": 1180, "x_norm": 979, "y_norm": 984, "interactive": True}],
    )
    assert desktop.desktop_find_element("Notifiche", scope="auto")["found"] is False
    assert desktop.desktop_find_element("Notifiche", scope="desktop")["found"] is True


def test_chrome_extension_ws_bridge_and_routing(tmp_path: Path) -> None:
    import json

    app = create_app(env_path=tmp_path / ".env")
    client = TestClient(app)

    with client.websocket_connect("/ws/extension") as ws:
        ws.send_text(json.dumps({"type": "hello", "version": "1.0.0"}))
        assert json.loads(ws.receive_text())["type"] == "reload"  # an old copy reads its files again
        status = client.get("/api/status").json()
        assert status["extension"]["connected"] is True and status["extension"]["outdated"] is True

        ws.send_text(json.dumps({"type": "ping"}))
        pong = json.loads(ws.receive_text())
        assert pong["type"] == "pong"
