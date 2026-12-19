"""Background worker bridging C2RS Orchestrator/ProjectMigrator to SSE & persistent storage."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from agents.orchestrator import OrchestratorAgent
from config.settings import Settings
from core.c_error_detector import CErrorDetector
from core.c_solution_validator import CSolutionValidator
from core.environment_check import run_environment_check
from core.error_tracker import build_agent_error
from core.execution_manager import ExecutionManager
from core.project_migrator import ProjectMigrator
from web.backend.database.db import Database
from web.backend.services.security import sanitize_log_text


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


STAGE_KEYS_SINGLE = [
    "environment_check",
    "c_analysis",
    "migration_planning",
    "rust_generation",
    "compilation",
    "automated_testing",
    "verification",
    "report_generation",
]


class MigrationWorkerManager:
    """Executes real C2RS migrations in background threads and publishes SSE progress events."""

    def __init__(self, db: Database, settings: Optional[Settings] = None) -> None:
        self.db = db
        self.settings = settings or Settings()
        self.settings.ensure_directories()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="c2rs_web")
        self._lock = threading.Lock()
        self._stages: dict[str, list[dict[str, Any]]] = {}
        self._active_stage: dict[str, str] = {}
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = {}

    def subscribe(self, migration_id: str, loop: asyncio.AbstractEventLoop) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        with self._lock:
            self._subscribers.setdefault(migration_id, []).append((loop, q))
        return q

    def unsubscribe(self, migration_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            subs = self._subscribers.get(migration_id, [])
            self._subscribers[migration_id] = [(lp, qq) for lp, qq in subs if qq is not q]

    def _publish(self, migration_id: str, stage: str, status: str, message: str, level: str = "INFO") -> None:
        clean_msg = sanitize_log_text(message)
        self.db.add_log(migration_id, level=level, stage=stage, message=clean_msg)
        event = {
            "migration_id": migration_id,
            "stage": stage,
            "status": status,
            "message": clean_msg,
            "timestamp": _utc_now(),
        }
        with self._lock:
            subs = list(self._subscribers.get(migration_id, []))
        for loop, q in subs:
            try:
                loop.call_soon_threadsafe(q.put_nowait, event)
            except RuntimeError:
                pass

    def _init_stages(self, migration_id: str) -> list[dict[str, Any]]:
        stages = [
            {"key": k, "status": "pending", "started_at": None, "completed_at": None, "message": ""}
            for k in STAGE_KEYS_SINGLE
        ]
        with self._lock:
            self._stages[migration_id] = stages
        return stages

    def get_stages(self, migration_id: str) -> list[dict[str, Any]]:
        with self._lock:
            if migration_id in self._stages:
                return [dict(s) for s in self._stages[migration_id]]
        row = self.db.get_migration(migration_id)
        if row and row.get("summary_json"):
            data = json.loads(row["summary_json"])
            return data.get("stages", [])
        return []

    def _set_stage(self, migration_id: str, key: str, status: str, message: str = "") -> None:
        now = _utc_now()
        with self._lock:
            if status == "running":
                self._active_stage[migration_id] = key
            stages = self._stages.get(migration_id, [])
            for s in stages:
                if s["key"] == key:
                    if status == "running" and not s["started_at"]:
                        s["started_at"] = now
                    if status in ("completed", "failed"):
                        if not s["started_at"]:
                            s["started_at"] = now
                        s["completed_at"] = now
                    s["status"] = status
                    if message:
                        s["message"] = message
        self._publish(migration_id, stage=key, status=status, message=message or f"{key}: {status}")

    def scan_initial_issues(self, migration_id: str, entry_path: Path) -> list[dict[str, Any]]:
        exec_mgr = ExecutionManager(workspace_root=self.settings.workspace_dir)
        detector = CErrorDetector(execution_manager=exec_mgr, gcc_path=self.settings.gcc_path)
        target = entry_path
        if entry_path.is_dir():
            c_files = sorted(entry_path.rglob("*.c"))
            all_issues: list[dict[str, Any]] = []
            for cf in c_files:
                iss_list, _ = detector.detect_issues(cf)
                all_issues.extend(i.model_dump() for i in iss_list)
            self.db.replace_issues(migration_id, all_issues)
            return all_issues
        iss_list, _ = detector.detect_issues(target)
        dumped = [i.model_dump() for i in iss_list]
        self.db.replace_issues(migration_id, dumped)
        return dumped

    def start_migration(self, migration_id: str) -> None:
        row = self.db.get_migration(migration_id)
        if not row:
            raise KeyError(f"Migration not found: {migration_id}")
        self._init_stages(migration_id)
        self.db.update_migration(migration_id, status="RUNNING", started_at=_utc_now(), error_message=None)
        self._executor.submit(self._run_job, migration_id)

    def _run_job(self, migration_id: str) -> None:
        row = self.db.get_migration(migration_id)
        if not row:
            return
        t0 = time.perf_counter()
        entry_path = Path(row["entry_path"])
        storage_dir = Path(row["storage_dir"])
        is_project = row["input_type"] == "project"

        # Per-migration isolated output & reports directories
        mig_settings = self.settings.model_copy(
            update={
                "output_dir": storage_dir / "output",
                "reports_dir": storage_dir / "reports",
                "workspace_dir": storage_dir / "workspace",
            }
        )
        mig_settings.ensure_directories()

        try:
            self._set_stage(migration_id, "environment_check", "running", "Verifying GCC, rustc, cargo, and libclang...")
            env_ok = run_environment_check(settings=mig_settings, require_cargo=is_project)
            if not env_ok:
                self._set_stage(migration_id, "environment_check", "failed", "Required compiler/toolchain missing.")
                raise RuntimeError("Environment check failed: missing required compiler toolchain.")
            self._set_stage(migration_id, "environment_check", "completed", "Environment check passed.")

            if is_project:
                self._run_project_migration(migration_id, entry_path, mig_settings, t0)
            else:
                self._run_single_migration(migration_id, entry_path, mig_settings, t0)

        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.perf_counter() - t0, 3)
            failed_stage = self._active_stage.get(migration_id, "c_analysis")
            err_detail = build_agent_error(
                stage=failed_stage,
                err=exc,
                condition=f"Background job stopped in `{failed_stage}` for `{row['project_name']}`",
            )
            msg = sanitize_log_text(
                f"[{err_detail.error_id}] {err_detail.file or ''}"
                f"{f':{err_detail.line}' if err_detail.line else ''} "
                f"({err_detail.function_name or failed_stage}): {err_detail.message}"
            )
            self._publish(migration_id, stage="error", status="failed", message=msg, level="ERROR")
            self.db.update_migration(
                migration_id,
                status="FAILED",
                completed_at=_utc_now(),
                duration_seconds=elapsed,
                summary_json=json.dumps({
                    "stages": self.get_stages(migration_id),
                    "structured_errors": [err_detail.model_dump()],
                }),
                error_message=msg,
            )

    def _run_single_migration(self, migration_id: str, c_file: Path, mig_settings: Settings, t0: float) -> None:
        step_map = {
            1: "c_analysis",
            2: "migration_planning",
            3: "rust_generation",
            4: "compilation",
            5: "automated_testing",
            6: "verification",
            7: "report_generation",
        }
        prev_key: Optional[str] = None

        def on_progress(step: int, _total: int, msg: str) -> None:
            nonlocal prev_key
            key = step_map.get(step, "c_analysis")
            if prev_key and prev_key != key:
                self._set_stage(migration_id, prev_key, "completed", f"{prev_key} completed.")
            if key == "rust_generation":
                self._set_stage(migration_id, "migration_planning", "completed", "Dependencies & module plan resolved.")
            self._set_stage(migration_id, key, "running", msg)
            prev_key = key

        orch = OrchestratorAgent(settings=mig_settings, progress_callback=on_progress)
        summary = orch.migrate_file(c_file)
        if prev_key:
            self._set_stage(migration_id, prev_key, "completed", f"{prev_key} completed.")

        elapsed = round(time.perf_counter() - t0, 3)
        ver_status = summary.verification.status.value if summary.verification else summary.record.state.value
        ver_level = summary.verification.verification_level.value if summary.verification and summary.verification.verification_level else None
        classification = (
            getattr(summary.verification, "behaviour_classification", None)
            if summary.verification else None
        )
        
        rust_files = []
        if summary.record.rust_path and Path(summary.record.rust_path).exists():
            rust_files.append({
                "relative_path": Path(summary.record.rust_path).name,
                "content": Path(summary.record.rust_path).read_text(encoding="utf-8", errors="replace"),
            })
        c_files = [{"relative_path": c_file.name, "content": c_file.read_text(encoding="utf-8", errors="replace")}]

        payload = {
            "stages": self.get_stages(migration_id),
            "c_files": c_files,
            "rust_files": rust_files,
            "c_line_count": summary.c_line_count,
            "rust_line_count": summary.rust_line_count,
            "analysis": summary.analysis.model_dump() if summary.analysis else None,
            "plan": summary.plan.model_dump() if summary.plan else None,
            "compilation": summary.compilation.model_dump() if summary.compilation else None,
            "test_suite": summary.test_suite.model_dump() if summary.test_suite else None,
            "verification": summary.verification.model_dump() if summary.verification else None,
            "record": summary.record.model_dump(mode="json"),
            "report_md": summary.md_report_path.read_text(encoding="utf-8", errors="replace")
            if summary.md_report_path and summary.md_report_path.exists()
            else "",
            "output_dir": str(mig_settings.output_dir),
        }
        final_state = (
            "COMPLETED"
            if summary.record.state.value in ("COMPLETED", "NEEDS_MANUAL_REVIEW")
            or (summary.compilation and summary.compilation.compiled and ver_status in ("VERIFIED", "NEEDS_MANUAL_REVIEW", "COMPILED_BUT_NOT_FULLY_TESTED"))
            else "FAILED"
        )
        if final_state == "COMPLETED":
            for skey in STAGE_KEYS_SINGLE:
                if any(s["key"] == skey and s["status"] != "completed" for s in self.get_stages(migration_id)):
                    self._set_stage(migration_id, skey, "completed", f"{skey} completed.")
            payload["stages"] = self.get_stages(migration_id)
        self.db.update_migration(
            migration_id,
            status=final_state,
            classification=classification,
            verification_status=ver_status,
            verification_level=ver_level,
            completed_at=_utc_now(),
            duration_seconds=elapsed,
            summary_json=json.dumps(payload),
            error_message=summary.record.error_message,
        )
        self._publish(migration_id, stage="done", status=final_state.lower(), message=f"Migration finished: {final_state}")

    def _run_project_migration(self, migration_id: str, proj_dir: Path, mig_settings: Settings, t0: float) -> None:
        step_map = {
            1: "c_analysis",
            2: "rust_generation",
            3: "compilation",
            4: "automated_testing",
            5: "verification",
        }
        prev_key: Optional[str] = None

        def on_progress(step: int, _total: int, msg: str) -> None:
            nonlocal prev_key
            key = step_map.get(step, "c_analysis")
            if prev_key and prev_key != key:
                self._set_stage(migration_id, prev_key, "completed", f"{prev_key} completed.")
            if key == "rust_generation":
                self._set_stage(migration_id, "migration_planning", "completed", "Dependencies & module plan resolved.")
            self._set_stage(migration_id, key, "running", msg)
            prev_key = key

        migrator = ProjectMigrator(settings=mig_settings, progress_callback=on_progress)
        summary = migrator.migrate_project(proj_dir)
        if prev_key:
            self._set_stage(migration_id, prev_key, "completed", f"{prev_key} completed.")
        self._set_stage(migration_id, "report_generation", "completed", "Project report generated.")

        elapsed = round(time.perf_counter() - t0, 3)
        ver_status = summary.verification.status.value if summary.verification else "FAILED"
        ver_level = summary.verification.verification_level.value if summary.verification and summary.verification.verification_level else None
        classification = summary.verification.behaviour_classification if summary.verification else None

        c_files = [
            {
                "relative_path": str(cf.relative_to(proj_dir)),
                "content": cf.read_text(encoding="utf-8", errors="replace"),
            }
            for cf in summary.c_files + summary.h_files
        ]
        rust_files = [
            {
                "relative_path": str(rf.relative_to(summary.cargo_dir)),
                "content": rf.read_text(encoding="utf-8", errors="replace"),
            }
            for rf in summary.rust_files
            if rf.exists()
        ]
        cargo_toml = summary.cargo_dir / "Cargo.toml"
        if cargo_toml.exists():
            rust_files.insert(0, {"relative_path": "Cargo.toml", "content": cargo_toml.read_text(encoding="utf-8", errors="replace")})

        payload = {
            "stages": self.get_stages(migration_id),
            "c_files": c_files,
            "rust_files": rust_files,
            "c_line_count": summary.c_line_count,
            "rust_line_count": summary.rust_line_count,
            "dependency_graph": summary.dependency_graph.model_dump() if summary.dependency_graph else None,
            "compilation": summary.compilation.model_dump() if summary.compilation else None,
            "test_suite": summary.test_suite.model_dump() if summary.test_suite else None,
            "verification": summary.verification.model_dump() if summary.verification else None,
            "report_md": summary.report_md_path.read_text(encoding="utf-8", errors="replace")
            if summary.report_md_path and summary.report_md_path.exists()
            else "",
            "output_dir": str(summary.cargo_dir),
        }
        final_state = (
            "COMPLETED"
            if ver_status in ("VERIFIED", "NEEDS_MANUAL_REVIEW", "COMPILED_BUT_NOT_FULLY_TESTED")
            else "FAILED"
        )
        if final_state == "COMPLETED":
            for skey in STAGE_KEYS_SINGLE:
                if any(s["key"] == skey and s["status"] != "completed" for s in self.get_stages(migration_id)):
                    self._set_stage(migration_id, skey, "completed", f"{skey} completed.")
            payload["stages"] = self.get_stages(migration_id)
        self.db.update_migration(
            migration_id,
            status=final_state,
            classification=classification,
            verification_status=ver_status,
            verification_level=ver_level,
            completed_at=_utc_now(),
            duration_seconds=elapsed,
            summary_json=json.dumps(payload),
            error_message=summary.error_message,
        )
        self._publish(migration_id, stage="done", status=final_state.lower(), message=f"Project migration finished: {final_state}")
