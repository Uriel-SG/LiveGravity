"""The plans, in a file: what to do, when, and where the result goes. A plan missed while the program was closed is found again at the next start."""

from __future__ import annotations

import json
import re
import secrets
import threading
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from backend.config import DATA_DIR

FILE = DATA_DIR / "plans.json"
MAX_PLANS = 40
WHAT = ["report", "job", "reminder"]
WAYS = ["telegram", "email", "here"]
LATE = timedelta(minutes=15)
_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
_GROUPS = {"every_day": range(7), "weekdays": range(5), "weekend": (5, 6)}
_lock = threading.Lock()


class PlanError(ValueError):
    """`reason` is for the page, the words are for the model."""

    def __init__(self, reason: str, words: str) -> None:
        super().__init__(words)
        self.reason = reason


_IT = {
    "every_day": "ogni giorno", "weekdays": "dal lunedì al venerdì", "weekend": "sabato e domenica", "month": "il {} di ogni mese", "first": "il primo di ogni mese", "every": "ogni {}",
    "days": ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"], "at": "{} alle {}", "and": " e ",
}  # fmt: skip
_EN = {
    "every_day": "every day", "weekdays": "Monday to Friday", "weekend": "Saturday and Sunday", "month": "on day {} of every month", "first": "on the 1st of every month", "every": "every {}",
    "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"], "at": "{} at {}", "and": " and ",
}  # fmt: skip


