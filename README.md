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

- **3-Tier Click Precision**:
  1. Direct launch for apps, URLs, and Desktop items (`desktop_open_app_or_url`).
  2. **Windows UI Automation** (`desktop_list_elements` / `desktop_click_element`) covering the active window, Desktop icons, and taskbar.
  3. **High-Res Vision Grounding** (`desktop_locate_and_click` using `gemini-flash-lite-latest` and `box_2d`) + optional `0..1000` coordinate grid overlay on live frames.
- **Safety Controls**:
  - **Confirm Mode (default)** with a cropped red-crosshair target preview before every click (`Enter` to approve, `Esc` to reject).
  - **End Session** button in the top bar to disconnect Live, stop screen sharing, and mute the mic in one click.
  - **Emergency Stop** (`Shift+Esc`) + PyAutoGUI failsafe (move mouse to a screen corner).
- **Gemini Light / Dark & EN / IT**:
  - Defaults to **System** theme (`prefers-color-scheme`) with manual **Light** / **Dark** toggle.
  - Defaults to **English (`EN`)** with an instant **`EN / IT`** language switcher for both the UI and Gemini Live's spoken language.
