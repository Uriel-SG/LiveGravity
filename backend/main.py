from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from pydantic import BaseModel

from backend.config import (
    DEFAULT_ENV_PATH,
    PRESET_MODELS,
    PRESET_VOICES,
    PROJECT_ROOT,
    LanguageCode,
    SafetyMode,
    find_agy_path,
    load_settings,
    mask_api_key,
    save_settings,
)
from backend.live_bridge import LiveBridgeSession
from backend.tools import desktop

STATIC_DIR = PROJECT_ROOT / "static"


class ConfigUpdateRequest(BaseModel):
    gemini_api_key: str | None = None
    gemini_live_model: str | None = None
    gemini_voice: str | None = None
    language: LanguageCode | None = None
    agy_workspace: str | None = None
    safety_mode: SafetyMode | None = None


def _build_status_payload(env_path: Path, active_count: int) -> dict[str, Any]:
    settings = load_settings(env_path)
    agy_path = find_agy_path()
    try:
        screen = desktop.desktop_get_info()
    except Exception:
        screen = {"width": 0, "height": 0, "cursor_px": {"x": 0, "y": 0}, "cursor_norm": {"x": 0, "y": 0}, "active_window": ""}

    return {
        "has_api_key": bool(settings.gemini_api_key),
        "api_key_masked": mask_api_key(settings.gemini_api_key),
        "model": settings.gemini_live_model,
        "voice": settings.gemini_voice,
        "language": settings.language,
        "preset_models": PRESET_MODELS,
        "preset_voices": PRESET_VOICES,
        "safety_mode": settings.safety_mode,
        "agy_available": agy_path is not None,
        "agy_path": agy_path,
        "agy_workspace": settings.agy_workspace,
        "screen": screen,
        "active_sessions": active_count,
    }


def _list_live_models_sync(api_key: str) -> list[str]:
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    results: list[str] = []
    for model in client.models.list():
        name = getattr(model, "name", "") or ""
        short_name = name.removeprefix("models/")
        supported = getattr(model, "supported_actions", None) or getattr(model, "supported_generation_methods", None) or []
        lower_actions = {str(a).lower() for a in supported}
        lower_name = short_name.lower()
        if "bidigeneratecontent" in lower_actions or "live" in lower_name or "native-audio" in lower_name:
            results.append(short_name)
    return sorted(set(results))


def create_app(env_path: Path | None = None) -> FastAPI:
    app = FastAPI(title="LiveGravity")
    app.state.env_path = env_path or DEFAULT_ENV_PATH
    app.state.active_sessions: set[LiveBridgeSession] = set()

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="static/index.html missing")
        return FileResponse(str(index_file))

    @app.get("/favicon.ico")
    async def favicon() -> FileResponse:
        ico_file = STATIC_DIR / "favicon.ico"
        if not ico_file.exists():
            raise HTTPException(status_code=404, detail="favicon missing")
        return FileResponse(str(ico_file), media_type="image/x-icon")

    @app.get("/api/status")
    async def api_status() -> dict[str, Any]:
        return _build_status_payload(app.state.env_path, len(app.state.active_sessions))

    @app.post("/api/config")
    async def api_config(payload: ConfigUpdateRequest) -> dict[str, Any]:
        updates = payload.model_dump(exclude_none=True)
        save_settings(updates, app.state.env_path)
        return _build_status_payload(app.state.env_path, len(app.state.active_sessions))

    @app.get("/api/models")
    async def api_models() -> dict[str, Any]:
        settings = load_settings(app.state.env_path)
        if not settings.gemini_api_key:
            raise HTTPException(status_code=400, detail="GEMINI_API_KEY is not configured.")
        try:
            models = await asyncio.to_thread(_list_live_models_sync, settings.gemini_api_key)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Failed to query models: {exc}") from exc
        return {"models": models, "source": "api"}

    @app.post("/api/desktop/test-info")
    async def api_desktop_test_info() -> dict[str, Any]:
        try:
            return await asyncio.to_thread(desktop.desktop_get_info)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Desktop info error: {exc}") from exc

    @app.post("/api/emergency-stop")
    async def api_emergency_stop() -> dict[str, Any]:
        sessions = list(app.state.active_sessions)
        for sess in sessions:
            await sess.emergency_stop()
        return {"status": "ok", "stopped_sessions": len(sessions)}

    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        await websocket.accept()
        settings = load_settings(app.state.env_path)
        if not settings.gemini_api_key:
            await websocket.send_json(
                {"type": "error", "message": "GEMINI_API_KEY is missing. Configure it in .env or Settings."}
            )
            await websocket.close(code=4001)
            return

        bridge = LiveBridgeSession(websocket=websocket, settings=settings)
        app.state.active_sessions.add(bridge)
        try:
            await bridge.run()
        finally:
            app.state.active_sessions.discard(bridge)
            try:
                await websocket.close()
            except Exception:
                pass

    return app


app = create_app()
