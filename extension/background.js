const WS_URL = "ws://127.0.0.1:8765/ws/extension";
let ws = null;
let connected = false;
let reconnectTimer = null;

function setBadge(isConnected) {
  connected = isConnected;
  chrome.action.setBadgeText({ text: isConnected ? "ON" : "" });
  chrome.action.setBadgeBackgroundColor({ color: isConnected ? "#188038" : "#c5221f" });
}

function scheduleReconnect() {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connect();
  }, 3000);
}

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }
  try {
    ws = new WebSocket(WS_URL);
  } catch (_) {
    setBadge(false);
    scheduleReconnect();
    return;
  }

  ws.onopen = () => {
    setBadge(true);
    sendJson({ type: "hello", version: "1.0.0" });
  };

  ws.onclose = () => {
    ws = null;
    setBadge(false);
    scheduleReconnect();
  };

  ws.onerror = () => {
    setBadge(false);
  };

  ws.onmessage = async (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch (_) {
      return;
    }
    if (msg.type === "ping") {
      sendJson({ type: "pong" });
      return;
    }
    if (!msg.id || !msg.method) return;

    try {
      const result = await handleCommand(msg.method, msg.params || {});
      sendJson({ type: "response", id: msg.id, result });
    } catch (err) {
      sendJson({ type: "response", id: msg.id, result: { status: "error", error: String(err && err.message ? err.message : err) } });
    }
  };
}

function sendJson(obj) {
  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(obj));
  }
}

function isLiveGravityUrl(url) {
  const u = String(url || "");
  return u.includes("127.0.0.1:8765") || u.includes("localhost:8765");
}

function isScriptableUrl(url) {
  const u = String(url || "");
  return u.startsWith("http://") || u.startsWith("https://");
}

async function pickTargetTab() {
  const allTabs = await chrome.tabs.query({});
  // Prefer active non-LiveGravity http(s) tab in last focused window
  const activeTabs = allTabs.filter((t) => t.active && isScriptableUrl(t.url) && !isLiveGravityUrl(t.url));
  if (activeTabs.length > 0) return activeTabs[0];
  // Otherwise most recently accessed non-LiveGravity http(s) tab
  const candidates = allTabs
    .filter((t) => isScriptableUrl(t.url) && !isLiveGravityUrl(t.url))
    .sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0));
  return candidates[0] || null;
}

// Functions injected into page via chrome.scripting.executeScript
function pageListElements(filterText, maxItems) {
  const selector = [
    'a[href]', 'button', 'input:not([type="hidden"])', 'textarea', 'select',
    '[role="button"]', '[role="link"]', '[role="textbox"]', '[role="searchbox"]',
    '[role="combobox"]', '[role="tab"]', '[role="menuitem"]', '[role="listitem"]',
    '[contenteditable="true"]'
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
    if (!label && el.tagName.toLowerCase() !== 'input' && el.tagName.toLowerCase() !== 'textarea') {
      continue;
    }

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
    status: 'ok',
    source: 'chrome_extension',
    url: location.href,
    title: document.title,
    count: out.length,
    elements: out,
  };
}

function pageClickElement(target) {
  let el = null;
  if (typeof target === 'number' || /^\d+$/.test(String(target))) {
    el = document.querySelector(`[data-lg-id="${String(target)}"]`);
  }
  if (!el) {
    const q = String(target).trim().toLowerCase();
    const candidates = Array.from(document.querySelectorAll(
      'button, a[href], input:not([type="hidden"]), textarea, select, [role="button"], [role="link"], [role="textbox"], [role="searchbox"], [role="tab"], [role="listitem"], [contenteditable="true"]'
    ));
    let best = null;
    let bestScore = 0;
    for (const c of candidates) {
      const r = c.getBoundingClientRect();
      const st = window.getComputedStyle(c);
      if (r.width < 4 || r.height < 4 || st.visibility === 'hidden' || st.display === 'none') continue;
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
    return { status: 'not_found', source: 'chrome_extension', target: String(target), url: location.href };
  }
  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  el.focus();
  el.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
  el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
  el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true }));
  el.click();
  return {
    status: 'ok',
    source: 'chrome_extension',
    tag: el.tagName.toLowerCase(),
    label: (el.getAttribute('aria-label') || el.innerText || el.getAttribute('placeholder') || '').replace(/\s+/g, ' ').trim().slice(0, 100),
    url: location.href,
    title: document.title,
  };
}

