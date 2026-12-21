# AGENTS.md

Two kinds of agents read this repository:

- **A user's personal agent setting up Token Meter** (install or
  connect): follow [`docs/AGENT.md`](docs/AGENT.md). Ask install vs
  connect first; do not modify this codebase.
- **A coding agent contributing code:** read on.

## Project layout

- `relay/` — Python 3 stdlib-only server, SQLite storage.
  `relay/server.py` is the whole service; `relay/tests/` has
  end-to-end tests (`python3 relay/tests/test_relay.py`).
- `android/` — framework-only Kotlin app, no third-party
  dependencies, INTERNET permission only, manual refresh only.
- `docs/` — user and agent documentation. `docs/AGENT.md` is a
  product surface: keep its workflows accurate when APIs change.

## Conventions

- No new runtime dependencies without discussion; stdlib-first is a
  feature (trivial self-hosting).
- Tokens and codes are stored hashed, never logged, never printed
  except once at creation.
- API changes must update `relay/README.md`, `docs/AGENT.md`, and
  the Android app together. Bump `VERSION` in `relay/server.py` and
  the app version when the wire format changes.
- Run the relay tests before submitting; add tests for new endpoints.
- Never commit personal infrastructure details (domains, IPs, tenant
  ids, tokens) — examples use `meter.example.com`.
