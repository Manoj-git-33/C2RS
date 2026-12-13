"""Static libclang AST Undefined Behaviour & Integer Overflow analyzer (+ optional sanitizer)."""

from __future__ import annotations

import logging
import os
import re
import shutil
from pathlib import Path
from typing import Optional

from clang import cindex

from core.execution_manager import ExecutionManager
from models.analysis_models import UBAnalysisReport, UBFinding
from models.test_models import TestCase

logger = logging.getLogger(__name__)


class UBAnalyzer:
    """Detects 10 categories of C Undefined Behaviour using libclang AST rules."""

    def analyze_file(
        self, c_file_path: Path, clang_args: Optional[list[str]] = None
    ) -> UBAnalysisReport:
        resolved = c_file_path.resolve()
        index = cindex.Index.create()
        tu = index.parse(
            str(resolved),
            args=clang_args or ["-std=c11"],
            options=cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD,
        )
        return self.analyze_tu(resolved, tu)

    def analyze_tu(self, resolved: Path, tu: cindex.TranslationUnit) -> UBAnalysisReport:
        """Analyze a parsed libclang TranslationUnit for UB patterns."""
        source_text = resolved.read_text(encoding="utf-8", errors="replace")
        findings: list[UBFinding] = []

        # Track per-function state for uninitialized vars, array bounds, freed & null pointers
        array_sizes: dict[str, int] = {}
        uninitialized_vars: set[str] = set()
        null_ptrs: set[str] = set()
        freed_ptrs: set[str] = set()
        assigned_or_taken_addr: set[str] = set()

        def add_finding(
            category: str,
            severity: str,
            line: Optional[int],
            message: str,
            rust_implication: str,
        ) -> None:
            findings.append(
                UBFinding(
                    category=category,  # type: ignore[arg-type]
                    severity=severity,  # type: ignore[arg-type]
                    line=line,
                    message=message,
                    rust_implication=rust_implication,
                )
            )

        def is_signed_int_type(t: cindex.Type) -> bool:
            return t.get_canonical().kind in (
                cindex.TypeKind.INT,
                cindex.TypeKind.LONG,
                cindex.TypeKind.LONGLONG,
                cindex.TypeKind.SHORT,
                cindex.TypeKind.SCHAR,
                cindex.TypeKind.CHAR_S,
            )

        def visit(node: cindex.Cursor) -> None:
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                return

            kind = node.kind
            line = node.location.line if node.location else None
            toks = [t.spelling for t in node.get_tokens()]

            # Reset local tracking per function definition
            if kind == cindex.CursorKind.FUNCTION_DECL and node.is_definition():
                array_sizes.clear()
                uninitialized_vars.clear()
                null_ptrs.clear()
                freed_ptrs.clear()
                assigned_or_taken_addr.clear()
                for child in node.get_children():
                    visit(child)
                return

            # 1. Variable declarations: array sizes, uninitialized scalars, NULL pointers, lossy init
            if kind == cindex.CursorKind.VAR_DECL and node.spelling:
                vname = node.spelling
                ctype = node.type
                if ctype.kind == cindex.TypeKind.CONSTANTARRAY:
                    array_sizes[vname] = ctype.element_count

                init_children = [
                    c for c in node.get_children()
                    if c.kind != cindex.CursorKind.TYPE_REF
                ]
                if not init_children:
                    if ctype.kind != cindex.TypeKind.CONSTANTARRAY:
                        uninitialized_vars.add(vname)
                else:
                    init_expr = " ".join(t.spelling for t in init_children[-1].get_tokens())
                    if "NULL" in init_expr or re.fullmatch(r"0", init_expr.strip()):
                        if ctype.kind == cindex.TypeKind.POINTER:
                            null_ptrs.add(vname)
                    if is_signed_int_type(ctype) and init_children[-1].type.kind in (
                        cindex.TypeKind.FLOAT,
                        cindex.TypeKind.DOUBLE,
                        cindex.TypeKind.LONGDOUBLE,
                    ):
                        add_finding(
                            "type_conversion",
                            "medium",
                            line,
                            f"Lossy float-to-integer initialization for `{vname}`.",
                            "Rust requires explicit `as i32` casting; fractional data is truncated.",
                        )

            # 2. Explicit casts (lossy narrowing / float->int / signed->unsigned)
            elif kind == cindex.CursorKind.CSTYLE_CAST_EXPR:
                children = list(node.get_children())
                if children:
                    src_t = children[-1].type.get_canonical()
                    dst_t = node.type.get_canonical()
                    if src_t.kind in (cindex.TypeKind.DOUBLE, cindex.TypeKind.FLOAT) and is_signed_int_type(dst_t):
                        add_finding(
                            "type_conversion",
                            "medium",
                            line,
                            f"Lossy cast from `{src_t.spelling}` to `{dst_t.spelling}`.",
                            "Use explicit `as` cast in Rust with range awareness.",
                        )
                    elif src_t.kind in (cindex.TypeKind.LONGLONG, cindex.TypeKind.ULONGLONG) and dst_t.kind in (
                        cindex.TypeKind.INT,
                        cindex.TypeKind.UINT,
                        cindex.TypeKind.SHORT,
                    ):
                        add_finding(
                            "type_conversion",
                            "medium",
                            line,
                            f"Narrowing integer cast from `{src_t.spelling}` to `{dst_t.spelling}`.",
                            "Use `try_into()` or explicit `as` in Rust.",
                        )

            # 3. Array out-of-bounds access
            elif kind == cindex.CursorKind.ARRAY_SUBSCRIPT_EXPR:
                children = list(node.get_children())
                if len(children) == 2:
                    arr_toks = [t.spelling for t in children[0].get_tokens()]
                    idx_toks = [t.spelling for t in children[1].get_tokens()]
                    if arr_toks and idx_toks:
                        arr_name = arr_toks[-1]
                        idx_str = "".join(idx_toks)
                        if arr_name in array_sizes and re.fullmatch(r"-?\d+", idx_str):
                            idx_val = int(idx_str)
                            if idx_val < 0 or idx_val >= array_sizes[arr_name]:
                                add_finding(
                                    "array_access",
                                    "high",
                                    line,
                                    f"Out-of-bounds array access `{arr_name}[{idx_val}]` (size {array_sizes[arr_name]}).",
                                    "Rust panics on out-of-bounds indexing; fix bounds or use `.get()`.",
                                )

            # 4. Binary operators: signed overflow, division by zero, shifts, assignment, pointer arithmetic
            elif kind == cindex.CursorKind.BINARY_OPERATOR:
                children = list(node.get_children())
                op = self._extract_binary_op(children, toks)
                if len(children) == 2:
                    lhs, rhs = children[0], children[1]
                    lhs_toks = [t.spelling for t in lhs.get_tokens()]
                    rhs_toks = [t.spelling for t in rhs.get_tokens()]
                    rhs_str = "".join(rhs_toks)

                    if op == "=" and lhs_toks:
                        lhs_name = lhs_toks[0]
                        uninitialized_vars.discard(lhs_name)
                        assigned_or_taken_addr.add(lhs_name)
                        if "NULL" in rhs_str or rhs_str == "0":
                            if lhs.type.kind == cindex.TypeKind.POINTER:
                                null_ptrs.add(lhs_name)
                        else:
                            null_ptrs.discard(lhs_name)
                            freed_ptrs.discard(lhs_name)

                    elif op in ("+", "-", "*") and is_signed_int_type(node.type):
                        expr_str = " ".join(toks)
                        sev = "high" if ("INT_MAX" in expr_str or "INT_MIN" in expr_str) else "low"
                        add_finding(
                            "integer_overflow",
                            sev,
                            line,
                            f"Signed integer `{op}` operation `{expr_str[:50]}` may overflow (UB in C).",
                            "Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed.",
                        )

                    elif op in ("/", "%"):
                        if rhs_str == "0":
                            add_finding(
                                "division",
                                "high",
                                line,
                                f"Division/modulo by zero (`{ ' '.join(toks)[:50] }`).",
                                "Division by zero is UB in C and panics in Rust; add a zero check.",
                            )

                    elif op in ("<<", ">>"):
                        if re.fullmatch(r"-?\d+", rhs_str):
                            shift_val = int(rhs_str)
                            if shift_val < 0 or shift_val >= 32:
                                add_finding(
                                    "shift_operations",
                                    "high",
                                    line,
                                    f"Invalid shift count `{shift_val}` in `{' '.join(toks)[:50]}`.",
                                    "Use checked/masked shifts (`wrapping_shl`/`checked_shl`) in Rust.",
                                )
                        elif is_signed_int_type(lhs.type):
                            add_finding(
                                "shift_operations",
                                "medium",
                                line,
                                f"Shift on signed integer `{' '.join(toks)[:50]}`.",
                                "Verify shift count bounds (`0..width`) in Rust.",
                            )

                    if node.type.kind == cindex.TypeKind.POINTER and op in ("+", "-"):
                        add_finding(
                            "invalid_pointer_arithmetic",
                            "medium",
                            line,
                            f"Pointer arithmetic `{' '.join(toks)[:50]}`.",
                            "Replace pointer arithmetic with safe Rust slice indexing.",
                        )

            # 5. Unary operators: deref (null/use-after-free), address-of (init), pointer ++/--
            elif kind == cindex.CursorKind.UNARY_OPERATOR and toks:
                if toks[0] == "&" and len(toks) >= 2:
                    uninitialized_vars.discard(toks[1])
                    assigned_or_taken_addr.add(toks[1])
                elif toks[0] == "*" and len(toks) >= 2:
                    ptr_name = toks[1]
                    if ptr_name in freed_ptrs:
                        add_finding(
                            "use_after_free",
                            "high",
                            line,
                            f"Potential use-after-free dereferencing `{ptr_name}` after `free()`.",
                            "Rust ownership prevents use-after-free at compile time.",
                        )
                    elif ptr_name in null_ptrs:
                        add_finding(
                            "null_pointers",
                            "high",
                            line,
                            f"Potential NULL pointer dereference of `{ptr_name}`.",
                            "Use `Option<T>` / `Option<&T>` in Rust.",
                        )
                elif toks[0] in ("++", "--") or (len(toks) > 1 and toks[-1] in ("++", "--")):
                    if node.type.kind == cindex.TypeKind.POINTER:
                        add_finding(
                            "invalid_pointer_arithmetic",
                            "medium",
                            line,
                            f"Pointer increment/decrement `{' '.join(toks)}`.",
                            "Replace with safe Rust slice iteration.",
                        )

            # 6. free() calls -> double-free & mark freed_ptrs
            elif kind == cindex.CursorKind.CALL_EXPR and node.spelling == "free":
                args = list(node.get_arguments())
                if args:
                    arg_toks = [t.spelling for t in args[0].get_tokens()]
                    if arg_toks:
                        ptr_name = arg_toks[-1]
                        if ptr_name in freed_ptrs:
                            add_finding(
                                "double_free",
                                "high",
                                line,
                                f"Potential double free of `{ptr_name}`.",
                                "Rust automatic Drop prevents double free.",
                            )
                        freed_ptrs.add(ptr_name)

            # 7. Uninitialized variable reads (DECL_REF_EXPR not on LHS of '=' or '&')
            elif kind == cindex.CursorKind.DECL_REF_EXPR and node.spelling in uninitialized_vars:
                if node.spelling not in assigned_or_taken_addr:
                    add_finding(
                        "uninitialized_variables",
                        "high",
                        line,
                        f"Variable `{node.spelling}` may be used before initialization.",
                        "Rust requires explicit initialization before use.",
                    )
                    uninitialized_vars.discard(node.spelling)  # report once per var

            for child in node.get_children():
                visit(child)

        visit(tu.cursor)

        # Fallback checks for INT_MAX + 1 / INT_MIN - 1 when limits.h is missing on Windows libclang
        if re.search(r"\bINT_MAX\b\s*\+", source_text) and not any(
            f.category == "integer_overflow" and f.severity == "high" for f in findings
        ):
            add_finding(
                "integer_overflow",
                "high",
                None,
                "Expression involving `INT_MAX + ...` causes signed integer overflow (UB in C).",
                "Use `wrapping_add` / `checked_add` in Rust depending on intended behavior.",
            )

        categories = sorted({f.category for f in findings})
        has_critical = any(f.severity == "high" for f in findings)
        return UBAnalysisReport(
            findings=findings,
            categories_flagged=categories,
            has_critical_ub=has_critical,
        )

    @staticmethod
    def _extract_binary_op(children: list[cindex.Cursor], toks: list[str]) -> str:
        if len(children) != 2:
            return ""
        lhs_len = len(list(children[0].get_tokens()))
        if 0 <= lhs_len < len(toks):
            return toks[lhs_len]
        return ""

    @staticmethod
    def run_gcc_sanitizer_check(
        c_file_path: Path,
        test_cases: list[TestCase],
        execution_manager: ExecutionManager,
        workdir: Path,
        gcc_path: str = "gcc",
    ) -> list[str]:
        """Attempt GCC UBSan/ASan runtime check when supported by the host GCC."""
        if not shutil.which(gcc_path):
            return []
        san_dir = workdir / "ubsan_check"
        san_dir.mkdir(parents=True, exist_ok=True)
        local_c = san_dir / c_file_path.name
        shutil.copy2(c_file_path, local_c)
        ext = ".exe" if os.name == "nt" else ""
        san_bin = san_dir / f"san_bin{ext}"

        comp = execution_manager.run_command(
            cmd=[gcc_path, "-fsanitize=undefined", str(local_c), "-o", str(san_bin)],
            cwd=san_dir,
            timeout_seconds=20,
        )
        if not (comp.executed and comp.exit_code == 0 and san_bin.exists()):
            return ["GCC sanitizer (-fsanitize=undefined) not supported on this toolchain; static UB rules used."]

        notes: list[str] = []
        for tc in test_cases:
            out = execution_manager.run_command(
                cmd=[str(san_bin), *tc.args],
                cwd=san_dir,
                stdin_data=tc.stdin_data,
            )
            if "runtime error:" in out.stderr:
                notes.append(f"[{tc.name}] UBSan: {out.stderr.strip().splitlines()[0]}")
        return notes
