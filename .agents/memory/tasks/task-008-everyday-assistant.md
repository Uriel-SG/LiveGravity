# Task T-08: v4.1 — assistente per il lavoro di tutti i giorni, installatore
Status: DONE, da validare dall'utente su account veri | Updated: 2026-12-24

## Decisioni (ADR)
1. **Strumenti nuovi in `backend/assistant_tools.py`** (dichiarazioni + esecuzione) — *Motivazione*: `live_bridge.py` era già di 1800 righe.
2. **Bozze tramite indirizzi pubblici dei servizi (`open_draft`)** invece di compilare i moduli: destinatario, data e testo arrivano esatti. Non invia mai: il risultato non è "provato", quindi a fine turno il controllo automatico pretende il completamento se l'utente aveva chiesto di inviare.
3. **Guide per programma (`app_guides.py`)** consegnate dentro il primo risultato utile, una volta per conversazione — *Motivazione*: nel prompt costerebbero sempre.
4. **Destinatario dubbio bloccato nel codice** (`TaskTracker.doubtful_recipient`): con «scrivi a Mario» il modello sceglieva Mario Rossi pur essendoci Mario Rossini. Vale in ogni modalità, una sola domanda per contatto. Escluso nella posta: lì si risponde a chi ha scritto.
5. **Editor ricchi (Lexical, ProseMirror)**: testo su più righe tramite evento `paste` (Invio spedirebbe il messaggio); firma e testo citato conservati (`hasMailTail`); `append` per gli appunti.
6. **Excel ha un annulla proprio**: ogni modifica via COM cancella la cronologia di Excel. Il ripristino scrive un ndarray 2D e poi confronta (una tupla di tuple svuotava le celle).
7. **Schermo catturato dal server** (`stream_screen`): niente finestra di scelta, coordinate sempre giuste. La condivisione dal browser resta come alternativa.
8. **Velocità di parlata nel browser (WSOLA, `static/speech-speed.js`)**: Gemini Live non ha un parametro di velocità.
9. **Installatore `.msi` per utente** (cx_Freeze), dati in `%LOCALAPPDATA%\LiveGravity`. La chiave si chiede al primo avvio e non nell'installatore: lì si può verificare, e non finisce nei registri di Windows Installer.

## Gotchas
- `tkinter`/`winrt` nel pacchetto: i sotto-moduli di `winrt` vanno elencati a mano in `installer/build_msi.py`, altrimenti l'OCR manca senza errori. `backend.selftest` lo controlla.
- L'indice di Windows restituisce percorsi tradotti (`C:\Utenti`): usare `System.ItemUrl`.
- `NumberFormat` di Excel usa separatori e lettere della lingua di sistema (`_local_format`).
- Le app dello Store (WhatsApp, Teams, Outlook nuovo) non hanno collegamenti `.lnk`: si trovano in `shell:AppsFolder`.
- Blocco schermo: `GetForegroundWindow` non basta; usare `WTSSessionInfoEx` (0 = bloccato).
- Nelle pagine coperte Chrome rallenta i timer a 1 al secondo: `sleep` di `page_agent.js` usa `MessageChannel`.
- Ricerca Google via API (`google_search`): non inclusa nel piano gratuito (429). Si passa dal browser.
- Quote gratuite di Gemini: si azzerano a mezzanotte del Pacifico, le 9:00 in Italia.
- **Prove**: mai la porta 8765 e mai `webbrowser.open`: il Chrome dell'utente si collega con la sua estensione e riceve i comandi della prova.

- **Vocali (`voice_message`)**: Telegram Desktop vuole il pulsante premuto (rilasciare invia, rilasciare altrove annulla), WhatsApp e le chat web un clic e poi Invia. `tools/recording.py` lo capisce confrontando la barra prima e dopo. Durante la registrazione il microfono non arriva a Gemini; la pagina cede il microfono (`microphone` / `microphone_free`), altrimenti Windows dà a Telegram un audio quasi muto (visto sul PC dell'utente il 24/12), e lo riaccende solo se era acceso; la fine del parlato si misura con `IAudioMeterInformation`; la trascrizione viene confrontata con `text` e una registrazione con parole diverse si butta. WhatsApp: il microfono avvia, «Invia» compare al suo posto o accanto (`recording.end` prova posto, nome, vista, stesso punto, e si ferma se il microfono è tornato). La prima volta chiede il permesso: `permission_needed`. La pagina manda `speaking` perché l'audio arriva prima di essere riprodotto.

## Aperti
- Account veri: Gmail, Outlook, WhatsApp, Telegram, Teams, Notion mai provati, solo pagine finte con gli stessi editor.
- App installate di WhatsApp, Telegram e Teams: solo l'apertura per nome è verificata (trovate, non aperte).
- `.msi` non firmato: avviso di SmartScreen.
- Solo monitor primario; Mac e Android dopo la validazione.

## App WinUI con pagina web (WhatsApp, Teams, nuovo Outlook)
- L'albero UIA contiene se stesso: dall'alto 5.323 controlli invece di 68, in 11 s. `uia._web_parts` legge dalle finestre figlie `Chrome_WidgetWin_*`: 0,15 s.

## Aggiornamenti (4.1.2)
- `backend/updates.py`: chiede a GitHub l'ultima release (le bozze non compaiono), scarica solo su richiesta, confronta lo SHA-256 dichiarato da GitHub, chiude il programma e lascia a un processo PowerShell esterno l'installazione e la riapertura (un programma non può sostituire i propri file).
- `installer/test_update.py`: aggiornamento reale da un `.msi` al successivo, solo su GitHub Actions, prima di ogni bozza. `LIVEGRAVITY_TEST_FEED` vale solo per 127.0.0.1.
