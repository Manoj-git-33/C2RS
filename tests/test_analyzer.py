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
