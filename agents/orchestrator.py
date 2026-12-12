"""Orchestrator Agent (Agent 1): Coordinates the end-to-end C-to-Rust migration lifecycle."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from agents.analyzer import AnalyzerAgent
from agents.compiler import CompilerAgent
from agents.migration import MigrationAgent
from agents.planner import PlannerAgent
from agents.tester import TesterAgent
from agents.verifier import VerifierAgent
from config.settings import Settings
from core.c2rust_transpiler import C2RustResult, C2RustTranspiler
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from core.state_manager import StateManager
from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    MigrationRecord,
    MigrationState,
    VerificationResult,
    VerificationStatus,
)
from models.test_models import TestSuiteResult

logger = logging.getLogger(__name__)


@dataclass
class MigrationSummary:
    """Final bundle returned after migrating a single C file."""

    record: MigrationRecord
    analysis: Optional[CAnalysisReport] = None
    plan: Optional[MigrationPlan] = None
    generated: Optional[GeneratedRustCode] = None
    compilation: Optional[CompilationResult] = None
    test_suite: Optional[TestSuiteResult] = None
    verification: Optional[VerificationResult] = None
    json_report_path: Optional[Path] = None
    md_report_path: Optional[Path] = None
    c_line_count: int = 0
    rust_line_count: int = 0
    c2rust_result: Optional[C2RustResult] = None


ProgressCallback = Callable[[int, int, str], None]


class OrchestratorAgent:
    """Central coordinator managing state transitions, retries, and agent execution."""

    def __init__(
        self,
        settings: Settings,
        llm_client: Optional[LLMClient] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> None:
        self.settings = settings
        self.settings.ensure_directories()
        self.llm_client = llm_client or LLMClient.from_settings(settings)
        self.progress_callback = progress_callback

        self.execution_manager = ExecutionManager(
            workspace_root=settings.workspace_dir,
            timeout_seconds=settings.execution_timeout_seconds,
            max_memory_mb=settings.max_memory_mb,
        )
        self.state_manager = StateManager(reports_dir=settings.reports_dir)

        self.analyzer = AnalyzerAgent(llm_client=self.llm_client)
        self.planner = PlannerAgent(llm_client=self.llm_client)
        self.migrator = MigrationAgent(llm_client=self.llm_client)
        self.compiler = CompilerAgent(
            execution_manager=self.execution_manager,
            rustc_path=settings.rustc_path,
        )
        self.tester = TesterAgent(
            execution_manager=self.execution_manager,
            llm_client=self.llm_client,
            gcc_path=settings.gcc_path,
        )
        self.verifier = VerifierAgent()
        self.c2rust = (
            C2RustTranspiler(
                c2rust_path=settings.c2rust_path,
                use_wsl=settings.use_wsl_for_c2rust,
            )
            if settings.enable_c2rust_baseline
            else None
        )

    def _emit(self, step: int, total: int, message: str) -> None:
        if self.progress_callback:
            self.progress_callback(step, total, message)

    def migrate_file(self, c_file_path: Path) -> MigrationSummary:
        """Execute the full 7-stage migration pipeline for a single C source file."""
        record = self.state_manager.create_record(c_file_path)
        workdir = self.execution_manager.create_isolated_workspace(prefix=c_file_path.stem)

        analysis: Optional[CAnalysisReport] = None
        plan: Optional[MigrationPlan] = None
        generated: Optional[GeneratedRustCode] = None
        compilation: Optional[CompilationResult] = None
        test_suite: Optional[TestSuiteResult] = None
        verification: Optional[VerificationResult] = None
        c2rust_result: Optional[C2RustResult] = None

        try:
            # Stage 0 (Optional Hybrid): Deterministic C2Rust baseline transpilation
            c2rust_baseline_code: Optional[str] = None
            if self.c2rust is not None:
                self._emit(0, 7, "Running C2Rust baseline transpiler...")
                c2rust_result = self.c2rust.transpile(c_file_path, workdir=workdir)
                if c2rust_result.success and c2rust_result.rust_code:
                    c2rust_baseline_code = c2rust_result.rust_code

            # Stage 1: Analyze C source
            self._emit(1, 7, "Analysing C source...")
            self.state_manager.transition(record, MigrationState.ANALYZING)
            analysis = self.analyzer.analyze(c_file_path)
            if not analysis.parse_success:
                raise RuntimeError("Clang encountered fatal parsing errors; see diagnostics.")
            self.state_manager.transition(record, MigrationState.ANALYSIS_COMPLETED)

            # Stage 2: Plan migration
            self._emit(2, 7, "Preparing migration plan...")
            self.state_manager.transition(record, MigrationState.PLANNING)
            plan = self.planner.plan(c_file_path, analysis, c2rust_baseline=c2rust_baseline_code)

            # Stage 3: Generate Rust code
            self._emit(3, 7, "Generating Rust code...")
            self.state_manager.transition(record, MigrationState.MIGRATING)
            generated, rust_path = self.migrator.migrate(
                c_file_path=c_file_path,
                analysis=analysis,
                plan=plan,
                output_dir=self.settings.output_dir,
                c2rust_baseline=c2rust_baseline_code,
            )
            record.rust_file = rust_path.name
            record.rust_path = str(rust_path.resolve())

            # Stage 4: Compile Rust with bounded correction retries
            self._emit(4, 7, "Compiling Rust...")
            self.state_manager.transition(record, MigrationState.COMPILING)
            max_attempts = 1 + self.settings.max_compile_retries
            for attempt in range(1, max_attempts + 1):
                record.compile_attempts = attempt
                compilation = self.compiler.compile(rust_path, workdir=workdir, attempt=attempt)
                if compilation.compiled:
                    break
                if all(e.type in ("toolchain_error", "io_error") for e in compilation.errors):
                    logger.warning("Toolchain/IO error detected; skipping LLM code repair.")
                    break
                if attempt < max_attempts:
                    generated = self.migrator.fix_compilation_errors(
                        c_file_path=c_file_path,
                        rust_path=rust_path,
                        compilation_result=compilation,
                        plan=plan,
                    )

            # Stage 5: Automated differential testing
            self._emit(5, 7, "Running automated tests...")
            self.state_manager.transition(record, MigrationState.TESTING)
            rust_bin = Path(compilation.binary_path) if compilation and compilation.binary_path else None
            cases = (
                self.tester.generate_test_cases(c_file_path, analysis)
                if compilation and compilation.compiled
                else None
            )
            test_suite = self.tester.run_differential_tests(
                c_source_path=c_file_path,
                rust_binary_path=rust_bin,
                workdir=workdir,
                analysis=analysis,
                test_cases=cases,
            )

            # Bounded self-correction for behavioural mismatches (1 repair attempt)
            if (
                compilation
                and compilation.compiled
                and test_suite.c_compiled
                and test_suite.failed_tests > 0
                and self.settings.max_compile_retries > 0
            ):
                diffs = [
                    f"[{r.test_case.name}] " + "; ".join(r.differences)
                    for r in test_suite.results
                    if not r.behaviourally_equivalent
                ]
                generated = self.migrator.fix_behavioural_mismatches(
                    c_file_path=c_file_path,
                    rust_path=rust_path,
                    unresolved_differences=diffs,
                    plan=plan,
                )
                re_comp = self.compiler.compile(
                    rust_path, workdir=workdir, attempt=record.compile_attempts + 1
                )
                if re_comp.compiled:
                    compilation = re_comp
                    record.compile_attempts = re_comp.attempt
                    test_suite = self.tester.run_differential_tests(
                        c_source_path=c_file_path,
                        rust_binary_path=Path(re_comp.binary_path) if re_comp.binary_path else None,
                        workdir=workdir,
                        analysis=analysis,
                        test_cases=cases,
                    )

            # Stage 6: Verification
            self._emit(6, 7, "Verifying migration...")
            self.state_manager.transition(record, MigrationState.VERIFYING)
            assert compilation is not None
            verification = self.verifier.verify(
                analysis=analysis,
                plan=plan,
                generated=generated,
                compilation=compilation,
                test_suite=test_suite,
            )
            record.verification_status = verification.status

            if verification.status == VerificationStatus.VERIFIED:
                self.state_manager.transition(record, MigrationState.COMPLETED)
            elif verification.status in (
                VerificationStatus.NEEDS_MANUAL_REVIEW,
                VerificationStatus.COMPILED_BUT_NOT_FULLY_TESTED,
            ):
                self.state_manager.transition(record, MigrationState.NEEDS_MANUAL_REVIEW)
            else:
                self.state_manager.transition(record, MigrationState.FAILED)

        except Exception as exc:  # noqa: BLE001
            logger.exception("Migration failed for %s: %s", c_file_path.name, exc)
            record.error_message = str(exc)
            self.state_manager.transition(record, MigrationState.FAILED)
        finally:
            self._emit(7, 7, "Generating report...")
            json_path, md_path = self.state_manager.generate_reports(
                record=record,
                analysis=analysis,
                plan=plan,
                compilation=compilation,
                test_suite=test_suite,
                verification=verification,
            )
            self.execution_manager.cleanup_workspace(workdir)

        c_lines = len(c_file_path.read_text(encoding="utf-8", errors="replace").splitlines())
        rust_lines = 0
        if record.rust_path and Path(record.rust_path).exists():
            rust_lines = len(
                Path(record.rust_path).read_text(encoding="utf-8", errors="replace").splitlines()
            )

        return MigrationSummary(
            record=record,
            analysis=analysis,
            plan=plan,
            generated=generated,
            compilation=compilation,
            test_suite=test_suite,
            verification=verification,
            json_report_path=json_path,
            md_report_path=md_path,
            c_line_count=c_lines,
            rust_line_count=rust_lines,
            c2rust_result=c2rust_result,
        )
