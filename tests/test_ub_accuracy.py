"""Targeted UB detection accuracy & false-positive-control tests (Stage 3)."""

import subprocess
from pathlib import Path

from core.ub_analyzer import UBAnalyzer


def _compile_gcc(c_file: Path, tmp_path: Path, extra_flags: list[str] | None = None) -> Path:
    exe = tmp_path / (c_file.stem + ".exe")
    cmd = ["gcc", str(c_file), *(extra_flags or []), "-o", str(exe)]
    comp = subprocess.run(cmd, capture_output=True, text=True, check=True)
    assert comp.returncode == 0
    return exe


def test_null_pointer_guarded_vs_unconditional_and_conditional(tmp_path: Path) -> None:
    # 1. Definite NULL deref + conditional NULL deref
    ub_c = tmp_path / "null_ub.c"
    ub_c.write_text(
        "#include <stddef.h>\n"
        "int deref_param(int *q) { return *q; }\n"
        "int main(void) {\n"
        "    int *p = NULL;\n"
        "    int a = *p;\n"
        "    int cond = 1;\n"
        "    int x = 5;\n"
        "    int *cp = &x;\n"
        "    if (cond) { cp = NULL; }\n"
        "    int b = *cp;\n"
        "    int c = deref_param(NULL);\n"
        "    return a + b + c;\n"
        "}\n",
        encoding="utf-8",
    )
    rep = UBAnalyzer().analyze_file(ub_c)
    null_findings = [f for f in rep.findings if f.category == "null_pointers"]
    assert any(f.classification == "DEFINITE_UB" for f in null_findings)
    assert any(f.classification == "POTENTIAL_UB" for f in null_findings)
    assert all(f.file and f.line and f.evidence and f.root_cause for f in null_findings)

    # 2. Safe guarded NULL check must NOT be flagged as DEFINITE_UB
    safe_c = tmp_path / "null_safe.c"
    safe_c.write_text(
        "#include <stddef.h>\n"
        "int main(void) {\n"
        "    int *p = NULL;\n"
        "    if (p != NULL) {\n"
        "        return *p;\n"
        "    }\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    exe = _compile_gcc(safe_c, tmp_path)
    assert subprocess.run([str(exe)], check=False).returncode == 0

    safe_rep = UBAnalyzer().analyze_file(safe_c)
    assert not any(f.category == "null_pointers" for f in safe_rep.findings)


def test_multidimensional_and_dynamic_array_bounds_vs_safe(tmp_path: Path) -> None:
    ub_c = tmp_path / "bounds_ub.c"
    ub_c.write_text(
        "#include <stdlib.h>\n"
        "int main(void) {\n"
        "    int mat[2][3] = {{1, 2, 3}, {4, 5, 6}};\n"
        "    int oob_2d = mat[2][0];\n"
        "    int *dyn = (int *)malloc(4 * sizeof(int));\n"
        "    dyn[4] = 10;\n"
        "    free(dyn);\n"
        "    return oob_2d;\n"
        "}\n",
        encoding="utf-8",
    )
    rep = UBAnalyzer().analyze_file(ub_c)
    arr_findings = [f for f in rep.findings if f.category == "array_access"]
    assert len(arr_findings) >= 2
    assert any("mat" in f.affected_expression or "mat" in f.message for f in arr_findings)
    assert any("dyn" in f.affected_expression or "dyn" in f.message for f in arr_findings)

    safe_c = tmp_path / "bounds_safe.c"
    safe_c.write_text(
        "int main(void) {\n"
        "    int mat[2][3] = {{1, 2, 3}, {4, 5, 6}};\n"
        "    int sum = 0;\n"
        "    for (int i = 0; i < 2; i++) {\n"
        "        for (int j = 0; j < 3; j++) {\n"
        "            sum += mat[i][j];\n"
        "        }\n"
        "    }\n"
        "    return sum - 21;\n"
        "}\n",
        encoding="utf-8",
    )
    exe = _compile_gcc(safe_c, tmp_path)
    assert subprocess.run([str(exe)], check=False).returncode == 0
    safe_rep = UBAnalyzer().analyze_file(safe_c)
    assert not any(f.category == "array_access" for f in safe_rep.findings)


def test_use_after_free_alias_and_interprocedural_vs_safe(tmp_path: Path) -> None:
    ub_c = tmp_path / "uaf_interproc.c"
    ub_c.write_text(
        "#include <stdlib.h>\n"
        "void release_mem(int *p) { free(p); }\n"
        "int main(void) {\n"
        "    int *a = (int *)malloc(sizeof(int));\n"
        "    int *alias = a;\n"
        "    free(a);\n"
        "    int v1 = *alias;\n"
        "    int *b = (int *)malloc(sizeof(int));\n"
        "    release_mem(b);\n"
        "    int v2 = *b;\n"
        "    return v1 + v2;\n"
        "}\n",
        encoding="utf-8",
    )
    rep = UBAnalyzer().analyze_file(ub_c)
    uaf = [f for f in rep.findings if f.category == "use_after_free"]
    assert len(uaf) >= 2
    assert any("alias" in f.message for f in uaf)
    assert any("b" in f.message for f in uaf)

    safe_c = tmp_path / "uaf_safe.c"
    safe_c.write_text(
        "#include <stdlib.h>\n"
        "int main(void) {\n"
        "    int *a = (int *)malloc(sizeof(int));\n"
        "    if (a != NULL) {\n"
        "        *a = 7;\n"
        "        int val = *a;\n"
        "        free(a);\n"
        "        a = NULL;\n"
        "        return val - 7;\n"
        "    }\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    exe = _compile_gcc(safe_c, tmp_path)
    assert subprocess.run([str(exe)], check=False).returncode == 0
    safe_rep = UBAnalyzer().analyze_file(safe_c)
    assert not any(f.category in ("use_after_free", "double_free", "memory_leak") for f in safe_rep.findings)


def test_uninitialized_array_struct_and_conditional_vs_safe(tmp_path: Path) -> None:
    ub_c = tmp_path / "uninit_ub.c"
    ub_c.write_text(
        "struct Pair { int x; int y; };\n"
        "int main(void) {\n"
        "    int arr[3];\n"
        "    int a = arr[0];\n"
        "    struct Pair p;\n"
        "    int b = p.x;\n"
        "    int cond_var;\n"
        "    if (a > 0) { cond_var = 1; }\n"
        "    return a + b + cond_var;\n"
        "}\n",
        encoding="utf-8",
    )
    rep = UBAnalyzer().analyze_file(ub_c)
    uninit = [f for f in rep.findings if f.category == "uninitialized_variables"]
    assert len(uninit) >= 3
    assert any(f.classification == "POTENTIAL_UB" for f in uninit)


def test_unsigned_wraparound_safe_and_negative_left_shift_ub(tmp_path: Path) -> None:
    c_file = tmp_path / "arith_distinction.c"
    c_file.write_text(
        "int main(void) {\n"
        "    unsigned int u = 0xFFFFFFFFu;\n"
        "    unsigned int wrapped = u + 1u;\n"
        "    int neg_shift = (-1) << 2;\n"
        "    int impl_rshift = (-8) >> 1;\n"
        "    return (int)wrapped + neg_shift + impl_rshift;\n"
        "}\n",
        encoding="utf-8",
    )
    rep = UBAnalyzer().analyze_file(c_file)
    # Unsigned wraparound must NOT be flagged as integer_overflow UB
    assert not any(f.category == "integer_overflow" and "u + 1u" in f.affected_expression for f in rep.findings)
    # Negative signed left shift MUST be flagged as DEFINITE_UB
    shifts = [f for f in rep.findings if f.category == "shift_operations"]
    assert any(f.classification == "DEFINITE_UB" for f in shifts)
    assert any(f.classification == "IMPLEMENTATION_DEFINED" for f in shifts)


def test_unsequenced_eval_order_and_strict_aliasing_vs_char_cast(tmp_path: Path) -> None:
    c_file = tmp_path / "eval_alias.c"
    c_file.write_text(
        "int f1(void) { return 1; }\n"
        "int f2(void) { return 2; }\n"
        "int main(void) {\n"
        "    int x = 0;\n"
        "    int y = x++ + x++;\n"
        "    int z = f1() + f2();\n"
        "    int iv = 42;\n"
        "    float *bad_fp = (float *)&iv;\n"
        "    unsigned char *ok_bytes = (unsigned char *)&iv;\n"
        "    return y + z + (int)(*bad_fp) + ok_bytes[0];\n"
        "}\n",
        encoding="utf-8",
    )
    rep = UBAnalyzer().analyze_file(c_file)
    assert any(f.classification == "DEFINITE_UB" and "unsequenced" in f.message.lower() for f in rep.findings)
    assert any(f.classification == "UNSPECIFIED_BEHAVIOUR" for f in rep.findings)
    # (float *)&iv flagged, (unsigned char *)&iv NOT flagged
    alias_findings = [f for f in rep.findings if f.category == "type_conversion" and "aliasing" in f.message.lower()]
    assert len(alias_findings) == 1
    assert "float" in alias_findings[0].message


def test_concurrency_non_atomic_vs_atomic_safe(tmp_path: Path) -> None:
    c_file = tmp_path / "conc_ub.c"
    c_file.write_text(
        "int shared_non_atomic = 0;\n"
        "_Atomic int shared_atomic = 0;\n"
        "void *worker(void *arg) {\n"
        "    shared_non_atomic++;\n"
        "    shared_atomic++;\n"
        "    return arg;\n"
        "}\n"
        "int main(void) {\n"
        "    int tid = 0;\n"
        "    pthread_create(&tid, 0, worker, 0);\n"
        "    return shared_non_atomic + shared_atomic;\n"
        "}\n",
        encoding="utf-8",
    )
    rep = UBAnalyzer().analyze_file(c_file)
    race_findings = [f for f in rep.findings if "race" in f.message.lower() or "non-atomic" in f.message.lower()]
    assert len(race_findings) >= 1
    assert all(f.classification == "POTENTIAL_UB" for f in race_findings)
    assert not any("shared_atomic" in f.affected_expression for f in race_findings)
