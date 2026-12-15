"""Persistent database layer for the C2RS Web Platform (SQLite default + PostgreSQL schema parity)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe persistence layer for users, projects, migrations, issues, corrections, and reports."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        default_path = Path(__file__).resolve().parents[2] / "web" / "data" / "c2rs_web.db"
        self.db_path = db_path or Path(os.getenv("C2RS_WEB_DB_PATH", str(default_path)))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    project_name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS migrations (
                    id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    project_name TEXT NOT NULL,
                    input_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    classification TEXT,
                    verification_status TEXT,
                    verification_level TEXT,
                    target_platform TEXT DEFAULT 'host',
                    storage_dir TEXT NOT NULL,
                    entry_path TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    duration_seconds REAL,
                    created_at TEXT NOT NULL,
                    summary_json TEXT,
                    error_message TEXT
                );
                CREATE TABLE IF NOT EXISTS migration_files (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    migration_id TEXT NOT NULL,
                    original_filename TEXT NOT NULL,
                    generated_filename TEXT,
                    file_type TEXT NOT NULL,
                    storage_location TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS migration_issues (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    migration_id TEXT NOT NULL,
                    issue_id TEXT NOT NULL,
                    issue_category TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    line_number INTEGER,
                    description TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS corrections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    migration_id TEXT NOT NULL,
                    issue_id TEXT NOT NULL,
                    original_code TEXT NOT NULL,
                    proposed_code TEXT NOT NULL,
                    user_code TEXT,
                    validation_status TEXT NOT NULL,
                    approval_status TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS migration_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    migration_id TEXT NOT NULL,
                    report_location TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS migration_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    migration_id TEXT NOT NULL,
                    level TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    message TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO users (id, email, created_at) VALUES (?, ?, ?)",
                ("local-dev", "developer@c2rs.local", _utc_now()),
            )
            conn.commit()

    def create_migration(
        self,
        migration_id: str,
        user_id: str,
        project_name: str,
        input_type: str,
        storage_dir: Path,
        entry_path: Path,
        target_platform: str = "host",
    ) -> dict[str, Any]:
        now = _utc_now()
        project_id = f"proj-{migration_id}"
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO projects (id, user_id, project_name, created_at) VALUES (?, ?, ?, ?)",
                (project_id, user_id, project_name, now),
            )
            conn.execute(
                """
                INSERT INTO migrations (
                    id, project_id, user_id, project_name, input_type, status,
                    target_platform, storage_dir, entry_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    migration_id,
                    project_id,
                    user_id,
                    project_name,
                    input_type,
                    "CREATED",
                    target_platform,
                    str(storage_dir),
                    str(entry_path),
                    now,
                ),
            )
            conn.commit()
        return self.get_migration(migration_id) or {}

    def update_migration(self, migration_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [migration_id]
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE migrations SET {cols} WHERE id = ?", vals)
            conn.commit()

    def get_migration(self, migration_id: str) -> Optional[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM migrations WHERE id = ?", (migration_id,)).fetchone()
            return dict(row) if row else None

    def list_migrations(
        self,
        user_id: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        if status and status != "ALL":
            clauses.append("status = ?")
            params.append(status)
        if search:
            clauses.append("(project_name LIKE ? OR id LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM migrations {where} ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def add_log(self, migration_id: str, level: str, stage: str, message: str) -> dict[str, Any]:
        ts = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO migration_logs (migration_id, level, stage, message, timestamp) VALUES (?, ?, ?, ?, ?)",
                (migration_id, level, stage, message, ts),
            )
            conn.commit()
        return {"migration_id": migration_id, "level": level, "stage": stage, "message": message, "timestamp": ts}

    def get_logs(self, migration_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT level, stage, message, timestamp FROM migration_logs WHERE migration_id = ? ORDER BY id ASC",
                (migration_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def replace_issues(self, migration_id: str, issues: list[dict[str, Any]]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM migration_issues WHERE migration_id = ?", (migration_id,))
            for iss in issues:
                conn.execute(
                    """
                    INSERT INTO migration_issues (
                        migration_id, issue_id, issue_category, severity, filename,
                        line_number, description, status, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        migration_id,
                        iss["issue_id"],
                        iss["category"],
                        iss["severity"],
                        iss["file"],
                        iss.get("line"),
                        iss.get("explanation_what", ""),
                        iss.get("status", "DETECTED"),
                        json.dumps(iss),
                    ),
                )
            conn.commit()

    def get_issues(self, migration_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json, status FROM migration_issues WHERE migration_id = ? ORDER BY id ASC",
                (migration_id,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                data = json.loads(r["payload_json"])
                data["status"] = r["status"]
                out.append(data)
            return out

    def update_issue_status(self, migration_id: str, issue_id: str, status: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE migration_issues SET status = ? WHERE migration_id = ? AND issue_id = ?",
                (status, migration_id, issue_id),
            )
            conn.commit()

    def add_correction(
        self,
        migration_id: str,
        issue_id: str,
        original_code: str,
        proposed_code: str,
        user_code: Optional[str],
        validation_status: str,
        approval_status: str,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO corrections (
                    migration_id, issue_id, original_code, proposed_code, user_code,
                    validation_status, approval_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    migration_id,
                    issue_id,
                    original_code,
                    proposed_code,
                    user_code,
                    validation_status,
                    approval_status,
                    _utc_now(),
                ),
            )
            conn.commit()

    def get_dashboard_stats(self, user_id: Optional[str] = None) -> dict[str, Any]:
        rows = self.list_migrations(user_id=user_id, limit=500)
        total = len(rows)
        successful = sum(1 for r in rows if r["status"] == "COMPLETED")
        failed = sum(1 for r in rows if r["status"] == "FAILED")
        verified = sum(1 for r in rows if r.get("verification_status") == "VERIFIED")
        safety_improvements = sum(
            1 for r in rows if r.get("classification") == "VERIFIED_WITH_SAFETY_IMPROVEMENTS"
        )
        durations = [r["duration_seconds"] for r in rows if r.get("duration_seconds") is not None]
        avg_duration = round(sum(durations) / len(durations), 2) if durations else 0.0
        return {
            "total_migrations": total,
            "successful_migrations": successful,
            "failed_migrations": failed,
            "verified_migrations": verified,
            "safety_improvements": safety_improvements,
            "average_migration_time_seconds": avg_duration,
            "recent_migrations": rows[:10],
        }
