"""Unit tests for VerifierAgent across all verification outcomes."""

from pathlib import Path

from agents.tester import TesterAgent
from agents.verifier import VerifierAgent
from core.clang_parser import ClangParser
from core.execution_manager import ExecutionManager
from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    VerificationLevel,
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
    assert res.verification_level == VerificationLevel.SAFETY_REVIEWED
    assert res.checklist.edge_case_testing == "PARTIAL"
    assert res.formal_equivalence_claimed is False

    # With 2+ tests and no limitations -> FULLY_VERIFIED
    suite_full = TestSuiteResult(
        c_compiled=True,
        rust_compiled=True,
        total_tests=2,
        passed_tests=2,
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
            ),
            TestCaseResult(
                test_case=TestCase(name="t2", category="boundary_testing", stdin_data="0\n0\n"),
                c_outcome=out,
                rust_outcome=out,
                execution_success=True,
                output_equivalent=True,
                exit_code_equivalent=True,
                behaviourally_equivalent=True,
            ),
        ],
    )
    res_full = VerifierAgent().verify(analysis, plan, generated, comp, suite_full)
    assert res_full.status == VerificationStatus.VERIFIED
    assert res_full.verification_level == VerificationLevel.FULLY_VERIFIED
    assert res_full.checklist.edge_case_testing == "PASS"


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


def test_tester_category_coverage_fallback(tmp_path: Path) -> None:
    tester = TesterAgent(execution_manager=ExecutionManager(tmp_path), llm_client=None)
    parser = ClangParser()

    # Array / dynamic memory C file -> covers arrays, boundary_testing, arithmetic, control_flow, invalid_inputs
    arr_c = Path(__file__).resolve().parent.parent / "examples" / "intermediate" / "array_operations.c"
    arr_cases = tester.generate_test_cases(arr_c, parser.parse_file(arr_c))
    arr_cats = {c.category for c in arr_cases}
    assert {"arrays", "boundary_testing", "arithmetic", "control_flow", "invalid_inputs"}.issubset(arr_cats)
    arr_names = {c.name for c in arr_cases}
    assert {"insufficient_input", "invalid_element"}.issubset(arr_names)

    # CLI argv C file -> generates args-based cases
    argv_c = tmp_path / "cli_prog.c"
    argv_c.write_text("int main(int argc, char *argv[]) { return argc - 1; }\n", encoding="utf-8")
    argv_cases = tester.generate_test_cases(argv_c, parser.parse_file(argv_c))
    assert any(c.args for c in argv_cases)
    assert any(c.category == "boundary_testing" for c in argv_cases)


def test_tester_invalid_input_ub_guard_float_tolerance_and_boundaries(tmp_path: Path) -> None:
    tester = TesterAgent(execution_manager=ExecutionManager(tmp_path), llm_client=None)

    # 1. Invalid/error input marked as C UB still checks Rust executed safely without crashing
    ub_tc = TestCase(name="invalid_input", category="invalid_inputs", stdin_data="abc\n", is_ub_or_invalid_c=True)
    res = tester._compare_outcomes(
        ub_tc,
        ExecutionOutcome(executed=True, stdout="32767\n", exit_code=0),
        ExecutionOutcome(executed=True, stdout="Invalid input\n", exit_code=0),
    )
    assert res.behaviourally_equivalent is True

    # 2. Floating-point tolerance comparison
    flt_tc = TestCase(name="float_cmp", category="arithmetic", float_tolerance=1e-4)
    res_flt = tester._compare_outcomes(
        flt_tc,
        ExecutionOutcome(executed=True, stdout="Result = 3.14159\n", exit_code=0),
        ExecutionOutcome(executed=True, stdout="Result = 3.14160\n", exit_code=0),
    )
    assert res_flt.output_equivalent is True
    assert res_flt.behaviourally_equivalent is True

    # 3. Fallback test suite for unchecked scanf still includes invalid_input, empty_input, and int32 boundaries
    parser = ClangParser()
    calc_c = Path(__file__).resolve().parent.parent / "examples" / "basic" / "calculator.c"
    calc_cases = tester.generate_test_cases(calc_c, parser.parse_file(calc_c))
    names = {c.name for c in calc_cases}
    assert {
        "invalid_input",
        "empty_input",
        "boundary_add_overflow",
        "boundary_sub_underflow",
        "boundary_mul_overflow",
        "boundary_div_overflow",
    }.issubset(names)


def test_safer_behaviour_ub_excluded_and_verifier_classification(tmp_path: Path) -> None:
    tester = TesterAgent(execution_manager=ExecutionManager(tmp_path), llm_client=None)

    # 1. Invalid C input with garbage output vs safe Rust -> SAFER_BEHAVIOUR (invalid_scanf_input)
    safer_tc = TestCase(
        name="invalid_input_error",
        category="invalid_inputs",
        stdin_data="abc\n",
        is_ub_or_invalid_c=True,
        ub_reason="invalid_scanf_input",
    )
    safer_res = tester._compare_outcomes(
        safer_tc,
        ExecutionOutcome(executed=True, stdout="Addition = 229037846\n", exit_code=0),
        ExecutionOutcome(executed=True, stdout="Addition = 0\n", exit_code=0),
    )
    assert safer_res.equivalence_classification == "SAFER_BEHAVIOUR"
    assert safer_res.ub_reason == "invalid_scanf_input"
    assert safer_res.output_equivalent is False

    # 2. Signed overflow UB in C -> UNVERIFIABLE (integer_overflow)
    ovf_tc = TestCase(
        name="boundary_add_overflow",
        category="boundary_testing",
        stdin_data="2147483647\n1\n",
        is_ub_or_invalid_c=True,
        ub_reason="integer_overflow",
    )
    ovf_res = tester._compare_outcomes(
        ovf_tc,
        ExecutionOutcome(executed=True, stdout="Addition = -2147483648\n", exit_code=0),
        ExecutionOutcome(executed=True, stdout="Addition = -2147483648\n", exit_code=0),
    )
    assert ovf_res.equivalence_classification == "UNVERIFIABLE"
    assert ovf_res.ub_reason == "integer_overflow"

    # 3. Signed division overflow (INT_MIN / -1) -> SAFER_BEHAVIOUR when Rust uses checked_div
    div_ovf_tc = TestCase(
        name="boundary_div_overflow",
        category="boundary_testing",
        stdin_data="-2147483648\n-1\n",
        is_ub_or_invalid_c=True,
        ub_reason="division_overflow",
    )
    div_ovf_res = tester._compare_outcomes(
        div_ovf_tc,
        ExecutionOutcome(executed=True, stdout="", exit_code=-1073741676),
        ExecutionOutcome(executed=True, stdout="Division overflow\n", exit_code=1),
    )
    assert div_ovf_res.equivalence_classification == "SAFER_BEHAVIOUR"
    assert div_ovf_res.ub_reason == "division_overflow"

    # 4. Verifier classifies migration as VERIFIED_WITH_SAFETY_IMPROVEMENTS and records unverified_notes
    analysis, plan, generated = _base_inputs()
    comp = CompilationResult(compiled=True)
    suite = TestSuiteResult(
        c_compiled=True,
        rust_compiled=True,
        total_tests=3,
        passed_tests=3,
        failed_tests=0,
        testing_limitations=["Unchecked scanf excluded from equivalence checks."],
        results=[safer_res, ovf_res, div_ovf_res],
    )
    ver = VerifierAgent().verify(analysis, plan, generated, comp, suite)
    assert ver.behaviour_classification == "VERIFIED_WITH_SAFETY_IMPROVEMENTS"
    assert len(ver.unverified_notes) >= 3
