"""Unit tests for CompilerAgent and ExecutionManager."""

import json
from pathlib import Path

from agents.compiler import CompilerAgent
from agents.migration import MigrationAgent
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from core.providers.base_provider import LLMProvider, LLMResponse
from core.state_manager import StateManager
from models.migration_models import (
    CompilationResult,
    CompilerError,
    GeneratedRustCode,
    MigrationPlan,
    RepairHistoryEntry,
)


def test_compiler_parses_rustc_json_diagnostics(tmp_path: Path) -> None:
    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    compiler = CompilerAgent(execution_manager=exec_mgr)

    sample_json = "\n".join([
        json.dumps({
            "level": "error",
            "message": "mismatched types",
            "code": {"code": "E0308"},
            "spans": [{"line_start": 10, "column_start": 5}],
        }),
        json.dumps({
            "level": "warning",
            "message": "unused variable: `x`",
            "spans": [{"line_start": 4, "column_start": 9}],
        }),
    ])

    errors, warnings = compiler._parse_rustc_json(sample_json)
    assert len(errors) == 1
    assert errors[0].type == "type_error"
    assert errors[0].code == "E0308"
    assert errors[0].line == 10
    assert warnings == ["unused variable: `x`"]


def test_compiler_handles_missing_rustc_gracefully(tmp_path: Path) -> None:
    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    compiler = CompilerAgent(execution_manager=exec_mgr, rustc_path="nonexistent_rustc_bin")

    rs_file = tmp_path / "sample.rs"
    rs_file.write_text("fn main() {}\n", encoding="utf-8")
    workdir = exec_mgr.create_isolated_workspace("comp_")

    result = compiler.compile(rs_file, workdir=workdir, attempt=1)
    assert result.compiled is False
    assert len(result.errors) == 1
    assert result.errors[0].type == "toolchain_error"


def test_repair_prompts_include_passing_tests_and_history(tmp_path: Path) -> None:
    captured_prompts: list[str] = []

    class CaptureProvider(LLMProvider):
        def generate(self, prompt, response_schema=None, system_instruction=None, temperature=0.1):
            captured_prompts.append(prompt)
            code = GeneratedRustCode(rust_code="fn main() {}\n", unsafe_used=False)
            return LLMResponse(text=code.model_dump_json(), parsed=code, model="mock")

    c_file = tmp_path / "demo.c"
    c_file.write_text("int main() { return 0; }\n", encoding="utf-8")
    rs_file = tmp_path / "demo.rs"
    rs_file.write_text("fn main() { let x = 1; }\n", encoding="utf-8")

    history = [
        RepairHistoryEntry(
            stage="compilation", attempt=1, outcome="FAILED", summary="type_error: E0308"
        ),
        RepairHistoryEntry(
            stage="compilation", attempt=2, outcome="SUCCESS", summary="Compilation Successful"
        ),
    ]
    migrator = MigrationAgent(llm_client=LLMClient(provider=CaptureProvider()))
    migrator.fix_compilation_errors(
        c_file_path=c_file,
        rust_path=rs_file,
        compilation_result=CompilationResult(
            compiled=False,
            errors=[CompilerError(type="type_error", message="mismatched types")],
            attempt=1,
        ),
        plan=MigrationPlan(),
        repair_history=history,
    )
    migrator.fix_behavioural_mismatches(
        c_file_path=c_file,
        rust_path=rs_file,
        unresolved_differences=["[t2] stdout mismatch"],
        plan=MigrationPlan(),
        passing_test_cases=["t1 (stdin='10\\n')"],
        repair_history=history,
    )

    assert "Repair History:" in captured_prompts[0]
    assert "type_error: E0308" in captured_prompts[0]
    assert "Previously Passing Tests" in captured_prompts[1]
    assert "t1 (stdin='10\\n')" in captured_prompts[1]

    state_mgr = StateManager(reports_dir=tmp_path / "reports")
    rec = state_mgr.create_record(c_file)
    rec.repair_history = history
    _, md_path = state_mgr.generate_reports(rec)
    md_text = md_path.read_text(encoding="utf-8")
    assert "## Repair History" in md_text
    assert "Compilation (Attempt 1)" in md_text


def test_run_clippy_handles_missing_cargo_toml(tmp_path: Path) -> None:
    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    compiler = CompilerAgent(execution_manager=exec_mgr)
    assert compiler.run_clippy(tmp_path / "nonexistent_crate", tmp_path) == []


def test_compiler_root_cause_extraction_and_cargo_validation(tmp_path: Path) -> None:
    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    compiler = CompilerAgent(execution_manager=exec_mgr)

    sample_json = (
        '{"level":"error","code":{"code":"E0308"},"message":"mismatched types",'
        '"spans":[{"file_name":"main.rs","line_start":2,"column_start":21,'
        '"label":"expected `i32`, found `&str`"}]}\n'
        '{"level":"error","code":{"code":"E0515"},"message":"cannot return reference to local variable `value`",'
        '"spans":[{"file_name":"main.rs","line_start":6,"column_start":5,"label":"returns a reference to data owned by the current function"}]}\n'
    )
    errs, _ = compiler._parse_rustc_json(sample_json)
    assert len(errs) == 2
    assert errs[0].type == "type_error"
    assert errs[0].expected_type == "i32"
    assert errs[0].found_type == "&str"
    assert errs[0].file == "main.rs"
    assert "i32" in errs[0].root_cause and errs[0].suggested_fix != ""
    assert errs[1].type == "lifetime_error"
    assert "owned value" in errs[1].suggested_fix

    crate_dir = tmp_path / "crate"
    crate_dir.mkdir()
    (crate_dir / "Cargo.toml").write_text(
        '[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n\n[dependencies]\nlibc = "0.2"\n',
        encoding="utf-8",
    )
    assert compiler.validate_cargo_toml(crate_dir) == []

    bad_dir = tmp_path / "bad_crate"
    bad_dir.mkdir()
    (bad_dir / "Cargo.toml").write_text('edition = "2021"\n', encoding="utf-8")
    issues = compiler.validate_cargo_toml(bad_dir)
    assert len(issues) >= 2


def test_build_agent_error_captures_id_location_and_condition() -> None:
    from core.error_tracker import build_agent_error

    def _boom() -> None:
        raise ValueError("503 UNAVAILABLE from Gemini")

    try:
        _boom()
    except ValueError as exc:
        detail = build_agent_error(
            stage="migration_planning",
            err=exc,
            condition="Planning calculator.c",
        )
        assert detail.error_id == "ERR-PLAN-001"
        assert detail.stage == "migration_planning"
        assert detail.file == "test_compiler.py"
        assert detail.function_name is not None
        assert detail.line is not None
        assert "Planning calculator.c" in detail.condition
        assert "Gemini" in detail.suggested_action
