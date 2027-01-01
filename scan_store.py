"""Small SQLite persistence layer for jobs and scan history."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from contextlib import contextmanager
from uuid import uuid4


DEFAULT_DATABASE = Path("job_hunter.sqlite3")


class ScanStore:
    def __init__(self, database_path=DEFAULT_DATABASE):
        self.database_path = str(database_path)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _connection(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self):
        with self._connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    UNIQUE(source, source_id)
                );
                CREATE TABLE IF NOT EXISTS scans (
                    scan_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    result_count INTEGER NOT NULL,
                    source_errors_json TEXT NOT NULL,
                    diagnostics_json TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS scan_results (
                    scan_id TEXT NOT NULL REFERENCES scans(scan_id),
                    job_id TEXT NOT NULL REFERENCES jobs(job_id),
                    rank INTEGER NOT NULL,
                    match_json TEXT NOT NULL,
                    PRIMARY KEY(scan_id, job_id)
                );
                CREATE INDEX IF NOT EXISTS scan_results_rank_idx
                    ON scan_results(scan_id, rank);
            """)
            columns = {row[1] for row in connection.execute("PRAGMA table_info(scans)").fetchall()}
            if "diagnostics_json" not in columns:
                connection.execute("ALTER TABLE scans ADD COLUMN diagnostics_json TEXT NOT NULL DEFAULT '{}' ")

    def save_scan(self, results, source_errors=None, started_at=None, diagnostics=None):
        scan_id = str(uuid4())
        now = datetime.now(timezone.utc).isoformat()
        started_at = started_at or now
        source_errors = source_errors or []
        status = "partial" if source_errors and results else "failed" if source_errors else "complete"
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO scans (scan_id, started_at, completed_at, status, result_count, source_errors_json, diagnostics_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (scan_id, started_at, now, status, len(results), json.dumps(source_errors), json.dumps(diagnostics or {})),
            )
            for rank, result in enumerate(results, start=1):
                job = result["job"]
                connection.execute(
                    """INSERT INTO jobs(job_id, source, source_id, payload_json, first_seen_at)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(source, source_id) DO UPDATE SET payload_json=excluded.payload_json""",
                    (job["job_id"], job["source"], job["source_id"],
                     json.dumps(job, ensure_ascii=False), job["date_discovered"]),
                )
                connection.execute(
                    "INSERT INTO scan_results VALUES (?, ?, ?, ?)",
                    (scan_id, job["job_id"], rank, json.dumps(result, ensure_ascii=False)),
                )
        return scan_id

    def list_scans(self, limit=50):
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM scans ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                **dict(row),
                "source_errors": json.loads(row["source_errors_json"]),
                "diagnostics": json.loads(row["diagnostics_json"] or "{}"),
            }
            for row in rows
        ]

    def get_scan(self, scan_id):
        with self._connection() as connection:
            scan = connection.execute("SELECT * FROM scans WHERE scan_id=?", (scan_id,)).fetchone()
            if scan is None:
                return None
            rows = connection.execute(
                """SELECT match_json FROM scan_results WHERE scan_id=? ORDER BY rank""",
                (scan_id,),
            ).fetchall()
        results = [json.loads(row["match_json"]) for row in rows]
        categorized = {"eligible_results": [], "verification_results": [], "ineligible_results": [], "legacy_results": []}
        for result in results:
            status = (result.get("match") or {}).get("eligibility")
            key = {
                "ELIGIBLE": "eligible_results",
                "NEEDS_VERIFICATION": "verification_results",
                "INELIGIBLE": "ineligible_results",
            }.get(status, "legacy_results")
            categorized[key].append(result)
        return {
            **dict(scan),
            "source_errors": json.loads(scan["source_errors_json"]),
            "diagnostics": json.loads(scan["diagnostics_json"] or "{}"),
            "results": results,
            **categorized,
            "stored_result_count": len(results),
        }

    def list_jobs(self, limit=100):
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM jobs ORDER BY first_seen_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [json.loads(row["payload_json"]) for row in rows]

    def get_job(self, job_id):
        with self._connection() as connection:
            row = connection.execute(
                "SELECT payload_json FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()
            if row is None:
                return None
            latest = connection.execute(
                """SELECT sr.match_json FROM scan_results sr
                   JOIN scans s ON s.scan_id=sr.scan_id
                   WHERE sr.job_id=? ORDER BY s.started_at DESC LIMIT 1""",
                (job_id,),
            ).fetchone()
        job = json.loads(row["payload_json"])
        if latest:
            job["latest_match"] = json.loads(latest["match_json"])["match"]
        return job
