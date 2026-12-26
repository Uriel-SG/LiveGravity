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
    sendJson({ type: "hello", version: chrome.runtime.getManifest().version });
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
    if (msg.type === "reload") {
      chrome.runtime.reload(); // the files on disk are newer: an unpacked extension does not update by itself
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
  const candidates = (await chrome.tabs.query({})).filter((t) => isScriptableUrl(t.url) && !isLiveGravityUrl(t.url));
  let focusedWindowId = -1;
  try {
    focusedWindowId = (await chrome.windows.getLastFocused({ windowTypes: ["normal"] })).id;
  } catch (_) { /* no normal window */ }
  // The tab the user is looking at; when that is the LiveGravity console, the one used just before it.
  const inFocus = (t) => (t.active && t.windowId === focusedWindowId ? 1 : 0);
  candidates.sort((a, b) => inFocus(b) - inFocus(a) || (b.lastAccessed || 0) - (a.lastAccessed || 0));
  return candidates[0] || null;
}

// The page the user is working on is never replaced by another site: a half-written mail or form would be lost.
async function chooseTabFor(url) {
  const wanted = new URL(url);
  const tabs = await chrome.tabs.query({});
  const hostOf = (t) => { try { return new URL(t.url).host; } catch (_) { return ""; } };
  if (wanted.pathname === "/" && !wanted.search && !wanted.hash) {
    // "Open WhatsApp": a second copy of a web app would disconnect the first one or lose its state.
    const open = tabs.filter((t) => hostOf(t) === wanted.host && !isLiveGravityUrl(t.url));
    open.sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0));
    if (open.length) return { tab: open[0], how: "already_open" };
  }
  const [front] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (front && /^(chrome|edge|about):/.test(front.url || "") && /newtab|new-tab|blank/.test(front.url)) return { tab: front, how: "empty_tab" };
  const target = await pickTargetTab();
  if (target && target.active && hostOf(target) === wanted.host) return { tab: target, how: "same_site" };
  return { tab: null, how: "new_tab" };
}

async function waitForLoad(tabId, timeoutMs = 9000) {
  const deadline = Date.now() + timeoutMs;
  await new Promise((r) => setTimeout(r, 150));
  while (Date.now() < deadline) {
    const tab = await chrome.tabs.get(tabId);
    if (tab.status === "complete") return tab;
    await new Promise((r) => setTimeout(r, 100));
  }
  return chrome.tabs.get(tabId);
}

// Reads a page without the user noticing: a tab behind the others, closed at once. For searches made while they do something else.
async function readQuietly(url, maxChars) {
  if (!/^https:\/\//.test(url)) return { status: "error", error: "Only https addresses." };
  let tab;
  let windowId = 0; // only when Chrome had no window at all
  try {
    tab = await chrome.tabs.create({ url, active: false });
  } catch (_) {
    const opened = await chrome.windows.create({ url, state: "minimized" });
    windowId = opened.id;
    [tab] = opened.tabs;
  }
  try {
    await waitForLoad(tab.id);
    await new Promise((r) => setTimeout(r, 400));
    const [read] = await runAgent(tab.id, "read", [0, maxChars, "", false], 0);
    const [links] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => [...document.querySelectorAll("a:has(h3), h2 a")].slice(0, 12).map((a) => ({ title: a.innerText.split("\n")[0].slice(0, 120), url: a.href })),
    });
    return { ...(read?.result || { status: "error", error: "No readable text." }), links: links?.result || [], source: "chrome_extension" };
  } finally {
    if (windowId) await chrome.windows.remove(windowId).catch(() => {});
    else await chrome.tabs.remove(tab.id).catch(() => {});
  }
}

// Runs a page agent function in one frame (or all of them) and returns [{frameId, result}].
async function runAgent(tabId, method, args, frameId = null) {
  const target = frameId === null ? { tabId, allFrames: true } : { tabId, frameIds: [frameId] };
  await chrome.scripting.executeScript({ target, files: ["page_agent.js"] });
  return chrome.scripting.executeScript({
    target,
    func: (name, params) => globalThis.__lgAgent[name](...params),
    args: [method, args],
  });
}

// Resolves when the tab starts loading another page: a frozen page never answers the pending script.
function watchNavigation(tabId) {
  let stop;
  const started = new Promise((resolve) => {
    const onUpdated = (id, change) => {
      if (id === tabId && change.status === "loading") setTimeout(() => resolve(null), 250);
    };
    chrome.tabs.onUpdated.addListener(onUpdated);
    stop = () => chrome.tabs.onUpdated.removeListener(onUpdated);
  });
  return { started, stop };
}

// Element ids are "12" in the main frame and "7_12" inside frame 7 (ERP portals live in iframes).
function publicId(frameId, id) {
  return frameId ? `${frameId}_${id}` : String(id);
}

function withPublicIds(result, frameId) {
  if (!result) return result;
  const out = { ...result, source: "chrome_extension" };
  if (out.id !== undefined) out.id = publicId(frameId, out.id);
  if (out.candidates) out.candidates = out.candidates.map((c) => ({ ...c, id: publicId(frameId, c.id) }));
  return out;
}

