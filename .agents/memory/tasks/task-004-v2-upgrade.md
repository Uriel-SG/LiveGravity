# Task T-05: LiveGravity v2 — PWA, Learning Skills, Self-Verification & Shell Routing
Status: DONE | Updated: 2026-12-22

## Obiettivo & Decisioni (ADR)
1. **PWA**: `manifest.webmanifest`, `/sw.js`, `icon-192.png`, `icon-512.png`, pulsante `Install App` (`beforeinstallprompt`).
2. **Skills & Learning Mode (`backend/tools/skills.py`)**: cartella `skills/<slug>/SKILL.md` + `SkillRecorder` (polling `GetAsyncKeyState` + UIA `ControlFromPoint` + keyframes) + sintesi via `gemini-flash-lite-latest` + modale UI Skills + tool `skill_list`/`skill_read`/`skill_save`.
3. **Self-Verification & Anti-Mistake Guards (`backend/tools/desktop.py`)**:
   - Diff visivo pre/post azione (`capture_screen_thumb` + `compute_diff_pct`) + `get_focused_control_info()` per segnalare scroll bloccati in campi `Edit` o clic a vuoto.
   - **Titlebar Close Guard**: blocca clic sul pulsante `X` in alto a destra della finestra salvo `allow_window_close=True`.
   - **Browser Chrome Guard & Drift Detection**: blocca `desktop_click_element` sull'omnibox/barra preferiti di Chrome (`in_browser_chrome`), segnala `WRONG TARGET` / `NAVIGATION DRIFT`, aggiunge `browser_navigate(url)` (Ctrl+L + paste + Enter), `desktop_verify_screen(expected_state)` e push automatico di uno screenshot fresco dopo ogni azione desktop mutante.
   - **Window Ops**: `desktop_list_windows`, `desktop_focus_window`, `desktop_close_window` con verifica post-`WM_CLOSE` (`verified_closed`).
4. **Smart Shell Routing (`backend/tools/shell.py`)**: `shell_run(powershell|cmd)` per operazioni file/OS deterministiche e rapide, affiancato ad `antigravity_run_task` e `desktop_*`.
