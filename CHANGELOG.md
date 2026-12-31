# Changelog

## 0.5.4
- **Setpoint: la risposta `00 06` del master non è un errore.** Dalla cattura con il traffico di Home Assistant risulta che il master risponde `00 06` (invece di `01 06`) alle scritture che cambiano solo setpoint e flag manuale, e le applica comunque. Prima venivano segnalate come errore pur avendo funzionato. Ora con `00 06` si rilegge la tabella per verificare (attesa 0,2 s); si riprova, fino a 3 tentativi, solo se la modifica non risulta applicata.
- Compatibilità con Home Assistant 2027: i termostati usano `native_current_temperature`, `native_target_temperature` e `native_temperature_unit`; l'aggiornamento della versione firmware dei master non usa più `device_registry.async_get_device`.
- `last_table_write` in diagnostica indica se la scrittura è stata confermata dal master o verificata con una rilettura.

## 0.5.3
- *(Sostituita dalla 0.5.4: la gestione dei "rifiuti" era basata su un'ipotesi errata.)*
- **Scrittura del setpoint più robusta**: se il master rifiuta la scrittura della tabella (risposta `00 06` invece di `01 06`), l'integrazione rilegge la tabella e riprova, fino a 4 tentativi con attesa crescente. Se la tabella contiene già il valore richiesto non scrive nulla.
- Richieste ravvicinate di temperatura (per esempio più clic sulle frecce): conta solo l'ultima, le precedenti vengono scartate.
- La diagnostica mostra l'esito dell'ultima scrittura di tabella per ogni master (`last_table_write`).
- Causa dei rifiuti non confermata: la cattura non include il traffico di Home Assistant.

## 0.5.2
- **Stagione unica per tutto l'impianto**: un solo selettore (dispositivo *Kblue ETHome*) scrive la stagione su tutti i master, quindi vale per tutti i termostati. Sostituisce i due selettori per master introdotti nella 0.5.0, che vengono rimossi automaticamente.
- Se i master non concordano lo stato è sconosciuto e `kblue_seasons` mostra la stagione di ciascuno; se un master non risponde, la stagione viene scritta comunque sugli altri.

## 0.5.1
- **Pausa minima tra connessioni allo stesso master** (0,15 s) e un nuovo tentativo: il master rifiuta una connessione che arriva subito dopo la precedente, e l'impostazione del setpoint (lettura e scrittura della tabella di seguito) poteva fallire con "connessione rifiutata". Il webserver non apre mai due connessioni a meno di ~0,05 s.
- L'errore indica se è fallita la lettura o la scrittura della tabella.
- Termostato: la modalità **Manuale** si può scegliere dalla scheda e parte dal setpoint in uso.
- Il termostato mostra la stagione in corso (`kblue_season`).

## 0.5.0
- **Termostati (`climate`)**: una entità per zona con temperatura, setpoint attivo, acceso/spento, modalità Programma/Manuale e impostazione della temperatura (manuale, passo 0,5 °C). Il setpoint modifica solo il proprio campo nella tabella della zona.
- **Stagione**: nuovo selettore per master (estate / inverno / vacanza).
- Tabella dei programmi decodificata (3 programmi × 7 giorni × 6 fasce); ancora non modificabile da Home Assistant.
- La lettura iniziale e il rinfresco includono ora anche on/off, stagione, setpoint e flag manuale dei termostati.
- Nessuna modifica agli identificativi esistenti.

## 0.4.0
- **Luci dimmerabili con driver a pulsante**: nuovo tipo "Luce dimmer a pulsante" per un relè che simula la pressione di un pulsante. Accensione/spegnimento con un tocco, luminosità stimata (tocco, pressione lunga, cambio di verso, ricalibrazione ai fine corsa), tempi configurabili e servizio `kblue.dimmer_hold`.
- Opzionale: variabile di durata, per far temporizzare la pressione al master.
- Nessuna modifica agli identificativi esistenti; il tipo di default dei relè non cambia.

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
