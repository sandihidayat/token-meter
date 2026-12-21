#!/usr/bin/env python3
"""Token Meter relay: multi-tenant mailbox between phone apps and Muse agents.

One tenant = one Muse account = one mailbox (pending flag + usage snapshot).
Each tenant has separate hashed tokens per role:
  phone   read usage, request refresh        (held by the Android app)
  writer  publish usage result               (held by the user's Muse agent)
An operator admin token manages tenants and invites.

Signup modes (TOKEN_METER_SIGNUP_MODE): closed | invite | open.

API (JSON, Cache-Control: no-store):
  GET    /api/v1/info                          public server discovery
  GET    /.well-known/token-meter.json         same payload
  POST   /api/v1/signup                        create tenant (invite/open)
  POST   /api/v1/pair                          pairing code -> token
  GET    /api/v1/tenants/{id}/wake-check       public, pending only
  GET    /api/v1/usage                         phone token
  POST   /api/v1/refresh                       phone token
  POST   /api/v1/result                        writer token
  POST   /api/v1/pairing-codes                 phone|writer: mint a code
  DELETE /api/v1/tokens/self                   revoke own token
  POST   /api/v1/admin/tenants                 admin token
  GET    /api/v1/admin/tenants                 admin token
  POST   /api/v1/admin/invites                 admin token
  POST   /api/v1/admin/tenants/{id}/pairing-codes   admin token

CLI:
  server.py serve
  server.py init-admin                 print a new admin token (once)
  server.py create-tenant [name]       print tenant id + pairing codes
  server.py make-invite [hours] [uses]
  server.py make-pairing-code TENANT_ID phone|writer [hours]

Stdlib only. SQLite storage in $TOKEN_METER_DIR (default ./data).
Binds $TOKEN_METER_HOST:$TOKEN_METER_PORT (default 127.0.0.1:8791);
put a TLS reverse proxy in front for anything beyond localhost.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import uuid
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "0.2.0"
MIN_APP_VERSION = "0.2.0"

BASE_DIR = os.environ.get("TOKEN_METER_DIR", os.path.join(os.getcwd(), "data"))
DB_PATH = os.path.join(BASE_DIR, "token-meter.db")
HOST = os.environ.get("TOKEN_METER_HOST", "127.0.0.1")
PORT = int(os.environ.get("TOKEN_METER_PORT", "8791"))
SERVER_NAME = os.environ.get("TOKEN_METER_SERVER_NAME", "Token Meter")
SIGNUP_MODE = os.environ.get("TOKEN_METER_SIGNUP_MODE", "closed").lower()
ALLOWED_EMAIL_DOMAIN = os.environ.get("TOKEN_METER_ALLOWED_EMAIL_DOMAIN", "").lower().strip()
COOLDOWN_SECS = int(os.environ.get("TOKEN_METER_COOLDOWN", "60"))
PAIRING_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no I, L, O, 0, 1
MAX_BODY = 16384

LOCK = threading.Lock()
RATE = defaultdict(deque)


# ---------------------------------------------------------------- storage

def db():
    os.makedirs(BASE_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS tenants (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                created_epoch REAL NOT NULL,
                pending INTEGER NOT NULL DEFAULT 0,
                request_id TEXT,
                requested_at TEXT,
                completed_request_id TEXT,
                updated_at TEXT,
                last_completed_epoch REAL NOT NULL DEFAULT 0,
                usage_json TEXT
            );
            CREATE TABLE IF NOT EXISTS tokens (
                token_hash TEXT PRIMARY KEY,
                tenant_id TEXT REFERENCES tenants(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('phone','writer','admin')),
                label TEXT NOT NULL DEFAULT '',
                created_epoch REAL NOT NULL,
                last_used_epoch REAL,
                revoked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS pairing_codes (
                code_hash TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('phone','writer')),
                expires_epoch REAL NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS invites (
                code_hash TEXT PRIMARY KEY,
                label TEXT NOT NULL DEFAULT '',
                expires_epoch REAL NOT NULL,
                max_uses INTEGER NOT NULL DEFAULT 1,
                uses INTEGER NOT NULL DEFAULT 0
            );
            """
        )


