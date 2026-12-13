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
