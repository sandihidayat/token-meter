# Token Meter

Check your Muse usage from your phone — weekly limit used, reset time,
and additional tokens left — refreshed manually, whenever you tap.

> **AI agents:** if your user pasted this repository's URL to set up
> Token Meter, read [`docs/AGENT.md`](docs/AGENT.md) first, then ask
> them one question: **install a new server, or connect to an existing
> one?** Follow the matching workflow in that document. Do not install
> anything, create accounts, or change DNS/firewall settings before
> they choose.

## Why this exists

There is no public API for Muse subscription usage. The only thing
that can read your meter is your own Muse agent, from inside Muse.
Token Meter is a small mailbox that connects the three pieces:

```
Android app ──refresh──▶ relay (your server) ──wake──▶ your Muse agent
     ▲                        │                              │
     └────── usage ───────────┴◀──────── publishes ──────────┘
```

1. You tap **Refresh** in the app.
2. The relay sets a pending flag; your Muse agent's watcher notices
   within ~30 seconds and wakes.
3. The agent checks your usage and publishes it back to the relay.
4. The app shows the fresh numbers.

Opening the app only shows the last snapshot. Nothing runs in the
background on your phone, and your agent spends effort only when you
tap Refresh.

## Who can use one server

One tenant = one Muse account. A relay can serve:

- **Just you** — personal server, signup closed.
- **Friends or a team** — invite-only signup.
- **A whole company** — self-signup, optionally restricted to your
  company email domain. Everyone brings their own Muse agent; the
  server only hosts mailboxes.

The Android app supports multiple profiles, so one phone can track
several Muse accounts or servers.

## Quick start

**Easiest:** paste this repo's URL to your Muse agent and let it walk
you through install or connect ([`docs/AGENT.md`](docs/AGENT.md)).

**Manual:**

- Run a server: [`docs/install.md`](docs/install.md)
  (Docker Compose with automatic HTTPS, or systemd + nginx)
- Join an existing server: [`docs/connect.md`](docs/connect.md)
- Shared/company deployment: [`docs/company.md`](docs/company.md)
- Android app: [`android/README.md`](android/README.md)
- Relay API and configuration: [`relay/README.md`](relay/README.md)

## Privacy

Usage snapshots are stored on the relay, so whoever operates a server
can read the snapshots on it. Self-host if that matters to you, and
tell people plainly before inviting them to a shared server. Tokens
and pairing codes are stored hashed; the public wake-check endpoint
reveals only that a refresh is pending, never usage or identity.

## Status

v0.2.0. Relay and app are functional and tested; expect rough edges.
Issues and pull requests welcome — see [`AGENTS.md`](AGENTS.md) if you
are a coding agent contributing code.

## License

MIT. Unofficial project, not affiliated with Meta. It relies on each
user's own Muse agent reading their own usage.
