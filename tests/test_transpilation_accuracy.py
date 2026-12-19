"""Targeted accuracy tests for C2Rust & NativeClang baseline transpilation (Stage 5)."""

from pathlib import Path

from core.c2rust_transpiler import C2RustResult, C2RustTranspiler
from core.native_transpiler import NativeClangTranspiler


def test_c2rust_result_has_report_metadata_and_validation() -> None:
    c_src = (
        "struct Pair { int x; int y; };\n"
        "enum Mode { M0 = 0 };\n"
        "int add(int a, int b) { return a + b; }\n"
    )
    # Empty Rust output must fail validation even if process exited 0
    empty_val = C2RustTranspiler.validate_rust_baseline(
        rust_code="",
        expected_functions=["add"],
        expected_structs=["Pair"],
        expected_enums=["Mode"],
    )
    assert empty_val["valid"] is False
    assert "add" in empty_val["missing_functions"]

    # Complete Rust output passes validation
    ok_rust = (
        "#[repr(C)]\npub struct Pair { pub x: i32, pub y: i32 }\n"
        "#[repr(C)]\npub enum Mode { M0 = 0 }\n"
        "pub unsafe extern \"C\" fn add(a: i32, b: i32) -> i32 { a + b }\n"
    )
    ok_val = C2RustTranspiler.validate_rust_baseline(
        rust_code=ok_rust,
        expected_functions=["add"],
        expected_structs=["Pair"],
        expected_enums=["Mode"],
    )
    assert ok_val["valid"] is True
    assert ok_val["missing_functions"] == []
    assert ok_val["unsafe_count"] == 1


def test_c2rust_input_preparation_copies_headers_and_builds_compile_commands(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "helper.h").write_text("int helper(int x);\n", encoding="utf-8")
    c_file = proj / "main.c"
    c_file.write_text('#include "helper.h"\nint helper(int x) { return x + 1; }\nint main() { return helper(1); }\n', encoding="utf-8")

    workdir = tmp_path / "work"
    prep_dir, cc_path, missing_deps = C2RustTranspiler.prepare_transpile_inputs(
        c_files=[c_file],
        workdir=workdir,
        include_dirs=[proj],
        defines=["USE_HELPER=1"],
        c_standard="c11",
    )
    assert (prep_dir / "helper.h").exists()
    assert (prep_dir / "main.c").exists()
    assert cc_path.exists()
    cc_text = cc_path.read_text(encoding="utf-8")
    assert "USE_HELPER=1" in cc_text
    assert "-std=c11" in cc_text
    assert missing_deps == []


def test_c2rust_missing_binary_records_failure_stage_and_config(tmp_path: Path) -> None:
    c_file = tmp_path / "sample.c"
    c_file.write_text("int main() { return 0; }\n", encoding="utf-8")

    res = C2RustTranspiler(c2rust_path="nonexistent_c2rust_bin", use_wsl=False).transpile(c_file, workdir=tmp_path)
    assert res.success is False
    assert res.failure_stage == "execution"
    assert res.engine_used == "c2rust"
    assert res.compilation_config


def test_native_transpiler_emits_repr_c_unions_typedefs_and_metadata(tmp_path: Path) -> None:
    c_file = tmp_path / "abi_types.c"
    c_file.write_text(
        "typedef unsigned int u32_t;\n"
        "struct Reg { u32_t val; };\n"
        "union Data { int i; float f; };\n"
        "int main() { struct Reg r = {1}; union Data d; d.i = (int)r.val; return d.i; }\n",
        encoding="utf-8",
    )
    res = NativeClangTranspiler().transpile(c_file)
    assert res.success is True
    assert res.engine_used == "native-libclang"
    assert res.rust_code is not None
    assert "#[repr(C)]" in res.rust_code
    assert "pub type u32_t = u32;" in res.rust_code
    assert "pub union Data" in res.rust_code
    assert "main" in res.preserved_functions


def test_fallback_contract_preserves_original_c2rust_error() -> None:
    c2_fail = C2RustResult(success=False, engine_used="c2rust", failure_stage="execution", error_message="c2rust missing")
    native_ok = C2RustResult(success=True, engine_used="native-libclang", rust_code="pub fn main() -> i32 { 0 }")
    merged = C2RustTranspiler.apply_fallback_metadata(c2_fail, native_ok)
    assert merged.success is True
    assert merged.engine_used == "native-libclang"
    assert merged.fallback_used is True
    assert merged.original_c2rust_error == "c2rust missing"
