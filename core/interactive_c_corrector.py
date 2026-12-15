"""Interactive C Source Code Error Detection and User-Guided Correction workflow."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable, Optional

from agents.tester import TesterAgent
from core.c_error_detector import CErrorDetector
from core.c_solution_validator import CSolutionValidator
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from core.ub_analyzer import UBAnalyzer
from models.c_correction_models import (
    CCorrectionReport,
    CorrectionHistoryEntry,
    CSourceIssue,
    FinalCorrectionStatus,
)

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]


class InteractiveCCorrector:
    """Guides the user through detecting, explaining, validating, and verifying C source fixes."""

    def __init__(
        self,
        execution_manager: ExecutionManager,
        llm_client: Optional[LLMClient] = None,
        gcc_path: str = "gcc",
        input_fn: InputFn = input,
        output_fn: OutputFn = print,
    ) -> None:
        self.execution_manager = execution_manager
        self.llm_client = llm_client
        self.gcc_path = gcc_path
        self.input_fn = input_fn
        self.output_fn = output_fn
        self.detector = CErrorDetector(execution_manager=execution_manager, gcc_path=gcc_path)
        self.validator = CSolutionValidator(
            execution_manager=execution_manager, llm_client=llm_client, gcc_path=gcc_path
        )
        self.tester = TesterAgent(execution_manager=execution_manager, llm_client=llm_client, gcc_path=gcc_path)

    def run_session(self, c_file_path: Path) -> CCorrectionReport:
        """Run an interactive detection, user-guided correction, and verification session."""
        resolved = c_file_path.resolve()
        workdir = self.execution_manager.create_isolated_workspace(prefix=f"fix_{resolved.stem}")
        backup_path = workdir / f"{resolved.stem}.orig.c"
        working_path = workdir / f"{resolved.stem}.corrected.c"
        shutil.copy2(resolved, backup_path)
        shutil.copy2(resolved, working_path)

        issues, analysis = self.detector.detect_issues(working_path)
        history: list[CorrectionHistoryEntry] = []
        user_solutions: list[str] = []
        approved_corrections: list[str] = []
        snapshots: list[Path] = [backup_path]

        if not issues:
            comp_ok = self._verify_compile(working_path, workdir)
            test_ok = self._verify_runtime_tests(working_path, workdir, analysis) if comp_ok else False
            return CCorrectionReport(
                original_file=str(resolved),
                working_copy_path=str(working_path),
                backup_path=str(backup_path),
                total_issues_detected=0,
                compilation_status="PASS" if comp_ok else "FAIL",
                static_analysis_status="PASS",
                testing_status="PASS" if test_ok else ("NOT_RUN" if not comp_ok else "FAIL"),
                final_status="READY_FOR_MIGRATION" if comp_ok and test_ok else "NOT_READY_FOR_MIGRATION",
                final_reason="No C source issues detected; compilation and verification passed."
                if comp_ok and test_ok
                else "C compilation or runtime verification failed.",
                issues=[],
                history=[],
            )

        step_counter = 0
        for issue in issues:
            self._display_issue(issue)
            issue.status = "WAITING_FOR_USER"

            while True:
                choice = self.input_fn(
                    f"[{issue.issue_id}] Choose option number (1..{len(issue.suggestions)}), "
                    "type your own solution, or 'skip' / 'rollback' / 'quit': "
                ).strip()

                if choice.lower() == "quit":
                    break
                if choice.lower() == "rollback":
                    if len(snapshots) > 1:
                        snapshots.pop()
                        shutil.copy2(snapshots[-1], working_path)
                        step_counter += 1
                        history.append(
                            CorrectionHistoryEntry(
                                step=step_counter,
                                issue_id=issue.issue_id,
                                action="ROLLBACK",
                                backup_path=str(snapshots[-1]),
                                status=issue.status,
                                note="Rolled back working copy to previous snapshot.",
                            )
                        )
                        self.output_fn("Rolled back working copy to previous snapshot.")
                    else:
                        self.output_fn("Already at original backup; nothing to roll back.")
                    continue
                if choice.lower() == "skip":
                    issue.status = "SKIPPED_WITH_ACKNOWLEDGEMENT"
                    step_counter += 1
                    history.append(
                        CorrectionHistoryEntry(
                            step=step_counter,
                            issue_id=issue.issue_id,
                            action="SKIPPED",
                            status="SKIPPED_WITH_ACKNOWLEDGEMENT",
                            note="User acknowledged and skipped this issue.",
                        )
                    )
                    break

                selected_sug = None
                user_text = None
                if choice.isdigit() and 1 <= int(choice) <= len(issue.suggestions):
                    selected_sug = issue.suggestions[int(choice) - 1]
                    issue.chosen_suggestion = selected_sug
                else:
                    user_text = choice
                    issue.user_solution_text = user_text
                    user_solutions.append(f"{issue.issue_id}: {user_text}")

                issue.status = "USER_SOLUTION_RECEIVED"
                val = self.validator.evaluate_proposal(
                    working_c_path=working_path,
                    issue=issue,
                    workdir=workdir,
                    user_solution_text=user_text,
                    suggestion=selected_sug,
                )

                if not val.valid:
                    issue.status = "VALIDATION_FAILED"
                    self.output_fn(f"\n[VALIDATION FAILED] {val.summary}")
                    for err in val.compile_errors:
                        self.output_fn(f"  Compile error: {err}")
                    for new_iss in val.newly_introduced_issues:
                        self.output_fn(f"  New issue: {new_iss}")
                    self.output_fn("Please modify your proposal or choose another option.\n")
                    continue

                issue.status = "SOLUTION_VALIDATED"
                self.output_fn("\n--- PROPOSED DIFF ---")
                self.output_fn(val.unified_diff or "(no textual diff)")
                if val.changes_behaviour:
                    self.output_fn(f"[BEHAVIOUR NOTE] {val.behaviour_change_note or 'Changes behaviour on invalid/UB paths.'}")

                approve = self.input_fn(f"Apply this validated fix for {issue.issue_id}? (y/n): ").strip().lower()
                if approve not in ("y", "yes"):
                    self.output_fn("Fix not applied; choose another option or skip.")
                    continue

                issue.status = "APPROVED"
                snap = workdir / f"{resolved.stem}.step{step_counter + 1}.c"
                shutil.copy2(working_path, snap)
                snapshots.append(snap)
                working_path.write_text(val.proposed_full_code, encoding="utf-8")
                issue.status = "PATCH_APPLIED"

                comp_ok = self._verify_compile(working_path, workdir)
                if comp_ok:
                    issue.status = "COMPILATION_PASSED"
                _, post_analysis = self.detector.detect_issues(working_path)
                test_ok = self._verify_runtime_tests(working_path, workdir, post_analysis) if comp_ok else False
                if comp_ok and test_ok:
                    issue.status = "TESTING_PASSED"
                    issue.status = "RESOLVED"
                    approved_corrections.append(f"{issue.issue_id}: {selected_sug.title if selected_sug else user_text}")
                else:
                    issue.status = "VALIDATION_FAILED"

                step_counter += 1
                history.append(
                    CorrectionHistoryEntry(
                        step=step_counter,
                        issue_id=issue.issue_id,
                        action="PATCH_APPLIED",
                        backup_path=str(snap),
                        status=issue.status,
                        note=val.summary,
                    )
                )
                break

            if issue.status == "WAITING_FOR_USER":
                break  # user quit early

        # Final post-correction verification across the working copy
        final_issues, final_analysis = self.detector.detect_issues(working_path)
        comp_ok = self._verify_compile(working_path, workdir)
        test_ok = self._verify_runtime_tests(working_path, workdir, final_analysis) if comp_ok else False

        corrected_cnt = sum(1 for i in issues if i.status == "RESOLVED")
        skipped_cnt = sum(1 for i in issues if i.status == "SKIPPED_WITH_ACKNOWLEDGEMENT")
        waiting_cnt = sum(1 for i in issues if i.status == "WAITING_FOR_USER")
        remaining_blocking = [
            i for i in final_issues if i.confidence == "confirmed" and i.severity == "high"
        ]

        final_status, final_reason = self._compute_final_status(
            comp_ok=comp_ok,
            test_ok=test_ok,
            waiting_cnt=waiting_cnt,
            skipped_cnt=skipped_cnt,
            remaining_blocking=remaining_blocking,
            final_issues=final_issues,
        )

        return CCorrectionReport(
            original_file=str(resolved),
            working_copy_path=str(working_path),
            backup_path=str(backup_path),
            total_issues_detected=len(issues),
            issues_corrected=corrected_cnt,
            issues_remaining=len(final_issues),
            issues_skipped=skipped_cnt,
            user_proposed_solutions=user_solutions,
            approved_corrections=approved_corrections,
            compilation_status="PASS" if comp_ok else "FAIL",
            static_analysis_status="PASS" if not final_issues else ("FAIL" if remaining_blocking else "WARN"),
            testing_status="PASS" if test_ok else ("NOT_RUN" if not comp_ok else "FAIL"),
            newly_introduced_issues=[],
            final_status=final_status,
            final_reason=final_reason,
            issues=issues,
            history=history,
        )

    def _display_issue(self, issue: CSourceIssue) -> None:
        self.output_fn("\n========================================")
        self.output_fn(
            f"[{issue.issue_id}] {issue.category.upper()} | Severity: {issue.severity} | Confidence: {issue.confidence}"
        )
        self.output_fn(f"Location: {issue.explanation_where}")
        if issue.code_snippet:
            self.output_fn(issue.code_snippet)
        self.output_fn(f"What: {issue.explanation_what}")
        self.output_fn(f"Why dangerous: {issue.explanation_why_dangerous}")
        self.output_fn(f"Conditions: {issue.explanation_conditions}")
        self.output_fn(f"Impact: {issue.explanation_impact}")
        if issue.suggestions:
            self.output_fn("Suggested Corrections:")
            for idx, sug in enumerate(issue.suggestions, start=1):
                self.output_fn(f"  {idx}. {sug.title} — {sug.description}")

    def _verify_compile(self, c_path: Path, workdir: Path) -> bool:
        verify_dir = workdir / "verify"
        verify_dir.mkdir(parents=True, exist_ok=True)
        c_bin, _, _ = self.tester.compile_c(c_path, verify_dir)
        return c_bin is not None

    def _verify_runtime_tests(self, c_path: Path, workdir: Path, analysis: object) -> bool:
        verify_dir = workdir / "verify"
        verify_dir.mkdir(parents=True, exist_ok=True)
        c_bin, _, _ = self.tester.compile_c(c_path, verify_dir)
        if c_bin is None:
            return False
        cases = self.tester._default_test_cases(analysis)  # type: ignore[arg-type]
        for tc in cases:
            out = self.execution_manager.run_command(
                cmd=[str(c_bin), *tc.args],
                cwd=verify_dir,
                stdin_data=tc.stdin_data,
            )
            if not out.executed or out.timed_out:
                return False
        UBAnalyzer.run_gcc_sanitizer_check(c_path, cases, self.execution_manager, verify_dir, self.gcc_path)
        return True

    @staticmethod
    def _compute_final_status(
        comp_ok: bool,
        test_ok: bool,
        waiting_cnt: int,
        skipped_cnt: int,
        remaining_blocking: list[CSourceIssue],
        final_issues: list[CSourceIssue],
    ) -> tuple[FinalCorrectionStatus, str]:
        if waiting_cnt > 0:
            return "WAITING_FOR_USER", f"{waiting_cnt} issue(s) still awaiting user decision."
        if not comp_ok or not test_ok or remaining_blocking:
            return "NOT_READY_FOR_MIGRATION", "Blocking C errors or compilation/testing failures remain."
        if skipped_cnt > 0 or final_issues:
            return "READY_WITH_ACKNOWLEDGED_WARNINGS", "Compiles and passes tests with acknowledged warnings/skipped items."
        return "READY_FOR_MIGRATION", "All detected C issues resolved; compilation, static analysis, and tests passed."
