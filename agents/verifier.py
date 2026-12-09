"""Verification Agent (Agent 7): Evaluates migration quality and behavioural equivalence."""

from __future__ import annotations

import logging

from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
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
        if analysis.dynamic_memory and not unsafe_used:
            memory_notes.append("Dynamic C allocations were migrated to safe Rust ownership.")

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

        if not compilation.compiled:
            return VerificationResult(
                status=VerificationStatus.COMPILATION_FAILED,
                summary="Generated Rust code failed to compile within the retry limit.",
                memory_safety_notes=memory_notes,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons + ["Rust compilation failed."],
                formal_equivalence_claimed=False,
            )

        if not test_suite.c_compiled or test_suite.total_tests == 0:
            reasons = manual_reasons + list(test_suite.testing_limitations)
            return VerificationResult(
                status=VerificationStatus.COMPILED_BUT_NOT_FULLY_TESTED,
                summary=(
                    "Rust code compiled successfully, but differential testing against the "
                    "original C binary could not be completed."
                ),
                memory_safety_notes=memory_notes,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=reasons,
                formal_equivalence_claimed=False,
            )

        unresolved: list[str] = []
        for res in test_suite.results:
            if not res.behaviourally_equivalent:
                unresolved.append(f"[{res.test_case.name}] " + "; ".join(res.differences))

        if test_suite.failed_tests > 0:
            return VerificationResult(
                status=VerificationStatus.BEHAVIOUR_MISMATCH,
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
                formal_equivalence_claimed=False,
            )

        if manual_reasons or test_suite.nondeterministic_detected:
            if test_suite.nondeterministic_detected:
                manual_reasons.append("Nondeterministic behavior limits automated equivalence guarantees.")
            return VerificationResult(
                status=VerificationStatus.NEEDS_MANUAL_REVIEW,
                summary=(
                    f"All {test_suite.total_tests} tests passed, but manual review is required "
                    "due to safety/nondeterminism/unsupported construct flags."
                ),
                memory_safety_notes=memory_notes,
                unsupported_c_features=analysis.unsupported_constructs,
                unsafe_rust_used=unsafe_used,
                manual_review_required=True,
                manual_review_reasons=manual_reasons,
                formal_equivalence_claimed=False,
            )

        return VerificationResult(
            status=VerificationStatus.VERIFIED,
            summary=(
                f"Rust compiled cleanly and passed {test_suite.passed_tests}/{test_suite.total_tests} "
                "differential tests against the original C binary. (Empirical differential verification; "
                "not a formal mathematical proof.)"
            ),
            memory_safety_notes=memory_notes,
            unsupported_c_features=analysis.unsupported_constructs,
            unsafe_rust_used=unsafe_used,
            manual_review_required=False,
            formal_equivalence_claimed=False,
        )
