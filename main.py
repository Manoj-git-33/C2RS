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

    print()
    print("========================================")
    print(f"MIGRATION {rec.state.value}")
    print("========================================")
    print()
    print(f"Input: {rec.source_file}")
    print(f"Output: {rec.rust_file or 'N/A'}")
    print()
    print(f"Compilation: {comp_status}")
    print(f"Tests: {tests_str}")
    print(f"Verification: {ver_str}")
    print()
    if summary.md_report_path:
        print(f"Report: {summary.md_report_path}")
    if rec.error_message:
        print(f"Error: {rec.error_message}")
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
