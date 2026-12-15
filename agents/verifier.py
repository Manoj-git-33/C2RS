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

        if resolved_ub:
            memory_notes.append(
                "Safety improvement: C undefined behaviour replaced with safe Rust checks; "
                "invalid C execution paths intentionally differ and are not claimed equivalent."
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
                behaviour_classification="MIGRATION_FAILED",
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

        safer_count = sum(1 for r in test_suite.results if r.equivalence_classification == "SAFER_BEHAVIOUR")
        unverif_count = sum(1 for r in test_suite.results if r.equivalence_classification == "UNVERIFIABLE")
        ub_reasons = sorted({r.ub_reason for r in test_suite.results if r.ub_reason})
        unverified_notes: list[str] = []
        if safer_count:
            unverified_notes.append(
                f"{safer_count} test(s) used invalid/UB C input; Rust handled them safely (SAFER_BEHAVIOUR, not C-equivalent)."
            )
        if unverif_count:
            unverified_notes.append(
                f"{unverif_count} test(s) triggered C undefined behaviour ({', '.join(ub_reasons) or 'UB'}) and are classified UNVERIFIABLE as equivalence oracles."
            )

        has_edge_coverage = (
            test_suite.total_tests >= 2
            and not test_suite.testing_limitations
            and not test_suite.nondeterministic_detected
        )
        edge_status = "PASS" if has_edge_coverage else "PARTIAL"
        if edge_status == "PARTIAL":
            unverified_notes.extend(test_suite.testing_limitations)

        beh_class = (
            "VERIFIED_WITH_SAFETY_IMPROVEMENTS"
            if (safer_count > 0 or unverif_count > 0 or resolved_ub)
            else "BEHAVIOUR_PRESERVING"
        )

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
                behaviour_classification=beh_class,  # type: ignore[arg-type]
                unverified_notes=unverified_notes,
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
            behaviour_classification=beh_class,  # type: ignore[arg-type]
            unverified_notes=unverified_notes,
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
