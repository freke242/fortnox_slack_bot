#!/usr/bin/env bash
#
# Local Socket Mode watchdog drill.
#
# Railway containers have no CAP_NET_ADMIN, so a fault cannot be injected
# there. Run the bot image locally with NET_ADMIN, cut the Socket Mode
# traffic while leaving api.slack.com reachable (so the admin alert can be
# sent), and confirm the watchdog exits with code 42 after 180s.
#
# Requirements:
#   - docker (and membership in the docker group)
#   - an env file with real Slack credentials and dummy FORTNOX_* values,
#     TOKEN_STORAGE_READONLY=true and NO DATABASE_URL, e.g.:
#
#       SLACK_BOT_TOKEN=xoxb-...
#       SLACK_SIGNING_SECRET=...
#       SLACK_APP_TOKEN=xapp-...
#       FORTNOX_CLIENT_ID=drill-not-used
#       FORTNOX_CLIENT_SECRET=drill-not-used
#       FORTNOX_ACCESS_TOKEN=drill-not-used
#       FORTNOX_REFRESH_TOKEN=drill-not-used
#       TOKEN_STORAGE_READONLY=true
#       PORT=3000
#       SLACK_ADMIN_CHANNEL_ID=<optional admin id>
#
#   SLACK_ADMIN_CHANNEL_ID must be an id that *this* app can post to. Use a
#   member id (U...) - chat.postMessage opens the DM for you and no im:write
#   scope is needed. A channel id (C.../G...) works if the bot is a member.
#   A DM id (D...) only works when it is the DM between this exact app and
#   that user; the D... that Slack shows when you click your own avatar is
#   your self-DM and always fails with channel_not_found.
#
#   chmod 600 that file and delete it afterwards.
#
# Modes (MODE=...):
#   exit  (default) watchdog exits 42; asserts the platform-restart fallback.
#   exec            watchdog re-executes the process in place (v1.0.2+);
#                   asserts one entrypoint banner, a second app start and the
#                   container still running.
#
# Usage:
#   DRILL_ENV_FILE=/tmp/drill.env ./scripts/drill_watchdog.sh
#   MODE=exec THRESHOLD=30 DRILL_ENV_FILE=/tmp/drill.env ./scripts/drill_watchdog.sh
#
# Exit code: 0 when the expected watchdog action was observed, 1 otherwise.
#
set -euo pipefail

DRILL_ENV_FILE=${DRILL_ENV_FILE:-/tmp/opencode/drill.env}
IMAGE=${IMAGE:-fortnox-bot:drill}
NAME=${NAME:-fortnox-drill}
LOG=${LOG:-/tmp/opencode/drill_container.log}
HEALTH_PORT=${HEALTH_PORT:-3000}
MODE=${MODE:-exit}
THRESHOLD=${THRESHOLD:-180}

case "$MODE" in
    exec|exit) ;;
    *) echo "❌ MODE must be exec or exit (got $MODE)" >&2; exit 2 ;;
esac

if [ ! -r "$DRILL_ENV_FILE" ]; then
    echo "❌ DRILL_ENV_FILE not readable: $DRILL_ENV_FILE" >&2
    exit 2
fi
if ! grep -q '^SLACK_APP_TOKEN=' "$DRILL_ENV_FILE"; then
    echo "❌ $DRILL_ENV_FILE has no SLACK_APP_TOKEN" >&2
    exit 2
fi
if ! grep -q '^TOKEN_STORAGE_READONLY=true' "$DRILL_ENV_FILE"; then
    echo "❌ set TOKEN_STORAGE_READONLY=true in $DRILL_ENV_FILE" >&2
    exit 2
fi
if grep -q '^DATABASE_URL=' "$DRILL_ENV_FILE"; then
    echo "❌ remove DATABASE_URL: the drill must not reach the shared DB" >&2
    exit 2
fi

cleanup() {
    docker rm -f "$NAME" >/dev/null 2>&1 || true
}
trap cleanup EXIT

echo "== build =="
docker build -f deployment/Dockerfile -t "$IMAGE" . >/tmp/drill_build.log 2>&1
tail -2 /tmp/drill_build.log

echo "== run (NET_ADMIN) =="
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" \
    --cap-add=NET_ADMIN \
    --env-file "$DRILL_ENV_FILE" \
    -e WATCHDOG_RESTART_MODE="$MODE" \
    -e SOCKET_WATCHDOG_THRESHOLD_SECONDS="$THRESHOLD" \
    -p "127.0.0.1:${HEALTH_PORT}:${HEALTH_PORT}" \
    "$IMAGE" >/dev/null

echo "== wait for Bolt =="
for _ in $(seq 1 60); do
    if docker logs "$NAME" 2>&1 | grep -q "Bolt app is running"; then
        break
    fi
    sleep 2
done
docker logs "$NAME" 2>&1 | tail -4

