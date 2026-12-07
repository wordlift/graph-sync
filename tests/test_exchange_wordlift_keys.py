"""Unit tests for scripts/exchange-wordlift-keys.py (KEY-07)."""
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from contextlib import redirect_stdout
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "exchange-wordlift-keys.py"
spec = importlib.util.spec_from_file_location("exchange_wordlift_keys", SCRIPT)
ex = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = ex
spec.loader.exec_module(ex)

OIDC_URL = "https://oidc.example/token?api-version=2.0"
SECRET_KEY = "wle_SECRETvalue123"


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self


def http_error(code, body):
    return urllib.error.HTTPError(ex.TOKEN_EXCHANGE_URL, code, "err", {}, io.BytesIO(json.dumps(body).encode()))


class FakeOpener:
    """Serves OIDC tokens and a scripted list of exchange outcomes."""

    def __init__(self, exchange_outcomes=None, oidc_outcomes=None):
        self.exchange_outcomes = list(exchange_outcomes or [])
        self.oidc_outcomes = list(oidc_outcomes or [])
        self.oidc_requests = []
        self.exchange_requests = []
        self.counter = 0

    def __call__(self, request, timeout):
        if request.full_url.startswith("https://oidc.example"):
            self.oidc_requests.append(request)
            if self.oidc_outcomes:
                outcome = self.oidc_outcomes.pop(0)
                if isinstance(outcome, Exception):
                    raise outcome
            self.counter += 1
            return FakeResponse(json.dumps({"value": f"jwt-{self.counter}"}).encode())
        self.exchange_requests.append(request)
        outcome = self.exchange_outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return FakeResponse(json.dumps(outcome).encode())


def ok(token=SECRET_KEY, key_id="key_1"):
    return {"access_token": token, "key_id": key_id, "expires_in": 21600, "token_type": "N_A"}


class ExchangeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.output = os.path.join(self.tmp.name, "github_output")
        self.env = {
            "INPUT_PROFILE": "default",
            "ACTIONS_ID_TOKEN_REQUEST_URL": OIDC_URL,
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "req-token",
            "RUNNER_TEMP": self.tmp.name,
            "GITHUB_OUTPUT": self.output,
        }
        self.sleeps = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, accounts, opener, **extra):
        env = dict(self.env, INPUT_WORDLIFT_ACCOUNTS=accounts, **extra)
        out = io.StringIO()
        with redirect_stdout(out):
            code = ex.run(env, opener=opener, sleep=self.sleeps.append)
        return code, out.getvalue()

    def keys_file(self):
        if not os.path.exists(self.output):
            return None
        for line in Path(self.output).read_text().splitlines():
            if line.startswith("keys_file="):
                return line.split("=", 1)[1]
        return None

    def test_parse_entries_accepts_profiles_comments_and_rejects_bad_lines(self):
        out = io.StringIO()
        with redirect_stdout(out):
            entries = ex.parse_entries("# comment\n\nWORDLIFT_API_KEY=123\n avalara:WORDLIFT_API_KEY_AV=456 \nbad line\nX=abc\n")
        self.assertEqual(
            [ex.Entry("WORDLIFT_API_KEY", "123"), ex.Entry("WORDLIFT_API_KEY_AV", "456", "avalara")], entries
        )
        self.assertEqual(2, out.getvalue().count("::warning"))
        self.assertIn("line 5", out.getvalue())

    def test_select_entries_prefers_profile_specific_entry(self):
        entries = [ex.Entry("K", "1"), ex.Entry("K", "2", "a"), ex.Entry("L", "3", "b")]
        self.assertEqual([ex.Entry("K", "2", "a")], ex.select_entries(entries, "a"))
        self.assertEqual([ex.Entry("K", "1")], ex.select_entries(entries, "c"))

    def test_account_id_defaults_to_wordlift_api_key(self):
        opener = FakeOpener([ok()])
        code, _ = self.run_script("", opener, INPUT_WORDLIFT_ACCOUNT_ID=" 1507914 ")
        self.assertEqual(0, code)
        self.assertEqual(f"WORDLIFT_API_KEY={SECRET_KEY}\n", Path(self.keys_file()).read_text())
        form = dict(urllib.parse.parse_qsl(opener.exchange_requests[0].data.decode()))
        self.assertEqual("account:1507914", form["audience"])

    def test_account_id_uses_custom_env_and_wins_over_accounts(self):
        opener = FakeOpener([ok("wle_A"), ok("wle_B")])
        code, _ = self.run_script(
            "WORDLIFT_API_KEY_AV=1\nOTHER=2",
            opener,
            INPUT_WORDLIFT_ACCOUNT_ID="3",
            INPUT_WORDLIFT_API_KEY_ENV="WORDLIFT_API_KEY_AV",
        )
        self.assertEqual(0, code)
        audiences = [dict(urllib.parse.parse_qsl(r.data.decode()))["audience"] for r in opener.exchange_requests]
        self.assertEqual(["account:3", "account:2"], audiences)
        self.assertEqual("WORDLIFT_API_KEY_AV=wle_A\nOTHER=wle_B\n", Path(self.keys_file()).read_text())

    def test_account_id_wins_over_profile_scoped_accounts_line(self):
        opener = FakeOpener([ok()])
        self.run_script("default:WORDLIFT_API_KEY=1", opener, INPUT_WORDLIFT_ACCOUNT_ID="3")
        audiences = [dict(urllib.parse.parse_qsl(r.data.decode()))["audience"] for r in opener.exchange_requests]
        self.assertEqual(["account:3"], audiences)

    def test_invalid_account_id_or_env_is_ignored_with_a_warning(self):
        for extra in (
            {"INPUT_WORDLIFT_ACCOUNT_ID": "abc"},
            {"INPUT_WORDLIFT_ACCOUNT_ID": "1", "INPUT_WORDLIFT_API_KEY_ENV": "BAD-NAME"},
        ):
            opener = FakeOpener()
            code, out = self.run_script("", opener, **extra)
            self.assertEqual(0, code)
            self.assertIn("::warning title=graph-sync token exchange::wordlift_", out)
            self.assertIn("No WordLift account selected", out)
            self.assertEqual([], opener.exchange_requests)
            self.assertIsNone(self.keys_file())

    def test_success_writes_masked_key_file_and_logs_no_secret(self):
        opener = FakeOpener([ok()])
        code, out = self.run_script("WORDLIFT_API_KEY=123", opener)
        self.assertEqual(0, code)
        path = self.keys_file()
        self.assertEqual(f"WORDLIFT_API_KEY={SECRET_KEY}\n", Path(path).read_text())
        self.assertEqual(0o600, stat.S_IMODE(os.stat(path).st_mode))
        self.assertIn(f"::add-mask::{SECRET_KEY}", out)
        self.assertIn("::add-mask::jwt-1", out)
        # The only lines carrying secrets are the mask commands.
        for line in out.splitlines():
            if not line.startswith("::add-mask::"):
                self.assertNotIn(SECRET_KEY, line)
                self.assertNotIn("jwt-1", line)
        self.assertIn("key_id key_1", out)

        oidc = opener.oidc_requests[0]
        self.assertEqual(OIDC_URL + "&audience=https%3A%2F%2Fapi.wordlift.io", oidc.full_url)
        self.assertEqual("bearer req-token", oidc.get_header("Authorization"))
        request = opener.exchange_requests[0]
        self.assertEqual("POST", request.get_method())
        self.assertEqual(ex.TOKEN_EXCHANGE_URL, request.full_url)
        self.assertEqual("application/x-www-form-urlencoded", request.get_header("Content-type"))
        form = dict(urllib.parse.parse_qsl(request.data.decode()))
        self.assertEqual(
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "subject_token": "jwt-1",
                "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
                "audience": "account:123",
                "requested_token_type": "urn:wordlift:params:oauth:token-type:api-key",
            },
            form,
        )

    def test_only_selected_profile_is_minted_with_fresh_oidc_token_each(self):
        opener = FakeOpener([ok("wle_c"), ok("wle_a")])
        accounts = "default:K_A=1\nother:K_B=2\nK_C=3"
        self.run_script(accounts, opener)
        audiences = [dict(urllib.parse.parse_qsl(r.data.decode()))["audience"] for r in opener.exchange_requests]
        self.assertEqual(["account:3", "account:1"], audiences)
        subjects = [dict(urllib.parse.parse_qsl(r.data.decode()))["subject_token"] for r in opener.exchange_requests]
        self.assertEqual(["jwt-1", "jwt-2"], subjects)
        self.assertEqual("K_C=wle_c\nK_A=wle_a\n", Path(self.keys_file()).read_text())

    def test_no_selected_entry_does_nothing(self):
        opener = FakeOpener()
        code, out = self.run_script("other:K=1", opener)
        self.assertEqual(0, code)
        self.assertEqual([], opener.oidc_requests)
        self.assertIsNone(self.keys_file())
        self.assertIn("No WordLift account selected", out)

    def test_missing_id_token_permission_falls_back(self):
        opener = FakeOpener()
        env_without_oidc = {k: v for k, v in self.env.items() if not k.startswith("ACTIONS_ID_TOKEN")}
        self.env = env_without_oidc
        code, out = self.run_script("K=1", opener)
        self.assertEqual(0, code)
        self.assertIn("id-token: write", out)
        self.assertIn("::warning", out)
        self.assertIsNone(self.keys_file())

    def test_client_error_falls_back_without_retry_and_reports_problem(self):
        opener = FakeOpener([http_error(400, {"error": "invalid_target", "title": "Bad target", "detail": "x"})])
        code, out = self.run_script("K=1", opener, K="old-secret")
        self.assertEqual(0, code)
        self.assertEqual(1, len(opener.exchange_requests))
        self.assertIn("HTTP 400 invalid_target / Bad target", out)
        self.assertIn("falling back to K from the workflow env", out)
        self.assertNotIn("old-secret", out)
        self.assertIsNone(self.keys_file())

    def test_rate_limit_falls_back_without_retry(self):
        code, out = self.run_script("K=1", FakeOpener([http_error(429, {})]))
        self.assertIn("HTTP 429", out)
        self.assertIn("K is not set here", out)

    def test_server_errors_are_retried_then_succeed(self):
        opener = FakeOpener([http_error(503, {}), urllib.error.URLError("down"), ok()])
        self.run_script("K=1", opener)
        self.assertEqual(3, len(opener.exchange_requests))
        self.assertEqual(3, len(opener.oidc_requests))
        self.assertEqual([2, 4], self.sleeps)
        self.assertIsNotNone(self.keys_file())

    def test_server_errors_exhaust_attempts_and_fall_back(self):
        opener = FakeOpener([http_error(500, {})] * 3)
        _, out = self.run_script("K=1", opener)
        self.assertEqual(3, len(opener.exchange_requests))
        self.assertIn("HTTP 500", out)
        self.assertIsNone(self.keys_file())

    def test_unexpected_response_is_rejected(self):
        for payload in ({"access_token": "not-a-wle-key"}, {"access_token": "wle_a\nX=1"}, {"access_token": "wle_a\n"}, {}, ["x"]):
            with self.subTest(payload=payload):
                _, out = self.run_script("K=1", FakeOpener([payload]))
                self.assertIn("response has no WordLift key", out)
                self.assertIsNone(self.keys_file())

    def test_non_json_error_body(self):
        error = urllib.error.HTTPError(ex.TOKEN_EXCHANGE_URL, 502, "x", {}, io.BytesIO(b"<html>"))
        error2 = urllib.error.HTTPError(ex.TOKEN_EXCHANGE_URL, 400, "x", {}, io.BytesIO(b"<html>"))
        _, out = self.run_script("K=1", FakeOpener([error, error2]))
        self.assertIn("HTTP 400;", out)

    def test_oidc_failures(self):
        cases = [
            (urllib.error.HTTPError(OIDC_URL, 403, "x", {}, io.BytesIO(b"")), "OIDC token request failed: HTTP 403"),
            (urllib.error.URLError("down"), "OIDC token request failed: URLError"),
        ]
        for outcome, expected in cases:
            with self.subTest(expected=expected):
                opener = FakeOpener(oidc_outcomes=[outcome] * 3)
                _, out = self.run_script("K=1", opener)
                self.assertIn(expected, out)
                self.assertEqual([], opener.exchange_requests)

    def test_oidc_response_without_token(self):
        class EmptyOidc(FakeOpener):
            def __call__(self, request, timeout):
                return FakeResponse(b"{}")

        _, out = self.run_script("K=1", EmptyOidc())
        self.assertIn("OIDC token response has no token", out)

    def test_non_object_oidc_response_keeps_earlier_keys(self):
        class Opener(FakeOpener):
            def __call__(self, request, timeout):
                if request.full_url.startswith("https://oidc.example") and self.counter == 1:
                    self.oidc_requests.append(request)
                    return FakeResponse(b"[]")
                return super().__call__(request, timeout)

        _, out = self.run_script("K_A=1\nK_B=2", Opener([ok("wle_a")]))
        self.assertIn("OIDC token response has no token", out)
        self.assertEqual("K_A=wle_a\n", Path(self.keys_file()).read_text())

    def test_unexpected_error_in_one_entry_keeps_others(self):
        class Opener(FakeOpener):
            def __call__(self, request, timeout):
                if self.exchange_requests and request.full_url == ex.TOKEN_EXCHANGE_URL:
                    raise KeyError("boom")
                return super().__call__(request, timeout)

        _, out = self.run_script("K_A=1\nK_B=2", Opener([ok("wle_a")]))
        self.assertIn("unexpected KeyError", out)
        self.assertNotIn("boom", out)
        self.assertEqual("K_A=wle_a\n", Path(self.keys_file()).read_text())

    def test_server_text_cannot_inject_workflow_commands(self):
        title = "x\n::stop-commands::tok\r%"
        _, out = self.run_script("K=1", FakeOpener([http_error(400, {"error": "invalid_grant", "title": title})]))
        self.assertNotIn("\n::stop-commands", out)
        self.assertIn("x%0A::stop-commands::tok%0D%25", out)

    def test_logged_server_fields_are_sanitised(self):
        payload = {"access_token": SECRET_KEY, "key_id": "x\n::stop-commands::t", "expires_in": "1\n::error::y"}
        _, out = self.run_script("K=1", FakeOpener([payload]))
        self.assertNotIn("::stop-commands", out)
        self.assertNotIn("::error", out)
        self.assertIn("key_id unknown, expires_in unknowns", out)

    def test_main_never_fails_on_unexpected_error(self):
        original = ex.run
        ex.run = lambda env: (_ for _ in ()).throw(RuntimeError("boom"))
        try:
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(0, ex.main())
            self.assertIn("RuntimeError", out.getvalue())
        finally:
            ex.run = original


if __name__ == "__main__":
    unittest.main()
