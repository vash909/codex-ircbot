# Gin da IRC

L'integrazione è facoltativa e limitata a `vash909/gin`. Solo l'operatore
IRC verificato può attivarla. In `#gin` il bot risponde in canale alle richieste
di lettura del repository pubblico (issue, commit, etichette e sintesi dei file). Puoi scrivere
`saltmanbot leggi le issue`. Le altre risposte, comprese bozze, conferme
ed errori, arrivano in privato. Ogni risposta occupa una sola riga. Telegram non ha accesso.

## Uso

Scrivi in privato `!gin apri una issue per la mancata riconnessione dopo un timeout`
oppure in canale `saltmanbot: apri una issue su Gin per la mancata riconnessione`.
Per richiedere esplicitamente il contesto recente scrivi
`!gin prepara una issue da questa discussione`. Controlla cosa rendi pubblico.

| Richiesta | Risultato |
|---|---|
| `!gin list` | Fino a quattro issue aperte recenti |
| `!gin find reconnect` | Ricerca per parole nelle issue |
| `!gin issue 42` | Stato, titolo e link |
| `!gin commits` | Ultimi tre commit |
| `!gin file README.md` | Sintesi dei primi 12.000 caratteri del file |
| `!gin labels` | Etichette disponibili |
| `!gin commenta la #42 spiegando che il problema è riproducibile` | Bozza in inglese |
| `!gin chiudi la #42` | Proposta di chiusura |
| `!gin dettagli CODICE 1` | Prima pagina dei dati esatti, in privato |
| `!gin annulla CODICE` | Scarta la bozza, in privato |
| `!gin conferma CODICE` | Esegue una sola modifica, in privato |

Puoi anche richiedere modifiche a titolo o corpo, riaperture, aggiunta o
rimozione di un'etichetta esistente o di un assegnatario. Le priorità usano
le etichette già presenti. Gin richiede testi pubblici in inglese.
L'anteprima sintetica può omettere parti della proposta. Usa i dettagli prima
di confermare per controllare tutto il contenuto.

Una nuova proposta sostituisce la precedente. Ogni codice vale cinque minuti
ed è legato a operatore, rete e identità IRC. Un riavvio azzera le bozze.
Anche un ordine esplicito richiede una conferma separata. Il bot verifica
l'ultima modifica dell'issue prima dell'invio e non riprova dopo errori di rete.
In caso di errore verifica lo stato su GitHub prima di ripetere una richiesta.

## Installazione su Debian

Crea una GitHub App privata e installala solo su Gin. Concedi Issues in
scrittura, Contents e Pull requests in lettura. Non servono webhook.
Installa `python3-cryptography` per il trasporto IRC. Salva in
`/etc/codex-ircbot/gin-app.json` un oggetto JSON con l'ID numerico nel campo
`id` e la chiave PEM nel campo `pem`, proprietario root e modalità 0600.
Non inserire il contenuto della chiave nella chat o nel repository.

Configura `BOT_OPERATOR` e `bot.trust` prima di attivare il servizio.
Il trasporto IRC legge la chiave tramite systemd. Il processo Codex riceve
solo la richiesta di preparare una proposta in una sessione separata.
Il token di installazione viene ristretto all'ID numerico di Gin.

```sh
cd /opt/codex-ircbot
install -d /etc/systemd/system/ircbot-transport.service.d
install -m 644 systemd/gin.conf.example /etc/systemd/system/ircbot-transport.service.d/gin.conf
systemctl daemon-reload
systemctl restart ircbot-transport.service
```
