"""Unit tests for AST branch extraction and runtime branch coverage."""

import shutil
from pathlib import Path

from core.branch_coverage import BranchCoverageAnalyzer
from core.execution_manager import ExecutionManager
from core.state_manager import StateManager
from models.test_models import BranchCoverageReport, TestCase, TestSuiteResult


def test_extract_branches_if_elseif_else_and_switch(tmp_path: Path) -> None:
    c_file = tmp_path / "grades.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main() {\n"
        "    int marks = 75;\n"
        "    if (marks >= 90) {\n"
        "        printf(\"A\");\n"
        "    } else if (marks >= 75) {\n"
        "        printf(\"B\");\n"
        "    } else {\n"
        "        printf(\"C\");\n"
        "    }\n"
        "    switch (marks) {\n"
        "        case 95: break;\n"
        "        default: break;\n"
        "    }\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )

    branches, insertions = BranchCoverageAnalyzer().extract_branches(c_file)
    kinds = [b.kind for b in branches]
    assert "if" in kinds
    assert "else_if" in kinds
    assert "else" in kinds
    assert "switch_case" in kinds
    assert "switch_default" in kinds
    assert len(insertions) >= 5


def test_measure_coverage_with_gcc_if_available(tmp_path: Path) -> None:
    c_file = tmp_path / "grade_stdin.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main() {\n"
        "    int marks = 0;\n"
        "    if (scanf(\"%d\", &marks) != 1) { return 1; }\n"
        "    if (marks >= 90) {\n"
        "        printf(\"A\\n\");\n"
        "    } else if (marks >= 75) {\n"
        "        printf(\"B\\n\");\n"
        "    } else {\n"
        "        printf(\"C\\n\");\n"
        "    }\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )

    exec_mgr = ExecutionManager(workspace_root=tmp_path)
    workdir = exec_mgr.create_isolated_workspace("cov_")
    analyzer = BranchCoverageAnalyzer()
    cases = [
        TestCase(name="grade_a", category="control_flow", stdin_data="95\n"),
        TestCase(name="grade_b", category="control_flow", stdin_data="75\n"),
        TestCase(name="grade_c", category="control_flow", stdin_data="40\n"),
    ]

    if shutil.which("gcc"):
        report = analyzer.measure_coverage(c_file, cases, exec_mgr, workdir, gcc_path="gcc")
        assert report.total_branches >= 4
        assert report.executed_branches >= 3
        assert report.coverage_percent > 0.0
    else:
        report = analyzer.measure_coverage(c_file, cases, exec_mgr, workdir, gcc_path="missing_gcc")
        assert report.total_branches >= 4
        assert report.executed_branches == 0


def test_state_manager_renders_branch_coverage_report(tmp_path: Path) -> None:
    sm = StateManager(reports_dir=tmp_path / "reports")
    c_file = tmp_path / "demo.c"
    c_file.write_text("int main() { return 0; }\n", encoding="utf-8")
    rec = sm.create_record(c_file)
    suite = TestSuiteResult(
        c_compiled=True,
        rust_compiled=True,
        total_tests=3,
        passed_tests=3,
        branch_coverage=BranchCoverageReport(
            total_branches=4,
            executed_branches=3,
            uncovered_branches=1,
            coverage_percent=75.0,
            uncovered_details=["demo.c:8 - else branch"],
        ),
    )
    _, md_path = sm.generate_reports(rec, test_suite=suite)
    md_text = md_path.read_text(encoding="utf-8")
    assert "## C2RS Branch Coverage Report" in md_text
    assert "**Branch Coverage:** 75.0%" in md_text
    assert "demo.c:8 - else branch" in md_text


def test_if_without_else_tracks_false_branch(tmp_path: Path) -> None:
    c_file = tmp_path / "false_branch.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main() {\n"
        "    int x = 0;\n"
        "    if (x > 0) {\n"
        "        printf(\"positive\\n\");\n"
        "    }\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )

    analyzer = BranchCoverageAnalyzer()
    branches, insertions = analyzer.extract_branches(c_file)

    false_branches = [b for b in branches if b.kind == "if_false"]

    assert len(false_branches) == 1
    assert any(
        false_branches[0].branch_id in snippet
        for _, snippet in insertions
    )
