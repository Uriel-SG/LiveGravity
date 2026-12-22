<p align="center">
  <img src="assets/livegravity.png" alt="LiveGravity" width="96" />
</p>

# LiveGravity

Ponte locale tra **Gemini Live API** (voce bidirezionale + condivisione schermo da browser) e l'esecuzione su Windows tramite **Windows UI Automation**, **Vision Grounding (`box_2d`)**, **PyAutoGUI** e **Antigravity CLI (`agy`)**.

> Nota: l'app consumer di Gemini non espone API esterne per lo screen sharing; la console web locale replica quel flusso tramite `getDisplayMedia` + `AudioWorklet` (con cancellazione dell'eco nativa del browser) collegato alle Gemini Live API (`google-genai`).

## Installazione

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Inserisci la tua `GEMINI_API_KEY` (da Google AI Studio) in `.env` oppure direttamente nel modale **Impostazioni** della console web (`.env` è escluso da git).

## Avvio Rapido

```powershell
.\start.ps1
```

Apri `http://127.0.0.1:8765`.

Per creare un collegamento Windows con l'icona di **LiveGravity** (nella cartella progetto e sul Desktop):

```powershell
.\create_shortcut.ps1
```

## Funzionalità Chiave

- **Precisione clic a 3 livelli**:
  1. Apertura diretta di app, URL e icone Desktop (`desktop_open_app_or_url`).
  2. **Windows UI Automation** (`desktop_list_elements` / `desktop_click_element`) per finestra attiva, icone Desktop e barra applicazioni.
  3. **High-Res Vision Grounding** (`desktop_locate_and_click` con `gemini-flash-lite-latest` e `box_2d`) + griglia `0..1000` opzionale sui frame live.
- **Sicurezza**:
  - **Modalità Conferma (default)** con anteprima ritagliata e mirino rosso sul punto esatto del clic (`Enter` approva, `Esc` rifiuta).
  - **Termina Sessione** in topbar per chiudere in un clic connessione, schermo e microfono.
  - **Stop Emergenza** (`Shift+Esc`) + PyAutoGUI failsafe (mouse nell'angolo dello schermo).
- **Interfaccia Gemini Light / Dark**: default **Sistema** (`prefers-color-scheme`) con switch manuale.
