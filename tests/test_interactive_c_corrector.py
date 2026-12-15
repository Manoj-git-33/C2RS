"""Unit tests for interactive C source error detection and user-guided correction."""

from __future__ import annotations

from pathlib import Path

from core.c_error_detector import CErrorDetector
from core.c_solution_validator import CSolutionValidator
from core.execution_manager import ExecutionManager
from core.interactive_c_corrector import InteractiveCCorrector


def test_detect_exact_location_explanation_and_multiple_suggestions(tmp_path: Path) -> None:
    c_file = tmp_path / "div_bug.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int divide(int a, int b) {\n"
        "    return a / b;\n"
        "}\n"
        "int main() {\n"
        "    int x = 10;\n"
        "    int y = 0;\n"
        "    printf(\"%d\\n\", x / y);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    detector = CErrorDetector(execution_manager=exec_mgr)
    issues, _ = detector.detect_issues(c_file)

    div_issues = [i for i in issues if i.category == "division" and i.confidence == "confirmed"]
    assert len(div_issues) == 1
    iss = div_issues[0]
    assert iss.file == "div_bug.c"
    assert iss.line == 8
    assert iss.function_name == "main"
    assert "x / y" in iss.expression
    assert "8 |" in iss.code_snippet
    assert iss.explanation_what and iss.explanation_where and iss.explanation_why_dangerous
    assert len(iss.suggestions) >= 2


def test_validate_user_proposed_solution_and_reject_invalid_patch(tmp_path: Path) -> None:
    c_file = tmp_path / "div_fn.c"
    original_text = (
        "int divide(int a, int b) {\n"
        "    return a / b;\n"
        "}\n"
        "int main() {\n"
        "    int zero = 0;\n"
        "    return 10 / zero;\n"
        "}\n"
    )
    c_file.write_text(original_text, encoding="utf-8")

    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    detector = CErrorDetector(execution_manager=exec_mgr)
    issues, _ = detector.detect_issues(c_file)
    div_issue = next(i for i in issues if i.category == "division" and i.confidence == "confirmed")

    validator = CSolutionValidator(execution_manager=exec_mgr)
    workdir = exec_mgr.create_isolated_workspace("val_")

    # 1. Valid user natural-language solution
    res = validator.evaluate_proposal(
        working_c_path=c_file,
        issue=div_issue,
        workdir=workdir,
        user_solution_text="Return 0 when the denominator is zero.",
    )
    assert res.valid is True
    assert res.c_compiled is True
    assert res.original_issue_resolved is True
    assert res.changes_behaviour is True
    assert "if (zero == 0)" in res.proposed_full_code
    assert "---" in res.unified_diff

    # 2. Invalid patch introducing syntax error is rejected cleanly
    bad_res = validator.evaluate_proposal(
        working_c_path=c_file,
        issue=div_issue,
        workdir=workdir,
        direct_patched_code="int main() { return BROKEN_SYNTAX( }\n",
    )
    assert bad_res.valid is False
    assert c_file.read_text(encoding="utf-8") == original_text


def test_interactive_corrector_user_solution_approval_and_original_preserved(tmp_path: Path) -> None:
    c_file = tmp_path / "buggy.c"
    original_text = (
        "int main() {\n"
        "    int a = 10;\n"
        "    int b = 0;\n"
        "    int r = a / b;\n"
        "    return r;\n"
        "}\n"
    )
    c_file.write_text(original_text, encoding="utf-8")

    # Scripted user inputs: first an invalid direct/custom attempt? No, test custom solution + approval
    responses = iter(["Return 0 when the denominator is zero.", "y"])
    logs: list[str] = []

    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    corrector = InteractiveCCorrector(
        execution_manager=exec_mgr,
        input_fn=lambda _prompt: next(responses),
        output_fn=logs.append,
    )
    report = corrector.run_session(c_file)

    assert report.total_issues_detected >= 1
    assert report.issues_corrected >= 1
    assert report.compilation_status == "PASS"
    assert report.testing_status == "PASS"
    assert report.final_status in ("READY_FOR_MIGRATION", "READY_WITH_ACKNOWLEDGED_WARNINGS")
    assert any("Return 0 when the denominator is zero." in s for s in report.user_proposed_solutions)
    # Original C source file must NEVER be overwritten
    assert c_file.read_text(encoding="utf-8") == original_text
    assert Path(report.backup_path).exists()
    assert Path(report.working_copy_path).exists()
