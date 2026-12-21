#!/usr/bin/env python3
"""
Seed or deliberately replace the stored Fortnox tokens from environment vars.

Normal startup already seeds token storage when it is empty
(``TokenManager.initialize_from_env``). This script covers the other case:
storage exists but the refresh token is dead (``invalid_grant``) and you need
to replace it on purpose.

Safety rules:
  * Without ``--replace`` it refuses to touch non-empty storage (exit 2).
  * The env refresh token is validated by one real refresh *before* anything
    is written; Fortnox rotates the token on refresh, so the response is
    saved. A stale env token therefore fails without destroying the working
    stored token.
  * ``--dry-run`` never calls Fortnox and never writes.
  * Refuses to run when ``TOKEN_STORAGE_READONLY=true``.

Usage:
    python scripts/bootstrap_tokens.py --dry-run
    python scripts/bootstrap_tokens.py              # empty storage only
    python scripts/bootstrap_tokens.py --replace    # overwrite existing

Exit codes: 0 success, 1 failure, 2 refused.
"""
import argparse
import base64
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

# Load .env before importing modules that read environment variables at import
load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import requests  # noqa: E402

from src.token_manager import TokenManager  # noqa: E402

TOKEN_URL = "https://apps.fortnox.se/oauth-v1/token"
EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_REFUSED = 2


def _tail(value):
    return f"...{value[-4:]}" if value else "<none>"


def _describe_storage(tm):
    info = tm.get_storage_info()
    tokens = tm.load_stored_tokens()
    print(f"Storage:      {info.get('storage_type')} "
          f"({info.get('environment', 'unknown')})")
    if info.get("token_file"):
        print(f"Token file:   {info['token_file']}")
    if tokens:
        print(f"Stored token: present (refresh {_tail(tokens.get('refresh_token'))})")
    else:
        print("Stored token: none")
    return tokens


def _refresh(client_id, client_secret, refresh_token):
    """Exchange the env refresh token for a new pair. Returns the JSON body."""
    credentials = base64.b64encode(
        f"{client_id}:{client_secret}".encode()
    ).decode()
    response = requests.post(
        TOKEN_URL,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Basic {credentials}",
        },
        data={
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=45,
    )
    if response.status_code != 200:
        body = response.text[:300]
        try:
            error = response.json().get("error")
        except Exception:
            error = None
        raise RuntimeError(
            f"Token refresh failed: HTTP {response.status_code}"
            f"{f' ({error})' if error else ''}: {body}"
        )
    payload = response.json()
    if not payload.get("access_token") or not payload.get("refresh_token"):
        raise RuntimeError("Token refresh response is missing tokens")
    return payload


def _save_fallback(new_tokens):
    """Write the rotated pair to a local file if storage write fails."""
    volume = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    target = Path(volume) / "fortnox_tokens.bootstrap.json" if volume else \
        PROJECT_ROOT / "fortnox_tokens.bootstrap.json"
    target.write_text(json.dumps(new_tokens, indent=2))
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return target


def main():
    parser = argparse.ArgumentParser(
        description="Seed or replace Fortnox tokens from environment variables."
    )
    parser.add_argument(
        "--replace", action="store_true",
        help="overwrite existing storage (required when tokens already exist)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="show what would happen without calling Fortnox or writing"
    )
    args = parser.parse_args()

    tm = TokenManager()

    if tm.readonly:
        print("❌ TOKEN_STORAGE_READONLY=true - refusing to write tokens.")
        print("   Run this against the production service, not staging/local.")
        return EXIT_REFUSED

    print("Fortnox token bootstrap")
    print("=" * 60)
    existing = _describe_storage(tm)

    if args.dry_run:
        if existing and not args.replace:
            print()
            print("Dry run: storage is not empty. A real run would refuse")
            print("unless --replace is passed.")
        else:
            action = "replace existing tokens" if existing else "seed empty storage"
            print()
            print(f"Dry run: would {action} using FORTNOX_REFRESH_TOKEN "
                  f"{_tail(os.environ.get('FORTNOX_REFRESH_TOKEN'))}.")
        print("No Fortnox call made; nothing written.")
        return EXIT_OK

    if existing and not args.replace:
        print()
        print("❌ Tokens already exist in storage. Refusing to overwrite.")
        print("   Re-run with --replace if the stored refresh token is dead")
        print("   and the FORTNOX_REFRESH_TOKEN env var holds a fresh one.")
        return EXIT_REFUSED

    client_id = os.environ.get("FORTNOX_CLIENT_ID")
    client_secret = os.environ.get("FORTNOX_CLIENT_SECRET")
    env_refresh = os.environ.get("FORTNOX_REFRESH_TOKEN")

    missing = [name for name, value in (
        ("FORTNOX_CLIENT_ID", client_id),
        ("FORTNOX_CLIENT_SECRET", client_secret),
        ("FORTNOX_REFRESH_TOKEN", env_refresh),
    ) if not value]
    if missing:
        print(f"❌ Missing environment variable(s): {', '.join(missing)}")
        return EXIT_FAILURE

    print()
    print("Validating env refresh token with Fortnox (this rotates it)...")
    try:
        payload = _refresh(client_id, client_secret, env_refresh)
    except Exception as e:
        print(f"❌ {e}")
        print("   Stored tokens were NOT modified.")
        return EXIT_FAILURE

    new_access = payload["access_token"]
    new_refresh = payload["refresh_token"]
    print(f"✅ Refresh succeeded (new refresh {_tail(new_refresh)}, "
          f"expires in {payload.get('expires_in', '?')}s)")

    if not tm.save_tokens(new_access, new_refresh):
        fallback = _save_fallback({"access_token": new_access,
                                   "refresh_token": new_refresh})
        print("❌ Failed to write tokens to configured storage.")
        print(f"   New tokens were saved to {fallback} so they are not lost.")
        print("   Copy that file out, fix storage, then rerun.")
        return EXIT_FAILURE

    print(f"✅ Tokens written to {tm.get_storage_info().get('storage_type')} storage")
    print(f"   Refresh token tail: {_tail(new_refresh)}")
    print("   Restart the bot so it picks up the new pair.")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
