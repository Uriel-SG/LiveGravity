# Task T-02: Click Precision 3-Tier Pipeline
Status: DONE | Updated: 2026-12-22

## Obiettivo & Decisioni (ADR)
- Sostituire la stima cieca di coordinate su video 1 FPS compresso con una pipeline a 3 livelli:
  1. **Windows UI Automation (`uiautomation`)**: `desktop_list_elements` + `desktop_click_element` con `UIAutomationInitializerInThread` per threadpool `asyncio.to_thread`.
  2. **High-Res Vision Grounding (`backend/tools/grounding.py`)**: `desktop_locate_and_click` cattura screenshot full-res monitor primario (`ImageGrab.grab`) e interroga `gemini-2.5-flash` con schema JSON `box_2d` `[ymin, xmin, ymax, xmax]`.
  3. **Visual Grid + Pre-Approval Crosshair**: `SetProcessDpiAwareness(2)` prima di `import pyautogui`, griglia 0-1000 sui frame live (toggle ON di default) e crop 260×260 con mirino rosso nel banner di approvazione.

## File Toccati & Contratti Chiave
- `backend/tools/desktop.py`: DPI fix top-level, `desktop_click_px`, `desktop_list_elements`, `desktop_find_element`, `desktop_click_element`, `capture_target_preview_b64`.
- `backend/tools/grounding.py`: `parse_box_2d_center`, `locate_target_on_screen`.
- `backend/live_bridge.py`: `_pre_resolve_pointer_tool` prima del gate di approvazione + 3 nuovi tool dichiarati + system instruction gerarchica.
- `static/index.html`, `static/styles.css`, `static/app.js`: toggle `Griglia 0-1000` + anteprima mirino rosso nel banner approvazione.
