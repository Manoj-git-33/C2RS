"""Pure Gemini-only C-to-Rust experiment (no compiler, Clang, or transpiler calls)."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from pydantic import BaseModel, Field

from agents.migration import MigrationAgent
from agents.planner import PlannerAgent
from core.model_context import ModelContextBuilder
from config.settings import Settings
from models.analysis_models import CAnalysisReport
from models.migration_models import GeneratedRustCode, MigrationPlan

logger = logging.getLogger(__name__)


class GeminiCodeReview(BaseModel):
    """AI review only; this is not compiler or runtime verification."""
    approved: bool = False
    confidence: int = Field(default=0, ge=0, le=100)
    summary: str
    correctness_risks: list[str] = Field(default_factory=list)
    missing_behaviors: list[str] = Field(default_factory=list)
    memory_safety_concerns: list[str] = Field(default_factory=list)
    compatibility_concerns: list[str] = Field(default_factory=list)
    suggested_fixes: list[str] = Field(default_factory=list)
    suggested_test_cases: list[str] = Field(default_factory=list)


@dataclass
class GeminiOnlyResult:
    source_path: Path
    rust_path: Optional[Path]
    report_json: Path
    report_md: Path
    elapsed_seconds: float
    c_lines: int
    rust_lines: int
    analysis: Optional[CAnalysisReport]
    plan: Optional[MigrationPlan]
    generated: Optional[GeneratedRustCode]
    review: Optional[GeminiCodeReview]
    token_usage: dict[str, int]
    success: bool
    error: Optional[str] = None


Progress = Optional[Callable[[int, int, str], None]]


class GeminiOnlyRunner:
    """Runs analysis, planning, generation, self-review and reporting with Gemini only."""

    def __init__(self, settings: Settings, progress_callback: Progress = None) -> None:
        from core.llm_client import LLMClient
        from agents.migration import MigrationAgent
        from agents.planner import PlannerAgent
        self.settings = settings
        self.progress_callback = progress_callback
        self.client = LLMClient.from_settings(settings)
        self.planner = PlannerAgent(self.client)
        self.migrator = MigrationAgent(self.client)

    def _emit(self, step: int, message: str) -> None:
        if self.progress_callback:
            self.progress_callback(step, 5, message)

    def _analyze(self, source_path: Path) -> CAnalysisReport:
        source = source_path.read_text(encoding="utf-8", errors="replace")
        context = ModelContextBuilder.compose(
            "gemini_only_analysis",
            ModelContextBuilder.text_section("File", f"{source_path.name}\nPath: {source_path.resolve()}"),
            ModelContextBuilder.code_section("C Source", source, "c"),
        )
        prompt = (
            "Analyze this C program for migration to Rust. This is semantic source analysis, "
            "not code generation. Do not use or assume compiler/AST results. Inspect the source "
            "carefully and return a complete CAnalysisReport JSON: identify functions and calls, "
            "variables and scopes, types, structs/enums, arrays, pointers, allocation/free, "
            "I/O, dependencies, control-flow constructs, platform assumptions, integer widths, "
            "undefined-behavior risks, uninitialized data, aliasing, volatile/hardware access, "
            "and unsupported or uncertain constructs. Set file and file_path to the supplied "
            "values. Be conservative: mark uncertainty and do not claim proof of safety.\n\n"
            f"{context}"
        )
        return self.client.generate_structured(
            prompt=prompt,
            response_schema=CAnalysisReport,
            system_instruction="You are an expert C language analyst. Return source-grounded structured analysis.",
        )

    def _review(self, source_path: Path, analysis: CAnalysisReport, plan: MigrationPlan,
                generated: GeneratedRustCode) -> GeminiCodeReview:
        source = source_path.read_text(encoding="utf-8", errors="replace")
        context = ModelContextBuilder.compose(
            "gemini_only_review",
            ModelContextBuilder.code_section("Original C Source", source, "c"),
            ModelContextBuilder.json_section("Analysis", analysis),
            ModelContextBuilder.json_section("Migration Plan", plan),
            ModelContextBuilder.code_section("Generated Rust", generated.rust_code, "rust"),
        )
        prompt = (
            "Independently review the generated Rust against the original C source and migration plan. "
            "Do not claim that code compiles, runs, is equivalent, or is memory-safe: no compiler or "
            "runtime tests were executed. Look for missing behavior, semantic changes, integer and "
            "overflow differences, input/output changes, pointer/ownership mistakes, UB assumptions, "
            "ABI/layout changes, hardware/volatile behavior, and unnecessary complexity. Approve only "
            "ABI/layout changes, hardware/volatile behavior, and unnecessary complexity. "
            "For pointer-based programs, explicitly trace every pointer and alias through "
            "the complete execution sequence. For each `T **`, verify pointer depth, "
            "pointer-variable identity, pointee identity, pointer reassignment, and "
            "subsequent dereferences. Check whether each Rust reference or raw pointer "
            "preserves the same target after every function call. Detect borrow conflicts "
            "that are likely to prevent Rust compilation, but do not claim compilation "
            "was tested. Check final variable values and observable output against the "
            "original C source. Approve only "
            "if no material issue is apparent; list uncertainties explicitly. Suggest concrete tests.\n\n"
            f"{context}"
        )
        return self.client.generate_structured(
            prompt=prompt,
            response_schema=GeminiCodeReview,
            system_instruction="You are an independent senior Rust migration reviewer. Be skeptical and precise.",
        )

    def run(self, source_path: Path) -> GeminiOnlyResult:
        started = time.perf_counter()
        source_path = source_path.resolve()
        self.settings.ensure_directories()
        out_dir = self.settings.output_dir / "gemini_only"
        report_dir = self.settings.reports_dir / "gemini_only"
        out_dir.mkdir(parents=True, exist_ok=True)
        report_dir.mkdir(parents=True, exist_ok=True)
        rust_path: Optional[Path] = None
        analysis = None
        plan = None
        generated = None
        review = None
        error = None
        try:
            self._emit(1, "Analysing C source with Gemini only...")
            analysis = self._analyze(source_path)
            self._emit(2, "Preparing Gemini migration plan...")
            plan = self.planner.plan(source_path, analysis)
            self._emit(3, "Generating Rust directly with Gemini...")
            generated, rust_path = self.migrator.migrate(
                c_file_path=source_path, analysis=analysis, plan=plan,
                output_dir=out_dir, format_with_rustfmt=False,
            )
            self._emit(4, "Running Gemini self-review (no compiler/tests)...")
            review = self._review(source_path, analysis, plan, generated)
            has_review_findings = any((
                review.suggested_fixes, review.correctness_risks, review.missing_behaviors,
                review.memory_safety_concerns, review.compatibility_concerns,
            ))
            if not review.approved and has_review_findings:
                repair_context = ModelContextBuilder.compose(
                    "gemini_only_repair",
                    ModelContextBuilder.code_section(
                        "Original C Source",
                        source_path.read_text(encoding="utf-8", errors="replace"),
                        "c",
                    ),
                    ModelContextBuilder.json_section("Migration Plan", plan),
                    ModelContextBuilder.json_section("Review Findings", review),
                    ModelContextBuilder.code_section("Current Rust", generated.rust_code, "rust"),
                )
                repair_prompt = (
                    "Revise this Rust migration using the review findings. Preserve the original C's "
                    "defined observable behavior, obey the migration plan, and avoid inventing behavior "
                    "for C undefined behavior. Make the smallest justified repair. "
                    "Make the smallest justified repair. Preserve pointer depth, alias "
                    "relationships, pointer redirection, and all subsequent dereference behavior. "
                    "Resolve potential Rust borrow and lifetime conflicts without changing the "
                    "original C program's defined behavior. Do not merely suppress review findings. "
                    "Return the complete corrected GeneratedRustCode.\n\n"
                    f"{repair_context}"
                )
                generated = self.client.generate_structured(
                    prompt=repair_prompt, response_schema=GeneratedRustCode,
                    system_instruction="You are a Rust migration repair agent. Return the complete corrected source.",
                )
                rust_path.write_text(generated.rust_code.strip() + "\n", encoding="utf-8")
                review = self._review(source_path, analysis, plan, generated)
            self._emit(5, "Writing Gemini-only report...")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Gemini-only migration failed")
            error = str(exc)

        elapsed = time.perf_counter() - started
        c_lines = len(source_path.read_text(encoding="utf-8", errors="replace").splitlines())
        rust_lines = (len(rust_path.read_text(encoding="utf-8", errors="replace").splitlines())
                      if rust_path and rust_path.exists() else 0)
        usage = vars(self.client.total_usage).copy()
        success = rust_path is not None and rust_path.exists() and review is not None
        payload = {
            "mode": "pure_gemini_only_experiment",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_file": str(source_path), "rust_file": str(rust_path) if rust_path else None,
            "success": success, "elapsed_seconds": round(elapsed, 4),
            "source_lines": c_lines, "rust_lines": rust_lines,
            "analysis": analysis.model_dump() if analysis else None,
            "migration_plan": plan.model_dump() if plan else None,
            "generation": generated.model_dump() if generated else None,
            "gemini_review": review.model_dump() if review else None,
            "token_usage": usage,
            "verification_boundary": {
                "compiler_executed": False, "runtime_tests_executed": False,
                "clang_executed": False, "transpiler_executed": False,
                "claim": "AI-reviewed only; compilation, behavioral equivalence and memory safety are NOT independently verified."
            },
            "error": error,
        }
        stem = source_path.stem
        json_path = report_dir / f"{stem}_gemini_only_report.json"
        md_path = report_dir / f"{stem}_gemini_only_report.md"
        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        md = [
            f"# Gemini-only migration report: {source_path.name}", "",
            "> AI-reviewed only. No Clang, GCC, rustc, Cargo, rustfmt, or runtime tests were run.", "",
            f"- **Result:** {'GENERATED + REVIEWED' if success else 'FAILED'}",
            f"- **Elapsed:** {elapsed:.3f}s", f"- **C LOC:** {c_lines}", f"- **Rust LOC:** {rust_lines}",
            f"- **Gemini confidence:** {review.confidence if review else 'N/A'}/100",
            f"- **Gemini approval:** {review.approved if review else 'N/A'}",
            f"- **Tokens:** {usage.get('total_tokens', 0)}", "",
            "## Analysis", analysis.program_summary if analysis else (error or "Unavailable"), "",
            "## Review summary", review.summary if review else "Review unavailable.", "",
            "## Correctness risks", *([f"- {x}" for x in review.correctness_risks] if review else ["- Review unavailable"]), "",
            "## Missing or changed behavior", *([f"- {x}" for x in review.missing_behaviors] if review and review.missing_behaviors else ["- None reported by Gemini; this is not proof of equivalence."]), "",
            "## Memory-safety concerns", *([f"- {x}" for x in review.memory_safety_concerns] if review and review.memory_safety_concerns else ["- None reported by Gemini; this is not a safety proof."]), "",
            "## Compatibility concerns", *([f"- {x}" for x in review.compatibility_concerns] if review and review.compatibility_concerns else ["- None reported by Gemini; ABI compatibility is not verified."]), "",
            "## Suggested tests", *([f"- {x}" for x in review.suggested_test_cases] if review else ["- Not available"]), "",
            "## Verification boundary", "Compilation: NOT RUN", "Differential tests: NOT RUN",
            "Memory safety proof: NOT RUN", "Independent verification: NOT CLAIMED", "",
        ]
        md_path.write_text("\n".join(md), encoding="utf-8")
        return GeminiOnlyResult(source_path, rust_path, json_path, md_path, elapsed,
                                c_lines, rust_lines, analysis, plan, generated, review,
                                usage, success, error)
