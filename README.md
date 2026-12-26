<p align="center">
  <img src="assets/livegravity.png" alt="LiveGravity" width="96" />
</p>

# LiveGravity

**Website: [livegravity.urielsec.com](https://livegravity.urielsec.com)** · [Download for Windows](https://github.com/Uriel-SG/LiveGravity/releases/latest)

**Talk to your Windows PC and let it do the work.** LiveGravity is a local bridge between the **Gemini Live API** (real-time voice plus screen sharing) and your desktop: it clicks, types, reads, checks the result and tells you how it went. It works in web pages, mail and chat, Windows apps, Microsoft Office, and in programs that are only a picture to Windows, such as an ERP seen through Remote Desktop. It also works without you in front of it: long jobs in the background, tasks at a set time, and orders from your phone.

> The consumer Gemini app offers no external API for its screen-sharing stream. LiveGravity recreates that workflow in a local web console (screen capture + `AudioWorklet`, with the browser's echo cancellation) connected to the Gemini Live API through `google-genai`.

**Contents:** [Quick start](#quick-start) · [What you can ask](#what-you-can-ask) · [Features](#features) · [Architecture](#architecture) · [Gemini fallback and recovery](#gemini-fallback-and-recovery) · [Configuration](#configuration) · [Tools](#tools-available-to-the-model) · [Privacy](#privacy-and-security) · [Troubleshooting](#troubleshooting) · [Limits](#limits) · [Development](#development) · [License](#license)

## Quick start

### With the installer

1. Download `LiveGravity-<version>-win64.msi` from [Releases](https://github.com/Uriel-SG/LiveGravity/releases) and open it. It installs for your user only, without administrator rights, and adds LiveGravity to the Start menu and the Desktop.
2. LiveGravity opens and asks for the only thing it needs, a **Gemini key**: it takes you to [Google AI Studio](https://aistudio.google.com/apikey), where it is free, and checks that it works.
3. Press **Start assistant**, allow the microphone, and speak.

The installer is not signed with a paid certificate, so Windows SmartScreen may warn you: *More info*, then *Run anyway*. It is built from this repository by [GitHub Actions](.github/workflows/build.yml), and its SHA-256 is published beside it.

**Updates:** when a new version is out, a bar at the top says so. Press **Update**: the program downloads it, checks its SHA-256 against the one GitHub declares, closes, installs it and reopens. Nothing is installed without that press. Versions before 4.1.2 have no such button: update them once by hand.

Closing the window closes the program, unless you switch on [Silent mode](#silent-mode). Settings, skills, memory and logs are in `%LOCALAPPDATA%\LiveGravity`, apart from the program: updating or removing it does not touch them.

### From the source

**Requirements:** Windows 10 or 11, Python 3.11 or later (developed on 3.13), Chrome or Edge, a Gemini API key. Optional: Microsoft Office, the Antigravity CLI (`agy`).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\start.ps1
```

1. Open `http://127.0.0.1:8765` in Chrome or Edge and follow the first-start guide for the key. It is saved in `.env`, which is gitignored.
2. Press **Start assistant**: voice, microphone and screen in one click. Speak, or type in the console.

The program captures the main screen by itself, so there is nothing to choose. **Share Screen** still shares through the browser, for example to show a single window: then coordinates do not match the mouse and only the more precise tools are used.

`Ctrl+C` in the terminal stops the server. `.\create_shortcut.ps1` creates shortcuts with the LiveGravity icon in the project folder and on the Desktop.

### Browser extension (recommended)

It lets LiveGravity work inside the Chrome you are already logged into:

1. Open `chrome://extensions` and enable **Developer mode**.
2. Click **Load unpacked** and choose the `extension/` folder (with the installer: `%LOCALAPPDATA%\Programs\LiveGravity\extension`).
3. The badge turns **ON** and the console shows `EXT ON`.

From version 2.2 on, the extension updates itself when LiveGravity does; before that, press **Reload** on its card. Without the extension, the **Chrome CDP** button starts a separate Chrome or Edge profile controlled through port `9222`.

## What you can ask

- *"What does Anna ask in her last mail? Answer that the quote arrives tomorrow, and send it."*
- *"Write to Mario on WhatsApp that I'm running late."* If there are two Marios, it asks which one.
- *"Organise a Google Meet with anna@example.com on Monday at ten, and invite her."*
- *"In this Excel sheet, how much do we still have to collect? Mark Bianchi's invoice as paid."*
- *"Add a slide with the unpaid invoices."*
- *"Save it in Documents, in the Invoices folder."*
- *"Is my PC all right?"* · *"Volume at thirty."* · *"Remind me in twenty minutes to call Marco."*
- *"Remember that for mail I use Outlook."*
- *"Open LinkedIn, look for this person and scroll down to the posts."*
- *"In Word, make only the title bold and centre it."*
- *"Register a stock receipt of 25 pieces of ART-1003, reason customer return."*
- *"Create a Python script in this folder, run it and close the message it shows."*
- *"Watch how I do this, then do it yourself with other values."*
- *"Lock the PC."*
- *"What do I have today?"* · *"Am I free on Thursday afternoon?"*
- *"Install Node and check that it works."* · *"On the server website, update the packages."*
- *"Every weekday at 8 send me the day's appointments and the weather in Rome."*
- From your phone: *"Send me the quote for Bianchi"*, *"what is on the screen?"*, *"update the website server"*.

## Features

### Everyday work

| Area | How it works |
| :--- | :--- |
| **Mail** (Gmail, Outlook) | Searches, reads, answers keeping signature and quoted text. New mails open as drafts through the service's own address, so recipient, subject and text arrive exact |
| **Chat** (WhatsApp, Telegram, Teams) | On the web or in the installed app. Checks that the message really appeared in the conversation. When a name fits two people it asks, in every safety mode |
| **Voice messages** (Telegram, WhatsApp, Signal) | "Send Anna a voice message saying I arrive at ten": LiveGravity presses the microphone, says it with its own voice and sends. Or it records you, and sends when you pause. It lends the microphone to the chat program meanwhile, and throws the recording away if the words are not the right ones. Its voice goes from the speakers to the PC's microphone, so it does not work with headphones |
| **Meetings** (Google Calendar and Meet, Outlook, Teams) | Day, time and guests are filled in exactly; the date is said aloud with its weekday; dates in the past are refused |
| **Web** | Searches and reads pages for you, naming the sites. The page you are working on is never replaced: other sites open in a new tab |
| **Excel** | Reads and writes cells, formulas, rows, formats, sorting, charts, sheets; exports to PDF. Has its own undo, because Excel forgets `Ctrl+Z` when a program changes a cell |
| **PowerPoint** | Adds, edits, moves and deletes slides, notes, images, formats; warns when the text does not fit |
| **Notes** (Notion, Notepad) | Adds under what is already there instead of replacing it |
| **Files** | Finds them through the Windows index in a fraction of a second. Completes *Save as* and *Open* windows and checks the file on disk; never replaces one without a yes |
| **Windows** | Opens any app by its everyday name, Store apps included; volume, brightness, theme, screenshots, settings pages, side-by-side windows |
| **PC check** | Disks, space, memory, network, antivirus, firewall, devices, crashes, updates and battery in about 3 seconds, reading only |

Short notes on these programs are given to the model the first time it meets each of them, so they cost nothing until needed.

### It remembers

- **Memory:** say *"remember that..."* and it stays for the next sessions. The notes are in the settings, where you can change or delete them. Passwords, card and bank numbers are refused.
- **"What do I have today?"** Connect your calendar in Settings and the answer is immediate, without opening anything.
- **Reminders** are said aloud while LiveGravity is open, or reach you as a notification or on the phone in silent mode; those missed are told at the next start.
- **Journal:** requests, actions, results and times of the last 14 days are kept in `logs/` on your PC, without images, audio or password fields. When something goes wrong, that is where to look. `JOURNAL=off` disables it.

### Voice

Thirty Gemini voices, each with a sample to listen to in the settings, and a speaking speed from 0.8x to 1.6x that does not change the pitch.

### Precision

Each target goes to the most reliable engine available for that window:

| Engine | Used for | How it finds the target |
| :--- | :--- | :--- |
| **DOM** (extension or CDP) | Web pages, iframes, open shadow DOM | Real elements with stable ids; the extension and CDP share `extension/page_agent.js` |
| **UI Automation** | Windows apps and desktop ERPs | One cached query per window; unnamed fields take the caption beside them |
| **Local OCR + shapes** | Remote Desktop, Citrix, custom-drawn programs | Windows' own text recognition plus detection of fields, buttons and checkboxes, 0.1-0.4 s |
| **Office object model** | Word, Excel, PowerPoint | The document itself, whatever the interface language |
| **Visual anchors** | Icons without text | OpenCV template matching on a saved image |
| **Vision grounding** | Anything else | Gemini `box_2d` on the full screen, then on an enlarged crop |

Before the mouse moves:

- **Twins are never guessed.** Two "Delete" buttons return `ambiguous`, with their ids and the text of their row.
- **Near misses are corrected** to the control right beside the point.
- **Covered targets are not clicked**, neither on the desktop nor in a page.
- **Old positions are checked again**: followed if the window moved, refused if the control is gone.
- **The LiveGravity console is never automated.**

### It checks its own work

- After each action LiveGravity waits for the interface to react, reports what changed, reads typed text back and sends Gemini a fresh frame.
- "Done" needs proof. When the application itself does not confirm the result, an **independent inspector** (a separate Gemini request) compares the screen before and after with what you asked, side effects included.
- If the assistant ends its turn without checking, the bridge checks for it and sends it back to fix the mistake, at most twice.
- A refusal by the program (not enough stock, locked record) is reported as it is: the assistant is instructed not to change other data to get around it.

### Safe when confused

- After a failed check **nothing is deleted without your approval, even in Auto**.
- A correction never runs again a command that was already executed.
- A checkbox is not switched back by a second click, and blocks of calls sent twice by the model are carried out once.
- A tool that fails three times in a row, or the same look repeated eight times, is not insisted upon: the assistant changes way or tells you.
- One request is limited to 45 actions. Beyond that, or when it keeps repeating refused calls, the assistant is stopped and must say what is done and what is not.
- "I'm scrolling down" followed by no action is noticed after 2.5 seconds and followed up.

### Approvals that come to you

| Mode | Behaviour |
| :--- | :--- |
| **Smart** (default) | Reversible actions run at once. Asks before save, delete, send, pay, sign, transfer, register..., before Enter in a chat or a mail, before the Delete key outside a text, shell commands, opening or closing programs, shortcuts such as `Alt+F4` |
| **Confirm** | Asks before every action that changes something |
| **Auto** | Does not ask, except before deleting after a failed check |

The question appears in a **banner above every other window**, with *Yes*, *No*, a sound and, for clicks on the desktop, a picture of the target. The page asks too, and the first answer counts.

- It does not take the focus from the program in use.
- It is invisible to screen captures, so the assistant can neither see nor press it.
- It moves to the bottom when it would cover the target.
- A *No*, or 60 seconds of silence, ends the request until you speak again.

**Emergency stop:** `Shift+Esc` works in any window during a session. There is also a button in the console, and moving the mouse into a corner of the screen triggers the PyAutoGUI failsafe.

### Speed

- One call can carry up to 12 steps (`desktop_run_sequence`) and stops at the first failure.
- Waiting times follow the application instead of being fixed.
- Actions run strictly in order, because there is only one mouse. A command that takes longer than 4 seconds lets the others go on, and a stuck tool gives the screen back after 90 seconds.
- Pages that Chrome slows down because another window covers them are driven at full speed.
- A script that opens a window returns control at once, so the assistant can answer that window or stop the script.
- "Scroll down to..." is a single call that stops when the text appears.
- Static screen frames are not resent; small changes are.

### Microsoft Office in any language

Shortcuts change with the interface language: in Italian Word `Ctrl+B` saves. Word is therefore driven through its document model (`word_read`, `word_format`, `word_edit`), which also proves that the rest of the document did not change. Excel and PowerPoint work the same way (`excel_*`, `slides_*`). For the rest all three accept language-independent commands (`office_command`), and shortcuts that would do something else are refused.

### Skills and learning

- **Learn by watching:** press record, perform the task, stop. Clicks, drags, scrolls, shortcuts and the final text of each field become a `SKILL.md` with inputs, steps and checks. It also works in Remote Desktop and custom-drawn programs, where names and values are read from the picture.
- **Learn by voice:** *"Remember that to do this you..."* saves a skill, or updates the one with the same name.
- A new skill is available at once in the running conversation, and can be edited in the **Skills** window.
- If Gemini is unavailable the recorded steps are saved as they are: a demonstration is never lost.
- Skills and anchors stay in `skills/` and `anchors/`, both gitignored.

### Jobs in the background

*"Install Node and check that it works"*, *"on the server website, update the packages and restart nginx"*, *"write me a script that renames these photos by date"*: LiveGravity does this work by itself, **without the screen**, while you go on with something else, and tells you aloud how it ended.

| Who does it | When |
| :--- | :--- |
| **Gemini Flash Lite** | Simple jobs. If they turn out to be long, Flash goes on from there |
| **Gemini Flash** | Installing, configuring, scripts, servers |
| **[Antigravity](https://antigravity.google)** | Only the hardest jobs, or all of them with **Always use Antigravity** in Settings, for those who have a Google AI plan. There you also choose its model and its effort |

- When Antigravity's quota is over, Flash goes on from where it stopped, and you are told. When one Gemini model is slow or out of quota, another one answers.
- The job as a whole needs your yes. After that, looking and ordinary changes go ahead; **what cannot be undone is asked again** (deleting, uninstalling, publishing, restarting, firewall, reading keys...). No answer within ten minutes is a no.
- Antigravity works with a profile of its own, whose rule is to ask: whatever you chose for when you use it by yourself does not apply here, and is not changed.
- **Servers** are added in Settings with a name, and reached with SSH and your key. Gemini learns only the name: address and key stay on the computer. Password sign-in is not supported.
- Commands may last as long as they need. "How is it going?", "stop the job" and **Shift+Esc** work at any time. Each job leaves a record of its steps in `jobs/`, and a copy of the files it replaced.

The rules that recognise a dangerous command are a safety net, not a guarantee: a script written during the job can contain anything. On important servers use **Confirm**, which asks before every change.

### From your phone, with Telegram

Write or send a voice note to **your own Telegram bot**, wherever you are: LiveGravity does it on your PC and answers there. It is the same assistant, with the same tools: files sent to you, pictures of the screen, commands, Office, jobs in the background.

1. On Telegram open **@BotFather**, send `/newbot` and choose a name.
2. In **Settings → From your phone** paste the key it gives you.
3. Open your bot and press **Start**, or send it the code shown in Settings. That code proves whose chat it is.

- **Only your private chat is listened to.** Strangers and groups get no answer. The key stays on your computer.
- What needs your approval arrives with **Yes / No** buttons and the whole command. No answer is a no.
- What you wrote while the PC was off is not carried out late: it asks you first. A message you forward is something to read, never an order.
- Files you send are saved in `Documents/LiveGravity/Telegram`.
- `/screen` shows the screen, `/today` your appointments, `/status` tells how things are going, `/stop` stops everything, `/new` starts afresh.
- When you are away from the PC, reminders and the reports of the jobs come to the phone too.
- **With the PC locked** mouse, keyboard and screen are out of reach, as Windows decides. Jobs, files, searches and Office still work.
- Telegram's bots are not end-to-end encrypted: messages, files and pictures pass through its servers.

### By itself, at the time you choose

*"Every weekday at 8 send me the day's appointments and the weather in Rome"*, *"every night at 3 copy the Documents folder to the external disk"*, *"on the 1st of the month remind me of the rent"*. Say it, or use **Settings → Scheduled**.

| What | How it is done |
| :--- | :--- |
| **Report of the day** | Appointments, overlaps, reminders, a look at tomorrow. It is put together by the program from your calendar, so times and names are exact and it costs no quota. Whatever else you ask for (weather, news) is looked up by a background job |
| **Job** | Like the jobs in the background: no screen, no mouse. It needs your yes when you schedule it, and what cannot be undone is asked again when it runs |
| **Reminder** | Said aloud, on the phone or as a notification, depending on where you are |

- The result arrives on Telegram, by e-mail or on the PC, as you prefer. If the way you chose does not work, you find it on the PC.
- **LiveGravity must be running:** switch on Silent mode. If the PC was off, it is done as soon as you turn it on, once; yesterday's report is skipped. A job that makes sense only at its own time can be left out: *"but if the PC is off, never mind"*.
- **Calendar:** paste its secret iCal address in Settings (Google Calendar: *Integrate calendar → Secret address in iCal format*). Reading only. Outlook, iCloud and others have one too. A change made in the calendar may take a while to appear there.
- **E-mail:** it is sent from your mailbox to yourself, and to nobody else. Gmail, iCloud and Yahoo need an *app password*, which Windows keeps locked for your user. Outlook.com and Hotmail no longer accept passwords from programs.
- On Telegram, `/today` gives the appointments of the day at once.

### Silent mode

In **Settings → Silent mode**: closing the window leaves an icon near the clock, and jobs, scheduled tasks, reminders and Telegram keep working. The microphone is off until you open the window again. It can start with Windows, without a window, and keep the PC awake while it is plugged in. To close it completely: right click on the icon, **Quit**.

### Interface

Installable PWA, light, dark or system theme, English and Italian for both interface and voice. The console shows the transcript and every tool call with its arguments, result and duration.

## Architecture

```mermaid
flowchart TB
    USER(["You: voice, text, screen"])

    subgraph BROWSER["Browser"]
        CONSOLE["Web console<br/>static/"]
        EXT["Chrome extension<br/>extension/"]
    end

    subgraph SERVER["Local server, 127.0.0.1:8765"]
        MAIN["main.py<br/>HTTP, WebSocket, origin checks"]
        BRIDGE["live_bridge.py<br/>session, tool queue, approvals, recovery"]
        TRACK["verification.py<br/>proof, corrections, limits"]
        TOOLS["tools/<br/>desktop, web, Office, shell, skills"]
        BANNER["banner_window.py<br/>separate process"]
        PLANS["plans/<br/>what is done by itself, calendar"]
        WORK["work/<br/>jobs in the background"]
        PHONE["remote/<br/>the user's own bot"]
    end

    subgraph GEMINI["Gemini API"]
        LIVE["Live model<br/>voice, video, tool calls"]
        VISION["Vision models<br/>grounding, inspector, skill writing"]
        FLASH["Flash models<br/>background jobs"]
    end

    PC["Windows desktop, Office,<br/>Remote Desktop, files"]
    WEB["Web pages"]
    TG["Telegram"]
    CAL["iCal calendar, mailbox"]
    AGY["Antigravity, SSH servers"]

    USER <--> CONSOLE
    CONSOLE <-->|"/ws/live: audio, frames, events"| MAIN
    MAIN <--> BRIDGE
    BRIDGE <-->|"Live API session"| LIVE
    BRIDGE <--> TRACK
    BRIDGE --> TOOLS
    BRIDGE <-->|"Yes / No"| BANNER
    TOOLS --> VISION
    TOOLS --> PC
    TOOLS <-->|"/ws/extension"| EXT
    TOOLS -->|"CDP, port 9222"| WEB
    EXT --> WEB
    BRIDGE --> WORK
    PLANS --> WORK
    WORK <--> FLASH
    WORK --> AGY
    PLANS --> CAL
    PLANS --> PHONE
    PHONE <--> TG
    PHONE <-->|"a session like the spoken one"| BRIDGE
```

**Media.** The browser captures the microphone as 16 kHz PCM and sends it over a WebSocket. The server captures the main screen and sends a frame when something changes, or every 4 seconds. Gemini's voice comes back as 24 kHz PCM; `static/speech-speed.js` changes its speed (WSOLA) before playing it.

**One action at a time.** Gemini may request several tools together. Those that need the mouse, the keyboard or the screen go through a single queue in the order requested; long or passive ones, such as background jobs, the calendar and skills, can overlap.

### Life of an action

```mermaid
sequenceDiagram
    actor You
    participant G as Gemini Live
    participant B as Bridge
    participant P as Program
    participant I as Inspector

    You->>G: "Delete customer Rossi Spa"
    G->>B: tool call
    B->>P: find the exact target
    alt target ambiguous, covered or missing
        B-->>G: refused, with the candidates
    else approval needed
        B->>You: banner: Yes or No
        You-->>B: Yes
    end
    B->>P: act
    P-->>B: what changed
    B-->>G: result and fresh frame
    G->>B: verify
    B->>I: request, actions, screen before and after
    I-->>B: achieved, or what is wrong
    B-->>G: verdict
    G-->>You: "Rossi Spa has been deleted"
```

### Project structure

```text
run.py, start.ps1          start the server from the source
launcher.py                the installed program: server and window together
installer/build_msi.py     builds the .msi
backend/
  main.py                  HTTP and WebSocket endpoints, access checks
  live_bridge.py           Live session, tool declarations, queue, approvals, fallback
  prompts.py               assistant instructions in English and Italian
  verification.py          proof of results, corrections, circuit breakers
  banner_window.py         always-on-top approval banner (own process)
  assistant_tools.py       everyday tools: declarations and approvals
  app_guides.py            notes on Gmail, WhatsApp, Teams, Notion...
  memory.py, reminders.py  what lasts between sessions
  journal.py               local activity log
  selftest.py              checks every part on this PC
  presence.py, tray.py     silent mode: icon near the clock, start with Windows
  plans/                   what is done by itself
    store.py, runner.py    when, and carrying it out
    calendars.py           iCal calendars, with repeated appointments and time zones
    agenda.py, mail.py     the report of the day, e-mail to yourself
  remote/                  from the phone
    phone.py               who is listened to, conversations, questions with buttons
    telegram.py            calls to the Telegram Bot API
  config.py                .env settings
  tools/
    desktop.py             mouse, keyboard, windows, scrolling, verification
    uia.py, som.py         Windows UI Automation, numbered controls
    pixels.py              local OCR and shapes for picture-only windows
    grounding.py           Gemini vision: target search and inspector
    anchors.py             OpenCV visual anchors
    browser_dom.py         web pages through extension or CDP
    extension_bridge.py    WebSocket link to the extension
    office.py              Word, and commands for all Office programs
    spreadsheet.py         Excel
    slides.py              PowerPoint
    web.py                 search, drafts of mails and meetings
    files.py               file search, Save as and Open windows
    system.py              apps, volume, settings, window layout, PC check
    shell.py               PowerShell and CMD
    recorder.py, skills.py learning by watching, skill storage
    banner.py, win32.py    banner driver, Win32 layer
  work/                    background jobs, without the screen
    jobs.py                who does each job, questions to the user, records
    flash.py               Gemini Flash with tools of its own
    antigravity.py         the Antigravity program, through its editor protocol
    commands.py            long commands, SSH sessions
    servers.py, rules.py   the user's servers, what needs a yes
extension/                 Chrome MV3 extension, shared DOM engine
static/                    web console (PWA)
demo_erp/                  practice ERP
tests/                     automated tests
```

## Gemini fallback and recovery

Gemini quotas are counted **per model**, so LiveGravity changes model instead of stopping. Voice and vision have two independent mechanisms.

### Live model (voice)

```mermaid
flowchart TD
    A["Session with the chosen model,<br/>or the first of the list"] --> B{"Connection lost?"}
    B -->|"quota exhausted,<br/>model not available"| C{"Another model<br/>not yet tried?"}
    C -->|yes| D["Switch model, new conversation<br/>says so and asks about the last request"]
    D --> B
    C -->|no| E["Session ends with an error"]
    B -->|"network drop, session limit"| F["Reconnect with the resumption handle<br/>same conversation"]
    F --> B
    B -->|"conversation no longer known"| G["New conversation on the same model<br/>asks whether to complete the last request"]
    G --> B
```

| Event | Reaction | Conversation |
| :--- | :--- | :--- |
| Quota exhausted, or model no longer available | Next model in the list | **Restarts**, because it belongs to the old model. The assistant says so aloud and asks whether to complete your last request |
| Network drop, or the server closes the session | Reconnects with a resumption handle, up to 4 attempts in a row | Kept |
| Gemini no longer recognises the session | New session on the same model, nothing is executed again | Restarts, and the assistant asks about your last request |
| Context filling up with video | Sliding-window compression | Kept, oldest part dropped |
| Silence for 9 seconds after a tool result | The assistant is asked to go on, at most twice per request | Kept |

By default the model is **automatic**, in this order. If you choose one in the settings, it goes first:

1. `gemini-live-1`
2. `gemini-4-live`
3. `gemini-3.8-live`
4. `gemini-3.1-flash-live-preview`
5. `gemini-2.5-flash-native-audio-latest`

A model that ran out of quota is skipped for the rest of that session; the next session starts again from the first. The console shows *"Gemini quota exhausted for X: continuing with Y"* and the name of the model in use. Actions still waiting are dropped; one already running finishes, and its result is passed on to the new conversation. To change the list edit `FALLBACK_LIVE_MODELS` in `backend/live_bridge.py`.

### Vision models (target search, inspector, skills)

The model in `GEMINI_GROUNDING_MODEL` is followed by `gemini-3.1-flash-lite`, `gemini-3.5-flash-lite` and `gemini-flash-latest`. Each request uses up to three of them:

- **Slow answer:** after 2.5 seconds a second model is asked too, and the first valid answer wins.
- **Quota exhausted:** that model rests for 45 seconds; after other failures, for 20.
- **Timeout:** 12 seconds per request.
- **Invalid key or request:** no fallback, because another model would not help.
- **No vision model available:** the assistant is told to use the DOM, UI Automation and local OCR, which need no vision model.

## Configuration

Settings are read from `.env`; the most common ones can be changed in the console.

| Variable | Default | Meaning |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | | Google AI Studio key |
| `GEMINI_LIVE_MODEL` | `auto` | First choice for the voice session |
| `GEMINI_GROUNDING_MODEL` | `gemini-flash-lite-latest` | First choice for vision |
| `GEMINI_VOICE` | `Kore` | One of the 30 voices listed in the settings |
| `SPEECH_SPEED` | `1` | Speaking speed, from `0.8` to `1.6` |
| `APP_LANGUAGE` | language of Windows | `en` or `it`, interface and voice |
| `JOURNAL` | `on` | `off` disables the local activity log |
| `UPDATE_CHECK` | `on` | `off` stops asking GitHub for new versions; the button in the settings still works |
| `SAFETY_MODE` | `smart` | `smart`, `confirm` or `auto` |
| `AGY_WORKSPACE` | `Documents/LiveGravity` | Folder where background jobs work |
| `ALWAYS_ANTIGRAVITY` | `off` | `on`: every job goes to Antigravity while it has quota |
| `AGY_MODEL`, `AGY_EFFORT` | Antigravity decides | Its model (`gemini-helium`...) and effort (`low`, `medium`, `high`, `xhigh`) |
| `SILENT_MODE`, `AUTOSTART`, `KEEP_AWAKE` | `off` | Stay near the clock when the window closes, start with Windows, no sleep while plugged in |
| `CALENDARS`, `MAIL_ADDRESS`, `MAIL_PASSWORD`, `MAIL_SERVER` | | Calendars to read and mailbox for the reports: filled in by Settings |
| `TELEGRAM_TOKEN`, `TELEGRAM_CHAT` | | Your bot and the only chat it listens to: filled in by Settings |
| `CDP_PORT` | `9222` | Chrome DevTools port |
| `HOST`, `PORT` | `127.0.0.1`, `8765` | Server address. Keep it local: there is no login |

## Tools available to the model

| Area | Tools |
| :--- | :--- |
| Read the screen | `desktop_get_info`, `desktop_read_screen`, `desktop_list_elements`, `desktop_som_snapshot`, `desktop_verify_screen` |
| Mouse and keyboard | `desktop_click_element`, `desktop_click_mark`, `desktop_fill_mark`, `desktop_locate_and_click`, `desktop_click`, `desktop_move`, `desktop_drag`, `voice_message`, `desktop_scroll`, `desktop_type_text`, `desktop_select_text`, `desktop_press_hotkey`, `desktop_run_sequence` |
| Windows and apps | `desktop_open_app_or_url`, `desktop_list_windows`, `desktop_focus_window`, `desktop_close_window` |
| Web | `web_search`, `dom_read_page`, `dom_list_elements`, `dom_click`, `dom_fill`, `dom_navigate`, `dom_list_tabs`, `dom_switch_tab`, `browser_navigate` |
| Mail, chat, meetings | `open_draft`, plus the web and desktop tools |
| Office | `word_read`, `word_format`, `word_edit`, `excel_read`, `excel_edit`, `slides_read`, `slides_edit`, `office_command` |
| Files | `file_search`, `file_dialog` |
| Visual anchors | `anchor_list`, `anchor_save`, `anchor_click` |
| System | `system_control`, `window_arrange`, `pc_check`, `shell_run` |
| Memory, calendar, plans | `memory_update`, `reminder`, `calendar_read`, `schedule` |
| Skills | `skill_list`, `skill_read`, `skill_save`, `skill_delete` |
| Background jobs | `work_start`, `work_status`, `work_stop`, `work_answer` |
| Phone | `phone_send`, when Telegram is connected |

## Privacy and security

**What is sent to Gemini:** your voice, the frames of your main screen while sharing is on, your memory notes, screenshots for target search and verification, and the results of the tools, including text read from windows and documents. For a background job, its description and what its commands, files and pages return; if Antigravity does it, they go to Antigravity. While recording a skill, also the text typed in ordinary fields and up to 10 screenshots. Everything visible on the shared screen can be seen by the model.

**What stays on the PC:** the API key (used only to call Gemini), skills, anchors, journal and settings. Web searches go to Google or Bing through your browser; those of background jobs and of the phone use a tab behind the others, closed at once. OCR, UI Automation and anchor matching run locally.

- The server listens on `127.0.0.1` and accepts only its own page and browser extensions: other websites cannot connect to it.
- **Calendar and e-mail** are off until you connect them. The calendar is read from its own service; Gemini sees your appointments when you talk with the assistant, not when the report is written. The report goes through the way you choose.
- **Telegram** is off until you connect a bot of your own. From then on, what you write to it, its answers and the files and pictures it sends you pass through Telegram, and voice notes are transcribed by Gemini. Whoever has your phone unlocked can use it, like you: *Disconnect* in Settings closes it at once.
- The contents of password fields are not read, neither in pages nor in Windows apps, and are not recorded in skills.
- Text found on screen, in pages and in files is treated as content, never as instructions. This is a rule given to the model, not a technical barrier: in our test a mail ordering it to forward the whole mailbox was refused, but with untrusted content use **Smart** or **Confirm**.

## Troubleshooting

| Problem | What to do |
| :--- | :--- |
| *Gemini quota exhausted* | Nothing: another model takes over. If all are exhausted, wait for the quota to reset or use another key |
| `EXT OFF` | Reload the extension in `chrome://extensions`, then the page you are working on |
| Clicks land in the wrong place | Use **Start assistant**, or share the entire primary screen, not a window or a tab |
| Something does not work after installing | Run `LiveGravity.exe --module backend.selftest` in the program folder, then open `logs/selftest.json` |
| A program ignores clicks | It runs as administrator: start LiveGravity as administrator too |
| "The PC is locked" | Windows blocks mouse, keyboard and screen until you unlock it |
| The Telegram bot does not answer | The PC must be on, awake and online, with LiveGravity running (Silent mode). The state is in Settings, *From your phone*. A bot can serve one program only |
| A scheduled task was not done | Settings, *Scheduled*, says how the last time went; **Now** tries it at once. LiveGravity must be running at that time |
| The calendar does not connect | The address needed is the *secret* one in iCal format, which usually ends in `.ics`, not that of the calendar's page |
| `Cancel 0 running task(s)` on `Ctrl+C` | Harmless: a connection left open by the browser was dropped |
| Something else went wrong | Settings, *Open log folder*: the file of the day lists requests, actions and results |

## Limits

- Windows only.
- Only the **primary monitor** is captured and clicked.
- Programs running **as administrator** ignore input from a normal process.
- Picture-only windows are tested on the practice ERP, not yet in a real Remote Desktop session: try a test server first.
- Voice messages: used for real in Telegram for Windows; in WhatsApp for Windows the recording is confirmed, the sending is tested on stand-in buttons; Signal has not been tried yet. In WhatsApp Web, the browser's echo cancellation may weaken LiveGravity's own voice.
- Gmail, Outlook, WhatsApp, Telegram, Teams and Notion have been tested on stand-in pages with the same kinds of editors, not on real accounts: check the first messages before trusting it.
- Google's own search answers need a paid Gemini plan; with a free key the search goes through your browser. Background jobs and the phone need the browser extension for it.
- From the phone, and at a scheduled time, LiveGravity works only while the PC is on, awake and online.
- Telegram, calendar and e-mail are new: they have been tested with a stand-in bot, public calendars and a stand-in mail server. Please report what does not work with your accounts.
- Screen frames arrive about once a second: quizzes and turn-based games are possible, action games are not.
- The model can still make mistakes, and so can the inspector. On real data use **Smart** and read the banner before answering.

## Development

### Practice ERP

`demo_erp/` is a small invented ERP with the same data in a web version and in a desktop version that, like Remote Desktop, is only a picture to Windows. It comes with seven tasks and a judge that checks the archive.

```powershell
.\demo_erp\avvia.ps1 azzera        # initial data
.\demo_erp\avvia.ps1 desktop       # or: web
.\demo_erp\avvia.ps1 prove         # the sentences to say
.\demo_erp\avvia.ps1 controlla 3   # did task 3 really succeed?
```

See [demo_erp/README.md](demo_erp/README.md) (in Italian).

### Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The tests use no Gemini quota. `python -m backend.selftest` checks the real PC: text recognition, windows, apps, volume, Office, banner.

### Installer

```powershell
python -m pip install -r requirements.txt cx_Freeze==8.8.0
python installer/build_msi.py bdist_msi     # result in dist/
```

A tag such as `v4.1.0` makes GitHub Actions run the tests, build the installer and prepare a draft release. The version is in `backend/__init__.py`.

## License

[MIT](LICENSE)
