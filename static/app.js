(() => {
  "use strict";

  const THEME_STORAGE_KEY = "livegravity-theme";
  const GRID_STORAGE_KEY = "livegravity-grid";
  const PREFIX_AUDIO = 0x01;
  const PREFIX_VIDEO = 0x02;
  const systemThemeQuery = window.matchMedia("(prefers-color-scheme: dark)");

  const state = {
    ws: null,
    wsStatus: "offline",
    themePref: "system",
    safetyMode: "confirm",
    gridEnabled: localStorage.getItem(GRID_STORAGE_KEY) !== "0",
    config: null,
    screenStream: null,
    frameTimer: null,
    canvas: document.createElement("canvas"),
    sentFrameCount: 0,
    lastFrameSize: "--",
    micStream: null,
    micCtx: null,
    micSource: null,
    micNode: null,
    micEnabled: false,
    playCtx: null,
    nextPlayTime: 0,
    activeAudioNodes: new Set(),
    approvalQueue: [],
    toolLogs: [],
    toolLogMap: new Map(),
    selectedCallId: null,
    lastFocusBeforeModal: null,
  };

  const el = {
    connBadge: document.getElementById("connBadge"),
    telFps: document.getElementById("telFps"),
    telFrame: document.getElementById("telFrame"),
    telScreen: document.getElementById("telScreen"),
    telAgy: document.getElementById("telAgy"),
    telKey: document.getElementById("telKey"),
    modelLabel: document.getElementById("modelLabel"),
    safetyConfirmBtn: document.getElementById("safetyConfirmBtn"),
    safetyAutoBtn: document.getElementById("safetyAutoBtn"),
    themeBtns: Array.from(document.querySelectorAll(".theme-btn")),
    openSettingsBtn: document.getElementById("openSettingsBtn"),
    endSessionBtn: document.getElementById("endSessionBtn"),
    emergencyStopBtn: document.getElementById("emergencyStopBtn"),
    screenVideo: document.getElementById("screenVideo"),
    viewportEmpty: document.getElementById("viewportEmpty"),
    viewportHud: document.getElementById("viewportHud"),
    connectBtn: document.getElementById("connectBtn"),
    shareScreenBtn: document.getElementById("shareScreenBtn"),
    sendFrameBtn: document.getElementById("sendFrameBtn"),
    micBtn: document.getElementById("micBtn"),
    micMeterFill: document.getElementById("micMeterFill"),
    fpsSelect: document.getElementById("fpsSelect"),
    gridToggleBtn: document.getElementById("gridToggleBtn"),
    transcriptLog: document.getElementById("transcriptLog"),
    clearTranscriptBtn: document.getElementById("clearTranscriptBtn"),
    textForm: document.getElementById("textForm"),
    textInput: document.getElementById("textInput"),
    sendTextBtn: document.getElementById("sendTextBtn"),
    approvalBanner: document.getElementById("approvalBanner"),
    approvalToolBadge: document.getElementById("approvalToolBadge"),
    approvalPreviewWrap: document.getElementById("approvalPreviewWrap"),
    approvalPreviewImg: document.getElementById("approvalPreviewImg"),
    approvalTargetMeta: document.getElementById("approvalTargetMeta"),
    approvalArgs: document.getElementById("approvalArgs"),
    approveBtn: document.getElementById("approveBtn"),
    rejectBtn: document.getElementById("rejectBtn"),
    approvalQueueHint: document.getElementById("approvalQueueHint"),
    testDesktopBtn: document.getElementById("testDesktopBtn"),
    clearLogBtn: document.getElementById("clearLogBtn"),
    toolTableBody: document.getElementById("toolTableBody"),
    detailTitle: document.getElementById("detailTitle"),
    detailStatus: document.getElementById("detailStatus"),
    detailContent: document.getElementById("detailContent"),
    settingsModal: document.getElementById("settingsModal"),
    settingsForm: document.getElementById("settingsForm"),
    closeSettingsBtn: document.getElementById("closeSettingsBtn"),
    cancelSettingsBtn: document.getElementById("cancelSettingsBtn"),
    saveSettingsBtn: document.getElementById("saveSettingsBtn"),
    cfgApiKey: document.getElementById("cfgApiKey"),
    toggleKeyBtn: document.getElementById("toggleKeyBtn"),
    cfgApiKeyHint: document.getElementById("cfgApiKeyHint"),
    cfgModel: document.getElementById("cfgModel"),
    modelSuggestions: document.getElementById("modelSuggestions"),
    refreshModelsBtn: document.getElementById("refreshModelsBtn"),
    cfgVoice: document.getElementById("cfgVoice"),
    cfgWorkspace: document.getElementById("cfgWorkspace"),
    cfgSafety: document.getElementById("cfgSafety"),
    toastStack: document.getElementById("toastStack"),
  };

  function timeNow() {
    return new Date().toLocaleTimeString("it-IT", { hour12: false });
  }

  function showToast(message, kind = "ok", timeoutMs = 4200) {
    const node = document.createElement("div");
    node.className = `toast ${kind}`;
    const text = document.createElement("span");
    text.textContent = message;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "toast-close";
    close.textContent = "x";
    close.addEventListener("click", () => node.remove());
    node.append(text, close);
    el.toastStack.appendChild(node);
    if (timeoutMs > 0) {
      window.setTimeout(() => node.remove(), timeoutMs);
    }
  }

  function resolveTheme(pref) {
    if (pref === "light" || pref === "dark") return pref;
    return systemThemeQuery.matches ? "dark" : "light";
  }

  function applyTheme(pref) {
    const allowed = new Set(["system", "light", "dark"]);
    const target = allowed.has(pref) ? pref : "system";
    state.themePref = target;
    document.documentElement.setAttribute("data-resolved-theme", resolveTheme(target));
    localStorage.setItem(THEME_STORAGE_KEY, target);
    el.themeBtns.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.themeTarget === target);
    });
  }

  systemThemeQuery.addEventListener("change", () => {
    if (state.themePref === "system") {
      document.documentElement.setAttribute("data-resolved-theme", resolveTheme("system"));
    }
  });

  function updateSessionControls() {
    el.sendFrameBtn.disabled = !(state.wsStatus === "live" && state.screenStream);
    const anyActive = state.wsStatus !== "offline" || Boolean(state.screenStream) || state.micEnabled;
    el.endSessionBtn.disabled = !anyActive;
  }

  function setConnStatus(status) {
    state.wsStatus = status;
    el.connBadge.className = "badge";
    const label = status.toUpperCase();
    if (status === "live") {
      el.connBadge.classList.add("badge-live");
      el.connectBtn.textContent = "Disconnetti";
      el.sendTextBtn.disabled = false;
    } else if (status === "connecting") {
      el.connBadge.classList.add("badge-connecting");
      el.connectBtn.textContent = "Annulla";
      el.sendTextBtn.disabled = true;
    } else {
      el.connectBtn.textContent = "Connetti Live";
      el.sendTextBtn.disabled = true;
    }
    el.connBadge.innerHTML = `<span class="badge-dot"></span>${label}`;
    updateSessionControls();
  }

  function updateSendFrameButton() {
    updateSessionControls();
  }

  function setSafetyUi(mode) {
    state.safetyMode = mode === "auto" ? "auto" : "confirm";
    el.safetyConfirmBtn.classList.toggle("active", state.safetyMode === "confirm");
    el.safetyAutoBtn.classList.toggle("active", state.safetyMode === "auto");
  }

  async function apiFetch(url, options = {}) {
    const resp = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `HTTP ${resp.status}`);
    }
    return data;
  }

  function populateModelSuggestions(models) {
    el.modelSuggestions.innerHTML = "";
    (models || []).forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m;
      el.modelSuggestions.appendChild(opt);
    });
  }

  function applyStatus(status) {
    state.config = status;
    el.modelLabel.textContent = status.model || "--";
    el.telAgy.textContent = status.agy_available ? "OK" : "MISSING";
    el.telKey.textContent = status.has_api_key ? status.api_key_masked : "NONE";
    if (status.screen && status.screen.width) {
      el.telScreen.textContent = `${status.screen.width}x${status.screen.height}`;
    } else {
      el.telScreen.textContent = "--";
    }
    setSafetyUi(status.safety_mode);

    populateModelSuggestions(status.preset_models);
    el.cfgVoice.innerHTML = "";
    (status.preset_voices || ["Kore"]).forEach((v) => {
      const opt = document.createElement("option");
      opt.value = v;
      opt.textContent = v;
      el.cfgVoice.appendChild(opt);
    });

    el.cfgModel.value = status.model || "gemini-live-1";
    el.cfgVoice.value = status.voice || "Kore";
    el.cfgWorkspace.value = status.agy_workspace || "";
    el.cfgSafety.value = status.safety_mode || "confirm";
    el.cfgApiKeyHint.textContent = status.has_api_key
      ? `Stato chiave: configurata (${status.api_key_masked})`
      : "Stato chiave: mancante — inseriscila qui o in .env";
  }

  async function refreshStatus() {
    try {
      const status = await apiFetch("/api/status");
      applyStatus(status);
    } catch (err) {
      showToast(`Errore caricamento stato: ${err.message}`, "error");
    }
  }

  function appendTranscript(role, text) {
    const clean = (text || "").trim();
    if (!clean) return;
    const last = el.transcriptLog.lastElementChild;
    if (last && last.dataset.role === role && role !== "sys" && !last.dataset.sealed) {
      const body = last.querySelector(".transcript-text");
      if (body) {
        body.textContent += (body.textContent.endsWith(" ") || clean.startsWith(" ") ? "" : " ") + clean;
        el.transcriptLog.scrollTop = el.transcriptLog.scrollHeight;
        return;
      }
    }
    const row = document.createElement("div");
    row.className = "transcript-entry";
    row.dataset.role = role;
    const roleEl = document.createElement("span");
    roleEl.className = `transcript-role ${role}`;
    roleEl.textContent = role === "user" ? "TU" : role === "model" ? "LIVE" : "SYS";
    const textEl = document.createElement("span");
    textEl.className = "transcript-text";
    textEl.textContent = clean;
    row.append(roleEl, textEl);
    el.transcriptLog.appendChild(row);
    el.transcriptLog.scrollTop = el.transcriptLog.scrollHeight;
  }

  function sealTranscriptTurn() {
    const last = el.transcriptLog.lastElementChild;
    if (last) last.dataset.sealed = "1";
  }

  function upsertToolLog(evt) {
    const id = evt.call_id;
    let entry = state.toolLogMap.get(id);
    if (!entry) {
      entry = {
        call_id: id,
        time: timeNow(),
        tool: evt.tool || "unknown",
        args: evt.args || {},
        status: evt.status || "running",
        duration_ms: evt.duration_ms ?? null,
        result: evt.result ?? null,
        stream_lines: [],
      };
      state.toolLogMap.set(id, entry);
      state.toolLogs.unshift(entry);
    } else {
      if (evt.status) entry.status = evt.status;
      if (evt.duration_ms !== undefined && evt.duration_ms !== null) entry.duration_ms = evt.duration_ms;
      if (evt.result !== undefined && evt.result !== null) entry.result = evt.result;
      if (evt.stream_line) {
        entry.stream_lines.push(evt.stream_line);
        if (entry.stream_lines.length > 200) entry.stream_lines.shift();
      }
    }
    renderToolTable();
    if (state.selectedCallId === id || !state.selectedCallId) {
      state.selectedCallId = id;
      renderDetailDrawer(entry);
    }
  }

  function renderToolTable() {
    if (state.toolLogs.length === 0) {
      el.toolTableBody.innerHTML =
        '<tr><td colspan="5" class="empty-cell">Nessuna azione eseguita in questa sessione.</td></tr>';
      return;
    }
    el.toolTableBody.innerHTML = "";
    state.toolLogs.forEach((entry) => {
      const tr = document.createElement("tr");
      if (entry.call_id === state.selectedCallId) tr.classList.add("selected");
      tr.addEventListener("click", () => {
        state.selectedCallId = entry.call_id;
        renderToolTable();
        renderDetailDrawer(entry);
      });

      const tdTime = document.createElement("td");
      tdTime.className = "mono tabular";
      tdTime.textContent = entry.time;

      const tdTool = document.createElement("td");
      tdTool.className = "mono";
      tdTool.textContent = entry.tool;

      const tdArgs = document.createElement("td");
      tdArgs.className = "mono";
      tdArgs.textContent = JSON.stringify(entry.args);

      const tdStatus = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = `badge badge-${entry.status}`;
      badge.textContent = entry.status;
      tdStatus.appendChild(badge);

      const tdDur = document.createElement("td");
      tdDur.className = "mono tabular";
      tdDur.style.textAlign = "right";
      tdDur.textContent = entry.duration_ms !== null ? `${entry.duration_ms}ms` : "--";

      tr.append(tdTime, tdTool, tdArgs, tdStatus, tdDur);
      el.toolTableBody.appendChild(tr);
    });
  }

  function renderDetailDrawer(entry) {
    if (!entry) return;
    el.detailTitle.textContent = `${entry.tool} · ${entry.call_id.slice(0, 12)}`;
    el.detailStatus.textContent = entry.status.toUpperCase();
    const parts = [`ARGS:\n${JSON.stringify(entry.args, null, 2)}`];
    if (entry.stream_lines.length > 0) {
      parts.push(`STREAM:\n${entry.stream_lines.join("\n")}`);
    }
    if (entry.result !== null) {
      parts.push(`RESULT:\n${JSON.stringify(entry.result, null, 2)}`);
    }
    el.detailContent.textContent = parts.join("\n\n");
  }

  function renderApprovalBanner() {
    const head = state.approvalQueue[0];
    if (!head) {
      el.approvalBanner.classList.remove("active");
      el.approvalPreviewWrap.style.display = "none";
      el.approvalPreviewImg.removeAttribute("src");
      return;
    }
    el.approvalBanner.classList.add("active");
    el.approvalToolBadge.textContent = head.tool;
    el.approvalArgs.textContent = JSON.stringify(head.args, null, 2);

    if (head.preview_image) {
      el.approvalPreviewImg.src = head.preview_image;
      const r = head.resolved || {};
      const method = r.method ? String(r.method).toUpperCase() : "TARGET";
      const coords =
        r.x_px !== undefined && r.y_px !== undefined
          ? `PX ${r.x_px},${r.y_px} · NORM ${r.x_norm},${r.y_norm}`
          : "";
      el.approvalTargetMeta.textContent = [method, r.label || "", coords].filter(Boolean).join("\n");
      el.approvalPreviewWrap.style.display = "flex";
    } else {
      el.approvalPreviewWrap.style.display = "none";
      el.approvalPreviewImg.removeAttribute("src");
    }

    el.approvalQueueHint.textContent =
      state.approvalQueue.length > 1 ? `+${state.approvalQueue.length - 1} in coda` : "";
  }

  function sendApprovalDecision(approved) {
    const head = state.approvalQueue.shift();
    if (!head) return;
    renderApprovalBanner();
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(
        JSON.stringify({
          type: "approval_decision",
          call_id: head.call_id,
          approved: Boolean(approved),
        })
      );
    }
  }

  // Gapless 24kHz PCM playback
  function ensurePlaybackContext() {
    if (!state.playCtx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      state.playCtx = new AudioCtx({ sampleRate: 24000 });
    }
    if (state.playCtx.state === "suspended") {
      state.playCtx.resume().catch(() => {});
    }
    return state.playCtx;
  }

  function enqueuePcm24k(arrayBuffer) {
    const ctx = ensurePlaybackContext();
    const int16 = new Int16Array(arrayBuffer);
    if (int16.length === 0) return;

    const float32 = new Float32Array(int16.length);
    for (let i = 0; i < int16.length; i++) {
      float32[i] = int16[i] / 0x8000;
    }
    const audioBuf = ctx.createBuffer(1, float32.length, 24000);
    audioBuf.copyToChannel(float32, 0);

    const src = ctx.createBufferSource();
    src.buffer = audioBuf;
    src.connect(ctx.destination);

    const now = ctx.currentTime;
    const startAt = Math.max(now + 0.02, state.nextPlayTime);
    state.nextPlayTime = startAt + audioBuf.duration;

    state.activeAudioNodes.add(src);
    src.onended = () => {
      state.activeAudioNodes.delete(src);
    };
    src.start(startAt);
  }

  function flushAudioPlayback() {
    state.activeAudioNodes.forEach((node) => {
      try {
        node.stop();
      } catch (_) {}
    });
    state.activeAudioNodes.clear();
    state.nextPlayTime = 0;
  }

  function sendPrefixedBinary(prefix, payloadBuffer) {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    const src = new Uint8Array(payloadBuffer);
    const out = new Uint8Array(1 + src.byteLength);
    out[0] = prefix;
    out.set(src, 1);
    state.ws.send(out.buffer);
  }

  function drawCoordinateGrid(ctx, w, h) {
    ctx.save();
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(245, 158, 11, 0.32)";
    ctx.font = "600 11px Consolas, monospace";
    ctx.textBaseline = "top";

    for (let i = 1; i <= 9; i++) {
      const val = i * 100;
      const gx = Math.round((w * i) / 10) + 0.5;
      const gy = Math.round((h * i) / 10) + 0.5;

      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, h);
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(0, gy);
      ctx.lineTo(w, gy);
      ctx.stroke();

      // Compact edge labels with dark pill background for readability
      ctx.fillStyle = "rgba(9, 10, 12, 0.72)";
      ctx.fillRect(gx - 14, 2, 28, 13);
      ctx.fillRect(2, gy - 7, 28, 13);
      ctx.fillStyle = "#f59e0b";
      ctx.fillText(String(val), gx - 11, 3);
      ctx.fillText(String(val), 5, gy - 6);
    }
    ctx.restore();
  }

  function updateGridButtonUi() {
    el.gridToggleBtn.textContent = state.gridEnabled ? "Griglia 0-1000 ON" : "Griglia 0-1000 OFF";
    el.gridToggleBtn.classList.toggle("btn-active", state.gridEnabled);
  }

  // Screen capture
  function captureAndSendFrame() {
    if (!state.screenStream || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    const video = el.screenVideo;
    if (!video.videoWidth || !video.videoHeight) return;

    const maxW = 1280;
    const scale = Math.min(1, maxW / video.videoWidth);
    const w = Math.max(1, Math.round(video.videoWidth * scale));
    const h = Math.max(1, Math.round(video.videoHeight * scale));
    state.canvas.width = w;
    state.canvas.height = h;
    const ctx = state.canvas.getContext("2d");
    ctx.drawImage(video, 0, 0, w, h);
    if (state.gridEnabled) {
      drawCoordinateGrid(ctx, w, h);
    }

    state.canvas.toBlob(
      async (blob) => {
        if (!blob || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
        const buf = await blob.arrayBuffer();
        sendPrefixedBinary(PREFIX_VIDEO, buf);
        state.sentFrameCount += 1;
        state.lastFrameSize = `${w}x${h}`;
        const fps = Number(el.fpsSelect.value) || 1;
        el.telFrame.textContent = state.lastFrameSize;
        el.telFps.textContent = fps.toFixed(1);
        el.viewportHud.textContent = `${fps.toFixed(1)} FPS · ${w}x${h} · #${state.sentFrameCount} · COORDS 0-1000`;
      },
      "image/jpeg",
      0.7
    );
  }

  function restartFrameLoop() {
    if (state.frameTimer) {
      window.clearInterval(state.frameTimer);
      state.frameTimer = null;
    }
    if (!state.screenStream) {
      el.telFps.textContent = "0.0";
      return;
    }
    const fps = Number(el.fpsSelect.value) || 1;
    const intervalMs = Math.max(250, Math.round(1000 / fps));
    el.telFps.textContent = fps.toFixed(1);
    state.frameTimer = window.setInterval(captureAndSendFrame, intervalMs);
  }

  async function toggleScreenShare() {
    if (state.screenStream) {
      stopScreenShare();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: { frameRate: { ideal: 2, max: 5 } },
        audio: false,
      });
      state.screenStream = stream;
      el.screenVideo.srcObject = stream;
      el.screenVideo.classList.add("active");
      el.viewportEmpty.style.display = "none";
      el.shareScreenBtn.textContent = "Stop Schermo";
      el.shareScreenBtn.classList.add("btn-active");

      const track = stream.getVideoTracks()[0];
      if (track) {
        track.addEventListener("ended", () => stopScreenShare());
      }

      restartFrameLoop();
      updateSendFrameButton();
      captureAndSendFrame();
      showToast("Condivisione schermo avviata.", "ok");
    } catch (err) {
      showToast(`Condivisione schermo annullata/errore: ${err.message}`, "warn");
    }
  }

  function stopScreenShare() {
    if (state.frameTimer) {
      window.clearInterval(state.frameTimer);
      state.frameTimer = null;
    }
    if (state.screenStream) {
      state.screenStream.getTracks().forEach((t) => t.stop());
      state.screenStream = null;
    }
    el.screenVideo.srcObject = null;
    el.screenVideo.classList.remove("active");
    el.viewportEmpty.style.display = "block";
    el.viewportHud.textContent = "IDLE · COORDS 0-1000";
    el.shareScreenBtn.textContent = "Condividi Schermo";
    el.shareScreenBtn.classList.remove("btn-active");
    el.telFps.textContent = "0.0";
    updateSendFrameButton();
  }

  // Microphone capture via AudioWorklet
  async function toggleMic() {
    if (state.micEnabled) {
      stopMic();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
        video: false,
      });
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      await ctx.audioWorklet.addModule("/static/pcm-worklet.js");

      const source = ctx.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(ctx, "pcm-capture-processor");
      node.port.onmessage = (event) => {
        const { pcm, rms } = event.data || {};
        const pct = Math.min(100, Math.round((rms || 0) * 380));
        el.micMeterFill.style.width = `${pct}%`;
        if (pcm && state.micEnabled && state.wsStatus === "live") {
          sendPrefixedBinary(PREFIX_AUDIO, pcm);
        }
      };
      source.connect(node);

      state.micStream = stream;
      state.micCtx = ctx;
      state.micSource = source;
      state.micNode = node;
      state.micEnabled = true;
      el.micBtn.textContent = "Mic ON";
      el.micBtn.classList.add("btn-active");
      updateSessionControls();
      showToast("Microfono attivo (PCM 16kHz + AEC).", "ok");
    } catch (err) {
      showToast(`Errore microfono: ${err.message}`, "error");
    }
  }

  function stopMic() {
    state.micEnabled = false;
    el.micBtn.textContent = "Mic OFF";
    el.micBtn.classList.remove("btn-active");
    el.micMeterFill.style.width = "0%";
    if (state.micNode) {
      try { state.micNode.disconnect(); } catch (_) {}
      state.micNode = null;
    }
    if (state.micSource) {
      try { state.micSource.disconnect(); } catch (_) {}
      state.micSource = null;
    }
    if (state.micCtx) {
      state.micCtx.close().catch(() => {});
      state.micCtx = null;
    }
    if (state.micStream) {
      state.micStream.getTracks().forEach((t) => t.stop());
      state.micStream = null;
    }
    updateSessionControls();
  }

  // WebSocket Live Bridge
  function connectLive() {
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
      disconnectLive();
      return;
    }
    if (state.config && !state.config.has_api_key) {
      showToast("Configura GEMINI_API_KEY prima di connetterti.", "warn");
      openSettingsModal();
      return;
    }

    ensurePlaybackContext();
    setConnStatus("connecting");
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/live`);
    ws.binaryType = "arraybuffer";
    state.ws = ws;

    ws.addEventListener("open", () => {
      appendTranscript("sys", "WebSocket aperto, connessione a Gemini Live...");
    });

    ws.addEventListener("message", (event) => {
      if (event.data instanceof ArrayBuffer) {
        const view = new Uint8Array(event.data);
        if (view.byteLength > 1 && view[0] === PREFIX_AUDIO) {
          enqueuePcm24k(event.data.slice(1));
        }
        return;
      }

      let msg;
      try {
        msg = JSON.parse(event.data);
      } catch (_) {
        return;
      }

      switch (msg.type) {
        case "ready":
          setConnStatus("live");
          appendTranscript("sys", `Sessione Live attiva (${msg.model} / ${msg.voice}).`);
          showToast("Connesso a Gemini Live.", "ok");
          if (state.screenStream) captureAndSendFrame();
          break;
        case "transcript":
          appendTranscript(msg.role === "user" ? "user" : "model", msg.text);
          break;
        case "model_text":
          appendTranscript("model", msg.text);
          break;
        case "turn_complete":
          sealTranscriptTurn();
          break;
        case "interrupted":
          flushAudioPlayback();
          sealTranscriptTurn();
          appendTranscript("sys", "[Interrotto dall'utente]");
          break;
        case "approval_request":
          state.approvalQueue.push({
            call_id: msg.call_id,
            tool: msg.tool,
            args: msg.args || {},
            preview_image: msg.preview_image || "",
            resolved: msg.resolved || null,
          });
          renderApprovalBanner();
          upsertToolLog({
            call_id: msg.call_id,
            tool: msg.tool,
            args: msg.args || {},
            status: "pending_approval",
          });
          break;
        case "tool_event":
          if (msg.status && msg.status !== "pending_approval") {
            state.approvalQueue = state.approvalQueue.filter((q) => q.call_id !== msg.call_id);
            renderApprovalBanner();
          }
          upsertToolLog(msg);
          break;
        case "safety_mode_updated":
          setSafetyUi(msg.mode);
          break;
        case "error":
          showToast(msg.message || "Errore sessione Live.", "error", 7000);
          appendTranscript("sys", `ERRORE: ${msg.message || "unknown"}`);
          break;
        default:
          break;
      }
    });

    ws.addEventListener("close", (ev) => {
      flushAudioPlayback();
      state.approvalQueue = [];
      renderApprovalBanner();
      setConnStatus("offline");
      state.ws = null;
      if (ev.code === 4001) {
        openSettingsModal();
      }
      appendTranscript("sys", `Sessione chiusa (code ${ev.code}).`);
    });

    ws.addEventListener("error", () => {
      showToast("Errore connessione WebSocket.", "error");
    });
  }

  function disconnectLive() {
    if (state.ws) {
      try { state.ws.close(1000, "client_disconnect"); } catch (_) {}
      state.ws = null;
    }
    flushAudioPlayback();
    setConnStatus("offline");
  }

  function endSessionCleanly() {
    disconnectLive();
    stopScreenShare();
    stopMic();
    state.approvalQueue = [];
    renderApprovalBanner();
    showToast("Sessione terminata.", "ok");
  }

  async function triggerEmergencyStop() {
    flushAudioPlayback();
    state.approvalQueue = [];
    renderApprovalBanner();
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "emergency_stop" }));
    }
    try {
      const res = await apiFetch("/api/emergency-stop", { method: "POST" });
      showToast(`STOP EMERGENZA eseguito (${res.stopped_sessions} sessioni arrestate).`, "error");
    } catch (err) {
      showToast(`Errore arresto emergenza: ${err.message}`, "error");
    }
    disconnectLive();
  }

  async function changeSafetyMode(mode) {
    setSafetyUi(mode);
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "set_safety_mode", mode }));
    }
    try {
      const updated = await apiFetch("/api/config", {
        method: "POST",
        body: JSON.stringify({ safety_mode: mode }),
      });
      applyStatus(updated);
      showToast(`Sicurezza impostata su ${mode.toUpperCase()}.`, "ok");
    } catch (err) {
      showToast(`Errore aggiornamento sicurezza: ${err.message}`, "error");
    }
  }

  // Settings Modal with focus trap
  function openSettingsModal() {
    state.lastFocusBeforeModal = document.activeElement;
    el.cfgApiKey.value = "";
    el.cfgApiKey.type = "password";
    el.toggleKeyBtn.textContent = "Mostra";
    el.settingsModal.classList.add("open");
    el.cfgApiKey.focus();
  }

  function closeSettingsModal() {
    el.settingsModal.classList.remove("open");
    if (state.lastFocusBeforeModal && typeof state.lastFocusBeforeModal.focus === "function") {
      state.lastFocusBeforeModal.focus();
    }
  }

  function trapModalFocus(ev) {
    if (!el.settingsModal.classList.contains("open") || ev.key !== "Tab") return;
    const focusables = el.settingsModal.querySelectorAll(
      'button:not(:disabled), input:not(:disabled), select:not(:disabled)'
    );
    if (focusables.length === 0) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (ev.shiftKey && document.activeElement === first) {
      ev.preventDefault();
      last.focus();
    } else if (!ev.shiftKey && document.activeElement === last) {
      ev.preventDefault();
      first.focus();
    }
  }

  // Event bindings
  el.themeBtns.forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themeTarget));
  });

  el.safetyConfirmBtn.addEventListener("click", () => changeSafetyMode("confirm"));
  el.safetyAutoBtn.addEventListener("click", () => changeSafetyMode("auto"));
  el.connectBtn.addEventListener("click", connectLive);
  el.shareScreenBtn.addEventListener("click", toggleScreenShare);
  el.sendFrameBtn.addEventListener("click", captureAndSendFrame);
  el.micBtn.addEventListener("click", toggleMic);
  el.fpsSelect.addEventListener("change", restartFrameLoop);
  el.gridToggleBtn.addEventListener("click", () => {
    state.gridEnabled = !state.gridEnabled;
    localStorage.setItem(GRID_STORAGE_KEY, state.gridEnabled ? "1" : "0");
    updateGridButtonUi();
    if (state.screenStream && state.wsStatus === "live") captureAndSendFrame();
  });
  el.endSessionBtn.addEventListener("click", endSessionCleanly);
  el.emergencyStopBtn.addEventListener("click", triggerEmergencyStop);
  el.approveBtn.addEventListener("click", () => sendApprovalDecision(true));
  el.rejectBtn.addEventListener("click", () => sendApprovalDecision(false));

  el.clearTranscriptBtn.addEventListener("click", () => {
    el.transcriptLog.innerHTML = "";
  });

  el.clearLogBtn.addEventListener("click", () => {
    state.toolLogs = [];
    state.toolLogMap.clear();
    state.selectedCallId = null;
    renderToolTable();
    el.detailTitle.textContent = "Dettaglio / Output Live Antigravity";
    el.detailStatus.textContent = "--";
    el.detailContent.textContent = "Log svuotato.";
  });

  el.testDesktopBtn.addEventListener("click", async () => {
    try {
      const info = await apiFetch("/api/desktop/test-info", { method: "POST" });
      el.telScreen.textContent = `${info.width}x${info.height}`;
      el.detailTitle.textContent = "Desktop DPI Check";
      el.detailStatus.textContent = "OK";
      el.detailContent.textContent = JSON.stringify(info, null, 2);
      showToast(`Monitor rilevato: ${info.width}x${info.height}`, "ok");
    } catch (err) {
      showToast(`Test DPI fallito: ${err.message}`, "error");
    }
  });

  el.textForm.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = el.textInput.value.trim();
    if (!text || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    state.ws.send(JSON.stringify({ type: "text", text }));
    sealTranscriptTurn();
    appendTranscript("user", text);
    sealTranscriptTurn();
    el.textInput.value = "";
  });

  el.openSettingsBtn.addEventListener("click", openSettingsModal);
  el.closeSettingsBtn.addEventListener("click", closeSettingsModal);
  el.cancelSettingsBtn.addEventListener("click", closeSettingsModal);
  el.settingsModal.addEventListener("click", (ev) => {
    if (ev.target === el.settingsModal) closeSettingsModal();
  });

  el.toggleKeyBtn.addEventListener("click", () => {
    const isPwd = el.cfgApiKey.type === "password";
    el.cfgApiKey.type = isPwd ? "text" : "password";
    el.toggleKeyBtn.textContent = isPwd ? "Nascondi" : "Mostra";
  });

  el.refreshModelsBtn.addEventListener("click", async () => {
    el.refreshModelsBtn.disabled = true;
    try {
      const data = await apiFetch("/api/models");
      populateModelSuggestions(data.models || []);
      showToast(`Trovati ${(data.models || []).length} modelli Live compatibili.`, "ok");
    } catch (err) {
      showToast(`Verifica modelli fallita: ${err.message}`, "error");
    } finally {
      el.refreshModelsBtn.disabled = false;
    }
  });

  el.settingsForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    el.saveSettingsBtn.disabled = true;
    try {
      const payload = {
        gemini_live_model: el.cfgModel.value.trim() || "gemini-live-1",
        gemini_voice: el.cfgVoice.value,
        agy_workspace: el.cfgWorkspace.value.trim(),
        safety_mode: el.cfgSafety.value,
      };
      const apiKey = el.cfgApiKey.value.trim();
      if (apiKey) payload.gemini_api_key = apiKey;

      const updated = await apiFetch("/api/config", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      applyStatus(updated);
      closeSettingsModal();
      showToast("Configurazione salvata in .env.", "ok");
    } catch (err) {
      showToast(`Errore salvataggio: ${err.message}`, "error");
    } finally {
      el.saveSettingsBtn.disabled = false;
    }
  });

  document.addEventListener("keydown", (ev) => {
    trapModalFocus(ev);

    if (ev.shiftKey && ev.key === "Escape") {
      ev.preventDefault();
      triggerEmergencyStop();
      return;
    }

    if (el.settingsModal.classList.contains("open")) {
      if (ev.key === "Escape") {
        ev.preventDefault();
        closeSettingsModal();
      }
      return;
    }

    const activeTag = (document.activeElement && document.activeElement.tagName) || "";
    const isTyping = activeTag === "INPUT" || activeTag === "TEXTAREA" || activeTag === "SELECT";

    if (!isTyping && state.approvalQueue.length > 0) {
      if (ev.key === "Enter") {
        ev.preventDefault();
        sendApprovalDecision(true);
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        sendApprovalDecision(false);
      }
    }
  });

  // Init
  applyTheme(localStorage.getItem(THEME_STORAGE_KEY) || "system");
  updateGridButtonUi();
  updateSessionControls();
  refreshStatus();
})();