echo "== iptables (drill container only; not in the image) =="
docker exec "$NAME" sh -c "apt-get update -qq && apt-get install -y -qq iptables >/dev/null 2>&1"
docker exec "$NAME" iptables --version

sleep 6
echo "== healthz before the fault =="
curl -s "http://127.0.0.1:${HEALTH_PORT}/healthz" || true
echo

echo "== allow slack.com/api.slack.com, drop the rest of :443 =="
API_IPS=$(docker exec "$NAME" python -c \
    "import socket;print(' '.join(sorted(socket.gethostbyname_ex('slack.com')[2])))")
API_IPS6=$(docker exec "$NAME" python -c \
    "import socket
try:
    print(' '.join(sorted({i[4][0] for i in socket.getaddrinfo('slack.com', 443, socket.AF_INET6)})))
except OSError:
    print('')" 2>/dev/null || true)
echo "api ips (v4): $API_IPS"
[ -n "$API_IPS6" ] && echo "api ips (v6): $API_IPS6"

# The alert goes to https://slack.com/api/chat.postMessage, so slack.com must
# stay reachable. Socket Mode lives on the wss-* hosts; if they share an IP
# with slack.com the cut can only be partial, because iptables matches IPs,
# not hostnames. Warn instead of silently producing a flaky drill.
WSS_IPS=$(docker exec "$NAME" python -c \
    "import socket
out=set()
for h in ('wss-primary.slack.com','wss-backup.slack.com'):
    try:
        out.update(socket.gethostbyname_ex(h)[2])
    except OSError:
        pass
print(' '.join(sorted(out)))" 2>/dev/null || true)
echo "wss ips (v4): ${WSS_IPS:-<none>}"
for ip in $WSS_IPS; do
    case " $API_IPS " in
        *" $ip "*) echo "⚠️  $ip serves both slack.com and a wss host - the cut will be partial" ;;
    esac
done
for ip in $API_IPS; do
    docker exec "$NAME" iptables -A OUTPUT -p tcp -d "$ip" --dport 443 -j ACCEPT
done
docker exec "$NAME" iptables -A OUTPUT -p tcp --dport 443 -j DROP

# Block IPv6 as well, otherwise a happy-eyeballs reconnect can slip past the
# IPv4 rules and the drill result becomes timing dependent.
if docker exec "$NAME" sh -c 'command -v ip6tables' >/dev/null 2>&1; then
    for ip in $API_IPS6; do
        docker exec "$NAME" ip6tables -A OUTPUT -p tcp -d "$ip" --dport 443 -j ACCEPT
    done
    docker exec "$NAME" ip6tables -A OUTPUT -p tcp --dport 443 -j DROP
    docker exec "$NAME" ip6tables -S OUTPUT
else
    echo "ip6tables unavailable - IPv6 Slack traffic would not be blocked"
fi

echo "== wait for the watchdog action (max 7 min) =="
for _ in $(seq 1 210); do
    if [ "$MODE" = "exec" ] && docker logs "$NAME" 2>&1 | grep -q "Re-executing"; then
        sleep 8   # let the new process get through startup
        break
    fi
    if [ "$(docker inspect -f '{{.State.Running}}' "$NAME")" != "true" ]; then
        break
    fi
    sleep 2
done

docker logs "$NAME" > "$LOG" 2>&1 || true
echo "== relevant log lines =="
grep -E "watchdog|down|CRITICAL|Admin alert|admin alert|Bolt|restored|Re-executing|Starting Fortnox Slack Bot" "$LOG" | tail -25 || true
echo "full log: $LOG"

if [ "$MODE" = "exec" ]; then
    RUNNING=$(docker inspect -f '{{.State.Running}}' "$NAME")
    BANNERS=$(grep -c "ENTRYPOINT: Starting" "$LOG" || true)
    STARTS=$(grep -c "__main__ - INFO - Starting Fortnox Slack Bot" "$LOG" || true)
    REEXEC=$(grep -c "Re-executing" "$LOG" || true)
    echo "== running=$RUNNING entrypoint_banners=$BANNERS app_starts=$STARTS re-execs=$REEXEC =="
    if [ "$RUNNING" != "true" ] || [ "$BANNERS" -ne 1 ] || [ "$STARTS" -lt 2 ] || [ "$REEXEC" -lt 1 ]; then
        echo "❌ drill failed: expected an in-process re-exec with no container restart" >&2
        exit 1
    fi
    echo "✅ in-process re-exec drill passed"
    exit 0
fi

EXIT_CODE=$(docker inspect -f '{{.State.ExitCode}}' "$NAME")
echo "== exit code: $EXIT_CODE (expected 42) =="

if [ "$EXIT_CODE" != "42" ]; then
    echo "❌ drill failed: expected exit 42" >&2
    exit 1
fi
echo "✅ watchdog drill passed (exit mode)"
