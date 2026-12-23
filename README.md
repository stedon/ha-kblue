# Kblue ETHome per Home Assistant

Controllo **diretto** dei master Kblue (ETH-MY88), senza passare dal webserver ETH-WEB.
Richiede Home Assistant **2026.12** o successivo. Stato: `0.1.0`, sperimentale.

## Cosa gestisce (v1)
| Funzione | Entita' | Note |
|---|---|---|
| Luci (rele' "Luce…") | `light` | on/off |
| Altri rele' | `switch` | tipo modificabile dalle opzioni |
| Scuri / tapparelle | `cover` | apri / chiudi / stop; **nessuna posizione** (impulsi da 1 s), stato dedotto con un tempo di corsa configurabile |
| Multimetro trifase | `sensor` | tensione, corrente, potenza per fase; energia (non verificata) disabilitata di default |
| Temperature termoregolatori | `sensor` | solo lettura |
| Termostati (comandi), allarmi, dimmer, RGB | — | versione 2 |

## Protocollo (da catture di rete)
* **Comandi**: TCP `master:11000`, ASCII `VW<n>=<v>`, risposta `0x06`. Luci `0/1`; scuri `1`=chiudi `2`=apri `3`=stop.
* **Stati/misure**: UDP **broadcast** porta 9000, solo al cambio di valore (+ heartbeat con versione firmware e CRC del progetto).

## Installazione
HACS → repository personalizzato → categoria *Integration*, oppure copia `custom_components/kblue` in `config/custom_components/`. Riavvia, poi *Impostazioni → Dispositivi e servizi → Aggiungi → Kblue ETHome*.

## Configurazione del progetto: un solo file
L'integrazione legge **`cns02.dat`** (ETHstudio: `Designer/Default/resource/cns02.dat`). E' il file JSON che il Designer carica sul webserver e contiene gia' master, oggetti, variabili di comando e indici di stato. Due modi:
1. **Download dal webserver (FTP)**: inserisci l'IP dell'ETH-WEB (ultimo utilizzo del webserver; utente/password solo se richiesti). *Percorso predefinito `/resource/cns02.dat`, da confermare sul campo.*
2. **Caricamento manuale** del file.

Dopo una modifica del progetto in ETHstudio: menu ⋮ dell'integrazione → **Riconfigura**. Le entita' sono identificate dall'id oggetto del progetto (`ixo`), quindi nomi, aree, cronologia e rinomine restano.
Se un master segnala un CRC diverso da quello importato compare un avviso (*Repairs*) che invita a risincronizzare.

## Perche' non `obc01.dat` / `etp01.dat`
* sono file *sorgente* del Designer (formato testo `HE0`, versionato, a tratti binario/compresso: es. `obc02.dat`);
* non contengono gli indici di comando/stato compilati: bisognerebbe ricostruirli replicando il compilatore;
* sono molti e voluminosi (centinaia di KB), il formato cambia con la versione di ETHstudio.

`cns02.dat` e' l'output compilato: un file, JSON, gia' coerente con cio' che il webserver usa. Nomi mancanti (alcuni oggetti non hanno nome in `cns02.dat`) si danno dalle opzioni.

## Nomi
* Nome predefinito = nome del progetto con le maiuscole separate (`LuceCamera5` → *Luce Camera 5*, disattivabile).
* **Opzioni → Rinomina oggetti**: nome, tipo (luce/interruttore) e tempo di corsa per scuro; nome vuoto = ripristina quello del progetto. Oggetti senza nome ricevono un nome generico (`Scuro 100/245`) da sostituire.
* In piu' l'interfaccia di Home Assistant permette di rinominare entita' e `entity_id` (resta valida alla risincronizzazione).

## Stato e VLAN (importante)
I master annunciano gli stati con **broadcast UDP**, che non attraversano le VLAN. Senza ritorno i comandi funzionano ma lo stato e' *assunto* (ripristinato dall'ultimo valore noto). Soluzioni, dalla piu' semplice:
1. **Interfaccia VLAN su Home Assistant OS** (Impostazioni → Sistema → Rete → VLAN) con un IP nella VLAN dei master: i broadcast arrivano senza altro.
2. **Relay UDP sul router/firewall** (es. `udp-broadcast-relay-ng`, pfSense *udpbroadcastrelay*, OpenWrt) dalla porta 9000 della VLAN master a HA. L'integrazione riconosce il master dall'indirizzo nel *payload*, quindi funziona anche se il relay cambia l'IP sorgente.
3. Nessuna delle due: solo stato assunto.
Quando arrivano heartbeat l'entita' passa da stato assunto a reale; se spariscono per piu' del timeout (opzioni) diventa *non disponibile*.

## Sicurezza
La porta 11000 non ha autenticazione (nelle catture). Tieni i master in una rete isolata e consenti verso di essi solo Home Assistant.

## Sviluppo e test
`python tests/test_core.py` esegue test su frame reali (senza Home Assistant). La diagnostica dell'integrazione elenca gli indici UDP ricevuti ma non associati a entita': utile per progetti diversi.

## Limiti noti
* Stati iniziali sconosciuti finche' non cambiano (nessun comando di lettura noto): si usa il ripristino dell'ultimo stato.
* Sensori dei multimetri: riconosciuti da una serie di 9+ ingressi I32 consecutivi (ordine del modello ETH); verificare su impianti diversi. Energia da validare.
* Il codice Home Assistant non e' stato eseguito in un'istanza reale; protocollo e lettura progetto sono testati.
