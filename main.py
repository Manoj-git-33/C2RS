"""CLI entry point for the Autonomous C-to-Rust Migration Agent."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from agents.orchestrator import MigrationSummary, OrchestratorAgent
from config.settings import Settings, configure_logging
from core.file_manager import FileManager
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
    if summary.c2rust_result is not None:
        if summary.c2rust_result.success:
            final_unsafe = (
                summary.verification.unsafe_rust_used if summary.verification else False
            )
            print(
                f"C2Rust Baseline: USED ({summary.c2rust_result.elapsed_seconds:.4f}s, "
                f"{summary.c2rust_result.unsafe_count} unsafe -> "
                f"{'unsafe remains' if final_unsafe else '0 unsafe (lifted to safe Rust)'})"
            )
        else:
            print(f"C2Rust Baseline: SKIPPED ({summary.c2rust_result.error_message})")
    print(f"Tests: {tests_str}")
    print(f"Verification: {ver_str}")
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
    return parser


def main() -> int:
    args = build_parser().parse_args()
    settings = Settings()
    configure_logging(settings.log_level)
    settings.ensure_directories()

    print_banner()

    try:
        orchestrator = OrchestratorAgent(
            settings=settings,
            progress_callback=print_progress,
        )
    except LLMProviderError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    file_manager = FileManager(settings.input_dir)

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
