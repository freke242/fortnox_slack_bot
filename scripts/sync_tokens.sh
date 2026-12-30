#!/bin/bash
# Sync Fortnox tokens from Railway production to a local file
#
# Postgres is the authoritative token store. This script runs a small Python
# snippet inside the production container (over `railway ssh`) that reads the
# single row from `fortnox_tokens` and prints it as JSON. It does not touch the
# Fortnox API, so it can never rotate or invalidate the live pair.
#
# Since v1.0.5 the bot no longer needs the `/data` volume (ticket 024); nothing
# here depends on a file on a volume.
#
# Prerequisites:
# - Railway CLI installed and linked (`railway login`, `railway link`)
# - `DATABASE_URL` set on the production service (it always is)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
TOKEN_FILE="${PROJECT_ROOT}/fortnox_tokens.json"
LOCAL_PYTHON="${PROJECT_ROOT}/venv/bin/python3"
SERVICE="${SYNC_SERVICE:-production}"

echo "🔄 Fetching Fortnox tokens from Railway ${SERVICE} (Postgres)..."
echo ""

# Check if Railway CLI is installed
if ! command -v railway &> /dev/null; then
    echo "❌ Railway CLI not found"
    echo ""
    echo "Install it first:"
    echo "  npm i -g @railway/cli"
    echo "  OR"
    echo "  curl -fsSL https://railway.app/install.sh | sh"
    echo ""
    exit 1
fi

TMP_ERR="$(mktemp)"
TMP_PY="$(mktemp)"
TMP_OUT="$(mktemp)"
cleanup() {
    rm -f "$TMP_ERR" "$TMP_PY" "$TMP_OUT"
}
trap cleanup EXIT

cat > "$TMP_PY" <<'PY'
import json
import os
import sys

import psycopg2

url = os.environ.get("DATABASE_URL")
if not url:
    sys.exit("DATABASE_URL is not set in the container")

conn = psycopg2.connect(url)
try:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT access_token, refresh_token FROM fortnox_tokens WHERE id = 1"
        )
        row = cur.fetchone()
finally:
    conn.close()

if not row:
    sys.exit("no token row in Postgres (fortnox_tokens id=1)")

print(json.dumps({"access_token": row[0], "refresh_token": row[1]}))
PY

if ! railway ssh --service "$SERVICE" -- python - < "$TMP_PY" > "$TMP_OUT" 2>"$TMP_ERR"; then
    echo "❌ Failed to read tokens from ${SERVICE}"
    echo ""
    cat "$TMP_ERR"
    exit 1
fi

TOKENS_JSON="$(cat "$TMP_OUT")"

if [ -z "$TOKENS_JSON" ]; then
    echo "❌ Failed to retrieve tokens from ${SERVICE}"
    exit 1
fi

# Ensure local Python is available for JSON parsing (prefer project venv)
if [ ! -x "$LOCAL_PYTHON" ]; then
    if command -v python3 &> /dev/null; then
        LOCAL_PYTHON="python3"
    else
        echo "❌ Python 3 not found"
        echo "   Run: python3 -m venv venv && ./venv/bin/pip install -r requirements.txt"
        exit 1
    fi
fi

# Validate JSON
REFRESH_TOKEN=$(echo "$TOKENS_JSON" | "$LOCAL_PYTHON" -c "import sys, json; data=json.load(sys.stdin); print(data.get('refresh_token',''))" 2>/dev/null)

if [ -z "$REFRESH_TOKEN" ]; then
    echo "❌ Invalid token format from ${SERVICE}"
    exit 1
fi

# Save to local file (private from the moment it exists)
umask 077
printf '%s\n' "$TOKENS_JSON" > "${TOKEN_FILE}.tmp"
chmod 600 "${TOKEN_FILE}.tmp"
mv "${TOKEN_FILE}.tmp" "$TOKEN_FILE"

echo "✅ Token sync complete!"
echo "   Saved to: ${TOKEN_FILE} (mode 600)"
echo "   Refresh token ends with: ...${REFRESH_TOKEN: -3}"
echo "   You can now run the bot locally with fresh tokens"
