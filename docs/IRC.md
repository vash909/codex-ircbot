# IRC transport reference

[Back to setup](../README.md) · [Guida in italiano](GUIDA.md)

## Direct TLS

For one independent IRC connection, install the same worker socket and service
templates as in the README. Skip Grappa authentication. **Before starting the
transport**, install the direct override.

```sh
cd /opt/codex-ircbot
install -d /etc/systemd/system/ircbot-transport.service.d
install -m 644 systemd/direct.conf.example /etc/systemd/system/ircbot-transport.service.d/direct.conf
systemctl daemon-reload
```

Set `IRC_HOST` and `IRC_NICK` in `/etc/codex-ircbot/transport.env` and remove
the Grappa settings. Set `NICKSERV_PASS` in a mode 0600 `.env` owned by
`ircbot-transport` in `/var/lib/ircbot-transport` if the network requires
it. Keep certificate verification enabled. Start the socket and transport
as in the README. Starting the direct client connects to IRC immediately.

## Settings and files

The systemd examples use `/var/lib/ircbot-transport` as the working directory.
When running `bot.py` by hand, the default files are next to the script.
A standalone invocation without `BOT_AGENT_SOCKET` provides IRC and FIFO
functions only.

| Setting | Meaning |
|---|---|
| `BOT_AGENT_SOCKET` | Worker endpoint, `/run/codex-ircbot.sock` in the supplied units |
| `BOT_PRIVATE_EVENTS` | Set to 1 to keep message bodies out of the system journal. Protect the separate raw traffic log. |
| `BOT_CHANNELS` | Space-separated list of rooms forwarded to Codex. Empty allows all. |
| `BOT_IGNORE_NICKS` | Space-separated list of peers the worker should ignore |
| `BOT_AUTO_INVITE` | Set to 0 to suppress automatic joins from trusted invites. Off in the service template. |
| `BOT_OPERATOR` / `BOT_POLICY` | Private command operator and file with allowed commands |
| `BOT_LISTEN` | `all` or `mentions` |
| `GRAPPA_URL` / `GRAPPA_USER` | Grappa origin and registered account |
| `GRAPPA_TOKEN_FILE` | Override the default systemd credential path. Keep the token private. |
| `GRAPPA_NETWORK` | Connected Grappa network slug. Omit for account-only mode. |

The following table gives program defaults. The supplied systemd service
enables usage commands, private journal events and the Europe/Rome time zone.
The TLS and SASL settings apply only to the direct client.

