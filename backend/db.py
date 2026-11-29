"""SQLite persistence layer for the pipeline backend service."""
import sqlite3
from pathlib import Path
from threading import Lock

VALID_SEVERITIES = ("info", "warning", "critical")
VALID_STATUSES = ("open", "resolved")

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    resolved_at TEXT
);
"""


class EventStore:
    """Thread-safe SQLite store for pipeline and service events."""

    def __init__(self, db_path=":memory:"):
        self.db_path = db_path
        self._lock = Lock()
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()

    def ping(self):
        with self._lock:
            self._conn.execute("SELECT 1").fetchone()
        return True

    def list_events(self, severity=None, status=None, limit=50):
        clauses = []
        params = []
        if severity:
            clauses.append("severity = ?")
            params.append(severity)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 200)))
        query = f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?"
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def create_event(self, title, source="manual", severity="info", message=""):
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO events (title, source, severity, message) VALUES (?, ?, ?, ?)",
                (title, source, severity, message),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM events WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
        return dict(row)

    def resolve_event(self, event_id):
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE events
                SET status = 'resolved',
                    resolved_at = COALESCE(resolved_at, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                WHERE id = ?
                """,
                (event_id,),
            )
            self._conn.commit()
            if cursor.rowcount == 0:
                return None
            row = self._conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return dict(row)

    def delete_event(self, event_id):
        with self._lock:
            cursor = self._conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            self._conn.commit()
        return cursor.rowcount > 0

    def counts_by_severity(self):
        counts = {sev: 0 for sev in VALID_SEVERITIES}
        with self._lock:
            rows = self._conn.execute(
                "SELECT severity, COUNT(*) AS total FROM events GROUP BY severity"
            ).fetchall()
        for row in rows:
            counts[row["severity"]] = row["total"]
        return counts
