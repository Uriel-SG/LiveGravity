// LiveGravity page agent: the single DOM engine shared by the Chrome extension and the CDP bridge.
// Installed once per document; element ids are stable for the life of the page and never reused.
(() => {
  const VERSION = 4;
  if (globalThis.__lgAgent && globalThis.__lgAgent.version === VERSION) return;

  const docId = Math.random().toString(36).slice(2, 10);
  const idByElement = new WeakMap();
  const elementById = new Map();
  let nextId = 1;
  let textBefore = null;
  let settledUrl = null;

  const CLICKABLE = [
    "a[href]", "button", 'input:not([type="hidden"])', "textarea", "select", "summary", "[onclick]",
    '[role="button"]', '[role="link"]', '[role="textbox"]', '[role="searchbox"]', '[role="combobox"]',
    '[role="tab"]', '[role="menuitem"]', '[role="menuitemcheckbox"]', '[role="menuitemradio"]',
    '[role="option"]', '[role="checkbox"]', '[role="radio"]', '[role="switch"]', '[role="treeitem"]',
    '[contenteditable=""]', '[contenteditable="true"]',
  ].join(",");
  const FILLABLE = [
    'input:not([type="hidden"]):not([type="button"]):not([type="submit"]):not([type="reset"]):not([type="image"])',
    "textarea", "select", '[role="textbox"]', '[role="searchbox"]', '[role="combobox"]',
    '[contenteditable=""]', '[contenteditable="true"]',
  ].join(",");

  const squash = (text) => String(text || "").replace(/\s+/g, " ").trim();
  const norm = (text) =>
    squash(text).normalize("NFD").replace(/[̀-ͯ​]/g, "").toLowerCase().replace(/[\s.…:*]+$/, "");
  const tagOf = (el) => el.tagName.toLowerCase();
  // In a covered or background page Chrome fires timers once per second, which made every action take seconds:
  // messages are not slowed down.
  const sleep = (ms) => {
    if (document.visibilityState === "visible") return new Promise((resolve) => setTimeout(resolve, ms));
    return new Promise((resolve) => {
      const until = Date.now() + ms;
      const channel = new MessageChannel();
      channel.port1.onmessage = () => (Date.now() >= until ? (channel.port1.close(), resolve()) : channel.port2.postMessage(0));
      channel.port2.postMessage(0);
    });
  };

  // Walks open shadow roots and, over CDP, same-origin iframes (the extension visits frames itself).
  function queryAll(selector, crawlFrames) {
    const out = [];
    const visit = (root) => {
      out.push(...root.querySelectorAll(selector));
      for (const el of root.querySelectorAll("*")) {
        if (el.shadowRoot) visit(el.shadowRoot);
        if (crawlFrames && (el.tagName === "IFRAME" || el.tagName === "FRAME")) {
          try {
            if (el.contentDocument) visit(el.contentDocument);
          } catch (_) { /* cross-origin */ }
        }
      }
    };
    visit(document);
    return out;
  }

  function isVisible(el) {
    const rect = el.getBoundingClientRect();
    if (rect.width < 3 || rect.height < 3) return false;
    if (typeof el.checkVisibility === "function") {
      return el.checkVisibility({ opacityProperty: true, visibilityProperty: true });
    }
    const style = el.ownerDocument.defaultView.getComputedStyle(el);
    return style.visibility !== "hidden" && style.display !== "none" && style.opacity !== "0";
  }

  function inViewport(el) {
    const r = el.getBoundingClientRect();
    const view = el.ownerDocument.defaultView;
    return r.bottom > 0 && r.right > 0 && r.top < view.innerHeight && r.left < view.innerWidth;
  }

  // <label>Customer <select>...</select></label>: the caption, without the options of the list
  function captionOf(label, control) {
    if (!label.contains(control)) return label.innerText;
    return [...label.childNodes].filter((n) => !n.contains(control)).map((n) => n.textContent).join(" ");
  }

  function visibleLines(crawlFrames) {
    const lines = [];
    const read = (doc) => {
      lines.push(...String(doc.body?.innerText || "").split("\n").map(squash).filter(Boolean));
      if (!crawlFrames) return;
      for (const frame of doc.querySelectorAll("iframe, frame")) {
        try { if (frame.contentDocument) read(frame.contentDocument); } catch (_) { /* cross-origin */ }
      }
    };
    read(document);
    return lines;
  }

  // Mail and chat pages report "loaded" seconds before they show anything: wait for the text to stop growing,
  // but only the first time a page (or a view of it) is looked at.
  async function settle(crawlFrames, maxWait = 3500) {
    if (settledUrl === location.href) return;
    const started = Date.now();
    let size = -1;
    let still = 0;
    while (Date.now() - started < maxWait) {
      const now = visibleLines(crawlFrames).join("").length;
      const spinner = document.querySelector('[role="progressbar"], [aria-busy="true"]');
      const busy = document.readyState !== "complete" || (now < 400 && spinner && isVisible(spinner));
      still = now === size ? still + 1 : 0;
      size = now;
      if (!busy && still >= (size > 40 ? 3 : 8)) break;
      await sleep(90);
    }
    settledUrl = location.href;
  }

  // Text of the page for reading: the main part, without menus, in pieces.
  async function read(from, maxChars, filterText, crawlFrames) {
    await settle(crawlFrames);
    const dialogs = [...document.querySelectorAll('dialog[open], [role="dialog"][aria-modal="true"]')].filter(isVisible);
    const mains = [...document.querySelectorAll('main, [role="main"], article')].filter((el) => isVisible(el) && squash(el.innerText).length > 200);
    const outer = mains.filter((el) => !mains.some((other) => other !== el && other.contains(el)));
    const parts = dialogs.length ? dialogs : outer.length ? outer : null;
    let lines = parts ? parts.flatMap((el) => el.innerText.split("\n")) : visibleLines(crawlFrames);
    lines = lines.map(squash).filter((line, i, all) => line && line !== all[i - 1]);
    const needle = norm(filterText);
    if (needle) lines = lines.filter((_, i) => [i - 1, i, i + 1].some((k) => norm(lines[k]).includes(needle)));
    const text = lines.join("\n");
    const piece = text.slice(from, from + maxChars);
    const result = { status: "ok", ...page(), part: parts ? (dialogs.length ? "dialog" : "main") : "whole page", text: piece, total_chars: text.length };
    if (from + maxChars < text.length) result.more_from = from + maxChars;
    return result;
  }

  // What the page answered to the last action: messages, dialogs, new rows.
  async function news(crawlFrames, maxWait = 450) {
    if (!textBefore) return [];
    const known = new Set(textBefore);
    const started = Date.now();
    let fresh = [];
    while (Date.now() - started < maxWait) {
      await sleep(70);
      const now = visibleLines(crawlFrames).filter((line) => !known.has(line));
      if (now.length && now.length === fresh.length) break; // changed and settled
      fresh = now;
    }
    return fresh.slice(0, 14).map((line) => line.slice(0, 160));
  }

  // State of a checkbox, radio or switch right now (undefined for anything else)
  function checkedNow(id) {
    const el = elementById.get(Number(id))?.deref();
    return el && el.isConnected ? describe(el).checked : undefined;
  }

  function labelOf(el) {
    const tag = tagOf(el);
    const type = (el.getAttribute("type") || "").toLowerCase();
    const root = el.getRootNode();
    const options = [
      () => el.getAttribute("aria-label"),
      () => (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean)
        .map((id) => (root.getElementById ? root.getElementById(id) : null)?.textContent || "").join(" "),
      () => (el.labels && el.labels.length ? captionOf(el.labels[0], el) : ""),
      () => (tag === "input" && ["submit", "button", "reset"].includes(type) ? el.value : ""),
      () => el.getAttribute("placeholder"),
      () => el.getAttribute("aria-placeholder") || el.getAttribute("data-placeholder"),
      () => (["input", "select", "textarea"].includes(tag) || el.isContentEditable ? "" : el.innerText || el.textContent),
      () => el.getAttribute("title"),
      () => el.querySelector?.("img[alt], svg[aria-label]")?.getAttribute("alt"),
      () => el.querySelector?.("svg title")?.textContent,
      () => el.getAttribute("alt"),
      () => el.getAttribute("name"),
      () => el.id,
    ];
    for (const read of options) {
      const text = squash(read());
      if (text) return text.slice(0, 100);
    }
    return "";
  }

  // Text of the surrounding row/card: tells twin buttons ("Delete", "Delete"...) apart.
  function contextOf(el) {
    const box = el.closest('tr, li, article, [role="row"], [role="listitem"], fieldset, dialog, [role="dialog"], section, form');
    return box ? squash(box.innerText).slice(0, 80) : "";
  }

  function idOf(el) {
    let id = idByElement.get(el);
    if (!id) {
      id = nextId++;
      idByElement.set(el, id);
      elementById.set(id, new WeakRef(el));
    }
    return id;
  }

  function describe(el) {
    const type = (el.getAttribute("type") || el.getAttribute("role") || "").toLowerCase();
    const info = { id: idOf(el), tag: tagOf(el), type, label: labelOf(el) };
    if (type === "checkbox" || type === "radio" || type === "switch") {
      info.checked = "checked" in el ? el.checked : el.getAttribute("aria-checked") === "true";
    } else if (type === "password") {
      info.value = el.value ? "(hidden)" : "";
    } else if (tagOf(el) === "select") {
      info.value = squash(el.selectedOptions[0]?.text).slice(0, 80);
    } else if (el.isContentEditable && el.matches(FILLABLE)) {
      info.value = squash(el.innerText).slice(0, 80);
      if (!info.value) delete info.value;
    } else if (typeof el.value === "string" && el.value && type !== "submit" && type !== "button") {
      info.value = el.value.slice(0, 80);
    }
    if (el.disabled || el.getAttribute("aria-disabled") === "true") info.disabled = true;
    if (el.getAttribute("aria-expanded")) info.expanded = el.getAttribute("aria-expanded") === "true";
    if (!info.type) delete info.type;
    return info;
  }

  function page() {
    return { url: location.href, title: document.title };
  }

  async function list(filterText, maxItems, crawlFrames) {
    await settle(crawlFrames);
    const needle = norm(filterText);
    const out = [];
    let offscreen = 0;
    let more = 0;
    for (const el of queryAll(CLICKABLE, crawlFrames)) {
      if (!isVisible(el)) continue;
      const label = labelOf(el);
      if (!label && !el.matches(FILLABLE)) continue;
      if (needle && !norm(label).includes(needle) && !norm(el.id).includes(needle)) continue;
      // With a filter the caller is searching: also report matches that need scrolling.
      if (!inViewport(el)) {
        offscreen += 1;
        if (!needle) continue;
      }
      if (out.length >= maxItems) {
        more += 1;
        continue;
      }
      const info = describe(el);
      if (!inViewport(el)) info.offscreen = true;
      out.push([el, info]);
    }
    const counts = {};
    out.forEach(([, info]) => { counts[info.label] = (counts[info.label] || 0) + 1; });
    const elements = out.map(([el, info]) => {
      if (counts[info.label] > 1) info.context = contextOf(el);
      return info;
    });
    const result = { status: "ok", ...page(), doc: docId, count: elements.length, elements };
    if (offscreen && !needle) result.offscreen_count = offscreen;
    if (more) result.not_shown = more;
    return result;
  }

  function score(label, query) {
    const name = norm(label);
    if (!name || !query) return 0;
    if (name === query) return 100;
    const closeness = Math.round((12 * query.length) / Math.max(name.length, query.length));
    const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    if (new RegExp(`(^|[^\\p{L}\\p{N}])${escaped}($|[^\\p{L}\\p{N}])`, "u").test(name)) {
      return (name.startsWith(query) ? 70 : 58) + closeness;
    }
    return query.length >= 4 && name.includes(query) ? 32 + closeness : 0;
  }

  // kind: "click" | "fill". Returns {score, twins:[elements]} for the best label match.
  function search(target, kind, crawlFrames) {
    const query = norm(target);
    const pool = queryAll(kind === "fill" ? FILLABLE : CLICKABLE, crawlFrames).filter(isVisible);
    let best = 0;
    let twins = [];
    const consider = (el, base) => {
      if (!base) return;
      const off = el.disabled || el.getAttribute("aria-disabled") === "true";
      const total = base - (off ? 30 : 0);
      if (total > best) { best = total; twins = [el]; }
      else if (total === best) twins.push(el);
    };
    for (const el of pool) {
      const texts = [labelOf(el), el.getAttribute("placeholder"), el.getAttribute("title"), el.getAttribute("name")];
      consider(el, Math.max(...texts.map((text, i) => Math.max(0, score(text, query) - (i ? 5 : 0)))));
    }
    if (best < 60 && kind === "click") {
      // Div-based widgets: accept an exact caption on anything that shows a hand cursor.
      for (const el of queryAll("div, span, li, td, label, p, h1, h2, h3, h4", crawlFrames)) {
        if (norm(el.textContent) === query && isVisible(el)
          && el.ownerDocument.defaultView.getComputedStyle(el).cursor === "pointer") consider(el, 90);
      }
    }
    if (best < 58 && kind === "click" && query.length >= 6) {
      // "Anna Bianchini Fattura 112": a whole row named by several of its cells
      const words = query.split(/[^\p{L}\p{N}]+/u).filter((w) => w.length > 1);
      for (const el of queryAll(ROWS, crawlFrames)) {
        const text = ` ${norm(el.innerText).replace(/[^\p{L}\p{N}]+/gu, " ")} `;
        if (text.length < 400 && isVisible(el) && words.every((w) => text.includes(` ${w} `))) consider(el, 58);
      }
    }
    // A link wrapping a button with the same caption is a single target: keep the innermost.
    twins = twins.filter((el) => !twins.some((other) => other !== el && el.contains(other)));
    if (twins.length > 1) {
      const shown = twins.filter(inViewport);
      if (shown.length === 1) twins = shown;
    }
    return { score: best, twins };
  }

  function resolve(target, kind, doc, crawlFrames) {
    const raw = squash(target);
    if (/^\d+$/.test(raw)) {
      const el = elementById.get(Number(raw))?.deref();
      if ((doc && doc !== docId) || !el || !el.isConnected) {
        return { status: "stale", message: `Element ${raw} is gone (the page changed). Call dom_list_elements again.` };
      }
      return { status: "ok", el };
    }
    const { twins } = search(raw.replace(/^text:/, ""), kind, crawlFrames);
    if (!twins.length) return { status: "not_found" };
    if (twins.length > 1) {
      return {
        status: "ambiguous",
        message: `${twins.length} identical matches for "${raw}": nothing was done. Choose one by id.`,
        candidates: twins.slice(0, 10).map((el) => ({ ...describe(el), context: contextOf(el) })),
      };
    }
    return { status: "ok", el: twins[0] };
  }

  // Viewport position in the top document, adding the offset of same-origin iframes.
  function centerOf(el) {
    const own = el.getClientRects();
    const rect = own.length > 1 ? own[0] : el.getBoundingClientRect(); // wrapped links: aim at the first line
    const view = el.ownerDocument.defaultView;
    const left = Math.max(0, rect.left), right = Math.min(view.innerWidth, rect.right);
    const top = Math.max(0, rect.top), bottom = Math.min(view.innerHeight, rect.bottom);
    let x = (left + right) / 2, y = (top + bottom) / 2;
    const local = { x, y };
    for (let w = view; w !== w.parent && w.frameElement; w = w.parent) {
      const frame = w.frameElement.getBoundingClientRect();
      x += frame.left + w.frameElement.clientLeft;
      y += frame.top + w.frameElement.clientTop;
    }
    return { x, y, local };
  }

  function topmostAt(el, point) {
    let hit = el.ownerDocument.elementFromPoint(point.x, point.y);
    while (hit && hit.shadowRoot) {
      const inner = hit.shadowRoot.elementFromPoint(point.x, point.y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    return hit;
  }

  function related(el, hit) {
    if (!hit) return false;
    if (el.contains(hit) || hit.contains(el)) return true;
    if (el.labels && [...el.labels].some((label) => label.contains(hit))) return true;
    const host = hit.getRootNode().host;
    return Boolean(host && (el === host || el.contains(host)));
  }

  // In a list of people or conversations: the entry opened and the others that begin with the same name.
  const ROWS = 'li, tr, [role="row"], [role="listitem"], [role="option"], [role="gridcell"], [role="treeitem"]';
  const firstLine = (el) => squash(String(el.innerText || "").split("\n").find((line) => line.trim()));
  function namesakes(el, crawlFrames) {
    const row = el.closest(ROWS);
    const name = row ? firstLine(row).slice(0, 80) : "";
    const first = norm(name).split(" ")[0];
    if (first.length < 3) return {};
    const others = new Set();
    for (const other of queryAll(ROWS, crawlFrames)) {
      if (other === row || other.contains(row) || row.contains(other) || !isVisible(other)) continue;
      const line = firstLine(other).slice(0, 80);
      if (norm(line).split(" ")[0] === first && norm(line) !== norm(name)) others.add(line);
    }
    return { entry: name, similar_entries: [...others].slice(0, 6) };
  }

  function failure(found, target) {
    const { el, ...rest } = found;
    return { ...rest, target: String(target), ...page() };
  }

  async function prepare(target, kind, doc, crawlFrames) {
    let found = resolve(target, kind, doc, crawlFrames);
    // Asked right after a page or a panel was opened: give it a moment before saying that it is not there.
    for (const until = Date.now() + 1300; found.status === "not_found" && Date.now() < until; ) {
      await settle(crawlFrames);
      await sleep(80);
      found = resolve(target, kind, doc, crawlFrames);
    }
    if (found.status !== "ok") return failure(found, target);
    const el = found.el;
    textBefore = visibleLines(crawlFrames);
    const row = el.closest('tr, li, [role="row"], [role="listitem"], dialog, [role="dialog"]');
    if (el.disabled || el.getAttribute("aria-disabled") === "true") {
      return { status: "disabled", message: "The element is disabled: complete the required fields first.", ...describe(el), ...page() };
    }
    if (!inViewport(el) || !related(el, topmostAt(el, centerOf(el).local))) {
      el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
      await sleep(30);
    }
    const point = centerOf(el);
    const hit = topmostAt(el, point.local);
    const ready = { status: "ok", ...describe(el), x: point.x, y: point.y, local: point.local, ...page() };
    if (kind === "click") Object.assign(ready, namesakes(el, crawlFrames));
    if (row) ready.row = squash([...row.children].map((c) => c.innerText).join(" | ")).slice(0, 120);
    if (hit && !related(el, hit)) ready.covered_by = labelOf(hit) || tagOf(hit);
    return ready;
  }

  function watchChanges() {
    let changes = 0;
    const observer = new MutationObserver((records) => { changes += records.length; });
    observer.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
    return () => { observer.disconnect(); return changes; };
  }

  // Synthetic click for the extension, which has no trusted-input permission.
  async function click(target, doc) {
    const ready = await prepare(target, "click", doc, false);
    if (ready.status !== "ok") return ready;
    if (ready.covered_by) {
      return { ...ready, status: "covered", message: `Not clicked: "${ready.covered_by}" is on top of it. Close that overlay first.` };
    }
    const el = elementById.get(ready.id).deref();
    const stop = watchChanges();
    const before = location.href;
    const at = { bubbles: true, cancelable: true, composed: true, view: window, detail: 1, button: 0, clientX: ready.local.x, clientY: ready.local.y };
    const pointer = { ...at, pointerId: 1, pointerType: "mouse", isPrimary: true };
    el.dispatchEvent(new PointerEvent("pointerover", pointer));
    el.dispatchEvent(new MouseEvent("mouseover", at));
    el.dispatchEvent(new PointerEvent("pointerdown", { ...pointer, buttons: 1 }));
    el.dispatchEvent(new MouseEvent("mousedown", { ...at, buttons: 1 }));
    el.focus({ preventScroll: true });
    el.dispatchEvent(new PointerEvent("pointerup", pointer));
    el.dispatchEvent(new MouseEvent("mouseup", at));
    el.click();
    const shown = await news(false);
    const { x, y, local, checked, ...info } = ready;
    return { ...info, ...page(), checked_now: checkedNow(ready.id), page_changed: stop() > 0 || location.href !== before, ...(shown.length ? { screen_now_shows: shown } : {}) };
  }

  function setNative(el, value) {
    const proto = tagOf(el) === "textarea" ? el.ownerDocument.defaultView.HTMLTextAreaElement : el.ownerDocument.defaultView.HTMLInputElement;
    const setter = Object.getOwnPropertyDescriptor(proto.prototype, "value")?.set;
    if (setter) setter.call(el, value); // bypasses React's value tracker so onChange fires
    else el.value = value;
  }

  // Rich editors (Lexical in WhatsApp, ProseMirror, Quill, Draft...) keep their own model: go through the events they
  // listen to. A line break typed as Enter would send a chat message, a pasted one does not.
  // where: "replace" (all the content), "start" or "end".
  async function writeRich(el, text, where) {
    const root = el.ownerDocument;
    const selection = root.getSelection();
    const range = root.createRange();
    range.selectNodeContents(el);
    if (where !== "replace" || !squash(el.innerText)) {
      // A caret inside the first or last block, as a click would leave it
      let spot = el;
      const next = () => (where === "end" ? spot.lastChild : spot.firstChild);
      while (next() && next().nodeName !== "BR") spot = next();
      range.selectNodeContents(spot);
      range.collapse(where !== "end");
      if (where === "end" && squash(el.innerText) && !/^\s/.test(text)) text = `\n${text}`; // a note starts on its own line
    }
    selection.removeAllRanges();
    selection.addRange(range);
    await sleep(40); // editors copy the selection into their model on the next tick
    const arrived = () => squash(el.innerText).includes(squash(text));
    if (text.includes("\n")) {
      const data = new DataTransfer();
      data.setData("text/plain", text);
      const taken = !el.dispatchEvent(new ClipboardEvent("paste", { clipboardData: data, bubbles: true, cancelable: true, composed: true }));
      await sleep(60);
      if (taken && arrived()) return;
      if (!taken) {
        text.split("\n").forEach((line, i) => {
          if (i) root.execCommand("insertParagraph");
          if (line) root.execCommand("insertText", false, line);
        });
        return;
      }
    }
    if (!root.execCommand("insertText", false, text)) {
      el.textContent = where === "end" ? `${el.textContent}${text}` : where === "start" ? `${text}${el.textContent}` : text;
      el.dispatchEvent(new InputEvent("input", { bubbles: true, data: text, inputType: "insertText" }));
    }
  }

  // A mail being answered already holds the signature and the quoted message: new text goes above them.
  function hasMailTail(el) {
    return Boolean(el.querySelector('.gmail_signature, .gmail_quote, [id*="Signature"], [id*="signature"], blockquote'))
      || /(^|\n)\s*--\s*(\n|$)/.test(el.innerText);
  }

  async function fill(target, value, pressEnter, doc, crawlFrames, append) {
    const ready = await prepare(target, "fill", doc, crawlFrames);
    if (ready.status !== "ok") return ready;
    const el = elementById.get(ready.id).deref();
    const text = String(value);
    const type = (el.getAttribute("type") || "").toLowerCase();
    let matched;
    let added = append;
    let replaced = "";
    el.focus({ preventScroll: true });

    if (type === "checkbox" || type === "radio") {
      const wanted = !["false", "0", "no", "off", "unchecked", ""].includes(norm(text));
      if (el.checked !== wanted) el.click();
      matched = el.checked === wanted;
    } else if (tagOf(el) === "select") {
      const options = [...el.options];
      const option = options.find((o) => o.value === text) || options.find((o) => norm(o.text) === norm(text))
        || options.find((o) => score(o.text, norm(text)) >= 58);
      if (!option) {
        return { status: "not_found", message: `No option "${text}".`, options: options.slice(0, 40).map((o) => squash(o.text)), ...page() };
      }
      el.value = option.value;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      matched = el.value === option.value;
    } else if (el.isContentEditable) {
      const where = append ? "end" : hasMailTail(el) ? "start" : "replace";
      added = where !== "replace";
      replaced = added ? "" : squash(el.innerText);
      await writeRich(el, where === "start" ? `${text.trimEnd()}\n` : text, where);
    } else if ("value" in el) {
      setNative(el, append ? `${el.value}${text}` : text);
      el.dispatchEvent(new InputEvent("input", { bubbles: true, data: text, inputType: "insertText" }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    } else {
      return { status: "error", error: "This element is not a text field.", ...describe(el), ...page() };
    }

    await sleep(30); // frameworks may rewrite the value on the next tick
    const now = el.isContentEditable ? el.innerText : tagOf(el) === "select" ? squash(el.selectedOptions[0]?.text) : el.value;
    if (matched === undefined) matched = added ? squash(now).includes(squash(text)) : squash(now) === squash(text);
    const { x, y, local, covered_by, value: _old, ...info } = ready;
    const result = { ...info, verified_value: type === "password" ? "(hidden)" : String(now || "").slice(0, 120), matched };
    if (replaced && replaced !== squash(text)) result.replaced_text = replaced.slice(0, 300);
    if (!matched) result.warning = "The page changed or rejected the value: compare verified_value before continuing.";

    if (pressEnter) {
      const key = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true };
      const proceed = el.dispatchEvent(new KeyboardEvent("keydown", key)) && el.dispatchEvent(new KeyboardEvent("keypress", key));
      el.dispatchEvent(new KeyboardEvent("keyup", key));
      // Submit only when the page did not already handle Enter, otherwise the form is sent twice.
      if (proceed && el.form && tagOf(el) !== "textarea") {
        try { el.form.requestSubmit(); } catch (_) { /* no submit button */ }
      }
      Object.assign(result, await afterEnter(ready.id, false));
    }
    return { ...result, ...page() };
  }

  // What Enter did: a chat box that is empty again and a new line on the page mean that the message left.
  async function afterEnter(id, crawlFrames) {
    const shown = await news(crawlFrames, 900);
    const el = elementById.get(Number(id))?.deref();
    const out = {};
    if (shown.length) out.screen_now_shows = shown;
    if (el && el.isConnected && !el.matches("select")) out.field_now_empty = !squash(el.isContentEditable ? el.innerText : el.value);
    return out;
  }

  // Used by the extension to choose the right frame before acting on a text label.
  function probe(target, kind) {
    const { score: best, twins } = search(target, kind, false);
    return { score: best, count: twins.length };
  }

  globalThis.__lgAgent = { version: VERSION, list, prepare, click, fill, probe, news, checkedNow, read, afterEnter };
})();
