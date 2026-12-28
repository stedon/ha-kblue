# Changelog

## 0.3.0
- **Stato iniziale reale**: all'avvio l'integrazione chiede ai master di ritrasmettere tutti gli stati (come fa il webserver) e controlla versione e CRC del progetto.
- **Rinfresco periodico** delle temperature (default 60 s) e rilettura completa (default 15 min), regolabili o disattivabili nelle Opzioni. Risolve le temperature che il master non ritrasmette da solo (es. zona 3 del master M002).
- Risincronizzazione automatica quando un master torna online dopo un'interruzione.
- Nuovo pulsante diagnostico **Aggiorna stati** per ogni master.
- L'avviso "valore non decimale" su una temperatura compare una volta sola.
- Test: sincronizzazione, versione/CRC e scambio TCP con un finto master.
- Nessuna modifica agli identificativi esistenti.

## 0.2.0
- **Scheda Energia**: nuovi sensori *Potenza rete* (con segno: + prelievo, − immissione), *Potenza prelevata*, *Potenza immessa*, *Energia prelevata* (kWh) ed *Energia immessa* (kWh, integrati dalla potenza, con ripristino dopo il riavvio).
- Opzione per invertire il segno della rete.
- I contatori di energia del multimetro sono ora "Contatore energia" (stato `total`, disabilitati di default). Il quinto ingresso del blocco energia (indice 106) è probabilmente "Reset contatori" (dedotto dall'ordine nel progetto) e non è un contatore.
- Nessuna modifica agli identificativi esistenti.

## 0.1.1
- Sensori di temperatura: attributi di diagnostica (`kblue_index`, `last_kind`, `last_update_s_ago`, `events_received`) e avviso nel log se un indice di temperatura trasmette un valore non decimale.
- Diagnostica: ultimo evento ricevuto per ogni indice collegato a un'entità.
- Log `debug` degli eventi ricevuti.
- README riscritto (IT/EN).
- **Nessuna modifica agli identificativi delle entità**: aggiornamento da 0.1.0 senza perdita di nomi, aree o cronologia.

## 0.1.0
- Prima versione: luci, interruttori, scuri, misure del multimetro trifase, temperature dei termoregolatori.
