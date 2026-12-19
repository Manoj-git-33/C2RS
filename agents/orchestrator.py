"""Orchestrator Agent (Agent 1): Coordinates the end-to-end C-to-Rust migration lifecycle."""

from __future__ import annotations

import hashlib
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
from core.error_tracker import build_agent_error
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from core.migration_validator import MigrationValidator
from core.native_transpiler import NativeClangTranspiler
from core.state_manager import StateManager
from models.analysis_models import CAnalysisReport
from models.migration_models import (
    AIDecisionEntry,
    CompilationResult,
    GeneratedRustCode,
    HumanInterventionRequest,
    MigrationPlan,
    MigrationRecord,
    MigrationState,
    RepairHistoryEntry,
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
    baseline_engine_used: Optional[str] = None
    validation_passed: bool = True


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
        engine = settings.baseline_engine.strip().lower()
        self.c2rust = (
            C2RustTranspiler(
                c2rust_path=settings.c2rust_path,
                use_wsl=settings.use_wsl_for_c2rust,
            )
            if settings.enable_c2rust_baseline and engine in ("auto", "c2rust")
            else None
        )
        self.native_transpiler = (
            NativeClangTranspiler()
            if engine in ("auto", "native")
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
        baseline_engine_used: Optional[str] = None
        validation_passed = True
        current_stage = "c_analysis"
        stage_names = {
            0: "baseline_transpiler",
            1: "c_analysis",
            2: "migration_planning",
            3: "rust_generation",
            4: "compilation",
            5: "automated_testing",
            6: "verification",
            7: "report_generation",
        }

        try:
            # Stage 0 (Optional Hybrid): C2Rust via WSL, or Native Windows libclang transpiler
            c2rust_baseline_code: Optional[str] = None
            if self.c2rust is not None:
                self._emit(0, 7, "Running C2Rust baseline transpiler...")
                c2rust_result = self.c2rust.transpile(c_file_path, workdir=workdir)
                if c2rust_result.success and c2rust_result.rust_code:
                    c2rust_baseline_code = c2rust_result.rust_code
                    baseline_engine_used = "c2rust"

            if c2rust_baseline_code is None and self.native_transpiler is not None:
                self._emit(0, 7, "Running native libclang baseline transpiler...")
                native_res = self.native_transpiler.transpile(c_file_path)
                if c2rust_result is not None and not c2rust_result.success:
                    c2rust_result = C2RustTranspiler.apply_fallback_metadata(c2rust_result, native_res)
                else:
                    c2rust_result = native_res
                if c2rust_result.success and c2rust_result.rust_code:
                    c2rust_baseline_code = c2rust_result.rust_code
                    baseline_engine_used = "native-libclang"

            record.decision_history.append(
                AIDecisionEntry(
                    decision_id=f"DEC-BASE-{len(record.decision_history) + 1}",
                    stage="baseline",
                    decision_type="baseline_selection",
                    evidence_used=[
                        f"engine={baseline_engine_used or 'none'}",
                        *(
                            [f"c2rust_error={c2rust_result.original_c2rust_error}"]
                            if c2rust_result and c2rust_result.original_c2rust_error
                            else []
                        ),
                    ],
                    selected_strategy=baseline_engine_used or "gemini_direct",
                    rejected_alternatives=(
                        ["c2rust"] if c2rust_result and c2rust_result.fallback_used else []
                    ),
                    reasoning_summary=(
                        f"Selected `{baseline_engine_used}` baseline"
                        + (" after C2Rust failure." if c2rust_result and c2rust_result.fallback_used else ".")
                        if baseline_engine_used
                        else "Proceeding without deterministic transpiler baseline."
                    ),
                    confidence="high" if baseline_engine_used == "c2rust" else "medium",
                    unresolved_concerns=(
                        [c2rust_result.original_c2rust_error]
                        if c2rust_result and c2rust_result.original_c2rust_error
                        else []
                    ),
                )
            )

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
            record.decision_history.append(
                AIDecisionEntry(
                    decision_id=f"DEC-PLAN-{len(record.decision_history) + 1}",
                    stage="planning",
                    decision_type="migration_strategy",
                    evidence_used=[
                        f"ub_risk={plan.ub_risk_level}",
                        f"stdin_strategy={plan.stdin_strategy}",
                        f"io_strategy={plan.io_strategy}",
                        f"no_std={plan.no_std_required}",
                    ],
                    selected_strategy=plan.migration_strategy,
                    reasoning_summary="; ".join(plan.confidence_reasons[:2]) or "Planned from Clang AST and UB report.",
                    confidence=plan.confidence_level,
                    unresolved_concerns=list(plan.consistency_warnings),
                    human_intervention_required=bool(plan.consistency_warnings),
                )
            )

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

            # Stage 3b: Validate generated Rust against Migration Plan / Decision Table
            validator = MigrationValidator()
            val_result = validator.validate(generated.rust_code, plan)
            if val_result.passed:
                record.repair_history.append(
                    RepairHistoryEntry(
                        stage="validation",
                        attempt=1,
                        outcome="SUCCESS",
                        summary="Generated Rust matches Migration Plan",
                    )
                )
            else:
                issue_msgs = [i.message for i in val_result.issues]
                record.repair_history.append(
                    RepairHistoryEntry(
                        stage="validation",
                        attempt=1,
                        outcome="FAILED",
                        summary="; ".join(issue_msgs[:2]),
                    )
                )
                if self.settings.max_compile_retries > 0:
                    generated = self.migrator.fix_validation_issues(
                        c_file_path=c_file_path,
                        rust_path=rust_path,
                        issues_summary=issue_msgs,
                        plan=plan,
                        repair_history=record.repair_history,
                    )
                    val_recheck = validator.validate(generated.rust_code, plan)
                    validation_passed = val_recheck.passed
                    record.repair_history.append(
                        RepairHistoryEntry(
                            stage="validation",
                            attempt=2,
                            outcome="SUCCESS" if val_recheck.passed else "FAILED",
                            summary=(
                                "Plan validation passed after repair"
                                if val_recheck.passed
                                else "; ".join(i.message for i in val_recheck.issues[:2])
                            ),
                        )
                    )
                else:
                    validation_passed = False

            # Stage 4: Compile Rust with bounded correction retries
            self._emit(4, 7, "Compiling Rust...")
            self.state_manager.transition(record, MigrationState.COMPILING)
            max_attempts = 1 + self.settings.max_compile_retries
            prev_err_sig: Optional[str] = None
            for attempt in range(1, max_attempts + 1):
                record.compile_attempts = attempt
                compilation = self.compiler.compile(rust_path, workdir=workdir, attempt=attempt)
                if compilation.compiled:
                    record.repair_history.append(
                        RepairHistoryEntry(
                            stage="compilation",
                            attempt=attempt,
                            outcome="SUCCESS",
                            summary="Compilation Successful",
                        )
                    )
                    break
                err_summary = "; ".join(e.message for e in compilation.errors[:2]) or "Compilation Failed"
                primary_err = next((e for e in compilation.errors if getattr(e, "is_primary", True)), None)
                err_loc = (
                    f"{primary_err.file or rust_path.name}:{primary_err.line}"
                    if primary_err and primary_err.line
                    else rust_path.name
                )
                pre_hash = hashlib.sha256(
                    rust_path.read_text(encoding="utf-8", errors="replace").encode("utf-8")
                ).hexdigest()[:12]
                record.repair_history.append(
                    RepairHistoryEntry(
                        stage="compilation",
                        attempt=attempt,
                        outcome="FAILED",
                        summary=err_summary,
                        error_classification=primary_err.type if primary_err else "compile_error",
                        root_cause=primary_err.root_cause if primary_err else err_summary,
                        location=err_loc,
                        repair_strategy="targeted_diagnostic_repair",
                        accepted=False,
                        previous_code_hash=pre_hash,
                    )
                )
                if all(e.type in ("toolchain_error", "io_error", "cargo_config_error") for e in compilation.errors):
                    logger.warning("Toolchain/IO/Cargo config error detected; skipping LLM code repair.")
                    break
                if prev_err_sig is not None and err_summary == prev_err_sig:
                    logger.warning("Repeated identical compiler error on attempt %d; stopping repair loop.", attempt)
                    break
                prev_err_sig = err_summary
                if attempt < max_attempts:
                    generated = self.migrator.fix_compilation_errors(
                        c_file_path=c_file_path,
                        rust_path=rust_path,
                        compilation_result=compilation,
                        plan=plan,
                        repair_history=record.repair_history,
                        analysis=analysis,
                        c2rust_baseline=c2rust_baseline_code,
                    )
                    post_hash = hashlib.sha256(
                        rust_path.read_text(encoding="utf-8", errors="replace").encode("utf-8")
                    ).hexdigest()[:12]
                    record.repair_history[-1].corrected_code_hash = post_hash
                    if post_hash == pre_hash:
                        logger.warning("No-op repair produced identical Rust code on attempt %d; stopping.", attempt)
                        break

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
                record.repair_history.append(
                    RepairHistoryEntry(
                        stage="behaviour",
                        attempt=1,
                        outcome="FAILED",
                        summary=f"{test_suite.passed_tests}/{test_suite.total_tests} tests passed before repair",
                    )
                )
                diffs = [
                    f"[{r.test_case.name}] " + "; ".join(r.differences)
                    for r in test_suite.results
                    if not r.behaviourally_equivalent
                ]
                passing = [
                    f"{r.test_case.name} (stdin={r.test_case.stdin_data!r})"
                    for r in test_suite.results
                    if r.behaviourally_equivalent
                ]
                generated = self.migrator.fix_behavioural_mismatches(
                    c_file_path=c_file_path,
                    rust_path=rust_path,
                    unresolved_differences=diffs,
                    plan=plan,
                    passing_test_cases=passing,
                    repair_history=record.repair_history,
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
                    record.repair_history.append(
                        RepairHistoryEntry(
                            stage="behaviour",
                            attempt=2,
                            outcome="SUCCESS" if test_suite.failed_tests == 0 else "FAILED",
                            summary=f"{test_suite.passed_tests}/{test_suite.total_tests} tests passed after repair",
                        )
                    )
                else:
                    record.repair_history.append(
                        RepairHistoryEntry(
                            stage="behaviour",
                            attempt=2,
                            outcome="FAILED",
                            summary="Behavioural repair failed to recompile",
                        )
                    )
            elif test_suite.c_compiled and test_suite.total_tests > 0:
                record.repair_history.append(
                    RepairHistoryEntry(
                        stage="behaviour",
                        attempt=1,
                        outcome="SUCCESS",
                        summary=f"All {test_suite.passed_tests}/{test_suite.total_tests} tests passed",
                    )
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
            record.llm_models_used = list(self.llm_client.models_used)
            record.decision_history.append(
                AIDecisionEntry(
                    decision_id=f"DEC-VER-{len(record.decision_history) + 1}",
                    stage="verification",
                    decision_type="final_verdict",
                    evidence_used=[
                        f"status={verification.status.value}",
                        f"final_verdict={verification.final_verdict}",
                        f"compiled={compilation.compiled}",
                        f"tests={test_suite.passed_tests}/{test_suite.total_tests}",
                    ],
                    selected_strategy=verification.final_verdict,
                    reasoning_summary=verification.summary,
                    confidence="high" if verification.final_verdict == "VERIFIED" else "medium",
                    unresolved_concerns=list(verification.manual_review_reasons) + list(verification.contradictions_detected),
                    human_intervention_required=verification.manual_review_required or verification.final_verdict in ("BLOCKED", "FAILED"),
                )
            )
            if verification.manual_review_required or verification.final_verdict in ("BLOCKED", "FAILED"):
                record.human_intervention_requests.append(
                    HumanInterventionRequest(
                        problem=verification.summary,
                        source_location=c_file_path.name,
                        evidence=list(verification.manual_review_reasons) or list(verification.contradictions_detected),
                        resolution_options=[
                            "Inspect flagged compiler/safety diagnostics and apply targeted fix",
                            "Provide missing toolchain/dependencies or hardware HIL verification",
                        ],
                        risks=["Proceeding without review may alter C semantics or safety."],
                        needed_input="Confirm resolution approach or provide missing toolchain/requirements.",
                    )
                )

            if not compilation.compiled:
                for idx, cerr in enumerate(compilation.errors, start=1):
                    record.structured_errors.append(
                        build_agent_error(
                            stage="compilation",
                            err=cerr.message,
                            index=idx,
                            category=cerr.type,
                            file=cerr.file or (Path(record.rust_path).name if record.rust_path else None),
                            line=cerr.line,
                            condition=f"Rust compilation stopped after {compilation.attempt} attempt(s)",
                            suggested_action=cerr.suggested_fix,
                        )
                    )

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
            err_detail = build_agent_error(
                stage=current_stage,
                err=exc,
                index=len(record.structured_errors) + 1,
                condition=f"Stopped in `{current_stage}` while processing `{c_file_path.name}`",
            )
            record.structured_errors.append(err_detail)
            record.error_message = (
                f"[{err_detail.error_id}] {err_detail.file or c_file_path.name}"
                f"{f':{err_detail.line}' if err_detail.line else ''} "
                f"({err_detail.function_name or err_detail.stage}): {err_detail.message}"
            )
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
            baseline_engine_used=baseline_engine_used,
            validation_passed=validation_passed,
        )
