"""Persistent check and incident repository; one transaction writes each observation."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

MONITORS = (
    ("catalog", "Catalog service", "/fixtures/catalog"),
    ("checkout", "Checkout service", "/fixtures/checkout"),
    ("identity", "Identity service", "/fixtures/identity"),
)

def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db

def init(path):
    Path(path).parent.mkdir(exist_ok=True, parents=True)
    with connect(path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS monitors (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            path TEXT NOT NULL,
            fixture_down INTEGER NOT NULL DEFAULT 0 CHECK(fixture_down IN (0,1))
        );
        CREATE TABLE IF NOT EXISTS checks (
            id INTEGER PRIMARY KEY,
            monitor_id TEXT NOT NULL REFERENCES monitors(id),
            checked_at TEXT NOT NULL,
            healthy INTEGER NOT NULL CHECK(healthy IN (0,1)),
            status_code INTEGER,
            latency_ms REAL NOT NULL CHECK(latency_ms >= 0),
            error TEXT
        );
        CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY,
            monitor_id TEXT NOT NULL REFERENCES monitors(id),
            opened_at TEXT NOT NULL,
            resolved_at TEXT,
            cause TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident
            ON incidents(monitor_id) WHERE resolved_at IS NULL;
        CREATE INDEX IF NOT EXISTS checks_by_monitor ON checks(monitor_id, id DESC);
        """)
        db.executemany("INSERT OR IGNORE INTO monitors(id,name,path) VALUES(?,?,?)", MONITORS)

def rows(path):
    with connect(path) as db:
        return [dict(r) for r in db.execute("SELECT * FROM monitors ORDER BY name")]

def fixture(path, key):
    with connect(path) as db:
        row = db.execute("SELECT fixture_down FROM monitors WHERE id=?", (key,)).fetchone()
        return None if row is None else bool(row[0])

def set_fixture(path, key, down):
    with connect(path) as db:
        cursor = db.execute("UPDATE monitors SET fixture_down=? WHERE id=?", (int(down), key))
        return cursor.rowcount == 1

def record(path, key, *, healthy, status_code, latency_ms, error, checked_at=None):
    """Serialize incident transitions with check insertion; repeated failures don't duplicate incidents."""
    at = checked_at or timestamp()
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(
            "INSERT INTO checks(monitor_id,checked_at,healthy,status_code,latency_ms,error) VALUES(?,?,?,?,?,?)",
            (key, at, int(healthy), status_code, latency_ms, error),
        )
        if healthy:
            db.execute("UPDATE incidents SET resolved_at=? WHERE monitor_id=? AND resolved_at IS NULL", (at, key))
        elif not db.execute("SELECT id FROM incidents WHERE monitor_id=? AND resolved_at IS NULL", (key,)).fetchone():
            db.execute("INSERT INTO incidents(monitor_id,opened_at,cause) VALUES(?,?,?)",
                       (key, at, error or f"HTTP {status_code}"))
        return cursor.lastrowid

def checks(path, key, limit=30):
    with connect(path) as db:
        res = db.execute("SELECT * FROM checks WHERE monitor_id=? ORDER BY id DESC LIMIT ?", (key, limit))
        return [dict(r) for r in res]

def dashboard(path):
    with connect(path) as db:
        result = []
        for m in db.execute("SELECT * FROM monitors ORDER BY name"):
            history = [dict(r) for r in db.execute(
                "SELECT * FROM checks WHERE monitor_id=? ORDER BY id DESC LIMIT 30", (m["id"],))]
            count = len(history)
            successful = [x["latency_ms"] for x in history if x["healthy"]]
            result.append({
                "id": m["id"], "name": m["name"], "path": m["path"],
                "fixture_down": bool(m["fixture_down"]),
                "status": ("unknown" if not history else "up" if history[0]["healthy"] else "down"),
                "latest": history[0] if history else None,
                "sample_count": count,
                "uptime_pct": round(100 * len(successful) / count, 1) if count else None,
                "avg_latency_ms": round(sum(successful) / len(successful), 1) if successful else None,
                "history": list(reversed(history)),
            })
        incidents = [dict(r) for r in db.execute(
            """SELECT i.*,m.name AS monitor_name FROM incidents i JOIN monitors m ON m.id=i.monitor_id
               ORDER BY i.id DESC LIMIT 50""")]
        opened = db.execute("SELECT count(*) FROM incidents WHERE resolved_at IS NULL").fetchone()[0]
        return {
            "monitors": result,
            "summary": {"total": len(result), "up": sum(m["status"]=="up" for m in result),
                        "down": sum(m["status"]=="down" for m in result), "open_incidents": opened},
            "incidents": incidents,
        }