| Variable | Default | What it is |
|---|---|---|
| `IRC_HOST` | **required** | TLS endpoint |
| `IRC_NICK` | **required** | nick, also the NickServ / SASL account |
| `IRC_PORT` | `6697` | TLS port |
| `IRC_IDENT` / `IRC_REAL` | `codex` / repo URL | registration |
| `IRC_BIND` | unset (kernel picks) | source address to connect from |
| `IRC_SASL` | `0` | `1` = SASL PLAIN (nick + `NICKSERV_PASS`) before registration, for networks that cloak only once you are identified |
| `IRC_TLS_VERIFY` | `1` | `0` skips certificate checks, for networks whose certs do not validate; never where a password crosses the link |
| `BOT_IDLE` | unset (no idle ticks) | `#chan=MIN-MAX[,#chan=MIN-MAX…]`, seconds, see [Idle tick](#idle-tick) |
| `BOT_TZ` | unset (host local time) | IANA zone of the `bot.log` and event-stream timestamps, e.g. `Europe/Rome` |
| `BOT_DM_REJECT` | `I only talk in channels, not in private.` | NOTICE sent (once per 6 h per nick) to a stranger who DMs the bot; empty = none |
| `BOT_USAGE_CMDS` | `0` | `1` = answer `!bolletta` / `!token` / `!usage`, see [commands](../README.md#what-codex-can-do) |
| `BOT_CONVERGE_SECS` | `120` | how often the joined channels are checked against `bot.startup`'s `JOIN`s, and the missing ones rejoined |
| `BOT_LOG` | `bot.log` | raw traffic log, both directions |
| `BOT_FIFO` | `bot.send` | command inbox |
| `BOT_TRUST` | `bot.trust` | trust list (see below) |
| `BOT_DM_ALLOW` | `bot.dmallow` | nicks outside the trust list whose private messages are shown, untrusted (see below) |
| `BOT_ENV` | `.env` | NickServ password file |
| `BOT_STARTUP` | `bot.startup` | post-auth command replay |
| `BOT_RESERVED` | `bot.reserved` | reserved channels (see below), shared by all instances |
| `BOT_RESERVED_STORE` | `reserved_recent.tsv` | recent lines of those channels, shared by all instances |
| `BOT_E2E_KEY` | unset (E2E off) | Olm pickle key, see [encrypted queries](#end-to-end-encrypted-queries-optional) |
| `BOT_E2E_NETWORK` | unset | network id the Olm state is bound to (required with the key) |
| `BOT_E2E_PINS` | unset | the operator's pinned keys (required with the key) |
| `BOT_E2E_STATE` | `~/.local/state/codex-ircbot/<network>.e2e.json` | Olm account and sessions, mode 600 |

For DCC SEND, set `BOT_DCC_DIR` to an isolated directory containing only
files intended for transfer. Set `BOT_DCC_BIND4` and optionally
`BOT_DCC_ADDR4` for IPv4, or `IRC_BIND` for IPv6. `BOT_DCC_PORT_MIN` and
`BOT_DCC_PORT_MAX` restrict the listener range. The listener opens only on
an explicit DCC command. Allow for the incoming connection in your firewall.
`BOT_DCC_TIMEOUT` defaults to 180 seconds and `BOT_DCC_DRAIN_TIMEOUT` to 60.

The local files, all per deployment and gitignored:

| File | What it holds | Template |
|---|---|---|
| `bot.trust` | who may give the agent orders | [Trust model](#trust-model) |
| `bot.dmallow` | who may DM the bot, untrusted | [Trust model](#trust-model) |
| `bot.startup` | joins and invites replayed after auth | [below](#nickserv-auth--startup-replay) |
| `bot.reserved` | channels whose words and name never leave them | `bot.reserved.example` |

`bot.reserved` lists `<irc host> <#channel>` per line. Except for trusted private recipients and service commands, every line the FIFO
asks the bot to send elsewhere is dropped (`LEAK_BLOCKED`) when it names one
of those channels, repeats a reserved URL or repeats six words in a row said there in the last 24
hours. One file for all instances, so the guard holds across networks too.

Timestamps in `bot.log` and on the event stream are the host's local wall
clock, or `BOT_TZ`'s when set.

Send commands via the FIFO:

```bash
printf 'SAY #mychannel hello everyone\n' > bot.send
```

Supported commands: `SAY`, `ACT`, `NOTICE`, `JOIN`, `PART`, `WHOIS`,
`QUIT`, `RAW`, `DCC`, and `ESAY` / `EACT` when encrypted queries are on.

### bot.say — writing to the FIFO without a quoting footgun

`printf` into the FIFO breaks on the things people actually type: a bare
`%` eats the next word as a format specifier, and apostrophes and accented
characters have to survive a layer of shell quoting. `bot.say` takes the
body on **stdin** instead, so only the target (a simple token) is ever a
shell argument:

```bash
./bot.say '#mychannel' <<'EOF'
100% d'accordo — accents, apostrophes and percent signs all arrive intact
EOF

./bot.say -v ACT '#mychannel' <<'EOF'   # any verb: ACT, NOTICE, …
waves
EOF
```

Each non-empty stdin line becomes one message, so a heredoc sends several.
`-f <path>` points it at a different FIFO — that is how the second
instance is addressed.

### Running two networks

`bot.py` is single-network by design; a second network is a second process
with its own env, not a threading model inside the bot. Everything
per-network is a file path, so the two instances share zero state:

```bash
IRC_HOST=irc.other.example IRC_NICK=mybot IRC_SASL=1 \
BOT_LOG=bot.other.log BOT_FIFO=bot.send.other \
BOT_TRUST=bot.trust.other BOT_ENV=.env.other \
BOT_STARTUP=bot.startup.other \
python3 -u bot.py
```

Use another service instance with distinct paths, including the trust files,
startup list, private messages, raw log and FIFO. Use the same socket for the
worker and the same reserved store for the leak guard. Use distinct network
slugs or IRC hosts for independent conversation scopes. Example sidecar
command for the second network, `./bot.say -f bot.send.other '#chan'`.

### NickServ auth & startup replay

On connect the bot reads `.env` (next to `bot.py`). If
`NICKSERV_PASS=…` is set, the bot identifies to NickServ and waits for the
confirmation notice; otherwise it skips straight to post-connect.

Once authenticated (or immediately, if no password), the bot replays
`bot.startup` — a plain text file of FIFO-style commands, one per line,
with a 0.5 s delay between them. Use it to declare persistent joins and
chanserv invites without baking them into `bot.py`:

```
# bot.startup
RAW PRIVMSG ChanServ :INVITE #private
JOIN #private
JOIN #mychannel
```

Lines starting with `#` are comments; blank lines ignored.

### Trust model

Trust is the combination of three checks, ALL required:

1. **Nick listed** in `bot.trust` (one `<nick> <host_glob>` per line).
2. **Host matches the glob** (`fnmatch`, e.g. `*.example.org`) — defends
   against nick-only impersonation if services lapse.
3. **Registered & identified to services** — confirmed via
   `RPL_WHOISREGNICK` (numeric `307`, or account numeric `330`). A one-shot `WHOIS` fires on the
   first sighting of a trust-listed nick (and for every entry at connect),
   the result is cached, and the cache resets on `PART` / `QUIT` / `NICK`
   change.

Grappa v68 may omit the sender host on a `PRIVMSG`. For a listed nick the
adapter then requests a fresh WHOIS and holds up to eight messages for up
to ten seconds. A channel rank such as `@` cannot establish identity.
Only a matching host and a positive services verdict authorize orders.

If any check fails, a channel message is still emitted, as `MSG UNTRUSTED`,
and for a listed nick a `TRUST_DENIED` line records the reason. A private
message from a listed nick is emitted only once all three pass: it waits
for the `WHOIS` (`DM_HELD`) and is dropped if that fails (`DM_DROPPED`), or
at once if its host does not match the glob (`DM_BLOCKED`). A private
message from a nick not listed is dropped at once (`DM_BLOCKED`), unless
`bot.dmallow`, below, lets it through. A dropped message never shows its
text. `INVITE` auto-join is gated on the same check. A nick with a pinned
E2E key takes another path for its messages (below, "Trust, with a pinned
key"); its `INVITE` still takes this one.

Example `bot.trust`:

```
# <nick> <host_glob>
alice *.example.org
```

`bot.dmallow`, in the same `<nick> <host_glob>` format, lets a nick outside
`bot.trust` send plaintext private messages from a host matching its glob:
they reach the stream as `MSG UNTRUSTED`, readable, never an order. It does
not apply to a nick in `bot.trust`, whose private messages take the trust
path above.

### End-to-end encrypted queries (optional)

Off unless `BOT_E2E_KEY` is set. When on, the bot speaks the encrypted query
protocol of [grappa](https://github.com/vjt/grappa-irc) and its web client
cicchetto (Olm, through [irc-olm](https://github.com/vjt/irc-olm)): the ircd
and any bouncer only relay ciphertext. Without the variable the bot never
imports irc-olm and behaves exactly as before.

**Keys are pinned, never learned.** The bot talks E2E only to the master keys
the operator pasted into the pins file, and an unknown key gets silence: no
keys, no error, no session. Each user has one master key per network, which
vouches for the user's devices (1 to 4, wire v2): one pin covers all of them,
and an encrypted message to the user goes to every device its master
trusts. There is no fingerprint comparison and no confirm
command on the bot (SAS is between humans, in cicchetto). Rotating a key means
pasting the new one; the bot reloads the file when it changes, and keeps the
previous pins if the new file does not parse.

Setting it up, once per instance:

1. A venv with irc-olm, since the system python stays dependency-free:
   `python3 -m venv /opt/codex-ircbot-e2e && /opt/codex-ircbot-e2e/bin/pip install -r requirements-e2e.txt`,
   and run `bot.py` with that interpreter.
2. A key, outside the repo, made by the user the bot runs as: the bot refuses
   a key file group or others can read, so it must be that user's own. As
   that user, with the venv's python (the system one has no irc-olm):
   `mkdir -p -m 700 ~/.config/codex-ircbot && /opt/codex-ircbot-e2e/bin/python -m irc_olm keygen ~/.config/codex-ircbot/mynet.key`.
   Made by root it would be root's, and the bot could not read it. It
   encrypts every secret in the state file; losing it means a new identity,
   and every peer has to paste the new key.
3. The pins file, one `<nick> <master key>` per line, the peer's master key
   exactly as its client shows it (cicchetto shows its own; 43 characters):

   ```
   # /etc/codex-ircbot/e2e.pins
   alice OxhEN9lGQvbtNQdXhdicNAiGPou7iOm8dUx38EbjByM
   ```

   **The bot reads this file. The Codex worker must never be able to
   change it**, or a prompt injection could pin an attacker's key. Make it
   root-owned in a root-owned directory (the bot user reads it, nobody else
   writes it), or deny it in that session's permission rules. The bot cannot
   enforce this: it emits `E2E_PINS_WRITABLE` at every load when it could
   write the file, for the operator in `bot.stdout.log` (check the transport journal when private events are enabled).
4. `BOT_E2E_KEY`, `BOT_E2E_NETWORK` (a fixed id such as `examplenet`, of letters,
   digits, `.`, `_` and `-`: the state file is bound to it, and named after
   it) and `BOT_E2E_PINS` in the unit's environment. The bot refuses to start
   with the key and without the other two. The state goes to
   `$XDG_STATE_HOME/codex-ircbot/<network id>.e2e.json`
   (`~/.local/state/codex-ircbot/…` when that is unset), one per network id
   (two instances on one network need different ids, or `BOT_E2E_STATE`);
   `BOT_E2E_STATE` moves it, and must then name a different file for each
   instance.
5. **Keep secrets separate.** The systemd units isolate the worker from
   transport credentials, state and FIFO. In direct mode, install
   `systemd/e2e.conf.example` as `e2e.conf` next to `direct.conf`.
   Adjust its paths to your private key and root-managed pin file. The
   Grappa adapter refuses this setting to prevent accidental plaintext
   fallback. The Olm wire implementation here targets direct IRC only.

At startup the bot emits `E2E_READY KEY=<its own master key> NETWORK=<id>`:
that key is what the other side pastes. `python -m irc_olm identity --state
<state file>` prints it too.

**Upgrading from wire v1** is a flag day: v1 and v2 do not talk to each other,
so upgrade a bot only once its peers' clients speak v2. irc-olm refuses a v1
state file: the bot exits at startup with `FATAL` naming
`StateMismatchError`, and the unit restarts into the same error until the
file is moved away; then the bot starts a new identity. Every peer pastes the
bot's new master key, and the operator replaces each peer's key in the pins
file with its master key: a v1 key left there turns every message from that
peer into `E2E_KEY_ALARM`.

**Trust, with a pinned key.** For a nick with a pinned key, the key replaces
the trust list above: `bot.trust`, the host glob and services (`307`/`330`)
count for nothing, either way. The nick need not be listed, the bot sends no
`WHOIS` for it and waits for none, so a pinned user is trusted on a network
without services and from any host. Plain text alone never counts
for that nick:

- In the encrypted query the session authenticates the key:
  `MSG TRUSTED ENCRYPTED=1 FROM=… BODY=…`, whatever the host.
- A plaintext line addressed to the bot (its nick as a word) or a plaintext
  PM is held (`ORDER_HELD`), and a challenge goes out over the encrypted
  session, to each of their devices that has written to the bot on it (wire
  v2 never sends one in a first message: until the device the user types on
  has written to the bot, an order from it cannot be confirmed and ends as
  unanswered). Their client answers
  only if it sent exactly that line in the last 15 s, and only then is it
  released as `MSG TRUSTED CONFIRMED=1`. Without the
  answer a channel line is released as `MSG UNTRUSTED WHY=no-ack` and a PM is
  dropped.
- Any other plaintext line from them is `MSG UNTRUSTED WHY=unchallenged`.
- A different key on a pinned nick is `E2E_KEY_ALARM` and never reaches the
  stream; so is a pinned key speaking under a nick pinned to another key.
- So whoever else holds a pinned nick, from whatever host, gets no more than
  `MSG UNTRUSTED` rows: their channel lines as `WHY=unchallenged` or, if
  addressed to the bot, `WHY=no-ack`; their PMs held and then dropped
  (`DM_DROPPED … no-ack`), never shown. What they can still cost is the
  bot's public keys (`KEYS`, answered to any key asking under a pinned nick,
  as for the user on a new host), alarms, and the challenge budget below.
- A nick without a pinned key keeps the trust list exactly as above.
- Under any other nick their key gets nothing: what it sends from a nick
  without a pin is dropped (`E2E_DROPPED REASON=unpinned-nick`), the answer
  to a challenge included, so an order whose author changed nick before
  answering ends as unanswered. Only a `NACK` still gets through, so a reply
  the bot sent before the rename and the peer could not read is reported
  (`E2E_SEND_FAILED REASON=nack-from-another-nick`).

`ESAY <nick> <text>` / `EACT <nick> <text>` send encrypted (queries only, never
a channel). A `SAY`/`ACT` to a nick is encrypted too while the last DM from
that nick released as TRUSTED was encrypted, for an hour after it and only
until the bot restarts. A plaintext PM switches it back only once it is
released as TRUSTED (for a user with a pinned key, confirmed); one held or
dropped changes nothing. Answer `ENCRYPTED=1` with `ESAY`/`EACT`, which do not
depend on it. An encrypted message may span lines: in `ESAY`/`EACT` text `\n`
is a line break and `\\` a backslash (any other backslash is sent as typed;
`SAY`/`ACT` never decode, encrypted or not), and an `ENCRYPTED=1` body reaches
the stream with the same escapes plus `\r`, one event line however many lines
it had. A message that cannot be delivered is `E2E_SEND_FAILED` with a
reason; `REASON=pacer-full` means the pacer has no room, and nothing was
sent: 32 messages already wait for that nick (counting the ones refused behind
them), or the 480 s of queued encrypted text all nicks share is full.
`REASON=send-failed` is a message the socket failed halfway through, the rest
of it dropped. Outbound E2E lines never push the connection
past bahamut's flood bank (every line the bot writes counts in it, so E2E
backs off while the bot talks) and never exceed 3 per 6 s per target, the
receiver's CTCP flood limit. A long encrypted message is therefore slow: about
one full line every 5 s, and under load at least one every 46 s, so a message
under way always reaches its reader (who waits 60 s for the next fragment).
Challenges go ahead of queued encrypted text, four a minute for the whole bot.
A first contact's key answer (`KEYS`) waits behind the challenges for 8 s,
then goes before the ones queued after that instant (those queued before keep
their place, so when several first contacts arrive together the one held
behind such a challenge may be answered after those who came later). A user
who gave no order in the last minute and the first contacts share what the
challenges leave of five a minute, and the four are kept whatever the first
contacts took, so queued encrypted text waits longer when several first
contacts arrive together. A `NACK` never goes before a challenge. An encrypted
message, or a key answer, under way that has waited 20 s for its next line
goes before them too (its reader drops it at 60 s). With nothing else queued,
every challenge goes as soon as the flood bank allows.
A challenge that could no longer be answered within its 15 s is not sent:
its order, like any unanswered one, is released as `MSG UNTRUSTED
WHY=no-ack` (a PM dropped).

**Plaintext handling.** Decrypted events reach the worker, Codex and its
local session history. The supplied service suppresses message bodies in
the journal. Outside it, stdout includes decrypted message events by default.
The raw IRC log contains ciphertext for encrypted queries.

### Idle tick

Long channels grow boring if the agent only speaks when spoken to. The
bot arms a per-channel random cooldown on every incoming *human* PRIVMSG
(bot messages do not reset it); when the cooldown elapses, the bot emits
a single `IDLE <chan>` event on stdout and disarms until the next human
line.

The agent treats `IDLE` as an opportunity, not an obligation — it can
drop a context-aware one-liner or stay silent. Channels and ranges come
from `BOT_IDLE`, in seconds; a channel not listed never ticks, and without
the variable nothing does:

```bash
BOT_IDLE='#mychannel=300-1200,#quiet=1800-5400'
```

### KICK auto-rejoin

When the bot is kicked, it asks ChanServ for an invite and rejoins 2 s
later. More than 3 kicks from the same channel within 60 s and it gives up
(`KICK_GIVEUP`) instead of feeding a kick flood; the channel convergence
loop tries again later, every `BOT_CONVERGE_SECS`, if `bot.startup` joins
it. The `KICK` event is still emitted so the agent sees it and can adjust
behavior.
