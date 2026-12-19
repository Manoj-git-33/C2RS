"""Verification Agent (Agent 7): Evaluates migration quality and behavioural equivalence."""

from __future__ import annotations

import logging
import re

from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    VerificationChecklist,
    VerificationLevel,
    VerificationResult,
    VerificationStatus,
)
from models.test_models import TestSuiteResult

logger = logging.getLogger(__name__)


class VerifierAgent:
    """Reviews analysis, compilation, and differential test results to determine final status."""

    def verify(
        self,
        analysis: CAnalysisReport,
        plan: MigrationPlan,
        generated: GeneratedRustCode,
        compilation: CompilationResult,
        test_suite: TestSuiteResult,
    ) -> VerificationResult:
        """Evaluate all migration evidence without fabricating equivalence claims."""
        logger.info("Verifying migration for %s", analysis.file)

        unsafe_used = generated.unsafe_used or ("unsafe " in generated.rust_code or "unsafe{" in generated.rust_code)
        memory_notes: list[str] = []
        if unsafe_used:
            memory_notes.append("Generated Rust code contains `unsafe` blocks requiring manual audit.")
        else:
            memory_notes.append(
                "Zero `unsafe` blocks observed (note: absence of `unsafe` alone does not prove "
                "absence of integer overflow, logic errors, or bounds panics)."
            )
        if analysis.dynamic_memory and not unsafe_used:
            memory_notes.append("Dynamic C allocations were migrated to safe Rust ownership.")

        mp = analysis.memory_profile
        mem_warn = bool(
            mp.pointer_arithmetic_detected
            or (mp.allocation_count > mp.deallocation_count)
        )
        mem_status = "WARN" if mem_warn else "PASS"
        unsafe_status = "WARN" if unsafe_used else "PASS"

        manual_reasons: list[str] = []
        if analysis.unsupported_constructs:
            manual_reasons.append(
                f"Unsupported C constructs detected: {', '.join(analysis.unsupported_constructs)}"
            )
        if plan.unsupported_features:
            manual_reasons.append(
                f"Planner flagged unsupported features: {', '.join(plan.unsupported_features)}"
            )
        if unsafe_used:
            manual_reasons.append("Generated Rust uses `unsafe` code.")
        if analysis.ub_report.has_critical_ub:
            ub_cats = ", ".join(analysis.ub_report.categories_flagged)
            manual_reasons.append(
                f"Critical C Undefined Behaviour detected ({ub_cats}); review Rust safety semantics."
            )

        resolved_ub: list[str] = []
        unresolved_ub: list[str] = []
        for ub_dec in plan.ub_safety_plan:
            label = f"{ub_dec.ub_category} (line {ub_dec.line or '-'})"
            if ub_dec.required_pattern_hint and re.search(ub_dec.required_pattern_hint, generated.rust_code):
                resolved_ub.append(f"{label}: {ub_dec.rust_strategy} [{ub_dec.behavioural_difference_note}]")
            elif ub_dec.severity == "high":
                unresolved_ub.append(f"{label}: missing `{ub_dec.rust_strategy}`")
            else:
                resolved_ub.append(f"{label}: {ub_dec.behavioural_difference_note}")

        if resolved_ub and not analysis.ub_report.has_critical_ub:
            memory_notes.append(
                "Safety improvement: detected undefined behaviour was addressed "
                "using the planned Rust safety strategy. Behavioural differences "
                "are documented and are not automatically claimed equivalent."
            )

        if not compilation.compiled:
            checklist = VerificationChecklist(
                compilation="FAIL",
                differential_testing="NOT_RUN",
                memory_safety_analysis=mem_status,  # type: ignore[arg-type]
                unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
                edge_case_testing="NOT_RUN",
            )
            return VerificationResult(
                status=VerificationStatus.COMPILATION_FAILED,
                verification_level=None,
                checklist=checklist,
                summary="Generated Rust code failed to compile within the retry limit.",
                memory_safety_notes=memory_notes,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons + ["Rust compilation failed."],
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        # Critical source-level UB prevents behavioural equivalence claims.
        if analysis.ub_report.has_critical_ub:
            ub_categories = ", ".join(
                analysis.ub_report.categories_flagged
            ) or "unknown"

            checklist = VerificationChecklist(
                compilation="PASS",
                differential_testing=(
                    "BLOCKED_UB"
                    if test_suite.c_compiled and test_suite.total_tests > 0
                    else "NOT_RUN"
                ),
                memory_safety_analysis="WARN",
                unsafe_code_review=unsafe_status,
                edge_case_testing="PARTIAL",
            )

            return VerificationResult(
                status=VerificationStatus.NEEDS_MANUAL_REVIEW,
                verification_level=VerificationLevel.COMPILED,
                checklist=checklist,
                summary=(
                    "Critical undefined behaviour was detected in the original C source. "
                    "Compilation and observed test results do not establish "
                    "behavioural equivalence. Resolve the source-level UB before "
                    "claiming a verified migration."
                ),
                memory_safety_notes=memory_notes + [
                    "Critical source-level undefined behaviour prevents a "
                    "reliable behavioural equivalence claim."
                ],
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons + [
                    f"Migration blocked from verification due to critical C UB: {ub_categories}."
                ],
                resolved_ub_findings=[],
                unresolved_ub_findings=unresolved_ub + [
                    f"Critical source-level UB: {ub_categories}"
                ],
                formal_equivalence_claimed=False,
            )
        
        if not test_suite.c_compiled or test_suite.total_tests == 0:
            reasons = manual_reasons + list(test_suite.testing_limitations)
            checklist = VerificationChecklist(
                compilation="PASS",
                differential_testing="NOT_RUN",
                memory_safety_analysis=mem_status,  # type: ignore[arg-type]
                unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
                edge_case_testing="NOT_RUN",
            )
            return VerificationResult(
                status=VerificationStatus.COMPILED_BUT_NOT_FULLY_TESTED,
                verification_level=VerificationLevel.COMPILED,
                checklist=checklist,
                summary=(
                    "Rust code compiled successfully, but differential testing against the "
                    "original C binary could not be completed."
                ),
                memory_safety_notes=memory_notes,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=reasons,
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        unresolved: list[str] = []
        for res in test_suite.results:
            if not res.behaviourally_equivalent:
                unresolved.append(f"[{res.test_case.name}] " + "; ".join(res.differences))

        if test_suite.failed_tests > 0:
            checklist = VerificationChecklist(
                compilation="PASS",
                differential_testing="FAIL",
                memory_safety_analysis=mem_status,  # type: ignore[arg-type]
                unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
                edge_case_testing="FAIL",
            )
            return VerificationResult(
                status=VerificationStatus.BEHAVIOUR_MISMATCH,
                verification_level=VerificationLevel.COMPILED,
                checklist=checklist,
                summary=(
                    f"{test_suite.passed_tests}/{test_suite.total_tests} differential tests passed; "
                    f"{test_suite.failed_tests} failed."
                ),
                unresolved_differences=unresolved,
                memory_safety_notes=memory_notes,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons + ["Behavioral differences detected in tests."],
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        has_edge_coverage = (
            test_suite.total_tests >= 2
            and not test_suite.testing_limitations
            and not test_suite.nondeterministic_detected
        )
        edge_status = "PASS" if has_edge_coverage else "PARTIAL"

        checklist = VerificationChecklist(
            compilation="PASS",
            differential_testing="PASS",
            memory_safety_analysis=mem_status,  # type: ignore[arg-type]
            unsafe_code_review=unsafe_status,  # type: ignore[arg-type]
            edge_case_testing=edge_status,  # type: ignore[arg-type]
        )

        if manual_reasons or test_suite.nondeterministic_detected:
            if test_suite.nondeterministic_detected:
                manual_reasons.append("Nondeterministic behavior limits automated equivalence guarantees.")
            level = (
                VerificationLevel.SAFETY_REVIEWED
                if (mem_status == "PASS" and unsafe_status == "PASS")
                else VerificationLevel.BEHAVIOURALLY_VERIFIED
            )
            return VerificationResult(
                status=VerificationStatus.NEEDS_MANUAL_REVIEW,
                verification_level=level,
                checklist=checklist,
                summary=(
                    f"All {test_suite.total_tests} tests passed, but manual review is required "
                    "due to safety/nondeterminism/unsupported construct flags."
                ),
                memory_safety_notes=memory_notes,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons,
                resolved_ub_findings=resolved_ub,
                unresolved_ub_findings=unresolved_ub,
                formal_equivalence_claimed=False,
            )

        if edge_status == "PASS" and mem_status == "PASS" and unsafe_status == "PASS":
            level = VerificationLevel.FULLY_VERIFIED
        elif mem_status == "PASS" and unsafe_status == "PASS":
            level = VerificationLevel.SAFETY_REVIEWED
        else:
            level = VerificationLevel.BEHAVIOURALLY_VERIFIED

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            verification_level=level,
            checklist=checklist,
            summary=(
                f"Rust compiled cleanly and passed {test_suite.passed_tests}/{test_suite.total_tests} "
                f"differential tests against the original C binary (level: {level.value}). "
                "Empirical differential verification; not a formal mathematical proof."
            ),
            memory_safety_notes=memory_notes,
            unsupported_c_features=analysis.unsupported_constructs,
            unsafe_rust_used=unsafe_used,
            manual_review_required=False,
            resolved_ub_findings=resolved_ub,
            unresolved_ub_findings=unresolved_ub,
            formal_equivalence_claimed=False,
        )
