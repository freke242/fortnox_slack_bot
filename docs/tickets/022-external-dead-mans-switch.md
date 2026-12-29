# 022 — External dead-man's switch (scheduled GitHub Action)

**Status:** Open
**Priority:** P2
**Type:** Operations / observability
**Depends on:** nothing (independent of the bot release)
**Related:** [021](021-socket-mode-wedge-root-cause.md) (wedge),
[023](023-watchdog-in-process-reexec.md) (in-process restart)

## Problem

Everything inside the container can only report while the container runs.
On 2026-12-28/29 two failure modes proved that is not enough:

| Date | Failure | Detection |
|---|---|---|
| 2026-12-22 → 12-28 | production deaf (Socket Mode wedge), process alive | none for 6 d 20 h |
| 2026-12-29 | watchdog exited 42 correctly, Railway failed to start the replacement (volume attach) and stopped the deployment | one admin alert at 02:29, then nothing for 3 h 24 min |

The admin alert in the second case arrived **before** the restart failed, so
it did not describe the actual outage. Nothing outside Railway watches the
service.

Railway itself does not retry a start that fails on the volume handover: the
deployment is marked `CRASHED` and stopped, and the retry policy applies to
container crashes, not to failed starts. Railway documents that only one
deployment can be mounted to a volume at a time, so a slow or stuck handover
is a known transient — a redeploy of the same commit normally works, which is
exactly what fixed the 05:54 recovery.

## Proposal

A scheduled GitHub Actions workflow that checks the production service and
redeploys it when Railway has stopped it.

```
schedule: '*/30 * * * *'   # best effort, GitHub may delay under load
+ workflow_dispatch        # manual run
```

Logic:

1. `railway service status --service production --environment production --json`
   (CLI v5.x) → read `status`, `stopped`, `deploymentId`.
2. If `stopped == true` **or** `status` is `CRASHED`/`FAILED`, run
   `railway redeploy --service production --yes`.
3. Also redeploy when the latest deployment has been `BUILDING`/`DEPLOYING`
   for more than ~15 minutes with no running instance — a hung volume attach
   shows as a deployment stuck mid-start, not as `CRASHED` (Railway support
   threads describe deploys hanging at "Creating containers").
4. If the redeploy fails, fail the job so GitHub's failure notification
   reaches the operator.
5. Print the previous status and the new deployment id; keep the output
   short enough for the run summary.

A "SUCCESS but deaf" container is **not** detectable this way (no public
domain for `/healthz`); [023](023-watchdog-in-process-reexec.md) and the
in-container watchdog cover that case.

A larger `healthcheckTimeout` does **not** help a failed start: the default
is already 300 s, and the 2026-12-29 replacement never reached the entrypoint
(no `ENTRYPOINT` banner), so no healthcheck was ever served. The volume
handover has no configurable timeout.

## Credential

- A Railway **project token** for the production environment (Settings →
  Tokens), stored as the repository secret `RAILWAY_TOKEN`.
- Scope: it can deploy the bot project. It must live **only** in GitHub
  Actions, never in the bot's environment. This is acceptable because a
  GitHub Action is out-of-band; the reason project tokens were rejected for
  the usage line ([020](020-railway-usage-in-status.md)) was putting a
  credential *inside the bot*, not using one elsewhere.
- Pin `railway` to a fixed version in the workflow and run it with
  `--json`; never pipe its output into `head`/`grep -q` (SIGABRT, see
  `docs/AGENTS.md`).

## Cost / schedule

- GitHub bills Actions minutes rounded up per job. A 30-minute cadence is
  ~1 440 runs/month ≈ 1 440 minutes — inside the 2 000 free minutes but
  close. A 15-minute cadence would exceed it.
- Alternatives if minutes matter: a free cron service (cron-job.org,
  healthchecks.io ping) calling the Railway GraphQL API, or a self-hosted
  runner. The workflow should be easy to swap for either because the logic
  is just "status → redeploy".

## Why not now

- [023](023-watchdog-in-process-reexec.md) removes the container restart
  from the wedge path entirely, which makes a stopped production service
  much less likely. The external check is the second net, not the first.
- It adds a deploy-capable secret to the repository, so it deserves its own
  review rather than riding along with a bug-fix release.

## Acceptance criteria

- [ ] Workflow file with `schedule` + `workflow_dispatch`, pinned CLI
      version, minimal `permissions:`.
- [ ] `RAILWAY_TOKEN` stored as a repository secret (not an env var in
      Railway); documented in `docs/RAILWAY_DEPLOYMENT.md`.
- [ ] A dry run against the current (healthy) production service reports
      "running" and exits 0 without redeploying.
- [ ] A simulated stopped deployment (redeploy a stopped staging?) results
      in one redeploy and a green run.
- [ ] Failure notification reaches the operator (GitHub email or a Slack
      webhook).
- [ ] `docs/AGENTS.md` describes the check, the token and how to rotate it.
