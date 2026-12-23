"""Web DOM automation through the Chrome extension or, as a fallback, the DevTools protocol (CDP).

Both transports run the same engine: extension/page_agent.js.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import websockets

from backend.config import PROJECT_ROOT
from backend.tools import win32
from backend.tools.extension_bridge import extension_bridge

DEFAULT_CDP_PORT = 9222
CONSOLE_URL_HINTS = ("127.0.0.1:8765", "localhost:8765")

_AGENT_JS = (PROJECT_ROOT / "extension" / "page_agent.js").read_text(encoding="utf-8")

# Labels and document ids from the last listing: labels feed the safety check ("click 12" on a Delete
# button must still ask), document ids let the page refuse ids that belong to a previous page.
_LABELS: dict[str, str] = {}
_CAPTIONS: dict[str, tuple[str, str]] = {}
_DOCS: dict[str, str] = {}
_closed_until: dict[int, float] = {}


def label_for(target: str | int) -> str | None:
    """Caption behind a numeric id, or None when the id was never listed."""
    return _LABELS.get(str(target).strip())


def caption_for(target: str | int) -> str:
    """Caption for the user: with the text of its row, because twins such as 'Delete' look the same."""
    label, context = _CAPTIONS.get(str(target).strip(), ("", ""))
    return f"{label} ({context})" if label and context and context != label else label


def _remember(result: dict[str, Any]) -> dict[str, Any]:
    docs = result.pop("docs", None)
    doc = result.pop("doc", None)
    if isinstance(result.get("elements"), list):
        _LABELS.clear()
        _CAPTIONS.clear()
        _DOCS.clear()
        _DOCS.update({str(k): str(v) for k, v in (docs or {"0": doc}).items() if v})
    for el in [*(result.get("elements") or []), *(result.get("candidates") or [])]:
        _LABELS[str(el["id"])] = " ".join(str(el.get(k) or "") for k in ("label", "type")).strip()
        _CAPTIONS[str(el["id"])] = (str(el.get("label") or ""), str(el.get("context") or ""))
    return result


async def _port_open(port: int) -> bool:
    """Windows retries refused localhost connections for ~2 s: probe quickly and remember a closed port."""
    if time.monotonic() < _closed_until.get(port, 0.0):
        return False
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), timeout=0.25)
        writer.close()
        return True
    except (OSError, asyncio.TimeoutError):
        _closed_until[port] = time.monotonic() + 3.0
        return False


async def _get_active_page_ws(port: int = DEFAULT_CDP_PORT) -> tuple[str | None, dict[str, Any]]:
    unavailable = {
        "status": "cdp_unavailable",
        "port": port,
        "message": (
            f"No browser bridge: the LiveGravity Chrome extension is not connected and remote debugging is off on port {port}. "
            "Use browser_navigate plus desktop_* tools, or ask the user to load the extension or click 'Chrome CDP'."
        ),
    }
    if not await _port_open(port):
        return None, unavailable
    try:
        async with httpx.AsyncClient(timeout=1.5, trust_env=False, verify=False) as client:
            resp = await client.get(f"http://127.0.0.1:{port}/json/list")
            resp.raise_for_status()
            pages = resp.json()
    except Exception as exc:
        return None, {**unavailable, "detail": str(exc)}

    # Chrome lists the most recently used tab first
    for page in pages:
        url = str(page.get("url", ""))
        if (
            page.get("type") == "page"
            and page.get("webSocketDebuggerUrl")
            and not url.startswith(("devtools://", "chrome-extension://"))
            and not any(hint in url for hint in CONSOLE_URL_HINTS)
        ):
            return str(page["webSocketDebuggerUrl"]), page
    return None, {"status": "no_page", "message": "No inspectable browser tab found on CDP."}


class _CdpPage:
    """One short-lived DevTools connection, so a click can resolve, press and verify without reconnecting."""

    def __init__(self, ws: Any) -> None:
        self._ws = ws
        self._next_id = 0

    async def call(self, method: str, timeout: float = 8.0, **params: Any) -> dict[str, Any]:
        self._next_id += 1
        msg_id = self._next_id
        await self._ws.send(json.dumps({"id": msg_id, "method": method, "params": params}))
        async with asyncio.timeout(timeout):
            while True:
                msg = json.loads(await self._ws.recv())
                if msg.get("id") == msg_id:
                    if "error" in msg:
                        raise RuntimeError(str(msg["error"].get("message", msg["error"])))
                    return msg.get("result", {})

    async def evaluate(self, expression: str) -> Any:
        res = await self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in res:
            details = res["exceptionDetails"]
            raise RuntimeError(str(details.get("exception", {}).get("description") or details.get("text")))
        return res.get("result", {}).get("value")

    async def agent(self, method: str, *args: Any) -> dict[str, Any]:
        params = ", ".join(json.dumps(a) for a in args)
        value = await self.evaluate(f"{_AGENT_JS}\n__lgAgent.{method}({params})")
        return value if isinstance(value, dict) else {"status": "error", "error": "No script result"}


async def _on_page(port: int, action: Any) -> dict[str, Any]:
    ws_url, info = await _get_active_page_ws(port)
    if not ws_url:
        return info
    try:
        async with websockets.connect(ws_url, max_size=8 * 1024 * 1024, proxy=None, compression=None) as ws:
            return await action(_CdpPage(ws))
    except (RuntimeError, OSError, asyncio.TimeoutError, websockets.WebSocketException) as exc:
        return {"status": "error", "error": f"{type(exc).__name__}: {exc}"}


async def _wait_loaded(page: _CdpPage, timeout: float = 8.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    state: dict[str, Any] = {}
    while time.monotonic() < deadline:
        await asyncio.sleep(0.1)
        try:
            state = await page.evaluate("({ready: document.readyState, url: location.href, title: document.title})") or {}
        except RuntimeError:
            continue  # the old document is being torn down
        if state.get("ready") == "complete":
            break
    return {"url": state.get("url", ""), "title": state.get("title", ""), "loaded": state.get("ready") == "complete"}


async def cdp_status(port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    ws_url, info = await _get_active_page_ws(port)
    return {
        "available": ws_url is not None,
        "port": port,
        "active_tab_title": info.get("title", "") if ws_url else "",
        "active_tab_url": info.get("url", "") if ws_url else "",
    }


async def controls_window(title: str, port: int = DEFAULT_CDP_PORT) -> bool:
    """True when the page shown in that browser window can be driven with the dom_* tools."""
    if extension_bridge.is_connected():
        tabs = (await extension_bridge.call("dom_list_tabs", timeout=2.0)).get("tabs") or []
        shown = [str(t.get("title") or "") for t in tabs if t.get("active")]
    else:
        status = await cdp_status(port)
        shown = [status["active_tab_title"]] if status["available"] else []
    return any(name and title.startswith(name[:60]) for name in shown)


async def dom_list_elements(filter_text: str = "", max_elements: int = 50, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    limit = max(1, min(100, int(max_elements or 50)))
    if extension_bridge.is_connected():
        res = await extension_bridge.call("dom_list_elements", {"filter_text": filter_text or "", "max_elements": limit})
    else:
        res = await _on_page(port, lambda page: page.agent("list", filter_text or "", limit, True))
    return _remember(res)


def _raise_browser_window(title: str) -> None:
    for win in win32.app_windows():
        if win["title"].startswith(title[:60]) and win32.is_browser_hwnd(win["hwnd"]) and not win32.is_console_window(win["hwnd"]):
            win32.force_foreground(win["hwnd"])
            return


async def _show_page(page: _CdpPage) -> bool:
    """Chrome freezes a page that is entirely covered: mouse input then arrives seconds late or gets lost."""
    if await page.evaluate("document.visibilityState") == "visible":
        return True
    await page.call("Page.bringToFront")
    title = await page.evaluate("document.title")
    if title:
        await asyncio.to_thread(_raise_browser_window, str(title))
    for _ in range(20):
        if await page.evaluate("document.visibilityState") == "visible":
            return True
        await asyncio.sleep(0.05)
    return False


async def dom_click(target: str | int, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    if extension_bridge.is_connected():
        return _remember(await extension_bridge.call("dom_click", {"target": target, "docs": _DOCS}, timeout=12.0))

    async def _click(page: _CdpPage) -> dict[str, Any]:
        if not await _show_page(page):
            return await page.agent("click", target, _DOCS.get("0", ""))  # scripted click: needs no visible page
        ready = await page.agent("prepare", target, "click", _DOCS.get("0", ""), True)
        x, y = ready.pop("x", None), ready.pop("y", None)
        ready.pop("local", None)
        if ready.get("status") != "ok":
            return ready
        if ready.get("covered_by"):
            ready.update(
                status="covered",
                message=f"Not clicked: \"{ready['covered_by']}\" is on top of it. Close that overlay first.",
            )
            return ready
        # Real browser input (isTrusted): works on sites that ignore scripted events.
        mouse = {"x": x, "y": y, "button": "left", "clickCount": 1}
        await page.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        await page.call("Input.dispatchMouseEvent", type="mousePressed", **mouse)
        await page.call("Input.dispatchMouseEvent", type="mouseReleased", **mouse)
        before = ready.get("url")
        try:
            shown = await page.evaluate(f"{_AGENT_JS}\n__lgAgent.news(true)")
        except RuntimeError:
            shown = None  # the click opened another page
        if shown:
            ready["screen_now_shows"] = shown
        if ready.pop("checked", None) is not None:  # that was the state before the click
            ready["checked_now"] = await page.evaluate(f"__lgAgent.checkedNow({json.dumps(ready['id'])})")
        ready.update(await _wait_loaded(page))
        ready["navigated"] = ready.get("url") != before
        return ready

    return _remember(await _on_page(port, _click))


async def dom_fill(target: str | int, value: str, press_enter: bool = False, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    if extension_bridge.is_connected():
        res = await extension_bridge.call(
            "dom_fill",
            {"target": target, "value": str(value), "press_enter": press_enter, "docs": _DOCS},
            timeout=12.0,
        )
        return _remember(res)

    async def _fill(page: _CdpPage) -> dict[str, Any]:
        res = await page.agent("fill", target, str(value), False, _DOCS.get("0", ""), True)
        if press_enter and res.get("status") == "ok":
            key = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13}
            await page.call("Input.dispatchKeyEvent", type="keyDown", text="\r", **key)
            await page.call("Input.dispatchKeyEvent", type="keyUp", **key)
            await asyncio.sleep(0.1)
            res.update(await _wait_loaded(page))
        return res

    return _remember(await _on_page(port, _fill))


async def dom_navigate(url: str, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    clean = (url or "").strip()
    if not clean:
        raise ValueError("url must not be empty.")
    if not clean.lower().startswith(("http://", "https://")):
        clean = "https://" + clean
    if extension_bridge.is_connected():
        return await extension_bridge.call("dom_navigate", {"url": clean}, timeout=14.0)

    async def _navigate(page: _CdpPage) -> dict[str, Any]:
        res = await page.call("Page.navigate", url=clean)
        if res.get("errorText"):
            return {"status": "error", "error": res["errorText"], "url": clean}
        return {"status": "ok", "method": "cdp_page_navigate", **await _wait_loaded(page)}

    return await _on_page(port, _navigate)

async def dom_list_tabs() -> dict[str, Any]:
    if not extension_bridge.is_connected():
        return {
            "status": "extension_unavailable",
            "message": "Install and connect the LiveGravity Chrome Extension (extension/) to list/switch tabs in your authenticated Chrome.",
        }
    return await extension_bridge.call("dom_list_tabs")


async def dom_switch_tab(query: str) -> dict[str, Any]:
    if not extension_bridge.is_connected():
        return {
            "status": "extension_unavailable",
            "message": "Install and connect the LiveGravity Chrome Extension (extension/) to switch tabs in your authenticated Chrome.",
        }
    return await extension_bridge.call("dom_switch_tab", {"query": query})


def launch_debug_browser(port: int = DEFAULT_CDP_PORT, start_url: str = "") -> dict[str, Any]:
    candidates = [
        shutil.which("chrome"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    exe = next((c for c in candidates if c and Path(c).exists()), None)
    if not exe:
        return {"status": "error", "error": "Chrome or Edge executable not found."}

    profile_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "LiveGravity-CDP-Profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    args = [
        exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
    ]
    if start_url:
        args.append(start_url)
    subprocess.Popen(args, shell=False)
    return {"status": "ok", "browser": exe, "port": port, "profile_dir": str(profile_dir)}
