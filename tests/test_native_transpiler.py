"""Unit tests for the native Windows libclang AST-to-Rust transpiler."""

from pathlib import Path

from core.native_transpiler import NativeClangTranspiler

BASE_DIR = Path(__file__).resolve().parent.parent


def test_native_transpiler_calculator() -> None:
    transpiler = NativeClangTranspiler()
    result = transpiler.transpile(BASE_DIR / "examples" / "basic" / "calculator.c")

    assert result.success is True
    assert result.rust_code is not None
    assert "pub fn main()" in result.rust_code
    assert "let mut a: i32 = 0;" in result.rust_code
    assert "if b != 0 {" in result.rust_code


def test_native_transpiler_array_and_pointer_examples() -> None:
    transpiler = NativeClangTranspiler()

    arr_res = transpiler.transpile(BASE_DIR / "examples" / "intermediate" / "array_operations.c")
    assert arr_res.success is True
    assert arr_res.rust_code is not None
    assert "pub fn sum_array(" in arr_res.rust_code
    assert "pub fn max_array(" in arr_res.rust_code

    ptr_res = transpiler.transpile(BASE_DIR / "examples" / "advanced" / "pointer_operations.c")
    assert ptr_res.success is True
    assert ptr_res.rust_code is not None
    assert "pub fn swap(mut x: *mut i32, mut y: *mut i32)" in ptr_res.rust_code


def test_native_transpiler_structs_enums_defines(tmp_path: Path) -> None:
    c_file = tmp_path / "demo.c"
    c_file.write_text(
        "#define MAX_ITEMS 10\n"
        "enum Color { RED = 1, BLUE = 2 };\n"
        "struct Point { int x; double y; };\n"
        "int add(int a, int b) { return a + b; }\n"
        "int main() { return 0; }\n",
        encoding="utf-8",
    )

    result = NativeClangTranspiler().transpile(c_file)
    assert result.success is True
    assert result.rust_code is not None
    assert "const MAX_ITEMS: i32 = 10;" in result.rust_code
    assert "pub enum Color" in result.rust_code
    assert "pub struct Point" in result.rust_code
    assert "pub x: i32" in result.rust_code
    assert "pub y: f64" in result.rust_code
    assert "pub fn add(mut a: i32, mut b: i32) -> i32" in result.rust_code


def test_native_transpiler_for_loop_and_switch(tmp_path: Path) -> None:
    c_file = tmp_path / "control_flow.c"
    c_file.write_text(
        "int classify(int x) {\n"
        "    int total = 0;\n"
        "    for (int i = 0; i < x; i++) {\n"
        "        total += i;\n"
        "    }\n"
        "    switch (x) {\n"
        "        case 0:\n"
        "        case 1:\n"
        "            total += 10;\n"
        "            break;\n"
        "        default:\n"
        "            total += 20;\n"
        "            break;\n"
        "    }\n"
        "    return total;\n"
        "}\n",
        encoding="utf-8",
    )

    result = NativeClangTranspiler().transpile(c_file)
    assert result.success is True
    assert result.rust_code is not None
    assert "let mut i: i32 = 0;" in result.rust_code
    assert "while i < x {" in result.rust_code
    assert "i += 1;" in result.rust_code
    assert "match x {" in result.rust_code
    assert "0 | 1 => {" in result.rust_code
    assert "_ => {" in result.rust_code
    assert "/* C for-loop" not in result.rust_code
    assert "/* C switch" not in result.rust_code


def test_native_transpiler_control_flow_edge_cases(tmp_path: Path) -> None:
    c_file = tmp_path / "edge_flow.c"
    c_file.write_text(
        "int complex_flow(int a, int b) {\n"
        "    int total = 0;\n"
        "    if (a < 0) {\n"
        "        return -1;\n"
        "    } else if (a == 0) {\n"
        "        total = 1;\n"
        "    } else {\n"
        "        total = 2;\n"
        "    }\n"
        "    int i = 0, j = 10;\n"
        "    for (i = 0, j = 10; i < j; i++, j--) {\n"
        "        if (i == 2) continue;\n"
        "        total += i;\n"
        "    }\n"
        "    do {\n"
        "        total += 1;\n"
        "    } while (total < 5);\n"
        "    switch (a) {\n"
        "        case 1:\n"
        "            total += 10;\n"
        "        case 2:\n"
        "            switch (b) {\n"
        "                case 0: total += 100; break;\n"
        "                default: total += 200; break;\n"
        "            }\n"
        "            break;\n"
        "        default:\n"
        "            break;\n"
        "    }\n"
        "    return total;\n"
        "}\n",
        encoding="utf-8",
    )

    result = NativeClangTranspiler().transpile(c_file)
    assert result.success is True
    assert result.rust_code is not None
    # else-if flattened
    assert "} else if a == 0 {" in result.rust_code
    # for-loop multi-increment & continue injects increments before continue
    assert "i += 1;" in result.rust_code
    assert "j -= 1;" in result.rust_code
    assert "i += 1;\n                j -= 1;\n                continue;" in result.rust_code
    # do-while
    assert "if !(total < 5) { break; }" in result.rust_code
    # switch fallthrough & nested switch (case 1 cascades into case 2's match b)
    assert "match a {" in result.rust_code
    assert result.rust_code.count("match b {") == 2
