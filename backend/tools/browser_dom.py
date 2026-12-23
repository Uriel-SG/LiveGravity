from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx
import websockets

from backend.tools.extension_bridge import extension_bridge

DEFAULT_CDP_PORT = 9222

_INSPECT_DOM_JS = r"""
(() => {
  const filterText = __FILTER__;
  const maxItems = __MAX__;
  const selector = [
    'a[href]', 'button', 'input:not([type="hidden"])', 'textarea', 'select',
    '[role="button"]', '[role="link"]', '[role="textbox"]', '[role="searchbox"]',
    '[role="combobox"]', '[role="tab"]', '[role="menuitem"]', '[contenteditable="true"]'
  ].join(',');

  const nodes = Array.from(document.querySelectorAll(selector));
  const out = [];
  let idx = 0;

  for (const el of nodes) {
    if (out.length >= maxItems) break;
    const rect = el.getBoundingClientRect();
    const style = window.getComputedStyle(el);
    if (rect.width < 4 || rect.height < 4 || style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') {
      continue;
    }
    if (rect.bottom < 0 || rect.top > window.innerHeight || rect.right < 0 || rect.left > window.innerWidth) {
      continue;
    }

    let label = (
      el.getAttribute('aria-label') ||
      el.getAttribute('placeholder') ||
      el.getAttribute('title') ||
      el.getAttribute('name') ||
      ''
    ).trim();

    if (!label && el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) label = (lbl.innerText || '').trim();
    }
    if (!label) {
      label = (el.innerText || el.textContent || el.value || '').replace(/\s+/g, ' ').trim();
    }
    label = label.slice(0, 100);

    if (filterText && !label.toLowerCase().includes(filterText) && !(el.id || '').toLowerCase().includes(filterText)) {
      continue;
    }

    idx += 1;
    el.setAttribute('data-lg-id', String(idx));
    out.push({
      id: idx,
      tag: el.tagName.toLowerCase(),
      type: (el.getAttribute('type') || el.getAttribute('role') || '').toLowerCase(),
      label,
      value: (typeof el.value === 'string' ? el.value : '').slice(0, 80),
      disabled: Boolean(el.disabled),
    });
  }
  return {
    url: location.href,
    title: document.title,
    count: out.length,
    elements: out,
  };
})()
"""

_CLICK_DOM_JS = r"""
(() => {
  const target = __TARGET__;
  let el = null;
  if (typeof target === 'number' || /^\d+$/.test(String(target))) {
    el = document.querySelector(`[data-lg-id="${String(target)}"]`);
  }
  if (!el) {
    const q = String(target).trim().toLowerCase();
    const candidates = Array.from(document.querySelectorAll(
      'button, a[href], input:not([type="hidden"]), textarea, select, [role="button"], [role="textbox"], [role="searchbox"], [role="tab"], [contenteditable="true"]'
    ));
    let best = null;
    let bestScore = 0;
    for (const c of candidates) {
      const r = c.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      const lbl = (
        c.getAttribute('aria-label') || c.getAttribute('placeholder') ||
        c.getAttribute('title') || c.getAttribute('name') || c.innerText || c.textContent || ''
      ).replace(/\s+/g, ' ').trim().toLowerCase();
      let score = 0;
      if (lbl === q) score = 100;
      else if (lbl.startsWith(q)) score = 70;
      else if (lbl.includes(q)) score = 45;
      if (score > bestScore) { bestScore = score; best = c; }
    }
    el = best;
  }
  if (!el) {
    return { status: 'not_found', target: String(target), url: location.href };
  }
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  el.focus();
  el.click();
  return {
    status: 'ok',
    tag: el.tagName.toLowerCase(),
    label: (el.getAttribute('aria-label') || el.innerText || el.getAttribute('placeholder') || '').replace(/\s+/g, ' ').trim().slice(0, 100),
    url: location.href,
    title: document.title,
  };
})()
"""

_FILL_DOM_JS = r"""
(() => {
  const target = __TARGET__;
  const val = __VALUE__;
  const pressEnter = __ENTER__;

  let el = null;
  if (typeof target === 'number' || /^\d+$/.test(String(target))) {
    el = document.querySelector(`[data-lg-id="${String(target)}"]`);
  }
  if (!el) {
    const q = String(target).trim().toLowerCase();
    const candidates = Array.from(document.querySelectorAll(
      'input:not([type="hidden"]), textarea, select, [role="textbox"], [role="searchbox"], [contenteditable="true"]'
    ));
    let best = null;
    let bestScore = 0;
    for (const c of candidates) {
      const r = c.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      let lbl = (c.getAttribute('aria-label') || c.getAttribute('placeholder') || c.getAttribute('name') || '').trim();
      if (!lbl && c.id) {
        const l = document.querySelector(`label[for="${CSS.escape(c.id)}"]`);
        if (l) lbl = (l.innerText || '').trim();
      }
      const low = lbl.toLowerCase();
      let score = 0;
      if (low === q) score = 100;
      else if (low.startsWith(q)) score = 70;
      else if (low.includes(q)) score = 45;
      if (score > bestScore) { bestScore = score; best = c; }
    }
    el = best;
  }

  if (!el) {
    return { status: 'not_found', target: String(target), url: location.href };
  }

  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  el.focus();

  if (el.isContentEditable) {
    el.textContent = val;
    el.dispatchEvent(new InputEvent('input', { bubbles: true, data: val }));
  } else if (el.tagName.toLowerCase() === 'select') {
    el.value = val;
    el.dispatchEvent(new Event('change', { bubbles: true }));
  } else {
    const proto = el.tagName.toLowerCase() === 'textarea'
      ? window.HTMLTextAreaElement.prototype
      : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (setter) setter.call(el, val);
    else el.value = val;
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  if (pressEnter) {
    el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
    el.dispatchEvent(new KeyboardEvent('keypress', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
    el.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
    if (el.form && typeof el.form.requestSubmit === 'function') {
      try { el.form.requestSubmit(); } catch (_) {}
    }
  }

  const readBack = el.isContentEditable ? (el.textContent || '') : (el.value || '');
  return {
    status: 'ok',
    tag: el.tagName.toLowerCase(),
    verified_value: readBack.slice(0, 120),
    matched: readBack === val,
    url: location.href,
  };
})()
"""


