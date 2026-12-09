"""Unit tests for VerifierAgent across all verification outcomes."""

from agents.verifier import VerifierAgent
from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    VerificationStatus,
)
from models.test_models import (
    ExecutionOutcome,
    TestCase,
    TestCaseResult,
    TestSuiteResult,
)


def _base_inputs() -> tuple[CAnalysisReport, MigrationPlan, GeneratedRustCode]:
    analysis = CAnalysisReport(file="calc.c", file_path="/tmp/calc.c")
    plan = MigrationPlan()
    generated = GeneratedRustCode(rust_code="fn main() {}", unsafe_used=False)
    return analysis, plan, generated


def test_verifier_verified() -> None:
    analysis, plan, generated = _base_inputs()
    comp = CompilationResult(compiled=True, binary_path="/tmp/calc_rust")
    tc = TestCase(name="t1", stdin_data="45\n5\n")
    out = ExecutionOutcome(executed=True, stdout="50\n", exit_code=0)
    suite = TestSuiteResult(
        c_compiled=True,
        rust_compiled=True,
        total_tests=1,
        passed_tests=1,
        failed_tests=0,
        results=[
            TestCaseResult(
                test_case=tc,
                c_outcome=out,
                rust_outcome=out,
                execution_success=True,
                output_equivalent=True,
                exit_code_equivalent=True,
                behaviourally_equivalent=True,
            )
        ],
    )

    res = VerifierAgent().verify(analysis, plan, generated, comp, suite)
    assert res.status == VerificationStatus.VERIFIED
    assert res.formal_equivalence_claimed is False


def test_verifier_compilation_failed() -> None:
    analysis, plan, generated = _base_inputs()
    comp = CompilationResult(compiled=False)
    suite = TestSuiteResult(c_compiled=True, rust_compiled=False)

    res = VerifierAgent().verify(analysis, plan, generated, comp, suite)
    assert res.status == VerificationStatus.COMPILATION_FAILED
    assert res.manual_review_required is True


def test_verifier_compiled_not_fully_tested() -> None:
    analysis, plan, generated = _base_inputs()
    comp = CompilationResult(compiled=True)
    suite = TestSuiteResult(c_compiled=False, c_compile_error="gcc not found", rust_compiled=True)

    res = VerifierAgent().verify(analysis, plan, generated, comp, suite)
    assert res.status == VerificationStatus.COMPILED_BUT_NOT_FULLY_TESTED


def test_verifier_behaviour_mismatch() -> None:
    analysis, plan, generated = _base_inputs()
    comp = CompilationResult(compiled=True)
    tc = TestCase(name="t1", stdin_data="50\n0\n")
    suite = TestSuiteResult(
        c_compiled=True,
        rust_compiled=True,
        total_tests=1,
        passed_tests=0,
        failed_tests=1,
        results=[
            TestCaseResult(
                test_case=tc,
                c_outcome=ExecutionOutcome(executed=True, stdout="Division not possible\n", exit_code=0),
                rust_outcome=ExecutionOutcome(executed=True, stdout="panic", exit_code=101),
                execution_success=True,
                output_equivalent=False,
                exit_code_equivalent=False,
                behaviourally_equivalent=False,
                differences=["stdout mismatch"],
            )
        ],
    )

    res = VerifierAgent().verify(analysis, plan, generated, comp, suite)
    assert res.status == VerificationStatus.BEHAVIOUR_MISMATCH


def test_verifier_needs_manual_review_on_unsafe() -> None:
    analysis, plan, _ = _base_inputs()
    generated = GeneratedRustCode(rust_code="fn main() { unsafe {} }", unsafe_used=True)
    comp = CompilationResult(compiled=True)
    suite = TestSuiteResult(c_compiled=True, rust_compiled=True, total_tests=1, passed_tests=1, failed_tests=0)

    res = VerifierAgent().verify(analysis, plan, generated, comp, suite)
    assert res.status == VerificationStatus.NEEDS_MANUAL_REVIEW
    assert res.unsafe_rust_used is True
