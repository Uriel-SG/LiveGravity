# Task T-07: v4 Review — precisione, velocità, apprendimento, stile di risposta
Status: DONE su Windows, da validare dall'utente | Updated: 2026-12-23

## Obiettivo & Decisioni (ADR)
1. **UIA con query unica in cache (`backend/tools/uia.py`)**: `FindAllBuildCache` al posto della visita nodo per nodo — *Motivazione*: più veloce e senza limite di profondità 7.
2. **Livello Win32 separato (`backend/tools/win32.py`)**: finestre, focus, occlusione, hotkey globale — *Motivazione*: i futuri port Mac/Android sostituiscono `win32.py` + `uia.py`, non il resto.
3. **Mai indovinare**: gemelli -> `ambiguous`, bersaglio coperto -> `occluded`/`covered`, marca superata -> `stale`.
4. **Motore DOM unico (`extension/page_agent.js`)** condiviso da estensione e CDP — *Motivazione*: erano due copie con gli stessi bug.
5. **Grounding**: riga di tabella = testo e icona affiancati nello stesso ritaglio (`_RowLook`); failover e richiesta doppia dopo 2,5 s — *Motivazione*: la stessa chiamata Gemini varia da 1 a 11 s; quota gratuita per minuto.
6. **Registratore (`backend/tools/recorder.py`)**: hook low-level invece del polling; testo appreso dal valore finale del campo, mai i tasti; password escluse.
7. **Prompt (`backend/prompts.py`)**: esempi positivi invece dell'elenco di parole vietate.
8. **Sicurezza**: controllo `Origin`/`Host` su HTTP e WebSocket (prima qualunque sito poteva aprire `/ws/live`).

9. **Verifica imposta dal bridge (`backend/verification.py`)**: azione senza prova -> il risultato dice "non verificato"; a fine turno controllo automatico con richiesta utente + prima/dopo; se sbagliato il modello viene rimandato a correggere (max 2 volte) — *Motivazione*: il modello diceva "fatto" senza guardare.
10. **Office (`backend/tools/office.py`)**: Word via COM, comandi `idMso` per Word/Excel/PowerPoint, scorciatoie controllate con `FindKey` / lingua dell'interfaccia — *Motivazione*: nel Word italiano Ctrl+B salva, Ctrl+S sottolinea.
11. **Barra superiore**: modalità e tema a tendina, impostazioni con ingranaggio; Stop Emergenza sempre visibile.
12. **RDP / finestre opache (`backend/tools/pixels.py`)**: OCR locale di Windows (winrt) + riconoscimento forme, stesso formato di `uia.collect_window`, quindi tutti gli strumenti funzionano uguali — *Motivazione*: i gestionali desktop si usano spesso in RDP; il grounding Gemini costava 4-6 s a clic.
13. **Freni (`TaskTracker`)**: dopo un controllo fallito nessuna eliminazione senza conferma (anche in Auto), stop dopo 45 azioni, spunte mai invertite due volte — *Motivazione*: un falso allarme dell'ispettore ha portato il modello a tentare di eliminare il cliente sbagliato.
14. **`demo_erp/`**: gestionale di prova web + Tk opaco, 7 prove con giudice sull'archivio.
15. **Banner conferme (`backend/banner_window.py` + `backend/tools/banner.py`)**: processo Tk separato, JSON su stdin/stdout, WS_EX_NOACTIVATE, escluso dalle catture. `describe()` traduce l'azione in parole. Durante la richiesta il `_ui_lock` è sempre preso — *Motivazione*: un clic automatico non deve mai cadere sul "Sì".
16. **Il No è definitivo (`TaskTracker.declined`)** fino al turno successivo dell'utente; nessun controllo automatico dopo un No — *Motivazione*: il modello richiedeva fino a 5 volte.
17. **Chiamate doppie (`_note_echo`)**: il modello Live a volte invia due volte lo stesso blocco prima di vedere i risultati; il clic finale della copia non viene eseguito (`not_repeated`) — *Motivazione*: righe d'ordine doppie e 3-4 richieste di conferma uguali.

