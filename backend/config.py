from __future__ import annotations

import locale
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Literal

from dotenv import dotenv_values, set_key
from pydantic import BaseModel, Field

FROZEN = bool(getattr(sys, "frozen", False))  # installed copy: one program with its own Python inside
PROJECT_ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent


def _data_dir() -> Path:
    """Where settings, skills, memory and logs live. An installed copy keeps them apart from the program, so that updating
    or removing it never touches them; a copy of the source keeps them in its own folder."""
    chosen = os.environ.get("LIVEGRAVITY_DATA", "").strip()
    if chosen:
        return Path(chosen)
    if FROZEN:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LiveGravity"
    return PROJECT_ROOT


DATA_DIR = _data_dir()


def module_command(module: str) -> list[str]:
    """Command that runs one of our modules in a process of its own."""
    return [sys.executable, "--module", module] if FROZEN else [sys.executable, "-m", module]


def system_language() -> str:
    """Used until the user chooses: the language of Windows when we speak it, otherwise English."""
    try:
        import ctypes

        code = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
    except (AttributeError, OSError):
        code = os.environ.get("LANG", "")
    return "it" if code.lower().startswith("it") else "en"


DEFAULT_ENV_PATH = DATA_DIR / ".env"

AUTO_MODEL = "auto"  # the first model with quota left, see FALLBACK_LIVE_MODELS in live_bridge
PRESET_MODELS: list[str] = [
    "gemini-live-1",
    "gemini-4-live",
    "gemini-3.8-live",
    "gemini-3.1-flash-live-preview",
    "gemini-2.5-flash-native-audio-latest",
]

PRESET_VOICES: list[str] = [
    "Kore", "Zephyr", "Puck", "Charon", "Fenrir", "Leda", "Orus", "Aoede",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome",
    "Algenib", "Rasalgethi", "Laomedeia", "Achernar", "Alnilam", "Schedar", "Gacrux", "Pulcherrima",
    "Achird", "Zubenelgenubi", "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
]  # fmt: skip
MIN_SPEED, MAX_SPEED = 0.8, 1.6

SafetyMode = Literal["confirm", "smart", "auto"]
LanguageCode = Literal["en", "it"]


class AppSettings(BaseModel):
    gemini_api_key: str = ""
    gemini_live_model: str = AUTO_MODEL
    gemini_grounding_model: str = "gemini-flash-lite-latest"
    gemini_voice: str = "Kore"
    speech_speed: float = 1.0
    language: LanguageCode = "en"
    agy_workspace: str = ""
    always_antigravity: bool = False  # jobs go to Antigravity whenever it can, and not only the hardest ones
    agy_model: str = ""
    agy_effort: str = ""
    safety_mode: SafetyMode = "smart"
    cdp_port: int = Field(default=9222, ge=1, le=65535)
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    journal: bool = True
    update_check: bool = True
    silent_mode: bool = False  # closing the window leaves the program near the clock
    autostart: bool = False
    keep_awake: bool = False
    telegram_token: str = ""
    telegram_chat: int = 0  # the only chat that is listened to
    calendars: str = ""  # secret iCal addresses, separated by a space
    mail_address: str = ""  # the user's own: sender and only recipient
    mail_password: str = ""  # locked, see plans/mail.py
    mail_server: str = ""

    @property
    def calendar_addresses(self) -> list[str]:
        return self.calendars.split()


_YES = {"on", "1", "true", "yes"}


