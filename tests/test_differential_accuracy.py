"""Targeted accuracy tests for Differential Testing (Stage 8)."""

from pathlib import Path

from agents.tester import TesterAgent
from core.execution_manager import ExecutionManager
from models.test_models import ExecutionOutcome, TestCase


def test_mismatch_classification_timeout_crash_ub_float_and_whitespace() -> None:
    tc = TestCase(name="t1", category="normal_execution", stdin_data="1\n")

    # 1. Timeout
    to_res = TesterAgent._compare_outcomes(
        tc,
        ExecutionOutcome(executed=True, exit_code=0, stdout="1\n"),
        ExecutionOutcome(executed=False, timed_out=True, exit_code=-1, error_message="Timeout"),
    )
    assert to_res.mismatch_category == "timeout"
    assert to_res.behaviourally_equivalent is False

    # 2. Runtime crash (Rust panic / non-zero crash)
    crash_res = TesterAgent._compare_outcomes(
        tc,
        ExecutionOutcome(executed=True, exit_code=0, stdout="1\n"),
        ExecutionOutcome(executed=True, exit_code=101, stderr="thread 'main' panicked at 'index out of bounds'"),
    )
    assert crash_res.mismatch_category == "runtime_crash"

    # 3. UB-related mismatch
    ub_tc = TestCase(name="ub1", category="invalid_inputs", is_ub_or_invalid_c=True, ub_reason="integer_overflow")
    ub_res = TesterAgent._compare_outcomes(
        ub_tc,
        ExecutionOutcome(executed=True, exit_code=0, stdout="-2147483648\n"),
        ExecutionOutcome(executed=True, exit_code=1, stderr="overflow\n"),
    )
    assert ub_res.equivalence_classification == "SAFER_BEHAVIOUR"
    assert ub_res.mismatch_category == "ub_mismatch"
    assert ub_res.is_conclusive is False

    # 4. Floating-point precision mismatch
    flt_tc = TestCase(name="f1", category="arithmetic", float_tolerance=1e-5)
    flt_res = TesterAgent._compare_outcomes(
        flt_tc,
        ExecutionOutcome(executed=True, exit_code=0, stdout="3.14159\n"),
        ExecutionOutcome(executed=True, exit_code=0, stdout="3.50000\n"),
    )
    assert flt_res.mismatch_category == "floating_point_mismatch"

    # 5. Whitespace-only difference still flagged, with evidence note
    ws_res = TesterAgent._compare_outcomes(
        tc,
        ExecutionOutcome(executed=True, exit_code=0, stdout="10 \n"),
        ExecutionOutcome(executed=True, exit_code=0, stdout="10\n"),
    )
    assert ws_res.output_equivalent is False
    assert ws_res.mismatch_category == "output_mismatch"
    assert any("whitespace" in n.lower() for n in ws_res.evidence_notes)


def test_deduplicate_test_cases_removes_redundant_inputs() -> None:
    cases = [
        TestCase(name="a", category="normal_execution", stdin_data="1\n", args=[]),
        TestCase(name="b_dup", category="boundary_testing", stdin_data="1\n", args=[]),
        TestCase(name="c", category="boundary_testing", stdin_data="0\n", args=[]),
    ]
    deduped = TesterAgent._deduplicate_test_cases(cases)
    assert len(deduped) == 2
    assert [c.name for c in deduped] == ["a", "c"]


def test_differential_suite_reports_conclusiveness_with_partial_coverage(tmp_path: Path) -> None:
    c_file = tmp_path / "branchy.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main(void) {\n"
        "    int x = 0;\n"
        "    if (scanf(\"%d\", &x) != 1) return 1;\n"
        "    if (x > 0) printf(\"pos\\n\"); else printf(\"nonpos\\n\");\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    tester = TesterAgent(execution_manager=ExecutionManager(workspace_root=tmp_path))
    c_bin, err, _ = tester.compile_c(c_file, tmp_path)
    assert c_bin is not None and err is None

    # Only run 1 positive test case -> else branch uncovered -> suite must mark conclusive=False
    suite = tester.run_differential_tests(
        c_source_path=c_file,
        rust_binary_path=c_bin,  # compare against itself to isolate coverage conclusiveness
        workdir=tmp_path,
        analysis=__import__("core.clang_parser", fromlist=["ClangParser"]).ClangParser().parse_file(c_file),
        test_cases=[TestCase(name="only_pos", category="normal_execution", stdin_data="5\n")],
    )
    assert suite.passed_tests == 1
    assert suite.conclusive is False
    assert any("branch coverage" in r.lower() for r in suite.inconclusive_reasons)
