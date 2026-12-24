"""FastAPI UI + safe, fixed loopback endpoint monitor."""
import asyncio
import os
import time
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal
import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import store

STATIC = Path(__file__).parent / "static"
ALLOWED_PATHS = frozenset(m[2] for m in store.MONITORS)

def endpoint(port: int, path: str) -> str:
    # No URLs originate from clients. Loopback literal and exact known routes only.
    if type(port) is not int or not 1 <= port <= 65535 or path not in ALLOWED_PATHS:
        raise ValueError("Only fixed demo routes on an explicitly configured loopback port are supported")
    return f"http://127.0.0.1:{port}{path}"

async def probe(port, path):
    url = endpoint(port, path)
    start = time.perf_counter()
    try:
        # No proxies, redirects, credentials, user-supplied URL, body reads or external endpoints.
        async with httpx.AsyncClient(timeout=3, follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", url, headers={"Accept": "application/json"}) as response:
                status = response.status_code
                healthy = 200 <= status < 300
                return {"healthy": healthy, "status_code": status,
                        "latency_ms": round((time.perf_counter() - start) * 1000, 1),
                        "error": None if healthy else f"HTTP {status}"}
    except httpx.TimeoutException:
        reason = "Request timeout"
    except httpx.RequestError:
        reason = "Connection failed"
    return {"healthy": False, "status_code": None,
            "latency_ms": round((time.perf_counter() - start) * 1000, 1), "error": reason}

class FixtureState(BaseModel):
    state: Literal["up", "down"]

def create_app(db_path=None, port=None, interval=None, checker=probe, scheduler=True):
    db_path = str(db_path or os.environ.get("APIPULSE_DB", "apipulse.db"))
    port = int(port if port is not None else os.environ.get("APIPULSE_PORT", 8000))
    interval = float(interval if interval is not None else os.environ.get("APIPULSE_INTERVAL", 20))
    if not (1 <= port <= 65535 and 1 <= interval <= 3600):
        raise ValueError("Invalid loopback port or interval")
    store.init(db_path)
    lock = asyncio.Lock()

    async def run_checks():
        # One batch at a time avoids overlapping scheduler and manual check writes.
        async with lock:
            monitors = store.rows(db_path)
            results = await asyncio.gather(*(checker(port, m["path"]) for m in monitors),
                                           return_exceptions=True)
            for m, result in zip(monitors, results):
                if isinstance(result, Exception):
                    result = {"healthy": False, "status_code": None, "latency_ms": 0,
                              "error": "Probe failed unexpectedly"}
                store.record(db_path, m["id"], **result)
            return store.dashboard(db_path)

    async def schedule():
        await asyncio.sleep(1)
        while True:
            await run_checks()
            await asyncio.sleep(interval)

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(schedule()) if scheduler else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="API Pulse", description="Local synthetic-service reliability monitoring", lifespan=lifespan)
    @app.get("/api/health")
    async def health():
        return {"status": "ok"}
    @app.get("/api/dashboard")
    async def dashboard():
        data = store.dashboard(db_path)
        data["interval_seconds"] = interval
        data["mode"] = "local-demo"
        return data
    @app.post("/api/checks/run")
    async def run():
        data = await run_checks()
        data["interval_seconds"] = interval
        data["mode"] = "local-demo"
        return data
    @app.get("/api/monitors/{key}/checks")
    async def history(key: str, limit: int = Query(30, ge=1, le=500)):
        if store.fixture(db_path, key) is None:
            raise HTTPException(404, "Unknown monitor")
        return store.checks(db_path, key, limit)
    @app.post("/api/fixtures/{key}")
    async def change_fixture(key: str, body: FixtureState):
        if not store.set_fixture(db_path, key, body.state == "down"):
            raise HTTPException(404, "Unknown fixture")
        return {"id": key, "state": body.state}
    @app.get("/fixtures/{key}")
    async def fixture(key: str):
        down = store.fixture(db_path, key)
        if down is None:
            raise HTTPException(404, "Unknown fixture")
        # Three predictable synthetic latency profiles.
        await asyncio.sleep({"catalog": 0.07, "checkout": 0.13, "identity": 0.09}[key])
        return JSONResponse({"service": key, "status": "unavailable" if down else "ok",
                             "synthetic": True}, status_code=503 if down else 200)

    app.mount("/", StaticFiles(directory=STATIC, html=True), name="dashboard")
    return app

app = create_app()
