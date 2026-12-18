"""Unit tests for Undefined Behaviour & Integer Overflow Analyzer (all 10 categories)."""

from pathlib import Path

from agents.verifier import VerifierAgent
from core.clang_parser import ClangParser
from core.migration_validator import MigrationValidator
from core.ub_analyzer import UBAnalyzer
from core.ub_safety_planner import build_ub_safety_plan
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
)
from models.test_models import TestSuiteResult

BASE_DIR = Path(__file__).resolve().parent.parent


def test_ub_analyzer_all_10_categories(tmp_path: Path) -> None:
    c_file = tmp_path / "ub_all.c"
    c_file.write_text(
        "#include <stdlib.h>\n"
        "#define INT_MAX 2147483647\n"
        "int main() {\n"
        "    // 1. integer_overflow\n"
        "    int x = INT_MAX;\n"
        "    x = x + 1;\n"
        "    // 2. division by zero\n"
        "    int div0 = 10 / 0;\n"
        "    // 3. array out-of-bounds\n"
        "    int numbers[5];\n"
        "    numbers[10] = 100;\n"
        "    // 4. null pointer dereference\n"
        "    int *np = 0;\n"
        "    int nv = *np;\n"
        "    // 5. use-after-free & 6. double_free\n"
        "    int *ptr = (int *)malloc(sizeof(int));\n"
        "    *ptr = 10;\n"
        "    free(ptr);\n"
        "    int uaf = *ptr;\n"
        "    free(ptr);\n"
        "    // 7. uninitialized variable\n"
        "    int uninit;\n"
        "    int read_uninit = uninit + 1;\n"
        "    // 8. invalid pointer arithmetic\n"
        "    int *pa = numbers + 2;\n"
        "    // 9. shift operations\n"
        "    int sh = 1 << 40;\n"
        "    // 10. lossy type conversion\n"
        "    double d = 3.14;\n"
        "    int lossy = (int)d;\n"
        "    return x + div0 + nv + uaf + read_uninit + *pa + sh + lossy;\n"
        "}\n",
        encoding="utf-8",
    )

    report = UBAnalyzer().analyze_file(c_file)
    expected_categories = {
        "integer_overflow",
        "division",
        "array_access",
        "null_pointers",
        "use_after_free",
        "double_free",
        "uninitialized_variables",
        "invalid_pointer_arithmetic",
        "shift_operations",
        "type_conversion",
    }
    assert expected_categories.issubset(set(report.categories_flagged))
    assert report.has_critical_ub is True


def test_calculator_has_no_critical_ub() -> None:
    report = ClangParser().parse_file(BASE_DIR / "examples" / "basic" / "calculator.c")
    assert report.ub_report.has_critical_ub is False


def test_pointer_assignment_not_flagged_as_pointer_arithmetic(tmp_path: Path) -> None:
    c_file = tmp_path / "ptr_assign.c"
    c_file.write_text(
        "struct Node { int data; struct Node *next; };\n"
        "struct Node* step(struct Node *head) {\n"
        "    head = head->next;\n"
        "    return head;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    assert report.memory_profile.pointer_arithmetic_detected is False


def test_ub_aware_planning_validation_and_verification(tmp_path: Path) -> None:
    c_file = tmp_path / "oob.c"
    c_file.write_text(
        "int main() {\n"
        "    int numbers[5];\n"
        "    numbers[10] = 100;\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)
    risk, ub_plan = build_ub_safety_plan(analysis.ub_report)
    assert risk == "high"
    assert any(d.ub_category == "array_access" for d in ub_plan)

    plan = MigrationPlan(ub_risk_level=risk, ub_safety_plan=ub_plan)  # type: ignore[arg-type]

    # Safe Rust using .get_mut(10) passes UB safety validation
    safe_rust = "fn main() { let mut numbers = [0; 5]; if let Some(v) = numbers.get_mut(10) { *v = 100; } }\n"
    assert MigrationValidator().validate(safe_rust, plan).passed is True

    # Unchecked indexing fails UB safety validation
    unsafe_rust = "fn main() { let mut numbers = [0; 5]; numbers[10] = 100; }\n"
    bad_val = MigrationValidator().validate(unsafe_rust, plan)
    assert bad_val.passed is False
    assert any(i.category == "ub_safety" for i in bad_val.issues)

    # Verifier tracks resolved UB findings and documents safety improvement
    ver = VerifierAgent().verify(
        analysis=analysis,
        plan=plan,
        generated=GeneratedRustCode(rust_code=safe_rust),
        compilation=CompilationResult(compiled=True),
        test_suite=TestSuiteResult(c_compiled=True, rust_compiled=True, total_tests=1, passed_tests=1),
    )
    assert len(ver.resolved_ub_findings) >= 1
    assert len(ver.unresolved_ub_findings) == 0
    assert any("Safety improvement" in n for n in ver.memory_safety_notes)


def test_unchecked_scanf_return_value_is_reported(tmp_path: Path) -> None:
    c_file = tmp_path / "unchecked_scanf.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main(void) { int value; scanf(\"%d\", &value); return value; }\n",
        encoding="utf-8",
    )

    report = UBAnalyzer().analyze_file(c_file)
    findings = [
        finding for finding in report.findings
        if finding.category == "uninitialized_variables"
        and "scanf" in finding.message
    ]
    assert len(findings) == 1
    assert findings[0].severity == "medium"


def test_scanf_return_value_checked_in_if_is_not_reported(tmp_path: Path) -> None:
    c_file = tmp_path / "checked_scanf.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main(void) { int value; "
        "if (scanf(\"%d\", &value) != 1) return 1; "
        "return value; }\n",
        encoding="utf-8",
    )

    report = UBAnalyzer().analyze_file(c_file)
    assert not any(
        finding.category == "uninitialized_variables"
        and "scanf" in finding.message
        for finding in report.findings
    )


def test_unchecked_fscanf_and_sscanf_are_reported(tmp_path: Path) -> None:
    c_file = tmp_path / "unchecked_input_calls.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main(void) { int a, b; "
        "fscanf(stdin, \"%d\", &a); "
        "sscanf(\"42\", \"%d\", &b); "
        "return 0; }\n",
        encoding="utf-8",
    )

    report = UBAnalyzer().analyze_file(c_file)
    findings = [
        finding for finding in report.findings
        if finding.category == "uninitialized_variables"
        and any(name in finding.message for name in ("fscanf", "sscanf"))
    ]
    assert len(findings) == 2


def test_input_return_value_stored_for_later_validation_is_not_called_ignored(
    tmp_path: Path,
) -> None:
    c_file = tmp_path / "stored_scanf_result.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main(void) { int value, rc; "
        "rc = scanf(\"%d\", &value); "
        "if (rc != 1) return 1; "
        "return value; }\n",
        encoding="utf-8",
    )

    report = UBAnalyzer().analyze_file(c_file)
    assert not any(
        finding.category == "uninitialized_variables"
        and "scanf" in finding.message
        for finding in report.findings
    )
