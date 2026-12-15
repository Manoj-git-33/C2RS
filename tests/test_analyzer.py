"""Unit tests for Phase 2: ClangParser and AnalyzerAgent."""

from pathlib import Path

from agents.analyzer import AnalyzerAgent
from core.clang_parser import ClangParser

BASE_DIR = Path(__file__).resolve().parent.parent


def test_clang_parser_calculator() -> None:
    parser = ClangParser()
    report = parser.parse_file(BASE_DIR / "examples" / "basic" / "calculator.c")

    assert report.file == "calculator.c"
    assert "main" in report.functions
    assert "a" in report.variables
    assert "b" in report.variables
    assert "int" in report.data_types
    assert "stdio.h" in report.dependencies
    assert "conditionals" in report.constructs
    assert "io" in report.constructs
    assert report.pointers is False
    assert report.dynamic_memory is False
    assert report.complexity == "basic"


def test_clang_parser_pointer_operations() -> None:
    parser = ClangParser()
    report = parser.parse_file(BASE_DIR / "examples" / "advanced" / "pointer_operations.c")

    assert report.file == "pointer_operations.c"
    assert "swap" in report.functions
    assert "main" in report.functions
    assert report.pointers is True
    assert report.dynamic_memory is True
    assert report.complexity == "advanced"


def test_analyzer_agent_without_llm() -> None:
    agent = AnalyzerAgent(llm_client=None)
    report = agent.analyze(BASE_DIR / "examples" / "intermediate" / "array_operations.c")

    assert "sum_array" in report.functions
    assert "max_array" in report.functions
    assert "loops" in report.constructs
    assert report.program_summary


