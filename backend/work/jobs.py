"""Jobs in the background: who does them, what they ask, how they end.

They belong to the program and not to a conversation: closing the microphone does not stop them, Shift+Esc does.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from backend.config import DATA_DIR, AppSettings
from backend.work import antigravity, flash, rules

Level = Literal["simple", "complex", "very_complex"]
LEVELS = ["simple", "complex", "very_complex"]
MAX_TOGETHER = 3
ANSWER_SECONDS = 600  # nobody answers: it is a no
KEPT = 60
FOLDER = DATA_DIR / "jobs"
WHO = {"light": "Gemini Flash Lite", "flash": "Gemini Flash", "antigravity": "Antigravity"}

_IT = {
    "out_of_quota": "La quota di Antigravity è finita: continua Gemini Flash.",
    "not_installed": "Antigravity non è installato: lavora Gemini Flash.",
    "not_signed_in": "In Antigravity manca l'accesso: lavora Gemini Flash.",
    "other": "Antigravity si è fermato: continua Gemini Flash.",
    "stronger": "Il lavoro è più lungo del previsto: continua Gemini Flash.",
    "no_quota": "La quota gratuita di Gemini per oggi è finita: il lavoro si è fermato a metà. Si azzera alle 9 del mattino, ora italiana.",
    "stopped": "Il lavoro è stato fermato.",
    "refused": "Il lavoro si è fermato perché hai detto di no più volte.",
}
_EN = {
    "out_of_quota": "Antigravity's quota is over: Gemini Flash goes on.",
    "not_installed": "Antigravity is not installed: Gemini Flash does the job.",
    "not_signed_in": "Antigravity is not signed in: Gemini Flash does the job.",
    "other": "Antigravity stopped: Gemini Flash goes on.",
    "stronger": "The job is longer than expected: Gemini Flash goes on.",
    "no_quota": "Gemini's free quota is over for today: the job stopped half-way. It starts again at midnight, Pacific time.",
    "stopped": "The job was stopped.",
    "refused": "The job stopped because you said no several times.",
}


@dataclass
class Job:
    id: str
    task: str
    level: Level
    folder: Path
    started: float = field(default_factory=time.time)
    status: str = "running"  # running, asking, done, failed, stopped
    who: str = ""
    report: str = ""
    notes: list[str] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    ended: float = 0.0
    origin: str = ""  # "phone" when it was asked for from there, "plan:..." when its time had come
    over: threading.Event = field(default_factory=threading.Event)

    def shown(self, steps: int = 12) -> dict[str, Any]:
        return {
            "id": self.id, "task": self.task, "status": self.status, "who": WHO.get(self.who, self.who), "level": self.level, "folder": str(self.folder),
            "minutes": round(((self.ended or time.time()) - self.started) / 60, 1), "steps_so_far": len(self.steps), "last_steps": self.steps[-steps:],
            **({"report": self.report} if self.report else {}), **({"notes": self.notes} if self.notes else {}),
        }  # fmt: skip


class Jobs:
    """`banner` shows the questions over every window; `listeners` are the open conversations and pages."""

    def __init__(self, settings: Callable[[], AppSettings], banner: Any = None) -> None:
        self._settings, self._banner = settings, banner
        self.jobs: dict[str, Job] = {}
        self.listeners: set[Callable[[dict[str, Any]], None]] = set()
        self.watchers: set[Callable[[dict[str, Any]], None]] = set()  # they hear, and cannot answer
        self._lock = threading.Lock()
        self._questions: dict[str, tuple[threading.Event, list[Any]]] = {}
        self._news: list[dict[str, Any]] = []  # to be said aloud, at the first pause of the first conversation

    # ---------------------------------------------------------------- outside

    def start(self, task: str, level: str = "complex", folder: str = "", safety_mode: str = "", origin: str = "") -> dict[str, Any]:
        text = " ".join((task or "").split())
        if len(text) < 8:
            raise ValueError("Describe the job: what to obtain, where, and how to know that it works.")
        settings = self._settings()
        place = Path(folder or settings.agy_workspace or Path.home() / "Documents" / "LiveGravity").expanduser()
        if not place.is_absolute():
            raise ValueError("folder must be an absolute path.")
        if folder and not place.is_dir():
            raise ValueError(f"The folder '{place}' does not exist.")
        with self._lock:
            running = [j for j in self.jobs.values() if not j.ended]
            if len(running) >= MAX_TOGETHER:
                return {"status": "busy", "error": f"{MAX_TOGETHER} jobs are already going on: stop one, or wait.", "jobs": [j.task[:80] for j in running]}
            if any(j.task == text for j in running):
                return {"status": "not_repeated", "note": "This job is already going on."}
            job = Job(f"job-{datetime.now():%Y%m%d-%H%M%S-%f}"[:-3], text, level if level in LEVELS else "complex", place, origin=origin)  # type: ignore[arg-type]
            self.jobs[job.id] = job
        place.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=self._work, args=(job, settings, safety_mode or settings.safety_mode), daemon=True, name=job.id).start()
        return {
            "status": "started", "job": job.id, "folder": str(place),
            "note": "It goes on in the background and may take minutes: say only that you have started. You will be told when it ends, so do not wait and do not claim it is done.",
        }  # fmt: skip

    def running(self) -> int:
        with self._lock:
            return sum(1 for j in self.jobs.values() if not j.ended)

    def take_news(self) -> list[dict[str, Any]]:
        """The oldest piece of news, once. A question already answered elsewhere, or given up, is no longer one."""
        with self._lock:
            while self._news:
                first = self._news.pop(0)
                if first["type"] != "job_question" or f"{first['job']}-question" in self._questions:
                    return [first]
        return []

    def add_news(self, news: dict[str, Any]) -> None:
        with self._lock:
            self._news = [*self._news, news][-20:]

    def settings(self) -> AppSettings:
        """As they are now: a conversation keeps the ones it began with."""
        return self._settings()

    def told(self, ident: str) -> None:
        """The user has already had this news, on the phone: nobody has to say it aloud."""
        with self._lock:
            self._news = [n for n in self._news if n["job"] != ident]

    def _find(self, ident: str = "") -> Job:
        with self._lock:
            jobs = list(self.jobs.values())
        if ident:
            found = next((j for j in jobs if j.id == ident), None)
        else:
            found = next((j for j in reversed(jobs) if not j.ended), jobs[-1] if jobs else None)
        if found is None:
            raise ValueError("There is no such job.")
        return found

    def state(self, ident: str = "") -> dict[str, Any]:
        with self._lock:
            running = [j for j in self.jobs.values() if not j.ended]
        if not ident and len(running) > 1:
            return {"status": "ok", "jobs": [j.shown(3) for j in running]}
        if not ident and not self.jobs:
            return {"status": "ok", "jobs": [], "note": "No job has been started since LiveGravity was opened."}
        return {"status": "ok", "jobs": [self._find(ident).shown()]}

    def stop(self, ident: str = "") -> dict[str, Any]:
        job = self._find(ident)
        if job.ended:
            return {"status": "ok", "note": "That job had already ended.", "job": job.shown(3)}
        self._halt(job)
        return {"status": "ok", "stopped": job.task[:120], "note": "What it had already done stays done."}

    def stop_all(self) -> int:
        with self._lock:
            running = [j for j in self.jobs.values() if not j.ended]
        for job in running:
            self._halt(job)
        return len(running)

    def _halt(self, job: Job) -> None:
        job.over.set()
        for ident, (event, _answer) in list(self._questions.items()):
            if ident.startswith(job.id):
                event.set()

    def answer(self, text: str) -> dict[str, Any]:
        """What the user replied to a job's question."""
        for ident, (event, box) in list(self._questions.items()):
            if ident.endswith("-question"):
                box.append(str(text))
                event.set()
                return {"status": "ok", "note": "The job goes on."}
        return {"status": "not_found", "error": "No job is waiting for an answer."}

    def resolve(self, ident: str, approved: bool) -> bool:
        found = self._questions.get(ident)
        if found is None or ident.endswith("-question"):
            return False
        found[1].append(bool(approved))
        found[0].set()
        return True

    # ---------------------------------------------------------------- inside

    def _say(self, event: dict[str, Any]) -> None:
        for listener in [*self.listeners, *self.watchers]:
            try:
                listener(event)
            except Exception:
                continue  # that conversation is closing

    def _event(self, job: Job, status: str, **more: Any) -> None:
        who = WHO.get(job.who, "")
        self._say({"type": "tool_event", "call_id": job.id, "tool": "work", "args": {"task": job.task, "who": who, "folder": str(job.folder)}, "status": status, **more})

    def _tell(self, job: Job, step: str) -> None:
        line = " ".join(step.split())[:300]
        job.steps.append(line)
        self._event(job, "running", stream_line=line)

    def _note(self, job: Job, key: str) -> None:
        text = (_IT if self._settings().language == "it" else _EN)[key]
        job.notes.append(text)
        self._event(job, "running", stream_line=text)

    def _ask_and_wait(self, ident: str, job: Job, show: Callable[[], None]) -> Any:
        """Listens first and asks after: an answer can be very quick."""
        event, box = threading.Event(), []  # type: ignore[var-annotated]
        self._questions[ident] = (event, box)
        job.status = "asking"
        try:
            if not job.over.is_set():
                show()
                event.wait(ANSWER_SECONDS)
        finally:
            self._questions.pop(ident, None)
            job.status = "running"
        return box[0] if box else None

    def _ask(self, job: Job, step: str, effect: rules.Effect) -> bool:
        ident = f"{job.id}-{time.monotonic_ns()}"
        shown = " ".join(step.split())

        def show() -> None:
            self._say({"type": "approval_request", "call_id": ident, "tool": "work_step", "args": {"command": shown, "job": job.task[:200]}, "seconds": ANSWER_SECONDS, "danger": effect == "danger"})
            if self._banner is not None:
                from backend.tools import banner

                language = self._settings().language
                words = banner._IT if language == "it" else banner._EN
                text = words["step"].format(shown)
                text = text if len(text) <= banner.MAX_TEXT else text[: banner.MAX_TEXT] + words["cut"]
                self._banner.ask(ident, text, lambda yes: self.resolve(ident, yes), language=language, danger=effect == "danger", seconds=ANSWER_SECONDS)

        yes = False
        try:
            yes = self._ask_and_wait(ident, job, show) is True and not job.over.is_set()
            return yes
        finally:
            if self._banner is not None:
                self._banner.dismiss(ident)
            self._say({"type": "approval_closed", "call_id": ident, "approved": yes})

    def _question(self, job: Job, text: str) -> str:
        if not self.listeners:
            return ""
        show = {"type": "job_question", "job": job.id, "task": job.task, "question": text}

        def tell() -> None:
            self._news.append(show)
            self._say(show)

        return str(self._ask_and_wait(f"{job.id}-question", job, tell) or "")

    def _workers(self, job: Job, settings: AppSettings) -> list[str]:
        """Who tries, in order. Antigravity's free quota is small: without the switch it is kept for the hardest jobs."""
        wanted = settings.always_antigravity or job.level == "very_complex"
        if wanted:
            reason = antigravity.usable(settings.agy_model)
            if not reason:
                return ["antigravity", "flash"]
            if settings.always_antigravity or reason == "out_of_quota":
                self._note(job, reason)
        return ["light", "flash"] if job.level == "simple" else ["flash"]

    def _work(self, job: Job, settings: AppSettings, safety_mode: str) -> None:
        history = ""
        words = _IT if settings.language == "it" else _EN
        status, report = "failed", ""
        try:
            order = self._workers(job, settings)
            for position, who in enumerate(order):
                job.who = who
                self._event(job, "running")
                worker: Any
                if who == "antigravity":
                    worker = antigravity.Worker(
                        job.task, job.folder, settings.language, job.over, lambda s: self._tell(job, s), lambda s, e: self._ask(job, s, e),
                        settings.agy_model, settings.agy_effort, safety_mode, history,
                    )  # fmt: skip
                else:
                    worker = flash.Worker(
                        settings.gemini_api_key, job.task, job.folder, settings.language, job.over, lambda s: self._tell(job, s),
                        lambda s, e: self._ask(job, s, e), lambda q: self._question(job, q), safety_mode, history,
                        calendars=[] if job.origin.endswith(":report") else settings.calendar_addresses,  # there the appointments never pass through a model
                    )  # fmt: skip
                try:
                    report = worker.run() if who == "antigravity" else worker.run(who == "light")
                    status = "done"
                    break
                except (antigravity.Unavailable, flash.HandedOver) as exc:
                    history = "\n".join([*([history] if history else []), *worker.diary[-60:]])
                    if position + 1 == len(order):
                        raise
                    antigravity.forget()
                    reason = str(exc)
                    self._note(job, "stronger" if who == "light" else reason if reason in words else "other")
                finally:
                    if who != "antigravity":
                        worker.desk.close()
        except InterruptedError:
            status, report = "stopped", words["stopped"]
        except flash.OutOfQuota:
            report = words["no_quota"]
        except PermissionError:
            report = words["refused"]
        except Exception as exc:
            print(f"{job.id} failed: {type(exc).__name__}: {exc}")
            report = f"{type(exc).__name__}: {rules.scrub(str(exc), settings.gemini_api_key)[:300]}"
        if job.over.is_set():
            status, report = "stopped", words["stopped"]
        job.report, job.status = report, status
        self._keep(job)
        duration = round((time.time() - job.started) * 1000)
        self._event(job, {"done": "completed", "stopped": "cancelled"}.get(status, "error"), duration_ms=duration, result=job.shown())
        ended = {"type": "job_ended", "job": job.id, "task": job.task, "status": status, "report": report, "notes": job.notes, "origin": job.origin}
        if status != "stopped" and not job.origin.startswith("plan:"):  # who stopped it already knows, and a plan has its own way to tell
            self._news.append(ended)
        self._say(ended)
        job.ended = time.time()

    def _keep(self, job: Job) -> None:
        """What was done, step by step, for whoever wants to check it later."""
        try:
            FOLDER.mkdir(parents=True, exist_ok=True)
            record = {**job.shown(10_000), "steps": job.steps, "when": datetime.fromtimestamp(job.started).isoformat(timespec="seconds")}
            record.pop("last_steps", None)
            (FOLDER / f"{job.id}.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
            for old in sorted(FOLDER.glob("job-*.json"))[:-KEPT]:
                old.unlink(missing_ok=True)
        except OSError as exc:
            print(f"The record of {job.id} was not written: {exc}")
