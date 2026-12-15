"""FastAPI backend for the C2RS Web-Based C-to-Rust Migration Platform."""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from agents.compiler import CompilerAgent
from agents.tester import TesterAgent
from config.settings import Settings
from core.c_solution_validator import CSolutionValidator
from core.environment_check import run_environment_check
from core.execution_manager import ExecutionManager
from models.c_correction_models import CorrectionSuggestion, CSourceIssue
from models.test_models import TestCase
from web.backend.database.db import Database
from web.backend.schemas.api_models import (
    ApproveCorrectionRequest,
    CorrectionRequest,
    CustomTestRequest,
    SkipIssueRequest,
)
from web.backend.services.security import safe_extract_zip, validate_single_c_upload
from web.backend.workers.migration_worker import MigrationWorkerManager

app = FastAPI(
    title="C2RS Migration Platform API",
    version="1.0.0",
    description="REST + SSE backend wrapping the existing C2RS Orchestrator, Analyzers, and Verifier.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_db() -> Database:
    if not hasattr(app.state, "db"):
        app.state.db = Database()
    return app.state.db


def get_worker() -> MigrationWorkerManager:
    if not hasattr(app.state, "worker"):
        app.state.worker = MigrationWorkerManager(db=get_db())
    return app.state.worker


def get_current_user(
    x_user_id: Optional[str] = Header(default="local-dev"),
    x_api_token: Optional[str] = Header(default=None),
) -> str:
    expected_token = os.getenv("C2RS_WEB_API_TOKEN")
    if expected_token and x_api_token != expected_token:
        raise HTTPException(status_code=401, detail="Invalid or missing API token.")
    return (x_user_id or "local-dev").strip()


def _require_migration(db: Database, migration_id: str, user_id: str) -> dict[str, Any]:
    row = db.get_migration(migration_id)
    if not row:
        raise HTTPException(status_code=404, detail="Migration not found.")
    if row["user_id"] != user_id:
        raise HTTPException(status_code=403, detail="Not authorized to access this migration.")
    return row


@app.get("/api/health")
def health() -> dict[str, Any]:
    settings = Settings()
    env_ok = run_environment_check(settings=settings, require_cargo=False)
    return {"status": "ok", "environment_ready": env_ok, "llm_provider": settings.llm_provider}


@app.get("/api/dashboard")
def dashboard(user_id: str = Depends(get_current_user), db: Database = Depends(get_db)) -> dict[str, Any]:
    return db.get_dashboard_stats(user_id=user_id)


@app.post("/api/migrations")
async def create_migration(
    file: UploadFile = File(...),
    project_name: Optional[str] = Form(default=None),
    input_type: str = Form(default="single"),
    target_platform: str = Form(default="host"),
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
    worker: MigrationWorkerManager = Depends(get_worker),
) -> dict[str, Any]:
    mig_id = f"mig-{uuid.uuid4().hex[:10]}"
    base_dir = Path(__file__).resolve().parents[2] / "web" / "data" / "migrations" / mig_id
    content = await file.read()
    fname = Path(file.filename or "upload.c").name
    resolved_name = (project_name or Path(fname).stem).strip() or "c_project"
    src_dir = base_dir / resolved_name
    src_dir.mkdir(parents=True, exist_ok=True)

    try:
        if input_type == "project" or fname.lower().endswith(".zip"):
            input_type = "project"
            zip_path = base_dir / fname
            zip_path.write_bytes(content)
            extracted = safe_extract_zip(zip_path, src_dir)
            entry_path = src_dir
            files_preview = [
                {"path": str(p.relative_to(src_dir)), "size": p.stat().st_size}
                for p in extracted
            ]
        else:
            input_type = "single"
            validate_single_c_upload(fname, content)
            target_c = src_dir / fname
            target_c.write_bytes(content)
            entry_path = target_c
            files_preview = [{"path": fname, "size": len(content)}]
    except ValueError as exc:
        shutil.rmtree(base_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    record = db.create_migration(
        migration_id=mig_id,
        user_id=user_id,
        project_name=resolved_name,
        input_type=input_type,
        storage_dir=base_dir,
        entry_path=entry_path,
        target_platform=target_platform,
    )
    issues = worker.scan_initial_issues(mig_id, entry_path)
    return {"migration": record, "files": files_preview, "issues": issues}


@app.get("/api/migrations")
def list_migrations(
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    limit: int = Query(default=50, le=200),
    offset: int = Query(default=0, ge=0),
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    items = db.list_migrations(user_id=user_id, status=status, search=search, limit=limit, offset=offset)
    return {"items": items, "count": len(items)}


@app.get("/api/migrations/{migration_id}")
def get_migration(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    return {"migration": row, "summary": summary}


@app.post("/api/migrations/{migration_id}/start")
def start_migration(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
    worker: MigrationWorkerManager = Depends(get_worker),
) -> dict[str, Any]:
    _require_migration(db, migration_id, user_id)
    worker.start_migration(migration_id)
    return {"migration_id": migration_id, "status": "RUNNING"}


@app.get("/api/migrations/{migration_id}/status")
def get_status(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
    worker: MigrationWorkerManager = Depends(get_worker),
) -> dict[str, Any]:
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    structured_errors = summary.get("structured_errors") or (summary.get("record") or {}).get("structured_errors", [])
    return {
        "id": row["id"],
        "project_name": row["project_name"],
        "input_type": row["input_type"],
        "status": row["status"],
        "classification": row.get("classification"),
        "verification_status": row.get("verification_status"),
        "verification_level": row.get("verification_level"),
        "started_at": row.get("started_at"),
        "completed_at": row.get("completed_at"),
        "duration_seconds": row.get("duration_seconds"),
        "error_message": row.get("error_message"),
        "structured_errors": structured_errors,
        "stages": worker.get_stages(migration_id),
    }


@app.get("/api/migrations/{migration_id}/events")
async def stream_events(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
    worker: MigrationWorkerManager = Depends(get_worker),
) -> StreamingResponse:
    _require_migration(db, migration_id, user_id)
    loop = asyncio.get_running_loop()
    queue = worker.subscribe(migration_id, loop)

    async def event_gen():
        try:
            # Emit initial snapshot
            yield f"data: {json.dumps({'migration_id': migration_id, 'stage': 'snapshot', 'status': db.get_migration(migration_id)['status'].lower(), 'stages': worker.get_stages(migration_id)})}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {json.dumps(ev)}\n\n"
                    if ev.get("stage") in ("done", "error"):
                        break
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            worker.unsubscribe(migration_id, queue)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@app.get("/api/migrations/{migration_id}/logs")
def get_logs(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    _require_migration(db, migration_id, user_id)
    return {"logs": db.get_logs(migration_id)}


@app.get("/api/migrations/{migration_id}/issues")
def get_issues(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    _require_migration(db, migration_id, user_id)
    return {"issues": db.get_issues(migration_id)}


@app.post("/api/migrations/{migration_id}/corrections")
def submit_correction(
    migration_id: str,
    req: CorrectionRequest,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    row = _require_migration(db, migration_id, user_id)
    issues = db.get_issues(migration_id)
    issue_dict = next((i for i in issues if i["issue_id"] == req.issue_id), None)
    if not issue_dict:
        raise HTTPException(status_code=404, detail=f"Issue {req.issue_id} not found.")

    issue = CSourceIssue(**issue_dict)
    entry_path = Path(row["entry_path"])
    working_c = (entry_path / issue.file) if entry_path.is_dir() else entry_path
    exec_mgr = ExecutionManager(workspace_root=Path(row["storage_dir"]) / "workspace")
    workdir = exec_mgr.create_isolated_workspace("web_val_")
    validator = CSolutionValidator(execution_manager=exec_mgr)

    suggestion = None
    if req.option_id:
        sug_dict = next((s for s in issue.suggestions if s.option_id == req.option_id), None)
        if sug_dict:
            suggestion = sug_dict if isinstance(sug_dict, CorrectionSuggestion) else CorrectionSuggestion(**sug_dict)

    result = validator.evaluate_proposal(
        working_c_path=working_c,
        issue=issue,
        workdir=workdir,
        user_solution_text=req.user_solution_text,
        suggestion=suggestion,
        direct_patched_code=req.direct_patched_code,
    )
    db.update_issue_status(
        migration_id, req.issue_id, "SOLUTION_VALIDATED" if result.valid else "VALIDATION_FAILED"
    )
    db.add_correction(
        migration_id=migration_id,
        issue_id=req.issue_id,
        original_code=issue.expression,
        proposed_code=result.proposed_full_code,
        user_code=req.user_solution_text,
        validation_status="VALID" if result.valid else "INVALID",
        approval_status="PENDING",
    )
    return result.model_dump()


@app.post("/api/migrations/{migration_id}/approve")
def approve_correction(
    migration_id: str,
    req: ApproveCorrectionRequest,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
    worker: MigrationWorkerManager = Depends(get_worker),
) -> dict[str, Any]:
    row = _require_migration(db, migration_id, user_id)
    issues = db.get_issues(migration_id)
    issue_dict = next((i for i in issues if i["issue_id"] == req.issue_id), None)
    if not issue_dict:
        raise HTTPException(status_code=404, detail=f"Issue {req.issue_id} not found.")

    entry_path = Path(row["entry_path"])
    target_c = (entry_path / issue_dict["file"]) if entry_path.is_dir() else entry_path
    backup_c = Path(row["storage_dir"]) / f"{target_c.name}.orig.bak"
    if not backup_c.exists():
        shutil.copy2(target_c, backup_c)
    target_c.write_text(req.proposed_full_code, encoding="utf-8")

    db.add_correction(
        migration_id=migration_id,
        issue_id=req.issue_id,
        original_code=issue_dict.get("expression", ""),
        proposed_code=req.proposed_full_code,
        user_code=req.user_solution_text,
        validation_status="VALID",
        approval_status="APPROVED",
    )
    refreshed = worker.scan_initial_issues(migration_id, entry_path)
    return {"approved": True, "remaining_issues": refreshed}


@app.post("/api/migrations/{migration_id}/skip")
def skip_issue(
    migration_id: str,
    req: SkipIssueRequest,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    _require_migration(db, migration_id, user_id)
    db.update_issue_status(migration_id, req.issue_id, "SKIPPED_WITH_ACKNOWLEDGEMENT")
    return {"issue_id": req.issue_id, "status": "SKIPPED_WITH_ACKNOWLEDGEMENT"}


@app.get("/api/migrations/{migration_id}/code")
def get_code(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    c_files = summary.get("c_files", [])
    if not c_files:
        entry = Path(row["entry_path"])
        if entry.is_file() and entry.exists():
            c_files = [{"relative_path": entry.name, "content": entry.read_text(encoding="utf-8", errors="replace")}]
        elif entry.is_dir():
            c_files = [
                {"relative_path": str(p.relative_to(entry)), "content": p.read_text(encoding="utf-8", errors="replace")}
                for p in sorted(entry.rglob("*"))
                if p.suffix.lower() in (".c", ".h")
            ]
    return {
        "c_files": c_files,
        "rust_files": summary.get("rust_files", []),
        "dependency_graph": summary.get("dependency_graph"),
    }


@app.get("/api/migrations/{migration_id}/tests")
def get_tests(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    return {
        "compilation": summary.get("compilation"),
        "test_suite": summary.get("test_suite"),
    }


@app.post("/api/migrations/{migration_id}/tests/custom")
def run_custom_test(
    migration_id: str,
    req: CustomTestRequest,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """Compile and execute both original C and generated Rust with user-supplied stdin/args."""
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    rust_files = summary.get("rust_files", [])
    if not rust_files:
        raise HTTPException(status_code=400, detail="Run migration first to generate Rust code.")

    settings = Settings()
    storage_dir = Path(row["storage_dir"])
    exec_mgr = ExecutionManager(workspace_root=storage_dir / "workspace", timeout_seconds=settings.execution_timeout_seconds)
    workdir = exec_mgr.create_isolated_workspace("custom_test_")
    tester = TesterAgent(execution_manager=exec_mgr, gcc_path=settings.gcc_path)
    compiler = CompilerAgent(execution_manager=exec_mgr, rustc_path=settings.rustc_path, cargo_path=settings.cargo_path)

    entry_path = Path(row["entry_path"])
    if row["input_type"] == "project":
        c_files = sorted(entry_path.rglob("*.c"))
        h_files = sorted(entry_path.rglob("*.h"))
        include_dirs = [entry_path] + sorted({h.parent for h in h_files if h.parent != entry_path})
        c_bin, c_err, _ = tester.compile_c_project(c_files=c_files, include_dirs=include_dirs, workdir=workdir)
        cargo_dir = Path(summary.get("output_dir") or (storage_dir / "output" / row["project_name"]))
        r_comp = compiler.compile_cargo(cargo_project_dir=cargo_dir, crate_name=row["project_name"], workdir=workdir)
        r_bin = Path(r_comp.binary_path) if r_comp.compiled and r_comp.binary_path else None
    else:
        c_bin, c_err, _ = tester.compile_c(entry_path, workdir)
        out_dir = Path(summary.get("output_dir") or (storage_dir / "output"))
        rs_path = out_dir / rust_files[0]["relative_path"]
        if not rs_path.exists():
            out_dir.mkdir(parents=True, exist_ok=True)
            rs_path.write_text(rust_files[0]["content"], encoding="utf-8")
        r_comp = compiler.compile(rs_path, workdir=workdir)
        r_bin = Path(r_comp.binary_path) if r_comp.compiled and r_comp.binary_path else None

    if c_bin is None:
        raise HTTPException(status_code=400, detail=f"C compilation failed: {c_err}")
    if r_bin is None or not r_bin.exists():
        err_msg = "; ".join(e.message for e in r_comp.errors[:2]) if r_comp.errors else "Rust compilation failed"
        raise HTTPException(status_code=400, detail=f"Rust compilation failed: {err_msg}")

    tc = TestCase(
        name=req.name.strip() or "custom_user_input",
        category="user_custom",
        stdin_data=req.stdin_data,
        args=req.args,
        float_tolerance=req.float_tolerance,
    )
    c_out = exec_mgr.run_command([str(c_bin), *tc.args], cwd=workdir, stdin_data=tc.stdin_data)
    r_out = exec_mgr.run_command([str(r_bin), *tc.args], cwd=workdir, stdin_data=tc.stdin_data)
    tc_res = tester._compare_outcomes(tc, c_out, r_out)
    tc_dict = tc_res.model_dump()

    suite = summary.get("test_suite") or {
        "c_compiled": True,
        "rust_compiled": True,
        "total_tests": 0,
        "passed_tests": 0,
        "failed_tests": 0,
        "results": [],
    }
    suite.setdefault("results", []).append(tc_dict)
    suite["total_tests"] = len(suite["results"])
    suite["passed_tests"] = sum(1 for r in suite["results"] if r.get("behaviourally_equivalent"))
    suite["failed_tests"] = suite["total_tests"] - suite["passed_tests"]
    summary["test_suite"] = suite
    db.update_migration(migration_id, summary_json=json.dumps(summary))

    return {"result": tc_dict, "test_suite": suite}


@app.get("/api/migrations/{migration_id}/verification")
def get_verification(
    migration_id: str,
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    return {
        "verification": summary.get("verification"),
        "analysis": summary.get("analysis"),
        "plan": summary.get("plan"),
        "record": summary.get("record"),
        "c_line_count": summary.get("c_line_count"),
        "rust_line_count": summary.get("rust_line_count"),
        "duration_seconds": row.get("duration_seconds"),
        "report_md": summary.get("report_md", ""),
    }


@app.get("/api/migrations/{migration_id}/report")
def get_report(
    migration_id: str,
    format: str = Query(default="json"),
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    if format == "md":
        return PlainTextResponse(
            summary.get("report_md", ""),
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{row["project_name"]}_report.md"'},
        )
    return {"migration": row, "summary": summary}


@app.get("/api/migrations/{migration_id}/download")
def download_output(
    migration_id: str,
    file: Optional[str] = Query(default=None),
    user_id: str = Depends(get_current_user),
    db: Database = Depends(get_db),
):
    row = _require_migration(db, migration_id, user_id)
    summary = json.loads(row["summary_json"]) if row.get("summary_json") else {}
    rust_files = summary.get("rust_files", [])
    if not rust_files:
        raise HTTPException(status_code=404, detail="No generated Rust files available for download.")

    if file:
        match = next((rf for rf in rust_files if rf["relative_path"] == file), None)
        if not match:
            raise HTTPException(status_code=404, detail="Requested Rust file not found.")
        return PlainTextResponse(
            match["content"],
            headers={"Content-Disposition": f'attachment; filename="{Path(file).name}"'},
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for rf in rust_files:
            zf.writestr(rf["relative_path"], rf["content"])
        if summary.get("report_md"):
            zf.writestr("MIGRATION_REPORT.md", summary["report_md"])
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{row["project_name"]}_rust.zip"'},
    )


_FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if (_FRONTEND_DIST / "index.html").exists():
    if (_FRONTEND_DIST / "assets").exists():
        app.mount("/assets", StaticFiles(directory=str(_FRONTEND_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found.")
        candidate = (_FRONTEND_DIST / full_path).resolve()
        if full_path and _FRONTEND_DIST.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_FRONTEND_DIST / "index.html")
