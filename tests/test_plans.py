"""What is done by itself: when it is due, what the calendar says, where the result goes. No network, no mail, no Telegram."""

from __future__ import annotations

import asyncio
import json
import smtplib
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from dateutil import tz
from fastapi.testclient import TestClient

from backend import assistant_tools, config, live_bridge, main, presence, reminders
from backend.config import AppSettings, load_settings, save_settings
from backend.journal import clean
from backend.plans import agenda, calendars, mail, runner, store
from backend.tools import banner
from backend.work import flash, jobs, rules

ROME = tz.gettz("Europe/Rome")
ADDRESS = "https://calendar.google.com/calendar/ical/me%40example.com/private-0123456789abcdef0123456789abcdef/basic.ics"
ZONE = """BEGIN:VTIMEZONE
TZID:{}
X-LIC-LOCATION:Europe/Rome
BEGIN:DAYLIGHT
TZOFFSETFROM:+0100
TZOFFSETTO:+0200
TZNAME:CEST
DTSTART:19700329T020000
RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU
END:DAYLIGHT
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
TZNAME:CET
DTSTART:19701025T030000
RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU
END:STANDARD
END:VTIMEZONE
"""


def ics(*events: str, zone: str = "Europe/Rome") -> str:
    body = "".join(f"BEGIN:VEVENT\n{e.strip()}\nEND:VEVENT\n" for e in events)
    return f"BEGIN:VCALENDAR\nVERSION:2.0\nX-WR-CALNAME:me@example.com\n{ZONE.format(zone)}{body}END:VCALENDAR\n".replace("\n", "\r\n")


def here(*when: int) -> datetime:
    """An hour in Rome on this computer's clock, wherever the test runs."""
    return calendars.local(datetime(*when, tzinfo=ROME))  # type: ignore[arg-type]


def found(text: str, first: datetime, days: int = 1) -> list[tuple[str, datetime]]:
    return [(e["title"], e["start"]) for e in calendars.between(calendars.parse(text), first, first + timedelta(days=days))]


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(store, "FILE", tmp_path / "plans.json")
    monkeypatch.setattr(reminders, "REMINDERS_FILE", tmp_path / "reminders.json")
    monkeypatch.setattr(jobs, "FOLDER", tmp_path / "jobs")
    monkeypatch.setattr(calendars, "_read", {})
    return tmp_path


# ---------------------------------------------------------------- calendar


def test_a_weekly_meeting_keeps_its_hour_and_its_exceptions() -> None:
    text = ics(
        """UID:a
SUMMARY:Riunione
DTSTART;TZID=Europe/Rome:20260105T090000
DTEND;TZID=Europe/Rome:20260105T100000
RRULE:FREQ=WEEKLY;UNTIL=20260731T070000Z
EXDATE;TZID=Europe/Rome:20260713T090000
BEGIN:VALARM
SUMMARY:Not this one
DTSTART:20200101T000000Z
END:VALARM""",
        "UID:a\nRECURRENCE-ID:20260720T070000Z\nSUMMARY:Riunione spostata\nDTSTART;TZID=Europe/Rome:20260721T150000\nDTEND;TZID=Europe/Rome:20260721T160000",
        "UID:a\nRECURRENCE-ID;TZID=Europe/Rome:20260706T090000\nSTATUS:CANCELLED\nSUMMARY:Riunione\nDTSTART;TZID=Europe/Rome:20260706T090000",
    )
    january = found(text, here(2026, 1, 12, 0))
    assert january == [("Riunione", here(2026, 1, 12, 9))]
    summer = found(text, here(2026, 6, 29, 0), 60)
    assert summer == [("Riunione", here(2026, 6, 29, 9)), ("Riunione spostata", here(2026, 7, 21, 15)), ("Riunione", here(2026, 7, 27, 9))]


