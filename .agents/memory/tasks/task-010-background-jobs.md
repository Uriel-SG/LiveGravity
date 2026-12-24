# Task T-10: v4.2 — lavori in background (motore senza schermo)
Status: DONE in 4.2.0, da validare dall'utente | Updated: 2026-12-24

## Decisioni (ADR)
1. **Un solo gestore (`backend/work/jobs.py`) che appartiene al programma e non alla conversazione**: servirà a Telegram (4.3) e alle pianificazioni (4.4).
2. **Chi lavora**: semplice → Flash Lite, complesso → Flash, molto complesso → Antigravity. Switch `ALWAYS_ANTIGRAVITY` per chi ha un piano. Chi subentra riceve il diario dei passi.
3. **Antigravity tramite ACP** (`agy acp`, JSON su stdin/stdout) e non più `agy -p`: modello, effort, passi e soprattutto le richieste di permesso arrivano a noi.
4. **Profilo separato** (`--gemini-dir DATA_DIR/antigravity`, `toolPermission: request-review`): con `always-proceed` nelle impostazioni dell'utente cancellava senza chiedere, anche in modalità `auto`; `--settings` non ha effetto con `acp`. L'accesso Google resta condiviso.
5. **Regole nostre (`rules.py`) per entrambi**: legge / cambia / irreversibile. Rete di sicurezza, non garanzia.
6. **Server per nome**: il modello non vede indirizzo né chiave. Per Antigravity un file `ssh_config` con gli alias.
7. **Gara tra modelli Flash** (`flash.SLOW`): sotto carico la stessa richiesta va da 5 a 150 s. I modelli possono passarsi il contesto a metà.

## Gotchas
- La sessione SSH riceve i comandi in base64 dentro `eval`: una virgoletta aperta non blocca più la sessione.
- Dopo un «no» Antigravity si ferma senza dire nulla: si chiede il messaggio finale con un secondo `session/prompt`.
- `gemini-3.7-flash` e `gemini-3.8-flash` sono lo stesso modello di `gemini-flash-latest`: stessa quota.
- Una domanda va registrata prima di mostrarla: la risposta può arrivare subito.
- La finestrella resta aperta fino a 10 minuti: `desktop_click_px` rifiuta i clic che ci cadono sopra.
