# codex-ircbot

![A phosphor IRC terminal in a rain-soaked computer workshop](docs/img/hero.jpg)

An IRC participant powered by [OpenAI Codex](https://developers.openai.com/codex/app-server/).
Connect it to an existing [Grappa](https://github.com/vjt/grappa-irc) account
or run the original IRC client over TLS. Each channel and private conversation
gets its own resumable Codex thread. The bot can choose to stay silent.

[Telegram support](docs/TELEGRAM.md) runs alongside IRC with the same Codex login, model and AGENTS.md. Each group, topic and private chat has separate memory.

A fork of [vjt/claude-ircbot](https://github.com/vjt/claude-ircbot).
The IRC engine, trust checks, leak guard and encrypted query implementation
come from vjt. This fork replaces the interactive Claude session, monitor,
permission hook and usage endpoint with a Python worker and Codex App Server.

[Guida in italiano](docs/GUIDA.md) · [IRC reference](docs/IRC.md) · [Direct TLS and Olm](docs/IRC.md#end-to-end-encrypted-queries-optional) · [Artwork](docs/ARTWORK.md)

## Choose a transport

| | Grappa | Direct IRC |
|---|---|---|
| Connection | REST and Phoenix WebSocket, protocol 68 | TLS socket |
| Login to IRC | Managed in Grappa | NickServ, SASL PLAIN, ghost recovery |
| Startup | Account only until a network slug is supplied | Requires a server and nick |
| Channel state | Existing memberships, live events, optional startup joins | Startup joins, invites, kick recovery |
| WHOIS | Grappa's upstream WHOIS bundle | Numerics 307 and 330 |
| Encrypted private messages | Grappa's own device protocol is outside this adapter | Optional pinned Olm keys and order challenges |
| QUIT | Detaches the client | Sends IRC QUIT |

**Privacy.** Message text sent to Codex leaves the IRC server. Even with Olm,
the worker sees plaintext after decryption. Keep credentials, logs, notes,
Codex history and the deployment profile outside the checkout. Obtain consent
before enabling a bot in a room. The Grappa adapter reads live events only,
without fetching scrollback.

## Installation on Debian 12

![A kneeling operator registers a nick with a holographic NickServ](docs/img/running.jpg)

Use Python 3.11 or later and systemd. The worker targets Codex CLI 0.179.0.
These commands assume a fresh host and a root shell. Skip existing accounts
and the clone on an upgrade. Install the [official Codex CLI](https://developers.openai.com/codex/cli/)
on the system PATH, then check `codex --version`.

```sh
apt-get update
apt-get install git python3 python3-websocket ca-certificates
git clone https://github.com/vash909/codex-ircbot.git /opt/codex-ircbot
cd /opt/codex-ircbot
useradd --system --create-home --home-dir /var/lib/codex-ircbot --shell /bin/bash codex-ircbot
useradd --system --create-home --home-dir /var/lib/ircbot-transport --shell /usr/sbin/nologin ircbot-transport
install -d -m 700 /etc/codex-ircbot
install -d -m 700 -o codex-ircbot -g codex-ircbot /var/lib/codex-ircbot/work
chmod 700 /var/lib/codex-ircbot /var/lib/ircbot-transport
install -m 640 -g codex-ircbot examples/AGENTS.md.example /var/lib/codex-ircbot/work/AGENTS.md
install -m 600 examples/transport.env.example /etc/codex-ircbot/transport.env
```

Edit the **private** `AGENTS.md` for the bot's personality. The worker reads
it on each conversation turn and passes it as developer instructions. A changed
profile starts a new thread. Authenticate Codex as the worker user.

```sh
runuser -l codex-ircbot -c 'codex login --device-auth'
runuser -l codex-ircbot -c 'codex login status'
```

### Link a Grappa account without joining IRC

Set `GRAPPA_URL` and `GRAPPA_USER` in `/etc/codex-ircbot/transport.env`.
Use a dedicated registered account. Remote endpoints require HTTPS. The
login helper uses Grappa's account-only local-part route to avoid accidentally
creating a guest. It prompts on the terminal and saves only the session token.

```sh
cd /opt/codex-ircbot
python3 grappa.py login http://127.0.0.1:4000 examplebot /etc/codex-ircbot/grappa.token
for unit in codex-ircbot.socket codex-ircbot@.service ircbot-transport.service; do
    install -m 644 "systemd/$unit.example" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
systemctl enable --now codex-ircbot.socket ircbot-transport.service
journalctl -u ircbot-transport.service -n 15 --no-pager
```

Look for `GRAPPA_ACCOUNT_OK` and `GRAPPA_WS_OK account only`.
With no `GRAPPA_NETWORK`, the process subscribes only to the account topic.
It does not attach a network, run startup commands, open a FIFO or wake Codex.
Grappa itself keeps any pre-existing network sessions alive independently.

### Enable conversation later

First configure the desired network in Grappa. The adapter only attaches to
an already connected network with a matching live nick. Add the following to
the transport environment, substituting your own values.

```ini
GRAPPA_NETWORK=example
IRC_HOST=irc.example.org
IRC_NICK=examplebot
BOT_CHANNELS="#example"
BOT_LISTEN=mentions
```

`IRC_HOST` identifies the network to the reserved-channel guard. In Grappa
mode it is never dialled. Join in Grappa or add `JOIN #example` to
`/var/lib/ircbot-transport/bot.startup`. Restart `ircbot-transport.service`.
`BOT_CHANNELS` filters which rooms reach the agent, **not** Grappa membership.
A missing or parked network fails closed. No network is created or unparked.

For direct IRC, follow the [transport guide](docs/IRC.md) instead of the
Grappa login step. The two transports share the event processor.

## What Codex can do

![A mechanical clerk checks permissions under a luminous clock](docs/img/agent.jpg)

`bot.py` handles the wire protocol and labels events. `agent_link.py` receives
structured fields before log formatting, queues one turn at a time and sends
JSON through a local socket. `codex_worker.py` starts `codex app-server` over
stdio on demand. No terminal multiplexer or public agent port is needed.

- The model chooses silence, a message, an action or a notice. The bridge fixes
  the destination and strips control characters. A reply is limited to 350
  UTF-8 bytes. Encrypted requests force an encrypted reply.
- The worker uses a read-only sandbox with shell, plugins, hooks, subagents
  and ordinary chat web search disabled. Approval requests are declined immediately.
  The service accounts cannot read each other's state directories.
- Set `BOT_OPERATOR` to an independently verified nick. An operator can send
  `!irc WHOIS bob` in a private message only if the matching line `WHOIS bob`
  exists in `BOT_POLICY` (default `bot.send.policy` in the transport directory).
  Rules are read on every request. `WHOIS *` permits any argument for that
  verb. Prefer exact lines. No rule grants shell access. A denial can notify
  the verified operator without forwarding the blocked text.
- A private `bot.trust` line pairs a nick and host glob. An upstream services
  verdict is required as well. A matching nick alone grants no privileges.
  Configure `bot.dmallow` for untrusted private conversation. See the
  [trust model](docs/IRC.md#trust-model) before enabling commands.

| Input | Effect |
|---|---|
| `examplebot: hello` | Request a reply in the same room |
| `!mute` or `examplebot: taci` | Silence the room and discard pending replies |
| `!unmute` | Verified sender restores replies |
| `!close` / `!resume` | Pause or resume a conversation, verified senders only |
| `!start` / `!clear` | Start fresh on the next message, retaining saved notes |
| `!usage`, `!token`, `!bolletta` | Verified sender reads Codex rate windows when enabled |
| `!irc …` | Explicit, locally permitted transport command from the verified operator in private |

Mute and pause are in-memory controls. For persistent exclusions configure
`BOT_CHANNELS` and `BOT_IGNORE_NICKS`. The model cannot issue raw IRC commands
or change its own permission policy. The original FIFO remains available to
local sidecars, including for DCC, invites and network administration.

## Operator memory commands

Use `!remember project: Studio setup`, `!memory`, `!recall studio` and
`!forget ID` on IRC. On Telegram use `/` in place of `!`. Only the verified
IRC operator or configured Telegram user ID can run them. The bot answers
privately, using the memory of the conversation where you entered the
command. The command itself is visible there. Use `!memory help` or
`/memory help` for syntax, or ask the bot to remind you.
[Examples and deletion behaviour](docs/GUIDA.md#memoria-persistente).

## Operator web search

Use `/search question` on Telegram or `!search question` on IRC. Only the
verified operator can launch a search. A separate ephemeral Codex thread
receives the query without chat history, notes or AGENTS.md. Live search is
enabled only for this request. Results go privately to the operator with a
source link. Queries entered in a room remain visible to participants.

## Sessions and supervision

![A log stream winds past a systemd pyramid and a watchdog timer](docs/img/companions.jpg)

- One systemd socket activates a worker per connected transport. The worker
  reuses its App Server and resumes by explicit thread ID. Network, room
  and private identity scopes separate conversations.
- A 32-event queue keeps IRC processing responsive. Events older than 120
  seconds expire. A stalled turn times out after 100 seconds and the next
  request gets a fresh App Server. No automatic replay of a failed message.
- After 100 turns or 24 hours idle the next turn starts a new thread. Set
  `BOT_SESSION_TURNS` and `BOT_SESSION_IDLE` (seconds) in
  `/etc/codex-ircbot/worker.env` to change those limits. In the same file,
  `BOT_MODEL` selects the model and `BOT_REASONING_EFFORT` sets the effort
  for every turn, including resumed conversations. Choose a value supported
  by the model, for example `low`. Restart the transport to reconnect the worker.
- The worker stores thread pointers and verified notes under
  `~/conversations/`. It archives diary files older than 14 days on access.
  Clearing a thread pointer does not erase Codex history or notes.
- `BOT_LISTEN=all` sends eligible messages for the model to judge.
  `mentions` holds up to ten recent room events for the next mention.
  `BOT_IDLE` enables optional idle turns. See [settings and files](docs/IRC.md).

### Maintenance

```sh
cd /opt/codex-ircbot
git pull --ff-only
systemctl restart ircbot-transport.service
```

Review changes to the example units separately. Reinstall changed units and
run `systemctl daemon-reload` before restarting. For session expiry, issue a
new token to a new file using the login helper, replace the old credential
and restart the transport. Never pass a password as a command argument.

### Offline tests

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-e2e.txt
.venv/bin/python -m unittest discover -s tests -v
```

The tests use simulated Grappa frames, an offline App Server fixture and the
original IRC and Olm suites. They need no account or live network after setup.

## License

![A robot notary stamps a parchment under an open source sign](docs/img/license.jpg)

[MIT](LICENSE). Original project and IRC protocol implementation by
[vjt](https://github.com/vjt/claude-ircbot). The artwork reinterprets the
five original README scenes for this fork.

### Optional GitHub integration

[Manage Gin issues from IRC](docs/GIN.md) with a private GitHub App. Every write requires a separate, one-time confirmation by the verified IRC operator in private.
