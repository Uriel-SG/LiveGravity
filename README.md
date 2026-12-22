<p align="center">
  <img src="assets/livegravity.png" alt="LiveGravity" width="96" />
</p>

# LiveGravity

A local bridge connecting the **Gemini Live API** (real-time bidirectional voice + browser screen sharing) with Windows desktop execution via **Windows UI Automation**, **High-Res Vision Grounding (`box_2d`)**, **PyAutoGUI**, and the **Antigravity CLI (`agy`)**.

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

Open `http://127.0.0.1:8765` in Chrome or Edge.

To create Windows shortcuts with the **LiveGravity** icon (in the project folder and on your Desktop):

```powershell
.\create_shortcut.ps1
```

## Key Features

- **Installable Desktop Web App (PWA)**:
  - Compliant `manifest.webmanifest` + Service Worker (`/sw.js`) with an in-app **Install App** button (Chrome/Edge standalone window).
- **Learning Mode & Reusable Skills (`skills/*/SKILL.md`)**:
  - **Learn by Watching**: record your clicks, UIA controls, window transitions, and keyframes on Windows, then automatically synthesize a reusable `SKILL.md` workflow with Gemini.
  - Built-in **Skills** modal to create, edit, or delete `SKILL.md` procedures — plus `skill_list`, `skill_read`, and `skill_save` tools for Gemini Live.
- **Self-Verifying Desktop Control & Anti-Mistake Guards**:
  - Every click, scroll, and hotkey computes a post-action visual diff (`screen_changed`, `pixel_diff_pct`) and inspects `focused_control` — automatically warning Gemini Live if scrolling failed (e.g. focus trapped inside a search bar) so it self-corrects without user intervention.
  - **Titlebar Close Guard**: blocks accidentally clicking a browser's top-right `X` when closing an inner modal/post.
  - **Verified Window Management** (`desktop_list_windows`, `desktop_focus_window`, `desktop_close_window` with post-close verification).
- **Smart Execution Routing (Shell vs Antigravity vs Visual GUI)**:
  - Direct **PowerShell / CMD** tool (`shell_run`) for fast deterministic file/process/system operations, **Antigravity CLI (`agy`)** for multi-step coding/research, and **3-Tier Visual Precision** (Direct Desktop launch → Windows UI Automation → High-Res `box_2d` Vision Grounding) for live UI interaction.
- **Safety Controls**:
  - **Confirm Mode (default)** with a cropped red-crosshair target preview before every click (`Enter` to approve, `Esc` to reject).
  - **End Session** button in the top bar to disconnect Live, stop screen sharing, and mute the mic in one click.
  - **Emergency Stop** (`Shift+Esc`) + PyAutoGUI failsafe (move mouse to a screen corner).
- **Gemini Light / Dark & EN / IT**:
  - Defaults to **System** theme (`prefers-color-scheme`) with manual **Light** / **Dark** toggle.
  - Defaults to **English (`EN`)** with an instant **`EN / IT`** language switcher for both the UI and Gemini Live's spoken language.
