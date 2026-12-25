# Telegram su Debian 12

Il servizio usa il login, il modello e il file privato `AGENTS.md` del
[worker Codex](../README.md). Usa un socket dedicato e separa le conversazioni
per gruppo, argomento e chat privata. IRC può rimanere attivo.

## Configurazione

Crea un bot con [BotFather](https://t.me/BotFather), aggiungilo al gruppo e
verifica gli ID numerici di bot, operatore e gruppo tramite la
[Bot API](https://core.telegram.org/bots/api). Verifica l'identità
dell'operatore con un codice casuale in privato e controlla che lo stesso
`from.id` abbia inviato il comando di abbinamento nel gruppo previsto.
L'abbinamento è un passaggio di installazione manuale. Il servizio ignora
`/pair` e impedisce nuove registrazioni dalla chat.

Proteggi i file in `/etc/codex-ircbot` con proprietario root e modalità 0600.
In `telegram.token` salva solo il token. In `telegram.json` inserisci gli ID
numerici sostituendo questi valori di esempio.

```json
{"bot": 123456789, "operator": 987654321, "groups": [-1001234567890, -1001234567891]}
```

Inserisci in `groups` solo gli ID dei gruppi autorizzati. Per le installazioni
precedenti resta valido `group` con un solo ID. Se usi `groups`, includi anche
il gruppo precedente se vuoi mantenerlo. Ogni gruppo ha memoria e contesto
separati. Riavvia `telegram-transport.service` dopo ogni modifica.

Per ricevere il contesto della stanza e le menzioni nel testo, disattiva
[Group Privacy](https://core.telegram.org/bots/features#privacy-mode) e
aggiungi di nuovo il bot. Avvisa il gruppo che fino a dieci messaggi di testo
precedenti possono accompagnare ogni richiesta a Codex. Il servizio usa
long polling IPv4. Richiede un token senza webhook e senza altri lettori
di `getUpdates`. Non occorrono porte in ingresso.

## Installazione come root

Completa prima la configurazione del worker IRC. Poi esegui

```sh
cd /opt/codex-ircbot
id telegram-transport >/dev/null 2>&1 || useradd --system --user-group --home-dir /var/lib/telegram-transport --shell /usr/sbin/nologin telegram-transport
install -m 644 systemd/codex-telegram.socket.example /etc/systemd/system/codex-telegram.socket
install -m 644 systemd/telegram-transport.service.example /etc/systemd/system/telegram-transport.service
install -m 644 systemd/codex-ircbot@.service.example /etc/systemd/system/codex-telegram@.service
install -d /etc/systemd/system/codex-telegram@.service.d
printf '%s\n' '[Service]' 'Environment=BOT_PLATFORM=telegram' > /etc/systemd/system/codex-telegram@.service.d/platform.conf
systemctl daemon-reload
systemctl enable --now codex-telegram.socket telegram-transport.service
journalctl -u telegram-transport.service -n 10 --no-pager
```

## Uso

Menziona il bot con `@username` o rispondi a un suo messaggio. In privato
solo l'operatore può conversare con il bot. Il servizio ignora altri gruppi,
mittenti anonimi, bot, inoltri e allegati. Per valutare ogni messaggio di
testo imposta `Environment=TG_LISTEN=all` in un override systemd del trasporto.
Questo aumenta il consumo di Codex.

L'operatore può usare `/mute`, `/unmute`, `/close`, `/resume`, `/clear`,
`/start` e `/usage`. Funziona anche il prefisso `!` se Telegram consegna il
messaggio. Il silenzio e la pausa si azzerano al riavvio. I comandi per
consultare il consumo rispondono nella chat di origine. Per mantenerlo
privato, invia `/usage` in privato. Non sono disponibili comandi IRC.

Dopo una modifica a token, ID o configurazione del worker riavvia
`telegram-transport.service`. Il cursore in `/var/lib/telegram-transport`
evita di ripetere le risposte. Il bot scarta i messaggi più vecchi di due
minuti e non ritenta i turni falliti.

Per gestire le note con i comandi riservati all’operatore consulta [Memoria persistente](GUIDA.md#memoria-persistente).
