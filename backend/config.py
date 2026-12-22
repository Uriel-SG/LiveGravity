from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values, set_key
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_PATH = PROJECT_ROOT / ".env"

PRESET_MODELS: list[str] = [
    "gemini-live-1",
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-live-duplex-1",
    "gemini-4-live",
]

PRESET_VOICES: list[str] = [
    "Kore",
    "Puck",
    "Charon",
    "Fenrir",
    "Aoede",
]

SafetyMode = Literal["confirm", "auto"]
LanguageCode = Literal["en", "it"]


class AppSettings(BaseModel):
    gemini_api_key: str = ""
    gemini_live_model: str = "gemini-live-1"
    gemini_grounding_model: str = "gemini-flash-lite-latest"
    gemini_voice: str = "Kore"
    language: LanguageCode = "en"
    agy_workspace: str = ""
    safety_mode: SafetyMode = "confirm"
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)


def mask_api_key(key: str) -> str:
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "****"
    return f"{clean[:4]}...{clean[-4:]}"


def load_settings(env_path: Path | None = None) -> AppSettings:
    target = env_path or DEFAULT_ENV_PATH
    values: dict[str, str | None] = {}
    if target.exists():
        values = dotenv_values(target)

    def _get(name: str, default: str = "") -> str:
        val = values.get(name)
        if val is not None:
            return str(val).strip()
        return os.environ.get(name, default).strip()

    raw_safety = _get("SAFETY_MODE", "confirm").lower()
    safety_mode: SafetyMode = "auto" if raw_safety == "auto" else "confirm"

    raw_lang = _get("APP_LANGUAGE", "en").lower()
    language: LanguageCode = "it" if raw_lang == "it" else "en"

    raw_port = _get("PORT", "8765")
    try:
        port = int(raw_port)
    except ValueError:
        port = 8765

    return AppSettings(
        gemini_api_key=_get("GEMINI_API_KEY", ""),
        gemini_live_model=_get("GEMINI_LIVE_MODEL", "gemini-live-1") or "gemini-live-1",
        gemini_grounding_model=_get("GEMINI_GROUNDING_MODEL", "gemini-flash-lite-latest") or "gemini-flash-lite-latest",
        gemini_voice=_get("GEMINI_VOICE", "Kore") or "Kore",
        language=language,
        agy_workspace=_get("AGY_WORKSPACE", ""),
        safety_mode=safety_mode,
        host=_get("HOST", "127.0.0.1") or "127.0.0.1",
        port=max(1, min(65535, port)),
    )


def save_settings(updates: dict[str, Any], env_path: Path | None = None) -> AppSettings:
    target = env_path or DEFAULT_ENV_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_text("", encoding="utf-8")

    key_map = {
        "gemini_api_key": "GEMINI_API_KEY",
        "gemini_live_model": "GEMINI_LIVE_MODEL",
        "gemini_grounding_model": "GEMINI_GROUNDING_MODEL",
        "gemini_voice": "GEMINI_VOICE",
        "language": "APP_LANGUAGE",
        "agy_workspace": "AGY_WORKSPACE",
        "safety_mode": "SAFETY_MODE",
        "host": "HOST",
        "port": "PORT",
    }

    for field_name, env_name in key_map.items():
        if field_name not in updates or updates[field_name] is None:
            continue
        value = str(updates[field_name]).strip()
        if field_name == "gemini_api_key" and not value:
            # Never overwrite an existing key with an empty string unless explicitly cleared elsewhere.
            continue
        if field_name == "safety_mode":
            value = "auto" if value.lower() == "auto" else "confirm"
        if field_name == "language":
            value = "it" if value.lower() == "it" else "en"
        set_key(str(target), env_name, value, quote_mode="never")

    return load_settings(target)


def find_agy_path() -> str | None:
    found = shutil.which("agy")
    if found:
        return found
    fallback = Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
    if fallback.exists():
        return str(fallback)
    return None
