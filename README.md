<div align="center">

# Kblue ETHome per Home Assistant

**Controlla l'impianto domotico Kblue direttamente dai master, senza passare dal webserver ETH-WEB.**

[![HACS](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz)
![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.12%2B-41BDF5)
![IoT class](https://img.shields.io/badge/IoT%20class-local%20push-green)
![Version](https://img.shields.io/badge/version-0.2.0-blue)

[English](README.en.md) · Italiano

</div>

> ⚠️ **Progetto non ufficiale**, non affiliato a Kblue srl. Il protocollo è stato ricavato per analisi del traffico di rete sul proprio impianto. Usalo a tuo rischio e tieni i master in una rete protetta.

## Perché
Il webserver ETH-WEB è comodo ma è un anello in più: un singolo punto di guasto, latenza aggiuntiva e nessuna integrazione nativa con Home Assistant. Questa integrazione parla **direttamente con i master ETH-MY88**, in locale, in push, senza cloud.

```mermaid
flowchart LR
    HA[Home Assistant] -- "TCP 11000 · comandi (VW n = v)" --> M1[Master M001]
    HA -- "TCP 11000" --> M2[Master M002]
    M1 -. "UDP broadcast 9000 · stati e misure" .-> HA
    M2 -. "UDP broadcast 9000" .-> HA
    WS[ETH-WEB] -.->|non necessario a regime| M1
```

## Cosa gestisce

| Funzione | Entità | Stato |
|---|---|---|
| Luci | `light` | ✅ verificato |
| Altri relè | `switch` | ✅ |
| Scuri / tapparelle | `cover` (apri · chiudi · stop) | ✅ verificato · senza posizione* |
| Tensione, corrente, potenza (multimetro trifase) | `sensor` | ✅ |
| Potenza di rete e **energia prelevata / immessa (kWh)** | `sensor` | ✅ pronti per la scheda Energia (integrata dalla potenza) |
| Contatori di energia del multimetro (L1/L2/L3/totale) | `sensor` | 🧪 disabilitati di default, da validare |
| Temperature dei termoregolatori | `sensor` | ✅ sola lettura, rinfrescate periodicamente |
| Rilettura forzata degli stati | `button` (per master) | ✅ |
| Termostati (setpoint, modalità, on/off) | `climate` | 🛠 versione 2 |
| Dimmer, RGB, allarmi, scenari | — | non ancora |

\* il master dà solo un impulso da 1 s: la posizione non è nota. Lo stato (aperto/chiuso/in movimento) è dedotto da un tempo di corsa configurabile per ogni scuro.

## Installazione

**HACS** → ⋮ → *Repository personalizzati* → URL di questo repository, categoria *Integrazione* → installa → riavvia Home Assistant.
**Manuale**: copia `custom_components/kblue` in `config/custom_components/` e riavvia.

Poi *Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Kblue ETHome*.

## Configurazione: un solo file

L'integrazione impara il tuo impianto leggendo **`cns02.dat`** (cartella `Designer/Default/resource/` del progetto ETHstudio): è il file compilato che il Designer carica sul webserver, con master, oggetti, comandi e indici di stato.

1. **Carica il file** (consigliato), oppure
2. **scaricalo dal webserver via FTP** (percorso predefinito `/resource/cns02.dat`, da confermare sul tuo impianto).

Nessuna mappatura manuale. Non servono `obc01.dat` / `etp01.dat`: sono sorgenti del Designer, non contengono gli indici compilati.

> 🔒 `cns02.dat` può contenere credenziali (es. MQTT). **Non pubblicarlo** in issue o repository. L'integrazione ne salva solo il necessario.

### Se cambi la programmazione dell'impianto
1. Ricompila in ETHstudio e prendi il nuovo `cns02.dat`.
2. Integrazione → ⋮ → **Riconfigura** → carica il nuovo file.

Le entità sono identificate dall'**id oggetto del progetto**, non dal nome: **nomi, aree, entity_id e cronologia restano**. Compaiono le nuove entità e quelle eliminate dal progetto risultano non più disponibili.
Se un master segnala un progetto diverso da quello importato, Home Assistant mostra un avviso (*Riparazioni*).

## Scheda Energia di Home Assistant
Se nel progetto c'è il multimetro trifase, l'integrazione crea già i sensori giusti (sul dispositivo del master che lo ospita):

| Sensore | Unità | Uso nella scheda Energia |
|---|---|---|
| **Energia prelevata** | kWh, `total_increasing` | *Consumo dalla rete* |
| **Energia immessa** | kWh, `total_increasing` | *Restituzione alla rete* |
| Potenza rete | W, con segno (**+ prelievo · − immissione**) | *Potenza di rete* (opzionale) |
| Potenza prelevata / immessa | W, sempre ≥ 0 | grafici e automazioni |
| Tensione, corrente, potenza per fase | V · A · W | monitoraggio |

Configurazione: *Impostazioni → Dashboard → Energia → Rete elettrica → Aggiungi consumo* e scegli *Energia prelevata*; poi *Aggiungi restituzione* → *Energia immessa*.

**Come sono calcolate.** Potenza rete = somma delle tre fasi (positivo = prelievo, negativo = immissione fotovoltaica; il segno si inverte da *Opzioni → Impostazioni generali*). Le energie sono l'**integrale nel tempo** della potenza (valore mantenuto fino alla variazione successiva), con totali ripristinati ai riavvii. Non si integra quando il master non è raggiungibile, così non si inventa energia.
Limiti: durante un riavvio di Home Assistant l'energia non si accumula; la precisione dipende dalla frequenza delle misure del master (decine di secondi al massimo). I **contatori hardware** del multimetro (indici dell'energia L1/L2/L3/totale, unità 100 Wh) sono esposti come sensori *Contatore energia* ma **disattivati**, perché non ne è ancora verificata la trasmissione né se siano con segno: abilitali per provarli. La produzione fotovoltaica *totale* non è disponibile da questo multimetro (misura il punto di scambio con la rete).

## Nomi e personalizzazione
- Nome predefinito: quello del progetto, con le maiuscole separate (`LuceCamera5` → *Luce Camera 5*).
- **Opzioni → Rinomina oggetti**: nome, tipo (luce/interruttore) e tempo di corsa per scuro. Nome vuoto = ripristina quello del progetto. Gli oggetti senza nome ricevono un nome generico (`Scuro 100/245`) da sostituire.
- Puoi anche rinominare entità, `entity_id` e assegnare le aree dalla normale interfaccia di Home Assistant: la scelta **resiste ad aggiornamenti e risincronizzazioni**.

## Aggiornare l'integrazione senza perdere nulla
Sostituisci i file (o aggiorna da HACS) e riavvia. **Non rimuovere e riaggiungere** l'integrazione. Nomi, aree, entity_id, dashboard e storico restano, perché gli identificativi delle entità non cambiano tra le versioni. Se una versione futura dovesse cambiarli, includerà una migrazione automatica e lo indicherà nel [changelog](CHANGELOG.md).
Unico caso da ricordare: cambiare il *tipo* di un relè (luce ⇄ interruttore) crea una nuova entità nell'altra piattaforma.

## Stato in tempo reale e VLAN
I master annunciano gli stati con **broadcast UDP** (porta 9000), che non attraversano le VLAN. Senza ritorno i comandi funzionano ma lo stato è *assunto* (ripristinato dall'ultimo valore noto). Soluzioni:

1. **Interfaccia VLAN su Home Assistant OS** (*Sistema → Rete*) con un IP nella VLAN dei master. È la più semplice.
2. **Relay UDP** sul router/firewall (`udp-broadcast-relay-ng`, pfSense, OpenWrt…) dalla porta 9000. Il master è riconosciuto dall'indirizzo nel *payload*, quindi funziona anche se il relay riscrive l'IP sorgente.

## Stato iniziale e rinfresco
All'avvio (e quando un master torna online dopo un riavvio o un'interruzione) l'integrazione chiede ai master di ritrasmettere **tutti gli stati**, come fa il webserver: luci, scuri e temperature partono con il valore reale, non con quello "assunto". Alcuni sensori, come certe temperature, non vengono ritrasmessi dal master se non cambiano: per questo ogni **60 s** le temperature vengono richieste di nuovo, e ogni **15 min** si rilegge tutto. Entrambi gli intervalli si regolano (o si disattivano con `0`) in *Opzioni → Impostazioni generali*. Il pulsante **Aggiorna stati** di ogni master (categoria diagnostica) forza la rilettura subito.

Serve il ritorno UDP (vedi sopra): senza, la risposta dei master non arriva a Home Assistant.

Con i broadcast attivi lo stato diventa reale; se i messaggi spariscono oltre il timeout (Opzioni) le entità passano a *non disponibili*.

## Risoluzione problemi
| Sintomo | Cosa controllare |
|---|---|
| Stato luci/scuri sempre "assunto" | Non arrivano i broadcast UDP 9000 (vedi VLAN sopra). |
| Una temperatura ferma | Controlla che arrivino i broadcast UDP (il rinfresco periodico ne ha bisogno) e l'intervallo *Rinfresco temperature* nelle Opzioni (non deve essere 0). Attributi del sensore: `last_update_s_ago`, `events_received`. Attiva il log `debug` per `custom_components.kblue`. |
| Comandi senza effetto | Raggiungibilità TCP 11000 del master; il master deve rispondere con ACK (errore nel log altrimenti). |
| Indici sconosciuti / progetto diverso dal mio | Scarica la **diagnostica** dell'integrazione: elenca gli eventi UDP non collegati ad alcuna entità. |

## Come funziona (protocollo)
* **Comandi**: TCP `master:11000`, testo `VW<n>=<v>`, risposta `0x06`. Luci `0/1` · scuri `1` chiudi, `2` apri, `3` stop.
* **Stati/misure**: UDP broadcast `:9000`, record da 7 byte `[tipo][indice LE16][valore LE32]`, solo alla variazione + heartbeat con versione firmware e CRC del progetto.
* Misure del multimetro: indici tensione/corrente [mA]/potenza per fase, riconosciuti da una serie di ≥ 9 ingressi I32 consecutivi nell'ordine del modello ETH.

Dettagli ed esempi di frame: `tests/test_core.py`.

## Limiti noti
- Senza ritorno UDP (VLAN) la lettura iniziale non è possibile: si usa il ripristino dell'ultimo stato.
- Alcune funzioni dell'impianto restano a carico del webserver, ad esempio il rinnovo periodico del *controllo carichi*: se lo usi, tieni acceso il webserver.
- Porta 11000 senza autenticazione (lato Kblue): isola i master.
- Verificato su un solo impianto (2 master). Il riconoscimento del multimetro e dei nomi potrebbe richiedere adattamenti su progetti diversi.

## Roadmap
- [ ] Termostati: `climate` (setpoint, modalità, stagione) — serve decodificare le tabelle `CR/CW`
- [x] Energia prelevata/immessa (integrata) per la scheda Energia
- [ ] Energia da contatori hardware (da validare con una cattura lunga)
- [x] Lettura iniziale e periodica dello stato
- [ ] Pacchetto PyPI separato per il protocollo
- [ ] Dimmer, RGB, scenari

## Licenza
Da definire dal proprietario del repository (es. MIT).
