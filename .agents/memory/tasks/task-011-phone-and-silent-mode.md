# Task T-11: v4.3 — Telegram e modalità silenziosa
Status: pubblicata 4.3.0, non ancora provata dall'utente con un bot vero | Updated: 2026-12-26

## Decisioni (ADR)
1. **Un messaggio dal telefono è una conversazione Live come le altre** (`LiveBridgeSession` con `remote=True`): `Line` prende il posto della pagina e trasforma la trascrizione in messaggi. Stessi strumenti, stesse regole, stesse conferme: niente motore parallelo da tenere allineato.
2. **Abbinamento con un codice** a 6 cifre mostrato nelle Impostazioni (15 minuti, 5 errori e cambia). Si ascolta una sola chat privata, controllando sia `chat.id` sia `from.id`. Gli estranei non ricevono risposta.
3. **Ordini vecchi di oltre 5 minuti**: si chiede prima di eseguirli. **Messaggi inoltrati**: contenuto, non ordini.
4. **`takes_over()`**: promemoria e resoconti vanno al telefono se non c'è una pagina aperta, oppure se da 5 minuti non ci sono mouse, tastiera o voce. I lavori chiesti dal telefono rispondono sempre lì.
5. **`ui_lock` condiviso** tra pagina e telefono: il mouse è uno. Se l'utente torna al PC, le domande in attesa sul telefono decadono (`give_way`), altrimenti terrebbero bloccato il mouse.
6. **Il launcher possiede finestra e icona**; pagina e telefono lasciano richieste in `presence.py`. La seconda partenza chiede alla prima di aprire la finestra.
7. **Avvio con Windows = collegamento nella cartella Esecuzione automatica**, non chiave `Run`: l'utente lo vede e l'installatore lo toglie (tabella `RemoveFile`). A ogni avvio viene rimesso se l'impostazione è attiva, perché un aggiornamento lo cancella.
8. **Ricerca web «dietro le quinte»** per lavori e telefono (`web_search(quiet=True)`): prima Gemini, poi una scheda in secondo piano aperta e richiusa dall'estensione. Mai la scheda o la finestra in uso.

## Gotchas
- Le chiavi gratuite non hanno quota per la ricerca di Gemini (429 su tutti i modelli): senza estensione la ricerca silenziosa non è possibile. Bing via RSS dà risultati scadenti; DuckDuckGo, Brave e Mojeek rifiutano le richieste automatiche.
- `extension_bridge.call` da un altro thread (i lavori) deve passare dal ciclo della connessione: la risposta altrimenti non arriva mai.
- `turn_complete` aspetta la durata della voce: per i messaggi si usa `generation_complete`.
- Gli eventi arrivano a `Line.send_text` tenendo il lucchetto dell'invio: ciò che aspetta altre parole va fatto in un compito a parte.
- La chiave del bot fa parte dell'indirizzo: gli errori di `httpx` non vengono mai mostrati (`from None`).
- `SetThreadExecutionState` vale per il thread che lo chiama: ne serve uno che resti vivo.
- Con il PC bloccato restano `work_start`, `shell_run`, file, ricerca, Excel e PowerPoint.
