"""Targeted semantic equivalence & accuracy tests for SemanticAnalyzer (Stage 2)."""

import subprocess
from pathlib import Path

from core.clang_parser import ClangParser


def _compile_and_run_c(c_file: Path, tmp_path: Path, stdin_data: str = "") -> subprocess.CompletedProcess[str]:
    exe = tmp_path / (c_file.stem + ".exe")
    comp = subprocess.run(["gcc", str(c_file), "-o", str(exe)], capture_output=True, text=True, check=True)
    assert comp.returncode == 0
    return subprocess.run([str(exe)], input=stdin_data, capture_output=True, text=True, check=False)


def test_interprocedural_points_to_and_transitive_purity(tmp_path: Path) -> None:
    c_file = tmp_path / "interproc.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int g_val = 5;\n"
        "int *g_ptr = &g_val;\n"
        "void modify(int **ptr) {\n"
        "    **ptr = 100;\n"
        "}\n"
        "void touch_global(void) {\n"
        "    *g_ptr = 42;\n"
        "}\n"
        "void wrapper_calls_impure(int **pp) {\n"
        "    modify(pp);\n"
        "}\n"
        "int *select_ptr(int *a, int *b, int pick_first) {\n"
        "    return pick_first ? a : b;\n"
        "}\n"
        "int main(void) {\n"
        "    int value = 10;\n"
        "    int other = 20;\n"
        "    int *p = &value;\n"
        "    wrapper_calls_impure(&p);\n"
        "    touch_global();\n"
        "    int *chosen = select_ptr(&value, &other, 1);\n"
        "    printf(\"%d %d %d\\n\", value, g_val, *chosen);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    run = _compile_and_run_c(c_file, tmp_path)
    assert run.stdout.strip() == "100 42 100"

    report = ClangParser().parse_file(c_file)
    sp = report.semantic_profile

    # wrapper_calls_impure must NOT be marked pure because it calls modify(pp)
    se_wrapper = next(s for s in sp.side_effects if s.function_name == "wrapper_calls_impure")
    assert se_wrapper.is_pure is False
    assert "pp" in se_wrapper.mutates_pointer_params

    # touch_global mutates through global pointer g_ptr -> not pure
    se_global = next(s for s in sp.side_effects if s.function_name == "touch_global")
    assert se_global.is_pure is False
    assert "g_ptr" in se_global.mutates_globals or len(se_global.aliased_writes) > 0

    # main's pointer `p` and `value` should reflect interprocedural modification via wrapper_calls_impure(&p)
    main_aliases = {a.pointer_var: a for a in sp.pointer_aliases if a.function_name == "main"}
    assert main_aliases["p"].modified_via_deref is True


def test_path_sensitive_dataflow_and_unreachable_code(tmp_path: Path) -> None:
    c_file = tmp_path / "path_df.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int calculate(int x) {\n"
        "    int result = 0;\n"
        "    if (x > 10) {\n"
        "        result = 100;\n"
        "    } else {\n"
        "        result = 200;\n"
        "    }\n"
        "    return result;\n"
        "    result = 999;\n"
        "}\n"
        "int main(void) {\n"
        "    printf(\"%d %d\\n\", calculate(15), calculate(5));\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    run = _compile_and_run_c(c_file, tmp_path)
    assert run.stdout.strip() == "100 200"

    report = ClangParser().parse_file(c_file)
    sp = report.semantic_profile

    calc_edges = [e for e in sp.data_flow_edges if e.function_name == "calculate" and e.target == "result"]
    conditional_edges = [e for e in calc_edges if e.certainty == "conditional" and e.condition_context]
    assert len(conditional_edges) >= 2

    cfg_calc = next(c for c in sp.control_flow if c.function_name == "calculate")
    assert len(cfg_calc.unreachable_lines) >= 1


