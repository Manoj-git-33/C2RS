"""CLI entry point for the Autonomous C-to-Rust Migration Agent."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agents.orchestrator import MigrationSummary, OrchestratorAgent
from config.settings import Settings, configure_logging
from core.file_manager import FileManager
from core.interactive_c_corrector import InteractiveCCorrector
from core.project_migrator import ProjectMigrationSummary, ProjectMigrator
from core.providers.base_provider import LLMProviderError
from core.regression_runner import RegressionRunner

from core.environment_check import run_environment_check

def print_banner() -> None:
    print("========================================")
    print("     C TO RUST MIGRATION AGENT")
    print("========================================")
    print()


def print_progress(step: int, total: int, message: str) -> None:
    print(f"[{step}/{total}] {message}")


def _print_io_block(label: str, text: str) -> None:
    print(f"  {label}:")
    if not text:
        print("    (empty)")
        return
    for line in text.rstrip("\n").splitlines():
        print(f"    {line}")


def _print_verification_report(verification: object) -> None:
    if verification is None or getattr(verification, "verification_level", None) is None:
        return
    chk = verification.checklist  # type: ignore[attr-defined]
    lvl = verification.verification_level.value  # type: ignore[attr-defined]
    print()
    print("C2RS VERIFICATION REPORT")
    print(f"  Compilation             : {chk.compilation}")
    print(f"  Differential Testing    : {chk.differential_testing}")
    print(f"  Memory Safety Analysis  : {chk.memory_safety_analysis}")
    print(f"  Unsafe Code Review      : {chk.unsafe_code_review}")
    print(f"  Edge Case Testing       : {chk.edge_case_testing}")
    print(f"  Overall Level           : {lvl}")


def _print_branch_coverage(test_suite: object) -> None:
    bc = getattr(test_suite, "branch_coverage", None)
    if bc is None or bc.total_branches == 0:
        return
    print()
    print("C2RS BRANCH COVERAGE REPORT")
    print(f"  Total Branches Identified : {bc.total_branches}")
    print(f"  Branches Executed         : {bc.executed_branches}")
    print(f"  Uncovered Branches        : {bc.uncovered_branches}")
    print(f"  Branch Coverage           : {bc.coverage_percent}%")
    if bc.uncovered_details:
        print("  Uncovered Branches:")
        for item in bc.uncovered_details:
            print(f"    - {item}")


def _format_compile_time(compiled: bool, seconds: float | None, tool: str) -> str:
    if compiled and seconds is not None:
        return f"{seconds:.4f}s"
    if seconds is not None:
        return f"FAILED ({seconds:.4f}s)"
    return f"FAILED ({tool} not found / not run)"


def print_summary(summary: MigrationSummary) -> None:
    rec = summary.record
    comp_status = "SUCCESS" if summary.compilation and summary.compilation.compiled else "FAILED"

    if summary.test_suite and summary.test_suite.c_compiled and summary.test_suite.total_tests > 0:
        tests_str = f"{summary.test_suite.passed_tests}/{summary.test_suite.total_tests} PASSED"
    else:
        tests_str = "NOT RUN"

    ver_str = (
        summary.verification.status.value
        if summary.verification
        else rec.state.value
    )

    c_time = _format_compile_time(
        bool(summary.test_suite and summary.test_suite.c_compiled),
        summary.test_suite.c_compile_time_seconds if summary.test_suite else None,
        "gcc",
    )
    rust_time = _format_compile_time(
        bool(summary.compilation and summary.compilation.compiled),
        summary.compilation.compile_time_seconds if summary.compilation else None,
        "rustc",
    )

    print()
    print("========================================")
    print(f"MIGRATION {rec.state.value}")
    print("========================================")
    print()
    print(f"Input: {rec.source_file} ({summary.c_line_count} lines)")
    print(f"Output: {rec.rust_file or 'N/A'} ({summary.rust_line_count} lines)")
    print()
    print(f"Compilation: {comp_status}")
    print(f"C Compile Time (gcc): {c_time}")
    print(f"Rust Compile Time (rustc): {rust_time}")
    if summary.c2rust_result is not None:
        engine_label = summary.baseline_engine_used or "baseline"
        if summary.c2rust_result.success:
            final_unsafe = (
                summary.verification.unsafe_rust_used if summary.verification else False
            )
            print(
                f"Baseline Transpiler ({engine_label}): USED ({summary.c2rust_result.elapsed_seconds:.4f}s, "
                f"{summary.c2rust_result.unsafe_count} unsafe -> "
                f"{'unsafe remains' if final_unsafe else '0 unsafe (lifted to safe Rust)'})"
            )
        else:
            print(f"Baseline Transpiler ({engine_label}): SKIPPED ({summary.c2rust_result.error_message})")
    print(f"Tests: {tests_str}")
    if summary.test_suite and summary.test_suite.categories_covered:
        print(f"Test Categories: {', '.join(summary.test_suite.categories_covered)}")
    print(f"Verification: {ver_str}")
    _print_verification_report(summary.verification)
    _print_branch_coverage(summary.test_suite)
    if summary.analysis and summary.analysis.ub_report.findings:
        ub = summary.analysis.ub_report
        print()
        print("C2RS UB & OVERFLOW ANALYSIS")
        print(f"  Categories Flagged : {', '.join(ub.categories_flagged)}")
        print(f"  Critical UB        : {ub.has_critical_ub}")
        for f in ub.findings[:5]:
            loc = f"line {f.line}" if f.line else "file"
            print(f"    - [{f.severity.upper()}] {f.category} ({loc}): {f.message}")
    if rec.repair_history:
        history_str = " -> ".join(
            f"{e.stage}#{e.attempt}:{e.outcome}" for e in rec.repair_history
        )
        print(f"Repair History: {history_str}")
    if rec.llm_models_used:
        print(f"LLM Models Used: {', '.join(rec.llm_models_used)}")
    if summary.verification and getattr(summary.verification, "behaviour_classification", None):
        print(f"Migration Classification: {summary.verification.behaviour_classification}")
    if summary.verification and getattr(summary.verification, "unverified_notes", None):
        print("Verification Notes:")
        for note in summary.verification.unverified_notes:
            print(f"  - {note}")
    print()
    if summary.md_report_path:
        print(f"Report: {summary.md_report_path}")
    if rec.error_message:
        print(f"Error: {rec.error_message}")
    print("========================================")

    if rec.rust_path and Path(rec.rust_path).exists():
        print()
        print(f"--- GENERATED RUST CODE ({rec.rust_file}) ---")
        rust_code = Path(rec.rust_path).read_text(encoding="utf-8", errors="replace")
        for idx, line in enumerate(rust_code.splitlines(), start=1):
            print(f"{idx:4d} | {line}")
        print("--- END OF RUST CODE ---")

    if summary.test_suite and summary.test_suite.results:
        print()
        print("========================================")
        print("C vs RUST I/O COMPARISON")
        print("========================================")
        for i, res in enumerate(summary.test_suite.results, start=1):
            eq_cls = getattr(res, "equivalence_classification", None)
            ub_rsn = getattr(res, "ub_reason", None)
            rsn_suffix = f" [{ub_rsn}]" if ub_rsn else ""
            if eq_cls == "SAFER_BEHAVIOUR":
                status = f"SAFER_BEHAVIOUR{rsn_suffix} (C UB; Rust handled safely)"
            elif eq_cls == "UNVERIFIABLE":
                status = f"UNVERIFIABLE{rsn_suffix} (C UB; not an equivalence oracle)"
            elif eq_cls == "MISMATCH":
                status = f"MISMATCH{rsn_suffix}"
            else:
                status = "PASS (BEHAVIOUR_PRESERVED)" if res.behaviourally_equivalent else "FAIL"
            print()
            print(f"[Test {i}/{len(summary.test_suite.results)}] {res.test_case.name} ({res.test_case.category}) -> {status}")
            print("----------------------------------------")
            _print_io_block("Input", res.test_case.stdin_data)
            print()
            _print_io_block(f"C output (exit={res.c_outcome.exit_code})", res.c_outcome.stdout)
            if res.c_outcome.stderr:
                _print_io_block("C stderr", res.c_outcome.stderr)
            print()
            _print_io_block(f"Rust output (exit={res.rust_outcome.exit_code})", res.rust_outcome.stdout)
            if res.rust_outcome.stderr:
                _print_io_block("Rust stderr", res.rust_outcome.stderr)
            print("----------------------------------------")
        print("========================================")
    print()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Autonomous AI-Powered C-to-Rust Code Migration Agent"
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Monitor the input folder continuously for new .c files (Mode B).",
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Migrate a specific .c file directly.",
    )
    parser.add_argument(
        "--correct",
        type=Path,
        default=None,
        help="Run interactive C error detection and user-guided correction before migration.",
    )
    parser.add_argument(
        "--project",
        type=Path,
        default=None,
        help="Migrate an entire multi-file C project folder (.c + .h) into a Cargo crate.",
    )
    parser.add_argument(
        "--regression",
        action="store_true",
        help="Run the full 9-category end-to-end C2RS regression benchmark suite.",
    )
    parser.add_argument(
        "--mode",
        choices=["verified", "gemini-only"],
        default="verified",
        help="Migration mode: 'verified' (default, full C2RS pipeline) or 'gemini-only' (experimental, AI-reviewed only).",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Run both Gemini-only and independently verified C2RS on --file and generate a comparison benchmark.",
    )
    return parser


def print_project_summary(summary: ProjectMigrationSummary) -> None:
    comp_ok = bool(summary.compilation and summary.compilation.compiled)
    ver_str = summary.verification.status.value if summary.verification else "FAILED"
    c_time = _format_compile_time(
        bool(summary.test_suite and summary.test_suite.c_compiled),
        summary.test_suite.c_compile_time_seconds if summary.test_suite else None,
        "gcc",
    )
    rust_time = _format_compile_time(
        comp_ok,
        summary.compilation.compile_time_seconds if summary.compilation else None,
        "cargo",
    )
    tests_str = (
        f"{summary.test_suite.passed_tests}/{summary.test_suite.total_tests} PASSED"
        if summary.test_suite and summary.test_suite.c_compiled and summary.test_suite.total_tests > 0
        else "NOT RUN"
    )

    print()
    print("========================================")
    print(f"PROJECT MIGRATION {ver_str}")
    print("========================================")
    print(f"C Project: {summary.project_dir} ({len(summary.c_files)} .c, {len(summary.h_files)} .h, {summary.c_line_count} lines)")
    print(f"Cargo Crate: {summary.cargo_dir} ({len(summary.rust_files)} .rs files, {summary.rust_line_count} lines)")
    print(f"Cargo Build: {'SUCCESS' if comp_ok else 'FAILED'} ({rust_time})")
    print(f"GCC Build Time: {c_time}")
    print(f"Tests: {tests_str}")
    if summary.test_suite and summary.test_suite.categories_covered:
        print(f"Test Categories: {', '.join(summary.test_suite.categories_covered)}")
    print(f"Verification: {ver_str}")
    _print_verification_report(summary.verification)
    _print_branch_coverage(summary.test_suite)
    if summary.report_md_path:
        print(f"Report: {summary.report_md_path}")
    if summary.error_message:
        print(f"Error: {summary.error_message}")
    print("========================================")

    for rf in summary.rust_files:
        if rf.exists():
            print()
            print(f"--- GENERATED FILE ({rf.relative_to(summary.cargo_dir)}) ---")
            for idx, line in enumerate(rf.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
                print(f"{idx:4d} | {line}")
            print("--- END OF FILE ---")

    if summary.test_suite and summary.test_suite.results:
        print()
        print("========================================")
        print("C vs RUST I/O COMPARISON")
        print("========================================")
        for i, res in enumerate(summary.test_suite.results, start=1):
            eq_cls = getattr(res, "equivalence_classification", None)
            ub_rsn = getattr(res, "ub_reason", None)
            rsn_suffix = f" [{ub_rsn}]" if ub_rsn else ""
            if eq_cls == "SAFER_BEHAVIOUR":
                status = f"SAFER_BEHAVIOUR{rsn_suffix} (C UB; Rust handled safely)"
            elif eq_cls == "UNVERIFIABLE":
                status = f"UNVERIFIABLE{rsn_suffix} (C UB; not an equivalence oracle)"
            elif eq_cls == "MISMATCH":
                status = f"MISMATCH{rsn_suffix}"
            else:
                status = "PASS (BEHAVIOUR_PRESERVED)" if res.behaviourally_equivalent else "FAIL"
            print()
            print(f"[Test {i}/{len(summary.test_suite.results)}] {res.test_case.name} ({res.test_case.category}) -> {status}")
            print("----------------------------------------")
            _print_io_block("Input", res.test_case.stdin_data)
            print()
            _print_io_block(f"C output (exit={res.c_outcome.exit_code})", res.c_outcome.stdout)
            print()
            _print_io_block(f"Rust output (exit={res.rust_outcome.exit_code})", res.rust_outcome.stdout)
            print("----------------------------------------")
        print("========================================")
    print()



def main() -> int:
    args = build_parser().parse_args()
    settings = Settings()
    configure_logging(settings.log_level)
    settings.ensure_directories()

    print_banner()

    if args.file is not None and (args.compare or args.mode == "gemini-only"):
        target = args.file.resolve()
        if not target.exists() or target.suffix.lower() != ".c":
            print(f"Invalid C source file: {target}", file=sys.stderr)
            return 1
        print(f"Detected: {target.name}\n")
        try:
            if args.compare:
                from core.comparison_benchmark import ComparisonBenchmark

                benchmark, json_path, md_path = ComparisonBenchmark(
                    settings, progress_callback=print_progress
                ).run(target)
                print("\nC2RS DUAL-MODE COMPARISON")
                print(f"Gemini-only generated: {benchmark['gemini_only']['success']}")
                print(f"Verified pipeline completed: {benchmark['verified_c2rs']['success']}")
                print(f"Differential tests: {benchmark['verified_c2rs']['tests_passed']}/{benchmark['verified_c2rs']['tests_total']}")
                print(f"JSON benchmark: {json_path}")
                print(f"Markdown benchmark: {md_path}")
                return 0 if benchmark["verified_c2rs"]["success"] else 1

            from agents.gemini_only import GeminiOnlyRunner

            result = GeminiOnlyRunner(settings, progress_callback=print_progress).run(target)
            print(f"\nGemini-only result: {'GENERATED + AI-REVIEWED (EXPERIMENTAL)' if result.success else 'FAILED'}")
            print(f"Rust output: {result.rust_path or 'N/A'}")
            print(f"AI report: {result.report_md}")
            if result.error:
                print(f"Error: {result.error}")
            return 0 if result.success else 1
        except LLMProviderError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            return 1

    # Stage 0: Environment Preflight Check
    print("[0/7] Checking C2RS environment...")

    environment_ready = run_environment_check(
        settings=settings,
        require_cargo=args.project is not None,
    )

    if not environment_ready:
        print("C2RS startup aborted. Install or configure the missing tools.")
        return 2

    print("[0/7] Environment check passed. Starting migration...\n")

    try:
        orchestrator = OrchestratorAgent(
            settings=settings,
            progress_callback=print_progress,
        )
    except LLMProviderError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    file_manager = FileManager(settings.input_dir)

    if args.regression:
        print("Running C2RS End-to-End Regression Suite (9 categories)...\n")
        runner = RegressionRunner(settings=settings)
        report, _, md_path = runner.run()
        print(f"Regression Passed: {report.passed_benchmarks}/{report.total_benchmarks}")
        for m in report.results:
            print(
                f"  - {m.name:20s} [{m.category:17s}] | "
                f"C={'OK' if m.c_compiled else 'FAIL'} Rust={'OK' if m.rust_compiled else 'FAIL'} "
                f"Tests={m.tests_passed}/{m.tests_total} Cov={m.branch_coverage_percent}% "
                f"Level={m.verification_level}"
            )
        print(f"\nReport: {md_path}")
        return 0 if report.passed_benchmarks == report.total_benchmarks else 1

    if args.project is not None:
        proj_dir = args.project.resolve()
        if not proj_dir.is_dir():
            print(f"Invalid C project folder: {proj_dir}", file=sys.stderr)
            return 1
        print(f"Detected project folder: {proj_dir.name}\n")
        migrator = ProjectMigrator(settings=settings, progress_callback=print_progress)
        proj_summary = migrator.migrate_project(proj_dir)
        print_project_summary(proj_summary)
        ok = (
            proj_summary.verification is not None
            and proj_summary.verification.status.value == "VERIFIED"
        )
        return 0 if ok else 1

    if args.correct is not None:
        target = args.correct.resolve()
        if not target.exists() or target.suffix.lower() != ".c":
            print(f"Invalid C source file: {target}", file=sys.stderr)
            return 1
        print(f"Interactive C Error Detection & Correction: {target.name}\n")
        corrector = InteractiveCCorrector(
            execution_manager=orchestrator.execution_manager,
            llm_client=orchestrator.llm_client,
            gcc_path=settings.gcc_path,
        )
        corr_report = corrector.run_session(target)
        print("\n========================================")
        print(f"C CORRECTION STATUS: {corr_report.final_status}")
        print(f"Issues Detected: {corr_report.total_issues_detected} | Corrected: {corr_report.issues_corrected} | Remaining: {corr_report.issues_remaining} | Skipped: {corr_report.issues_skipped}")
        print(f"Working Copy: {corr_report.working_copy_path}")
        print(f"Reason: {corr_report.final_reason}")
        print("========================================")
        if corr_report.final_status in ("READY_FOR_MIGRATION", "READY_WITH_ACKNOWLEDGED_WARNINGS"):
            proceed = input("\nProceed to migrate the corrected C file to Rust? (y/n): ").strip().lower()
            if proceed in ("y", "yes"):
                summary = orchestrator.migrate_file(Path(corr_report.working_copy_path))
                print_summary(summary)
                return 0 if summary.record.state.value == "COMPLETED" else 1
            return 0
        return 1

    if args.file is not None:
        target = args.file.resolve()
        if not target.exists() or target.suffix.lower() != ".c":
            print(f"Invalid C source file: {target}", file=sys.stderr)
            return 1
        print(f"Detected: {target.name}\n")
        summary = orchestrator.migrate_file(target)
        print_summary(summary)
        return 0 if summary.record.state.value == "COMPLETED" else 1

    if args.watch:
        print(f"Monitoring input folder: {settings.input_dir} ...\n")

        def handle_new_file(path: Path) -> None:
            print(f"Detected: {path.name}\n")
            summary = orchestrator.migrate_file(path)
            print_summary(summary)

        file_manager.watch(handle_new_file)
        return 0

    c_files = file_manager.discover_c_files()
    if not c_files:
        print(f"No .c files found in {settings.input_dir}")
        print("Place a .c file in input/ and run `python main.py` or use `--watch`.")
        return 0

    exit_code = 0
    for c_file in c_files:
        print(f"Detected: {c_file.name}\n")
        summary = orchestrator.migrate_file(c_file)
        print_summary(summary)
        if summary.record.state.value != "COMPLETED":
            exit_code = 1

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
