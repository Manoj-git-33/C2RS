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


def test_dangling_local_pointer_return_detected(tmp_path: Path) -> None:
    c_file = tmp_path / "dangling.c"
    c_file.write_text(
        "int* make_dangling() {\n"
        "    int x = 42;\n"
        "    return &x;\n"
        "}\n"
        "int* make_dangling_var() {\n"
        "    int y = 7;\n"
        "    int *p = &y;\n"
        "    return p;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    dangling = [
        f for f in report.ub_report.findings
        if f.category == "use_after_free" and "Dangling pointer" in f.message
    ]
    assert len(dangling) == 2
    assert report.ub_report.has_critical_ub is True


def test_memory_leak_detected(tmp_path: Path) -> None:
    c_file = tmp_path / "leak.c"
    c_file.write_text(
        "#include <stdlib.h>\n"
        "void leaky() {\n"
        "    int *p = (int*)malloc(sizeof(int));\n"
        "    *p = 10;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    assert "memory_leak" in report.ub_report.categories_flagged
    assert any("memory leak" in f.message.lower() for f in report.ub_report.findings)


def test_ub_accuracy_constant_overflow_loop_bounds_cfg_and_uninit_ptr(tmp_path: Path) -> None:
    c_file = tmp_path / "ub_accuracy.c"
    c_file.write_text(
        "int main() {\n"
        "    int a = 2147483647;\n"
        "    int b = a + 1;\n"
        "    int zero = 0;\n"
        "    if (a > 5) {\n"
        "        int res = a / zero;\n"
        "    }\n"
        "    int arr[5];\n"
        "    for (int i = 0; i <= 5; i++) {\n"
        "        arr[i] = i;\n"
        "    }\n"
        "    int *uninit_p;\n"
        "    *uninit_p = 10;\n"
        "    return b;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    findings = report.ub_report.findings

    ovf = [f for f in findings if f.category == "integer_overflow" and f.certainty == "definite"]
    assert len(ovf) >= 1 and ovf[0].severity == "high"

    div = [f for f in findings if f.category == "division" and f.certainty == "definite"]
    assert len(div) == 1
    assert div[0].condition_context is not None and "a > 5" in div[0].condition_context

    oob = [f for f in findings if f.category == "array_access" and "Buffer overflow in loop" in f.message]
    assert len(oob) == 1 and oob[0].certainty == "definite"

    ptr = [f for f in findings if f.category == "null_pointers" and "uninitialized pointer" in f.message]
    assert len(ptr) == 1 and ptr[0].certainty == "definite"

    _, ub_plan = build_ub_safety_plan(report.ub_report)
    div_dec = next(d for d in ub_plan if d.ub_category == "division")
    assert div_dec.repair_type == "behaviour_changing"


def test_signed_division_overflow_int_min_div_minus_one_detected(tmp_path: Path) -> None:
    c_file = tmp_path / "div_ovf.c"
    c_file.write_text(
        "int main() {\n"
        "    int min_val = -2147483648;\n"
        "    int neg_one = -1;\n"
        "    return min_val / neg_one;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    div_ovf = [
        f for f in report.ub_report.findings
        if f.category == "division" and "INT_MIN" in f.message and f.certainty == "definite"
    ]
    assert len(div_ovf) == 1 and div_ovf[0].severity == "high"
