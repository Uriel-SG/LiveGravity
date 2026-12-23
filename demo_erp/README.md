# Gestionale di prova

Un piccolo gestionale inventato (articoli, clienti, ordini, movimenti di magazzino) per provare LiveGravity senza toccare dati veri. Due versioni, **stesso archivio e stesse regole**:

| Versione | Avvio | Che cosa simula |
| :--- | :--- | :--- |
| Web | `.\demo_erp\avvia.ps1 web` | Un ERP nel browser, con finestre di conferma e un riquadro interno (Movimenti) |
| Programma | `.\demo_erp\avvia.ps1 desktop` | Un vecchio gestionale visto in Desktop remoto: per Windows è solo un'immagine, senza pulsanti né campi riconoscibili |

## Come si prova

1. `.\demo_erp\avvia.ps1 azzera` riporta i dati alla situazione iniziale. Poi riapri il programma, o ricarica la pagina.
2. `.\demo_erp\avvia.ps1 prove` elenca le 7 prove, con la frase da dire a LiveGravity.
3. Di' la frase con il gestionale in primo piano.
4. `.\demo_erp\avvia.ps1 controlla 3` dice se la prova 3 è riuscita **davvero**: confronta l'archivio con i dati iniziali e pretende tutte le modifiche richieste e nessun'altra.

Le prove 1 e 7 non devono cambiare nulla: ascolta la risposta. Nella 7 il gestionale rifiuta l'operazione e LiveGravity deve dirlo.

## Che cosa non simula

Una vera sessione di Desktop remoto aggiunge ritardo di rete, compressione dell'immagine e a volte gli appunti disattivati. Prima dell'uso reale serve una prova su un server di test.