def test_integer_conversion_and_type_semantics(tmp_path: Path) -> None:
    c_file = tmp_path / "int_sem.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "enum Mode { M_A = 1, M_B = 2 };\n"
        "int main(void) {\n"
        "    unsigned int a = 10;\n"
        "    int b = -5;\n"
        "    unsigned int sum = a + b;\n"
        "    int big = 300;\n"
        "    signed char narrow = big;\n"
        "    double d = 3.75;\n"
        "    int truncated = (int)d;\n"
        "    char ch = 'a' + 1;\n"
        "    enum Mode m = M_A;\n"
        "    int m_int = m + 1;\n"
        "    int q = 7 / 2;\n"
        "    int sh = 1 << 3;\n"
        "    printf(\"%u %d %d %c %d %d %d\\n\", sum, (int)narrow, truncated, ch, m_int, q, sh);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    run = _compile_and_run_c(c_file, tmp_path)
    assert run.stdout.strip().startswith("5 ")

    report = ClangParser().parse_file(c_file)
    cats = {ev.category for ev in report.semantic_profile.integer_semantics}
    assert "signed_unsigned_conversion" in cats
    assert "implicit_narrowing" in cats
    assert "explicit_cast" in cats
    assert "integer_division" in cats
    assert "shift_operation" in cats


def test_memory_static_volatile_atomic_and_struct_side_effects(tmp_path: Path) -> None:
    c_file = tmp_path / "state_effects.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "struct Pair { int x; int y; };\n"
        "struct Pair g_pair = {0, 0};\n"
        "void bump_static(volatile int *reg, _Atomic int *atom) {\n"
        "    static int calls = 0;\n"
        "    calls++;\n"
        "    *reg = calls;\n"
        "    *atom = calls;\n"
        "    g_pair.x = calls;\n"
        "}\n"
        "int pure_local(int v) {\n"
        "    struct Pair local_p = {v, v};\n"
        "    local_p.x += 1;\n"
        "    return local_p.x;\n"
        "}\n"
        "int main(void) {\n"
        "    volatile int r = 0;\n"
        "    _Atomic int a = 0;\n"
        "    bump_static(&r, &a);\n"
        "    printf(\"%d %d %d\\n\", (int)r, (int)a, pure_local(4));\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    run = _compile_and_run_c(c_file, tmp_path)
    assert run.stdout.strip() == "1 1 5"

    report = ClangParser().parse_file(c_file)
    sp = report.semantic_profile

    se_bump = next(s for s in sp.side_effects if s.function_name == "bump_static")
    assert se_bump.is_pure is False
    assert "calls" in se_bump.mutates_static_locals
    assert "g_pair" in se_bump.mutates_globals
    assert se_bump.accesses_volatile is True
    assert se_bump.accesses_atomic is True

    se_pure = next(s for s in sp.side_effects if s.function_name == "pure_local")
    assert se_pure.is_pure is True


def test_c_evaluation_order_and_sequencing(tmp_path: Path) -> None:
    c_file = tmp_path / "eval_order.c"
    c_file.write_text(
        "int f1(int *p) { *p += 1; return *p; }\n"
        "int f2(int *p) { *p *= 2; return *p; }\n"
        "int main(void) {\n"
        "    int a = 5;\n"
        "    int b = a++ + 2;\n"
        "    int x = 0;\n"
        "    int y = x++ + x++;\n"
        "    int z = f1(&a) + f2(&a);\n"
        "    return b + y + z;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    notes = report.semantic_profile.evaluation_order_notes
    cats = {n.category for n in notes}
    assert "unsequenced_ub" in cats
    assert "unspecified_order" in cats


def test_recursion_callbacks_and_exit_paths(tmp_path: Path) -> None:
    c_file = tmp_path / "fn_behav.c"
    c_file.write_text(
        "#include <stdlib.h>\n"
        "int fact(int n) {\n"
        "    if (n <= 1) return 1;\n"
        "    return n * fact(n - 1);\n"
        "}\n"
        "int apply_cb(int x, int (*cb)(int)) {\n"
        "    if (x < 0) exit(1);\n"
        "    return cb(x);\n"
        "}\n"
        "int main(void) {\n"
        "    return apply_cb(fact(3), fact) - 720;\n"
        "}\n",
        encoding="utf-8",
    )
    run = _compile_and_run_c(c_file, tmp_path)
    assert run.returncode == 0

    report = ClangParser().parse_file(c_file)
    sp = report.semantic_profile

    se_fact = next(s for s in sp.side_effects if s.function_name == "fact")
    assert se_fact.is_recursive is True

    se_apply = next(s for s in sp.side_effects if s.function_name == "apply_cb")
    assert se_apply.calls_exit_or_abort is True
    assert se_apply.is_pure is False

    cb_edges = [e for e in sp.call_graph if e.caller == "apply_cb" and e.callee == "cb"]
    assert len(cb_edges) == 1
    assert cb_edges[0].is_indirect_call is True