def parse_speed(value: Any) -> float:
    try:
        return round(max(MIN_SPEED, min(MAX_SPEED, float(str(value).replace(",", ".")))), 2)
    except (TypeError, ValueError):
        return 1.0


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

    raw_safety = _get("SAFETY_MODE", "smart").lower()
    if raw_safety == "auto":
        safety_mode: SafetyMode = "auto"
    elif raw_safety == "confirm":
        safety_mode = "confirm"
    else:
        safety_mode = "smart"

    raw_lang = (_get("APP_LANGUAGE", "") or system_language()).lower()
    language: LanguageCode = "it" if raw_lang == "it" else "en"

    raw_port = _get("PORT", "8765")
    try:
        port = int(raw_port)
    except ValueError:
        port = 8765

    raw_cdp = _get("CDP_PORT", "9222")
    try:
        cdp_port = int(raw_cdp)
    except ValueError:
        cdp_port = 9222

    raw_chat = _get("TELEGRAM_CHAT", "")

    return AppSettings(
        gemini_api_key=_get("GEMINI_API_KEY", ""),
        gemini_live_model=_get("GEMINI_LIVE_MODEL", AUTO_MODEL) or AUTO_MODEL,
        gemini_grounding_model=_get("GEMINI_GROUNDING_MODEL", "gemini-flash-lite-latest") or "gemini-flash-lite-latest",
        gemini_voice=_get("GEMINI_VOICE", "Kore") or "Kore",
        speech_speed=parse_speed(_get("SPEECH_SPEED", "1")),
        language=language,
        agy_workspace=_get("AGY_WORKSPACE", ""),
        always_antigravity=_get("ALWAYS_ANTIGRAVITY", "off").lower() in _YES,
        agy_model=_get("AGY_MODEL", ""),
        agy_effort=_get("AGY_EFFORT", ""),
        safety_mode=safety_mode,
        cdp_port=max(1, min(65535, cdp_port)),
        host=_get("HOST", "127.0.0.1") or "127.0.0.1",
        port=max(1, min(65535, port)),
        journal=_get("JOURNAL", "on").lower() not in {"off", "0", "false", "no"},
        update_check=_get("UPDATE_CHECK", "on").lower() not in {"off", "0", "false", "no"},
        silent_mode=_get("SILENT_MODE", "off").lower() in _YES,
        autostart=_get("AUTOSTART", "off").lower() in _YES,
        keep_awake=_get("KEEP_AWAKE", "off").lower() in _YES,
        telegram_token=_get("TELEGRAM_TOKEN", ""),
        telegram_chat=int(raw_chat) if raw_chat.isdigit() else 0,
        calendars=_get("CALENDARS", ""),
        mail_address=_get("MAIL_ADDRESS", ""),
        mail_password=_get("MAIL_PASSWORD", ""),
        mail_server=_get("MAIL_SERVER", ""),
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
        "speech_speed": "SPEECH_SPEED",
        "language": "APP_LANGUAGE",
        "agy_workspace": "AGY_WORKSPACE",
        "always_antigravity": "ALWAYS_ANTIGRAVITY",
        "agy_model": "AGY_MODEL",
        "agy_effort": "AGY_EFFORT",
        "safety_mode": "SAFETY_MODE",
        "cdp_port": "CDP_PORT",
        "host": "HOST",
        "port": "PORT",
        "silent_mode": "SILENT_MODE",
        "autostart": "AUTOSTART",
        "keep_awake": "KEEP_AWAKE",
        "telegram_token": "TELEGRAM_TOKEN",
        "telegram_chat": "TELEGRAM_CHAT",
        "calendars": "CALENDARS",
        "mail_address": "MAIL_ADDRESS",
        "mail_password": "MAIL_PASSWORD",
        "mail_server": "MAIL_SERVER",
    }

    for field_name, env_name in key_map.items():
        if field_name not in updates or updates[field_name] is None:
            continue
        value = " ".join(str(updates[field_name]).split())  # a newline would inject another .env line
        if field_name == "gemini_api_key" and not value:
            # Never overwrite an existing key with an empty string unless explicitly cleared elsewhere.
            continue
        if field_name == "safety_mode":
            low = value.lower()
            value = low if low in {"confirm", "smart", "auto"} else "smart"
        if field_name == "speech_speed":
            value = f"{parse_speed(value):g}"
        if field_name in {"always_antigravity", "silent_mode", "autostart", "keep_awake"}:
            value = "on" if updates[field_name] is True else "off"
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
