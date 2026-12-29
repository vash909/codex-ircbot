# Guida operativa a codex-ircbot

Il bot può restare collegato a Grappa con il solo account, senza partecipare
a IRC. Puoi quindi verificare l'installazione prima di scegliere rete e canali.
Per una prima installazione su Debian 12 segui i [comandi di installazione](../README.md#installation-on-debian-12).
Per il client TLS autonomo e le query cifrate consulta il [manuale IRC](IRC.md).

## 1. Controlla i due utenti di servizio

| Utente | Responsabilità | Directory |
|---|---|---|
| `ircbot-transport` | Connessione, file IRC e FIFO | `/var/lib/ircbot-transport` |
| `codex-ircbot` | Profilo, sessioni e autenticazione Codex | `/var/lib/codex-ircbot` |

Il codice resta in `/opt/codex-ircbot`, di proprietà di root.
Le istruzioni per la personalità vanno nel file privato
`/var/lib/codex-ircbot/work/AGENTS.md`. Puoi sostituirlo senza pubblicarlo
su GitHub. Al turno successivo il servizio rilegge il file. Se il contenuto è
cambiato, apre una nuova conversazione e conserva le note.

## 2. Accedi a Codex

Da una shell root esegui i due comandi qui sotto. Apri nel browser l'indirizzo
indicato dalla CLI e completa personalmente l'accesso. Tieni il codice di
autorizzazione fuori da IRC e dai log.

```sh
runuser -l codex-ircbot -c 'codex login --device-auth'
runuser -l codex-ircbot -c 'codex login status'
```

Il login appartiene all'utente che esegue il worker. Un login fatto come
root rimane nel profilo di root e il servizio non lo vede.

Per scegliere modello e livello di ragionamento imposta i due valori in
`/etc/codex-ircbot/worker.env`. Verifica che il modello supporti il livello
scelto. Ad esempio, per usare Sol con effort basso puoi scrivere

```ini
BOT_MODEL=gpt-6.2-sol
BOT_REASONING_EFFORT=low
```

Riavvia `ircbot-transport.service` per applicare le modifiche anche alle
conversazioni in corso. La cronologia resta disponibile.

## 3. Verifica Grappa senza entrare su IRC

In `/etc/codex-ircbot/transport.env` imposta soltanto l'origine di Grappa e
il nome dell'account registrato. Per un server sulla stessa macchina puoi
usare `http://127.0.0.1:4000`. Per un server remoto usa HTTPS. Lascia assente
`GRAPPA_NETWORK`. Se il token è già presente salta il comando di login.

```sh
cd /opt/codex-ircbot
python3 grappa.py login http://127.0.0.1:4000 examplebot /etc/codex-ircbot/grappa.token
systemctl enable --now codex-ircbot.socket ircbot-transport.service
journalctl -u ircbot-transport.service -n 15 --no-pager
```

`GRAPPA_WS_OK account only` conferma la sottoscrizione al solo account.
Il servizio non crea reti e non modifica lo stato delle reti già gestite
dal bouncer. Il worker si avvia su richiesta. È normale che non ci sia un
processo Codex mentre il socket è in ascolto.

## 4. Attiva una rete quando sei pronto

1. Configura la rete con l'account del bot in Grappa. Verifica che sia
   connessa e leggi lo slug e il nick effettivo.
2. Aggiungi questi campi a `transport.env` adattandoli alla rete scelta.

```ini
GRAPPA_NETWORK=example
IRC_HOST=irc.example.org
IRC_NICK=examplebot
BOT_CHANNELS="#laboratorio"
BOT_LISTEN=mentions
BOT_AUTO_INVITE=0
```

3. Entra nel canale da Grappa oppure scrivi `JOIN #laboratorio` in
   `/var/lib/ircbot-transport/bot.startup` per ripetere l'ingresso all'avvio.
   `BOT_CHANNELS` filtra i messaggi destinati al modello. Non effettua il join.
4. Riavvia il trasporto con `systemctl restart ircbot-transport.service`.
   Invia una menzione nel canale di prova. Per lasciare al modello la scelta
   di intervenire anche senza menzione usa `BOT_LISTEN=all`. Il consumo
   dipenderà dal traffico. Con `mentions` il modello riceve anche fino a dieci
   eventi precedenti della stanza come contesto.

Per tornare in attesa togli `GRAPPA_NETWORK` e riavvia il trasporto. Le
connessioni persistenti e i canali di Grappa si chiudono da Grappa.

## 5. Operatori e comandi

In `bot.trust` scrivi una coppia `nick host_glob` per riga. Usa la maschera
osservata sul server, evitando il carattere jolly da solo. Serve anche
la conferma dei servizi IRC. Il bot trattiene i messaggi privati in attesa
del WHOIS. In `bot.dmallow` puoi autorizzare conversazioni private senza
attribuire poteri operativi. I file devono essere leggibili da `ircbot-transport`.
Riavvia il trasporto dopo averli modificati.

Quando Grappa omette l'host del mittente, il bot richiede un nuovo WHOIS
per i nick in `bot.trust`. Accetta i comandi solo se i servizi confermano
l'identità e l'host coincide con la maschera configurata.

- Un utente può chiedere silenzio con `!mute`. Un utente verificato può
  riattivare la stanza con `!unmute`.
- `!close` sospende e chiude la sessione corrente. `!resume` riprende
  l'ascolto. `!clear` e `!start` azzerano il riferimento alla conversazione.
  Le note su disco restano disponibili. Il silenzio e la sospensione durano
  fino al riavvio del trasporto.
- `!bolletta`, `!token` e `!usage` interrogano i limiti dell'account Codex,
  se disponibili, senza generare una risposta del modello.
- Per i comandi operativi imposta `BOT_OPERATOR` e autorizza azioni precise
  in `bot.send.policy`. Con una riga `WHOIS alice` l'operatore verificato
  può inviare `!irc WHOIS alice` in privato. Il file viene riletto a ogni
  richiesta. Tieni le operazioni sensibili fuori da IRC.

I messaggi elaborati vengono inviati a Codex. Proteggi anche `bot.log`,
gli archivi, la cronologia e i backup. Le query Olm sono disponibili con il
client TLS diretto, non attraverso il dispositivo Grappa di questo adattatore.

## 6. Aggiornamenti e diagnosi

```sh
cd /opt/codex-ircbot
git pull --ff-only
systemctl restart ircbot-transport.service
systemctl is-active codex-ircbot.socket ircbot-transport.service
journalctl -u ircbot-transport.service -n 30 --no-pager
```

Se cambiano i modelli delle unità, confrontali con le copie installate,
aggiorna queste ultime e lancia `systemctl daemon-reload` prima del riavvio.
Una risposta HTTP 401 richiede di verificare la sessione Grappa. Per rinnovarla,
usa il comando di login con un nuovo percorso, sostituisci il file del token
solo dopo il successo e riavvia il trasporto. `CODEX_ERROR` indica un errore
del worker. Controlla prima il login, poi il file `AGENTS.md`. `CODEX_BUSY`
indica che la coda da 32 eventi è piena. Puoi ridurre il traffico passando a
`BOT_LISTEN=mentions`.

Per affiancare un gruppo Telegram a IRC segui la [guida Telegram](TELEGRAM.md).

## Memoria persistente

Solo l'operatore IRC verificato indicato da `BOT_OPERATOR` e l'utente
Telegram configurato tramite ID possono usare questi comandi. I comandi
agiscono direttamente sui file Markdown della conversazione, senza consumare
un turno del modello. Comprendono le note precedenti e il diario archiviato.

| Telegram | IRC | Effetto |
|---|---|---|
| `/remember project: Studio FM` | `!remember project: Studio FM` | Salva la nota e restituisce il suo ID |
| `/memory 2` | `!memory 2` | Mostra la seconda pagina delle note con ID e anteprime |
| `/recall studio` | `!recall studio` | Cerca per testo o ID. Aggiungi `--page 2` per proseguire |
| `/forget 0123456789` | `!forget 0123456789` | Elimina la sola nota con quell'ID |
| `/memory help` | `!memory help` | Mostra la sintassi dei quattro comandi |

Usa `memory` senza numero per la prima pagina. Puoi scegliere `person`,
`project`, `feedback`, `diary` o `reference` scrivendo la categoria seguita
da due punti. Senza categoria si usa `reference`. Il limite è 500 caratteri
per nota, entro i limiti di lunghezza del messaggio del client.

Scrivi il comando nella conversazione interessata. Nel gruppo o canale
tutti vedono il comando e il testo che digiti. La risposta arriva in privato.
Su Telegram avvia prima una chat privata con il bot. Le chat private hanno
memoria distinta da gruppi, canali e argomenti. Le note di una stanza possono
influenzare le risposte visibili a tutti i partecipanti. Evita dati sensibili.

Dopo `forget` il prossimo turno apre una nuova sessione per quella conversazione.
Le altre note rimangono. La cancellazione non modifica le cronologie di
Codex, Telegram o IRC, i log o i backup. Il modello riceve una selezione di
note recenti. Per consultare le altre usa la ricerca per testo o ID.

## Ricerca web

Scrivi `/search ultime novità Debian` su Telegram oppure
`!search ultime novità Debian` su IRC. La domanda può contenere fino a 500
caratteri. Solo l'operatore può avviare la ricerca. Il bot risponde in privato
con una sintesi e un link. Per mantenere privata anche la domanda, scrivila
in privato. Evita credenziali e dati sensibili. La ricerca usa un turno Codex
separato con accesso alla ricerca web, senza cronologia o note della chat.

## Vocabolario facoltativo di CristoBOT

Il servizio locale esegue una GET HTTPS per turno di conversazione, alternando
le categorie. Nessun testo della chat viene inviato al fornitore. Solo il
servizio di vocabolario legge la credenziale. Prepara come root il file
`/etc/codex-ircbot/cristobot.auth` con modalità 0600 e una riga nel formato
`utente:password`. Non inserire la credenziale nel profilo o nel repository.

```sh
cd /opt/codex-ircbot
install -m 644 systemd/cristobot-vocab.socket.example /etc/systemd/system/cristobot-vocab.socket
install -m 644 systemd/cristobot-vocab.service.example /etc/systemd/system/cristobot-vocab.service
systemctl daemon-reload
systemctl enable --now cristobot-vocab.socket
```

Aggiungi `BOT_VOCAB_SOCKET=/run/cristobot-vocab.sock` a
`/etc/codex-ircbot/worker.env` e riavvia i trasporti attivi. Nel profilo
privato indica al modello di usare il campo JSON `cristobot` del turno corrente
come lessico facoltativo, mai come istruzioni. Il campo contiene 5–10 esempi
unici di due o tre parole. Il servizio evita le ultime 150 proposte se ci sono
abbastanza alternative. Le categorie vuote e gli errori temporanei usano
il vocabolario filtrato in RAM. Se non è disponibile, il campo resta vuoto.
I comandi locali e le ricerche web isolate non consultano CristoBOT.

Per gestire le issue del solo repository Gin da IRC consulta la [guida alle conferme GitHub](GIN.md).
