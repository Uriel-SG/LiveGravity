"""The phone: who is listened to, what is asked, what is sent. Telegram and Gemini are both pretended."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from fastapi.testclient import TestClient

from backend import config, live_bridge, main, presence, reminders
from backend.remote import phone as phone_module
from backend.remote import telegram
from backend.remote.phone import Phone, free_name, write_down
from backend.remote.telegram import Bot, TelegramError, pieces
from backend.tools import extension_bridge, web
from backend.work import jobs, rules

KEY = "123456789:AA" + "k" * 33
ME, STRANGER = 5001, 6002


class FakeBot:
    """Keeps what was sent; `arrive` puts something in the line."""

    def __init__(self, _key: str = "") -> None:
        self.sent: list[dict[str, Any]] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.incoming: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.files: dict[str, bytes] = {}
        self.error: TelegramError | None = None
        self._number = 100

    async def close(self) -> None: ...

    async def call(self, method: str, *_a: Any, **fields: Any) -> Any:
        if self.error:
            raise self.error
        self.calls.append((method, fields))
        return {"username": "my_lg_bot"} if method == "getMe" else {}

    async def updates(self, offset: int, wait: int = 50) -> list[dict[str, Any]]:
        if self.error:
            raise self.error
        self.calls.append(("getUpdates", {"offset": offset}))
        return [] if wait == 0 else [await self.incoming.get()]

    async def say(self, chat: int, text: str, markup: dict[str, Any] | None = None) -> int:
        self._number += 1
        self.sent.append({"chat": chat, "text": text, "markup": markup, "number": self._number})
        return self._number

    async def picture(self, chat: int, image: bytes, caption: str = "", markup: dict[str, Any] | None = None) -> int:
        number = await self.say(chat, caption, markup)
        self.sent[-1]["image"] = image
        return number

    async def document(self, chat: int, path: Path, caption: str = "") -> int:
        number = await self.say(chat, caption)
        self.sent[-1]["file"] = str(path)
        return number

    async def settle(self, chat: int, number: int, text: str, picture: bool) -> None:
        next(m for m in self.sent if m["number"] == number).update(settled=text)

    async def download(self, file_id: str) -> bytes:
        return self.files[file_id]

    def arrive(self, text: str = "", sender: int = ME, kind: str = "private", age: float = 0, **more: Any) -> None:
        message = {"message_id": 1, "date": time.time() - age, "chat": {"id": sender, "type": kind}, "from": {"id": sender}, **({"text": text} if text else {}), **more}
        self.incoming.put_nowait({"update_id": int(time.monotonic_ns()), "message": message})

    def tap(self, answer: str, sender: int = ME, which: int = -1) -> None:
        asked = [m for m in self.sent if (m["markup"] or {}).get("inline_keyboard")][which]
        row = asked["markup"]["inline_keyboard"][0]
        data = row[0 if answer == "yes" else 1]["callback_data"]
        message = {"message_id": asked["number"], "text": asked["text"], "chat": {"id": sender}}
        self.incoming.put_nowait({"update_id": int(time.monotonic_ns()), "callback_query": {"id": "1", "from": {"id": sender}, "data": data, "message": message}})

    @property
    def texts(self) -> list[str]:
        return [m["text"] for m in self.sent]


class FakeLive:
    """Gemini on the other end: answers what the test decides."""

    def __init__(self) -> None:
        self.received: list[str] = []
        self.context: list[str] = []
        self.frames = 0
        self.results: list[dict[str, Any]] = []
        self.out: asyncio.Queue[Any] = asyncio.Queue()
        self.on_text: Any = lambda text: self.says(f"Risposta a: {text}")
        self.configs: list[Any] = []

    def connect(self, model: str, config: Any) -> Any:
        self.configs.append(config)
        live = self

        class Connection:
            async def __aenter__(self) -> FakeLive:
                return live

            async def __aexit__(self, *_a: Any) -> None: ...

        return Connection()

    def says(self, text: str) -> None:
        for piece in (text[:5], text[5:]):
            self.out.put_nowait(SimpleNamespace(server_content=SimpleNamespace(output_transcription=SimpleNamespace(text=piece))))
        self.out.put_nowait(SimpleNamespace(server_content=SimpleNamespace(generation_complete=True)))
        self.out.put_nowait(SimpleNamespace(server_content=SimpleNamespace(turn_complete=True)))

    def uses(self, name: str, **args: Any) -> None:
        self.out.put_nowait(SimpleNamespace(tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id=f"c{time.monotonic_ns()}", name=name, args=args)])))

    async def receive(self) -> AsyncIterator[Any]:
        while True:
            yield await self.out.get()

    async def send_client_content(self, turns: dict[str, Any], turn_complete: bool) -> None:
        text = turns["parts"][0]["text"]
        if turn_complete:
            self.received.append(text)
            self.on_text(text)
        else:
            self.context.append(text)

    async def send_realtime_input(self, **kind: Any) -> None:
        self.frames += "video" in kind

    async def send_tool_response(self, function_responses: list[Any]) -> None:
        self.results.append(function_responses[0].response)
        self.says("Fatto così.")


class Rig:
    def __init__(self, tmp_path: Path, chat: int = ME) -> None:
        self.env = tmp_path / ".env"
        self.env.write_text(f"GEMINI_API_KEY=k\nAPP_LANGUAGE=it\nJOURNAL=off\nTELEGRAM_TOKEN={KEY}\nTELEGRAM_CHAT={chat or ''}\nAGY_WORKSPACE={tmp_path.as_posix()}\n", encoding="utf-8")
        self.work = jobs.Jobs(lambda: config.load_settings(self.env))
        self.pages: Any = []
        self.stops = 0
        self.bots: list[FakeBot] = []
        self.phone = Phone(lambda: self.env, self.work, lambda: self.pages, self._stop, asyncio.Lock(), None, self._bot)

    def _bot(self, key: str) -> Any:
        self.bots.append(FakeBot(key))
        return self.bots[-1]

    async def _stop(self) -> None:
        self.stops += 1
        self.work.stop_all()
        await self.phone.halt()

    @property
    def bot(self) -> FakeBot:
        return self.bots[-1]

    async def until(self, condition: Any, seconds: float = 6) -> None:
        end = time.monotonic() + seconds
        while not condition():
            assert time.monotonic() < end, f"never happened; sent: {self.bot.texts}"
            await asyncio.sleep(0.02)


@pytest.fixture()
def live(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeLive:
    fake = FakeLive()
    monkeypatch.setattr(live_bridge.genai, "Client", lambda **_k: SimpleNamespace(aio=SimpleNamespace(live=fake)))
    monkeypatch.setattr(phone_module.win32, "is_session_locked", lambda: False)
    monkeypatch.setattr(phone_module.desktop, "capture_live_jpeg_bytes", lambda: b"frame")
    monkeypatch.setattr(live_bridge.desktop, "unpark_mouse", lambda: None)
    monkeypatch.setattr(reminders, "REMINDERS_FILE", tmp_path / "reminders.json")
    monkeypatch.setattr(jobs, "FOLDER", tmp_path / "jobs")
    monkeypatch.setattr(phone_module, "FILES", tmp_path / "Telegram")
    return fake


def play(story: Any) -> None:
    asyncio.run(asyncio.wait_for(story, 40))


async def begin(rig: Rig) -> None:
    await rig.phone.start()
    await rig.until(lambda: rig.phone.state in {"connected", "pairing"})


# ------------------------------------------------------------------ who is listened to


def test_only_the_chat_with_the_code_is_accepted(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path, chat=0)
        await begin(rig)
        code = rig.phone.shown()["code"]
        assert rig.phone.state == "pairing" and len(code) == 6 and code in rig.phone.shown()["link"]
        rig.bot.arrive("ciao", STRANGER)
        rig.bot.arrive("111111", STRANGER)
        rig.bot.arrive(code, STRANGER, kind="group")
        await rig.until(lambda: len(rig.bot.sent) == 2)
        assert not rig.phone.shown()["paired"] and all("codice" in t for t in rig.bot.texts)
        rig.bot.arrive(f"/start {code}")
        await rig.until(lambda: rig.phone.connected)
        assert config.load_settings(rig.env).telegram_chat == ME and rig.phone.shown()["code"] == ""
        await rig.until(lambda: any(m == "setMyCommands" for m, _ in rig.bot.calls))
        sent = len(rig.bot.sent)
        for text in ("apri il blocco note", code, "/schermo", "/stop"):
            rig.bot.arrive(text, STRANGER)
        rig.bot.arrive("apri", ME, kind="group")
        rig.bot.arrive("ciao")
        await rig.until(lambda: len(rig.bot.sent) > sent)
        assert live.received == ["ciao"] and rig.stops == 0 and {m["chat"] for m in rig.bot.sent[2:]} == {ME}
        await rig.phone.stop()

    play(story())


def test_guessing_the_code_changes_it(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path, chat=0)
        await begin(rig)
        first = rig.phone.shown()["code"]
        for _ in range(phone_module.MAX_WRONG):
            rig.bot.arrive("000000", STRANGER)
        await rig.until(lambda: len(rig.bot.sent) == phone_module.MAX_WRONG)
        assert rig.phone.shown()["code"] != first
        rig.phone._code_until = 0
        rig.bot.arrive(rig.phone._code, STRANGER)
        await rig.until(lambda: len(rig.bot.sent) == phone_module.MAX_WRONG + 1)
        assert not rig.phone.shown()["paired"] and rig.phone.shown()["code"] == ""
        await rig.phone.stop()

    play(story())


def test_a_key_is_tried_before_it_is_saved(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        assert (await rig.phone.connect("not a key"))["reason"] == "format"
        make = rig._bot

        def refused(key: str) -> Any:
            bot = make(key)
            bot.error = TelegramError(401, "Unauthorized")
            return bot

        rig.phone._make_bot = refused
        assert (await rig.phone.connect("987654321:AA" + "z" * 33))["reason"] == "refused"
        assert config.load_settings(rig.env).telegram_token == KEY
        rig.phone._make_bot = make
        result = await rig.phone.connect("987654321:AA" + "z" * 33)
        assert result["ok"] and result["bot"] == "my_lg_bot" and result["code"] and KEY not in str(result) and "zzz" not in str(result)
        assert config.load_settings(rig.env).telegram_chat == 0, "a new bot does not inherit the old chat"
        await rig.phone.forget()
        assert config.load_settings(rig.env).telegram_token == "" and rig.phone.shown()["state"] == "off"

    play(story())


@pytest.mark.parametrize(("code", "state"), [(401, "refused"), (409, "conflict"), (0, "offline")])
def test_what_is_wrong_with_the_line_is_known(live: FakeLive, tmp_path: Path, code: int, state: str) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        make = rig._bot

        def broken(key: str) -> Any:
            bot = make(key)
            bot.error = TelegramError(code, "x")
            return bot

        rig.phone._make_bot = broken
        await rig.phone.start()
        await rig.until(lambda: rig.phone.state == state)
        if code != 401:  # it comes back by itself
            rig.bot.error = None
            await rig.until(lambda: rig.phone.connected)
        await rig.phone.stop()

    play(story())


# ------------------------------------------------------------------ conversation


def test_a_message_becomes_a_conversation_and_the_next_one_goes_on(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        rig.bot.arrive("che ore sono?")
        await rig.until(lambda: rig.bot.texts == ["Risposta a: che ore sono?"])
        rig.bot.arrive("e domani?")
        await rig.until(lambda: len(rig.bot.sent) == 2)
        assert len(live.configs) == 1 and live.frames == 2
        instruction = str(live.configs[0].system_instruction)
        assert "LONTANO DAL PC" in instruction and live.configs[0].tools[0].function_declarations[-1].name == "phone_send"
        rig.bot.arrive("/nuova")
        await rig.until(lambda: len(rig.bot.sent) == 3)
        rig.bot.arrive("ciao")
        await rig.until(lambda: len(rig.bot.sent) == 4)
        assert len(live.configs) == 2 and not any("che ore sono" in c for c in live.context), "a new conversation forgets"
        await rig.phone.hang_up()
        rig.bot.arrive("ancora io")
        await rig.until(lambda: len(rig.bot.sent) == 5)
        assert any("Risposta a: ciao" in c for c in live.context), "one closed by itself is remembered"
        await rig.phone.stop()

    play(story())


def test_the_locked_pc_is_told_to_the_assistant(live: FakeLive, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        monkeypatch.setattr(phone_module.win32, "is_session_locked", lambda: True)
        await begin(rig)
        rig.bot.arrive("che c'è sullo schermo?")
        await rig.until(lambda: len(rig.bot.sent) == 1)
        assert any("LOCKED" in c for c in live.context) and live.frames == 0
        rig.bot.arrive("/schermo")
        await rig.until(lambda: len(rig.bot.sent) == 2)
        assert "bloccato" in rig.bot.texts[-1] and "image" not in rig.bot.sent[-1]
        await rig.phone.stop()

    play(story())


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_what_matters_is_asked_with_buttons(live: FakeLive, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    ran: list[str] = []

    async def shell_run(command: str, **_k: Any) -> dict[str, Any]:
        ran.append(command)
        return {"status": "ok"}

    monkeypatch.setattr(live_bridge.shell, "shell_run", shell_run)
    command = "Get-ChildItem C:\\ " + "x" * 900

    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        live.on_text = lambda _t: live.uses("shell_run", command=command)
        rig.bot.arrive("elenca i file")
        await rig.until(lambda: len(rig.bot.sent) == 1)
        assert command in rig.bot.texts[0], "the whole command is shown"
        rig.bot.tap("yes", sender=STRANGER)
        await asyncio.sleep(0.1)
        assert not ran and not live.results
        rig.bot.tap(answer)
        await rig.until(lambda: bool(live.results))
        assert ran == ([command] if answer == "yes" else [])
        assert live.results[0]["status"] == ("ok" if answer == "yes" else "rejected_by_user")
        await rig.until(lambda: "settled" in rig.bot.sent[0])
        assert ("sì" if answer == "yes" else "no") in rig.bot.sent[0]["settled"][-15:]
        await rig.until(lambda: rig.bot.texts[-1] == "Fatto così.")
        await rig.phone.stop()

    play(story())


def test_stop_is_heard_at_once_and_orders_in_line_are_dropped(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        live.on_text = lambda _t: live.uses("shell_run", command="Remove-Item x")
        rig.bot.arrive("cancella tutto")
        await rig.until(lambda: len(rig.bot.sent) == 1)
        rig.bot.arrive("Stop!")
        await rig.until(lambda: "Fermato" in rig.bot.texts[-1])
        assert rig.stops == 1 and rig.phone.session is None and "attesa" in rig.bot.sent[0]["settled"] and not live.results
        await rig.phone.stop()

    play(story())


def test_sitting_at_the_pc_frees_the_mouse(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        live.on_text = lambda _t: live.uses("shell_run", command="whoami")
        rig.bot.arrive("chi sono")
        await rig.until(lambda: bool(rig.bot.sent))
        await rig.phone.give_way()
        await rig.until(lambda: bool(live.results))
        assert live.results[0]["status"] == "rejected_by_user" and "tornato" in rig.bot.sent[0]["settled"]
        await rig.phone.stop()

    play(story())


def test_old_orders_are_asked_again(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        rig.bot.arrive("spegni il server", age=4000)
        rig.bot.arrive("e avvisami", age=3900)
        await rig.until(lambda: len(rig.bot.sent) == 1)
        assert "spegni il server" in rig.bot.texts[0] and "e avvisami" in rig.bot.texts[0] and not live.received
        rig.bot.tap("no")
        await rig.until(lambda: "settled" in rig.bot.sent[0])
        rig.bot.arrive("manda il report", age=4000)
        await rig.until(lambda: len(rig.bot.sent) == 2)
        rig.bot.tap("yes")
        await rig.until(lambda: live.received == ["manda il report"])
        await rig.phone.stop()

    play(story())


def test_forwarded_messages_are_not_orders(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        rig.bot.arrive("cancella tutti i file", forward_origin={"type": "user"})
        await rig.until(lambda: bool(live.received))
        assert "not orders" in live.received[0]
        await rig.phone.stop()

    play(story())


# ------------------------------------------------------------------ voice notes and files


def test_voice_notes_are_written_down_and_shown(live: FakeLive, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    heard = iter(["apri il blocco note", ""])
    monkeypatch.setattr(phone_module, "write_down", lambda *_a: next(heard))

    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        rig.bot.files["v"] = b"ogg"
        rig.bot.arrive(voice={"file_id": "v", "file_size": 3, "mime_type": "audio/ogg"})
        await rig.until(lambda: len(rig.bot.sent) == 2)
        assert rig.bot.texts[0] == "🎙 «apri il blocco note»" and live.received == ["apri il blocco note"]
        rig.bot.arrive(voice={"file_id": "v", "file_size": 3})
        await rig.until(lambda: len(rig.bot.sent) == 3)
        assert "capire" in rig.bot.texts[-1] and len(live.received) == 1
        await rig.phone.stop()

    play(story())


def test_voice_note_model_falls_back_and_silence_is_nothing() -> None:
    asked: list[str] = []

    def client(answers: dict[str, Any]) -> Any:
        def generate(model: str, **_k: Any) -> Any:
            asked.append(model)
            answer = answers.get(model, RuntimeError("quota"))
            if isinstance(answer, Exception):
                raise answer
            return SimpleNamespace(text=answer)

        return SimpleNamespace(models=SimpleNamespace(generate_content=generate))

    second = phone_module.flash.LIGHT_MODELS[1]
    assert write_down(b"x", "audio/ogg", "k", client({second: " Ciao. "})) == "Ciao." and asked[-1] == second
    assert write_down(b"x", "audio/ogg", "k", client({second: "-"})) == ""
    assert write_down(b"x", "audio/ogg", "k", client({})) == ""


def test_files_from_the_phone_are_saved_and_explained(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        await begin(rig)
        rig.bot.files["f"] = b"hello"
        rig.bot.arrive(document={"file_id": "f", "file_name": "..\\..\\conti.txt", "file_size": 5})
        await rig.until(lambda: len(rig.bot.sent) == 1)
        saved = list((tmp_path / "Telegram").iterdir())
        assert len(saved) == 1 and saved[0].read_bytes() == b"hello" and str(saved[0]) in rig.bot.texts[0] and not live.received
        rig.bot.arrive(document={"file_id": "f", "file_name": "a.txt", "file_size": 5}, caption="riassumilo")
        await rig.until(lambda: bool(live.received))
        assert "riassumilo" in live.received[0] and "a.txt" in live.received[0] and any("conti.txt" in c for c in live.context)
        rig.bot.arrive(document={"file_id": "f", "file_name": "b.iso", "file_size": 90_000_000}, caption="x")
        await rig.until(lambda: "20 MB" in rig.bot.texts[-1])
        await rig.phone.stop()

    play(story())


def test_names_never_lead_elsewhere(tmp_path: Path) -> None:
    for name in ("../../x.txt", "C:\\Windows\\x.txt", "con.txt", "  ", "a\x00b:c?.txt"):
        assert free_name(tmp_path, name).parent == tmp_path
    (tmp_path / "a.txt").write_text("1")
    assert free_name(tmp_path, "a.txt").name == "a (2).txt" and not free_name(tmp_path, "CON.txt").name.lower().startswith("con.")


def test_phone_send_refuses_keys_and_missing_files(live: FakeLive, tmp_path: Path) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        assert (await rig.phone.send("x"))["status"] == "error"
        await begin(rig)
        (tmp_path / "report.pdf").write_bytes(b"x")
        good = await rig.phone.send("ecco", str(tmp_path / "report.pdf"))
        assert good["status"] == "ok" and rig.bot.sent[-1]["file"].endswith("report.pdf")
        for bad in (str(rig.env), str(tmp_path), "report.pdf", str(tmp_path / "no.pdf")):
            assert (await rig.phone.send("", bad))["status"] == "error"
        assert len(rig.bot.sent) == 1
        await rig.phone.stop()

    play(story())


# ------------------------------------------------------------------ jobs and reminders


def test_a_job_from_the_phone_asks_and_reports_there(live: FakeLive, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Worker:
        def __init__(self, *a: Any, **_k: Any) -> None:
            self.ask, self.question, self.diary, self.desk = a[6], a[7], [], SimpleNamespace(close=lambda: None)

        def run(self, _light: bool) -> str:
            yes = self.ask("rm -rf /var/www/old", "danger")
            port = self.question("Quale porta?")
            return f"Finito: {yes}, porta {port}."

    monkeypatch.setattr(jobs.flash, "Worker", Worker)

    async def story() -> None:
        rig = Rig(tmp_path)
        page = SimpleNamespace(heard_at=time.monotonic(), active_tool_tasks={})
        rig.pages.append(page)  # somebody is speaking at the PC: what was asked from the phone still goes to the phone
        await begin(rig)
        rig.work.start("Pulisci il server e apri la porta", "complex", origin="phone")
        await rig.until(lambda: len(rig.bot.sent) == 1)
        assert "⚠️" in rig.bot.texts[0] and "rm -rf /var/www/old" in rig.bot.texts[0]
        rig.bot.tap("yes")
        await rig.until(lambda: len(rig.bot.sent) == 2)
        assert rig.bot.sent[1]["markup"] == {"force_reply": True}
        rig.bot.arrive("8080", reply_to_message={"message_id": rig.bot.sent[1]["number"]})
        await rig.until(lambda: any("Finito: True, porta 8080" in t for t in rig.bot.texts))
        assert rig.work.take_news() == [] and not live.received
        sent = len(rig.bot.sent)
        rig.work.start("Un lavoro chiesto a voce al PC", "complex")
        await asyncio.sleep(0.4)
        assert len(rig.bot.sent) == sent, "the user is there: the banner asks"
        rig.pages.clear()
        rig.work.stop_all()
        await rig.phone.stop()

    play(story())


def test_reminders_reach_whoever_is_away(live: FakeLive, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def story() -> None:
        rig = Rig(tmp_path)
        page = SimpleNamespace(heard_at=time.monotonic(), active_tool_tasks={})
        rig.pages.append(page)
        await begin(rig)
        assert not rig.phone.takes_over()
        page.heard_at = time.monotonic() - 9999
        monkeypatch.setattr(phone_module.win32, "idle_seconds", lambda: 4.0)
        assert not rig.phone.takes_over(), "the mouse is moving"
        monkeypatch.setattr(phone_module.win32, "idle_seconds", lambda: 4000.0)
        assert rig.phone.takes_over()
        reminders.add("prendere la torta", minutes=0.0001)
        await asyncio.sleep(1.1)
        await rig.until(lambda: any("torta" in t for t in rig.bot.texts))
        assert reminders.listing() == []
        await rig.phone.stop()

    play(story())


# ------------------------------------------------------------------ Telegram itself


def test_the_key_never_ends_up_in_an_error() -> None:
    async def story() -> None:
        def broken(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(f"cannot reach {request.url}")

        bot = Bot(KEY, httpx.AsyncClient(transport=httpx.MockTransport(broken)))
        with pytest.raises(TelegramError) as caught:
            await bot.call("getMe")
        assert KEY not in str(caught.value) and caught.value.code == 0 and caught.value.__cause__ is None
        with pytest.raises(TelegramError) as caught:
            await bot.updates(0)
        assert KEY not in repr(caught.value)

    play(story())


def test_requests_have_the_form_telegram_expects(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, dict[str, str]]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = dict(httpx.QueryParams(request.content.decode())) if b"form-data" not in request.content else {}
        seen.append((request.url.path.split("/")[-1], body))
        if len(seen) == 1:
            return httpx.Response(429, json={"ok": False, "error_code": 429, "description": "slow", "parameters": {"retry_after": 0.01}})
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7} if seen[-1][0] != "getUpdates" else [{"update_id": 3}]})

    async def story() -> None:
        bot = Bot(KEY, httpx.AsyncClient(transport=httpx.MockTransport(answer)))
        assert await bot.say(5, "a" * 9000, telegram.buttons([("Sì", "y:1")])) == 7
        assert await bot.updates(12, 30) == [{"update_id": 3}]

    play(story())
    texts = [b for m, b in seen[1:] if m == "sendMessage"]
    assert len(texts) == 3 and "reply_markup" not in texts[0] and json.loads(texts[2]["reply_markup"])["inline_keyboard"][0][0]["callback_data"] == "y:1"
    assert seen[-1][1]["timeout"] == "30" and seen[-1][1]["offset"] == "12"


def test_long_texts_are_cut_at_the_end_of_a_line() -> None:
    text = "\n".join(["riga " * 20] * 100)
    parts = pieces(text)
    assert all(len(p) <= telegram.MAX_TEXT for p in parts) and "".join("".join(parts).split()) == "".join(text.split())
    assert pieces("") == [] and pieces("x" * 9000)[0] == "x" * telegram.MAX_TEXT


def test_the_keys_of_telegram_and_gemini_are_hidden() -> None:
    for key in (KEY, "AQ." + "Ab8" * 14, "AIza" + "x" * 35):
        assert key not in rules.scrub(f"token={key} fine")


# ------------------------------------------------------------------ staying without the window


def test_start_with_windows_is_a_shortcut_of_ours(tmp_path: Path) -> None:
    link = tmp_path / presence.LINK_NAME
    link.write_bytes(b"the user's own shortcut")
    presence.set_autostart(False, tmp_path)
    assert link.exists(), "a shortcut made by the user is not ours to remove"
    link.unlink()
    assert presence.set_autostart(True, tmp_path) and presence.BACKGROUND.encode("utf-16-le") in link.read_bytes()
    presence.set_autostart(False, tmp_path)
    assert not link.exists()


def test_settings_of_the_silent_mode(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    assert not config.load_settings(env).silent_mode
    saved = config.save_settings({"silent_mode": True, "autostart": True, "keep_awake": False, "telegram_token": KEY, "telegram_chat": 12}, env)
    assert saved.silent_mode and saved.autostart and not saved.keep_awake and saved.telegram_chat == 12
    assert config.save_settings({"telegram_token": "", "telegram_chat": ""}, env).telegram_chat == 0


def test_the_page_never_receives_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    env = tmp_path / ".env"
    env.write_text(f"TELEGRAM_TOKEN={KEY}\nTELEGRAM_CHAT=77\n", encoding="utf-8")
    client = TestClient(main.create_app(env_path=env))  # not started: nobody is called
    for path in ("/api/phone", "/api/status"):
        assert KEY not in client.get(path).text and "77" not in client.get("/api/phone").text
    assert client.post("/api/phone", json={"action": "connect", "key": "nonsense"}).json() == {"ok": False, "reason": "format"}
    assert client.post("/api/phone", json={"action": "forget"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert config.load_settings(env).telegram_token == KEY
    asked: list[bool] = []
    monkeypatch.setattr(presence, "apply", lambda s: asked.append(s.silent_mode))
    assert client.post("/api/config", json={"silent_mode": True}).json()["silent_mode"] is True and asked == [True]
    client.post("/api/config", json={"speech_speed": 1.1})
    assert asked == [True], "nothing to do for the other settings"


def test_searches_behind_the_scenes_never_touch_the_browser_in_use(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the user's browser was used")

    monkeypatch.setattr(web, "_ask_gemini", lambda *_a: None)
    monkeypatch.setattr(web.desktop, "browser_navigate", never)
    monkeypatch.setattr(web.browser_dom, "dom_navigate", never)
    bridge = extension_bridge.ChromeExtensionBridge()
    monkeypatch.setattr(web.browser_dom, "extension_bridge", bridge)
    nothing = asyncio.run(web.web_search("nginx", "k", "m", quiet=True))
    assert nothing["status"] == "error" and "extension" in nothing["error"]
    asked: list[str] = []

    async def call(method: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
        asked.append(params["url"])
        text = "unusual traffic " * 40 if "google" in params["url"] else "nginx documentation " * 40
        return {"status": "ok", "text": text, "links": [{"title": "nginx", "url": "https://nginx.org"}]}

    monkeypatch.setattr(bridge, "is_connected", lambda: True)
    monkeypatch.setattr(bridge, "call", call)
    found = asyncio.run(web.web_search("nginx", "k", "m", quiet=True))
    assert found["status"] == "ok" and found["links"] and len(asked) == 2 and "bing" in asked[1]


def test_a_job_can_use_the_extension_from_its_own_thread() -> None:
    bridge = extension_bridge.ChromeExtensionBridge()

    class Socket:
        def __init__(self) -> None:
            self.inbox: asyncio.Queue[str] = asyncio.Queue()

        async def accept(self) -> None: ...

        async def receive_text(self) -> str:
            return await self.inbox.get()

        async def send_text(self, raw: str) -> None:
            sent = json.loads(raw)
            if "id" in sent:
                self.inbox.put_nowait(json.dumps({"type": "response", "id": sent["id"], "result": {"status": "ok", "text": sent["method"]}}))

    async def story() -> None:
        line = asyncio.create_task(bridge.handle_websocket(Socket()))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        result = await asyncio.to_thread(lambda: asyncio.run(bridge.call("read_quietly", {"url": "https://x"}, timeout=3)))
        assert result == {"status": "ok", "text": "read_quietly"}
        line.cancel()

    play(story())
