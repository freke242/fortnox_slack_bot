# 021 — Socket Mode wedge: fix the root cause upstream (`BrokenPipeError` loop)

**Status:** Open
**Priority:** P1
**Type:** Upstream dependency / correctness
**Blocked on:** a `slack_sdk` release that contains
[python-slack-sdk#2269](https://github.com/slackapi/python-slack-sdk/pull/2269)
(merged 2026-12-21, not in 3.53.0 — released 2026-12-18).
**Mitigated by:** [001](001-socket-mode-watchdog.md) (watchdog + admin
alert), [023](023-watchdog-in-process-reexec.md) (in-place re-exec, so no
container restart) and the Railway `ALWAYS` restart policy (fallback only).
Mitigation costs one process restart per wedge; it does not stop the wedge.

## Problem

Both services wedge into a permanent Socket Mode reconnect loop:

```
Starting to receive messages from a new connection (session id: …)
on_error invoked (… error: BrokenPipeError, message: [Errno 32] Broken pipe)
The connection has been closed (…)
… every 10 s, forever
```

The process stays up, the token-refresh scheduler keeps working, Railway
shows `SUCCESS`, and nothing is delivered to Slack. Only a restart
recovers it. The watchdog cures it, but every recurrence costs ~3 minutes
of silence (180 s threshold + restart), and without a restart policy that
never gives up the service simply stops.

## Evidence (2026-12-22 → 2026-12-28)

Staging (`v1.0.1`, watchdog):

| Metric | Value |
|---|---|
| BrokenPipe storms | 12 |
| Self-recovered within ~30 s | 8 |
| Wedged past 180 s → watchdog restart | 4 (12-23 07:18, 12-27 07:16, 12-27 23:22, 12-28 01:52) |
| Admin alerts delivered | 4 |
| Outcome | 4th exit exhausted `ON_FAILURE` max 3 → container stopped 18 h |

Production (`v1.0.0`, no watchdog):

| Metric | Value |
|---|---|
| First wedge | 2026-12-22 00:27 UTC, ~9 h after deploy `6b1b7687` |
| Error rate while wedged | ~347 `BrokenPipeError`/hour for 6 d 20 h |
| Visible symptom | none: process alive, tokens refreshing, no alert |
| Recovery | manual redeploy 2026-12-28 20:17 UTC (`9e8c044d`) |
| 2026-12-29 | wedged again at 02:26; watchdog exited 42 correctly, then Railway stopped the deployment when the replacement container hung on the volume attach (down 3 h 24 min) → [023](023-watchdog-in-process-reexec.md) |

Both wedges follow a normal Slack endpoint rotation (the SDK logs a session
per ~5 h). Most rotations reconnect cleanly; the failure appears when the
first read on the replacement socket raises `EPIPE`.

## Root cause (upstream, confirmed)

[python-slack-sdk#2268](https://github.com/slackapi/python-slack-sdk/issues/2268),
also filed as [bolt-python#1669](https://github.com/slackapi/bolt-python/issues/1669):

- `Connection.run_until_completion` runs on the long-lived
  `current_session_runner` thread, while new connections are opened on the
  monitor thread.
- A dropped TLS connection leaves
  `error:0A000126:SSL routines::unexpected eof while reading` on that
  thread's OpenSSL error queue. Python's `ssl` module never clears it.
- Every later `SSLSocket.recv()` **on the same thread**, even on a brand-new
  healthy socket, re-raises `BrokenPipeError`. The receive thread never
  handshakes, so the queue is never cleared. Restarting the process is the
  only reliable cure.

Fix: [#2269 "start a fresh reader on reconnect"](https://github.com/slackapi/python-slack-sdk/pull/2269)
— each connection gets a fresh reader thread, and the runner only starts it
after the previous reader exits. Upstream test: 0/10 → 10/10 first-frame
delivery after forced broken pipe.

Released versions checked on 2026-12-28: `slack_sdk` 3.53.0 (2026-12-18) is
the latest on PyPI and its `socket_mode/builtin/` is byte-identical to
3.52.0 for the relevant files, i.e. **the fix is not released yet**.

## Two-tier plan

We do not wait for the PyPI release. **Plan A** replaces the client;
**Plan B** is a fallback if the drill exposes a problem with it.

### Plan A — switch to the `websocket_client` adapter (preferred)

[026](026-websocket-client-adapter.md): `slack_bolt` already ships a
first-party adapter on `slack_sdk.socket_mode.websocket_client`, which starts
a **fresh thread per session** (verified in the installed 3.52.0 source) —
the same property PR #2269 brings to `builtin`. One dependency
(`websocket-client>=1.9.2,<2` on Python ≥ 3.10) and a one-line import change,
both from PyPI.

**Shipped in v1.0.4 (2026-12-29)**: all four drill cases green, including a
90 s sustained cut with automatic recovery and no watchdog trip. Promoted to
production on 2026-12-30 after the builtin client caused another 2 h 33 m
outage; staging had survived the same Slack disruption on the adapter.

### Plan B — version-guarded local patch (only if Plan A fails)

Keep `builtin` and patch the OpenSSL error queue locally, applied only when
`slack_sdk.__version__ == "3.52.0"` **and** the expected internals exist.
On any other version: log CRITICAL ("patch skipped — remove the module") and
run unpatched. Deliberately **not** an `assert`: a version bump must not turn
into a crash loop. Unit test the guard with a bumped version.

Rejected: pinning PR #2269's `git+https://…@sha` in `requirements.txt`. It
pulls `git` into the build, bypasses wheels, breaks hash pinning, and couples
every deploy to GitHub availability.

### Drill matrix (both plans)

| Case | Expected |
|---|---|
| Brief cut | watchdog trips → re-exec → second app start, one entrypoint banner |
| Sustained cut > 60 s | watchdog quiet at 180 s; client reconnects on its own after restore; exactly one new session, no duplicates |
| `SIGTERM` | clean exit inside the drain window; no SIGKILL wait |
| `exit` fallback | exit code 42 unchanged |

## Eventual fix (when a release exists)

1. Check PyPI for a release published after 2026-12-21 and diff its
   `slack_sdk/socket_mode/builtin/client.py` against 3.53.0 for the fresh
   reader (`_receive_thread`, `_receive_messages`).
2. Bump the pin in `requirements.txt` (and `slack-bolt` if its constraint
   requires it); keep `slack_bolt` on a compatible version.
3. Add a regression test in `tests/unit/` that drives
   `SocketModeClient._run_current_session` with two sessions and a fake
   socket raising `BrokenPipeError` on the first read, asserting the second
   session's reader delivers a frame (mirrors upstream
   `test_reconnect_does_not_reuse_the_failed_receive_thread`).
4. Deploy to staging, confirm a rotation cycle passes without storms over a
   few days; then production.
5. **Only then** consider whether the watchdog threshold can be raised or
   the alert relaxed. Keep the watchdog: it also covers Slack-side outages,
   DNS failures and the SDK's other reconnect bugs.

### Alternative if no release appears

Backport #2269 into the image (vendored patch applied at import, or a small
`src/socket_mode_patch.py` installed before `App` is constructed), tested
against the same regression test. Prefer the released fix; a vendored patch
of an SDK internals file is higher maintenance.

**Do not** settle for `ERR_clear_error()` alone unless the fresh-reader
approach proves insufficient: it addresses the stale OpenSSL queue but
still reuses the long-lived thread that the upstream patch retires.

## Monitoring gap that this incident exposed

A watchdog can only alert while the process is alive. When Railway stops the
service (retry budget exhausted) nothing is left to send a message, so
production was silent for 6 d 20 h with no notification. Options, in order of
cost:

1. ✅ Railway healthcheck on `/healthz` (returns 503 when the socket is down)
   — catches a deaf-but-alive process, not a stopped container.
   **Done 2026-12-28**: both services now use `healthcheckType: HTTP`,
   `healthcheckPath: /healthz`, restart policy `ALWAYS`.
2. An external dead-man's switch (a scheduled GitHub Action or an uptime
   service hitting `/healthz`). Requires a public domain or a tunnel; the
   service currently has none.
3. Accept it, with `ALWAYS` keeping the container running and the in-process
   watchdog alerting on every wedge.

Option 1 is cheap and complements the watchdog; the healthcheck path is not
configured yet.

## Acceptance criteria

- [ ] `slack_sdk` pinned to a release containing #2269 (or the patch is
      vendored and tested).
- [ ] Regression test fails on 3.53.0 and passes with the fix.
- [ ] Staging survives ≥ 72 h with no `BrokenPipeError` storm.
- [ ] Production runs the fixed SDK; watch the first 24 h of rotations.
- [x] Railway healthcheck path set to `/healthz` (2026-12-28).
- [ ] This ticket and [011](011-release-v1-0-1.md) updated with the outcome.