async def _get_active_page_ws(port: int = DEFAULT_CDP_PORT) -> tuple[str | None, dict[str, Any]]:
    url = f"http://127.0.0.1:{port}/json/list"
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            pages = resp.json()
    except Exception as exc:
        return None, {
            "status": "cdp_unavailable",
            "port": port,
            "message": (
                f"Chrome/Edge remote debugging is not active on port {port} ({exc}). "
                "Click 'Launch Chrome CDP' in LiveGravity or start Chrome with --remote-debugging-port=9222."
            ),
        }

    # Pick first regular non-LiveGravity web page tab if available
    candidates = [
        p for p in pages
        if p.get("type") == "page"
        and p.get("webSocketDebuggerUrl")
        and not str(p.get("url", "")).startswith("devtools://")
    ]
    non_lg = [p for p in candidates if "127.0.0.1:8765" not in str(p.get("url", "")) and "localhost:8765" not in str(p.get("url", ""))]
    chosen = (non_lg or candidates or [None])[0]
    if not chosen:
        return None, {"status": "no_page", "message": "No inspectable browser tab found on CDP."}
    return str(chosen["webSocketDebuggerUrl"]), chosen


async def _cdp_eval(js_expr: str, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    ws_url, info = await _get_active_page_ws(port)
    if not ws_url:
        return info

    async with websockets.connect(ws_url, max_size=4 * 1024 * 1024) as ws:
        await ws.send(
            json.dumps(
                {
                    "id": 1,
                    "method": "Runtime.evaluate",
                    "params": {"expression": js_expr, "returnByValue": True, "awaitPromise": True},
                }
            )
        )
        while True:
            raw = await ws.recv()
            msg = json.loads(raw)
            if msg.get("id") == 1:
                if "error" in msg:
                    return {"status": "error", "error": str(msg["error"])}
                res = msg.get("result", {}).get("result", {})
                if res.get("subtype") == "error":
                    return {"status": "error", "error": str(res.get("description", "JS evaluation error"))}
                val = res.get("value")
                if isinstance(val, dict):
                    return val
                return {"status": "ok", "value": val}


async def cdp_status(port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    ws_url, info = await _get_active_page_ws(port)
    return {
        "available": ws_url is not None,
        "port": port,
        "active_tab_title": info.get("title", "") if ws_url else "",
        "active_tab_url": info.get("url", "") if ws_url else "",
    }


async def dom_list_elements(filter_text: str = "", max_elements: int = 50, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    if extension_bridge.is_connected():
        return await extension_bridge.call(
            "dom_list_elements",
            {"filter_text": filter_text, "max_elements": max_elements},
        )
    expr = (
        _INSPECT_DOM_JS
        .replace("__FILTER__", json.dumps((filter_text or "").strip().lower()))
        .replace("__MAX__", str(max(1, min(100, int(max_elements)))))
    )
    return await _cdp_eval(expr, port=port)


async def dom_click(target: str | int, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    if extension_bridge.is_connected():
        return await extension_bridge.call("dom_click", {"target": target})
    expr = _CLICK_DOM_JS.replace("__TARGET__", json.dumps(target))
    return await _cdp_eval(expr, port=port)


async def dom_fill(target: str | int, value: str, press_enter: bool = False, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    if extension_bridge.is_connected():
        return await extension_bridge.call(
            "dom_fill",
            {"target": target, "value": value, "press_enter": press_enter},
        )
    expr = (
        _FILL_DOM_JS
        .replace("__TARGET__", json.dumps(target))
        .replace("__VALUE__", json.dumps(str(value)))
        .replace("__ENTER__", "true" if press_enter else "false")
    )
    return await _cdp_eval(expr, port=port)


async def dom_navigate(url: str, port: int = DEFAULT_CDP_PORT) -> dict[str, Any]:
    if extension_bridge.is_connected():
        return await extension_bridge.call("dom_navigate", {"url": url})
    clean = (url or "").strip()
    if not clean:
        raise ValueError("url must not be empty.")
    if not (clean.lower().startswith("http://") or clean.lower().startswith("https://")):
        clean = "https://" + clean

    ws_url, info = await _get_active_page_ws(port)
    if not ws_url:
        return info

    async with websockets.connect(ws_url) as ws:
        await ws.send(json.dumps({"id": 1, "method": "Page.navigate", "params": {"url": clean}}))
        while True:
            msg = json.loads(await ws.recv())
            if msg.get("id") == 1:
                if "error" in msg:
                    return {"status": "error", "error": str(msg["error"])}
                return {"status": "ok", "method": "cdp_page_navigate", "url": clean}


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
