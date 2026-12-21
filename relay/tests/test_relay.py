#!/usr/bin/env python3
"""End-to-end tests for the multi-tenant relay. Stdlib only.

Run: python3 -m unittest discover -s relay/tests -v   (from repo root)
 or: python3 relay/tests/test_relay.py
"""

import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

RELAY_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_server(tmpdir, signup_mode="invite", cooldown="60", email_domain=""):
    os.environ["TOKEN_METER_DIR"] = tmpdir
    os.environ["TOKEN_METER_SIGNUP_MODE"] = signup_mode
    os.environ["TOKEN_METER_COOLDOWN"] = cooldown
    os.environ["TOKEN_METER_ALLOWED_EMAIL_DOMAIN"] = email_domain
    spec = importlib.util.spec_from_file_location(
        f"relay_server_{signup_mode}_{cooldown}_{email_domain}",
        os.path.join(RELAY_DIR, "server.py"),
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.init_db()
    return module


class RelayCase(unittest.TestCase):
    signup_mode = "invite"
    cooldown = "60"
    email_domain = ""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="token-meter-test-")
        self.server_mod = load_server(
            self.tmpdir, self.signup_mode, self.cooldown, self.email_domain)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.server_mod.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, method, path, body=None, token=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if data:
            req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode())

    def admin_token(self):
        with self.server_mod.db() as conn:
            token = self.server_mod.mint_token(conn, None, "admin")
            conn.commit()
        return token

    def make_tenant(self, admin):
        status, body = self.call(
            "POST", "/api/v1/admin/tenants", {"display_name": "Test"}, admin)
        self.assertEqual(status, 201, body)
        return body

    def pair(self, code):
        status, body = self.call("POST", "/api/v1/pair", {"code": code})
        self.assertEqual(status, 200, body)
        return body


class TestInfoAndClosedSignup(RelayCase):
    signup_mode = "closed"

    def test_info(self):
        status, body = self.call("GET", "/api/v1/info")
        self.assertEqual(status, 200)
        self.assertEqual(body["service"], "token-meter")
        self.assertEqual(body["signup_mode"], "closed")
        status, body = self.call("GET", "/.well-known/token-meter.json")
        self.assertEqual(status, 200)
        self.assertEqual(body["service"], "token-meter")

    def test_closed_signup_denied(self):
        status, body = self.call("POST", "/api/v1/signup", {"display_name": "X"})
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "signup_closed")


class TestInviteFlow(RelayCase):
    def test_invite_signup_pair_refresh_result(self):
        admin = self.admin_token()
        status, invite = self.call(
            "POST", "/api/v1/admin/invites", {"hours": 1, "max_uses": 1}, admin)
        self.assertEqual(status, 201, invite)

        status, body = self.call(
            "POST", "/api/v1/signup", {"invite_code": "WRONG-CODE"})
        self.assertEqual(status, 403)

        status, tenant = self.call("POST", "/api/v1/signup", {
            "invite_code": invite["invite_code"], "display_name": "Alice"})
        self.assertEqual(status, 201, tenant)
        tenant_id = tenant["tenant_id"]

        # Invite is single-use by default.
        status, body = self.call("POST", "/api/v1/signup", {
            "invite_code": invite["invite_code"], "display_name": "Bob"})
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "invite_code_exhausted")

        phone = self.pair(tenant["phone_pairing_code"])
        self.assertEqual(phone["role"], "phone")
        # Pairing code is single-use.
        status, _ = self.call(
            "POST", "/api/v1/pair", {"code": tenant["phone_pairing_code"]})
        self.assertEqual(status, 403)

        agent = self.pair(tenant["agent_pairing_code"])
        self.assertEqual(agent["role"], "writer")

        # Refresh -> wake-check -> result -> usage.
        status, refresh = self.call("POST", "/api/v1/refresh", {}, phone["token"])
        self.assertEqual(status, 202, refresh)
        status, wake = self.call(
            "GET", f"/api/v1/tenants/{tenant_id}/wake-check")
        self.assertEqual(status, 200)
        self.assertTrue(wake["pending"])
        self.assertEqual(wake["request_id"], refresh["request_id"])

        # Phone token cannot publish results; writer cannot refresh/read.
        usage = {"plan": "free", "weekly_used_percent": 12,
                 "weekly_reset_text": "Dec 28 at 4:12 PM JST",
                 "additional_used_percent": 0,
                 "additional_remaining_tokens": 16000000000,
                 "additional_remaining_text": "16B"}
        status, _ = self.call("POST", "/api/v1/result",
                              {"request_id": refresh["request_id"],
                               "usage": usage}, phone["token"])
        self.assertEqual(status, 401)
        status, _ = self.call("POST", "/api/v1/refresh", {}, agent["token"])
        self.assertEqual(status, 401)
        status, _ = self.call("GET", "/api/v1/usage", token=agent["token"])
        self.assertEqual(status, 401)

        # Wrong request id is rejected.
        status, _ = self.call("POST", "/api/v1/result",
                              {"request_id": "nope", "usage": usage},
                              agent["token"])
        self.assertEqual(status, 409)

        status, result = self.call("POST", "/api/v1/result",
                                   {"request_id": refresh["request_id"],
                                    "usage": usage}, agent["token"])
        self.assertEqual(status, 200, result)

        status, got = self.call("GET", "/api/v1/usage", token=phone["token"])
        self.assertEqual(status, 200)
        self.assertFalse(got["pending"])
        self.assertEqual(got["usage"]["weekly_used_percent"], 12)
        self.assertEqual(got["usage"]["additional_remaining_text"], "16B")

        # Cooldown after completion.
        status, body = self.call("POST", "/api/v1/refresh", {}, phone["token"])
        self.assertEqual(status, 429)
        self.assertEqual(body["error"], "cooldown")


