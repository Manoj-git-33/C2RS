"""Runs the pure Gemini experiment and verified C2RS pipeline on the same C file."""
from __future__ import annotations

import json
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from agents.gemini_only import GeminiOnlyRunner
from config.settings import Settings


class ComparisonBenchmark:
    def __init__(self, settings: Settings,
                 progress_callback: Optional[Callable[[int, int, str], None]] = None) -> None:
        self.settings = settings
        self.progress_callback = progress_callback

    def _emit(self, step: int, message: str) -> None:
        if self.progress_callback:
            self.progress_callback(step, 2, message)

    def run(self, source_path: Path) -> tuple[dict, Path, Path]:
        source_path = source_path.resolve()
        root = self.settings.reports_dir / "comparison"
        root.mkdir(parents=True, exist_ok=True)

        self._emit(1, "Running pure Gemini-only experiment...")
        # GeminiOnlyRunner creates its own gemini_only subdirectories.
        gemini_settings = self.settings
        gemini = GeminiOnlyRunner(gemini_settings).run(source_path)

        self._emit(2, "Running independently verified C2RS pipeline...")
        verified_settings = self.settings.model_copy(update={
            "output_dir": self.settings.output_dir / "verified",
            "reports_dir": self.settings.reports_dir / "verified",
        })
        verified_settings.ensure_directories()
        verified_started = time.perf_counter()
        # Import only when the independently verified mode is requested; the pure
        # Gemini-only execution path must not load the Clang-dependent orchestrator.
        from agents.orchestrator import OrchestratorAgent
        verified = OrchestratorAgent(verified_settings).migrate_file(source_path)
        verified_elapsed = time.perf_counter() - verified_started

        test = verified.test_suite
        coverage = test.branch_coverage if test else None
        payload = {
            "benchmark_type": "same_source_dual_mode_comparison",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_file": str(source_path),
            "gemini_only": {
                "success": gemini.success,
                "elapsed_seconds": round(gemini.elapsed_seconds, 4),
                "rust_file": str(gemini.rust_path) if gemini.rust_path else None,
                "source_lines": gemini.c_lines,
                "rust_lines": gemini.rust_lines,
                "review_approved": gemini.review.approved if gemini.review else None,
                "review_confidence": gemini.review.confidence if gemini.review else None,
                "token_usage": gemini.token_usage,
                "compiler_run": False,
                "runtime_tests_run": False,
                "report_json": str(gemini.report_json),
                "report_markdown": str(gemini.report_md),
            },
            "verified_c2rs": {
                "success": verified.record.state.value == "COMPLETED",
                "state": verified.record.state.value,
                "elapsed_seconds": round(verified_elapsed, 4),
                "rust_file": verified.record.rust_path,
                "source_lines": verified.c_line_count,
                "rust_lines": verified.rust_line_count,
                "compiled": bool(verified.compilation and verified.compilation.compiled),
                "tests_total": test.total_tests if test else 0,
                "tests_passed": test.passed_tests if test else 0,
                "tests_failed": test.failed_tests if test else 0,
                "branch_coverage_percent": coverage.coverage_percent if coverage else None,
                "verification_status": verified.verification.status.value if verified.verification else None,
                "report_json": str(verified.json_report_path) if verified.json_report_path else None,
                "report_markdown": str(verified.md_report_path) if verified.md_report_path else None,
            },
            "interpretation": [
                "Gemini-only results are AI-reviewed and are not compiler/runtime verified.",
                "Verified C2RS results use independent compilation and differential testing.",
                "Elapsed times are end-to-end and may vary with model/API latency and retries.",
                "Do not compare review confidence with test pass rate as if they were the same metric.",
            ],
        }
        stem = source_path.stem
        json_path = root / f"{stem}_comparison_benchmark.json"
        md_path = root / f"{stem}_comparison_benchmark.md"
        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        g = payload["gemini_only"]
        v = payload["verified_c2rs"]
        lines = [
            f"# C2RS dual-mode comparison: {source_path.name}", "",
            "Both modes were run against the same original C source.", "",
            "## Pure Gemini-only experiment", f"- Generated: {g['success']}",
            f"- Time: {g['elapsed_seconds']}s", f"- Rust LOC: {g['rust_lines']}",
            f"- Gemini review approved: {g['review_approved']}",
            f"- Gemini review confidence: {g['review_confidence']}/100", "",
            "> No compiler, Clang, rustfmt or runtime tests were executed in this mode.", "",
            "## Independently verified C2RS", f"- Pipeline completed: {v['success']}",
            f"- Time: {v['elapsed_seconds']}s", f"- Rust LOC: {v['rust_lines']}",
            f"- Compilation: {v['compiled']}", f"- Differential tests: {v['tests_passed']}/{v['tests_total']}",
            f"- Branch coverage: {v['branch_coverage_percent']}%",
            f"- Verification status: {v['verification_status']}", "",
            "## How to interpret", *[f"- {x}" for x in payload["interpretation"]], "",
            "## Detailed reports", f"- Gemini-only JSON: `{g['report_json']}`",
            f"- Gemini-only Markdown: `{g['report_markdown']}`",
            f"- Verified JSON: `{v['report_json']}`", f"- Verified Markdown: `{v['report_markdown']}`", "",
        ]
        md_path.write_text("\n".join(lines), encoding="utf-8")
        return payload, json_path, md_path
