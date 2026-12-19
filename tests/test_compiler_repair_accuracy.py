"""Targeted accuracy tests for compilation diagnostics & automatic repair (Stage 7)."""

import json
from pathlib import Path

from agents.compiler import CompilerAgent
from agents.migration import MigrationAgent
from core.clang_parser import ClangParser
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from core.providers.base_provider import LLMProvider, LLMResponse, TokenUsage
from models.migration_models import (
    CompilationResult,
    CompilerError,
    GeneratedRustCode,
    MigrationPlan,
    RepairHistoryEntry,
)


def test_compiler_classifies_trait_unsafe_ffi_platform_and_cargo_errors(tmp_path: Path) -> None:
    compiler = CompilerAgent(execution_manager=ExecutionManager(workspace_root=tmp_path))

    samples = [
        ("E0277", "the trait bound `Foo: Clone` is not satisfied", "trait_error", "generated_code"),
        ("E0133", "dereference of raw pointer is unsafe and requires unsafe function or block", "unsafe_error", "generated_code"),
        ("E0517", "attribute should be applied to a struct, enum, or union: repr(C)", "ffi_abi_error", "generated_code"),
        (None, "failed to parse manifest at `Cargo.toml`", "cargo_config_error", "configuration"),
        (None, "could not find `windows` in `os` for target_os", "platform_error", "generated_code"),
    ]
    for code, msg, expected_type, expected_origin in samples:
        payload = json.dumps({
            "level": "error",
            "message": msg,
            "code": {"code": code} if code else None,
            "spans": [{"file_name": "main.rs", "line_start": 12, "column_start": 5}],
        })
        errors, _ = compiler._parse_rustc_json(payload)
        assert len(errors) == 1
        assert errors[0].type == expected_type
        assert errors[0].origin == expected_origin


def test_compiler_extracts_suggestion_and_marks_cascading_errors(tmp_path: Path) -> None:
    compiler = CompilerAgent(execution_manager=ExecutionManager(workspace_root=tmp_path))

    raw = "\n".join([
        json.dumps({
            "level": "error",
            "message": "mismatched types",
            "code": {"code": "E0308"},
            "spans": [
                {
                    "file_name": "demo.rs",
                    "line_start": 5,
                    "column_start": 14,
                    "label": "expected `i32`, found `usize`",
                    "suggested_replacement": "x as i32",
                }
            ],
            "children": [{"level": "help", "message": "you can convert a `usize` to an `i32`"}],
        }),
        json.dumps({
            "level": "error",
            "message": "aborting due to 1 previous error",
            "code": None,
            "spans": [],
        }),
    ])
    errors, _ = compiler._parse_rustc_json(raw)
    assert len(errors) == 2
    assert errors[0].is_primary is True
    assert errors[0].compiler_suggestion is not None
    assert "x as i32" in errors[0].compiler_suggestion
    assert errors[1].is_primary is False


def test_fix_compilation_errors_uses_full_context_and_forbids_blind_unsafe(tmp_path: Path) -> None:
    captured: list[str] = []

    class _CapProvider(LLMProvider):
        def generate(self, prompt, response_schema=None, system_instruction=None, temperature=0.1):
            captured.append(prompt)
            return LLMResponse(
                text="",
                parsed=GeneratedRustCode(rust_code="fn main() { let _x: i32 = 1; }\n"),
                model="stub",
                usage=TokenUsage(),
            )

    c_file = tmp_path / "demo.c"
    c_file.write_text("int main(void) { return 1; }\n", encoding="utf-8")
    rs_file = tmp_path / "demo.rs"
    rs_file.write_text("fn main() { let _x: i32 = 1usize; }\n", encoding="utf-8")

    analysis = ClangParser().parse_file(c_file)
    migrator = MigrationAgent(llm_client=LLMClient(provider=_CapProvider()))
    migrator.fix_compilation_errors(
        c_file_path=c_file,
        rust_path=rs_file,
        compilation_result=CompilationResult(
            compiled=False,
            errors=[
                CompilerError(
                    type="type_error",
                    code="E0308",
                    message="mismatched types",
                    file="demo.rs",
                    line=1,
                    compiler_suggestion="1usize as i32",
                )
            ],
            attempt=1,
        ),
        plan=MigrationPlan(),
        repair_history=[
            RepairHistoryEntry(
                stage="compilation",
                attempt=1,
                outcome="FAILED",
                error_classification="type_error",
                root_cause="expected i32, found usize",
                location="demo.rs:1",
                repair_strategy="minimal_cast",
                accepted=False,
                summary="E0308",
            )
        ],
        analysis=analysis,
        c2rust_baseline="pub unsafe extern \"C\" fn main() -> i32 { 1 }",
    )
    prompt = captured[0]
    assert "Analysis Report" in prompt
    assert "Deterministic C2Rust Baseline" in prompt
    assert "1usize as i32" in prompt
    assert "Do NOT fix compilation errors by blindly" in prompt
