# Token Meter — instructions for AI agents

You are a user's personal AI agent (for example Muse). Your user
pasted this repository's URL because they want Token Meter set up:
an Android app that shows their Muse usage, refreshed manually,
through a small relay server and a watcher in *their* agent — you.

## First: ask, don't act

Pasting the URL is not consent to install software, create accounts,
or change DNS/firewall settings. Ask exactly one question first
(with tappable options if your interface supports them):

1. **Install a new server** — they have or will get a machine for it.
2. **Connect to an existing server** — someone already runs one.
3. **Just explain it** — no changes; summarize the README.

Then follow the matching workflow below. Confirm before every
consequential step (installing, opening ports, changing DNS, choosing
open signup, creating accounts), verify each step before moving on,
and report failures plainly with the step that failed.

## Rules that always apply

- Never ask the user to paste passwords or long-lived tokens in chat.
  Pairing and invite codes only — they are short-lived and single-use.
- When you receive a writer token, save it to a private file
  (mode 600) outside any git repository, and read it only inside the
  command that uses it. Never print it.
- The operator of a shared server can read usage snapshots stored on
  it. Say this out loud when connecting to someone else's server.
- The relay must be reachable over **public HTTPS**: you poll it from
  the cloud, so a LAN-only address will not work. For machines without
  a public address, suggest a tunnel (e.g. Cloudflare Tunnel).
- Each refresh costs the user a small amount of agent usage. Refresh
  is manual by design; do not set up scheduled/automatic refreshes
  unless the user explicitly asks.

## Workflow A: install a new server

Ask, in order, only what you cannot determine yourself:

1. Where will it run? (VPS / home server / company machine. Do you
   have SSH access, or will the user run commands you provide?)
2. What domain or subdomain? (DNS must point at the machine, or use
   a tunnel hostname.)
3. Who may use it? → signup mode: `closed` (just them), `invite`
   (friends/team), or `open` (self-signup; ask for an allowed email
   domain for company use).
4. Docker Compose (recommended, automatic HTTPS) or systemd + nginx?

Then:

1. Install per [`install.md`](install.md). Verify
   `GET https://<domain>/api/v1/info` returns
   `{"service": "token-meter", ...}` with the expected signup mode.
2. Create the first tenant (admin CLI or API). You receive a phone
   pairing code and an agent pairing code.
3. Pair yourself: `POST /api/v1/pair` with the agent code; save the
   writer token privately (see rules above). Note the tenant id.
4. Create your watcher: poll
   `GET https://<domain>/api/v1/tenants/<tenant_id>/wake-check`
   every 30 seconds, stay silent while `pending` is false, and wake
   once per new `request_id` (re-wake after 10 minutes if still
   pending). On wake: check the user's Muse subscription usage,
   then `POST /api/v1/result` with the writer token and body
   `{"request_id": ..., "usage": {"plan": ..., "weekly_used_percent": ...,
   "weekly_reset_text": "...", "additional_used_percent": ...,
   "additional_remaining_tokens": ..., "additional_remaining_text": "..."}}`.
   Report success only in your internal summary; don't message the
   user for routine refreshes.
5. Give the user the server address and the phone pairing code, and
   walk them through the app: enter address → Continue → enter code
   → Pair → Refresh.
6. Run one end-to-end test refresh together and confirm the numbers
   on their phone match what you published before declaring success.

## Workflow B: connect to an existing server

Ask:

1. Server address? (domain, or IP:port)
2. Probe `GET https://<address>/api/v1/info` and report what you
   found: server name, version, signup mode. If it doesn't answer as
   a Token Meter relay, stop and help them check the address.
3. Do they have an invite/pairing code, or should they sign up?
   Follow the server's signup mode. On a `closed` server with no
   code, stop: they need the operator to create their tenant or issue
   an invite.
4. If they have several Muse accounts, which one is this for?

Then:

1. Sign up (`POST /api/v1/signup`, with invite code if required) or
   redeem the code they were given. You receive phone + agent pairing
   codes. (If they signed up in the Android app instead, the app
   shows them the agent pairing code to give you.)
2. Pair yourself with the agent code and create your watcher exactly
   as in Workflow A steps 3–4.
3. Give the user the phone pairing code for the app (server address
   first, then code), unless they already paired in the app.
4. Run one end-to-end test refresh and confirm the numbers match.

## Troubleshooting

- **App can't reach the server:** check DNS, TLS certificate, and
  that `/api/v1/info` answers from the public internet, not just LAN.
- **Pairing code rejected:** codes are single-use and expire in
  2 hours. Mint a fresh one (`make-pairing-code` CLI, admin API, or
  `POST /api/v1/pairing-codes` with an existing phone/writer token).
- **Refresh never completes:** check the watcher is polling the
  correct tenant wake-check URL, the writer token file exists, and
  the relay logs. The app gives up polling after 3 minutes; the
  pending flag stays until a result is published.
- **Cooldown errors:** 60 seconds between completed refreshes, per
  tenant. Wait and retry.
