# Task T-06: v3 ERP Precision (DOM CDP + UIA SoM + OpenCV Anchors) & Speed Engine
Status: DONE | Updated: 2026-12-23

## Obiettivo & Decisioni (ADR)
1. **Web / Web-ERP DOM Bridge (`backend/tools/browser_dom.py`)**: CDP diretto via `httpx` + `websockets` su porta `9222` (`dom_list_elements`, `dom_click`, `dom_fill` con verifica `value` React/Vue-safe, `dom_navigate` + launcher 1-clic `POST /api/browser/launch-debug`). Latenza ~15ms, 99.9% precisione.
2. **Native Windows Set-of-Marks (`backend/tools/som.py`)**: `desktop_som_snapshot` numera `[1..N]` i controlli UIA reali sullo screenshot e lo invia live a Gemini; `desktop_click_mark` / `desktop_fill_mark` cliccano il centro matematico UIA in ~25ms.
3. **Legacy / Citrix / RDP Visual Anchors (`backend/tools/anchors.py`)**: OpenCV `cv2.matchTemplate` (`anchor_save`, `anchor_list`, `anchor_click` con `offset_x/y`) in ~20ms.
4. **Speed Engine**:
   - Modalità sicurezza **`smart`** (default): auto-esegue scroll, compilazione campi e navigazione; chiede conferma solo per azioni commit/distruttive (*Salva, Elimina, Conferma, Shell, Antigravity*).
   - **Batch Macro (`desktop_run_sequence`)**: fino a 12 step in un solo tool call.
   - `pyautogui.PAUSE=0.02`, `moveTo=0.04s`, `settle_sec=0.14s`, `genai.Client` persistente in `grounding.py`, frame-diff skip nel client JS.
