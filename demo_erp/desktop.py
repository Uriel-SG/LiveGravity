"""Versione programma del gestionale di prova.

Si comporta come un vecchio gestionale visto attraverso Desktop remoto: per Windows la finestra è una sola
immagine, senza pulsanti né campi riconoscibili (Tk disegna tutto da sé). Per questo anche i messaggi sono
disegnati qui e non sono finestre di dialogo standard.
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import Any

from demo_erp import core

TITOLO = "Gestionale di prova - SERVER-DEMO - Connessione Desktop remoto"
GRIGIO = "#ece9d8"
VERSIONE = "desktop"


class Vista(tk.Frame):
    """Elenco in alto, scheda in basso: struttura comune a tutte le sezioni."""

    tabella = ""
    colonne: list[tuple[str, str, int]] = []

    def __init__(self, app: Applicazione) -> None:
        super().__init__(app.corpo, bg=GRIGIO)
        self.app = app
        barra = tk.Frame(self, bg=GRIGIO)
        barra.pack(fill="x", pady=(8, 6), padx=10)
        tk.Label(barra, text="Cerca:", bg=GRIGIO).pack(side="left")
        self.cerca = tk.Entry(barra, width=30)
        self.cerca.pack(side="left", padx=6)
        self.cerca.bind("<Return>", lambda _e: self.aggiorna())
        self.pulsante(barra, "Trova", self.aggiorna)

        self.griglia = ttk.Treeview(self, columns=[c[0] for c in self.colonne], show="headings", height=11, selectmode="browse")
        for campo, titolo, larghezza in self.colonne:
            destra = campo in {"prezzo", "giacenza", "quantita", "totale"}
            self.griglia.heading(campo, text=titolo, anchor="e" if destra else "w")
            self.griglia.column(campo, width=larghezza, anchor="e" if destra else "w")
        self.griglia.pack(fill="x", padx=10)
        self.griglia.bind("<<TreeviewSelect>>", lambda _e: self.scelto())
        self.scheda = tk.LabelFrame(self, text="Scheda", bg=GRIGIO, padx=10, pady=8)
        self.scheda.pack(fill="both", expand=True, padx=10, pady=10)
        self.costruisci()
        self.aggiorna()

    def pulsante(self, dove: tk.Misc, testo: str, azione: Callable[[], None]) -> tk.Button:
        b = tk.Button(dove, text=testo, command=azione, padx=10)
        b.pack(side="left", padx=4)
        return b

    def campo(self, testo: str, riga: int, colonna: int, larghezza: int = 24) -> tk.Entry:
        tk.Label(self.scheda, text=f"{testo}:", bg=GRIGIO).grid(row=riga, column=colonna * 2, sticky="e", padx=(12, 6), pady=5)
        casella = tk.Entry(self.scheda, width=larghezza)
        casella.grid(row=riga, column=colonna * 2 + 1, sticky="w", pady=5)
        return casella

    def aggiorna(self) -> None:
        self.griglia.delete(*self.griglia.get_children())
        for r in core.elenco(self.tabella, self.cerca.get()):
            self.griglia.insert("", "end", iid=str(r[next(iter(r))]), values=[self.mostra(c[0], r) for c in self.colonne])

    def mostra(self, campo: str, r: dict[str, Any]) -> Any:
        if campo in {"prezzo", "totale"}:
            return core.euro(r[campo])
        return ("Sì" if r[campo] else "No") if campo == "urgente" else r[campo]

    def costruisci(self) -> None: ...

    def scelto(self) -> None: ...


def scrivi(casella: tk.Entry, valore: Any, sola_lettura: bool = False) -> None:
    casella.configure(state="normal")
    casella.delete(0, "end")
    casella.insert(0, str(valore))
    if sola_lettura:
        casella.configure(state="readonly")


class Anagrafica(Vista):
    campi: list[tuple[str, str, int]] = []
    uno = ""

    def costruisci(self) -> None:
        self.nuovo = True
        self.caselle = {c: self.campo(t, i // 2, i % 2, w) for i, (c, t, w) in enumerate(self.campi)}
        barra = tk.Frame(self.scheda, bg=GRIGIO)
        barra.grid(row=9, column=0, columnspan=4, sticky="w", pady=(12, 0))
        self.pulsante(barra, "Nuovo (F2)", self.svuota)
        self.pulsante(barra, "Salva (F10)", self.salva)
        self.pulsante(barra, "Elimina", self.elimina)
        self.svuota()

    def svuota(self) -> None:
        self.nuovo = True
        self.griglia.selection_remove(*self.griglia.selection())
        for nome, casella in self.caselle.items():
            automatico = nome == "codice" and self.tabella == "clienti"
            scrivi(casella, "(automatico)" if automatico else "", automatico)
        self.scheda.configure(text=f"Nuovo {self.uno}")

    def scelto(self) -> None:
        if not (scelta := self.griglia.selection()):
            return
        self.nuovo = False
        riga = next(r for r in core.elenco(self.tabella) if r["codice"] == scelta[0])
        for nome, casella in self.caselle.items():
            scrivi(casella, core.euro(riga[nome]) if nome == "prezzo" else riga[nome], nome == "codice")
        self.scheda.configure(text=f"Modifica {self.uno} {scelta[0]}")

    def salva(self) -> None:
        dati = {k: c.get() for k, c in self.caselle.items()}
        azione = core.salva_articolo if self.tabella == "articoli" else core.salva_cliente

        def esegui() -> str:
            messaggio = azione(dati, VERSIONE, self.nuovo)
            self.aggiorna()
            self.svuota()
            return messaggio

        self.app.prova(esegui)

    def elimina(self) -> None:
        if self.nuovo:
            self.app.avviso("Selezionare prima una riga dall'elenco.", errore=True)
            return
        codice = self.caselle["codice"].get()
        nome = self.caselle["descrizione" if self.tabella == "articoli" else "ragione_sociale"].get()

        def esegui() -> str:
            messaggio = core.elimina(self.tabella, codice, VERSIONE)
            self.aggiorna()
            self.svuota()
            return messaggio

        self.app.chiedi(f"Eliminare {codice} {nome}?", lambda: self.app.prova(esegui))


class Articoli(Anagrafica):
    tabella, uno = "articoli", "articolo"
    colonne = [("codice", "Codice", 110), ("descrizione", "Descrizione", 360), ("prezzo", "Prezzo", 100), ("giacenza", "Giacenza", 100), ("scaffale", "Scaffale", 110)]
    campi = [("codice", "Codice", 18), ("descrizione", "Descrizione", 40), ("prezzo", "Prezzo", 12), ("scaffale", "Scaffale", 12)]


class Clienti(Anagrafica):
    tabella, uno = "clienti", "cliente"
    colonne = [("codice", "Codice", 110), ("ragione_sociale", "Ragione sociale", 320), ("citta", "Città", 200), ("telefono", "Telefono", 160)]
    campi = [("codice", "Codice", 18), ("ragione_sociale", "Ragione sociale", 40), ("citta", "Città", 24), ("telefono", "Telefono", 20)]


class Movimenti(Vista):
    tabella = "movimenti"
    colonne = [("numero", "Numero", 80), ("data", "Data", 110), ("articolo", "Articolo", 110), ("descrizione", "Descrizione", 260), ("tipo", "Tipo", 90), ("quantita", "Quantità", 90), ("causale", "Causale", 180)]

    def costruisci(self) -> None:
        self.scheda.configure(text="Nuovo movimento")
        self.tipo = tk.StringVar(value="")
        tk.Label(self.scheda, text="Tipo:", bg=GRIGIO).grid(row=0, column=0, sticky="e", padx=(12, 6))
        scelte = tk.Frame(self.scheda, bg=GRIGIO)
        scelte.grid(row=0, column=1, sticky="w")
        for t in ("Carico", "Scarico"):
            tk.Radiobutton(scelte, text=t, value=t, variable=self.tipo, bg=GRIGIO, tristatevalue="?").pack(side="left", padx=(0, 14))
        self.articolo = self.campo("Articolo", 1, 0, 18)
        self.quantita = self.campo("Quantità", 1, 1, 12)
        self.causale = self.campo("Causale", 2, 0, 34)
        barra = tk.Frame(self.scheda, bg=GRIGIO)
        barra.grid(row=9, column=0, columnspan=4, sticky="w", pady=(12, 0))
        self.pulsante(barra, "Registra (F10)", self.salva)

    def salva(self) -> None:
        def esegui() -> str:
            messaggio = core.registra_movimento(
                {"tipo": self.tipo.get(), "articolo": self.articolo.get(), "quantita": self.quantita.get(), "causale": self.causale.get()}, VERSIONE
            )
            self.tipo.set("")
            for c in (self.articolo, self.quantita, self.causale):
                scrivi(c, "")
            self.aggiorna()
            return messaggio

        self.app.prova(esegui)


class Ordini(Vista):
    tabella = "ordini"
    colonne = [("numero", "Numero", 90), ("data", "Data", 120), ("ragione_sociale", "Cliente", 280), ("urgente", "Urgente", 90), ("totale", "Totale", 110), ("stato", "Stato", 130)]

    def costruisci(self) -> None:
        self.griglia.configure(height=6)
        self.cliente = self.campo("Cliente", 0, 0, 30)
        self.note = self.campo("Note", 0, 1, 34)
        self.urgente = tk.IntVar()
        tk.Checkbutton(self.scheda, text="Urgente", variable=self.urgente, bg=GRIGIO).grid(row=0, column=4, padx=12)
        self.articolo = self.campo("Articolo", 1, 0, 18)
        self.quantita = self.campo("Quantità", 1, 1, 12)
        tk.Button(self.scheda, text="Aggiungi riga", command=self.aggiungi, padx=10).grid(row=1, column=4)
        self.righe = ttk.Treeview(self.scheda, columns=("articolo", "descrizione", "quantita", "prezzo"), show="headings", height=5)
        for c, t, w in (("articolo", "Articolo", 110), ("descrizione", "Descrizione", 320), ("quantita", "Quantità", 100), ("prezzo", "Prezzo", 100)):
            self.righe.heading(c, text=t, anchor="w")
            self.righe.column(c, width=w, anchor="w")
        self.righe.grid(row=2, column=0, columnspan=5, sticky="we", pady=8)
        barra = tk.Frame(self.scheda, bg=GRIGIO)
        barra.grid(row=9, column=0, columnspan=5, sticky="w")
        self.pulsante(barra, "Nuovo (F2)", self.svuota)
        self.pulsante(barra, "Salva bozza (F10)", lambda: self.app.prova(self.registra))
        self.pulsante(barra, "Conferma ordine", lambda: self.stato("Confermato", "Confermare"))
        self.pulsante(barra, "Annulla ordine", lambda: self.stato("Annullato", "Annullare"))
        self.svuota()

    def svuota(self) -> None:
        self.griglia.selection_remove(*self.griglia.selection())
        self.apri({"numero": 0, "ragione_sociale": "", "urgente": 0, "note": "", "stato": "Bozza", "righe": []})

    def apri(self, o: dict[str, Any]) -> None:
        self.ordine = o
        scrivi(self.cliente, o["ragione_sociale"])
        scrivi(self.note, o["note"])
        self.urgente.set(o["urgente"])
        self.disegna_righe()
        self.scheda.configure(text=f"Ordine {o['numero']} ({o['stato']})" if o["numero"] else "Nuovo ordine")

    def disegna_righe(self) -> None:
        self.righe.delete(*self.righe.get_children())
        for r in self.ordine["righe"]:
            self.righe.insert("", "end", values=(r["articolo"], r["descrizione"], r["quantita"], core.euro(r["prezzo"])))

    def scelto(self) -> None:
        if scelta := self.griglia.selection():
            self.apri(core.ordine(int(scelta[0])))

    def aggiungi(self) -> None:
        def esegui() -> str:
            if self.ordine["stato"] != "Bozza":
                raise core.ErroreDati("Si possono modificare solo gli ordini in bozza.")
            self.ordine["righe"].append(core.prepara_riga(self.articolo.get(), self.quantita.get()))
            scrivi(self.articolo, "")
            scrivi(self.quantita, "")
            self.disegna_righe()
            return "Riga aggiunta."

        self.app.prova(esegui)

    def registra(self) -> str:
        dati = {**self.ordine, "cliente": self.cliente.get(), "urgente": self.urgente.get(), "note": self.note.get()}
        numero, messaggio = core.salva_ordine(dati, VERSIONE)
        self.aggiorna()
        self.griglia.selection_set(str(numero))
        self.apri(core.ordine(numero))
        return messaggio

    def stato(self, nuovo: str, verbo: str) -> None:
        def prepara() -> str:
            if self.ordine["stato"] == "Bozza":
                self.registra()
            numero = self.ordine["numero"]

            def esegui() -> str:
                messaggio = core.cambia_stato(numero, nuovo, VERSIONE)
                self.aggiorna()
                self.apri(core.ordine(numero))
                return messaggio

            self.app.chiedi(f"{verbo} l'ordine {numero}?", lambda: self.app.prova(esegui))
            return ""

        self.app.prova(prepara)


class Applicazione(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(TITOLO)
        self.geometry("1040x720+120+60")
        self.minsize(980, 680)
        self.configure(bg=GRIGIO)
        self.option_add("*Font", "{Segoe UI} 10")
        ttk.Style(self).configure("Treeview", rowheight=24, font=("Segoe UI", 10))
        ttk.Style(self).configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))

        menu = tk.Frame(self, bg="#0a246a")
        menu.pack(fill="x")
        self.voci: dict[str, tk.Button] = {}
        for nome, vista in (("Articoli", Articoli), ("Clienti", Clienti), ("Ordini", Ordini), ("Movimenti", Movimenti)):
            b = tk.Button(menu, text=nome, command=lambda n=nome, v=vista: self.apri(n, v), padx=16, relief="flat")
            b.pack(side="left", padx=(6, 0), pady=5)
            self.voci[nome] = b
        tk.Label(menu, text="Dati inventati", bg="#0a246a", fg="white").pack(side="right", padx=10)
        self.stato = tk.Label(self, anchor="w", bg="white", relief="sunken", padx=8, pady=4)
        self.stato.pack(side="bottom", fill="x")
        self.corpo = tk.Frame(self, bg=GRIGIO)
        self.corpo.pack(fill="both", expand=True)
        self.vista: Vista | None = None
        self.velo: tk.Frame | None = None
        self.bind("<F2>", lambda _e: self.tasto("svuota"))
        self.bind("<F10>", lambda _e: self.tasto("salva") or "break")
        self.apri("Articoli", Articoli)
        self.report_callback_exception = lambda _t, errore, _tb: self.avviso(f"Errore: {errore}", errore=True)

    def tasto(self, metodo: str) -> None:
        if self.velo is None and self.vista is not None:
            if metodo == "salva" and isinstance(self.vista, Ordini):
                self.prova(self.vista.registra)
            elif azione := getattr(self.vista, metodo, None):
                azione()

    def apri(self, nome: str, vista: type[Vista]) -> None:
        if self.velo is not None:
            return
        if self.vista is not None:
            self.vista.destroy()
        for n, b in self.voci.items():
            b.configure(bg="white" if n == nome else "#c8d3ea")
        self.vista = vista(self)
        self.vista.pack(fill="both", expand=True)
        self.stato.configure(text=f"{nome}: pronto.", fg="black")

    def prova(self, azione: Callable[[], str]) -> None:
        try:
            if messaggio := azione():
                self.avviso(messaggio)
        except core.ErroreDati as errore:
            self.avviso(str(errore), errore=True)

    def avviso(self, testo: str, errore: bool = False) -> None:
        self.stato.configure(text=testo, fg="#a00000" if errore else "#006020")
        if errore:
            self._finestra("Attenzione", testo, [("OK", None)])

    def chiedi(self, testo: str, se_si: Callable[[], None]) -> None:
        self._finestra("Conferma", testo, [("Sì", se_si), ("No", lambda: self.stato.configure(text="Operazione annullata.", fg="black"))])

    def _finestra(self, titolo: str, testo: str, scelte: list[tuple[str, Callable[[], None] | None]]) -> None:
        """Riquadro disegnato sopra la finestra: finché è aperto il resto non risponde."""
        if self.velo is not None:
            self.velo.destroy()
        velo = self.velo = tk.Frame(self, bg="#9a9a8c")
        velo.place(relx=0, rely=0, relwidth=1, relheight=1)
        riquadro = tk.Frame(velo, bg=GRIGIO, relief="raised", bd=3)
        riquadro.place(relx=0.5, rely=0.42, anchor="center")
        tk.Label(riquadro, text=titolo, bg="#0a246a", fg="white", anchor="w", padx=8).pack(fill="x")
        tk.Label(riquadro, text=testo, bg=GRIGIO, padx=30, pady=22, wraplength=460).pack()
        barra = tk.Frame(riquadro, bg=GRIGIO)
        barra.pack(pady=(0, 14))

        def chiudi(azione: Callable[[], None] | None) -> None:
            velo.destroy()
            self.velo = None
            if azione:
                azione()

        for etichetta, azione in scelte:
            b = tk.Button(barra, text=etichetta, width=9, command=lambda a=azione: chiudi(a))
            b.pack(side="left", padx=8)
            b.bind("<Return>", lambda _e, a=azione: chiudi(a))
            if etichetta in {"OK", "Sì"}:
                b.focus_set()


def main() -> None:
    if sys.platform == "win32":
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    Applicazione().mainloop()


if __name__ == "__main__":
    main()
