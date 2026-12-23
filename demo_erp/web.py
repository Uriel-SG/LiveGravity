"""Versione web del gestionale di prova: http://127.0.0.1:8790"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse

from demo_erp import core

PAGINA = Path(__file__).resolve().parent / "pagina.html"
app = FastAPI(title="Gestionale di prova")


@app.exception_handler(core.ErroreDati)
async def errore_dati(_richiesta: Request, errore: core.ErroreDati) -> JSONResponse:
    return JSONResponse({"errore": str(errore)}, status_code=422)


@app.get("/")
def pagina() -> FileResponse:
    return FileResponse(PAGINA)


@app.get("/api/ordini/{numero}")
def ordine(numero: int) -> dict[str, Any]:
    return core.ordine(numero)


@app.get("/api/{tabella}")
def elenco(tabella: str, cerca: str = "") -> Any:
    if tabella not in {"articoli", "clienti", "ordini", "movimenti"}:
        return JSONResponse({"errore": "Pagina inesistente."}, status_code=404)
    return core.elenco(tabella, cerca)


@app.post("/api/articoli")
def articolo(dati: dict[str, Any] = Body()) -> dict[str, str]:
    return {"messaggio": core.salva_articolo(dati, "web", bool(dati.get("nuovo")))}


@app.post("/api/clienti")
def cliente(dati: dict[str, Any] = Body()) -> dict[str, str]:
    return {"messaggio": core.salva_cliente(dati, "web", bool(dati.get("nuovo")))}


@app.delete("/api/{tabella}/{codice}")
def elimina(tabella: str, codice: str) -> Any:
    if tabella not in {"articoli", "clienti"}:
        return JSONResponse({"errore": "Operazione non prevista."}, status_code=404)
    return {"messaggio": core.elimina(tabella, codice, "web")}


@app.post("/api/movimenti")
def movimento(dati: dict[str, Any] = Body()) -> dict[str, str]:
    return {"messaggio": core.registra_movimento(dati, "web")}


@app.post("/api/riga")
def riga(dati: dict[str, Any] = Body()) -> dict[str, Any]:
    return core.prepara_riga(dati.get("articolo"), dati.get("quantita"))


@app.post("/api/ordini")
def salva_ordine(dati: dict[str, Any] = Body()) -> dict[str, Any]:
    numero, messaggio = core.salva_ordine(dati, "web")
    return {"numero": numero, "messaggio": messaggio}


@app.post("/api/ordini/{numero}/{stato}")
def stato(numero: int, stato: str) -> Any:
    if stato not in {"Confermato", "Annullato"}:
        return JSONResponse({"errore": "Stato non previsto."}, status_code=404)
    return {"messaggio": core.cambia_stato(numero, stato, "web")}
