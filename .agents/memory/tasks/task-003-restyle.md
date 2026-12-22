# Task T-03: Gemini Light/Dark Restyle & Session Controls
Status: DONE | Updated: 2026-12-22

## Obiettivo & Decisioni (ADR)
- Mantenere il nome **LiveGravity** con estetica leggera stile Gemini/Antigravity (`#F8F9FA/#FFFFFF` Light, `#131314/#1E1F20` Dark, accento `#1A73E8`/`#8AB4F8`).
- Selettore tema `Sistema` (default, segue `prefers-color-scheme` live) / `Light` / `Dark`.
- Fix clipping pulsanti su schermi 150% DPI (`height: clamp(150px, 26vh, 250px)` su `.viewport-wrap`).
- Aggiunto pulsante **`Termina Sessione`** in topbar (disconnette WS + ferma schermo + ferma microfono in 1 clic).