# ---------------------------------------------------------------- helpers

def sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_code(code):
    return "".join(ch for ch in str(code).upper() if ch.isalnum())


def make_code():
    raw = "".join(secrets.choice(PAIRING_ALPHABET) for _ in range(8))
    return f"{raw[:4]}-{raw[4:]}"


def new_tenant_id():
    # Unguessable: the wake-check URL contains it and is polled unauthenticated.
    return secrets.token_urlsafe(18)


def new_token():
    return secrets.token_urlsafe(32)


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime())


def rate_ok(ip, bucket, limit_per_min):
    now = time.time()
    q = RATE[(ip, bucket)]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= limit_per_min:
        return False
    q.append(now)
    return True


def create_tenant(conn, name="", email=""):
    tenant_id = new_tenant_id()
    conn.execute(
        "INSERT INTO tenants (id, name, email, created_epoch) VALUES (?,?,?,?)",
        (tenant_id, name[:120], email[:200], time.time()),
    )
    return tenant_id


def mint_pairing_code(conn, tenant_id, role, hours=2.0):
    code = make_code()
    conn.execute(
        "INSERT INTO pairing_codes (code_hash, tenant_id, role, expires_epoch)"
        " VALUES (?,?,?,?)",
        (sha256(normalize_code(code)), tenant_id, role, time.time() + hours * 3600),
    )
    return code


def mint_token(conn, tenant_id, role, label=""):
    token = new_token()
    conn.execute(
        "INSERT INTO tokens (token_hash, tenant_id, role, label, created_epoch)"
        " VALUES (?,?,?,?,?)",
        (sha256(token), tenant_id, role, label[:120], time.time()),
    )
    return token


def tenant_pairing_codes(conn, tenant_id):
    return {
        "phone_pairing_code": mint_pairing_code(conn, tenant_id, "phone"),
        "agent_pairing_code": mint_pairing_code(conn, tenant_id, "writer"),
        "pairing_codes_expire_hours": 2,
    }


def validate_usage(usage):
    """Return an error string, or None if the usage payload is acceptable."""
    if not isinstance(usage, dict):
        return "usage must be an object"
    for field in ("weekly_used_percent", "additional_used_percent"):
        value = usage.get(field)
        if value is not None and (not isinstance(value, (int, float))
                                  or isinstance(value, bool)
                                  or not 0 <= value <= 100):
            return f"{field} must be a number 0-100"
    remaining = usage.get("additional_remaining_tokens")
    if remaining is not None and (not isinstance(remaining, int)
                                  or isinstance(remaining, bool)
                                  or remaining < 0):
        return "additional_remaining_tokens must be a non-negative integer"
    for field in ("plan", "weekly_reset_text", "additional_remaining_text"):
        value = usage.get(field)
        if value is not None and (not isinstance(value, str) or len(value) > 200):
            return f"{field} must be a short string"
    return None


def info_payload():
    return {
        "service": "token-meter",
        "version": VERSION,
        "server_name": SERVER_NAME,
        "signup_mode": SIGNUP_MODE,
        "min_app_version": MIN_APP_VERSION,
        "features": ["profiles", "invite", "agent-pairing"],
    }


# ---------------------------------------------------------------- handler

