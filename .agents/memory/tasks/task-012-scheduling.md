# Task T-12: v4.4 — Pianificazioni, calendario, resoconto del mattino
Status: pubblicata 4.4.0, non ancora provata dall'utente con account veri | Updated: 2026-12-26

## Decisioni (ADR)
1. **Il resoconto lo compone il programma** (`plans/agenda.py`), non un modello: orari esatti, nessuna quota, funziona anche senza Gemini. Solo le richieste in più (meteo, notizie) sono un lavoro Flash, che non riceve gli impegni.
2. **Calendario = indirizzo iCal segreto**, sola lettura, senza accesso OAuth né progetto Google. Lettore proprio + `python-dateutil` (le librerie complete sono LGPL). Confrontato con `recurring-ical-events`: 400 serie casuali e 2 calendari pubblici, nessuna differenza.
3. **I fusi si leggono dal calendario stesso** (`VTIMEZONE`), così valgono anche i nomi di Outlook.
4. **E-mail solo a se stessi** via SMTP con password per le app, chiusa con DPAPI (`win:`). Si salva solo se la prova parte. Outlook.com/Hotmail: Microsoft non accetta più password.
5. **Segnato prima, eseguito dopo**: `store.due()` scrive `last` prima di cominciare, quindi niente parte due volte. Mancati: una sola volta, il più recente; resoconti di ieri saltati; `only_on_time` per ciò che vale solo in orario.
6. **Chiuso a metà**: un lavoro non riparte da solo (può essere fatto in parte), un resoconto sì.
7. **I lavori pianificati hanno `origin="plan:..."`**: il loro esito lo consegna `runner`, non telefono e voce come per gli altri.
8. Un lavoro pianificato chiede il sì **quando viene pianificato**; ciò che non si annulla viene chiesto di nuovo quando viene eseguito.

## Gotchas
- `tz.tzical` rifiuta le proprietà `X-...` dentro `VTIMEZONE`: si passano solo quelle note.
- `UNTIL` è spesso in UTC mentre le ripetizioni si contano sull'ora locale: va convertito.
- L'indirizzo segreto non deve comparire negli errori (`from None`) né nel diario (`private-...`).
- Il modello a volte chiede due volte la stessa pianificazione: `store.already` evita la seconda domanda.
- `phone.tell` restituisce se il messaggio è arrivato: appena acceso il PC la rete può mancare.
- `calendar_read` e `schedule` usano le impostazioni di adesso (`Jobs.settings()`), non quelle di inizio conversazione.
