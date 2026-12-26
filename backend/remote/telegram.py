"""The few calls of the Telegram Bot API that are needed. The key is part of every address, so no address ever ends up in an error."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import httpx

API = "https://api.telegram.org"
KEY_RE = re.compile(r"\d{6,12}:[\w-]{30,}")
MAX_TEXT = 4000  # Telegram's limit is 4096
MAX_UPLOAD = 49_000_000
MAX_DOWNLOAD = 20_000_000
WAIT = 50  # seconds a request for new messages stays open: they arrive at once, and an idle line costs nothing


class TelegramError(RuntimeError):
    """`code` is Telegram's: 401 wrong key, 403 blocked by the user, 409 somebody else is reading the same bot, 0 no network."""

    def __init__(self, code: int, text: str, retry_after: float = 0) -> None:
        super().__init__(text)
        self.code, self.retry_after = code, retry_after


def pieces(text: str, size: int = MAX_TEXT) -> list[str]:
    """Long texts in several messages, cut at the end of a line when there is one."""
    left, out = text.strip(), []
    while len(left) > size:
        cut = max(left.rfind("\n", 0, size), left.rfind(" ", 0, size))
        cut = cut if cut > size // 2 else size
        out.append(left[:cut].rstrip())
        left = left[cut:].lstrip()
    return [*out, left] if left else out


def buttons(*rows: list[tuple[str, str]]) -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": text, "callback_data": data} for text, data in row] for row in rows]}


class Bot:
    def __init__(self, key: str, client: httpx.AsyncClient | None = None) -> None:
        self._key = key.strip()
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30, connect=15))

    async def close(self) -> None:
        await self._client.aclose()

    async def call(self, method: str, files: dict[str, Any] | None = None, seconds: float | None = None, **fields: Any) -> Any:
        values = {k: v if isinstance(v, str) else json.dumps(v) for k, v in fields.items() if v is not None}
        more: dict[str, Any] = {"timeout": seconds} if seconds else {}
        for attempt in range(3):
            try:
                reply = await self._client.post(f"{API}/bot{self._key}/{method}", data=values, files=files, **more)
                answer = reply.json()
            except (httpx.HTTPError, ValueError) as exc:
                raise TelegramError(0, type(exc).__name__) from None  # the text of the original error contains the key
            if answer.get("ok"):
                return answer.get("result")
            wait = float((answer.get("parameters") or {}).get("retry_after") or 0)
            if answer.get("error_code") == 429 and 0 < wait <= 30 and attempt < 2 and not files:
                await asyncio.sleep(wait)
                continue
            raise TelegramError(int(answer.get("error_code") or reply.status_code), str(answer.get("description") or "refused"), wait)
        raise TelegramError(429, "Too many requests.")

    async def updates(self, offset: int, wait: int = WAIT) -> list[dict[str, Any]]:
        """Asking from `offset` on also tells Telegram that the earlier ones have arrived: they will not come twice."""
        return list(await self.call("getUpdates", seconds=wait + 15, offset=offset, limit=50, timeout=wait, allowed_updates=["message", "callback_query"]) or [])

    async def say(self, chat: int, text: str, markup: dict[str, Any] | None = None) -> int:
        """Returns the number of the last message, the one that carries the buttons."""
        number, parts = 0, pieces(text)
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            sent = await self.call("sendMessage", chat_id=chat, text=part, link_preview_options={"is_disabled": True}, reply_markup=markup if last else None)
            number = int(sent["message_id"])
        return number

    async def picture(self, chat: int, image: bytes, caption: str = "", markup: dict[str, Any] | None = None) -> int:
        files = {"photo": ("screen.jpg", image, "image/jpeg")}
        return int((await self.call("sendPhoto", files, 90, chat_id=chat, caption=caption[:1000] or None, reply_markup=markup))["message_id"])

    async def document(self, chat: int, path: Path, caption: str = "") -> int:
        with path.open("rb") as file:
            return int((await self.call("sendDocument", {"document": (path.name, file)}, 300, chat_id=chat, caption=caption[:1000] or None))["message_id"])

    async def settle(self, chat: int, number: int, text: str, picture: bool) -> None:
        """The question stays in the chat with its answer, and without buttons."""
        try:
            if picture:
                await self.call("editMessageCaption", chat_id=chat, message_id=number, caption=text[:1000])
            else:
                await self.call("editMessageText", chat_id=chat, message_id=number, text=text[:MAX_TEXT])
        except TelegramError:
            pass  # deleted by the user, or too old

    async def download(self, file_id: str) -> bytes:
        found = await self.call("getFile", file_id=file_id)
        try:
            reply = await self._client.get(f"{API}/file/bot{self._key}/{found['file_path']}", timeout=180)
            reply.raise_for_status()
        except httpx.HTTPError as exc:
            raise TelegramError(0, type(exc).__name__) from None
        return reply.content
