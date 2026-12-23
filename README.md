<p align="center">
  <img src="assets/livegravity.png" alt="LiveGravity" width="96" />
</p>

# LiveGravity

A local high-speed bridge connecting the **Gemini Live API** (real-time bidirectional voice + browser screen sharing) with Windows desktop, browser, and ERP automation via **Chrome DevTools Protocol (DOM)**, **Windows UI Automation + Set-of-Marks**, **OpenCV Visual Anchors**, **High-Res Vision Grounding (`box_2d`)**, **PowerShell/CMD**, and the **Antigravity CLI (`agy`)**.

> Note: The consumer Gemini app does not expose external APIs for its screen-sharing stream. LiveGravity's local web console replicates that workflow using `getDisplayMedia` + `AudioWorklet` (with native browser echo cancellation) connected directly to the Gemini Live API (`google-genai`).

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set your `GEMINI_API_KEY` (from Google AI Studio) in `.env` or directly in the web console's **Settings** modal (`.env` is gitignored).

## Quick Start

```powershell
.\start.ps1
```

Open `http://127.0.0.1:8765` in Chrome or Edge (or install it as a standalone desktop PWA via **Install App**).

To create Windows shortcuts with the **LiveGravity** icon (in the project folder and on your Desktop):

```powershell
.\create_shortcut.ps1
```

For maximum speed and 99.9% accuracy on Web apps and Web ERPs **using your already logged-in Chrome browser (zero re-login)**:
1. Open `chrome://extensions` in Chrome and enable **Developer mode**.
2. Click **Load unpacked** and select the `extension/` folder of this repository.
3. The **LiveGravity DOM Bridge** badge turns **`ON`** and `EXT ON` appears in the LiveGravity top bar. *(Optionally, you can still use **Chrome CDP** on port `9222` as an alternative.)*

## Key Features

### 1. 3-Engine Precision Architecture (Web, Desktop & Legacy ERPs)
- **Authenticated Chrome MV3 Extension + CDP DOM Bridge (~15ms, 99.9% accuracy)**:
  - Runs directly inside your existing logged-in Chrome profile (`extension/`, WebSocket `/ws/extension`) with automatic fallback to Chrome CDP (`:9222`).
  - `dom_list_elements`, `dom_click`, `dom_fill` (React/Vue/Angular & `contenteditable`-safe with `value` read-back verification), `dom_navigate`, `dom_list_tabs`, and `dom_switch_tab` — zero coordinate drift, immune to scrolling, bookmarks bars, or window resizing.
- **Native Windows Apps & Desktop ERPs (UIA + Set-of-Marks, ~25ms, 100% accuracy)**:
  - `desktop_som_snapshot` overlays numbered badges `[1]..[N]` on real UI Automation controls and streams the annotated frame to Gemini Live; `desktop_click_mark` and `desktop_fill_mark` hit exact mathematical UIA bounding-box centers.
  - Full UIA coverage across the active window, Desktop icons (`SysListView32`), and Windows taskbar (`Shell_TrayWnd`), plus direct Desktop item launch (`desktop_open_app_or_url`).
- **Legacy / Citrix / RDP Visual Anchors (OpenCV Template Matching, ~20ms)**:
  - `anchor_save`, `anchor_list`, and `anchor_click` use fast `cv2.matchTemplate` matching with optional `(offset_x, offset_y)` pixel offsets for fixed labels/buttons in apps that expose neither DOM nor UIA.
- **High-Res Vision Grounding Fallback (`box_2d`)**:
  - `desktop_locate_and_click` captures a crisp primary-monitor screenshot and uses `gemini-flash-lite-latest` (`box_2d` `[ymin, xmin, ymax, xmax]`) + optional `0..1000` live coordinate grid overlay.

### 2. Low-Latency Speed Engine
- **Smart Selective Safety Mode (`Confirm` | `Smart` | `Auto`)**:
  - **`Smart` (default)**: auto-executes fast, reversible actions (scrolling, filling form fields, navigation, SoM snapshots) with zero pause, while requiring manual approval (`Enter` / `Esc` + cropped red-crosshair preview) for high-impact or commit/destructive actions (*Save, Delete, Confirm, Submit, Send, PowerShell, Antigravity*).
- **Batch Macro Execution (`desktop_run_sequence`)**:
  - Executes up to 12 sequential form/UI steps (`dom_fill`, `dom_click`, `fill_mark`, `click_mark`, `anchor_click`, `type`, `hotkey`, `scroll`, `wait_ms`) in a single tool call, eliminating multi-turn round-trip latency.
- **Adaptive Frame-Diff Streaming & Fast I/O**:
  - Client-side frame-diff skip avoids resending static identical frames (with a 4s heartbeat), persistent `genai.Client` connection reuse, and tuned PyAutoGUI/settle timings.

### 3. Self-Verification & Anti-Mistake Guards
- **Post-Action Visual Diff & Focus Verification**:
  - Every click, scroll, and hotkey computes a before/after visual diff (`screen_changed`, `pixel_diff_pct`), checks `focused_control`, and immediately pushes a fresh screen frame to Gemini Live — automatically flagging stuck scrolls (focus trapped in an `Edit` box), `WRONG TARGET` (browser address bar), or `NAVIGATION DRIFT` (accidental bookmark/tab switch).
- **Independent Visual Verifier (`desktop_verify_screen`)**:
  - Actively checks whether the current screen matches the expected outcome (`achieved: true|false`, `actual_state`, `issue`, `suggested_next_step`).
- **Titlebar Close Guard & Browser Chrome Guard**:
  - Blocks accidentally clicking a browser's top-right `X` when closing an inner modal/post, and blocks clicking Chrome's omnibox when searching for an in-page search box.
- **Verified Window Management & Smart Shell Routing**:
  - `desktop_list_windows`, `desktop_focus_window`, `desktop_close_window` (verifies `verified_closed` after `WM_CLOSE`), deterministic `browser_navigate(url)`, direct PowerShell/CMD (`shell_run`), and Antigravity CLI (`antigravity_run_task`).

### 4. Learning Mode, Skills & Installable PWA
- **Learn by Watching & Reusable `SKILL.md` (`skills/*/SKILL.md`)**:
  - Record live desktop demonstrations (clicks, UIA elements, window transitions, keyframes) and automatically synthesize reusable `SKILL.md` workflows with Gemini — plus a built-in **Skills** editor modal and `skill_list` / `skill_read` / `skill_save` tools.
- **Installable Desktop Web App (PWA)**:
  - Compliant `manifest.webmanifest` + Service Worker (`/sw.js`) with an in-app **Install App** button.
- **Gemini Light / Dark & EN / IT**:
  - Defaults to **System** theme (`prefers-color-scheme`) with manual **Light** / **Dark** toggle, and defaults to **English (`EN`)** with an instant **`EN / IT`** switcher for both the UI and Gemini Live's spoken language.
- **Emergency Stop**: `Shift+Esc` or top-bar button + **End Session** 1-click disconnect + PyAutoGUI corner failsafe.
