// LiveGravity page agent: the single DOM engine shared by the Chrome extension and the CDP bridge.
// Installed once per document; element ids are stable for the life of the page and never reused.
(() => {
  const VERSION = 3;
  if (globalThis.__lgAgent && globalThis.__lgAgent.version === VERSION) return;

  const docId = Math.random().toString(36).slice(2, 10);
  const idByElement = new WeakMap();
  const elementById = new Map();
  let nextId = 1;
  let textBefore = null;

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
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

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

  function list(filterText, maxItems, crawlFrames) {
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

  function failure(found, target) {
    const { el, ...rest } = found;
    return { ...rest, target: String(target), ...page() };
  }

  async function prepare(target, kind, doc, crawlFrames) {
    const found = resolve(target, kind, doc, crawlFrames);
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

  async function fill(target, value, pressEnter, doc, crawlFrames) {
    const ready = await prepare(target, "fill", doc, crawlFrames);
    if (ready.status !== "ok") return ready;
    const el = elementById.get(ready.id).deref();
    const text = String(value);
    const type = (el.getAttribute("type") || "").toLowerCase();
    const root = el.ownerDocument;
    let matched;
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
      // Rich editors (Quill, Lexical, Draft...) keep their own model: go through the editing pipeline.
      const range = root.createRange();
      range.selectNodeContents(el);
      const selection = root.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      if (!root.execCommand("insertText", false, text)) {
        el.textContent = text;
        el.dispatchEvent(new InputEvent("input", { bubbles: true, data: text, inputType: "insertText" }));
      }
    } else if ("value" in el) {
      setNative(el, text);
      el.dispatchEvent(new InputEvent("input", { bubbles: true, data: text, inputType: "insertText" }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    } else {
      return { status: "error", error: "This element is not a text field.", ...describe(el), ...page() };
    }

    await sleep(30); // frameworks may rewrite the value on the next tick
    const now = el.isContentEditable ? el.innerText : tagOf(el) === "select" ? squash(el.selectedOptions[0]?.text) : el.value;
    if (matched === undefined) matched = squash(now) === squash(text);
    const { x, y, local, covered_by, value: _old, ...info } = ready;
    const result = { ...info, verified_value: type === "password" ? "(hidden)" : String(now || "").slice(0, 120), matched };
    if (!matched) result.warning = "The page changed or rejected the value: compare verified_value before continuing.";

    if (pressEnter) {
      const key = { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true };
      const proceed = el.dispatchEvent(new KeyboardEvent("keydown", key)) && el.dispatchEvent(new KeyboardEvent("keypress", key));
      el.dispatchEvent(new KeyboardEvent("keyup", key));
      // Submit only when the page did not already handle Enter, otherwise the form is sent twice.
      if (proceed && el.form && tagOf(el) !== "textarea") {
        try { el.form.requestSubmit(); } catch (_) { /* no submit button */ }
      }
      await sleep(60);
    }
    return { ...result, ...page() };
  }

  // Used by the extension to choose the right frame before acting on a text label.
  function probe(target, kind) {
    const { score: best, twins } = search(target, kind, false);
    return { score: best, count: twins.length };
  }

  globalThis.__lgAgent = { version: VERSION, list, prepare, click, fill, probe, news, checkedNow };
})();