def test_days_zones_and_strange_lines() -> None:
    outlook = ics("UID:o\nSUMMARY:Da Outlook\nDTSTART;TZID=\"W. Europe Standard Time\":20260701T090000\nDURATION:PT45M", zone="W. Europe Standard Time")
    event = calendars.between(calendars.parse(outlook), here(2026, 7, 1, 0), here(2026, 7, 2, 0))[0]
    assert event["start"] == here(2026, 7, 1, 9) and event["end"] - event["start"] == timedelta(minutes=45)

    text = ics(
        "UID:1\nSUMMARY:Ferie\nDTSTART;VALUE=DATE:20260810\nDTEND;VALUE=DATE:20260815",
        "UID:2\nSUMMARY:Compleanno\\, Anna \\n festa\nDTSTART;VALUE=DATE:19600812\nRRULE:FREQ=YEARLY",
        "UID:3\nSUMMARY:Una riga molto lun\n ga\nDTSTART:20260812T100000\nATTENDEE;CN=\"Rossi: Mario; capo\";PARTSTAT=ACCEPTED:mailto:me@example.com",
        "UID:4\nSUMMARY:Rifiutata\nDTSTART:20260812T110000\nATTENDEE;PARTSTAT=DECLINED:mailto:ME@example.com",
        "UID:5\nSUMMARY:Senza data",
        "UID:6\nSUMMARY:Rotta\nDTSTART:20260812T110000\nRRULE:FREQ=MAI",
        "UID:7\nSUMMARY:Ogni secondo\nDTSTART:20200101T110000\nRRULE:FREQ=SECONDLY",
        "UID:8\nSUMMARY:Call\nDTSTART:20260812T120000\nLOCATION:https://meet.google.com/abc-defg-hij\nRDATE:20260813T120000,20260814T120000",
    )
    calendar = calendars.parse(text)
    day = calendars.between(calendar, datetime(2026, 8, 12), datetime(2026, 8, 13))
    assert [e["title"] for e in day] == ["Ferie", "Compleanno, Anna festa", "Una riga molto lunga", "Call"]
    assert day[0]["all_day"] and day[3]["link"] == "https://meet.google.com/abc-defg-hij" and day[3]["place"] == ""
    assert [e["title"] for e in calendars.between(calendar, datetime(2026, 8, 15), datetime(2026, 8, 16))] == [], "the last day is not included"
    assert "Call" in [e["title"] for e in calendars.between(calendar, datetime(2026, 8, 14), datetime(2026, 8, 15))]


