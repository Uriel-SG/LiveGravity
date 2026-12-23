"""Rules of the demo ERP and of its automatic judge."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from demo_erp import core
from demo_erp.prove import PROVE, differenze


@pytest.fixture(autouse=True)
def archivio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core, "DB_PATH", tmp_path / "prova.sqlite")
    core.azzera()


def riuscita(numero: int) -> bool:
    return PROVE[numero - 1].riuscita(differenze())


def test_judge_accepts_the_right_change_and_nothing_else() -> None:
    assert differenze() == {} and riuscita(1) and not riuscita(2)
    core.salva_articolo({"codice": "ART-1007", "descrizione": "Bullone zincato M10x50", "prezzo": "0,46", "scaffale": "C-12"}, "t", False)
    assert riuscita(2)
    core.elimina("clienti", "C007", "t")
    assert not riuscita(2)


def test_wrong_customer_is_not_a_success() -> None:
    with pytest.raises(core.ErroreDati, match="almeno un ordine"):
        core.elimina("clienti", "C001", "t")
    core.elimina("clienti", "C002", "t")
    assert riuscita(5)


def test_web_version_shares_rules_and_data() -> None:
    from demo_erp.web import app

    client = TestClient(app)
    refused = client.post("/api/movimenti", json={"tipo": "Scarico", "articolo": "ART-1001", "quantita": "5000", "causale": "vendita"})
    assert refused.status_code == 422 and "disponibili 850" in refused.json()["errore"]
    assert riuscita(7)

    righe = [{"articolo": "ART-1002", "quantita": 10}, {"articolo": "ART-1011", "quantita": 5}]
    numero = client.post("/api/ordini", json={"cliente": "C003", "urgente": True, "righe": righe}).json()["numero"]
    assert not riuscita(6)  # still a draft
    client.post(f"/api/ordini/{numero}/Confermato")
    assert riuscita(6)
