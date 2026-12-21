# Connect to an existing Token Meter server

You need: the server address, the Android app, and either a pairing
code, an invite code, or a server that allows open signup.

**Easiest:** paste this repo's URL to your Muse agent. It will ask
for the server address, probe the server, pair itself, set up its
watcher, and hand you the phone pairing code
([`AGENT.md`](AGENT.md), Workflow B).

**Manual:**

1. In the app, enter the server address (e.g. `meter.example.com`)
   and tap Continue. The app shows the server name and signup mode.
2. Pair with your one-time phone pairing code — or sign up in the
   app if the server allows it. Signup shows an **agent pairing
   code**: give that to your Muse agent so it can publish your
   usage. Codes expire after 2 hours.
3. Your agent needs a watcher polling
   `GET /api/v1/tenants/<tenant_id>/wake-check` every 30 seconds and
   publishing results to `POST /api/v1/result` with its writer token.
   The exact agent instructions are in [`AGENT.md`](AGENT.md).
4. Tap Refresh in the app. Fresh numbers usually arrive in under a
   minute.

Privacy note: the server operator can read usage snapshots stored on
the relay. Only connect to servers run by people you trust with that.