function pageFillElement(target, val, pressEnter) {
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
    return { status: 'not_found', source: 'chrome_extension', target: String(target), url: location.href };
  }

  el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
  el.focus();

  if (el.isContentEditable) {
    el.textContent = val;
    el.dispatchEvent(new InputEvent('input', { bubbles: true, data: val, inputType: 'insertText' }));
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
    source: 'chrome_extension',
    tag: el.tagName.toLowerCase(),
    verified_value: readBack.slice(0, 120),
    matched: readBack === val,
    url: location.href,
  };
}

async function handleCommand(method, params) {
  if (method === "dom_list_tabs") {
    const tabs = await chrome.tabs.query({});
    const items = tabs
      .filter((t) => isScriptableUrl(t.url) && !isLiveGravityUrl(t.url))
      .map((t) => ({ id: t.id, title: (t.title || "").slice(0, 120), url: (t.url || "").slice(0, 160), active: Boolean(t.active) }));
    return { status: "ok", source: "chrome_extension", count: items.length, tabs: items };
  }

  if (method === "dom_switch_tab") {
    const q = String(params.query || "").trim().toLowerCase();
    const tabs = await chrome.tabs.query({});
    let chosen = null;
    if (/^\d+$/.test(q)) {
      chosen = tabs.find((t) => t.id === Number(q));
    }
    if (!chosen) {
      chosen = tabs.find((t) => !isLiveGravityUrl(t.url) && ((t.title || "").toLowerCase().includes(q) || (t.url || "").toLowerCase().includes(q)));
    }
    if (!chosen) {
      return { status: "not_found", query: params.query };
    }
    await chrome.tabs.update(chosen.id, { active: true });
    await chrome.windows.update(chosen.windowId, { focused: true });
    return { status: "ok", source: "chrome_extension", tab_id: chosen.id, title: chosen.title, url: chosen.url };
  }

  if (method === "dom_navigate") {
    let url = String(params.url || "").trim();
    if (!url) return { status: "error", error: "url is empty" };
    if (!url.startsWith("http://") && !url.startsWith("https://")) url = "https://" + url;
    const tab = await pickTargetTab();
    if (tab) {
      await chrome.tabs.update(tab.id, { url, active: true });
      await chrome.windows.update(tab.windowId, { focused: true });
      return { status: "ok", source: "chrome_extension", tab_id: tab.id, url };
    }
    const created = await chrome.tabs.create({ url, active: true });
    return { status: "ok", source: "chrome_extension", tab_id: created.id, url };
  }

  const tab = await pickTargetTab();
  if (!tab) {
    return { status: "no_page", source: "chrome_extension", message: "No open web tab found in Chrome." };
  }

  if (method === "dom_list_elements") {
    const res = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: pageListElements,
      args: [String(params.filter_text || "").trim().toLowerCase(), Math.max(1, Math.min(100, Number(params.max_elements || 50)))],
    });
    return res[0]?.result || { status: "error", error: "No script result" };
  }

  if (method === "dom_click") {
    const res = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: pageClickElement,
      args: [params.target],
    });
    return res[0]?.result || { status: "error", error: "No script result" };
  }

  if (method === "dom_fill") {
    const res = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: pageFillElement,
      args: [params.target, String(params.value ?? ""), Boolean(params.press_enter)],
    });
    return res[0]?.result || { status: "error", error: "No script result" };
  }

  return { status: "error", error: `Unknown extension command: ${method}` };
}

// Keepalive alarm for MV3 service worker
chrome.alarms.create("livegravity-keepalive", { periodInMinutes: 0.4 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "livegravity-keepalive") {
    if (!ws || ws.readyState !== WebSocket.OPEN) connect();
    else sendJson({ type: "ping" });
  }
});

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "get_status") {
    pickTargetTab().then((tab) => {
      sendResponse({ connected, tabTitle: tab?.title || "", tabUrl: tab?.url || "" });
    });
    return true;
  }
  if (msg?.type === "reconnect") {
    if (ws) { try { ws.close(); } catch (_) {} ws = null; }
    connect();
    sendResponse({ ok: true });
    return false;
  }
  return false;
});

connect();
