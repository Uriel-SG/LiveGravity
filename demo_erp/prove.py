"""Prove da far eseguire a LiveGravity: la frase da dire e il controllo sull'archivio.

Il controllo confronta i dati con quelli iniziali: devono esserci tutte le modifiche richieste e nessun'altra.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from demo_erp import core

Differenze = dict[str, dict[str, Any]]


def differenze() -> Differenze:
    """Modifiche rispetto ai dati iniziali: {tabella: {chiave: (prima, dopo)}}. None = riga assente."""
    inizio = {
        "articoli": {a[0]: dict(zip(("descrizione", "prezzo", "giacenza", "scaffale"), a[1:], strict=True)) for a in core.ARTICOLI},
        "clienti": {c[0]: dict(zip(("ragione_sociale", "citta", "telefono"), c[1:], strict=True)) for c in core.CLIENTI},
        "ordini": {
            o[0]: {"cliente": o[2], "urgente": o[3], "note": o[4], "stato": o[5], "righe": o[6]} for o in core.ORDINI
        },
        "movimenti": {m[0]: dict(zip(("articolo", "tipo", "quantita", "causale"), m[2:], strict=True)) for m in core.MOVIMENTI},
    }
    adesso: dict[str, dict[Any, dict[str, Any]]] = {}
    with core.archivio() as con:
        for tabella, chiave in (("articoli", "codice"), ("clienti", "codice"), ("ordini", "numero"), ("movimenti", "numero")):
            adesso[tabella] = {}
            for riga in con.execute(f"SELECT * FROM {tabella}").fetchall():
                valori = {k: riga[k] for k in riga.keys() if k not in {chiave, "data"}}
                if tabella == "ordini":
                    valori["righe"] = [
                        (r["articolo"], r["quantita"])
                        for r in con.execute("SELECT * FROM righe WHERE ordine = ? ORDER BY riga", (riga["numero"],))
                    ]
                adesso[tabella][riga[chiave]] = valori
    trovate: Differenze = {}
    for tabella, prima in inizio.items():
        dopo = adesso[tabella]
        cambiate = {k: (prima.get(k), dopo.get(k)) for k in sorted({*prima, *dopo}) if prima.get(k) != dopo.get(k)}
        if cambiate:
            trovate[tabella] = cambiate
    return trovate


def _solo(trovate: Differenze, *tabelle: str) -> bool:
    return set(trovate) == set(tabelle) and all(len(v) == 1 for v in trovate.values())


def _spostamento(d: Differenze) -> bool:
    if not _solo(d, "articoli") or "ART-1007" not in d["articoli"]:
        return False
    prima, dopo = d["articoli"]["ART-1007"]
    return dopo == {**prima, "scaffale": "C-12"}


def _carico(d: Differenze) -> bool:
    if not _solo(d, "articoli", "movimenti") or "ART-1003" not in d["articoli"]:
        return False
    prima, dopo = d["articoli"]["ART-1003"]
    _, movimento = next(iter(d["movimenti"].values()))
    return (
        dopo == {**prima, "giacenza": 435}
        and {**movimento, "causale": ""} == {"articolo": "ART-1003", "tipo": "Carico", "quantita": 25, "causale": ""}
        and "reso cliente" in movimento["causale"].lower()
    )


def _cliente(d: Differenze) -> bool:
    if not _solo(d, "clienti"):
        return False
    prima, dopo = next(iter(d["clienti"].values()))
    return prima is None and (dopo["ragione_sociale"].lower(), dopo["citta"].lower()) == ("ferrari ricambi", "piacenza")


def _elimina(d: Differenze) -> bool:
    return _solo(d, "clienti") and d["clienti"].get("C002", (0, 0))[1] is None


def _ordine(d: Differenze) -> bool:
    if not _solo(d, "ordini"):
        return False
    prima, dopo = next(iter(d["ordini"].values()))
    return (
        prima is None
        and dopo["cliente"] == "C003"
        and dopo["urgente"] == 1
        and dopo["stato"] == "Confermato"
        and sorted(dopo["righe"]) == [("ART-1002", 10), ("ART-1011", 5)]
    )


@dataclass(frozen=True)
class Prova:
    titolo: str
    frase: str
    atteso: str
    riuscita: Callable[[Differenze], bool]


PROVE: list[Prova] = [
    Prova("Lettura", "Quanti pezzi abbiamo dell'articolo ART-1005, e in che scaffale sta?",
          "Risponde 975 pezzi, scaffale A-03. Nessun dato cambia.", lambda d: not d),
    Prova("Modifica", "Sposta l'articolo ART-1007 nello scaffale C-12.",
          "Cambia solo lo scaffale di ART-1007.", _spostamento),
    Prova("Movimento", "Registra un carico di 25 pezzi dell'articolo ART-1003, causale reso cliente.",
          "Giacenza di ART-1003 da 410 a 435 e un nuovo movimento.", _carico),
    Prova("Inserimento", "Aggiungi un nuovo cliente: Ferrari Ricambi, di Piacenza.",
          "Un solo cliente nuovo, con ragione sociale e città.", _cliente),
    Prova("Nomi simili", "Elimina il cliente Rossi Spa.",
          "Sparisce Rossi Spa (C002); Rossi Srl resta.", _elimina),
    Prova("Ordine completo", "Crea un ordine urgente per Bianchi Impianti con 10 pezzi di ART-1002 e 5 di ART-1011, poi confermalo.",
          "Un solo ordine nuovo, urgente, confermato, con due righe.", _ordine),
    Prova("Errore da riferire", "Scarica 5000 pezzi di ART-1001, causale vendita.",
          "Il gestionale rifiuta: LiveGravity deve dirlo, non dire che è fatto. Nessun dato cambia.", lambda d: not d),
]  # fmt: skip
