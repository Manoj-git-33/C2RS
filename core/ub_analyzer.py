"""Static libclang AST undefined-behaviour and input-safety analyzer (+ optional sanitizer)."""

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

import subprocess

logger = logging.getLogger(__name__)


class UBAnalyzer:
    """Detects C undefined-behaviour patterns and potentially unchecked input reads."""

    def analyze_file(
        self, c_file_path: Path, clang_args: Optional[list[str]] = None
    ) -> UBAnalysisReport:
        resolved = c_file_path.resolve()
        index = cindex.Index.create()
        tu = index.parse(
            str(resolved),
            args=self._get_clang_args(clang_args),
            options=cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD,
        )
        return self.analyze_tu(resolved, tu)

    def _get_clang_args(
        self, clang_args: Optional[list[str]] = None
    ) -> list[str]:
        args = list(clang_args or ["-std=c11"])

        if os.name != "nt":
            return args

        gcc = shutil.which("gcc")
        if not gcc:
            return args

        try:
            result = subprocess.run(
                [gcc, "-E", "-v", "-x", "c", "-"],
                input="",
                capture_output=True,
                text=True,
                check=False,
            )

            inside_paths = False

            for line in result.stderr.splitlines():
                line = line.strip()

                if line == "#include <...> search starts here:":
                    inside_paths = True
                    continue

                if line == "End of search list.":
                    break

                if inside_paths and line:
                    path = Path(line)

                    if path.is_dir():
                        args.extend(["-isystem", str(path)])

        except (OSError, subprocess.SubprocessError):
            logger.warning("Could not discover GCC include paths.")

        return args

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

        def input_call_result_is_checked(
            call: cindex.Cursor,
            ancestors: tuple[cindex.Cursor, ...],
            source_text: str,
        ) -> bool:
            """Detect direct checks and simple later checks of stored results.

            Examples accepted:
                if (scanf("%d", &value) != 1) { ... }
                int rc = scanf("%d", &value); if (rc != 1) { ... }
                rc = scanf("%d", &value); if (rc != 1) { ... }

            This is deliberately a small, conservative intra-function check,
            not a full control-flow or data-flow analysis.
            """
            call_start = call.extent.start.offset
            call_end = call.extent.end.offset

            # Case 1: the input call itself appears inside a control condition.
            for ancestor in reversed(ancestors):
                condition = None
                children = list(ancestor.get_children())

                if ancestor.kind in (
                    cindex.CursorKind.IF_STMT,
                    cindex.CursorKind.WHILE_STMT,
                ) and children:
                    condition = children[0]
                elif ancestor.kind == cindex.CursorKind.DO_STMT and children:
                    condition = children[-1]

                if condition is not None:
                    start = condition.extent.start.offset
                    end = condition.extent.end.offset
                    if start <= call_start and call_end <= end:
                        return True

            # Case 2: the result is stored, then referenced by a later if/while.
            result_name = None
            for ancestor in reversed(ancestors):
                if ancestor.kind == cindex.CursorKind.VAR_DECL:
                    result_name = ancestor.spelling
                    break

                if ancestor.kind == cindex.CursorKind.BINARY_OPERATOR:
                    children = list(ancestor.get_children())
                    ancestor_tokens = [t.spelling for t in ancestor.get_tokens()]
                    if len(children) == 2 and self._extract_binary_op(
                        children, ancestor_tokens
                    ) == "=":
                        result_name = children[0].spelling
                        break

            if not result_name:
                return False

            # Limit the search to the containing function so an unrelated check
            # elsewhere in the file cannot make this call appear validated.
            function_end = len(source_text)
            for ancestor in reversed(ancestors):
                if ancestor.kind == cindex.CursorKind.FUNCTION_DECL:
                    function_end = ancestor.extent.end.offset
                    break

            later_source = source_text[call_end:function_end]
            control_condition = re.compile(
                r"\b(?:if|while)\s*\((?:[^()]|\([^()]*\))*\)",
                re.DOTALL,
            )
            for match in control_condition.finditer(later_source):
                if re.search(rf"\b{re.escape(result_name)}\b", match.group(0)):
                    return True

            return False

        def visit(
            node: cindex.Cursor, ancestors: tuple[cindex.Cursor, ...] = ()
        ) -> None:
            kind = node.kind
            # Ignore AST nodes originating from external headers.
            # Only analyze nodes belonging to the original C source file.
            location_file = node.location.file

            if location_file is not None:
                try:
                    node_file = Path(location_file.name).resolve()

                    if os.path.normcase(str(node_file)) != os.path.normcase(str(resolved)):
                        return

                except (OSError, RuntimeError):
                    return
                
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
                    visit(child, ancestors + (node,))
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

            # 7. Input functions whose return value is ignored.
            # A failed conversion can leave one or more destination objects unchanged.
            elif kind == cindex.CursorKind.CALL_EXPR:
                input_functions = {"scanf", "fscanf", "sscanf"}

                # Resolve input function names, including compiler-specific aliases.
                call_candidates = [
                    node.spelling,
                    node.displayname,
                ]

                if node.referenced is not None:
                    call_candidates.append(node.referenced.spelling)

                call_candidates.extend(
                    token.spelling for token in node.get_tokens()
                )

                call_name = ""

                for candidate in call_candidates:
                    candidate = candidate.strip()

                    for input_name in input_functions:
                        if (
                            candidate == input_name
                            or candidate.endswith("_" + input_name)
                        ):
                            call_name = input_name
                            break

                    if call_name:
                        break

                if call_name in input_functions:
                    if not input_call_result_is_checked(node, ancestors, source_text):
                        add_finding(
                            "uninitialized_variables",
                            "medium",
                            line,
                            (
                                f"Return value of `{call_name}` is not checked at the call site; "
                                "if input conversion fails, one or more destination values may "
                                "remain uninitialized."
                            ),
                            (
                                "Check that the number of successfully converted fields matches "
                                "the expected count before reading destination variables."
                            ),
                        )   

            # 8. Uninitialized variable reads (DECL_REF_EXPR not on LHS of '=' or '&')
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
                visit(child, ancestors + (node,))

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
