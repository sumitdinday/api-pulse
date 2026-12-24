# API Pulse: interview walkthrough

**30-second overview:** API Pulse is a local reliability-monitoring prototype. A scheduler sends actual HTTP GET requests to three safe synthetic service endpoints, captures HTTP status and response-header latency, and stores observations in SQLite. The dashboard computes rolling uptime and average successful response time. When a service fails, one incident opens; successful recovery resolves it, and repeated failure does not create duplicate incidents.

## Demo sequence

1. Open the dashboard and run a check; show all local services HTTP 200 and the latest latency.
2. Simulate checkout outage; HTTP 503 appears, red history bar and one open incident.
3. Run checks twice during outage; point out that incident count stays one.
4. Restore checkout; incident resolved and uptime includes failure samples.
5. Restart server; demonstrate history persistence. Open /docs and show the API contracts.

## Questions to understand

- Why SQLite? Easy single-file persistence for a single-process prototype. For multi-instance monitoring use a transactional server database and distributed job coordination.
- What prevents overlapping check batches? The asyncio lock serializes whole batches. Inside a batch, probes run concurrently using asyncio.gather, avoiding unnecessarily sequential I/O. It is not a distributed lock.
- How is incident deduplication safe? Each check and incident state transition is in one BEGIN IMMEDIATE transaction, and the database enforces a unique open incident per monitor with a partial index.
- What counts as success? HTTP 2xx only. Redirects are not followed. A timeout or connection failure has null status code, failed health classification and an error string.
- What is uptime? Percentage of the latest 30 successful observations. It is not an exact time-weighted service level objective, especially with manual checks.
- Why a fixed target allowlist? Monitoring arbitrary URLs can become SSRF. These are exact local fixture paths, literal 127.0.0.1, a startup-configured port, no proxy or redirect, and no caller control over destination. A real external monitor needs operator-approved target registration, DNS and address validation, and further egress safeguards.
- How would you scale it? Store monitors/observations in Postgres, run scheduled jobs on independent workers, add retries with backoff, duration thresholds, authentication, retention policy, and alerting.
- What did tests verify? Core API workflows and persistence, error paths, bounds and allowlist, rolling calculations, plus a live local server that automatically records HTTP 200/503 and incident recovery. Static routes and JS syntax were checked; do not claim browser E2E unless actually run.

## Personal extension ideas

- Add an incident duration field using timestamps and a duration report, then cover it with tests.
- Add sample counts configurable per dashboard view while bounding server queries.
- Add a retry threshold requiring two failures before incident creation, with tests for transient failures and recovery.
- Add authenticated admin controls (do not deploy an unauthenticated fixture-control app).

Review code before presenting: be transparent that this is an AI-assisted prototype, then explain your own run, review and any modifications you actually made.
