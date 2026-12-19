"""Rust Migration Agent (Agent 4): Generates and repairs idiomatic Rust code."""

from __future__ import annotations

import logging
import re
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
        """Return concrete guidance for the deterministic input/IO strategy selected by the planner."""
        io_strat = getattr(plan, "io_strategy", "auto")
        if plan.stdin_strategy == "streaming_tokens":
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
        if plan.stdin_strategy == "line_oriented" or io_strat == "line_oriented":
            return (
                "\nFor this line-oriented program (fgets/getline), use `BufRead::read_line(&mut line)` "
                "on locked `io::stdin().lock()` and preserve line boundaries and EOF (`Ok(0)`) behavior. "
                "Do not read all of stdin with `read_to_string`.\n"
            )
        if io_strat == "binary_io":
            return (
                "\nFor this binary I/O program (fread/fwrite), use `std::io::Read` and `std::io::Write` "
                "on byte slices (`&[u8]` / `&mut [u8]`), preserving exact byte counts and flushing output.\n"
            )
        if io_strat == "file_io":
            return (
                "\nFor this file I/O program (fopen/fprintf/fscanf), use `std::fs::File` with "
                "`std::io::BufReader` / `std::io::BufWriter`, preserving file open/error exit semantics.\n"
            )
        return ""

    @staticmethod
    def validate_generated_output(
        rust_code: str,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
    ) -> list[str]:
        """Validate completeness, placeholders, function preservation, and unsafe invariants."""
        issues: list[str] = []
        if not rust_code or not rust_code.strip():
            return ["Generated Rust code is empty."]

        defined_fns = set(re.findall(r"\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\b", rust_code))
        for c_fn in analysis.functions:
            if c_fn not in defined_fns:
                issues.append(f"Missing C function `{c_fn}` in generated Rust code.")

        for marker in ("todo!(", "unimplemented!(", "TODO"):
            if marker in rust_code:
                issues.append(f"Unexplained placeholder `{marker}` found in generated Rust code.")

        if re.search(r"\bunsafe\b", rust_code) and "// SAFETY:" not in rust_code:
            issues.append("`unsafe` block/fn present without a `// SAFETY:` invariant comment.")

        if getattr(plan, "no_std_required", False):
            if "#![no_std]" not in rust_code:
                issues.append("Embedded `#![no_std]` attribute missing for `no_std` target.")
            if "std::" in rust_code or "println!" in rust_code or "eprintln!" in rust_code:
                issues.append("Host `std::` or `println!` used in `#![no_std]` embedded migration.")

        return issues

    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    def migrate(
        self,
        c_file_path: Path,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        output_dir: Path,
        c2rust_baseline: Optional[str] = None,
        format_with_rustfmt: bool = True,
    ) -> tuple[GeneratedRustCode, Path]:
        """Generate Rust code from the C source, analysis, plan, and optional C2Rust baseline."""
        logger.info("Generating Rust code for: %s", analysis.file)
        source_code = c_file_path.read_text(encoding="utf-8", errors="replace")

        sections = [
            ModelContextBuilder.json_section("Analysis Report", analysis),
            ModelContextBuilder.json_section("Migration Plan", plan),
            ModelContextBuilder.code_section(f"Original C Source ({analysis.file})", source_code, "c"),
        ]
        if c2rust_baseline:
            sections.append(
                ModelContextBuilder.code_section(
                    "Deterministic C2Rust Baseline (for semantic reference only — DO NOT keep `#![feature(...)]`, `extern \"C\"`, raw pointers, or `unsafe` blocks; lift them into safe, idiomatic standard-library Rust)",
                    c2rust_baseline,
                    "rust",
                )
            )
        context = ModelContextBuilder.compose("rust_generation", *sections)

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
            "   - Pointer Depth, Aliasing & Redirection: follow the pointer-depth and alias decisions in the migration plan, especially for `T **` and deeper pointer levels; "
            "distinguish updating a pointee from reassigning a pointer variable; "
            "preserve pointer redirection across function calls and subsequent dereferences (do not replace an alias with an unrelated local variable); "
            "when using nested mutable references, ensure every borrow is valid and avoid overlapping mutable and immutable borrows (do not read or print a directly borrowed variable while its mutable borrow is active); "
            "use raw pointers and narrowly scoped `unsafe` only when safe references cannot preserve the required C aliasing behavior and document the reason; "
            "verify pointer state transitions from initialization through every function call and final dereference.\n"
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
            "the `rust_code` field (no markdown fences). Do not emit `todo!()` or `unimplemented!()` placeholders.\n"
            "   - Respect `analysis.semantic_profile.integer_semantics` (signed/unsigned conversions, narrowing, division, shifts) "
            "and `evaluation_order_notes` (split unsequenced/unspecified subexpressions into explicit `let` bindings).\n"
            "   - Respect `plan.platform_constraints` (ABI widths, `volatile` MMIO via `ptr::read_volatile`/`write_volatile`, `_Atomic` via `std::sync::atomic`).\n"
            + ("   - EMBEDDED `#![no_std]` TARGET: emit `#![no_std]`, use `core::` instead of `std::`, and do NOT use `println!`, `Vec`, or heap allocation unless allocator is available.\n" if getattr(plan, "no_std_required", False) else "")
            + "   - Every `unsafe` block MUST include a `// SAFETY: <invariant>` comment explaining pointer validity, bounds, and aliasing.\n\n"
            f"Planner-selected stdin strategy: {plan.stdin_strategy} | io_strategy: {getattr(plan, 'io_strategy', 'auto')}\n"
            + (
                "Platform constraints:\n" + "\n".join(f"- {c}" for c in getattr(plan, "platform_constraints", [])) + "\n"
                if getattr(plan, "platform_constraints", [])
                else ""
            )
            + f"{self._stdin_strategy_guidance(plan)}\n\n"
            f"{context}"
        )

        generated = self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedRustCode,
            system_instruction=(
                "You are an expert Rust systems programmer. Produce compilable, safe, idiomatic Rust."
            ),
        )
        val_issues = self.validate_generated_output(generated.rust_code, analysis, plan)
        for issue in val_issues:
            if issue not in generated.notes:
                generated.notes.append(issue)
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
        analysis: Optional[CAnalysisReport] = None,
        c2rust_baseline: Optional[str] = None,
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
            f"- [{'PRIMARY' if getattr(e, 'is_primary', True) else 'CASCADING'} {e.type}{f'/{e.code}' if e.code else ''} | origin={getattr(e, 'origin', 'generated_code')}] "
            f"{e.file or rust_path.name}:{e.line or '?'}:{e.column or '?'} {e.message}"
            + (f" | expected={e.expected_type}, found={e.found_type}" if e.expected_type or e.found_type else "")
            + (f" | root_cause={e.root_cause}" if e.root_cause else "")
            + (f" | compiler_suggestion={e.compiler_suggestion}" if getattr(e, "compiler_suggestion", None) else "")
            + (f" | fix={e.suggested_fix}" if e.suggested_fix else "")
            for e in compilation_result.errors
        ) or "- See raw stderr"

        sections = [
            ModelContextBuilder.text_section("Root-Cause Diagnostics", diagnostics_summary),
            ModelContextBuilder.json_section("Compiler Errors (JSON)", compilation_result),
            ModelContextBuilder.text_section("Repair History", history_text),
            ModelContextBuilder.code_section("Current Rust Code", current_rust, "rust"),
            ModelContextBuilder.json_section("Migration Plan", plan),
            ModelContextBuilder.code_section("Original C Source", c_source, "c"),
        ]
        if analysis is not None:
            sections.append(ModelContextBuilder.json_section("Analysis Report", analysis))
        if c2rust_baseline:
            sections.append(
                ModelContextBuilder.code_section("Deterministic C2Rust Baseline", c2rust_baseline, "rust")
            )
        context = ModelContextBuilder.compose("compilation_repair", *sections)

        prompt = (
            "The generated Rust code failed to compile. Before editing, determine:\n"
            "1. What caused the primary compilation error?\n"
            "2. Which generated Rust construct is responsible?\n"
            "3. What is the smallest localized safe correction?\n"
            "4. Does the correction preserve exact C semantics and Migration Plan decisions?\n\n"
            "Strict rules:\n"
            "- Do NOT fix compilation errors by blindly changing ownership, replacing references with raw pointers, "
            "adding `unsafe` blocks, or removing functionality.\n"
            "- Prefer compiler_suggestion when it preserves C semantics.\n"
            "- Preserve all already-correct functions and passing behaviour.\n\n"
            f"Planner-selected stdin strategy: {plan.stdin_strategy} | io_strategy: {getattr(plan, 'io_strategy', 'auto')}\n"
            f"{self._stdin_strategy_guidance(plan)}\n\n"
            f"{context}"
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
            f"Planner-selected stdin strategy: {plan.stdin_strategy}\n"
            f"{self._stdin_strategy_guidance(plan)}\n\n"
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
            f"Planner-selected stdin strategy: {plan.stdin_strategy}\n"
            f"{self._stdin_strategy_guidance(plan)}\n\n"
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
