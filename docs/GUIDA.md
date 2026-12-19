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