def _load(path: Path | None) -> list[dict[str, Any]]:
    try:
        data = json.loads((path or FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in data if isinstance(p, dict) and p.get("id") and p.get("what") in WHAT and p.get("time")] if isinstance(data, list) else []


def _save(plans: list[dict[str, Any]], path: Path | None) -> None:
    target = path or FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    draft = target.with_suffix(".tmp")
    draft.write_text(json.dumps(plans, ensure_ascii=False, indent=1), encoding="utf-8")
    draft.replace(target)


# ---------------------------------------------------------------- when


def read_days(text: str) -> list[int]:
    """'weekdays', 'mon,thu'... Empty: every day."""
    words = [w for w in re.split(r"[\s,;]+", str(text or "").lower()) if w] or ["every_day"]
    days: set[int] = set()
    for word in words:
        if word in _GROUPS:
            days |= set(_GROUPS[word])
        elif word[:3] in _DAYS:
            days.add(_DAYS.index(word[:3]))
        else:
            raise ValueError(f"'{word}' is not a day: use every_day, weekdays, weekend, or mon, tue, wed, thu, fri, sat, sun.")
    return sorted(days)


def _falls_on(plan: dict[str, Any], day: date) -> bool:
    if plan.get("date"):
        return day.isoformat() == plan["date"]
    if plan.get("month_day"):
        last = (day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        return day.day == min(int(plan["month_day"]), last.day)  # the 31st is the last day of the shorter months
    return day.weekday() in plan.get("days", [])


def _at(plan: dict[str, Any], day: date) -> datetime:
    return datetime.combine(day, time.fromisoformat(plan["time"]))


def previous(plan: dict[str, Any], now: datetime) -> datetime | None:
    if plan.get("date"):
        moment = _at(plan, date.fromisoformat(plan["date"]))
        return moment if moment <= now else None
    days = (now.date() - timedelta(days=back) for back in range(63))
    return next((m for m in (_at(plan, d) for d in days if _falls_on(plan, d)) if m <= now), None)


def following(plan: dict[str, Any], now: datetime) -> datetime | None:
    if plan.get("date"):
        moment = _at(plan, date.fromisoformat(plan["date"]))
        return moment if moment > now else None
    days = (now.date() + timedelta(days=ahead) for ahead in range(63))
    return next((m for m in (_at(plan, d) for d in days if _falls_on(plan, d)) if m > now), None)


def spoken_when(plan: dict[str, Any], language: str) -> str:
    from backend.tools.web import spoken_date

    words = _IT if language == "it" else _EN
    if plan.get("date"):
        return spoken_date(_at(plan, date.fromisoformat(plan["date"])), language)
    if plan.get("month_day"):
        days = words["first" if plan["month_day"] == 1 else "month"].format(plan["month_day"])  # type: ignore[attr-defined]
    else:
        group = next((name for name, members in _GROUPS.items() if list(members) == plan["days"]), "")
        names = [words["days"][d] for d in plan["days"]]
        days = words[group] if group else words["every"].format(", ".join(names[:-1]) + words["and"] + names[-1] if len(names) > 1 else names[0])  # type: ignore[attr-defined, operator]
    return words["at"].format(days, plan["time"])  # type: ignore[attr-defined]


def spoken_request(args: dict[str, Any], language: str) -> str:
    """The time asked for, for the question to the user. What is written wrongly is shown as it is: it will be refused later."""
    plan = {"time": str(args.get("time") or ""), "date": str(args.get("date") or ""), "month_day": args.get("month_day") or 0, "days": []}
    try:
        time.fromisoformat(plan["time"].zfill(5))
        return spoken_when({**plan, "time": plan["time"].zfill(5), "days": read_days(str(args.get("days") or ""))}, language)
    except ValueError:
        return " ".join(str(args.get(k)) for k in ("days", "date", "month_day", "time") if args.get(k))


# ---------------------------------------------------------------- the list


def already(args: dict[str, Any], path: Path | None = None) -> bool:
    """The model sometimes asks twice for what it has just been given: the user must not be asked again."""
    text = " ".join(str(args.get("text") or "").split())
    return any(p["on"] and p["what"] == args.get("what") and p["text"] == text and p["time"] == str(args.get("time") or "").zfill(5) for p in listing(path))


def add(
    what: str, text: str = "", at: str = "", days: str = "", month_day: int = 0, on_date: str = "", deliver: str = "", about: str = "today",
    level: str = "complex", only_on_time: bool = False, path: Path | None = None, now: datetime | None = None, refuse: Callable[[dict[str, Any]], str] | None = None,
) -> dict[str, Any]:  # fmt: skip
    now = now or datetime.now()
    clean = " ".join(str(text or "").split())[:4000]
    if what not in WHAT:
        raise ValueError(f"what must be one of: {', '.join(WHAT)}.")
    if what != "report" and len(clean) < (8 if what == "job" else 1):
        raise PlanError("text", "text must say what to do, with everything that is needed: whoever does it has not heard the user.")
    found = re.fullmatch(r"([01]?\d|2[0-3])[:.]([0-5]\d)", str(at).strip())
    if not found:
        raise PlanError("time", "time must be in the form 08:00.")
    ways = [w for w in re.split(r"[\s,;]+", str(deliver or "").lower()) if w and w != "auto"]
    if any(w not in WAYS for w in ways):
        raise ValueError(f"deliver must be made of: {', '.join(WAYS)}. Empty: the best one available.")
    plan: dict[str, Any] = {
        "id": secrets.token_hex(4), "what": what, "text": clean, "time": f"{int(found.group(1)):02}:{found.group(2)}", "days": [], "month_day": 0, "date": "",
        "deliver": ways, "about": "tomorrow" if about == "tomorrow" else "today", "level": level, "only_on_time": bool(only_on_time), "on": True,
        "last": now.isoformat(timespec="seconds"),
    }  # fmt: skip
    if str(on_date or "").strip():
        try:
            plan["date"] = date.fromisoformat(str(on_date).strip()[:10]).isoformat()
        except ValueError:
            raise PlanError("date", "date must be in the form 2026-03-31.") from None
        if following(plan, now) is None:
            raise PlanError("past", f"That moment is already past: now it is {now:%Y-%m-%d %H:%M}.")
    elif month_day:
        if not 1 <= int(month_day) <= 31:
            raise PlanError("day", "month_day must be from 1 to 31.")
        plan["month_day"] = int(month_day)
    else:
        plan["days"] = read_days(days)
    if refuse is not None and (reason := refuse(plan)):
        raise PlanError("way", reason)
    with _lock:
        plans = [p for p in _load(path) if not _finished(p, now)]
        same = ("what", "text", "time", "days", "month_day", "date", "about")
        if any(p["on"] and all(p.get(k) == plan[k] for k in same) for p in plans):
            raise PlanError("same", "The very same plan is already there.")
        if len(plans) >= MAX_PLANS:
            raise PlanError("many", "Too many plans: cancel some first.")
        _save([*plans, plan], path)
    return plan


def _finished(plan: dict[str, Any], now: datetime) -> bool:
    """Done once and for all, and seen by now."""
    return bool(plan.get("date")) and following(plan, now) is None and not plan.get("running") and now - _at(plan, date.fromisoformat(plan["date"])) > timedelta(days=7)


def listing(path: Path | None = None) -> list[dict[str, Any]]:
    with _lock:
        return _load(path)


def shown(language: str, path: Path | None = None) -> list[dict[str, Any]]:
    from backend.tools.web import spoken_date

    now = datetime.now()
    result = []
    for plan in listing(path):
        coming = following(plan, now) if plan["on"] else None
        result.append({**plan, "when": spoken_when(plan, language), "next": spoken_date(coming, language) if coming else "", "next_at": coming.isoformat() if coming else ""})
    return sorted(result, key=lambda p: (not p["next_at"], p["next_at"]))


def change(ident: str, path: Path | None = None, **fields: Any) -> dict[str, Any] | None:
    with _lock:
        plans = _load(path)
        plan = next((p for p in plans if p["id"] == ident), None)
        if plan is not None:
            if fields.get("on") and not plan["on"]:
                fields["last"] = datetime.now().isoformat(timespec="seconds")  # what passed while it was off is not made up for
            plan.update(fields)
            _save(plans, path)
    return plan


def remove(ident: str, path: Path | None = None) -> bool:
    with _lock:
        plans = _load(path)
        left = [p for p in plans if p["id"] != ident]
        _save(left, path)
    return len(left) < len(plans)


def find(about: str, path: Path | None = None) -> dict[str, Any] | None:
    """By id, or by the words of the only one that matches."""
    from backend.memory import _find

    plans = listing(path)
    by_id = next((p for p in plans if p["id"] == about.strip()), None)
    if by_id or not about.strip():
        return by_id or (plans[0] if len(plans) == 1 else None)
    names = {"report": "report resoconto riepilogo agenda mattino morning day giorno", "job": "job lavoro", "reminder": "reminder promemoria"}
    index = _find([f"{names[p['what']]} {p['text']} {p['time']}" for p in plans], about)
    return None if index is None else plans[index]


def due(now: datetime | None = None, path: Path | None = None) -> list[tuple[dict[str, Any], datetime]]:
    """Those whose time has come, once each however many times they were missed. They are marked first and carried out after:
    whatever goes wrong, nothing is done twice."""
    now = now or datetime.now()
    ready = []
    with _lock:
        plans = _load(path)
        for plan in plans:
            asked = plan.pop("asked", False)
            moment = previous(plan, now) if plan["on"] else None
            if moment is not None and moment.isoformat() > plan["last"]:
                plan["last"] = moment.isoformat(timespec="seconds")
            elif asked:
                moment = now
            else:
                continue
            plan["running"] = now.isoformat(timespec="seconds")
            ready.append((dict(plan), moment))
        if ready:
            _save(plans, path)
    return ready


def ended(ident: str, ok: bool, text: str, path: Path | None = None) -> None:
    change(ident, path, running="", outcome={"at": datetime.now().isoformat(timespec="seconds"), "ok": ok, "text": text[:4000]})


def interrupted(path: Path | None = None) -> list[dict[str, Any]]:
    """At the start: those that were being carried out when the program was closed."""
    return [p for p in listing(path) if p.get("running")]
