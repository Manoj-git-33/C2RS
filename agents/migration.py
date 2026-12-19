"""Rust Migration Agent (Agent 4): Generates and repairs idiomatic Rust code."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from core.llm_client import LLMClient
from core.model_context import ModelContextBuilder
from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    RepairHistoryEntry,
)

logger = logging.getLogger(__name__)


class MigrationAgent:
    """Generates equivalent idiomatic Rust code and repairs compilation errors."""

    @staticmethod
    def _stdin_strategy_guidance(plan: MigrationPlan) -> str:
        """Return concrete guidance for the deterministic input strategy selected by the planner."""
        if plan.stdin_strategy != "streaming_tokens":
            return ""
        return (
            "\nFor this scanf-based program, implement incremental token input. The following "
            "small helper is an acceptable reference; adapt only the token type if needed:\n"
            "```rust\n"
            "use std::io::BufRead;\n\n"
            "fn next_i32<R: BufRead>(reader: &mut R, pending: &mut String) -> Option<i32> {\n"
            "    loop {\n"
            "        if let Some(token) = pending.split_whitespace().next().map(str::to_owned) {\n"
            "            let start = pending.len() - pending.trim_start().len();\n"
            "            pending.drain(..start + token.len());\n"
            "            return token.parse().ok();\n"
            "        }\n"
            "        pending.clear();\n"
            "        if reader.read_line(pending).ok()? == 0 {\n"
            "            return None;\n"
            "        }\n"
            "    }\n"
            "}\n"
            "```\n"
            "Lock stdin once, keep one pending String, flush the prompt, then call next_i32 "
            "for n and each array element. This reads multiple tokens from one line and can "
            "continue reading later lines without waiting for EOF. Do not parse an entire line "
            "as one integer.\n"
        )

    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    def migrate(
        self,
        c_file_path: Path,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        output_dir: Path,
        format_with_rustfmt: bool = True,
    ) -> tuple[GeneratedRustCode, Path]:
        """Generate Rust code directly from the C source, analysis, and migration plan."""
        logger.info("Generating Rust code for: %s", analysis.file)
        source_code = c_file_path.read_text(encoding="utf-8", errors="replace")

        context = ModelContextBuilder.compose(
            "rust_generation",
            ModelContextBuilder.json_section("Analysis Report", analysis),
            ModelContextBuilder.json_section("Migration Plan", plan),
            ModelContextBuilder.code_section(f"Original C Source ({analysis.file})", source_code, "c"),
        )
        prompt = (
            "Generate a complete, standalone, idiomatic Rust source file (.rs) that is "
            "behaviorally equivalent to the original C program.\n\n"
            "Critical rules:\n"
            "1. Do NOT blindly translate C syntax line-by-line; understand the intended behavior "
            "and write clean, safe, idiomatic Rust.\n"
            "2. Preserve ALL externally observable behavior: exact stdout text AND exact whitespace "
            "(including trailing spaces in `printf(\"%d \", ...)` — never strip or alter spacing), prompts "
            "(call `io::stdout().flush()` after `print!` before reading stdin), stderr messages, "
            "exit codes (`std::process::exit`), and arithmetic semantics (e.g., C integer division "
            "truncating toward zero matches Rust `i32` `/` operator, and handle division-by-zero checks).\n"
            "3. Preserve C `scanf` whitespace/token semantics. The planner-selected `stdin_strategy` "
            "is authoritative: `streaming_tokens` means read one whitespace-delimited token at a time "
            "from a locked `BufRead` stream, retaining unconsumed tokens from the current line; do NOT "
            "use `read_line` as though each line contains exactly one value, and do NOT use "
            "`read_to_string` because a prompted interactive program must not wait for EOF. "
            "`batch_tokens` may use `read_to_string` plus `split_whitespace`; `line_oriented` should "
            "preserve line boundaries. For `streaming_tokens`, a small `next_i32` helper using "
            "`BufRead::read_line` and a pending String is appropriate: repeatedly take the first "
            "`split_whitespace()` token, remove only that token from the pending buffer, and read "
            "another line only when no token remains. This supports multiple integers per line and "
            "values spread across lines without waiting for EOF. Flush stdout before the first read "
            "when the C program displays a prompt. Do not add VecDeque or a generic input framework.\n"
            "4. Follow `plan.stdin_strategy`, `plan.decision_table`, `plan.simplification_decisions`, "
            "`plan.code_quality_constraints`, `plan.compatibility_constraints`, and `plan.ub_safety_plan`. "
            "Apply a simplification only when its behavior and compatibility conditions are satisfied. "
            "A Rust slice (`&[T]` or `&mut [T]`) already carries its length, so do not retain a separate "
            "length parameter for an internal function unless it is needed for a compatibility contract, "
            "the function intentionally operates on only a prefix, or the original semantics require it. "
            "Do not change public APIs or C ABI signatures without explicit evidence that this is allowed. "
            "Prefer direct iterator/standard-library expressions over manual loops only when overflow, "
            "ordering, side effects, and output behavior remain equivalent.\n"
            "5. Keep the implementation as small and direct as correctness permits: do not add unused "
            "variables, redundant helper functions, wrapper layers, unnecessary clones/allocations, or "
            "generic input frameworks. Do not optimize solely for fewer lines; correctness, safety, "
            "compatibility, and performance take priority.\n"
            "6. If `plan.ub_safety_plan` flags out-of-bounds `array_access`, use `.get()`/`.get_mut()`; "
            "if it flags `integer_overflow`, use `checked_*`/`wrapping_*`; if it flags `division`, guard against zero. "
            "Avoid `unsafe` blocks unless strictly necessary and justified in the plan.\n"
            "7. Pointer and alias preservation is mandatory:\n"
            "   - Preserve the pointer depth and referent relationships described in the "
            "migration plan, especially for `T **` and deeper pointer levels.\n"
            "   - Distinguish updating a pointee from reassigning a pointer variable.\n"
            "   - Preserve pointer redirection across function calls and subsequent "
            "dereferences; do not replace an alias with an unrelated local variable.\n"
            "   - When using nested mutable references, ensure every borrow is valid "
            "and avoid overlapping mutable and immutable borrows.\n"
            "   - Do not read or print a directly borrowed variable while its mutable "
            "reference remains active. Access it through the appropriate reference "
            "when that preserves the C semantics.\n"
            "   - Do not solve borrow-checker errors by deleting operations, changing "
            "the pointer target, cloning values, or changing observable behavior.\n"
            "   - Use raw pointers and narrowly scoped `unsafe` only when safe references "
            "cannot preserve the required C aliasing behavior; document the reason.\n"
            "   - Verify pointer state transitions from initialization through every "
            "function call and final dereference before returning the generated code.\n"
            "8. Format the Rust code cleanly across multiple lines with 4-space indentation "
            "(never put the entire program on a single line). Before returning, perform a final "
            "consistency audit covering pointer state, output statements, input behavior, "
            "exit codes, and all observable side effects. Output ONLY valid Rust code in "
            "the `rust_code` field (no markdown fences).\n"
                        "9. Critical undefined behaviour policy:\n"
            "   - Treat analysis.ub_report.has_critical_ub as a blocking "
            "source-level correctness condition.\n"
            "   - Never infer an uninitialized variable's value from GCC output, "
            "a test execution, stack contents, or observed runtime behaviour.\n"
            "   - Never replace an uninitialized variable with a hardcoded "
            "constant merely to match one execution.\n"
            "   - Never use differential test output as the intended value of "
            "an undefined C expression.\n"
            "   - If a critical UB finding exists, do not claim that the generated "
            "Rust is behaviourally equivalent to the original C program.\n"
            "   - Preserve the finding in the migration report and require "
            "source correction or an explicitly selected remediation policy.\n"
            f"Planner-selected stdin strategy: {plan.stdin_strategy}\n"
            f"{self._stdin_strategy_guidance(plan)}\n\n"
            f"{context}"
        )

        generated = self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedRustCode,
            system_instruction=(
                "You are an expert Rust systems programmer. Produce compilable, safe, idiomatic Rust."
            ),
        )
        rust_path = self._save_rust_file(
            c_file_path, output_dir, generated.rust_code, format_with_rustfmt=format_with_rustfmt
        )
        return generated, rust_path

    def fix_compilation_errors(
        self,
        c_file_path: Path,
        rust_path: Path,
        compilation_result: CompilationResult,
        plan: MigrationPlan,
        repair_history: Optional[list[RepairHistoryEntry]] = None,
    ) -> GeneratedRustCode:
        """Repair Rust code based on rustc diagnostics and overwrite the generated .rs file."""
        logger.info(
            "Requesting Rust fix for %s (attempt %d)",
            rust_path.name,
            compilation_result.attempt,
        )
        current_rust = rust_path.read_text(encoding="utf-8", errors="replace")
        c_source = c_file_path.read_text(encoding="utf-8", errors="replace")
        history_text = self._format_repair_history(repair_history)

        context = ModelContextBuilder.compose(
            "compilation_repair",
            ModelContextBuilder.json_section("Compiler Diagnostics", compilation_result),
            ModelContextBuilder.text_section("Repair History", history_text),
            ModelContextBuilder.code_section("Current Rust Code", current_rust, "rust"),
            ModelContextBuilder.json_section("Migration Plan", plan),
            ModelContextBuilder.code_section("Original C Source", c_source, "c"),
        )
        prompt = (
            "The generated Rust code failed to compile. Fix all compiler errors while preserving "
            "the original C program's defined observable behavior. Make the smallest justified repair "
            "and do not remove previously correct behavior.\n\n"
            f"Planner-selected stdin strategy: {plan.stdin_strategy}\n"
            f"{self._stdin_strategy_guidance(plan)}\n\n{context}"
        )

        fixed = self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedRustCode,
            system_instruction="You are an expert Rust compiler troubleshooter.",
        )
        self._write_clean_code(rust_path, fixed.rust_code)
        return fixed

    def fix_validation_issues(
        self,
        c_file_path: Path,
        rust_path: Path,
        issues_summary: list[str],
        plan: MigrationPlan,
        repair_history: Optional[list[RepairHistoryEntry]] = None,
    ) -> GeneratedRustCode:
        """Repair generated Rust code to align with the PlannerAgent's MigrationPlan."""
        logger.info("Requesting plan-validation fix for %s", rust_path.name)
        current_rust = rust_path.read_text(encoding="utf-8", errors="replace")
        c_source = c_file_path.read_text(encoding="utf-8", errors="replace")
        issues_text = "\n".join(f"- {item}" for item in issues_summary)
        history_text = self._format_repair_history(repair_history)

        context = ModelContextBuilder.compose(
            "plan_validation_repair",
            ModelContextBuilder.text_section("Validation Issues", issues_text),
            ModelContextBuilder.text_section("Repair History", history_text),
            ModelContextBuilder.code_section("Current Rust Code", current_rust, "rust"),
            ModelContextBuilder.json_section("Migration Plan", plan),
            ModelContextBuilder.code_section("Original C Source", c_source, "c"),
        )
        prompt = (
            "The generated Rust code does not follow the Migration Plan / Decision Table. "
            "Make the smallest change needed to satisfy the plan while preserving the original "
            "C program's defined behavior and public API/ABI constraints.\n\n"
            f"Planner-selected stdin strategy: {plan.stdin_strategy}\n"
            f"{self._stdin_strategy_guidance(plan)}\n\n{context}"
        )

        fixed = self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedRustCode,
            system_instruction="You are an expert Rust systems programmer enforcing architectural migration plans.",
        )
        self._write_clean_code(rust_path, fixed.rust_code)
        return fixed

    def fix_behavioural_mismatches(
        self,
        c_file_path: Path,
        rust_path: Path,
        unresolved_differences: list[str],
        plan: MigrationPlan,
        passing_test_cases: Optional[list[str]] = None,
        repair_history: Optional[list[RepairHistoryEntry]] = None,
    ) -> GeneratedRustCode:
        """Repair Rust code when differential testing finds stdout/stderr/exit-code mismatches."""
        logger.info("Requesting behavioural fix for %s", rust_path.name)
        current_rust = rust_path.read_text(encoding="utf-8", errors="replace")
        c_source = c_file_path.read_text(encoding="utf-8", errors="replace")

        diff_text = "\n".join(f"- {d}" for d in unresolved_differences)
        passing_text = "\n".join(f"- {p}" for p in (passing_test_cases or [])) or "- None"
        history_text = self._format_repair_history(repair_history)
        context = ModelContextBuilder.compose(
            "behavioral_repair",
            ModelContextBuilder.text_section("Observed Mismatches", diff_text),
            ModelContextBuilder.text_section("Previously Passing Tests (must remain passing)", passing_text),
            ModelContextBuilder.text_section("Repair History", history_text),
            ModelContextBuilder.code_section("Current Rust Code", current_rust, "rust"),
            ModelContextBuilder.json_section("Migration Plan", plan),
            ModelContextBuilder.code_section("Original C Source", c_source, "c"),
        )
        prompt = (
            "Differential testing found behavioral mismatches. Repair the Rust implementation "
            "with the smallest justified change. Preserve all previously passing tests and the "
            "original C program's defined observable behavior. Do not invent behavior for C undefined behavior.\n\n"
            f"Planner-selected stdin strategy: {plan.stdin_strategy}\n"
            f"{self._stdin_strategy_guidance(plan)}\n\n{context}"
        )

        fixed = self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedRustCode,
            system_instruction="You are an expert Rust systems programmer fixing differential test mismatches.",
        )
        self._write_clean_code(rust_path, fixed.rust_code)
        return fixed

    @staticmethod
    def _format_repair_history(repair_history: Optional[list[RepairHistoryEntry]]) -> str:
        if not repair_history:
            return "- Initial attempt"
        return "\n".join(
            f"- [{entry.stage} attempt {entry.attempt}] {entry.outcome}: {entry.summary}"
            for entry in repair_history
        )

    def _save_rust_file(
        self, c_file_path: Path, output_dir: Path, rust_code: str, *, format_with_rustfmt: bool = True
    ) -> Path:
        output_dir.mkdir(parents=True, exist_ok=True)
        rust_path = output_dir / f"{c_file_path.stem}.rs"
        self._write_clean_code(rust_path, rust_code, format_with_rustfmt=format_with_rustfmt)
        return rust_path

    @staticmethod
    def _write_clean_code(
        rust_path: Path, rust_code: str, *, format_with_rustfmt: bool = True
    ) -> None:
        cleaned = rust_code.strip()
        if cleaned.startswith("```rust"):
            cleaned = cleaned[len("```rust") :].strip()
        elif cleaned.startswith("```"):
            cleaned = cleaned[3:].strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()
        rust_path.write_text(cleaned + "\n", encoding="utf-8")
        if not format_with_rustfmt:
            return
        rustfmt_bin = shutil.which("rustfmt")
        if not rustfmt_bin:
            candidate = Path.home() / ".cargo" / "bin" / "rustfmt.exe"
            if candidate.exists():
                rustfmt_bin = str(candidate)
        if rustfmt_bin:
            subprocess.run(
                [rustfmt_bin, "--edition", "2021", str(rust_path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