async function listAllFrames(tabId, filterText, maxItems) {
  const frames = (await runAgent(tabId, "list", [filterText, maxItems, false])).filter((f) => f.result);
  frames.sort((a, b) => a.frameId - b.frameId);
  const main = frames.find((f) => f.frameId === 0) || frames[0];
  if (!main) return { status: "error", error: "No script result" };
  const elements = [];
  const docs = {};
  let hidden = 0;
  for (const { frameId, result } of frames) {
    docs[frameId] = result.doc;
    hidden += result.not_shown || 0;
    for (const el of result.elements) {
      if (elements.length < maxItems) elements.push({ ...el, id: publicId(frameId, el.id) });
      else hidden += 1;
    }
  }
  const { doc, not_shown, ...rest } = main.result;
  const out = { ...rest, source: "chrome_extension", docs, count: elements.length, elements };
  if (hidden) out.not_shown = hidden;
  return out;
}

async function act(tab, kind, params) {
  const target = String(params.target ?? "").trim();
  let frameId = 0;
  let localTarget = target;
  const byId = /^(?:(\d+)_)?(\d+)$/.exec(target);
  if (byId) {
    frameId = Number(byId[1] || 0);
    localTarget = byId[2];
  } else {
    const probes = (await runAgent(tab.id, "probe", [target, kind])).filter((f) => f.result && f.result.score > 0);
    probes.sort((a, b) => b.result.score - a.result.score || a.frameId - b.frameId);
    if (probes.length) frameId = probes[0].frameId;
  }
  if (!tab.active) await chrome.tabs.update(tab.id, { active: true });

  const doc = params.docs ? params.docs[frameId] || "" : "";
  const args = kind === "click"
    ? [localTarget, doc]
    : [localTarget, String(params.value ?? ""), Boolean(params.press_enter), doc, false, Boolean(params.append)];
  const before = tab.url;
  let result;
  const navigation = watchNavigation(tab.id);
  try {
    const answer = await Promise.race([runAgent(tab.id, kind, args, frameId), navigation.started]);
    result = answer?.[0]?.result;
  } catch (err) {
    // The action itself may unload the frame before it can answer.
    const now = await waitForLoad(tab.id);
    if (now.url === before) throw err;
  } finally {
    navigation.stop();
  }
  if (!result) {
    const now = await waitForLoad(tab.id);
    return { status: "ok", source: "chrome_extension", page_changed: true, navigated: true, url: now.url, title: now.title };
  }
  return withPublicIds(result, frameId);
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

  if (method === "read_quietly") return readQuietly(String(params.url || ""), Number(params.max_chars || 6000));

  if (method === "dom_navigate") {
    let url = String(params.url || "").trim();
    if (!url) return { status: "error", error: "url is empty" };
    if (!url.startsWith("http://") && !url.startsWith("https://")) url = "https://" + url;
    const { tab, how } = params.same_tab ? { tab: await pickTargetTab(), how: "same_tab" } : await chooseTabFor(url);
    let tabId;
    if (tab) {
      await chrome.tabs.update(tab.id, how === "already_open" ? { active: true } : { url, active: true });
      await chrome.windows.update(tab.windowId, { focused: true });
      tabId = tab.id;
    } else {
      const created = await chrome.tabs.create({ url, active: true });
      await chrome.windows.update(created.windowId, { focused: true });
      tabId = created.id;
    }
    const loaded = await waitForLoad(tabId);
    return {
      status: "ok",
      source: "chrome_extension",
      opened_in: how,
      tab_id: tabId,
      url: loaded.url || url,
      title: loaded.title || "",
      loaded: loaded.status === "complete",
    };
  }

  const tab = await pickTargetTab();
  if (!tab) {
    return { status: "no_page", source: "chrome_extension", message: "No open web tab found in Chrome." };
  }

  if (method === "dom_list_elements") {
    const max = Math.max(1, Math.min(100, Number(params.max_elements || 50)));
    return listAllFrames(tab.id, String(params.filter_text || ""), max);
  }
  if (method === "dom_read_page") {
    const args = [Number(params.from || 0), Number(params.max_chars || 6000), String(params.filter_text || ""), false];
    const frames = (await runAgent(tab.id, "read", args)).filter((f) => f.result && f.result.text);
    if (!frames.length) return { status: "error", error: "The page has no readable text yet." };
    frames.sort((a, b) => a.frameId - b.frameId);
    const main = frames.find((f) => f.frameId === 0) || frames[0];
    const inner = frames.filter((f) => f !== main && f.result.total_chars > 200).slice(0, 3);
    const out = { ...main.result, source: "chrome_extension" };
    if (inner.length) out.frames = inner.map((f) => f.result.text.slice(0, 3000));
    return out;
  }
  if (method === "dom_click") return act(tab, "click", params);
  if (method === "dom_fill") return act(tab, "fill", params);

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
