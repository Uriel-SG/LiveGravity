"""The report of the day. It is put together here and not by a model: hours and names are the ones in the calendar, and it costs no quota."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from backend import reminders
from backend.plans import calendars
from backend.tools.web import spoken_date

_IT: dict[str, str] = {
    "morning": "Buongiorno!", "afternoon": "Buon pomeriggio!", "evening": "Buonasera!",
    "today": "Oggi, {}", "tomorrow": "Domani, {}", "none": "Nessun impegno in calendario.", "one": "Un impegno, alle {}.", "one_day": "Un impegno, per tutto il giorno.",
    "many": "{} impegni, il primo alle {}.", "many_day": "{} impegni per tutto il giorno.", "all_day": "Tutto il giorno", "until": "fino alle {}", "from": "dalle {}", "untitled": "(senza titolo)",
    "overlap": "⚠️ Si sovrappongono: «{}» e «{}».", "reminders": "Promemoria", "next_none": "Domani: niente in calendario.", "next": "Domani: {}, dalle {} («{}»).",
    "next_day": "Domani: {}.", "count_one": "un impegno", "count": "{} impegni",
    "no_calendar": "Nessun calendario collegato: aggiungilo nelle Impostazioni, sotto «Pianificazioni».",
    "network": "⚠️ Non sono riuscito a leggere il calendario: manca la connessione, o il servizio non risponde.",
    "refused": "⚠️ Il calendario non accetta più il suo indirizzo segreto: ricopialo nelle Impostazioni.",
    "not_calendar": "⚠️ All'indirizzo del calendario non c'è più un calendario: controllalo nelle Impostazioni.",
    "partial": "⚠️ Uno dei calendari non è stato letto: l'elenco può essere incompleto.",
}  # fmt: skip
_EN: dict[str, str] = {
    "morning": "Good morning!", "afternoon": "Good afternoon!", "evening": "Good evening!",
    "today": "Today, {}", "tomorrow": "Tomorrow, {}", "none": "Nothing in the calendar.", "one": "One appointment, at {}.", "one_day": "One appointment, all day.",
    "many": "{} appointments, the first at {}.", "many_day": "{} all-day appointments.", "all_day": "All day", "until": "until {}", "from": "from {}", "untitled": "(no title)",
    "overlap": "⚠️ These overlap: “{}” and “{}”.", "reminders": "Reminders", "next_none": "Tomorrow: nothing in the calendar.", "next": "Tomorrow: {}, from {} (“{}”).",
    "next_day": "Tomorrow: {}.", "count_one": "one appointment", "count": "{} appointments",
    "no_calendar": "No calendar is connected: add one in Settings, under “Scheduled”.",
    "network": "⚠️ I could not read the calendar: there is no connection, or the service does not answer.",
    "refused": "⚠️ The calendar no longer accepts its secret address: copy it again in Settings.",
    "not_calendar": "⚠️ There is no longer a calendar at that address: check it in Settings.",
    "partial": "⚠️ One of the calendars was not read: the list may be incomplete.",
}  # fmt: skip


def spoken_day(day: date, language: str) -> str:
    """'sabato 26 dicembre'."""
    return spoken_date(datetime.combine(day, datetime.min.time()), language).rsplit(",", 1)[0].rsplit(" ", 1)[0]


def _hours(event: dict[str, Any], first: datetime, last: datetime, words: dict[str, str]) -> str:
    start, end = event["start"], event["end"]
    if event["all_day"] or (start <= first and end >= last):
        return words["all_day"]
    if start < first:
        return words["until"].format(f"{end:%H:%M}")
    if end > last:
        return words["from"].format(f"{start:%H:%M}")
    return f"{start:%H:%M}" if end == start else f"{start:%H:%M}–{end:%H:%M}"


def _summary(events: list[dict[str, Any]], words: dict[str, str]) -> str:
    timed = [e for e in events if not e["all_day"]]
    if not events:
        return words["none"]
    if len(events) == 1:
        return words["one"].format(f"{timed[0]['start']:%H:%M}") if timed else words["one_day"]
    return words["many"].format(len(events), f"{timed[0]['start']:%H:%M}") if timed else words["many_day"].format(len(events))


def write(addresses: list[str], language: str, about: str = "today", now: datetime | None = None) -> tuple[str, list[str]]:
    """The text, and why some calendars could not be read: the caller may want to try again."""
    now = now or datetime.now()
    words = _IT if language == "it" else _EN
    day = now.date() + timedelta(days=1 if about == "tomorrow" else 0)
    first = datetime.combine(day, datetime.min.time())
    last = first + timedelta(days=1)
    greeting = words["morning" if now.hour < 13 else "afternoon" if now.hour < 18 else "evening"]
    lines = [f"{greeting} {words[about if about == 'tomorrow' else 'today'].format(spoken_day(day, language))}.", ""]
    problems: list[str] = []
    if addresses:
        events, problems = calendars.look(addresses, first, last)
        coming, _ = calendars.look(addresses, last, last + timedelta(days=1)) if about != "tomorrow" else ([], [])
        if len(problems) == len(addresses):
            lines.append(words[problems[0]] if problems[0] in words else words["network"])
        else:
            if problems:
                lines.append(words["partial"])
            lines.append(_summary(events, words))
            for event in events:
                place = f" ({event['place']})" if event["place"] else ""
                lines.append(f"• {_hours(event, first, last, words)}  {event['title'] or words['untitled']}{place}")
                if event["link"]:
                    lines.append(f"   {event['link']}")
            timed = [e for e in events if not e["all_day"]]
            for one, other in zip(timed, timed[1:], strict=False):
                if other["start"] < one["end"]:
                    lines.append(words["overlap"].format(one["title"] or words["untitled"], other["title"] or words["untitled"]))
            if about != "tomorrow":
                coming = [e for e in coming if e["start"] >= last]  # what goes on from today has been said
                timed = [e for e in coming if not e["all_day"]]
                count = words["count_one"] if len(coming) == 1 else words["count"].format(len(coming))
                tail = words["next"].format(count, f"{timed[0]['start']:%H:%M}", timed[0]["title"] or words["untitled"]) if timed else words["next_day"].format(count)
                lines += ["", tail if coming else words["next_none"]]
    else:
        lines.append(words["no_calendar"])
    noted = [r for r in reminders.listing() if r["at"][:10] == day.isoformat()]
    if noted:
        lines += ["", words["reminders"], *(f"• {r['at'][11:16]}  {r['text']}" for r in noted)]
    return "\n".join(lines), problems