## Gotchas
- Tk attiva la prima finestra del processo anche con WS_EX_NOACTIVATE: leggere la finestra in primo piano PRIMA di `tk.Tk()` e restituirle il fuoco; poi mostrare/nascondere solo con SetWindowPos.
- Chrome congela le pagine coperte (`visibilityState == hidden`): i clic CDP arrivano dopo ~6 s o si perdono. `_show_page` porta davanti la finestra, altrimenti clic via script.
- `pyautogui` invia i tasti di navigazione senza flag "extended": con BlocNum Maiusc+Fine non seleziona. Usare `win32.press_navigation`.
- Quota giornaliera per modello Live: i test con il modello reale la consumano.
- L'estensione va ricaricata da `chrome://extensions` dopo ogni modifica.
- `httpx.AsyncClient` senza `verify=False` costa ~240 ms a creazione (contesto SSL).
- Con PC bloccato (`lockapp.exe`) input e focus non funzionano: `win32.is_session_locked`.
- Il titolo `LiveGravity Console` identifica la nostra finestra: non cambiarlo senza aggiornare `win32.CONSOLE_TITLE`.

## Aperti
- Solo monitor primario.
- RDP vero mai provato: ritardo appunti, compressione, layout tastiera remoto.
- Port Mac e Android: da iniziare dopo la validazione Windows.
- Un rifiuto del programma è il risultato: prima di scriverlo in prompt e `correction_message`, con giacenza insufficiente il modello inventava un carico da 5000 pezzi (2 volte su 8; dopo 0 su 12).
- Ogni risposta "non eseguito" va contata in `TaskTracker.refused`: oltre `MAX_REFUSED` non si risponde più e si apre un nuovo turno (`halt_message`), altrimenti il modello può ripetere la stessa chiamata centinaia di volte.
- `shell_run` non deve usare pipe: un programma figlio (popup, server) le eredita e l'attesa non finisce mai, nemmeno dopo il timeout; con `_ui_lock` preso si bloccava tutto. Ora: output su file, ritorno immediato con `running` se si apre una finestra, lock rilasciato dopo `SHELL_QUEUE_SECONDS`, `MAX_TOOL_SECONDS` per tutti gli altri strumenti.
- Mai affidare un verso a un segno: con `desktop_scroll(clicks=±n)` il modello sbagliava 9 volte su 12 (LinkedIn "tornava su"). Ora `direction` + `amount`, `moved`, nota sul bordo raggiunto e `now_visible` (OCR) per sapere quando fermarsi.
- Una correzione non rilancia mai un comando già eseguito; l'ispettore giudica solo l'ultima richiesta (`request_to_judge`).
- "Scorri fino a…": `until_text` fa il ciclo nel codice (`_scroll_until`), perché il modello a volte si ferma a metà. "Scorro…" senza alcuno strumento nel turno: `_turn_finished` → `promise_message` dopo 2,5 s.
- Handle di ripresa scaduto ("session not found"): si riparte con una sessione nuova (`restart_message`), senza rieseguire nulla. Coperto solo dal codice, mai visto dal vivo dopo la modifica.
- Ctrl+C bloccato su "Shutting down": una connessione resettata da Chrome (`ConnectionResetError` in `_call_connection_lost`) resta contata da asyncio (Python 3.12+ su Windows) e `wait_closed()` non finisce mai. `run.py` usa `timeout_graceful_shutdown`.
- Win+L simulato è ignorato da Windows: `desktop_press_hotkey` lo traduce in `LockWorkStation`.
- Cambio di modello per quota o conversazione persa: `_forget_conversation` annulla ciò che è in coda, lascia finire ciò che è in esecuzione (risultato passato con `add_context`), `restart_message` lo dice a voce e chiede se completare l'ultima richiesta.
