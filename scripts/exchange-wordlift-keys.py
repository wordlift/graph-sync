#!/usr/bin/env python3
"""Exchange the job's GitHub OIDC token for short-lived WordLift keys (KEY-07).

Reads INPUT_WORDLIFT_ACCOUNT_ID (the selected profile's account, exported as
INPUT_WORDLIFT_API_KEY_ENV, default WORDLIFT_API_KEY) and INPUT_WORDLIFT_ACCOUNTS, one
entry per line: ``[profile:]ENV_VAR=account_id``. Entries without a profile prefix apply
to every profile; prefixed entries, and the account id, apply only to INPUT_PROFILE and
win for the same variable. For each selected entry it requests a fresh GitHub OIDC
token (the exchange refuses a reused ``jti``), calls ``POST /token-exchanges``
(RFC 8693) and writes ``ENV_VAR=wle_...`` to a 0600 file under RUNNER_TEMP. The file
path is published as the ``keys_file`` step output; the run scripts load it.

Any failure leaves the entry out, so the variable the caller already set (the
``WORDLIFT_API_KEY*`` secret) is used as before. The step never fails the job and
never prints a secret value.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional

OIDC_AUDIENCE = "https://api.wordlift.io"
TOKEN_EXCHANGE_URL = "https://api.wordlift.io/token-exchanges"
GRANT_TYPE = "urn:ietf:params:oauth:grant-type:token-exchange"
SUBJECT_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:jwt"
REQUESTED_TOKEN_TYPE = "urn:wordlift:params:oauth:token-type:api-key"
KEY_RE = re.compile(r"^wle_[0-9A-Za-z]+$")  # service-manager ApiKeyFormat: base62
KEY_ID_RE = re.compile(r"^[A-Za-z0-9_]+$")
TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 3

DEFAULT_KEY_ENV = "WORDLIFT_API_KEY"
ENV_VAR_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
ACCOUNT_ID_RE = re.compile(r"[0-9]+")
ENTRY_RE = re.compile(
    rf"^(?:(?P<profile>[A-Za-z0-9_.-]+):)?(?P<env>{ENV_VAR_RE.pattern})=(?P<account>{ACCOUNT_ID_RE.pattern})$"
)


@dataclass(frozen=True)
class Entry:
    env_var: str
    account_id: str
    profile: Optional[str] = None


class ExchangeError(Exception):
    """A failure whose message is safe to log (never contains a token)."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def log(message: str) -> None:
    print(message, flush=True)


def _escape_command_data(value: str) -> str:
    # Workflow command data escaping, so server text cannot inject commands.
    return value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def warn(message: str) -> None:
    log(f"::warning title=graph-sync token exchange::{_escape_command_data(message)}")


def mask(value: str) -> None:
    log(f"::add-mask::{value}")


