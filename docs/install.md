# Install a Token Meter relay

The relay is a single Python file (stdlib only) with SQLite storage.
It must be reachable over **public HTTPS** — each user's Muse agent
polls it from the cloud. A LAN-only address will not work; use a
tunnel (e.g. Cloudflare Tunnel) for machines without a public address.

## Option 1: Docker Compose (recommended)

Point your domain's DNS at the machine, then:

```bash
git clone <this-repo> token-meter && cd token-meter
cp .env.example .env   # set DOMAIN, SIGNUP_MODE, SERVER_NAME
docker compose up -d
curl https://meter.example.com/api/v1/info
```

Caddy obtains and renews the TLS certificate automatically. Data
lives in the `relay-data` volume; back it up by copying the volume.

Create the first tenant and pairing codes:

```bash
docker compose exec relay python3 server.py init-admin
docker compose exec relay python3 server.py create-tenant "Me"
docker compose exec relay python3 server.py make-invite 168 5
```

## Option 2: systemd + nginx

```bash
sudo install -d -o www-data -g www-data -m 750 /opt/token-meter/data
sudo install -o www-data -g www-data -m 644 relay/server.py /opt/token-meter/
```

Create `/etc/systemd/system/token-meter.service`:

```ini
[Unit]
Description=Token Meter relay
After=network.target

[Service]
User=www-data
Group=www-data
Environment=TOKEN_METER_DIR=/opt/token-meter/data
Environment=TOKEN_METER_HOST=127.0.0.1
Environment=TOKEN_METER_PORT=8791
Environment=TOKEN_METER_SIGNUP_MODE=closed
Environment="TOKEN_METER_SERVER_NAME=Token Meter"
ExecStart=/usr/bin/python3 /opt/token-meter/server.py serve
Restart=always
RestartSec=2
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ReadWritePaths=/opt/token-meter/data

[Install]
WantedBy=multi-user.target
```

Then `systemctl enable --now token-meter` and reverse-proxy your
domain to `127.0.0.1:8791` with TLS (nginx/Caddy/Cloudflare).
CLI commands run as the service user, e.g.:

```bash
sudo runuser -u www-data -- env TOKEN_METER_DIR=/opt/token-meter/data \
  python3 /opt/token-meter/server.py create-tenant "Me"
```

## Configuration

See [`relay/README.md`](../relay/README.md) for all environment
variables. The important one is `TOKEN_METER_SIGNUP_MODE`:
`closed` (personal), `invite` (friends/team), or `open`
(self-signup, optionally with `TOKEN_METER_ALLOWED_EMAIL_DOMAIN`).

## Next steps

Give the phone pairing code to the app and the agent pairing code to
your Muse agent — or paste this repo's URL to your agent and let it
do the connecting ([`AGENT.md`](AGENT.md), Workflow B).
