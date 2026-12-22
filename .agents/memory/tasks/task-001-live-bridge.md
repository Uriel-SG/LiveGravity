# Task T-01: LiveGravity Bridge MVP
Status: DONE | Updated: 2026-12-22

## Obiettivo & Decisioni (ADR)
- Web app locale che replica screen sharing (`getDisplayMedia`) + voce bidirezionale (`AudioWorklet` 16kHz in / 24kHz out) verso Gemini Live API (`google-genai`), con tool calling asincrono verso `PyAutoGUI` e `agy` CLI.
- Coordinate desktop normalizzate `0..1000` mappate DPI-aware sul monitor primario.
- Gate di approvazione manuale (`confirm` default) + `Shift+Esc` stop emergenza.

## File Toccati & Contratti Chiave
- `backend/config.py`: `AppSettings`, `load_settings`, `save_settings`, `mask_api_key`, `find_agy_path`.
- `backend/tools/desktop.py`: `desktop_get_info`, `desktop_click`, `desktop_move`, `desktop_drag`, `desktop_type_text`, `desktop_press_hotkey`, `desktop_scroll`, `desktop_open_app_or_url`.
- `backend/tools/antigravity.py`: `AntigravityRunner` (`stream-json`, tracking `last_conversation_id`, cancel).
- `backend/live_bridge.py`: `LiveBridgeSession`, tool declarations (`desktop_*` + `antigravity_*`), approval gate `confirm`/`auto`, emergency stop.
- `backend/main.py`: FastAPI REST (`/api/status`, `/api/config`, `/api/models`, `/api/desktop/test-info`, `/api/emergency-stop`) + `/ws/live`.
- `static/*`: console multi-tema (`foundry-dark`, `swiss-light`, `phosphor-ops`) + `pcm-worklet.js`.

## Stato & Note / Gotchas
- [x] Creato `.venv` e `.env` vuoto
- [x] Creati config, desktop tools, agy runner, static UI, `run.py`, `start.ps1`, `README.md`
- [x] Ispezione firma `google-genai` installata (`3.12.0`: `send_realtime_input(audio=, video=)`, `send_tool_response(function_responses=)`, `send_client_content(turns=)`)
- [x] `backend/live_bridge.py`, `backend/main.py`, `tests/test_bridge.py`
- [x] Verifica: `pytest` 8/8 passed, `IMPORT_OK`, `NO_NATIVE_DIALOGS_OK`, smoke test `GET /` 200, `AGY=True`, `SCREEN=1920x1200`