def parse_entries(raw: str) -> List[Entry]:
    entries: List[Entry] = []
    for number, line in enumerate(raw.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = ENTRY_RE.match(line)
        if not match:
            warn(
                f"wordlift_accounts line {number} is not '[profile:]ENV_VAR=account_id'; "
                "ignoring it"
            )
            continue
        entries.append(Entry(match["env"], match["account"], match["profile"]))
    return entries


def account_id_entry(env: dict) -> Optional[Entry]:
    """The entry of the ``wordlift_account_id`` input, scoped to the selected profile."""
    account_id = env.get("INPUT_WORDLIFT_ACCOUNT_ID", "").strip()
    if not account_id:
        return None
    env_var = env.get("INPUT_WORDLIFT_API_KEY_ENV", "").strip() or DEFAULT_KEY_ENV
    if not ACCOUNT_ID_RE.fullmatch(account_id):
        warn("wordlift_account_id must be digits; ignoring it")
        return None
    if not ENV_VAR_RE.fullmatch(env_var):
        warn("wordlift_api_key_env must be a variable name ([A-Za-z_][A-Za-z0-9_]*); ignoring wordlift_account_id")
        return None
    return Entry(env_var, account_id, env.get("INPUT_PROFILE", ""))


def select_entries(entries: List[Entry], profile: str) -> List[Entry]:
    selected = [e for e in entries if e.profile in (None, profile)]
    # One key per variable: a profile-specific entry wins over a generic one.
    by_var = {}
    for entry in sorted(selected, key=lambda e: e.profile is not None):
        by_var[entry.env_var] = entry
    return list(by_var.values())


Opener = Callable[[urllib.request.Request, float], object]


def _default_opener(request: urllib.request.Request, timeout: float):
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 (fixed https URLs)


def _read_json(response) -> dict:
    with response:
        return json.loads(response.read().decode("utf-8"))


def fetch_oidc_token(env: dict, opener: Opener) -> str:
    url = env["ACTIONS_ID_TOKEN_REQUEST_URL"]
    separator = "&" if "?" in url else "?"
    request = urllib.request.Request(
        f"{url}{separator}audience={urllib.parse.quote(OIDC_AUDIENCE, safe='')}",
        headers={"Authorization": f"bearer {env['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"},
    )
    try:
        body = _read_json(opener(request, TIMEOUT_SECONDS))
    except urllib.error.HTTPError as error:
        raise ExchangeError(f"GitHub OIDC token request failed: HTTP {error.code}", error.code >= 500)
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise ExchangeError(f"GitHub OIDC token request failed: {type(error).__name__}", True)
    token = body.get("value") if isinstance(body, dict) else None
    if not isinstance(token, str) or not token:
        raise ExchangeError("GitHub OIDC token response has no token")
    mask(token)
    return token


def _problem_summary(error: urllib.error.HTTPError) -> str:
    try:
        body = json.loads(error.read().decode("utf-8"))
    except (ValueError, OSError):
        return f"HTTP {error.code}"
    parts = [str(body[k]) for k in ("error", "title") if isinstance(body, dict) and body.get(k)]
    return f"HTTP {error.code}" + (f" {' / '.join(parts)[:200]}" if parts else "")


def exchange(entry: Entry, subject_token: str, opener: Opener) -> dict:
    body = urllib.parse.urlencode(
        {
            "grant_type": GRANT_TYPE,
            "subject_token": subject_token,
            "subject_token_type": SUBJECT_TOKEN_TYPE,
            "audience": f"account:{entry.account_id}",
            "requested_token_type": REQUESTED_TOKEN_TYPE,
        }
    ).encode("ascii")
    request = urllib.request.Request(
        TOKEN_EXCHANGE_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
    )
    try:
        payload = _read_json(opener(request, TIMEOUT_SECONDS))
    except urllib.error.HTTPError as error:
        raise ExchangeError(_problem_summary(error), error.code >= 500)
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise ExchangeError(f"request failed: {type(error).__name__}", True)
    key = payload.get("access_token") if isinstance(payload, dict) else None
    if not isinstance(key, str) or not KEY_RE.fullmatch(key):
        raise ExchangeError("response has no WordLift key")
    mask(key)
    return payload


def mint(entry: Entry, env: dict, opener: Opener, sleep: Callable[[float], None]) -> dict:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            # A fresh OIDC token per attempt: the exchange refuses a reused jti.
            return exchange(entry, fetch_oidc_token(env, opener), opener)
        except ExchangeError as error:
            if not error.retryable or attempt == MAX_ATTEMPTS:
                raise
            sleep(2 ** attempt)
    raise AssertionError("unreachable")


def write_keys_file(keys: dict, runner_temp: str) -> str:
    fd, path = tempfile.mkstemp(prefix="wordlift-keys-", suffix=".env", dir=runner_temp or None)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        for name, value in keys.items():
            handle.write(f"{name}={value}\n")
    os.chmod(path, 0o600)
    return path


def run(env: dict, opener: Opener = _default_opener, sleep: Callable[[float], None] = time.sleep) -> int:
    entries = parse_entries(env.get("INPUT_WORDLIFT_ACCOUNTS", ""))
    entries += filter(None, [account_id_entry(env)])
    entries = select_entries(entries, env.get("INPUT_PROFILE", ""))
    if not entries:
        log("No WordLift account selected for this profile; using the existing WORDLIFT_API_KEY* variables.")
        return 0

    if not env.get("ACTIONS_ID_TOKEN_REQUEST_URL") or not env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN"):
        warn(
            "GitHub OIDC is unavailable (the workflow needs 'permissions: id-token: write'); "
            "falling back to the existing WORDLIFT_API_KEY* variables, if any"
        )
        return 0

    keys = {}
    for entry in entries:
        try:
            payload = mint(entry, env, opener, sleep)
        except Exception as error:  # noqa: BLE001 - one entry's failure must not drop the others
            reason = str(error) if isinstance(error, ExchangeError) else f"unexpected {type(error).__name__}"
            warn(
                f"token exchange failed for {entry.env_var} (account {entry.account_id}): {reason}; "
                f"falling back to {entry.env_var} from the workflow env (typically a secret)"
                + ("" if env.get(entry.env_var) else f"; {entry.env_var} is not set here, so worai may fail")
            )
            continue
        keys[entry.env_var] = payload["access_token"]
        # Only log server fields of a known shape, so they cannot carry workflow commands.
        key_id = payload.get("key_id")
        key_id = key_id if isinstance(key_id, str) and KEY_ID_RE.fullmatch(key_id) else "unknown"
        expires_in = payload.get("expires_in")
        expires_in = expires_in if isinstance(expires_in, int) and not isinstance(expires_in, bool) else "unknown"
        log(
            f"Exchanged GitHub OIDC token for a WordLift key in {entry.env_var} "
            f"(account {entry.account_id}, key_id {key_id}, expires_in {expires_in}s)."
        )

    if keys:
        path = write_keys_file(keys, env.get("RUNNER_TEMP", ""))
        output = env.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as handle:
                handle.write(f"keys_file={path}\n")
    return 0


def main() -> int:
    try:
        return run(dict(os.environ))
    except Exception as error:  # noqa: BLE001 - never fail the sync over the exchange
        warn(f"token exchange skipped after {type(error).__name__}; using the existing WORDLIFT_API_KEY* variables, if any")
        return 0


if __name__ == "__main__":
    sys.exit(main())
