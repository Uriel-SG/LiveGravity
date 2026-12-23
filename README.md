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

To control Web apps and Web ERPs **inside your already logged-in Chrome** (no re-login):
1. Open `chrome://extensions` in Chrome and enable **Developer mode**.
2. Click **Load unpacked** and select the `extension/` folder of this repository. After an update, press **Reload** on the extension card.
3. The **LiveGravity DOM Bridge** badge turns **`ON`** and `EXT ON` appears in the LiveGravity top bar. *(Alternatively, use **Chrome CDP** on port `9222`.)*

Share the **entire screen**, not a single window: only then do video coordinates match the mouse.

## Key Features

### 1. Precision
Every click goes through the most reliable engine available:

| Engine | Used for | How it finds the target |
| :--- | :--- | :--- |
| **DOM** (extension or CDP) | Web pages, iframes, open shadow DOM | Real elements with stable ids, one shared engine: `extension/page_agent.js` |
| **UI Automation** | Windows apps and desktop ERPs | One cached query per window (`backend/tools/uia.py`), any depth, nameless fields labelled from the caption beside them |
| **Local OCR + shapes** | Remote Desktop, Citrix, custom-drawn ERPs | Windows built-in text recognition plus field, button and checkbox detection (`backend/tools/pixels.py`), 0.1-0.4 s, nothing leaves the PC |
| **Visual anchors** | Citrix, RDP, legacy apps | OpenCV template matching, tolerant to zoom, nearest twin wins |
| **Vision grounding** | Anything else | Gemini `box_2d` on the full screen, then on an enlarged crop; large corrections are confirmed by another look |

Guards applied before the mouse moves:
- **Twins are never guessed.** Two "Delete" buttons return `ambiguous` with their ids and row context.
- **Near misses are corrected.** A coordinate that falls just beside a control snaps to it.
- **Covered targets are not clicked**, neither on the desktop (`occluded`) nor in pages (`covered`).
- **Stale marks are re-checked** and followed if the window moved, refused if the control is gone.
- **The LiveGravity console is never automated**, and focus returns to your app after an approval.
- Titlebar close button, browser address bar and Windows taskbar are protected.

**Safe when confused.** After a failed check nothing is deleted without your approval, in any mode; a checkbox is never switched back by a second click; an assistant that goes round in circles is stopped and must say what is done and what is not.

**Never says "done" without proof.** When a result is not confirmed by the application itself, an independent inspector compares the screen before and after with what you asked, side effects included. If the assistant ends its turn without checking, the bridge checks for it and sends it back to fix the mistake.

After each action the bridge waits until the interface has reacted, reports what changed (even a single checkbox), reads typed text back (`text_verified`, `matched`) and sends a fresh frame to Gemini.

**Microsoft Office in any language.** Shortcuts change with the interface language (in Italian Word `Ctrl+B` saves), so Word is driven through its document model (`word_read`, `word_format`, `word_edit`) and Word, Excel and PowerPoint through language-independent commands (`office_command`). Shortcuts that would do something else are refused.

### 2. Speed
- Click plus verification adapts to the app instead of using fixed pauses.
- `desktop_run_sequence` runs up to 12 steps in one call and stops at the first failure.
- Actions requested in parallel are executed strictly in order: there is only one mouse.
- When a Live model runs out of quota the session moves to another one; a model that goes silent mid-task is woken up.
- Vision calls have a timeout and move to another model when a quota is exhausted.
- Static frames are not resent; small changes are.

### 3. Safety
- **`Smart` (default)** runs reversible actions immediately and asks before *Save, Delete, Send, Pay...*, shell commands, app launches and shortcuts such as `Alt+F4`. **`Confirm`** asks for everything, **`Auto`** never asks.
- **Approvals come to you.** The question appears in a small banner at the top of the screen, above every other window, with *Yes*, *No* and a sound; the page asks too, and the first answer counts. The banner never takes the focus from the program in use, is invisible to screen captures (the assistant cannot see or press it), and moves to the bottom when it would hide the target. A *No*, or 60 seconds of silence, is final until you speak again.
- **Emergency stop**: `Shift+Esc` works system-wide during a live session, plus the top-bar button and the PyAutoGUI corner failsafe.
- The local server only accepts its own page and the Chrome extension: other websites cannot connect to it.
- Password fields are never read, neither in pages nor in Windows apps.

### 4. Skills and learning
- **Learn by Watching**: press record, perform the task, stop. Clicks, double clicks, drags, scrolls, shortcuts and the final text of each field become a `SKILL.md` with inputs, steps and checks. Plain keystrokes and passwords are not logged; text typed in ordinary fields and up to 10 screenshots are sent to Gemini to write the skill.
- If Gemini is unavailable the recorded steps are saved as they are, so a demonstration is never lost.
- A new skill is available immediately in the running conversation. You can also teach one by voice, or edit it in the **Skills** window.
- Skills and anchors stay on your PC (`skills/` and `anchors/` are gitignored).

### 5. Long conversations
Context compression and session resumption keep a voice + screen session going beyond the Live API limits and reconnect after a network drop.

### 6. Interface
Installable PWA, light/dark/system theme, English and Italian for both interface and voice.

## Limits
- Only the **primary monitor** is captured and clicked.
- Windows running **as administrator** ignore input from a normal process: start LiveGravity as administrator to control them.

## Practice ERP

`demo_erp/` is a small invented ERP with the same data in a web and a desktop version (the latter opaque to Windows, like Remote Desktop), seven spoken tasks and an automatic judge. See [demo_erp/README.md](demo_erp/README.md).

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
