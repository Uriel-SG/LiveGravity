"""Carries the plans out when their time comes, and takes the result where the user wants it."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from backend import reminders
from backend.config import AppSettings, load_settings
from backend.plans import agenda, mail, store
from backend.work import jobs

CHECK_SECONDS = 5
AGAIN_SECONDS = 60  # just after the PC has been turned on the network may not be there yet
ATTEMPTS = 8
EXTRA_SECONDS = 480  # the day does not wait for a slow search
BUSY_SECONDS = 7200

_IT = {
    "report_today": "Resoconto di {}", "report_tomorrow": "Programma di {}", "job": "Lavoro pianificato", "reminder": "Promemoria",
    "late": "(Era per le {}: il PC era spento o LiveGravity era chiuso.)", "skipped": "Non eseguito: alle {} il PC era spento o LiveGravity era chiuso, e questo lavoro va fatto solo in orario.",
    "interrupted": "Interrotto: LiveGravity è stato chiuso mentre ci lavorava. Potrebbe essere stato fatto solo in parte.", "stopped": "Fermato da te.",
    "extra_late": "Il resto di ciò che avevi chiesto stava richiedendo troppo tempo: l'ho lasciato perdere.", "busy": "Non eseguito: altri lavori erano ancora in corso.",
    "not_sent": "Non sono riuscito a mandartelo {}.", "by_telegram": "su Telegram", "by_email": "per e-mail", "old": "Saltato: il PC è stato acceso solo il giorno dopo.",
    "mail_refused": "La casella rifiuta la password: scrivila di nuovo nelle Impostazioni.",
}  # fmt: skip
_EN = {
    "report_today": "Report for {}", "report_tomorrow": "Plan for {}", "job": "Scheduled job", "reminder": "Reminder",
    "late": "(It was for {}: the PC was off or LiveGravity was closed.)", "skipped": "Not done: at {} the PC was off or LiveGravity was closed, and this job is only for its own time.",
    "interrupted": "Interrupted: LiveGravity was closed while working on it. It may have been done only in part.", "stopped": "Stopped by you.",
    "extra_late": "The rest of what you had asked for was taking too long: I let it go.", "busy": "Not done: other jobs were still going on.",
    "not_sent": "I could not send it to you {}.", "by_telegram": "on Telegram", "by_email": "by e-mail", "old": "Skipped: the PC was turned on only the day after.",
    "mail_refused": "The mailbox refuses the password: write it again in Settings.",
}  # fmt: skip
_EXTRA = (
    "This is a part of the user's report of the day. Find out only this, without changing anything on the computer: {}\n"
    "The report is about {}: nothing on other days, unless it is asked for here.\n"
    "Appointments and reminders are already in the report: do not look for them and do not mention them, even if they are named here.\n"
    "Weather, if asked: read_web_page of https://geocoding-api.open-meteo.com/v1/search?name=CITY&count=1 and then of "
    "https://api.open-meteo.com/v1/forecast?latitude=..&longitude=..&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&timezone=auto\n"
    "Your last message is read on a phone and goes under the list of appointments, which is already there: at most ten short lines that begin at once with the facts, "
    "then the names of the sites, without addresses. No greeting, no word on how you worked. If you did not find something, say so in one line."
)


class Runner:
    def __init__(self, env_path: Callable[[], Path], work: jobs.Jobs, phone: Any, notify: Callable[[str, str], None]) -> None:
        self._env_path, self._work, self._phone, self._notify = env_path, work, phone, notify
        self._doing: set[asyncio.Task[Any]] = set()
        self.unseen: list[dict[str, Any]] = []  # for a page that is open while nobody is talking

    def settings(self) -> AppSettings:
        return load_settings(self._env_path())

    def words(self) -> dict[str, str]:
        return _IT if self.settings().language == "it" else _EN

    async def run(self) -> None:
        for plan in await asyncio.to_thread(store.interrupted):
            if plan["what"] == "job":  # half of it may be done: only the user knows whether to start again
                self._begin(self._finish(plan, False, self.words()["interrupted"]))
            else:
                await asyncio.to_thread(store.change, plan["id"], asked=True)
        while True:
            try:
                for plan, moment in await asyncio.to_thread(store.due):
                    self._begin(self._carry_out(plan, moment))
            except OSError as exc:
                print(f"The plans could not be read: {exc}")
            await asyncio.sleep(CHECK_SECONDS)

    def _begin(self, work: Any) -> None:
        task = asyncio.ensure_future(work)
        self._doing.add(task)
        task.add_done_callback(self._doing.discard)

    async def stop(self) -> None:
        for task in list(self._doing):
            task.cancel()

    # ---------------------------------------------------------------- doing

    async def _carry_out(self, plan: dict[str, Any], moment: datetime) -> None:
        words = self.words()
        late = datetime.now() - moment > store.LATE
        try:
            if late and plan["what"] == "report" and moment.date() != datetime.now().date():
                await asyncio.to_thread(store.ended, plan["id"], False, words["old"])
            elif late and plan["only_on_time"]:
                await self._finish(plan, False, words["skipped"].format(f"{moment:%H:%M}"))
            elif plan["what"] == "report":
                await self._finish(plan, True, await self._report(plan))
            elif plan["what"] == "reminder":
                await self._remind(plan, words["late"].format(f"{moment:%H:%M}") if late else "")
            else:
                ok, text = await self._job(plan, plan["text"], BUSY_SECONDS)
                if text:
                    await self._finish(plan, ok, "\n\n".join([text, *([words["late"].format(f"{moment:%H:%M}")] if late else [])]))
                else:
                    await asyncio.to_thread(store.ended, plan["id"], False, words["stopped"])
        except asyncio.CancelledError:
            raise  # still marked as running: the next start knows
        except Exception as exc:
            print(f"Plan {plan['id']} failed: {type(exc).__name__}: {exc}")
            await self._finish(plan, False, f"{type(exc).__name__}: {exc}"[:300])

    async def _report(self, plan: dict[str, Any]) -> str:
        extra = asyncio.ensure_future(self._job(plan, _EXTRA.format(plan["text"], plan["about"]), 300, EXTRA_SECONDS)) if plan["text"] else None
        settings = self.settings()
        for attempt in range(ATTEMPTS):
            text, problems = await asyncio.to_thread(agenda.write, settings.calendar_addresses, settings.language, plan["about"])
            if "network" not in problems or attempt == ATTEMPTS - 1:
                break
            await asyncio.sleep(AGAIN_SECONDS)
        if extra is None:
            return text
        ok, found = await extra
        return f"{text}\n\n{'' if ok or not found else '⚠️ '}{found}".rstrip()

    async def _job(self, plan: dict[str, Any], task: str, patience: float, limit: float = 0) -> tuple[bool, str]:
        """Whether it worked, and its report; an empty one when the user stopped it."""
        origin = f"plan:{plan['id']}:{plan['what']}"
        started = await asyncio.to_thread(self._work.start, task, "simple" if limit else plan["level"], "", "", origin)
        while started["status"] == "busy" and patience > 0:
            await asyncio.sleep(20)
            patience -= 20
            started = await asyncio.to_thread(self._work.start, task, "simple" if limit else plan["level"], "", "", origin)
        if started["status"] != "started":
            return False, self.words()["busy"]
        job = self._work.jobs[started["job"]]
        clock = asyncio.get_running_loop().time
        end = clock() + limit
        while not job.ended:
            await asyncio.sleep(0.5)
            if limit and clock() > end:
                await asyncio.to_thread(self._work.stop, job.id)
                return False, self.words()["extra_late"]
        if job.status == "stopped":
            return False, ""
        return job.status == "done", "\n".join([job.report, *job.notes])

    async def _remind(self, plan: dict[str, Any], late: str) -> None:
        text = f"{plan['text']} {late}".strip()
        if plan["deliver"]:
            await self._finish(plan, True, text)
            return
        # Like any other reminder: aloud, on the phone or as a notification, depending on where the user is
        await asyncio.to_thread(reminders.add, text, "", 0.01, self.settings().language)
        await asyncio.to_thread(store.ended, plan["id"], True, text)

    # ---------------------------------------------------------------- telling

    def title(self, plan: dict[str, Any]) -> str:
        words = self.words()
        if plan["what"] == "report":
            tomorrow = plan["about"] == "tomorrow"
            day = datetime.now().date() + timedelta(days=1 if tomorrow else 0)
            return words["report_tomorrow" if tomorrow else "report_today"].format(agenda.spoken_day(day, self.settings().language))
        return f"{words[plan['what']]}: {plan['text'][:120]}"

    def ways(self, plan: dict[str, Any]) -> list[str]:
        if plan["deliver"]:
            return list(plan["deliver"])
        settings = self.settings()
        return ["telegram"] if settings.telegram_token and settings.telegram_chat else ["email"] if mail.ready(settings) else ["here"]

    async def _finish(self, plan: dict[str, Any], ok: bool, text: str) -> None:
        words = self.words()
        title, ways = self.title(plan), self.ways(plan)
        await asyncio.to_thread(store.change, plan["id"], outcome={"at": datetime.now().isoformat(timespec="seconds"), "ok": ok, "text": text[:4000]})
        refused = []
        for way, problem in zip(ways, await asyncio.gather(*(self._send(w, title, text, plan["what"], ok) for w in ways)), strict=True):
            if problem:
                refused.append(" ".join([words["not_sent"].format(words[f"by_{way}"]), *([words["mail_refused"]] if problem == "refused" else [])]))
        if refused and len(refused) == len(ways):  # better here than nowhere
            self._tell_here(title, "\n".join([*refused, text]), ok)
        await asyncio.to_thread(store.ended, plan["id"], ok and not refused, "\n".join([*refused, text]))

    async def _send(self, way: str, title: str, text: str, plan_what: str, ok: bool) -> str:
        """Empty when it has arrived, otherwise why not."""
        if way == "here":
            self._tell_here(title, text, ok)
            return ""
        problem = "network"
        for attempt in range(ATTEMPTS):
            if attempt:
                await asyncio.sleep(AGAIN_SECONDS)
            if way == "telegram":
                if self._phone.state in {"off", "refused"}:
                    return "off"
                # The first line of a report already says what it is, and a reminder is only its own words
                message = text if plan_what == "report" else f"⏰ {text}" if plan_what == "reminder" else f"{'✅' if ok else '⚠️'} {title}\n\n{text}"
                if self._phone.connected and await self._phone.tell(message):
                    return ""
                continue
            try:
                await asyncio.to_thread(mail.send, self.settings(), f"{title} - LiveGravity", text)
                return ""
            except mail.MailError as exc:
                problem = exc.reason
                if problem != "network":
                    break
        return problem

    def _tell_here(self, title: str, text: str, ok: bool) -> None:
        news = {"type": "plan_ended", "job": "", "task": title, "status": "done" if ok else "failed", "report": text, "notes": []}
        self._work.add_news(news)
        self.unseen = [*self.unseen, news][-10:]
        self._notify(title, text)

    def take_unseen(self) -> list[dict[str, Any]]:
        """For the page, when no conversation is open. It will still be said aloud at the next one."""
        found, self.unseen = [n for n in self.unseen if not n.get("shown")], []
        for news in found:
            news["shown"] = True
        return [{"title": n["task"], "text": n["report"], "ok": n["status"] == "done"} for n in found]

    async def today(self) -> str:
        settings = self.settings()
        text, _ = await asyncio.to_thread(agenda.write, settings.calendar_addresses, settings.language)
        return text

