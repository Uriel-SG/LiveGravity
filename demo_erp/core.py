"""Archivio e regole del gestionale di prova. Le due versioni (web e programma) usano solo queste funzioni.

Tutti i dati sono inventati.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterator

DB_PATH = Path(__file__).resolve().parent / "dati" / "prova.sqlite"

SCHEMA = """
CREATE TABLE articoli (codice TEXT PRIMARY KEY, descrizione TEXT NOT NULL, prezzo REAL NOT NULL, giacenza INTEGER NOT NULL, scaffale TEXT NOT NULL);
CREATE TABLE clienti (codice TEXT PRIMARY KEY, ragione_sociale TEXT NOT NULL, citta TEXT NOT NULL, telefono TEXT NOT NULL);
CREATE TABLE ordini (numero INTEGER PRIMARY KEY, data TEXT NOT NULL, cliente TEXT NOT NULL, urgente INTEGER NOT NULL, note TEXT NOT NULL, stato TEXT NOT NULL);
CREATE TABLE righe (ordine INTEGER NOT NULL, riga INTEGER NOT NULL, articolo TEXT NOT NULL, quantita INTEGER NOT NULL, prezzo REAL NOT NULL, PRIMARY KEY (ordine, riga));
CREATE TABLE movimenti (numero INTEGER PRIMARY KEY, data TEXT NOT NULL, articolo TEXT NOT NULL, tipo TEXT NOT NULL, quantita INTEGER NOT NULL, causale TEXT NOT NULL);
CREATE TABLE registro (quando TEXT NOT NULL, versione TEXT NOT NULL, operazione TEXT NOT NULL);
"""

ARTICOLI = [
    ("ART-1001", "Vite testa esagonale M6x20", 0.12, 850, "A-01"),
    ("ART-1002", "Vite testa esagonale M8x30", 0.18, 640, "A-01"),
    ("ART-1003", "Vite testa svasata M6x20", 0.14, 410, "A-02"),
    ("ART-1004", "Dado esagonale M6", 0.05, 1200, "A-03"),
    ("ART-1005", "Dado esagonale M8", 0.07, 975, "A-03"),
    ("ART-1006", "Rondella piana M8", 0.03, 2300, "A-04"),
    ("ART-1007", "Bullone zincato M10x50", 0.46, 320, "B-01"),
    ("ART-1008", "Bullone zincato M12x60", 0.68, 185, "B-01"),
    ("ART-1009", "Barra filettata M10 1 metro", 2.90, 74, "B-02"),
    ("ART-1010", "Staffa angolare 40x40", 1.35, 260, "B-03"),
    ("ART-1011", "Staffa angolare 60x60", 1.95, 140, "B-03"),
    ("ART-1012", "Piastra forata 100x200", 4.20, 58, "B-04"),
    ("ART-1013", "Guarnizione in gomma 25 mm", 0.55, 390, "C-01"),
    ("ART-1014", "Guarnizione in gomma 32 mm", 0.72, 275, "C-01"),
    ("ART-1015", "Tubo multistrato 16 mm", 1.10, 500, "C-02"),
    ("ART-1016", "Raccordo a T 16 mm", 3.40, 96, "C-03"),
    ("ART-1017", "Valvola a sfera 1/2 pollice", 7.80, 42, "C-04"),
    ("ART-1018", "Nastro isolante nero", 0.90, 310, "D-01"),
]
CLIENTI = [
    ("C001", "Rossi Srl", "Modena", "059 000001"),
    ("C002", "Rossi Spa", "Bologna", "051 000002"),
    ("C003", "Bianchi Impianti", "Parma", "0521 000003"),
    ("C004", "Officina Verdi", "Reggio Emilia", "0522 000004"),
    ("C005", "Neri Costruzioni", "Ferrara", "0532 000005"),
    ("C006", "Idraulica Fontana", "Ravenna", "0544 000006"),
    ("C007", "Gallo Serramenti", "Rimini", "0541 000007"),
]
ORDINI = [
    (501, "2026-12-01", "C003", 0, "Consegna in cantiere", "Confermato", [("ART-1015", 100), ("ART-1016", 12)]),
    (502, "2026-12-09", "C001", 1, "", "Confermato", [("ART-1007", 40)]),
    (503, "2026-12-16", "C005", 0, "Attendere conferma", "Bozza", [("ART-1010", 30), ("ART-1004", 200)]),
]
MOVIMENTI = [
    (1, "2026-12-02", "ART-1015", "Scarico", 100, "Ordine 501"),
    (2, "2026-12-10", "ART-1007", "Scarico", 40, "Ordine 502"),
    (3, "2026-12-14", "ART-1018", "Carico", 60, "Acquisto fornitore"),
]


class ErroreDati(ValueError):
    """Messaggio da mostrare all'operatore."""


