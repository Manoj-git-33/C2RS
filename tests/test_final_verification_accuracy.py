"""Targeted accuracy tests for Final Verification & Evidence Gates (Stage 10)."""

from agents.verifier import VerifierAgent
from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    CompilerError,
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


def _suite(total: int = 2, passed: int = 2, failed: int = 0, conclusive: bool = True, c_compiled: bool = True) -> TestSuiteResult:
    tc = TestCase(name="t1", stdin_data="")
    out = ExecutionOutcome(executed=True, stdout="0\n", exit_code=0)
    results = [
        TestCaseResult(
            test_case=tc,
            c_outcome=out,
            rust_outcome=out,
            execution_success=True,
            output_equivalent=True,
            exit_code_equivalent=True,
            behaviourally_equivalent=True,
        )
        for _ in range(total)
    ]
    return TestSuiteResult(
        c_compiled=c_compiled,
        rust_compiled=True,
        total_tests=total,
        passed_tests=passed,
        failed_tests=failed,
        conclusive=conclusive,
        inconclusive_reasons=[] if conclusive else ["Partial branch coverage (50.0%)"],
        results=results,
    )


def test_verification_populates_all_6_gates_and_verdicts() -> None:
    analysis = CAnalysisReport(file="ok.c", file_path="/tmp/ok.c", functions=["main"])
    plan = MigrationPlan()
    gen = GeneratedRustCode(rust_code="fn main() {}", unsafe_used=False)
    comp = CompilationResult(compiled=True, binary_path="/tmp/ok_rust")

    res = VerifierAgent().verify(analysis, plan, gen, comp, _suite(total=2, passed=2, conclusive=True))
    assert res.status == VerificationStatus.VERIFIED
    assert res.final_verdict == "VERIFIED"
    gate_names = {g.gate for g in res.verification_gates}
    assert gate_names == {
        "source_semantic",
        "undefined_behaviour",
        "compilation",
        "behavioural",
        "memory_safety",
        "platform_compatibility",
    }
    assert res.contradictions_detected == []


def test_inconclusive_suite_prevents_verified_verdict() -> None:
    analysis = CAnalysisReport(file="ok.c", file_path="/tmp/ok.c", functions=["main"])
    gen = GeneratedRustCode(rust_code="fn main() {}", unsafe_used=False)
    comp = CompilationResult(compiled=True, binary_path="/tmp/ok_rust")

    res = VerifierAgent().verify(analysis, MigrationPlan(), gen, comp, _suite(total=2, passed=2, conclusive=False))
    assert res.final_verdict == "PARTIALLY_VERIFIED"
    assert res.formal_equivalence_claimed is False


def test_contradiction_detection_catches_compiled_with_errors_and_missing_fn() -> None:
    analysis = CAnalysisReport(file="ok.c", file_path="/tmp/ok.c", functions=["helper", "main"])
    gen = GeneratedRustCode(rust_code="fn main() {}", unsafe_used=False)  # missing `helper`
    comp = CompilationResult(
        compiled=True,
        binary_path="/tmp/ok_rust",
        errors=[CompilerError(type="type_error", message="mismatched types")],
    )

    res = VerifierAgent().verify(analysis, MigrationPlan(), gen, comp, _suite(total=2, passed=2))
    assert len(res.contradictions_detected) >= 2
    assert res.final_verdict != "VERIFIED"
    assert res.manual_review_required is True


def test_toolchain_error_produces_blocked_verdict() -> None:
    analysis = CAnalysisReport(file="ok.c", file_path="/tmp/ok.c", functions=["main"])
    gen = GeneratedRustCode(rust_code="fn main() {}", unsafe_used=False)
    comp = CompilationResult(
        compiled=False,
        errors=[CompilerError(type="toolchain_error", message="rustc not found")],
    )
    res = VerifierAgent().verify(analysis, MigrationPlan(), gen, comp, TestSuiteResult(c_compiled=True, rust_compiled=False))
    assert res.final_verdict == "BLOCKED"
