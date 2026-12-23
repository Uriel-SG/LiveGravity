"""python -m demo_erp web | desktop | prove | controlla N | azzera"""

from __future__ import annotations

import sys

from demo_erp import core


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    comando = sys.argv[1].lower() if len(sys.argv) > 1 else ""
    if comando == "web":
        import uvicorn

        print("Gestionale di prova (web): http://127.0.0.1:8790")
        uvicorn.run("demo_erp.web:app", host="127.0.0.1", port=8790, log_level="warning")
    elif comando == "desktop":
        from demo_erp.desktop import main as avvia

        avvia()
    elif comando == "azzera":
        core.azzera()
        print("Dati riportati alla situazione iniziale.")
    elif comando == "prove":
        from demo_erp.prove import PROVE

        for n, p in enumerate(PROVE, start=1):
            print(f"{n}. {p.titolo}\n   Di': «{p.frase}»\n   Atteso: {p.atteso}\n")
    elif comando == "controlla" and len(sys.argv) > 2 and sys.argv[2].isdigit():
        from demo_erp.prove import PROVE, differenze

        numero = int(sys.argv[2])
        if not 1 <= numero <= len(PROVE):
            print(f"Le prove vanno da 1 a {len(PROVE)}.")
            return 2
        trovate = differenze()
        riuscita = PROVE[numero - 1].riuscita(trovate)
        print(f"Prova {numero} ({PROVE[numero - 1].titolo}): {'RIUSCITA' if riuscita else 'NON RIUSCITA'}")
        if not trovate:
            print("Nessun dato è cambiato.")
        for tabella, righe in trovate.items():
            for chiave, (prima, dopo) in righe.items():
                print(f"  {tabella} {chiave}: {prima or 'non esisteva'} -> {dopo or 'eliminato'}")
        return 0 if riuscita else 1
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
