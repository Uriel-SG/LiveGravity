# Project Memory Index: LiveGravity Bridge
Updated: 2026-12-22 15:40 | Stack: Python 3.13, FastAPI, WebSocket, google-genai, PyAutoGUI, agy CLI, Vanilla JS

## Architettura, ADR & Vincoli Globali
- **Core Stack**: Backend FastAPI/uvicorn (`127.0.0.1:8765`), ponte WebSocket `/ws/live` verso `google-genai` Live API (`v1beta`), tool desktop `PyAutoGUI` + `pyperclip`, delega `agy -p --output-format stream-json`, console web statica multi-tema (`foundry-dark`, `swiss-light`, `phosphor-ops`).
- **[2026-12-22] Bridge via Web App Locale**: Uso di `getDisplayMedia` + `AudioWorklet` PCM16k/24k invece di hook sull'app consumer Gemini — *Motivazione*: l'app consumer non espone stream/API esterne; il browser offre AEC nativa e selezione finestra/schermo — *Alternative scartate*: scraping/cattura finestra app consumer.
- **[2026-12-22] Dual Execution + Approval Gate**: Controllo diretto desktop (`desktop_*`) + delega `agy` (`antigravity_*`) con modalità `confirm` di default e `Shift+Esc` emergency stop — *Motivazione*: richiesta utente per controllo mouse/tastiera con sicurezza.
- **[2026-12-22] Clipboard Paste Unicode**: `desktop_type_text` usa `pyperclip` + `Ctrl+V` ripristinando gli appunti — *Motivazione*: `pyautogui.write` fallisce su accenti italiani/Unicode.
- **Vincoli & Gotchas Noti**:
  - Live API richiede `http_options={"api_version": "v1beta"}`.
  - `session.receive()` in `google-genai` termina a ogni turno: wrappare in `while not self._stopped:`.
  - Abilitare `SetProcessDpiAwareness(2)` prima di `pyautogui.size()`.
  - Non esporre mai `GEMINI_API_KEY` raw nelle API HTTP/WS o in git (`.env` ignorato).
  - UI conforme a `bespoke-web-portals` (zero gradienti neon, zero `rounded-2xl`, zero `window.alert/confirm/prompt`).

## Indice dei Task & Moduli (Scegli quale approfondire)
| ID | Task / Modulo | Stato | File Dettaglio | Sintesi 1-riga |
| :--- | :--- | :--- | :--- | :--- |
| T-01 | LiveGravity Bridge MVP | DONE | `tasks/task-001-live-bridge.md` | Backend FastAPI, bridge Live API, tool desktop/agy, UI multi-tema, 8/8 test OK |
| T-02 | Click Precision 3-Tier | DONE | `tasks/task-002-precision-clicks.md` | Windows UIA (`desktop_click_element`), High-Res Vision `box_2d`, griglia 0-1000 + mirino |
| T-03 | Gemini Light/Dark Restyle | DONE | `tasks/task-003-restyle.md` | Stile leggero Gemini Light/Dark + default Sistema, `Termina Sessione`, fix clipping viewport |
| T-04 | Icona & GitHub Publish | DONE | `tasks/task-003-restyle.md` | Icona LiveGravity (`.png`/`.ico`/favicon), `create_shortcut.ps1`, push su `Uriel-SG/LiveGravity` |
| T-05 | v2 PWA, Skills, Self-Verify, Shell | DONE | `tasks/task-004-v2-upgrade.md` | PWA installabile, SkillRecorder/`SKILL.md`, self-verification + titlebar guard + window ops, `shell_run` |
| T-06 | v3 ERP Precision & Speed Engine | DONE | `tasks/task-005-v3-erp-speed.md` | DOM CDP (`~15ms`), UIA Set-of-Marks (`~25ms`), OpenCV Anchors (`~20ms`), `Smart` safety, batch macro, frame-diff skip |
| T-07 | v4 Review precisione & apprendimento | DONE (da validare) | `tasks/task-007-v4-precision-review.md` | UIA in cache, motore DOM unico, gemelli mai indovinati, righe di tabella, registratore con hook, prompt senza formule, controllo Origin |
