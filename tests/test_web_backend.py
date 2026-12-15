"""Integration tests for the C2RS FastAPI web backend."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from web.backend.app import app
from web.backend.database.db import Database
from web.backend.workers.migration_worker import MigrationWorkerManager


def _setup_test_app(tmp_path: Path) -> TestClient:
    db = Database(db_path=tmp_path / "test_c2rs.db")
    app.state.db = db
    app.state.worker = MigrationWorkerManager(db=db)
    return TestClient(app)


def test_web_health_dashboard_and_single_c_correction_flow(tmp_path: Path) -> None:
    client = _setup_test_app(tmp_path)

    h = client.get("/api/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    # Reject non-.c extension
    bad = client.post("/api/migrations", files={"file": ("evil.exe", b"MZ", "application/octet-stream")})
    assert bad.status_code == 400

    # Upload buggy C file
    c_src = b"int main() {\n    int a = 10;\n    int b = 0;\n    return a / b;\n}\n"
    up = client.post(
        "/api/migrations",
        files={"file": ("div_zero.c", c_src, "text/plain")},
        data={"input_type": "single", "project_name": "div_zero"},
    )
    assert up.status_code == 200
    body = up.json()
    mig_id = body["migration"]["id"]
    assert any(i["category"] == "division" for i in body["issues"])
    div_id = next(i["issue_id"] for i in body["issues"] if i["category"] == "division")

    # Submit custom correction -> validated
    corr = client.post(
        f"/api/migrations/{mig_id}/corrections",
        json={"issue_id": div_id, "user_solution_text": "Return 0 when the denominator is zero."},
    )
    assert corr.status_code == 200
    val = corr.json()
    assert val["valid"] is True
    assert "if (b == 0)" in val["proposed_full_code"]

    # Approve correction -> re-scans and resolves issue
    app_res = client.post(
        f"/api/migrations/{mig_id}/approve",
        json={"issue_id": div_id, "proposed_full_code": val["proposed_full_code"]},
    )
    assert app_res.status_code == 200
    assert app_res.json()["approved"] is True
    assert not any(i["category"] == "division" and i["confidence"] == "confirmed" for i in app_res.json()["remaining_issues"])

    # Authorization isolation: another user cannot access this migration
    other = client.get(f"/api/migrations/{mig_id}/status", headers={"X-User-Id": "other-user"})
    assert other.status_code == 403

    # Dashboard reflects real stored migration
    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    assert dash.json()["total_migrations"] >= 1


def test_web_zip_project_upload_and_path_traversal_protection(tmp_path: Path) -> None:
    client = _setup_test_app(tmp_path)

    # 1. Path traversal ZIP rejected
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as zf:
        zf.writestr("../escape.c", "int main() { return 0; }\n")
    bad_buf.seek(0)
    res_bad = client.post(
        "/api/migrations",
        files={"file": ("evil.zip", bad_buf.read(), "application/zip")},
        data={"input_type": "project"},
    )
    assert res_bad.status_code == 400

    # 2. Valid nested C project ZIP accepted
    good_buf = io.BytesIO()
    with zipfile.ZipFile(good_buf, "w") as zf:
        zf.writestr("main.c", '#include "utils/helper.h"\nint main() { return add_one(1); }\n')
        zf.writestr("utils/helper.h", "int add_one(int x);\n")
        zf.writestr("utils/helper.c", '#include "helper.h"\nint add_one(int x) { return x + 1; }\n')
    good_buf.seek(0)
    res_good = client.post(
        "/api/migrations",
        files={"file": ("nested_proj.zip", good_buf.read(), "application/zip")},
        data={"input_type": "project", "project_name": "nested_proj"},
    )
    assert res_good.status_code == 200
    assert len(res_good.json()["files"]) == 3


def test_web_custom_user_input_verification(tmp_path: Path) -> None:
    import json
    client = _setup_test_app(tmp_path)
    db: Database = app.state.db

    c_src = b'#include <stdio.h>\nint main() { int a = 0, b = 0; if (scanf("%d %d", &a, &b) == 2) printf("Sum=%d\\n", a + b); return 0; }\n'
    up = client.post(
        "/api/migrations",
        files={"file": ("adder.c", c_src, "text/plain")},
        data={"input_type": "single", "project_name": "adder"},
    )
    assert up.status_code == 200
    mig_id = up.json()["migration"]["id"]

    # Seed generated Rust code in summary_json (simulating completed migration)
    rust_code = (
        'use std::io::Read;\n'
        'fn main() {\n'
        '    let mut s = String::new();\n'
        '    let _ = std::io::stdin().read_to_string(&mut s);\n'
        '    let nums: Vec<i32> = s.split_whitespace().filter_map(|x| x.parse().ok()).collect();\n'
        '    if nums.len() >= 2 { println!("Sum={}", nums[0] + nums[1]); }\n'
        '}\n'
    )
    db.update_migration(
        mig_id,
        summary_json=json.dumps({
            "rust_files": [{"relative_path": "adder.rs", "content": rust_code}],
        }),
    )

    res = client.post(
        f"/api/migrations/{mig_id}/tests/custom",
        json={"name": "user_sum_test", "stdin_data": "12 30\n"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["result"]["equivalence_classification"] == "BEHAVIOUR_PRESERVED"
    assert "Sum=42" in body["result"]["c_outcome"]["stdout"]
    assert "Sum=42" in body["result"]["rust_outcome"]["stdout"]
    assert body["test_suite"]["total_tests"] == 1
    assert body["test_suite"]["passed_tests"] == 1
