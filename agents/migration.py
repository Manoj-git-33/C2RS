"""Rust Migration Agent (Agent 4): Generates and repairs idiomatic Rust code."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from core.llm_client import LLMClient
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

    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    def migrate(
        self,
        c_file_path: Path,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        output_dir: Path,
        c2rust_baseline: Optional[str] = None,
    ) -> tuple[GeneratedRustCode, Path]:
        """Generate Rust code from the C source, analysis, plan, and optional C2Rust baseline."""
        logger.info("Generating Rust code for: %s", analysis.file)
        source_code = c_file_path.read_text(encoding="utf-8", errors="replace")

        baseline_section = ""
        if c2rust_baseline:
            baseline_section = (
                "\n\nDeterministic C2Rust Baseline (for semantic reference only — DO NOT keep "
                "`#![feature(...)]`, `extern \"C\"`, raw pointers, or `unsafe` blocks; lift them "
                "into safe, idiomatic standard-library Rust):\n"
                f"```rust\n{c2rust_baseline}\n```\n"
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
            "3. When replicating `scanf`, NEVER call `read_line().trim().parse()` per variable (that breaks "
            "on space-separated inputs like `10 20 30`). Instead, use a `std::collections::VecDeque<String>` "
            "token buffer populated from `io::stdin().read_line(...)` and `split_whitespace()`:\n"
            "```rust\n"
            "fn next_token(buf: &mut std::collections::VecDeque<String>) -> Option<String> {\n"
            "    while buf.is_empty() {\n"
            "        let mut line = String::new();\n"
            "        if std::io::stdin().read_line(&mut line).ok()? == 0 { return None; }\n"
            "        buf.extend(line.split_whitespace().map(String::from));\n"
            "    }\n"
            "    buf.pop_front()\n"
            "}\n"
            "```\n"
            "   CRITICAL: Inside `for`/`while` input loops, NEVER use `if let Some(tok) = next_token(...) { if let Ok(v) = tok.parse() { i += 1; } }` without an `else` branch — that causes an INFINITE LOOP on EOF or non-numeric input! Always use `match next_token(...).and_then(|s| s.parse().ok()) { Some(v) => { ... }, None => { eprintln!(\"Invalid or insufficient input\"); std::process::exit(1); } }` (or `break` if the C code ignores EOF).\n"
            "4. Follow `plan.decision_table` and `plan.ub_safety_plan` strictly for all type, array, string (`char *`), pointer, "
            "and `malloc`/`free` representations. If `plan.ub_safety_plan` flags out-of-bounds `array_access`, use `.get()`/`.get_mut()`; "
            "if it flags `integer_overflow` or `division`, use `checked_add`/`checked_sub`/`checked_mul`/`checked_div`/`checked_rem` "
            "with explicit error handling (NEVER use `wrapping_*` as an automatic fallback for signed arithmetic, and always guard `i32::MIN / -1` as well as `/ 0`).\n"
            "   - Pointer & Memory Safety: convert non-owning C pointers to `&T`/`&mut T`/`&[T]`/`&mut [T]` (or `Option<&T>`/`Option<&mut T>` if nullable); "
            "convert `malloc`/`calloc`/`realloc` to `Box::new`/`vec![...]`/`Vec::with_capacity` with no manual `free`; "
            "use explicit lifetimes (e.g., `<'a>`) when returning references derived from borrowed inputs, or return owned `T`/`Box<T>` if escaping local scope; "
            "NEVER emit `*mut`/`*const` raw pointers or `unsafe` blocks when safe references or owned types suffice.\n"
            "   - Data Type & ABI Accuracy: follow `analysis.type_profile.target_info` (`long_bits`, `char_signed`, `data_model`) "
            "so `long`/`unsigned long` match the C target width (`i32`/`u32` on LLP64/ILP32, `i64`/`u64` on LP64); "
            "preserve signed vs unsigned types (`u32`, `u64`, `u16`, `u8`) and unsigned wrapping arithmetic (`wrapping_add` etc.); "
            "preserve `f32` (`float`) vs `f64` (`double`) precision and C promotion rules; distinguish `char` scalar (`i8`/`u8` or `b'A'`) "
            "from null-terminated `char[]`/`char*` strings; map `void*` to safe abstractions or `*mut std::ffi::c_void` / `.cast()`.\n"
            "   - Idiomatic Rust & Ownership: use expression-based returns (omit trailing `return` on final expressions), "
            "omit `mut` on variables that are never mutated, avoid unnecessary `.clone()`, use `Option<T>`/`Result<T, E>` "
            "for recoverable errors (while preserving exact C error codes/outputs where callers expect them), and never duplicate helper functions.\n"
            "   - Function Signatures & Nested Structures: preserve C function names, parameter types, and return types; "
            "migrate functions in `plan.dependency_migration_order` (callees/shared types before callers); "
            "define `enum`/`struct`/`union` types in dependency order (using `Option<Box<Self>>` for recursive nodes, and `#[repr(C)]` / `extern \"C\"` "
            "when C ABI layout or FFI callbacks are required). Document any unavoidable `unsafe` block with a `// SAFETY: ...` comment.\n"
            "   - Minimal Necessary Changes: do NOT invent extra helper abstractions or alter simple functions unnecessarily.\n"
            "5. Format the Rust code cleanly across multiple lines with 4-space indentation "
            "(never put the entire program on a single line). Output ONLY valid Rust code in "
            "the `rust_code` field (no markdown fences).\n\n"
            f"Analysis Report:\n{analysis.model_dump_json(indent=2)}\n\n"
            f"Migration Plan:\n{plan.model_dump_json(indent=2)}\n\n"
            f"Original C Source ({analysis.file}):\n```c\n{source_code}\n```"
            f"{baseline_section}"
        )

        generated = self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedRustCode,
            system_instruction=(
                "You are an expert Rust systems programmer. Produce compilable, safe, idiomatic Rust."
            ),
        )
        rust_path = self._save_rust_file(c_file_path, output_dir, generated.rust_code)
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
        diagnostics_summary = "\n".join(
            f"- [{e.type}{f'/{e.code}' if e.code else ''}] {e.file or rust_path.name}:{e.line or '?'}:{e.column or '?'} "
            f"{e.message}"
            + (f" | expected={e.expected_type}, found={e.found_type}" if e.expected_type or e.found_type else "")
            + (f" | root_cause={e.root_cause}" if e.root_cause else "")
            + (f" | fix={e.suggested_fix}" if e.suggested_fix else "")
            for e in compilation_result.errors
        ) or "- See raw stderr"

        prompt = (
            "The generated Rust code failed to compile. Fix ONLY the failing lines/functions based on the "
            "compiler root-cause diagnostics below, preserving all already-correct functions and exact "
            "behavioral equivalence with the original C program.\n\n"
            f"Root-Cause Diagnostics:\n{diagnostics_summary}\n\n"
            f"Compiler Errors (JSON):\n{compilation_result.model_dump_json(indent=2)}\n\n"
            f"Repair History:\n{history_text}\n\n"
            f"Current Rust Code:\n```rust\n{current_rust}\n```\n\n"
            f"Migration Plan:\n{plan.model_dump_json(indent=2)}\n\n"
            f"Original C Source:\n```c\n{c_source}\n```"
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

        prompt = (
            "The generated Rust code does not follow the Migration Plan / Decision Table. "
            "Update the Rust code so it satisfies every planned decision while preserving exact C behavior.\n\n"
            f"Validation Issues:\n{issues_text}\n\n"
            f"Repair History:\n{history_text}\n\n"
            f"Current Rust Code:\n```rust\n{current_rust}\n```\n\n"
            f"Migration Plan:\n{plan.model_dump_json(indent=2)}\n\n"
            f"Original C Source:\n```c\n{c_source}\n```"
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
        prompt = (
            "The generated Rust code compiled, but differential testing against the original C "
            "program found behavioral/output mismatches. Fix the Rust code so its stdout, stderr, "
            "and exit codes match the C program exactly WITHOUT breaking any previously passing tests.\n\n"
            f"Observed Mismatches:\n{diff_text}\n\n"
            f"Previously Passing Tests (must continue to pass):\n{passing_text}\n\n"
            f"Repair History:\n{history_text}\n\n"
            f"Current Rust Code:\n```rust\n{current_rust}\n```\n\n"
            f"Migration Plan:\n{plan.model_dump_json(indent=2)}\n\n"
            f"Original C Source:\n```c\n{c_source}\n```"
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

    def _save_rust_file(self, c_file_path: Path, output_dir: Path, rust_code: str) -> Path:
        output_dir.mkdir(parents=True, exist_ok=True)
        rust_path = output_dir / f"{c_file_path.stem}.rs"
        self._write_clean_code(rust_path, rust_code)
        return rust_path

    @staticmethod
    def _write_clean_code(rust_path: Path, rust_code: str) -> None:
        cleaned = rust_code.strip()
        if cleaned.startswith("```rust"):
            cleaned = cleaned[len("```rust") :].strip()
        elif cleaned.startswith("```"):
            cleaned = cleaned[3:].strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()
        rust_path.write_text(cleaned + "\n", encoding="utf-8")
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
