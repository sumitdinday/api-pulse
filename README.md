# API Pulse — local API reliability monitoring

A runnable portfolio prototype of a reliability console: monitor three synthetic HTTP endpoints, measure response times, track rolling uptime, and open/resolve incidents automatically. It uses **FastAPI**, **SQLite**, **HTTPX** and a responsive HTML/CSS/JavaScript dashboard. No paid APIs, cloud deployment, secrets or external network traffic are needed.

## Demo in two minutes

Python 3.10+:

```sh
cd apipulse   # project root
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
python -m uvicorn apipulse.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. Wait for the first scheduled probes or click **Run checks now**. All three local fixture services should become operational. Click **Simulate demo outage** on Checkout; the fixture returns HTTP 503, the checker measures the actual local response and an incident opens. Click **Restore demo service**; successful response closes the incident. Restart the app and observe persisted history. The dashboard polls its read endpoint every five seconds; the monitor runs every 20 seconds by default. All endpoint data is synthetic. No example measurements are invented: a fresh workspace starts unknown.

For a non-default port, set matching values in both places:

```sh
APIPULSE_PORT=8765 APIPULSE_INTERVAL=10 APIPULSE_DB=local.db python -m uvicorn apipulse.main:app --host 127.0.0.1 --port 8765
```

Windows PowerShell users can set environment variables with `$env:APIPULSE_PORT="8765"` etc. before launching. Keep one server process and bind it to loopback; the demo is not authenticated or intended for public exposure.

## Architecture and API

```text
Browser UI ──fetch JSON──> FastAPI dashboard/control endpoints
                              │
                  scheduler / manual checks (one batch at a time)
                              │
              HTTPX concurrent GET to fixed loopback fixture routes
                              │
                latency / 2xx classification / errors
                              │
             SQLite: monitors — checks / incidents
```

| Endpoint | Function |
|---|---|
| GET /api/health | Process health |
| GET /api/dashboard | Summary, last 30 observations per monitor, recent incidents |
| POST /api/checks/run | Run safe internal probes concurrently |
| GET /api/monitors/{id}/checks?limit=30 | Persisted check history, bounded query |
| POST /api/fixtures/{id} | Set a synthetic fixture up or down with {"state":"down"} |
| GET /fixtures/{id} | Actual HTTP 200/503 response, with predictable local delay |
| GET /docs | OpenAPI / interactive API docs |

### Engineering highlights

- A fixed allowlist of three paths on literal IPv4 loopback; port is application configuration, never supplied by API callers. Proxies and redirects disabled; no arbitrary URL input. Timeouts and connection errors are recorded as failed checks. This design intentionally does not monitor external HTTP services and avoids SSRF exposure from user-controlled targets.
- Async probes execute concurrently via asyncio; a lock serializes batches so scheduled and manual checks cannot overlap. Scheduler is cancelled during graceful shutdown.
- Each recorded observation and incident transition is written in a single SQLite transaction. A partial unique index prevents multiple open incidents for the same monitor. Repeated failures preserve an open incident; recovery closes it; a subsequent failure starts a new one.
- Uptime = successful observations / number of observations × 100 over last 30 samples; not a time-weighted SLA. Mean latency is calculated from successful samples only. Duration measures client-observed elapsed time to response headers, including setup/connection; not production network benchmark.
- Data persisted across restarts; first launch initializes monitor definitions idempotently. The dashboard builds nodes with textContent rather than untrusted HTML.

## Tests

```sh
python -m unittest discover -s tests -v
node --check apipulse/static/app.js
node --test tests/test_dashboard_polling.js
```

The test suite covers initial unknown state, metrics, rolling window, persistence, fixture state transitions, invalid input, repeated failure incident deduplication, recovery and recurrence, exact target allowlist, probe exception classification, static routes, and a live Uvicorn subprocess exercising the scheduler against actual HTTP responses and incident recovery. Deterministic JavaScript tests verify that an obsolete polling response or error cannot overwrite a newer dashboard result.

## Scope and limitations

Local demonstration only; unauthenticated control routes, single worker, three configured synthetic fixture targets, one observed failure opens an incident. No notifications, no production deployment, no real external service monitoring, no distributed scheduler, no production SLA claims. Browser interaction should be checked in a real browser before presenting a live UI demo; automated tests cover API, local HTTP scheduler and static entry point. For a production extension, add authenticated operator roles, trusted operator-managed endpoint allowlists and DNS/IP validation, rate limits, a separate worker/queue, retries and escalation policy, retention controls, alert delivery, secrets management and observability.

## Provenance

This portfolio prototype was generated with AI assistance for learning and review. Run it yourself, inspect the logic, and make a meaningful personal change before discussing independent implementation in interviews. See [interview walkthrough](docs/INTERVIEW.md).