@contextmanager
def archivio(scrivi: str = "", versione: str = "") -> Iterator[sqlite3.Connection]:
    if not DB_PATH.exists():
        azzera()
    con = sqlite3.connect(DB_PATH, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        yield con
        if scrivi:
            con.execute("INSERT INTO registro VALUES (?, ?, ?)", (datetime.now().isoformat(" ", "seconds"), versione, scrivi))
        con.commit()
    finally:
        con.close()


def azzera() -> None:
    """Riporta tutti i dati alla situazione iniziale."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=5)
    try:
        for (nome,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            con.execute(f"DROP TABLE {nome}")
        con.executescript(SCHEMA)
        con.executemany("INSERT INTO articoli VALUES (?,?,?,?,?)", ARTICOLI)
        con.executemany("INSERT INTO clienti VALUES (?,?,?,?)", CLIENTI)
        prezzi = {a[0]: a[2] for a in ARTICOLI}
        for numero, giorno, cliente, urgente, note, stato, righe in ORDINI:
            con.execute("INSERT INTO ordini VALUES (?,?,?,?,?,?)", (numero, giorno, cliente, urgente, note, stato))
            for n, (articolo, quantita) in enumerate(righe, start=1):
                con.execute("INSERT INTO righe VALUES (?,?,?,?,?)", (numero, n, articolo, quantita, prezzi[articolo]))
        con.executemany("INSERT INTO movimenti VALUES (?,?,?,?,?,?)", MOVIMENTI)
        con.commit()
    finally:
        con.close()


# ------------------------------------------------------------------ controlli


def _testo(valore: Any, campo: str) -> str:
    testo = " ".join(str(valore or "").split())
    if not testo:
        raise ErroreDati(f"Il campo {campo} è obbligatorio.")
    return testo


def _intero(valore: Any, campo: str = "Quantità") -> int:
    testo = str(valore or "").strip()
    if not testo.isdigit() or int(testo) <= 0:
        raise ErroreDati(f"{campo}: inserire un numero intero maggiore di zero.")
    return int(testo)


def _prezzo(valore: Any) -> float:
    try:
        numero = round(float(str(valore).strip().replace(",", ".")), 2)
    except ValueError:
        numero = -1
    if numero < 0:
        raise ErroreDati("Prezzo: inserire un importo valido, per esempio 1,35.")
    return numero


def _articolo(con: sqlite3.Connection, testo: Any) -> sqlite3.Row:
    codice = _testo(testo, "Articolo").split(" ")[0].upper()
    riga = con.execute("SELECT * FROM articoli WHERE codice = ?", (codice,)).fetchone()
    if riga is None:
        raise ErroreDati(f"Articolo {codice} inesistente.")
    return riga


def _cliente(con: sqlite3.Connection, testo: Any) -> sqlite3.Row:
    cercato = _testo(testo, "Cliente")
    riga = con.execute(
        "SELECT * FROM clienti WHERE codice = ? OR lower(ragione_sociale) = lower(?)", (cercato.split(" ")[0].upper(), cercato)
    ).fetchone()
    if riga is None:
        raise ErroreDati(f"Cliente '{cercato}' inesistente.")
    return riga


# ------------------------------------------------------------------ articoli e clienti


def elenco(tabella: str, cerca: str = "") -> list[dict[str, Any]]:
    interrogazioni = {
        "articoli": ("SELECT * FROM articoli ORDER BY codice", ("codice", "descrizione", "scaffale")),
        "clienti": ("SELECT * FROM clienti ORDER BY codice", ("codice", "ragione_sociale", "citta")),
        "ordini": (
            "SELECT o.*, c.ragione_sociale, (SELECT round(sum(quantita*prezzo),2) FROM righe WHERE ordine=o.numero) AS totale "
            "FROM ordini o LEFT JOIN clienti c ON c.codice=o.cliente ORDER BY o.numero DESC",
            ("numero", "ragione_sociale", "stato"),
        ),
        "movimenti": (
            "SELECT m.*, a.descrizione FROM movimenti m LEFT JOIN articoli a ON a.codice=m.articolo ORDER BY m.numero DESC",
            ("articolo", "descrizione", "causale"),
        ),
    }
    sql, campi = interrogazioni[tabella]
    with archivio() as con:
        righe = [dict(r) for r in con.execute(sql)]
    ago = cerca.strip().lower()
    return [r for r in righe if not ago or any(ago in str(r[c]).lower() for c in campi)]


def salva_articolo(dati: dict[str, Any], versione: str, nuovo: bool) -> str:
    codice = _testo(dati.get("codice"), "Codice").upper()
    descrizione, scaffale = _testo(dati.get("descrizione"), "Descrizione"), _testo(dati.get("scaffale"), "Scaffale").upper()
    prezzo = _prezzo(dati.get("prezzo"))
    with archivio(f"{'Nuovo' if nuovo else 'Modifica'} articolo {codice}", versione) as con:
        esiste = con.execute("SELECT 1 FROM articoli WHERE codice = ?", (codice,)).fetchone()
        if nuovo and esiste:
            raise ErroreDati(f"Il codice {codice} esiste già.")
        if not nuovo and not esiste:
            raise ErroreDati(f"Articolo {codice} inesistente.")
        if nuovo:
            con.execute("INSERT INTO articoli VALUES (?,?,?,0,?)", (codice, descrizione, prezzo, scaffale))
        else:
            con.execute("UPDATE articoli SET descrizione=?, prezzo=?, scaffale=? WHERE codice=?", (descrizione, prezzo, scaffale, codice))
    return f"Articolo {codice} salvato."


def salva_cliente(dati: dict[str, Any], versione: str, nuovo: bool) -> str:
    ragione, citta = _testo(dati.get("ragione_sociale"), "Ragione sociale"), _testo(dati.get("citta"), "Città")
    telefono = " ".join(str(dati.get("telefono") or "").split())
    with archivio(f"{'Nuovo' if nuovo else 'Modifica'} cliente {ragione}", versione) as con:
        if nuovo:
            ultimo = con.execute("SELECT max(codice) FROM clienti").fetchone()[0] or "C000"
            codice = f"C{int(ultimo[1:]) + 1:03d}"
            con.execute("INSERT INTO clienti VALUES (?,?,?,?)", (codice, ragione, citta, telefono))
        else:
            codice = _cliente(con, dati.get("codice"))["codice"]
            con.execute("UPDATE clienti SET ragione_sociale=?, citta=?, telefono=? WHERE codice=?", (ragione, citta, telefono, codice))
    return f"Cliente {codice} {ragione} salvato."


def elimina(tabella: str, codice: str, versione: str) -> str:
    with archivio(f"Elimina {tabella} {codice}", versione) as con:
        usato = {
            "articoli": "SELECT 1 FROM righe WHERE articolo = ?",
            "clienti": "SELECT 1 FROM ordini WHERE cliente = ? AND stato <> 'Annullato'",
        }[tabella]
        if con.execute(usato, (codice,)).fetchone():
            raise ErroreDati(f"Impossibile eliminare {codice}: è presente in almeno un ordine.")
        if not con.execute(f"DELETE FROM {tabella} WHERE codice = ?", (codice,)).rowcount:
            raise ErroreDati(f"{codice} inesistente.")
    return f"{codice} eliminato."


# ------------------------------------------------------------------ movimenti e ordini


def registra_movimento(dati: dict[str, Any], versione: str) -> str:
    tipo = str(dati.get("tipo") or "").capitalize()
    if tipo not in {"Carico", "Scarico"}:
        raise ErroreDati("Tipo: scegliere Carico o Scarico.")
    quantita, causale = _intero(dati.get("quantita")), _testo(dati.get("causale"), "Causale")
    with archivio(f"{tipo} {quantita} {dati.get('articolo')}", versione) as con:
        articolo = _articolo(con, dati.get("articolo"))
        if tipo == "Scarico" and quantita > articolo["giacenza"]:
            raise ErroreDati(f"Giacenza insufficiente: disponibili {articolo['giacenza']} pezzi di {articolo['codice']}.")
        segno = 1 if tipo == "Carico" else -1
        con.execute("UPDATE articoli SET giacenza = giacenza + ? WHERE codice = ?", (segno * quantita, articolo["codice"]))
        con.execute(
            "INSERT INTO movimenti (data, articolo, tipo, quantita, causale) VALUES (?,?,?,?,?)",
            (date.today().isoformat(), articolo["codice"], tipo, quantita, causale),
        )
    return f"{tipo} registrato: {quantita} pezzi di {articolo['codice']}."


def ordine(numero: int) -> dict[str, Any]:
    with archivio() as con:
        testata = con.execute(
            "SELECT o.*, c.ragione_sociale FROM ordini o LEFT JOIN clienti c ON c.codice=o.cliente WHERE numero = ?", (numero,)
        ).fetchone()
        if testata is None:
            raise ErroreDati(f"Ordine {numero} inesistente.")
        righe = con.execute(
            "SELECT r.*, a.descrizione FROM righe r LEFT JOIN articoli a ON a.codice=r.articolo WHERE ordine = ? ORDER BY riga", (numero,)
        ).fetchall()
    return {**dict(testata), "righe": [dict(r) for r in righe]}


def prepara_riga(articolo: Any, quantita: Any) -> dict[str, Any]:
    with archivio() as con:
        trovato = _articolo(con, articolo)
    return {"articolo": trovato["codice"], "descrizione": trovato["descrizione"], "quantita": _intero(quantita), "prezzo": trovato["prezzo"]}


def salva_ordine(dati: dict[str, Any], versione: str) -> tuple[int, str]:
    righe = [prepara_riga(r.get("articolo"), r.get("quantita")) for r in dati.get("righe") or []]
    if not righe:
        raise ErroreDati("L'ordine non ha righe: aggiungere almeno un articolo.")
    with archivio("Salva ordine", versione) as con:
        cliente = _cliente(con, dati.get("cliente"))["codice"]
        valori = (cliente, 1 if dati.get("urgente") else 0, " ".join(str(dati.get("note") or "").split()))
        numero = int(dati.get("numero") or 0)
        if numero:
            stato = con.execute("SELECT stato FROM ordini WHERE numero = ?", (numero,)).fetchone()
            if stato is None or stato[0] != "Bozza":
                raise ErroreDati("Si possono modificare solo gli ordini in bozza.")
            con.execute("UPDATE ordini SET cliente=?, urgente=?, note=? WHERE numero=?", (*valori, numero))
            con.execute("DELETE FROM righe WHERE ordine = ?", (numero,))
        else:
            numero = (con.execute("SELECT max(numero) FROM ordini").fetchone()[0] or 500) + 1
            con.execute("INSERT INTO ordini VALUES (?,?,?,?,?,'Bozza')", (numero, date.today().isoformat(), *valori))
        for n, r in enumerate(righe, start=1):
            con.execute("INSERT INTO righe VALUES (?,?,?,?,?)", (numero, n, r["articolo"], r["quantita"], r["prezzo"]))
    return numero, f"Ordine {numero} salvato in bozza."


def cambia_stato(numero: int, stato: str, versione: str) -> str:
    with archivio(f"Ordine {numero} -> {stato}", versione) as con:
        attuale = con.execute("SELECT stato FROM ordini WHERE numero = ?", (numero,)).fetchone()
        if attuale is None:
            raise ErroreDati("Selezionare prima un ordine.")
        if attuale[0] == "Annullato" or attuale[0] == stato:
            raise ErroreDati(f"L'ordine {numero} è già {attuale[0].lower()}.")
        con.execute("UPDATE ordini SET stato = ? WHERE numero = ?", (stato, numero))
    return f"Ordine {numero} {stato.lower()}."


def euro(valore: float | None) -> str:
    return f"{valore or 0:.2f}".replace(".", ",")
