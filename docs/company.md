# Shared / company deployment

One relay can serve a whole team or company. Everyone brings their
own Muse agent; the server only hosts per-person mailboxes, so it
stays tiny (a small VPS is plenty).

## Recommended setup

- Deploy with Docker Compose ([`install.md`](install.md)) on a
  subdomain like `meter.example.com`, reachable over public HTTPS.
  An intranet-only server will not work: agents poll from the cloud.
  If the machine has no public address, expose it through a tunnel
  (e.g. Cloudflare Tunnel) with access controls.
- Signup mode:
  - `invite` for a team: issue invite codes per person or per batch
    (`make-invite <hours> <uses>`), revoke by letting them expire.
  - `open` + `TOKEN_METER_ALLOWED_EMAIL_DOMAIN=example.com` for
    self-signup restricted to company email addresses. Note the
    email is recorded, not verified; use invite mode if you need
    stronger control.
- Onboarding per employee: paste the repo URL to their Muse agent,
  choose "connect", give it the server address and invite code. The
  agent pairs itself and sets up its watcher; the employee pairs the
  phone app. No IT involvement per person after the server is up.

## Operations

- **Backups:** copy the data directory / Docker volume (one SQLite
  file). Restore = put it back and restart.
- **Upgrades:** pull the new image or replace `server.py`, restart.
  The database schema migrates in place.
- **Abuse controls:** per-tenant 60-second refresh cooldown, rate
  limits on signup/pairing, hashed tokens, single-use codes.
- **Removing a person:** revoke their tokens (admin API / database)
  or delete their tenant row; their app and agent stop working
  immediately.

## Trust model — say it plainly

The operator can read every usage snapshot on the server. That is
inherent to a mailbox design without end-to-end encryption. Tell
employees before rollout; anyone uncomfortable can self-host a
personal relay and point the same app at it as another profile.
