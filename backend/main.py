from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import webbrowser
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from google import genai
from pydantic import BaseModel

from backend import __version__, memory, presence, reminders, updates
from backend.config import (
    DATA_DIR,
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
from backend.journal import LOGS_DIR, Journal
from backend.live_bridge import LiveBridgeSession
from backend.plans import calendars, mail, store
from backend.plans.runner import Runner
from backend.remote.phone import Phone
from backend.tools import anchors, banner, browser_dom, desktop, recorder, skills, win32
from backend.tools.extension_bridge import extension_bridge
from backend.work import antigravity, commands, jobs, servers

STATIC_DIR = PROJECT_ROOT / "static"


class ConfigUpdateRequest(BaseModel):
    gemini_api_key: str | None = None
    gemini_live_model: str | None = None
    gemini_voice: str | None = None
    language: LanguageCode | None = None
    agy_workspace: str | None = None
    always_antigravity: bool | None = None
    agy_model: str | None = None
    agy_effort: str | None = None
    safety_mode: SafetyMode | None = None
    speech_speed: float | None = None
    silent_mode: bool | None = None
    autostart: bool | None = None
    keep_awake: bool | None = None


class PhoneRequest(BaseModel):
    action: Literal["connect", "new_code", "test", "forget", "open_father", "open_bot"]
    key: str = ""


class PlanRequest(BaseModel):
    action: Literal["add", "on", "off", "remove", "run_now"]
    id: str = ""
    what: str = "report"
    text: str = ""
    time: str = ""
    days: str = ""
    month_day: int = 0
    deliver: str = ""
    about: str = "today"


class CalendarRequest(BaseModel):
    action: Literal["add", "remove", "open_google"]
    address: str = ""
    id: str = ""


class MailRequest(BaseModel):
    action: Literal["save", "forget", "open_google"]
    address: str = ""
    password: str = ""
    server: str = ""


class ServersRequest(BaseModel):
    servers: list[dict[str, Any]]


class ServerTestRequest(BaseModel):
    name: str


class KeyRequest(BaseModel):
    key: str


class MemoryRequest(BaseModel):
    text: str


class OpenFolderRequest(BaseModel):
    what: Literal["logs", "data", "extension"]


class SkillSaveRequest(BaseModel):
    name: str
    description: str = ""
    content: str
    mode: str = "hybrid"
    previous_slug: str = ""


class RecordStartRequest(BaseModel):
    goal: str = ""


class RecordStopRequest(BaseModel):
    name: str = ""
    goal: str = ""
    save: bool = True


class SharedHotkey:
    """Shift+Esc for the page and for the phone: Windows gives it to one owner at a time."""

    def __init__(self, on_panic: Any) -> None:
        self._on_panic, self._users, self._lock = on_panic, 0, asyncio.Lock()
        self._key: win32.PanicHotkey | None = None

    async def acquire(self) -> None:
        async with self._lock:
            self._users += 1
            if self._key is None:
                loop = asyncio.get_running_loop()
                self._key = win32.PanicHotkey(lambda: asyncio.run_coroutine_threadsafe(self._on_panic(), loop))
                await asyncio.to_thread(self._key.start)

    async def release(self) -> None:
        async with self._lock:
            self._users -= 1
            if self._users <= 0 and self._key is not None:
                key, self._key, self._users = self._key, None, 0
                await asyncio.to_thread(key.stop)


def _build_status_payload(env_path: Path, active_count: int) -> dict[str, Any]:
    settings = load_settings(env_path)
    agy_path = find_agy_path()
    try:
        screen = desktop.desktop_get_info()
    except Exception:
        screen = {"width": 0, "height": 0, "cursor_px": {"x": 0, "y": 0}, "cursor_norm": {"x": 0, "y": 0}, "active_window": ""}

    return {
        "version": __version__,
        "has_api_key": bool(settings.gemini_api_key),
        "api_key_masked": mask_api_key(settings.gemini_api_key),
        "model": settings.gemini_live_model,
        "voice": settings.gemini_voice,
        "speech_speed": settings.speech_speed,
        "language": settings.language,
        "preset_models": PRESET_MODELS,
        "preset_voices": PRESET_VOICES,
        "safety_mode": settings.safety_mode,
        "cdp_port": settings.cdp_port,
        "agy_available": agy_path is not None,
        "agy_path": agy_path,
        "agy_workspace": settings.agy_workspace,
        "always_antigravity": settings.always_antigravity,
        "agy_model": settings.agy_model,
        "agy_effort": settings.agy_effort,
        "silent_mode": settings.silent_mode,
        "autostart": settings.autostart,
        "keep_awake": settings.keep_awake,
        "can_stay": presence.managed,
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


def _is_local_origin(origin: str | None, allowed_hosts: set[str], allow_extension: bool = False) -> bool:
    """Browsers always send Origin. Without this check any web page the user visits could open
    ws://127.0.0.1:8765/ws/live and operate the PC. Non-browser local clients send no Origin."""
    if not origin:
        return True
    parts = urlsplit(origin)
    if allow_extension and parts.scheme == "chrome-extension":
        return True
    return parts.scheme in {"http", "https"} and (parts.hostname or "") in allowed_hosts


def create_app(env_path: Path | None = None, skills_dir: Path | None = None) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await phone.start()
        alone = asyncio.create_task(tell_when_alone())
        by_itself = asyncio.create_task(plans.run())
        yield
        alone.cancel()
        by_itself.cancel()
        await plans.stop()
        await phone.stop()
        if app.state.jobs.stop_all():  # what they had started must not outlive the program
            for _ in range(30):
                if not app.state.jobs.running():
                    break
                await asyncio.sleep(0.1)

    app = FastAPI(title="LiveGravity", lifespan=lifespan)
    app.state.env_path = env_path or DEFAULT_ENV_PATH
    app.state.skills_dir = skills_dir or skills.SKILLS_DIR
    app.state.skill_recorder = recorder.SkillRecorder()
    app.state.approval_banner = banner.ApprovalBanner()
    app.state.jobs = jobs.Jobs(lambda: load_settings(app.state.env_path), app.state.approval_banner)
    allowed_hosts = {"127.0.0.1", "localhost", "::1", "testserver", load_settings(app.state.env_path).host}

    @app.middleware("http")
    async def only_local_pages(request: Request, call_next: Any) -> Any:
        # The Host check also stops DNS rebinding (a remote name resolving to 127.0.0.1).
        if request.url.hostname not in allowed_hosts or not _is_local_origin(request.headers.get("origin"), allowed_hosts):
            return JSONResponse({"detail": "Forbidden origin."}, status_code=403)
        return await call_next(request)

    def ws_allowed(websocket: WebSocket, allow_extension: bool = False) -> bool:
        return websocket.url.hostname in allowed_hosts and _is_local_origin(
            websocket.headers.get("origin"), allowed_hosts, allow_extension
        )
    app.state.active_sessions: set[LiveBridgeSession] = set()

    app.state.ui_lock = asyncio.Lock()

    async def on_panic() -> None:
        for sess in list(app.state.active_sessions):
            await sess.notify_emergency()
        await stop_all_sessions(from_pc=True)

    async def stop_all_sessions(from_pc: bool = False) -> int:
        await asyncio.to_thread(app.state.jobs.stop_all)
        sessions = list(app.state.active_sessions)
        for sess in sessions:
            await sess.emergency_stop()
        await phone.halt(from_pc)
        return len(sessions)

    async def stop_from_phone() -> None:
        for sess in list(app.state.active_sessions):
            await sess.notify_emergency()
        await stop_all_sessions()

    hotkey = SharedHotkey(on_panic)
    phone = Phone(lambda: app.state.env_path, app.state.jobs, lambda: app.state.active_sessions, stop_from_phone, app.state.ui_lock, hotkey)
    app.state.phone = phone

    def notify(title: str, text: str) -> None:
        if presence.tray is not None and presence.tray.visible:
            presence.tray.notify(title, text)

    plans = Runner(lambda: app.state.env_path, app.state.jobs, phone, lambda title, text: None if app.state.active_sessions else notify(title, text))
    app.state.plans = plans
    phone.today = plans.today

    def job_heard(event: dict[str, Any]) -> None:  # called by the threads of the jobs
        if event.get("type") == "job_ended" and not event["origin"].startswith("plan:") and not app.state.active_sessions and not phone.connected:
            notify(event["task"][:60], event["report"])  # told aloud too, at the next conversation

    app.state.jobs.watchers.add(job_heard)

    async def tell_when_alone() -> None:
        """No window and no phone: what is due appears as a Windows notification. And the banner of a job that has ended is put away."""
        while True:
            await asyncio.sleep(3)
            if app.state.active_sessions:
                continue
            if not app.state.jobs.running():
                app.state.approval_banner.stop()
            if not phone.connected and presence.tray is not None and presence.tray.visible:
                for due in await asyncio.to_thread(reminders.due):
                    notify("Promemoria" if load_settings(app.state.env_path).language == "it" else "Reminder", due["text"])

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

    @app.get("/manifest.webmanifest")
    async def manifest() -> FileResponse:
        mf = STATIC_DIR / "manifest.webmanifest"
        if not mf.exists():
            raise HTTPException(status_code=404, detail="manifest missing")
        return FileResponse(str(mf), media_type="application/manifest+json")

    @app.get("/sw.js")
    async def service_worker() -> FileResponse:
        sw = STATIC_DIR / "sw.js"
        if not sw.exists():
            raise HTTPException(status_code=404, detail="sw.js missing")
        return FileResponse(str(sw), media_type="application/javascript")

    @app.get("/api/status")
    async def api_status() -> dict[str, Any]:
        payload = _build_status_payload(app.state.env_path, len(app.state.active_sessions))
        payload["cdp"] = await browser_dom.cdp_status(port=payload["cdp_port"])
        payload["extension"] = extension_bridge.status()
        payload["anchor_count"] = len(anchors.anchor_list())
        return payload

    @app.post("/api/browser/launch-debug")
    async def api_launch_debug_browser() -> dict[str, Any]:
        settings = load_settings(app.state.env_path)
        res = await asyncio.to_thread(browser_dom.launch_debug_browser, settings.cdp_port)
        if res.get("status") != "ok":
            raise HTTPException(status_code=500, detail=res.get("error", "Failed to launch browser."))
        return res

    @app.post("/api/config")
    async def api_config(payload: ConfigUpdateRequest) -> dict[str, Any]:
        updates = payload.model_dump(exclude_none=True)
        saved = save_settings(updates, app.state.env_path)
        if updates.keys() & {"silent_mode", "autostart", "keep_awake"}:
            await asyncio.to_thread(presence.apply, saved)
        return _build_status_payload(app.state.env_path, len(app.state.active_sessions))

    @app.post("/api/check-key")
    async def api_check_key(payload: KeyRequest) -> dict[str, Any]:
        """Tries a key before saving it. Listing the models costs no quota."""
        key = payload.key.strip()
        if len(key) < 20 or any(c.isspace() for c in key):
            return {"ok": False, "reason": "format"}
        try:
            models = await asyncio.wait_for(asyncio.to_thread(_list_live_models_sync, key), 20)
        except Exception as exc:
            code = getattr(exc, "code", None)
            return {"ok": False, "reason": "refused" if code in (400, 401, 403) else "network"}
        save_settings({"gemini_api_key": key}, app.state.env_path)
        return {"ok": True, "live_models": len(models)}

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
        return {"status": "ok", "stopped_sessions": await stop_all_sessions()}

    @app.post("/api/open-key-page")
    async def api_open_key_page() -> dict[str, Any]:
        """In the user's own browser, where they are already signed in to Google: our window has a profile of its own."""
        await asyncio.to_thread(webbrowser.open, "https://aistudio.google.com/apikey")
        return {"status": "ok"}

    @app.get("/api/update")
    async def api_update(force: bool = False, progress: bool = False) -> dict[str, Any]:
        if progress:
            return updates.status()
        if not force and not load_settings(app.state.env_path).update_check:
            return {**updates.status(), "available": ""}
        return await asyncio.to_thread(updates.check, force)

    @app.get("/api/update/result")
    async def api_update_result() -> dict[str, Any]:
        return await asyncio.to_thread(updates.last_result)

    @app.post("/api/update/install")
    async def api_update_install() -> dict[str, Any]:
        return updates.install()

    @app.post("/api/update/page")
    async def api_update_page() -> dict[str, Any]:
        await asyncio.to_thread(webbrowser.open, f"{updates.RELEASES}/latest")
        return {"status": "ok"}

    @app.get("/api/work")
    async def api_work() -> dict[str, Any]:
        """What Antigravity offers on this computer. It asks the program itself, which takes a second or two."""

        def look() -> dict[str, Any]:
            state: dict[str, Any] = {"installed": find_agy_path() is not None, "signed_in": False, "models": [], "quota": [], "install": antigravity.install_state()}
            if state["installed"] and state["install"]["phase"] not in {"installing", "signing_in"}:
                state["signed_in"] = antigravity.signed_in()
                for key, ask in (("models", antigravity.models), ("quota", antigravity.quota)) if state["signed_in"] else ():
                    with contextlib.suppress(Exception):
                        state[key] = ask()
            return state

        return {**await asyncio.to_thread(look), "running": app.state.jobs.running()}

    @app.post("/api/work/install")
    async def api_work_install() -> dict[str, Any]:
        return antigravity.install()

    @app.get("/api/phone")
    async def api_phone() -> dict[str, Any]:
        return phone.shown()

    @app.post("/api/phone")
    async def api_phone_change(payload: PhoneRequest) -> dict[str, Any]:
        if payload.action == "connect":
            return await phone.connect(payload.key)
        if payload.action == "forget":
            await phone.forget()
        elif payload.action == "new_code":
            phone.new_code()
        elif payload.action in {"open_father", "open_bot"}:  # in the user's own browser, which knows their Telegram
            link = "https://t.me/BotFather" if payload.action == "open_father" else phone.shown()["link"]
            if link:
                await asyncio.to_thread(webbrowser.open, link)
        else:
            sent = await phone.send(phone.words()["test"])
            return {"ok": sent["status"] == "ok", **phone.shown()}
        return {"ok": True, **phone.shown()}

    def plans_shown() -> dict[str, Any]:
        """For the page. Addresses of calendars and passwords never go back there."""
        settings = load_settings(app.state.env_path)
        return {
            "plans": store.shown(settings.language),
            "calendars": [{"id": hashlib.sha256(a.encode()).hexdigest()[:12], "name": calendars.known_name(a)} for a in settings.calendar_addresses],
            "mail": {"address": settings.mail_address, "server": settings.mail_server, "ready": mail.ready(settings)},
            "telegram": bool(settings.telegram_token and settings.telegram_chat),
        }  # fmt: skip

    @app.get("/api/plans")
    async def api_plans() -> dict[str, Any]:
        return await asyncio.to_thread(plans_shown)

    @app.get("/api/plans/news")
    async def api_plans_news() -> dict[str, Any]:
        """Asked by a page where nobody is talking."""
        return {"news": [] if app.state.active_sessions else plans.take_unseen()}

    @app.post("/api/plans")
    async def api_plans_change(payload: PlanRequest) -> dict[str, Any]:
        reason = ""
        if payload.action == "add":
            try:
                store.add(payload.what, payload.text, payload.time, payload.days, payload.month_day, "", payload.deliver, payload.about)
            except store.PlanError as exc:
                reason = exc.reason
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        elif payload.action == "remove":
            store.remove(payload.id)
        elif payload.action == "run_now":
            store.change(payload.id, asked=True)
        else:
            store.change(payload.id, on=payload.action == "on")
        return {"ok": not reason, "reason": reason, **await asyncio.to_thread(plans_shown)}

    @app.post("/api/calendars")
    async def api_calendars_change(payload: CalendarRequest) -> dict[str, Any]:
        reason, known = "", load_settings(app.state.env_path).calendar_addresses
        if payload.action == "open_google":
            await asyncio.to_thread(webbrowser.open, "https://calendar.google.com/calendar/r/settings")
        elif payload.action == "remove":
            left = [a for a in known if hashlib.sha256(a.encode()).hexdigest()[:12] != payload.id]
            save_settings({"calendars": " ".join(left)}, app.state.env_path)
        else:
            try:
                address = calendars.clean_address(payload.address)
                if address in known or len(known) >= calendars.MAX_CALENDARS:
                    raise calendars.CalendarError("same" if address in known else "many")
                await asyncio.to_thread(calendars.fetch, address, True)
                save_settings({"calendars": " ".join([*known, address])}, app.state.env_path)
            except calendars.CalendarError as exc:
                reason = exc.reason
        return {"ok": not reason, "reason": reason, **await asyncio.to_thread(plans_shown)}

    @app.post("/api/mail")
    async def api_mail_change(payload: MailRequest) -> dict[str, Any]:
        """Saved only if a message really leaves."""
        reason = ""
        settings = load_settings(app.state.env_path)
        if payload.action == "open_google":
            await asyncio.to_thread(webbrowser.open, "https://myaccount.google.com/apppasswords")
        elif payload.action == "forget":
            save_settings({"mail_address": "", "mail_password": "", "mail_server": ""}, app.state.env_path)
        else:
            try:
                address, server = mail.check(payload.address, payload.server)
                if not payload.password.strip():
                    raise mail.MailError("password")
                trial = settings.model_copy(update={"mail_address": address, "mail_server": server, "mail_password": mail.lock(payload.password.strip())})
                it = settings.language == "it"
                await asyncio.to_thread(
                    mail.send, trial, "LiveGravity: " + ("funziona" if it else "it works"),
                    "Da ora LiveGravity può mandarti qui i resoconti. Scrive solo a questo indirizzo." if it else "From now on LiveGravity can send you its reports here. It writes only to this address.",
                )  # fmt: skip
                save_settings({"mail_address": address, "mail_server": server, "mail_password": trial.mail_password}, app.state.env_path)
            except mail.MailError as exc:
                reason = exc.reason
        return {"ok": not reason, "reason": reason, **await asyncio.to_thread(plans_shown)}

    @app.post("/api/window/open")
    async def api_window_open() -> dict[str, Any]:
        """Asked by a second start of the program."""
        if presence.managed:
            presence.open_window.set()
        return {"status": "ok", "managed": presence.managed}

    @app.get("/api/servers")
    async def api_servers() -> dict[str, Any]:
        return {"servers": servers.listing()}

    @app.post("/api/servers")
    async def api_servers_save(payload: ServersRequest) -> dict[str, Any]:
        try:
            return {"servers": await asyncio.to_thread(servers.replace_all, payload.servers[:40])}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/servers/test")
    async def api_server_test(payload: ServerTestRequest) -> dict[str, Any]:
        def connect() -> dict[str, Any]:
            running = commands.Running([*servers.ssh_command(servers.find(payload.name)), "uname -sn || ver"])
            ended = running.wait(25)
            running.stop()
            text = running.text.strip()
            ok = ended and running.process.returncode == 0
            return {"ok": ok, "reason": "" if ok else servers.refusal(text or "timed out"), "detail": text.splitlines()[-1][:160] if text else ""}

        try:
            return await asyncio.to_thread(connect)
        except ValueError as exc:
            return {"ok": False, "reason": "", "detail": str(exc)}

    @app.get("/api/memory")
    async def api_memory() -> dict[str, Any]:
        return {"notes": memory.notes()}

    @app.post("/api/memory")
    async def api_memory_save(payload: MemoryRequest) -> dict[str, Any]:
        return {"notes": await asyncio.to_thread(memory.replace_all, payload.text)}

    @app.post("/api/open-folder")
    async def api_open_folder(payload: OpenFolderRequest) -> dict[str, Any]:
        folder = {"logs": LOGS_DIR, "data": DATA_DIR, "extension": PROJECT_ROOT / "extension"}[payload.what]
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))
        return {"status": "ok", "folder": str(folder)}

    @app.get("/api/skills")
    async def api_skills_list() -> dict[str, Any]:
        return {
            "skills": skills.skill_list(app.state.skills_dir),
            "recorder": app.state.skill_recorder.status(),
        }

    @app.get("/api/skills/{slug}")
    async def api_skill_get(slug: str) -> dict[str, Any]:
        res = skills.skill_read(slug, app.state.skills_dir)
        if not res.get("found"):
            raise HTTPException(status_code=404, detail=res.get("error", "Skill not found"))
        return res

    @app.post("/api/skills")
    async def api_skill_save(payload: SkillSaveRequest) -> dict[str, Any]:
        try:
            return skills.skill_save(
                name=payload.name,
                description=payload.description,
                content=payload.content,
                mode=payload.mode,
                skills_dir=app.state.skills_dir,
                previous_slug=payload.previous_slug,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/skills/{slug}")
    async def api_skill_delete(slug: str) -> dict[str, Any]:
        return skills.skill_delete(slug, app.state.skills_dir)

    @app.get("/api/skills/record/status")
    async def api_record_status() -> dict[str, Any]:
        return app.state.skill_recorder.status()

    @app.post("/api/skills/record/start")
    async def api_record_start(payload: RecordStartRequest) -> dict[str, Any]:
        started = await asyncio.to_thread(app.state.skill_recorder.start, payload.goal)
        if started["status"] in {"error", "unsupported"}:
            raise HTTPException(status_code=500, detail=started.get("error", "Recording is only available on Windows."))
        return started

    @app.post("/api/skills/record/stop")
    async def api_record_stop(payload: RecordStopRequest) -> dict[str, Any]:
        rec = await asyncio.to_thread(app.state.skill_recorder.stop)
        events = rec["events"]
        if not any(e["action"] != "window_focus" for e in events):
            raise HTTPException(status_code=422, detail="Nothing was recorded: perform the task in another window, then stop.")

        settings = load_settings(app.state.env_path)
        goal = (payload.goal or rec["goal"]).strip()
        learned = await asyncio.to_thread(
            recorder.recording_to_skill,
            payload.name.strip(),
            goal,
            rec,
            settings.gemini_api_key,
            settings.gemini_grounding_model,
            settings.language,
        )

        saved = None
        if payload.save:
            saved = skills.skill_save(
                name=learned["name"],
                description=learned["description"],
                content=learned["body"],
                mode="hybrid",
                skills_dir=app.state.skills_dir,
                keep_existing=True,
            )
            for sess in list(app.state.active_sessions):
                await sess.add_context(
                    f"[LiveGravity] New skill learned: `{saved['slug']}` ({saved['name']}): {saved['description']}. "
                    "Read it with skill_read when the user asks for it."
                )
        return {
            "status": "ok",
            "event_count": len(events),
            "keyframe_count": len(rec["keyframes"]),
            "skill": saved,
            "content": learned["body"],
            "warning": learned["warning"],
        }

    @app.websocket("/ws/extension")
    async def ws_extension(websocket: WebSocket) -> None:
        if not ws_allowed(websocket, allow_extension=True):
            await websocket.close(code=1008)
            return
        await extension_bridge.handle_websocket(websocket)

    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        if not ws_allowed(websocket):
            await websocket.close(code=1008)
            return
        await websocket.accept()
        settings = load_settings(app.state.env_path)
        if not settings.gemini_api_key:
            await websocket.send_json(
                {"type": "error", "message": "GEMINI_API_KEY is missing. Configure it in .env or Settings."}
            )
            await websocket.close(code=4001)
            return

        journal = Journal(enabled=settings.journal)
        bridge = LiveBridgeSession(
            websocket=websocket, settings=settings, approval_banner=app.state.approval_banner, journal=journal, work=app.state.jobs,
            phone=phone, ui_lock=app.state.ui_lock,
        )  # fmt: skip
        app.state.active_sessions.add(bridge)
        await phone.give_way()
        # Shift+Esc must work while the assistant is driving another window, not only in this tab.
        await hotkey.acquire()
        await asyncio.to_thread(app.state.approval_banner.start)  # opened hidden, so that the first request is immediate
        try:
            await bridge.run()
        finally:
            journal.close()
            await hotkey.release()
            app.state.active_sessions.discard(bridge)
            if not app.state.active_sessions and not app.state.jobs.running():  # a job may still have to ask something
                app.state.approval_banner.stop()
            try:
                await websocket.close()
            except Exception:
                pass

    return app


app = create_app()
