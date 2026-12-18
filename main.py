"""CLI entry point for the Autonomous C-to-Rust Migration Agent."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agents.gemini_only import GeminiOnlyRunner
from core.comparison_benchmark import ComparisonBenchmark
from config.settings import Settings, configure_logging
from core.providers.base_provider import LLMProviderError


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

    c_time = (
        f"{summary.test_suite.c_compile_time_seconds:.4f}s"
        if summary.test_suite and summary.test_suite.c_compile_time_seconds is not None
        else "N/A"
    )
    rust_time = (
        f"{summary.compilation.compile_time_seconds:.4f}s"
        if summary.compilation and summary.compilation.compile_time_seconds is not None
        else "N/A"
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
            status = "PASS" if res.behaviourally_equivalent else "FAIL"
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
        "--project",
        type=Path,
        default=None,
        help="Migrate an entire multi-file C project folder (.c + .h) into a Cargo crate.",
    )
    parser.add_argument(
        "--mode", choices=("verified", "gemini-only"), default="verified",
        help="Execution mode: verified (default) or pure Gemini-only experiment.",
    )
    parser.add_argument(
        "--compare", action="store_true",
        help="Run Gemini-only and independently verified modes on the same --file and write a comparison benchmark.",
    )
    parser.add_argument(
        "--regression",
        action="store_true",
        help="Run the full 9-category end-to-end C2RS regression benchmark suite.",
    )
    return parser


def print_project_summary(summary: ProjectMigrationSummary) -> None:
    comp_ok = bool(summary.compilation and summary.compilation.compiled)
    ver_str = summary.verification.status.value if summary.verification else "FAILED"
    c_time = (
        f"{summary.test_suite.c_compile_time_seconds:.4f}s"
        if summary.test_suite and summary.test_suite.c_compile_time_seconds is not None
        else "N/A"
    )
    rust_time = (
        f"{summary.compilation.compile_time_seconds:.4f}s"
        if summary.compilation and summary.compilation.compile_time_seconds is not None
        else "N/A"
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
            status = "PASS" if res.behaviourally_equivalent else "FAIL"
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

    if args.compare and args.file is None:
        print("--compare requires --file PATH.", file=sys.stderr)
        return 2
    if args.mode == "gemini-only" and args.file is None:
        print("--mode gemini-only currently requires --file PATH. Multi-file project mode remains verified-only.", file=sys.stderr)
        return 2

    if args.regression:
        from core.regression_runner import RegressionRunner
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
        if args.mode == "gemini-only" or args.compare:
            print("Pure Gemini-only multi-file project mode is not implemented yet. Use --file for the experiment; --project currently uses verified C2RS.", file=sys.stderr)
            return 2
        from core.project_migrator import ProjectMigrator
        proj_dir = args.project.resolve()
        if not proj_dir.is_dir():
            print(f"Invalid C project folder: {proj_dir}", file=sys.stderr)
            return 1
        print(f"Detected project folder: {proj_dir.name}\n")
        verified_settings = settings.model_copy(update={
            "output_dir": settings.output_dir / "verified",
            "reports_dir": settings.reports_dir / "verified",
        })
        migrator = ProjectMigrator(settings=verified_settings, progress_callback=print_progress)
        proj_summary = migrator.migrate_project(proj_dir)
        print_project_summary(proj_summary)
        ok = (
            proj_summary.verification is not None
            and proj_summary.verification.status.value == "VERIFIED"
        )
        return 0 if ok else 1

    if args.file is not None:
        target = args.file.resolve()
        if not target.exists() or target.suffix.lower() != ".c":
            print(f"Invalid C source file: {target}", file=sys.stderr)
            return 1
        print(f"Detected: {target.name}\n")
        try:
            if args.compare:
                benchmark, json_path, md_path = ComparisonBenchmark(
                    settings, progress_callback=print_progress
                ).run(target)
                print("\nC2RS DUAL-MODE COMPARISON")
                print(f"Gemini-only generated: {benchmark['gemini_only']['success']}")
                print(f"Verified pipeline completed: {benchmark['verified_c2rs']['success']}")
                print(f"Differential tests: {benchmark['verified_c2rs']['tests_passed']}/{benchmark['verified_c2rs']['tests_total']}")
                print(f"JSON benchmark: {json_path}")
                print(f"Markdown benchmark: {md_path}")
                return 0 if benchmark['verified_c2rs']['success'] else 1
            if args.mode == "gemini-only":
                result = GeminiOnlyRunner(settings, progress_callback=print_progress).run(target)
                print(f"\nGemini-only result: {'GENERATED + AI-REVIEWED' if result.success else 'FAILED'}")
                print(f"Rust output: {result.rust_path or 'N/A'}")
                print(f"AI report: {result.report_md}")
                if result.error:
                    print(f"Error: {result.error}")
                return 0 if result.success else 1
            from agents.orchestrator import OrchestratorAgent
            verified_settings = settings.model_copy(update={
                "output_dir": settings.output_dir / "verified",
                "reports_dir": settings.reports_dir / "verified",
            })
            orchestrator = OrchestratorAgent(verified_settings, progress_callback=print_progress)
            summary = orchestrator.migrate_file(target)
            print_summary(summary)
            return 0 if summary.record.state.value == "COMPLETED" else 1
        except LLMProviderError as exc:
            print(f"Configuration error: {exc}", file=sys.stderr)
            return 1

    try:
        from agents.orchestrator import OrchestratorAgent
        orchestrator = OrchestratorAgent(settings, progress_callback=print_progress)
    except LLMProviderError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    from core.file_manager import FileManager
    file_manager = FileManager(settings.input_dir)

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