class Handler(BaseHTTPRequestHandler):
    server_version = f"token-meter/{VERSION}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # Method + path only; never headers (tokens) or query strings.
        path = self.path.split("?", 1)[0]
        # Tenant ids in wake-check URLs are capability-like; redact them.
        path = re.sub(r"/tenants/[^/]+/", "/tenants/<id>/", path)
        print(f"{self.client_address[0]} {self.command} {path}", flush=True)

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def drain_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if 0 < length <= MAX_BODY:
            self.rfile.read(length)

    def auth(self, conn, roles):
        """Return token row if bearer token is valid for one of roles."""
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        token = header[7:].strip()
        if not token:
            return None
        row = conn.execute(
            "SELECT * FROM tokens WHERE token_hash = ? AND revoked = 0",
            (sha256(token),),
        ).fetchone()
        if row is None or row["role"] not in roles:
            return None
        conn.execute(
            "UPDATE tokens SET last_used_epoch = ? WHERE token_hash = ?",
            (time.time(), row["token_hash"]),
        )
        conn.commit()
        return row

    # -- GET -------------------------------------------------------------

    def do_GET(self):
        ip = self.client_address[0]
        path = self.path.split("?", 1)[0]
        if path in ("/api/v1/info", "/.well-known/token-meter.json"):
            if not rate_ok(ip, "info", 120):
                return self.send_json(429, {"error": "rate_limited"})
            return self.send_json(200, info_payload())
        match = re.fullmatch(r"/api/v1/tenants/([^/]+)/wake-check", path)
        if match:
            if not rate_ok(ip, "wake", 240):
                return self.send_json(429, {"error": "rate_limited"})
            with LOCK, db() as conn:
                row = conn.execute(
                    "SELECT pending, request_id FROM tenants WHERE id = ?",
                    (match.group(1),),
                ).fetchone()
            if row is None:
                return self.send_json(404, {"error": "unknown_tenant"})
            return self.send_json(200, {
                "pending": bool(row["pending"]),
                "request_id": row["request_id"] if row["pending"] else None,
            })
        if path == "/api/v1/usage":
            if not rate_ok(ip, "usage", 120):
                return self.send_json(429, {"error": "rate_limited"})
            with LOCK, db() as conn:
                token = self.auth(conn, ("phone",))
                if token is None:
                    return self.send_json(401, {"error": "unauthorized"})
                row = conn.execute(
                    "SELECT * FROM tenants WHERE id = ?", (token["tenant_id"],)
                ).fetchone()
            return self.send_json(200, {
                "tenant_id": row["id"],
                "pending": bool(row["pending"]),
                "request_id": row["request_id"],
                "completed_request_id": row["completed_request_id"],
                "requested_at": row["requested_at"],
                "updated_at": row["updated_at"],
                "usage": json.loads(row["usage_json"]) if row["usage_json"] else None,
            })
        if path == "/api/v1/admin/tenants":
            with LOCK, db() as conn:
                if self.auth(conn, ("admin",)) is None:
                    return self.send_json(401, {"error": "unauthorized"})
                rows = conn.execute(
                    "SELECT id, name, email, created_epoch, pending, updated_at"
                    " FROM tenants ORDER BY created_epoch"
                ).fetchall()
            return self.send_json(200, {"tenants": [dict(r) for r in rows]})
        return self.send_json(404, {"error": "not_found"})

    # -- POST ------------------------------------------------------------

    def do_POST(self):
        ip = self.client_address[0]
        path = self.path.split("?", 1)[0]
        routes = {
            "/api/v1/signup": self.post_signup,
            "/api/v1/pair": self.post_pair,
            "/api/v1/refresh": self.post_refresh,
            "/api/v1/result": self.post_result,
            "/api/v1/pairing-codes": self.post_pairing_codes,
            "/api/v1/admin/tenants": self.post_admin_tenants,
            "/api/v1/admin/invites": self.post_admin_invites,
        }
        if path in routes:
            return routes[path](ip)
        match = re.fullmatch(r"/api/v1/admin/tenants/([^/]+)/pairing-codes", path)
        if match:
            return self.post_admin_pairing_codes(ip, match.group(1))
        return self.send_json(404, {"error": "not_found"})

    def post_signup(self, ip):
        if not rate_ok(ip, "signup", 10):
            return self.send_json(429, {"error": "rate_limited"})
        payload = self.read_json_body()
        if not isinstance(payload, dict):
            return self.send_json(400, {"error": "expected JSON object"})
        if SIGNUP_MODE == "closed":
            return self.send_json(403, {"error": "signup_closed"})
        email = str(payload.get("email", "")).strip().lower()
        if ALLOWED_EMAIL_DOMAIN:
            if not email.endswith("@" + ALLOWED_EMAIL_DOMAIN):
                return self.send_json(403, {"error": "email_domain_not_allowed"})
        with LOCK, db() as conn:
            if SIGNUP_MODE == "invite":
                code = payload.get("invite_code", "")
                invite = conn.execute(
                    "SELECT * FROM invites WHERE code_hash = ?",
                    (sha256(normalize_code(code)),),
                ).fetchone()
                if invite is None:
                    return self.send_json(403, {"error": "invalid_invite_code"})
                if time.time() > invite["expires_epoch"]:
                    return self.send_json(403, {"error": "invite_code_expired"})
                if invite["uses"] >= invite["max_uses"]:
                    return self.send_json(403, {"error": "invite_code_exhausted"})
                conn.execute(
                    "UPDATE invites SET uses = uses + 1 WHERE code_hash = ?",
                    (invite["code_hash"],),
                )
            tenant_id = create_tenant(
                conn,
                name=str(payload.get("display_name", "")),
                email=email,
            )
            codes = tenant_pairing_codes(conn, tenant_id)
            conn.commit()
        return self.send_json(201, {"tenant_id": tenant_id, **codes})

    def post_pair(self, ip):
        if not rate_ok(ip, "pair", 20):
            return self.send_json(429, {"error": "rate_limited"})
        payload = self.read_json_body()
        if not isinstance(payload, dict) or not payload.get("code"):
            return self.send_json(400, {"error": "expected {code}"})
        code_hash = sha256(normalize_code(payload["code"]))
        with LOCK, db() as conn:
            row = conn.execute(
                "SELECT * FROM pairing_codes WHERE code_hash = ?", (code_hash,)
            ).fetchone()
            if row is None:
                return self.send_json(403, {"error": "invalid_pairing_code"})
            if time.time() > row["expires_epoch"]:
                conn.execute("DELETE FROM pairing_codes WHERE code_hash = ?",
                             (code_hash,))
                conn.commit()
                return self.send_json(403, {"error": "pairing_code_expired"})
            # The code itself identifies tenant+role, so a wrong code cannot
            # be attributed for attempt counting; rate limiting covers abuse.
            conn.execute("DELETE FROM pairing_codes WHERE code_hash = ?",
                         (code_hash,))  # single use
            token = mint_token(conn, row["tenant_id"], row["role"],
                               label=str(payload.get("device_label", "")))
            conn.commit()
            tenant_id, role = row["tenant_id"], row["role"]
        return self.send_json(200, {
            "paired": True,
            "tenant_id": tenant_id,
            "role": role,
            "token": token,
        })

    def post_refresh(self, ip):
        if not rate_ok(ip, "refresh", 20):
            return self.send_json(429, {"error": "rate_limited"})
        self.drain_body()
        with LOCK, db() as conn:
            token = self.auth(conn, ("phone",))
            if token is None:
                return self.send_json(401, {"error": "unauthorized"})
            row = conn.execute(
                "SELECT * FROM tenants WHERE id = ?", (token["tenant_id"],)
            ).fetchone()
            if row["pending"]:
                return self.send_json(202, {
                    "pending": True,
                    "request_id": row["request_id"],
                    "requested_at": row["requested_at"],
                    "already_pending": True,
                })
            wait = COOLDOWN_SECS - (time.time() - row["last_completed_epoch"])
            if row["last_completed_epoch"] and wait > 0:
                return self.send_json(429, {
                    "error": "cooldown",
                    "retry_after_seconds": int(wait) + 1,
                    "updated_at": row["updated_at"],
                })
            request_id = uuid.uuid4().hex
            requested_at = iso_now()
            conn.execute(
                "UPDATE tenants SET pending = 1, request_id = ?, requested_at = ?"
                " WHERE id = ?",
                (request_id, requested_at, row["id"]),
            )
            conn.commit()
        return self.send_json(202, {
            "pending": True,
            "request_id": request_id,
            "requested_at": requested_at,
        })

    def post_result(self, ip):
        if not rate_ok(ip, "result", 60):
            return self.send_json(429, {"error": "rate_limited"})
        payload = self.read_json_body()
        if not isinstance(payload, dict) or "usage" not in payload:
            return self.send_json(400, {"error": "expected {request_id, usage}"})
        error = validate_usage(payload["usage"])
        if error:
            return self.send_json(400, {"error": error})
        with LOCK, db() as conn:
            token = self.auth(conn, ("writer",))
            if token is None:
                return self.send_json(401, {"error": "unauthorized"})
            row = conn.execute(
                "SELECT * FROM tenants WHERE id = ?", (token["tenant_id"],)
            ).fetchone()
            request_id = payload.get("request_id")
            if row["pending"] and request_id != row["request_id"]:
                return self.send_json(409, {
                    "error": "request_id_mismatch",
                    "pending_request_id": row["request_id"],
                })
            completed = request_id or row["request_id"]
            updated_at = iso_now()
            conn.execute(
                "UPDATE tenants SET pending = 0, request_id = NULL,"
                " completed_request_id = ?, updated_at = ?,"
                " last_completed_epoch = ?, usage_json = ? WHERE id = ?",
                (completed, updated_at, time.time(),
                 json.dumps(payload["usage"], ensure_ascii=False), row["id"]),
            )
            conn.commit()
        return self.send_json(200, {
            "pending": False,
            "completed_request_id": completed,
            "updated_at": updated_at,
        })

    def post_pairing_codes(self, ip):
        """A paired phone or agent mints a code to add another device/agent."""
        if not rate_ok(ip, "mint", 20):
            return self.send_json(429, {"error": "rate_limited"})
        payload = self.read_json_body()
        if not isinstance(payload, dict) or payload.get("role") not in ("phone", "writer"):
            return self.send_json(400, {"error": "expected {role: phone|writer}"})
        with LOCK, db() as conn:
            token = self.auth(conn, ("phone", "writer"))
            if token is None:
                return self.send_json(401, {"error": "unauthorized"})
            code = mint_pairing_code(conn, token["tenant_id"], payload["role"])
            conn.commit()
        return self.send_json(201, {
            "role": payload["role"],
            "pairing_code": code,
            "expires_hours": 2,
        })

    def post_admin_tenants(self, ip):
        payload = self.read_json_body() or {}
        with LOCK, db() as conn:
            if self.auth(conn, ("admin",)) is None:
                return self.send_json(401, {"error": "unauthorized"})
            tenant_id = create_tenant(
                conn,
                name=str(payload.get("display_name", "")),
                email=str(payload.get("email", "")).strip().lower(),
            )
            codes = tenant_pairing_codes(conn, tenant_id)
            conn.commit()
        return self.send_json(201, {"tenant_id": tenant_id, **codes})

    def post_admin_invites(self, ip):
        payload = self.read_json_body() or {}
        hours = float(payload.get("hours", 168))
        max_uses = int(payload.get("max_uses", 1))
        with LOCK, db() as conn:
            if self.auth(conn, ("admin",)) is None:
                return self.send_json(401, {"error": "unauthorized"})
            code = make_code()
            conn.execute(
                "INSERT INTO invites (code_hash, label, expires_epoch, max_uses)"
                " VALUES (?,?,?,?)",
                (sha256(normalize_code(code)), str(payload.get("label", ""))[:120],
                 time.time() + hours * 3600, max(1, max_uses)),
            )
            conn.commit()
        return self.send_json(201, {
            "invite_code": code, "expires_hours": hours, "max_uses": max_uses,
        })

    def post_admin_pairing_codes(self, ip, tenant_id):
        payload = self.read_json_body() or {}
        role = payload.get("role", "phone")
        if role not in ("phone", "writer"):
            return self.send_json(400, {"error": "expected {role: phone|writer}"})
        with LOCK, db() as conn:
            if self.auth(conn, ("admin",)) is None:
                return self.send_json(401, {"error": "unauthorized"})
            exists = conn.execute(
                "SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)
            ).fetchone()
            if exists is None:
                return self.send_json(404, {"error": "unknown_tenant"})
            code = mint_pairing_code(conn, tenant_id, role)
            conn.commit()
        return self.send_json(201, {
            "tenant_id": tenant_id, "role": role,
            "pairing_code": code, "expires_hours": 2,
        })

    # -- DELETE ----------------------------------------------------------

    def do_DELETE(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/tokens/self":
            with LOCK, db() as conn:
                token = self.auth(conn, ("phone", "writer"))
                if token is None:
                    return self.send_json(401, {"error": "unauthorized"})
                conn.execute(
                    "UPDATE tokens SET revoked = 1 WHERE token_hash = ?",
                    (token["token_hash"],),
                )
                conn.commit()
            return self.send_json(200, {"revoked": True})
        return self.send_json(404, {"error": "not_found"})


# ---------------------------------------------------------------- CLI

def cli(argv):
    init_db()
    command = argv[1] if len(argv) > 1 else "serve"
    if command == "serve":
        if SIGNUP_MODE not in ("closed", "invite", "open"):
            print(f"invalid TOKEN_METER_SIGNUP_MODE: {SIGNUP_MODE}", file=sys.stderr)
            return 2
        server = ThreadingHTTPServer((HOST, PORT), Handler)
        print(f"token-meter relay {VERSION} on {HOST}:{PORT}, "
              f"signup_mode={SIGNUP_MODE}, dir={BASE_DIR}", flush=True)
        server.serve_forever()
        return 0
    with db() as conn:
        if command == "init-admin":
            token = mint_token(conn, None, "admin", label="cli")
            conn.commit()
            print(token)
            print("Store this admin token safely; it is shown only once.",
                  file=sys.stderr)
            return 0
        if command == "create-tenant":
            tenant_id = create_tenant(conn, name=argv[2] if len(argv) > 2 else "")
            codes = tenant_pairing_codes(conn, tenant_id)
            conn.commit()
            print(json.dumps({"tenant_id": tenant_id, **codes}, indent=2))
            return 0
        if command == "make-invite":
            hours = float(argv[2]) if len(argv) > 2 else 168
            max_uses = int(argv[3]) if len(argv) > 3 else 1
            code = make_code()
            conn.execute(
                "INSERT INTO invites (code_hash, expires_epoch, max_uses)"
                " VALUES (?,?,?)",
                (sha256(normalize_code(code)), time.time() + hours * 3600,
                 max(1, max_uses)),
            )
            conn.commit()
            print(code)
            return 0
        if command == "make-pairing-code":
            if len(argv) < 4 or argv[3] not in ("phone", "writer"):
                print("usage: make-pairing-code TENANT_ID phone|writer [hours]",
                      file=sys.stderr)
                return 2
            exists = conn.execute(
                "SELECT 1 FROM tenants WHERE id = ?", (argv[2],)
            ).fetchone()
            if exists is None:
                print("unknown tenant", file=sys.stderr)
                return 1
            hours = float(argv[4]) if len(argv) > 4 else 2
            code = mint_pairing_code(conn, argv[2], argv[3], hours)
            conn.commit()
            print(code)
            return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(cli(sys.argv))
