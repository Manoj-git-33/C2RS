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
        uninitialized_ptrs: set[str] = set()
        null_ptrs: set[str] = set()
        freed_ptrs: set[str] = set()
        assigned_or_taken_addr: set[str] = set()
        local_vars: set[str] = set()
        local_addr_ptrs: dict[str, str] = {}
        const_int_values: dict[str, int] = {}
        guarded_nonzero_vars: set[str] = set()
        loop_upper_bounds: dict[str, tuple[str, int]] = {}
        condition_stack: list[str] = []
        alloc_free_counts = [0, 0]  # [alloc_count, free_count] per function

        def eval_const_int(expr: str) -> Optional[int]:
            s = expr.strip()
            if s == "INT_MAX":
                return 2147483647
            if s == "INT_MIN":
                return -2147483648
            if re.fullmatch(r"-?\d+", s):
                return int(s)
            if s in const_int_values:
                return const_int_values[s]
            return None

        def add_finding(
            category: str,
            severity: str,
            line: Optional[int],
            message: str,
            rust_implication: str,
            certainty: str = "potential",
        ) -> None:
            cond_ctx = " -> ".join(condition_stack) if condition_stack else None
            findings.append(
                UBFinding(
                    category=category,  # type: ignore[arg-type]
                    severity=severity,  # type: ignore[arg-type]
                    certainty=certainty,  # type: ignore[arg-type]
                    condition_context=cond_ctx,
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
                uninitialized_ptrs.clear()
                null_ptrs.clear()
                freed_ptrs.clear()
                assigned_or_taken_addr.clear()
                local_vars.clear()
                local_addr_ptrs.clear()
                const_int_values.clear()
                guarded_nonzero_vars.clear()
                loop_upper_bounds.clear()
                condition_stack.clear()
                alloc_free_counts[0] = 0
                alloc_free_counts[1] = 0
                for child in node.get_children():
                    visit(child)
                if alloc_free_counts[0] > alloc_free_counts[1]:
                    add_finding(
                        "memory_leak",
                        "medium",
                        line,
                        f"Potential memory leak in `{node.spelling}()`: {alloc_free_counts[0]} allocation(s) vs {alloc_free_counts[1]} free() call(s).",
                        "Replace manual malloc/calloc/realloc with Rust RAII (`Box<T>`/`Vec<T>`) so memory is automatically dropped.",
                        certainty="potential",
                    )
                return

            # Control-flow context tracking (if/else/for/while)
            if kind == cindex.CursorKind.IF_STMT:
                children = list(node.get_children())
                if len(children) >= 2:
                    cond_str = " ".join(t.spelling for t in children[0].get_tokens())[:60]
                    visit(children[0])
                    condition_stack.append(f"if ({cond_str})")
                    visit(children[1])
                    condition_stack.pop()
                    if len(children) >= 3:
                        condition_stack.append(f"else (not ({cond_str}))")
                        for extra in children[2:]:
                            visit(extra)
                        condition_stack.pop()
                    # Early-return zero guard: `if (x == 0) { return ...; }` proves x != 0 afterwards
                    eq_zero = re.search(r"\b([A-Za-z_]\w*)\s*==\s*0\b", cond_str)
                    if eq_zero and any(c.kind == cindex.CursorKind.RETURN_STMT for c in children[1].walk_preorder()):
                        gvar = eq_zero.group(1)
                        const_int_values.pop(gvar, None)
                        guarded_nonzero_vars.add(gvar)
                    return

            if kind == cindex.CursorKind.FOR_STMT:
                children = list(node.get_children())
                for_toks = " ".join(toks)
                bound_match = re.search(r"\b([A-Za-z_]\w*)\s*(<=|<)\s*(\d+)\b", for_toks)
                added_var: Optional[str] = None
                if bound_match:
                    added_var = bound_match.group(1)
                    loop_upper_bounds[added_var] = (bound_match.group(2), int(bound_match.group(3)))
                cond_preview = bound_match.group(0) if bound_match else for_toks[:50]
                condition_stack.append(f"for ({cond_preview})")
                for child in children:
                    visit(child)
                condition_stack.pop()
                if added_var:
                    loop_upper_bounds.pop(added_var, None)
                return

            # 1. Variable declarations: array sizes, uninitialized scalars/ptrs, NULL pointers, const ints, lossy init
            if kind == cindex.CursorKind.VAR_DECL and node.spelling:
                vname = node.spelling
                ctype = node.type
                local_vars.add(vname)
                if ctype.kind == cindex.TypeKind.CONSTANTARRAY:
                    array_sizes[vname] = ctype.element_count

                init_children = [
                    c for c in node.get_children()
                    if c.kind != cindex.CursorKind.TYPE_REF
                ]
                if not init_children:
                    if ctype.kind != cindex.TypeKind.CONSTANTARRAY:
                        uninitialized_vars.add(vname)
                    if ctype.kind == cindex.TypeKind.POINTER:
                        uninitialized_ptrs.add(vname)
                else:
                    init_expr = " ".join(t.spelling for t in init_children[-1].get_tokens())
                    if "NULL" in init_expr or re.fullmatch(r"0", init_expr.strip()):
                        if ctype.kind == cindex.TypeKind.POINTER:
                            null_ptrs.add(vname)
                    if is_signed_int_type(ctype) and not condition_stack:
                        cval = eval_const_int("".join(t.spelling for t in init_children[-1].get_tokens()))
                        if cval is not None:
                            const_int_values[vname] = cval
                    addr_match = re.search(r"&\s*([A-Za-z_]\w*)", init_expr)
                    if addr_match and ctype.kind == cindex.TypeKind.POINTER:
                        target_var = addr_match.group(1)
                        if target_var in local_vars:
                            local_addr_ptrs[vname] = target_var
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

            # 3. Unified memory-boundary check (constant index, tracked var, and loop upper bounds)
            elif kind == cindex.CursorKind.ARRAY_SUBSCRIPT_EXPR:
                children = list(node.get_children())
                if len(children) == 2:
                    arr_toks = [t.spelling for t in children[0].get_tokens()]
                    idx_toks = [t.spelling for t in children[1].get_tokens()]
                    if arr_toks and idx_toks:
                        arr_name = arr_toks[-1]
                        idx_str = "".join(idx_toks)
                        if arr_name in array_sizes:
                            arr_sz = array_sizes[arr_name]
                            idx_val = eval_const_int(idx_str)
                            if idx_val is not None and (idx_val < 0 or idx_val >= arr_sz):
                                add_finding(
                                    "array_access",
                                    "high",
                                    line,
                                    f"Out-of-bounds array access `{arr_name}[{idx_str}]` (index {idx_val}, size {arr_sz}).",
                                    "Rust panics on out-of-bounds indexing; fix bounds or use `.get()`.",
                                    certainty="definite",
                                )
                            elif idx_str in loop_upper_bounds:
                                bound_op, bound_val = loop_upper_bounds[idx_str]
                                max_idx = bound_val if bound_op == "<=" else bound_val - 1
                                if max_idx >= arr_sz:
                                    add_finding(
                                        "array_access",
                                        "high",
                                        line,
                                        f"Buffer overflow in loop: `{arr_name}[{idx_str}]` reaches index {max_idx} (array size {arr_sz}).",
                                        "Fix loop condition (`< len`) or use Rust slice iteration / `.get_mut()`.",
                                        certainty="definite",
                                    )

            # 4. Binary operators: signed overflow/underflow, division by zero, shifts, assignment, pointer arithmetic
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
                        uninitialized_ptrs.discard(lhs_name)
                        assigned_or_taken_addr.add(lhs_name)
                        if "NULL" in rhs_str or rhs_str == "0":
                            if lhs.type.kind == cindex.TypeKind.POINTER:
                                null_ptrs.add(lhs_name)
                        else:
                            null_ptrs.discard(lhs_name)
                            freed_ptrs.discard(lhs_name)
                        if not condition_stack and is_signed_int_type(lhs.type):
                            cval = eval_const_int(rhs_str)
                            if cval is not None:
                                const_int_values[lhs_name] = cval
                            else:
                                const_int_values.pop(lhs_name, None)
                        else:
                            const_int_values.pop(lhs_name, None)

                    elif op in ("+", "-", "*") and is_signed_int_type(node.type):
                        expr_str = " ".join(toks)
                        lval = eval_const_int("".join(lhs_toks))
                        rval = eval_const_int(rhs_str)
                        definite_ovf = False
                        if lval is not None and rval is not None:
                            res = lval + rval if op == "+" else (lval - rval if op == "-" else lval * rval)
                            if res > 2147483647 or res < -2147483648:
                                definite_ovf = True
                        if definite_ovf or "INT_MAX" in expr_str or "INT_MIN" in expr_str:
                            add_finding(
                                "integer_overflow",
                                "high",
                                line,
                                f"Definite signed integer `{op}` overflow/underflow in `{expr_str[:50]}` (UB in C).",
                                "Use `checked_*` or `wrapping_*` in Rust instead of unchecked signed overflow.",
                                certainty="definite",
                            )
                        else:
                            add_finding(
                                "integer_overflow",
                                "low",
                                line,
                                f"Signed integer `{op}` operation `{expr_str[:50]}` may overflow (UB in C).",
                                "Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed.",
                                certainty="potential",
                            )

                    elif op in ("/", "%"):
                        lval = eval_const_int("".join(lhs_toks))
                        rval = eval_const_int(rhs_str)
                        cond_joined = " ".join(condition_stack)
                        is_guarded = (
                            rhs_str in guarded_nonzero_vars
                            or f"{rhs_str} != 0" in cond_joined
                            or f"{rhs_str} > 0" in cond_joined
                            or f"not ({rhs_str} == 0)" in cond_joined
                        )
                        if lval == -2147483648 and rval == -1:
                            add_finding(
                                "division",
                                "high",
                                line,
                                f"Definite signed division/modulo overflow (`INT_MIN {op} -1` in `{' '.join(toks)[:50]}`).",
                                "Use `checked_div`/`checked_rem` in Rust to handle `i32::MIN / -1` safely.",
                                certainty="definite",
                            )
                        elif rval == 0 and not is_guarded:
                            add_finding(
                                "division",
                                "high",
                                line,
                                f"Definite division/modulo by zero (`{' '.join(toks)[:50]}`).",
                                "Division by zero is UB in C and panics in Rust; use `checked_div`/`checked_rem` or guard `!= 0`.",
                                certainty="definite",
                            )
                        elif rval is None and not re.fullmatch(r"-?\d+", rhs_str) and not is_guarded:
                            add_finding(
                                "division",
                                "low",
                                line,
                                f"Potential division/modulo by zero or `INT_MIN / -1` overflow (`{' '.join(toks)[:50]}`).",
                                "Guard denominator with `checked_div`/`checked_rem` in Rust.",
                                certainty="potential",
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

            # 5. Unary operators: deref (null/use-after-free/uninit), address-of (init), negation/inc overflow, pointer ++/--
            elif kind == cindex.CursorKind.UNARY_OPERATOR and toks:
                if toks[0] == "&" and len(toks) >= 2:
                    uninitialized_vars.discard(toks[1])
                    uninitialized_ptrs.discard(toks[1])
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
                            certainty="definite",
                        )
                    elif ptr_name in null_ptrs:
                        add_finding(
                            "null_pointers",
                            "high",
                            line,
                            f"Potential NULL pointer dereference of `{ptr_name}`.",
                            "Use `Option<T>` / `Option<&T>` in Rust.",
                            certainty="definite",
                        )
                    elif ptr_name in uninitialized_ptrs:
                        add_finding(
                            "null_pointers",
                            "high",
                            line,
                            f"Dereferencing uninitialized pointer `{ptr_name}`.",
                            "Initialize pointers or use `Option<&T>`/`Box<T>` in Rust.",
                            certainty="definite",
                        )
                elif toks[0] == "-" and len(toks) >= 2:
                    op_val = eval_const_int("".join(toks[1:]))
                    if op_val == -2147483648:
                        add_finding(
                            "integer_overflow",
                            "high",
                            line,
                            f"Definite signed overflow negating minimum integer in `{' '.join(toks)}`.",
                            "Use `checked_neg()` or `wrapping_neg()` in Rust.",
                            certainty="definite",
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
                    else:
                        target_tok = toks[1] if toks[0] in ("++", "--") else toks[0]
                        op_tok = toks[0] if toks[0] in ("++", "--") else toks[-1]
                        cval = const_int_values.get(target_tok)
                        if (op_tok == "++" and cval == 2147483647) or (op_tok == "--" and cval == -2147483648):
                            add_finding(
                                "integer_overflow",
                                "high",
                                line,
                                f"Definite signed integer overflow/underflow in `{' '.join(toks)}`.",
                                "Use `checked_add(1)`/`checked_sub(1)` in Rust.",
                                certainty="definite",
                            )

            # 6. Dynamic allocation / free() calls & return dangling-pointer check
            elif kind == cindex.CursorKind.CALL_EXPR and node.spelling in ("malloc", "calloc", "realloc"):
                alloc_free_counts[0] += 1

            elif kind == cindex.CursorKind.CALL_EXPR and node.spelling == "free":
                alloc_free_counts[1] += 1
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

            elif kind == cindex.CursorKind.RETURN_STMT and toks:
                ret_expr = " ".join(toks)
                addr_ret = re.search(r"&\s*([A-Za-z_]\w*)", ret_expr)
                if addr_ret and addr_ret.group(1) in local_vars:
                    target = addr_ret.group(1)
                    add_finding(
                        "use_after_free",
                        "high",
                        line,
                        f"Dangling pointer: returning address of local variable `{target}`.",
                        "Return an owned value (`T` or `Box<T>`) in Rust instead of a reference to a local variable.",
                    )
                else:
                    for tok in toks[1:]:
                        if tok in local_addr_ptrs:
                            add_finding(
                                "use_after_free",
                                "high",
                                line,
                                f"Dangling pointer: returning `{tok}` pointing to local variable `{local_addr_ptrs[tok]}`.",
                                "Return an owned value (`T` or `Box<T>`) in Rust instead of a reference to a local variable.",
                            )
                            break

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