def test_memory_safety_profile_calculator_vs_dynamic_memory(tmp_path: Path) -> None:
    parser = ClangParser()

    calc_report = parser.parse_file(BASE_DIR / "examples" / "basic" / "calculator.c")
    assert calc_report.memory_profile.pointer_usage is False
    assert calc_report.memory_profile.dynamic_allocation is False
    assert calc_report.memory_profile.ownership_complexity == "low"
    assert calc_report.memory_profile.unsafe_rust_potentially_required is False
    assert calc_report.memory_profile.migration_risk_level == "low"

    dyn_file = tmp_path / "dyn_mem.c"
    dyn_file.write_text(
        "#include <stdlib.h>\n"
        "int main() {\n"
        "    int *ptr = (int *)malloc(sizeof(int));\n"
        "    *ptr = 100;\n"
        "    free(ptr);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    dyn_report = parser.parse_file(dyn_file)
    mp = dyn_report.memory_profile
    assert mp.pointer_usage is True
    assert any("ptr" in decl for decl in mp.pointer_declarations)
    assert mp.pointer_dereference_count >= 1
    assert mp.dynamic_allocation is True
    assert "malloc" in mp.allocation_functions
    assert mp.allocation_count == 1
    assert mp.memory_deallocation is True
    assert mp.deallocation_count == 1
    assert mp.ownership_complexity == "high"
    assert mp.unsafe_rust_potentially_required is True
    assert mp.migration_risk_level == "high"
    assert len(mp.memory_safety_risks) >= 1


def test_advanced_type_and_data_structure_analysis(tmp_path: Path) -> None:
    c_file = tmp_path / "hardware_types.c"
    c_file.write_text(
        "typedef unsigned int reg32_t;\n"
        "enum Mode { MODE_OFF = 0, MODE_ON = 1 };\n"
        "struct RegisterBlock {\n"
        "    volatile reg32_t ctrl;\n"
        "    const int id;\n"
        "};\n"
        "union Packet { int raw; float f; };\n"
        "int add(int a, int b) { return a + b; }\n"
        "int main() {\n"
        "    int matrix[2][3];\n"
        "    volatile reg32_t status = 0;\n"
        "    const int limit = 10;\n"
        "    int (*cb)(int, int) = add;\n"
        "    return cb(matrix[0][0], (int)status + limit);\n"
        "}\n",
        encoding="utf-8",
    )

    report = ClangParser().parse_file(c_file)
    tp = report.type_profile

    assert any(t.alias == "reg32_t" and "unsigned int" in t.underlying_type for t in tp.typedefs)
    assert any(e.name == "Mode" and e.constants == {"MODE_OFF": 0, "MODE_ON": 1} for e in tp.enums)
    assert any(s.name == "RegisterBlock" and len(s.fields) == 2 for s in tp.structs)
    assert any(u.name == "Packet" and u.is_union for u in tp.unions)
    assert any(a.name == "matrix" and a.is_multidimensional and a.dimensions == [2, 3] for a in tp.arrays)
    assert any("cb" in fp for fp in tp.function_pointers)
    assert any("status" in v for v in tp.volatile_qualifiers)
    assert any("limit" in c for c in tp.const_qualifiers)
    assert any(it.bit_width == 32 and not it.signed and it.suggested_rust_type == "u32" for it in tp.integer_types)


def test_semantic_cfg_dataflow_alias_side_effects_and_call_graph(tmp_path: Path) -> None:
    c_file = tmp_path / "semantic_demo.c"
    c_file.write_text(
        "int g_total = 0;\n"
        "int pure_add(int a, int b) { return a + b; }\n"
        "void bump(int *target, int delta) {\n"
        "    *target += delta;\n"
        "    g_total += delta;\n"
        "}\n"
        "int main() {\n"
        "    int x = 10;\n"
        "    int *p = &x;\n"
        "    *p = 20;\n"
        "    for (int i = 0; i < 3; i++) {\n"
        "        bump(&x, pure_add(i, 1));\n"
        "    }\n"
        "    return x;\n"
        "}\n",
        encoding="utf-8",
    )

    report = ClangParser().parse_file(c_file)
    sp = report.semantic_profile

    # Side effects: pure_add is pure; bump mutates pointer param `target` and global `g_total`
    se_map = {se.function_name: se for se in sp.side_effects}
    assert se_map["pure_add"].is_pure is True
    assert se_map["bump"].is_pure is False
    assert "target" in se_map["bump"].mutates_pointer_params
    assert "g_total" in se_map["bump"].mutates_globals

    # Pointer alias: `p` points to `x` and is modified via dereference
    assert any(a.pointer_var == "p" and a.points_to == "x" and a.modified_via_deref for a in sp.pointer_aliases)

    # Control flow: main has loop_count >= 1 and cyclomatic_complexity >= 2
    cfg_map = {c.function_name: c for c in sp.control_flow}
    assert cfg_map["main"].loop_count == 1
    assert cfg_map["main"].cyclomatic_complexity >= 2

    # Data flow & call graph
    assert any(e.target == "x" for e in sp.data_flow_edges)
    assert any(c.caller == "main" and c.callee == "bump" and c.passes_pointer_or_addr for c in sp.call_graph)
    assert any(c.caller == "main" and c.callee == "pure_add" and not c.passes_pointer_or_addr for c in sp.call_graph)

    # Verify global, local, and parameter scopes are all captured
    scopes = {v.name: v.scope for v in report.variable_details}
    assert scopes["g_total"] == "global"
    assert scopes["target"] == "parameter"
    assert scopes["x"] == "local"


def test_platform_abi_long_bitfield_void_ptr_and_float_extraction(tmp_path: Path) -> None:
    c_file = tmp_path / "abi_types.c"
    c_file.write_text(
        "struct Flags { unsigned int mode : 3; unsigned int active : 1; };\n"
        "int main() {\n"
        "    long count = 100L;\n"
        "    unsigned int big = 4000000000U;\n"
        "    float f = 10.5f;\n"
        "    double d = 20.5;\n"
        "    char ch = 'A';\n"
        "    char text[] = \"Hello\";\n"
        "    void *raw = &count;\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )

    win_report = ClangParser(["-std=c11", "--target=x86_64-pc-windows-msvc"]).parse_file(c_file)
    assert win_report.type_profile.target_info.data_model == "LLP64"
    assert win_report.type_profile.target_info.long_bits == 32
    win_ints = {t.c_type: t for t in win_report.type_profile.integer_types}
    assert win_ints["long"].suggested_rust_type == "i32"
    assert win_ints["unsigned int"].suggested_rust_type == "u32"

    linux_report = ClangParser(["-std=c11", "--target=x86_64-pc-linux-gnu"]).parse_file(c_file)
    assert linux_report.type_profile.target_info.data_model == "LP64"
    assert linux_report.type_profile.target_info.long_bits == 64
    linux_ints = {t.c_type: t for t in linux_report.type_profile.integer_types}
    assert linux_ints["long"].suggested_rust_type == "i64"

    assert len(win_report.type_profile.void_pointers) == 1
    assert len(win_report.type_profile.float_types) == 2
    assert len(win_report.type_profile.char_strings) == 1
    flags_struct = next(s for s in win_report.type_profile.structs if s.name == "Flags")
    assert flags_struct.fields[0].is_bitfield is True
    assert flags_struct.fields[0].bitfield_width == 3
