"""Unit tests for CompilerAgent and ExecutionManager."""

import json
from pathlib import Path

from agents.compiler import CompilerAgent
from core.execution_manager import ExecutionManager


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
