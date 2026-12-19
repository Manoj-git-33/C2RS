"""Targeted accuracy tests for C2RS source code analysis (ClangParser & SemanticAnalyzer)."""

from pathlib import Path

from core.clang_parser import ClangParser
from core.semantic_analyzer import SemanticAnalyzer


def test_pointer_depth_and_typedef_pointers(tmp_path: Path) -> None:
    c_file = tmp_path / "ptr_depth.c"
    c_file.write_text(
        "typedef int *int_ptr;\n"
        "int add(int a, int b) { return a + b; }\n"
        "void f(int *p1, int **p2, int ***p3, int_ptr *tp2, int (*fp)(int, int)) {\n"
        "    *p1 = 1;\n"
        "    **p2 = 2;\n"
        "    ***p3 = 3;\n"
        "    **tp2 = 4;\n"
        "    fp(1, 2);\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    by_name = {v.name: v for v in report.variable_details}

    assert by_name["p1"].is_pointer and by_name["p1"].pointer_depth == 1
    assert by_name["p2"].is_pointer and by_name["p2"].pointer_depth == 2
    assert by_name["p3"].is_pointer and by_name["p3"].pointer_depth == 3
    assert by_name["tp2"].is_pointer and by_name["tp2"].pointer_depth == 2
    assert by_name["fp"].is_pointer and by_name["fp"].pointer_depth == 1
    assert report.memory_profile.max_pointer_depth == 3


def test_pointer_aliasing_reassignment_and_nested_deref(tmp_path: Path) -> None:
    c_file = tmp_path / "alias_redir.c"
    c_file.write_text(
        "void mutate_nested(int **pp, int *arr) {\n"
        "    **pp = 99;\n"
        "    arr[0] = 42;\n"
        "}\n"
        "int main() {\n"
        "    int a = 1, b = 2;\n"
        "    int *p = &a;\n"
        "    p = &b;\n"
        "    *p = 10;\n"
        "    int **pp = &p;\n"
        "    *pp = &a;\n"
        "    **pp = 20;\n"
        "    int buf[2] = {0, 0};\n"
        "    mutate_nested(&p, buf);\n"
        "    return a + b;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    sp = report.semantic_profile

    # mutate_nested should detect both pp (via **pp = 99) and arr (via arr[0] = 42) as mutated
    se_mutate = next(s for s in sp.side_effects if s.function_name == "mutate_nested")
    assert "pp" in se_mutate.mutates_pointer_params
    assert "arr" in se_mutate.mutates_pointer_params
    assert not se_mutate.is_pure

    # main should track p reassignment to b and pp redirection / nested deref mutation
    main_aliases = {a.pointer_var: a for a in sp.pointer_aliases if a.function_name == "main"}
    assert "p" in main_aliases
    assert main_aliases["p"].reassigned is True
    assert "b" in main_aliases["p"].redirection_targets
    assert main_aliases["p"].modified_via_deref is True
    assert main_aliases["pp"].pointer_depth == 2
    assert main_aliases["pp"].modified_via_deref is True


def test_typedef_function_pointer_and_noproto(tmp_path: Path) -> None:
    c_file = tmp_path / "fn_ptr_typedef.c"
    c_file.write_text(
        "typedef int (*Comparator)(int, int);\n"
        "int cmp(int a, int b) { return a - b; }\n"
        "int apply(int x, int y, Comparator fn, int (*raw_cb)()) {\n"
        "    return fn(x, y) + raw_cb();\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    fps = report.type_profile.function_pointers
    assert any("fn" in fp for fp in fps)
    assert any("raw_cb" in fp for fp in fps)


def test_anonymous_typedef_struct_enum_union(tmp_path: Path) -> None:
    c_file = tmp_path / "anon_typedef.c"
    c_file.write_text(
        "typedef struct { int x; int y; } Point;\n"
        "typedef enum { RED = 1, BLUE = 2 } Color;\n"
        "typedef union { int i; float f; } Num;\n"
        "int main() { Point p = {1, 2}; Color c = RED; Num n; n.i = p.x + c; return n.i; }\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    assert "Point" in report.structs
    assert "Color" in report.enums
    assert any(s.name == "Point" and len(s.fields) == 2 for s in report.type_profile.structs)
    assert any(e.name == "Color" and e.constants == {"RED": 1, "BLUE": 2} for e in report.type_profile.enums)
    assert any(u.name == "Num" and u.is_union for u in report.type_profile.unions)


def test_static_extern_atomic_and_volatile_typedef(tmp_path: Path) -> None:
    c_file = tmp_path / "qualifiers_storage.c"
    c_file.write_text(
        "typedef volatile unsigned int vreg32_t;\n"
        "static int g_counter = 0;\n"
        "extern int ext_flag;\n"
        "_Atomic int g_atomic = 0;\n"
        "int tick(vreg32_t *reg) {\n"
        "    static int local_calls = 0;\n"
        "    local_calls++;\n"
        "    g_counter++;\n"
        "    return *reg + local_calls + g_counter + g_atomic;\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    by_name = {v.name: v for v in report.variable_details}

    assert by_name["g_counter"].scope == "global"
    assert by_name["g_counter"].storage_class == "static"
    assert by_name["ext_flag"].storage_class == "extern"
    assert by_name["local_calls"].scope == "local"
    assert by_name["local_calls"].storage_class == "static"
    assert by_name["g_atomic"].is_atomic is True
    assert any("reg" in v for v in report.type_profile.volatile_qualifiers)
    assert any("g_atomic" in a for a in report.type_profile.atomic_qualifiers)
    assert any("static" in r.lower() for r in report.migration_risks)


def test_unsupported_constructs_variadic_vla_asm(tmp_path: Path) -> None:
    c_file = tmp_path / "unsupported.c"
    c_file.write_text(
        "int log_variadic(const char *fmt, ...) {\n"
        "    return fmt[0];\n"
        "}\n"
        "int make_vla(int n) {\n"
        "    int arr[n];\n"
        "    arr[0] = 1;\n"
        "    return arr[0];\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    assert any("variadic" in u.lower() for u in report.unsupported_constructs)
    assert any("vla" in u.lower() or "variable-length" in u.lower() for u in report.unsupported_constructs)
    log_fn = next(f for f in report.function_details if f.name == "log_variadic")
    assert log_fn.is_variadic is True


def test_comments_and_strings_do_not_trigger_false_positives(tmp_path: Path) -> None:
    c_file = tmp_path / "comments_strings.c"
    c_file.write_text(
        "/*\n"
        " * #include \"fake_header.h\"\n"
        " * #define FAKE_MACRO 123\n"
        " * malloc(100); free(p); printf(\"hi\"); rand();\n"
        " */\n"
        "int add(int a, int b) {\n"
        "    const char *msg = \"malloc(10) free(x) printf()\";\n"
        "    return a + b + msg[0];\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    assert "fake_header.h" not in report.dependencies
    assert "FAKE_MACRO" not in report.macros
    assert report.dynamic_memory is False
    assert report.io_operations == []
    assert report.has_nondeterminism is False


def test_early_return_and_ternary_and_file_io(tmp_path: Path) -> None:
    c_file = tmp_path / "cfg_io.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "void check(int x) {\n"
        "    if (x < 0) return;\n"
        "    int y = (x > 10) ? 1 : 0;\n"
        "    (void)y;\n"
        "}\n"
        "void write_buf(FILE *f, const char *buf) {\n"
        "    fwrite(buf, 1, 4, f);\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    sp = report.semantic_profile
    cfg_check = next(c for c in sp.control_flow if c.function_name == "check")
    assert cfg_check.has_early_return is True
    assert cfg_check.branch_count >= 2  # if + ternary

    se_write = next(s for s in sp.side_effects if s.function_name == "write_buf")
    assert se_write.performs_io is True
    assert not se_write.is_pure


def test_integer_types_inside_arrays_and_syntax_error_detection(tmp_path: Path) -> None:
    c_file = tmp_path / "arr_int.c"
    c_file.write_text(
        "int sum(unsigned short arr[4]) {\n"
        "    return arr[0] + arr[1];\n"
        "}\n",
        encoding="utf-8",
    )
    report = ClangParser().parse_file(c_file)
    assert any(not it.signed and it.bit_width == 16 and it.suggested_rust_type == "u16" for it in report.type_profile.integer_types)

    bad_file = tmp_path / "broken.c"
    bad_file.write_text("int main( { return ; ", encoding="utf-8")
    bad_report = ClangParser().parse_file(bad_file)
    assert bad_report.parse_success is False
    assert len(bad_report.parse_diagnostics) > 0