class TestTenantIsolation(RelayCase):
    def test_tenants_cannot_see_each_other(self):
        admin = self.admin_token()
        a = self.make_tenant(admin)
        b = self.make_tenant(admin)
        phone_a = self.pair(a["phone_pairing_code"])
        agent_a = self.pair(a["agent_pairing_code"])
        phone_b = self.pair(b["phone_pairing_code"])

        status, refresh = self.call("POST", "/api/v1/refresh", {}, phone_a["token"])
        self.assertEqual(status, 202)
        usage = {"plan": "free", "weekly_used_percent": 42}
        status, _ = self.call("POST", "/api/v1/result",
                              {"request_id": refresh["request_id"],
                               "usage": usage}, agent_a["token"])
        self.assertEqual(status, 200)

        # B's phone token only ever resolves to B's mailbox.
        status, got_b = self.call("GET", "/api/v1/usage", token=phone_b["token"])
        self.assertEqual(status, 200)
        self.assertEqual(got_b["tenant_id"], b["tenant_id"])
        self.assertIsNone(got_b["usage"])

        # B's wake-check shows nothing pending; unknown tenant 404s.
        status, wake_b = self.call(
            "GET", f"/api/v1/tenants/{b['tenant_id']}/wake-check")
        self.assertFalse(wake_b["pending"])
        status, _ = self.call("GET", "/api/v1/tenants/nope/wake-check")
        self.assertEqual(status, 404)

        # Admin endpoints reject tenant tokens.
        status, _ = self.call("GET", "/api/v1/admin/tenants",
                              token=phone_a["token"])
        self.assertEqual(status, 401)


class TestOpenSignupDomain(RelayCase):
    signup_mode = "open"
    email_domain = "example.com"

    def test_domain_allowlist(self):
        status, body = self.call("POST", "/api/v1/signup",
                                 {"email": "x@other.com"})
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "email_domain_not_allowed")
        status, body = self.call("POST", "/api/v1/signup",
                                 {"email": "x@example.com",
                                  "display_name": "X"})
        self.assertEqual(status, 201, body)
        self.assertIn("phone_pairing_code", body)
        self.assertIn("agent_pairing_code", body)


class TestTokenLifecycle(RelayCase):
    cooldown = "0"

    def test_mint_code_and_revoke_self(self):
        admin = self.admin_token()
        tenant = self.make_tenant(admin)
        phone = self.pair(tenant["phone_pairing_code"])

        # Paired phone can mint a code for a second phone.
        status, minted = self.call("POST", "/api/v1/pairing-codes",
                                   {"role": "phone"}, phone["token"])
        self.assertEqual(status, 201, minted)
        phone2 = self.pair(minted["pairing_code"])
        status, _ = self.call("GET", "/api/v1/usage", token=phone2["token"])
        self.assertEqual(status, 200)

        # Revoking self kills only that token.
        status, _ = self.call("DELETE", "/api/v1/tokens/self",
                              token=phone2["token"])
        self.assertEqual(status, 200)
        status, _ = self.call("GET", "/api/v1/usage", token=phone2["token"])
        self.assertEqual(status, 401)
        status, _ = self.call("GET", "/api/v1/usage", token=phone["token"])
        self.assertEqual(status, 200)

    def test_invalid_usage_rejected(self):
        admin = self.admin_token()
        tenant = self.make_tenant(admin)
        agent = self.pair(tenant["agent_pairing_code"])
        status, body = self.call(
            "POST", "/api/v1/result",
            {"request_id": None, "usage": {"weekly_used_percent": 900}},
            agent["token"])
        self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
