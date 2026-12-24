# Task T-09: LiveGravity per macOS
Status: IN CORSO, ramo `macos` | Updated: 2026-12-24

## Decisioni (ADR)
1. **Stesso repository, ramo `macos`, cartella a sé** (`LiveGravity-Mac`): le correzioni passano da una versione all'altra con un merge. `main` e la release Windows non cambiano.
2. **Strato Mac in `backend/tools/mac/`**, con gli stessi nomi di `win32`, `uia`, `system`, `files`, `pixels`, `recorder`. Ogni modulo condiviso, in fondo, prende da lì le sue funzioni se è su un Mac. Il resto del programma non sa dove gira.
3. **Punti e non pixel**: Accessibilità e mouse ragionano in punti; le schermate Retina vengono ridotte alla stessa misura, così un'unica coordinata vale ovunque.
4. **Niente PyAutoGUI sul Mac**: `pointer.py` offre le stesse poche funzioni con eventi Quartz (tastiera reale dell'utente, accenti, emoji, angolo di sicurezza).
5. **`app_menu`** al posto degli strumenti Office: preme i comandi della barra dei menu per nome, in ogni lingua. Word, Excel e PowerPoint su Mac non hanno COM.
6. **Istruzioni al modello**: restano quelle di Windows, `wording.py` contiene solo le differenze. `tests/test_mac.py` fallisce se una frase originale cambia e non viene più trovata.

## Gotchas
- Permessi: Accessibilità (mouse, tastiera, lettura dei controlli) e Registrazione schermo. Il secondo vale solo dopo aver riaperto il programma. La pagina avvisa finché mancano (`/api/permissions`).
- App firmata senza certificato Apple: al primo avvio l'utente deve autorizzarla, e **ogni nuova versione può perdere i permessi** perché macOS la considera un altro programma. Rimedio vero: certificato Apple Developer (99 dollari l'anno).
- I callback di PyObjC senza valore di ritorno devono restituire `None`, altrimenti il processo termina.
- Le funzioni della tastiera (`TIS*`) rispondono solo nel thread principale: si leggono una volta all'importazione.
- Chrome su Mac non si chiude con l'ultima finestra: `launcher._is_open` guarda la finestra, non il processo.
- I menu aperti non compaiono tra le finestre del programma: `controls._open_menu` li trova da un punto al loro interno.

- Chrome risponde con un errore (-25208) a `AXEnhancedUserInterface`, ma dopo circa 2,6 s descrive le pagine. `windows.prepare` glielo chiede all'inizio della conversazione, così non si aspetta.
- `NSPanel.setFloatingPanel_` abbassa il livello della finestra: `setLevel_` va dopo.
- `CGWindowListOptionIncludingWindow` non trova le finestre nel Dock, e una finestra chiusa può restare nell'elenco completo: per sapere se è aperta si guarda `AXWindows`.
- Finestre di salvataggio: la risposta di `AXPress` sul pulsante non dice nulla (con la domanda «Sostituire?» è un errore anche se è stato premuto).

## Prove
- `tests/mac_live.py` usa programmi veri sui Mac di GitHub Actions (`.github/workflows/mac.yml`), dove i permessi sono già concessi. Le schermate sono negli artefatti.
- `[only web page, banner]` nel messaggio di un commit esegue solo quei passi e non costruisce l'app.
