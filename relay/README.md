# Token Meter relay

Multi-tenant mailbox between Token Meter phone apps and each user's own
Muse agent. One tenant = one Muse account. Python 3 stdlib only,
SQLite storage, no dependencies.

## Run

```bash
TOKEN_METER_DIR=./data \
TOKEN_METER_SIGNUP_MODE=closed \
TOKEN_METER_SERVER_NAME="My meter" \
python3 relay/server.py serve        # 127.0.0.1:8791 by default
```

Put a TLS reverse proxy (nginx/Caddy/Cloudflare Tunnel) in front for
anything beyond localhost: agents poll the wake-check endpoint from
Meta's cloud, so the relay must be reachable over public HTTPS.

First-run setup:

```bash
python3 relay/server.py init-admin          # prints admin token once
python3 relay/server.py create-tenant "Me"  # tenant id + pairing codes
python3 relay/server.py make-invite 168 5   # invite code, 7 days, 5 uses
python3 relay/server.py make-pairing-code TENANT_ID phone|writer [hours]
```

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `TOKEN_METER_DIR` | `./data` | SQLite database directory |
| `TOKEN_METER_HOST` / `TOKEN_METER_PORT` | `127.0.0.1` / `8791` | bind address |
| `TOKEN_METER_SERVER_NAME` | `Token Meter` | shown by `/api/v1/info` and the app |
| `TOKEN_METER_SIGNUP_MODE` | `closed` | `closed` \| `invite` \| `open` |
| `TOKEN_METER_ALLOWED_EMAIL_DOMAIN` | _(none)_ | e.g. `example.com` for company use |
| `TOKEN_METER_COOLDOWN` | `60` | seconds between completed refreshes, per tenant |

## API

All JSON, `Cache-Control: no-store`. Bearer tokens are stored hashed.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/info` | public | server name, version, signup mode |
| GET | `/.well-known/token-meter.json` | public | same payload |
| POST | `/api/v1/signup` | invite/open | create tenant, returns phone + agent pairing codes |
| POST | `/api/v1/pair` | pairing code | exchange code for a phone or writer token |
| GET | `/api/v1/tenants/{id}/wake-check` | public | `{pending, request_id}` only |
| GET | `/api/v1/usage` | phone | latest snapshot for the token's tenant |
| POST | `/api/v1/refresh` | phone | request a fresh check (202, or 429 cooldown) |
| POST | `/api/v1/result` | writer | publish `{request_id, usage}` |
| POST | `/api/v1/pairing-codes` | phone\|writer | mint a code to add a device/agent |
| DELETE | `/api/v1/tokens/self` | phone\|writer | revoke own token |
| POST/GET | `/api/v1/admin/tenants` | admin | create/list tenants |
| POST | `/api/v1/admin/invites` | admin | create invite code |
| POST | `/api/v1/admin/tenants/{id}/pairing-codes` | admin | mint pairing code |

Usage payload fields: `plan`, `weekly_used_percent`, `weekly_reset_text`,
`additional_used_percent`, `additional_remaining_tokens`,
`additional_remaining_text`.

## Security notes

- Tokens and codes are stored as SHA-256 hashes; pairing/invite codes
  are single-use (invites may allow N uses), expire, and are rate-limited.
- Tenant ids are unguessable; the public wake-check reveals only that a
  refresh is pending, never usage or identity.
- Phone and writer tokens are separate and individually revocable.
- The operator can read usage snapshots stored on the relay. Self-host
  for privacy; tell shared-server users this plainly.

## Tests

```bash
python3 relay/tests/test_relay.py
```
