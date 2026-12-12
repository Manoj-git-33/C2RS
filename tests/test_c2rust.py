"""Unit tests for hybrid C2RustTranspiler integration."""

from pathlib import Path

from core.c2rust_transpiler import C2RustTranspiler


def test_to_wsl_path_conversion() -> None:
    win = r"C:\Users\manoj\OneDrive\Documents\c2rust-master\target\release\c2rust"
    assert (
        C2RustTranspiler.to_wsl_path(win)
        == "/mnt/c/Users/manoj/OneDrive/Documents/c2rust-master/target/release/c2rust"
    )


def test_count_unsafe_occurrences() -> None:
    sample = "unsafe fn foo() { unsafe { let x = 1; } }\nfn safe_bar() {}"
    assert C2RustTranspiler.count_unsafe(sample) == 2


def test_c2rust_missing_binary_fails_gracefully(tmp_path: Path) -> None:
    c_file = tmp_path / "sample.c"
    c_file.write_text("int main() { return 0; }\n", encoding="utf-8")

    transpiler = C2RustTranspiler(c2rust_path="nonexistent_c2rust_bin", use_wsl=False)
    result = transpiler.transpile(c_file, workdir=tmp_path)
    assert result.success is False
    assert result.error_message