def test_the_secret_address_stays_secret(files: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert calendars.clean_address(" webcal://example.com/a.ics ") == "https://example.com/a.ics"
    for wrong in ("http://example.com/a.ics", "ciao", "https://calendar.google.com/calendar/u/0/r", "https://a b.com/x"):
        with pytest.raises(calendars.CalendarError) as caught:
            calendars.clean_address(wrong)
        assert caught.value.reason == "format"

    def broken(*_a: Any, **_k: Any) -> Any:
        raise httpx.ConnectError(f"cannot open {ADDRESS}")

    monkeypatch.setattr(calendars.httpx, "stream", broken)
    with pytest.raises(calendars.CalendarError) as caught:
        calendars.fetch(ADDRESS)
    assert "private" not in str(caught.value) and caught.value.reason == "network" and caught.value.__suppress_context__
    assert "0123456789abcdef" not in json.dumps(clean({"command": ADDRESS})) and "0123456789abcdef" not in rules.scrub(ADDRESS)
    with pytest.raises(calendars.CalendarError):
        calendars.parse("<html>accedi</html>")


def test_what_a_model_sees_of_the_calendar(files: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    today = datetime.now()
    monkeypatch.setattr(calendars, "fetch", lambda a: calendars.parse(ics(f"UID:1\nSUMMARY:Dentista\nDTSTART:{today:%Y%m%d}T150000\nDTEND:{today:%Y%m%d}T160000")))
    seen = calendars.for_model([ADDRESS, ADDRESS], "", 1, "it")
    assert seen["count"] == 1 and seen["events"][0]["when"].endswith("15:00-16:00") and "private" not in json.dumps(seen)
    assert calendars.for_model([])["status"] == "not_connected"
    worker = flash.Worker("k", "task", files, "it", SimpleNamespace(is_set=lambda: False), lambda s: None, lambda s, e: True, lambda q: "", client=object(), calendars=[ADDRESS])  # type: ignore[arg-type]
    assert worker._step("read_calendar", {})["events"][0]["title"] == "Dentista"
    names = {d.name for d in worker._config(False).tools[0].function_declarations}  # type: ignore[index, union-attr]
    worker.calendars = []
    assert "read_calendar" in names and "read_calendar" not in {d.name for d in worker._config(False).tools[0].function_declarations}  # type: ignore[index, union-attr]


# ---------------------------------------------------------------- when


def test_when_a_plan_is_due(files: Path) -> None:
    monday = datetime(2026, 3, 2, 7, 0)
    store.add("report", at="8:00", days="weekdays", now=monday)
    assert store.due(monday + timedelta(minutes=59)) == []
    ready = store.due(monday + timedelta(hours=1))
    assert [(p["what"], m) for p, m in ready] == [("report", datetime(2026, 3, 2, 8))]
    assert store.due(monday + timedelta(hours=2)) == [], "once only"
    # The PC stayed off from Tuesday to Sunday: one, the latest, and not five
    assert [m for _, m in store.due(datetime(2026, 3, 8, 12))] == [datetime(2026, 3, 6, 8)]
    ident = store.listing()[0]["id"]
    store.change(ident, on=False)
    assert store.due(datetime(2026, 3, 10, 12)) == []
    store.change(ident, on=True)  # resumed now: what passed meanwhile is not made up for
    assert store.listing()[0]["last"] > "2026-03-10"
    store.change(ident, on=False, asked=True)
    assert len(store.due(datetime(2026, 3, 10, 12))) == 1 and store.due(datetime(2026, 3, 10, 12)) == [], "asked for by hand, even while paused"


def test_months_single_dates_and_what_is_refused(files: Path) -> None:
    now = datetime(2026, 1, 30, 10)
    last = store.add("job", "Prepara il riepilogo delle fatture", at="18:30", month_day=31, now=now)
    assert [store.following(last, datetime(2026, m, 5)) for m in (2, 4)] == [datetime(2026, 2, 28, 18, 30), datetime(2026, 4, 30, 18, 30)]
    once = store.add("reminder", "Chiama Anna", at="11.05", on_date="2026-01-30", now=now)
    assert store.following(once, now) == datetime(2026, 1, 30, 11, 5) and store.following(once, now + timedelta(days=1)) is None
    for reason, args in {
        "past": {"what": "reminder", "text": "x", "at": "09:00", "on_date": "2026-01-30"}, "time": {"what": "report", "at": "25:00"}, "text": {"what": "job", "text": "x", "at": "09:00"},
        "same": {"what": "job", "text": "Prepara il riepilogo delle fatture", "at": "18:30", "month_day": 31},
    }.items():  # fmt: skip
        with pytest.raises(store.PlanError) as caught:
            store.add(now=now, **args)  # type: ignore[arg-type]
        assert caught.value.reason == reason
    with pytest.raises(ValueError, match="not a day"):
        store.add("report", at="08:00", days="domani")
    assert store.spoken_when({"time": "08:00", "days": [0, 2]}, "it") == "ogni lunedì e mercoledì alle 08:00"
    assert store.spoken_when({"time": "08:00", "days": [0, 1, 2, 3, 4]}, "en") == "Monday to Friday at 08:00"
    assert store.find("riepilogo fatture")["id"] == last["id"] and store.find("niente del genere") is None  # type: ignore[index]


# ---------------------------------------------------------------- the report


def test_the_report_of_the_day(files: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 12, 28, 8, 0)
    text = ics(
        "UID:1\nSUMMARY:Cliente Bianchi\nDTSTART:20261228T090000\nDTEND:20261228T103000\nLOCATION:Via Roma 1",
        "UID:2\nSUMMARY:Call\nDTSTART:20261228T100000\nDTEND:20261228T110000\nX-GOOGLE-CONFERENCE:https://meet.google.com/aaa-bbbb-ccc",
        "UID:3\nSUMMARY:Trasferta\nDTSTART;VALUE=DATE:20261228\nDTEND;VALUE=DATE:20261230",
        "UID:4\nSUMMARY:Notturno\nDTSTART:20261227T220000\nDTEND:20261228T060000",
        "UID:5\nSUMMARY:Dentista\nDTSTART:20261229T083000\nDTEND:20261229T090000",
    )
    monkeypatch.setattr(calendars, "fetch", lambda a: calendars.parse(text))
    reminders._save([{"at": "2026-12-28T15:00:00", "text": "Bollette"}, {"at": "2026-12-29T15:00:00", "text": "Domani"}], None)
    report, problems = agenda.write([ADDRESS], "it", now=now)
    assert problems == []
    assert report.splitlines()[0] == "Buongiorno! Oggi, lunedì 28 dicembre."
    for line in ("• Tutto il giorno  Trasferta", "• fino alle 06:00  Notturno", "• 09:00–10:30  Cliente Bianchi (Via Roma 1)", "   https://meet.google.com/aaa-bbbb-ccc",
                 "⚠️ Si sovrappongono: «Cliente Bianchi» e «Call».", "Domani: un impegno, dalle 08:30 («Dentista»).", "• 15:00  Bollette"):  # fmt: skip
        assert line in report.splitlines(), report
    tomorrow, _ = agenda.write([ADDRESS], "en", "tomorrow", now.replace(hour=20))
    assert tomorrow.startswith("Good evening! Tomorrow, Tuesday December 29") and "08:30–09:00  Dentista" in tomorrow and "Domani" in tomorrow

    def unreachable(_a: str) -> Any:
        raise calendars.CalendarError("network")

    monkeypatch.setattr(calendars, "fetch", unreachable)
    report, problems = agenda.write([ADDRESS], "it", now=now)
    assert problems == ["network"] and "Nessun impegno" not in report, "not knowing is not the same as being free"
    assert "Nessun calendario collegato" in agenda.write([], "it", now=now)[0]


# ---------------------------------------------------------------- mail


class FakeSmtp:
    sent: list[Any] = []
    error: Exception | None = None
    seen: dict[str, Any] = {}

    def __init__(self, host: str, port: int, **_k: Any) -> None:
        if isinstance(self.error, OSError):
            raise self.error
        FakeSmtp.seen = {"host": host, "port": port, "safe": False}

    def __enter__(self) -> FakeSmtp:
        return self

    def __exit__(self, *_a: Any) -> None: ...

    def starttls(self, context: Any) -> None:
        FakeSmtp.seen["safe"] = context.check_hostname

    def login(self, user: str, password: str) -> None:
        assert self.seen["safe"], "the password must not travel in the clear"
        FakeSmtp.seen["login"] = (user, password)
        if self.error:
            raise self.error

    def send_message(self, message: Any) -> None:
        FakeSmtp.sent.append(message)


@pytest.fixture
def smtp(monkeypatch: pytest.MonkeyPatch) -> type[FakeSmtp]:
    FakeSmtp.sent, FakeSmtp.error = [], None
    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSmtp)
    return FakeSmtp


def test_mail_goes_only_to_the_user(smtp: type[FakeSmtp]) -> None:
    settings = AppSettings(mail_address="me@gmail.com", mail_password=mail.lock("abcd efgh ijkl mnop"))
    mail.send(settings, "Resoconto\ndi oggi", "Perché no")
    message = smtp.sent[0]
    assert message["To"] == message["From"] == "me@gmail.com" and message["Subject"] == "Resoconto di oggi" and message.get_content().strip() == "Perché no"
    assert smtp.seen == {"host": "smtp.gmail.com", "port": 587, "safe": True, "login": ("me@gmail.com", "abcdefghijklmnop")}
    for reason, address, server in (("address", "me", ""), ("closed", "me@hotmail.com", ""), ("server", "me@azienda.example", ""), ("server", "me@azienda.example", "a b")):
        with pytest.raises(mail.MailError) as caught:
            mail.check(address, server)
        assert caught.value.reason == reason
    for error, reason in ((smtplib.SMTPAuthenticationError(535, b"no"), "refused"), (TimeoutError(), "network"), (smtplib.SMTPDataError(550, b"spam"), "rejected")):
        smtp.error = error
        with pytest.raises(mail.MailError) as caught:
            mail.send(settings, "a", "b")
        assert caught.value.reason == reason


def test_the_password_is_locked() -> None:
    kept = mail.lock("pàss#wo rd'${HOME}")
    assert "wo rd" not in kept and " " not in kept and mail.unlock(kept) == "pàss#wo rd'${HOME}"
    if sys.platform == "win32":
        assert kept.startswith("win:")
    with pytest.raises(mail.MailError):
        mail.unlock("win:AAAA")


# ---------------------------------------------------------------- carrying out


class FakePhone:
    def __init__(self) -> None:
        self.state, self.received = "connected", []  # type: ignore[var-annotated]
        self.fails = 0

    @property
    def connected(self) -> bool:
        return self.state == "connected"

    async def tell(self, text: str) -> bool:
        if self.fails:
            self.fails -= 1
            return False
        self.received.append(text)
        return True


@pytest.fixture
def desk(files: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(runner, "CHECK_SECONDS", 0.02)
    monkeypatch.setattr(runner, "AGAIN_SECONDS", 0.02)
    env = files / ".env"
    save_settings({"language": "it", "gemini_api_key": "k" * 30}, env)
    said: list[str] = ["Sole, 12 gradi."]

    class Worker:
        def __init__(self, _key: str, task: str, *_a: Any, calendars: list[str], **_k: Any) -> None:
            seen.append(calendars)
            self.task, self.diary, self.desk = task, [], SimpleNamespace(close=lambda: None)
            tasks.append(task)

        def run(self, _light: bool) -> str:
            if said[0] == "wait":
                over.wait(3)
                raise InterruptedError
            return said[0]

    tasks: list[str] = []
    seen: list[list[str]] = []
    import threading

    over = threading.Event()
    monkeypatch.setattr(flash, "Worker", Worker)
    phone, notes = FakePhone(), []  # type: ignore[var-annotated]
    work = jobs.Jobs(lambda: load_settings(env))
    run = runner.Runner(lambda: env, work, phone, lambda title, text: notes.append((title, text)))
    return SimpleNamespace(env=env, phone=phone, work=work, run=run, notes=notes, said=said, tasks=tasks, over=over, seen=seen)


def play(desk: Any, until: Any, seconds: float = 6) -> None:
    async def story() -> None:
        going = asyncio.create_task(desk.run.run())
        end = time.monotonic() + seconds
        while not until() and time.monotonic() < end:
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        going.cancel()
        await desk.run.stop()

    asyncio.run(story())
    assert until(), (desk.phone.received, desk.notes, store.listing())


def overdue(minutes: float, **plan: Any) -> dict[str, Any]:
    """A plan whose time has just passed."""
    then = datetime.now() - timedelta(minutes=minutes)
    made = store.add(at=f"{then:%H:%M}", now=then - timedelta(minutes=5), **plan)
    if then.date() != datetime.now().date():
        pytest.skip("just after midnight")
    return made


def test_the_morning_report_reaches_telegram(desk: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    save_settings({"telegram_token": "1:a", "telegram_chat": 7, "calendars": ADDRESS}, desk.env)
    today, tries = datetime.now(), [0]

    def fetch(_a: str) -> Any:
        tries[0] += 1
        if tries[0] < 4:  # the PC has just been turned on: no network yet
            raise calendars.CalendarError("network")
        return calendars.parse(ics(f"UID:1\nSUMMARY:Dentista\nDTSTART:{today:%Y%m%d}T150000\nDTEND:{today:%Y%m%d}T160000"))

    monkeypatch.setattr(calendars, "fetch", fetch)
    desk.phone.state, desk.phone.fails = "connected", 1
    plan = overdue(1, what="report", text="il meteo di Roma")
    play(desk, lambda: desk.phone.received)
    message = desk.phone.received[0]
    assert "15:00–16:00  Dentista" in message and message.endswith("Sole, 12 gradi.") and len(desk.phone.received) == 1
    assert "il meteo di Roma" in desk.tasks[0] and "Dentista" not in desk.tasks[0] and desk.seen == [[]], "the appointments do not go through a model"
    kept = store.listing()[0]
    assert kept["id"] == plan["id"] and kept["outcome"]["ok"] and not kept["running"]
    assert desk.work.take_news() == [] and desk.notes == [], "said once, and where it was wanted"


def test_a_job_goes_by_mail_and_falls_back_here(desk: Any, smtp: type[FakeSmtp]) -> None:
    save_settings({"mail_address": "me@gmail.com", "mail_password": mail.lock("abcd")}, desk.env)
    overdue(1, what="job", text="Controlla lo spazio sul disco")
    play(desk, lambda: smtp.sent)
    assert "Controlla lo spazio" in smtp.sent[0]["Subject"] and "Sole, 12 gradi." in smtp.sent[0].get_content()
    smtp.error = smtplib.SMTPAuthenticationError(535, b"no")
    store.change(store.listing()[0]["id"], asked=True)
    play(desk, lambda: desk.notes)
    assert "La casella rifiuta la password" in desk.notes[0][1] and "Sole, 12 gradi." in desk.notes[0][1]
    news = desk.work.take_news()[0]
    assert news["type"] == "plan_ended" and not store.listing()[0]["outcome"]["ok"]
    assert [n["title"][:18] for n in desk.run.take_unseen()] == ["Lavoro pianificato"] and desk.run.take_unseen() == []


def test_missed_plans(desk: Any) -> None:
    save_settings({"telegram_token": "1:a", "telegram_chat": 7}, desk.env)
    then = datetime.now() - timedelta(days=2)
    for plan in ({"what": "report"}, {"what": "job", "text": "Riavvia il server di prova", "only_on_time": True}, {"what": "job", "text": "Prepara il riepilogo"}, {"what": "reminder", "text": "Bollette"}):
        store.add(at=f"{then:%H:%M}", on_date=f"{then:%Y-%m-%d}", now=then - timedelta(minutes=5), **plan)
    play(desk, lambda: len(desk.phone.received) >= 2 and reminders.listing())
    assert desk.tasks == ["Prepara il riepilogo"], "neither the old report nor what had to be on time"
    assert any("va fatto solo in orario" in m for m in desk.phone.received) and any("il PC era spento" in m and "Sole" in m for m in desk.phone.received)
    assert reminders.listing()[0]["text"].startswith("Bollette (Era per le")
    assert all(not p["running"] for p in store.listing())


def test_closed_half_way(desk: Any) -> None:
    save_settings({"telegram_token": "1:a", "telegram_chat": 7}, desk.env)
    job = store.add("job", "Aggiorna il sito", at="03:00")
    report = store.add("report", at="03:00")
    for plan in (job, report):
        store.change(plan["id"], running="2026-01-01T03:00:00")
    play(desk, lambda: len(desk.phone.received) == 2)
    assert desk.tasks == [] and any("Interrotto" in m for m in desk.phone.received) and any("Buon" in m for m in desk.phone.received)


def test_a_slow_extra_does_not_hold_the_report_and_a_stop_is_silent(desk: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    save_settings({"telegram_token": "1:a", "telegram_chat": 7}, desk.env)
    monkeypatch.setattr(runner, "EXTRA_SECONDS", 0.2)
    desk.said[0] = "wait"
    overdue(1, what="report", text="le notizie")
    play(desk, lambda: desk.phone.received)
    assert "troppo tempo" in desk.phone.received[0]
    desk.over.set()
    desk.over.clear()
    overdue(1, what="job", text="Un lavoro molto lungo")

    async def story() -> None:
        going = asyncio.create_task(desk.run.run())
        while not desk.work.running():
            await asyncio.sleep(0.02)
        desk.work.stop_all()
        desk.over.set()
        await asyncio.sleep(1.2)
        going.cancel()
        await desk.run.stop()

    asyncio.run(story())
    assert len(desk.phone.received) == 1 and "Fermato da te" in next(p for p in store.listing() if p["what"] == "job")["outcome"]["text"]


# ---------------------------------------------------------------- the assistant and the page


def test_the_assistant_makes_plans(files: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(presence, "silent", False)
    settings = AppSettings(language="it")

    def do(**args: Any) -> dict[str, Any]:
        return asyncio.run(assistant_tools.run("schedule", args, settings))

    made = do(action="set", what="report", time="08:00", days="weekdays")
    assert made["status"] == "ok" and made["result_goes"] == ["here"] and len(made["notes"]) == 2 and "ogni" not in made["plan"]["when"]
    with pytest.raises(ValueError, match="Telegram is not connected"):
        do(action="set", what="report", time="09:00", deliver="telegram")
    assert len(do(action="list")["plans"]) == 1
    assert do(action="run_now", which="resoconto")["status"] == "ok" and store.listing()[0]["asked"]
    do(action="pause", which=made["plan"]["id"])
    assert store.listing()[0]["on"] is False
    assert do(action="cancel", which="resoconto del mattino")["status"] == "ok" and store.listing() == []

    session = live_bridge.LiveBridgeSession(websocket=SimpleNamespace(), settings=settings)  # type: ignore[arg-type]
    job = {"action": "set", "what": "job", "text": "Fai una copia", "time": "03:00", "days": "every_day"}
    assert session.requires_approval("schedule", job) and not session._is_destructive("schedule", job, None)
    assert not session.requires_approval("schedule", {**job, "what": "report"}) and not session.requires_approval("calendar_read", {})
    assert banner.describe("schedule", job, None, "it") == "Farlo da solo, ogni giorno alle 03:00: Fai una copia"
    assert "alle 25" not in banner.describe("schedule", {**job, "time": "25"}, None, "it")
    do(**job)
    assert not session.requires_approval("schedule", job) and session.requires_approval("schedule", {**job, "time": "04:00"}), "already there: refused without asking"


def test_the_page(files: Path, monkeypatch: pytest.MonkeyPatch, smtp: type[FakeSmtp]) -> None:
    env = files / ".env"
    save_settings({"language": "it"}, env)
    app = main.create_app(env_path=env)
    client = TestClient(app)  # not started: nothing is carried out
    monkeypatch.setattr(calendars, "fetch", lambda a, fresh=False: calendars.parse(ics()))
    assert client.post("/api/calendars", json={"action": "add", "address": "ciao"}).json()["reason"] == "format"
    added = client.post("/api/calendars", json={"action": "add", "address": ADDRESS})
    assert added.json()["ok"] and "private" not in added.text and load_settings(env).calendar_addresses == [ADDRESS]
    assert client.post("/api/calendars", json={"action": "add", "address": ADDRESS}).json()["reason"] == "same"
    assert client.post("/api/calendars", json={"action": "remove", "id": added.json()["calendars"][0]["id"]}).json()["calendars"] == []

    smtp.error = smtplib.SMTPAuthenticationError(535, b"no")
    bad = client.post("/api/mail", json={"action": "save", "address": "me@gmail.com", "password": "segreta1"}).json()
    assert bad["reason"] == "refused" and not load_settings(env).mail_address, "what does not work is not saved"
    smtp.error = None
    good = client.post("/api/mail", json={"action": "save", "address": "me@gmail.com", "password": "segreta1"})
    assert good.json()["ok"] and good.json()["mail"]["server"] == "smtp.gmail.com"
    assert "segreta1" not in env.read_text(encoding="utf-8") and load_settings(env).mail_password not in client.get("/api/plans").text

    assert client.post("/api/plans", json={"action": "add", "what": "report", "time": ""}).json()["reason"] == "time"
    plans = client.post("/api/plans", json={"action": "add", "what": "report", "time": "08:00", "days": "weekdays"}).json()["plans"]
    assert plans[0]["next"] and plans[0]["when"] == "dal lunedì al venerdì alle 08:00"
    assert client.post("/api/plans", json={"action": "off", "id": plans[0]["id"]}).json()["plans"][0]["next"] == ""
    app.state.plans._tell_here("Resoconto", "Niente", True)
    assert client.get("/api/plans/news").json()["news"] == [{"title": "Resoconto", "text": "Niente", "ok": True}]
    assert client.post("/api/plans", json={"action": "remove", "id": plans[0]["id"]}).json()["plans"] == []
    assert client.post("/api/mail", json={"action": "forget"}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_settings_keep_what_is_not_theirs(files: Path) -> None:
    env = files / ".env"
    save_settings({"calendars": f"{ADDRESS} https://b.example/x.ics"}, env)
    save_settings({"speech_speed": 1.2}, env)
    assert config.load_settings(env).calendar_addresses == [ADDRESS, "https://b.example/x.ics"]
