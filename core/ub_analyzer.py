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
from core.semantic_analyzer import SemanticAnalyzer
from models.analysis_models import UBAnalysisReport, UBFinding
from models.test_models import TestCase

logger = logging.getLogger(__name__)


class UBAnalyzer:
    """Detects C Undefined Behaviour using libclang AST rules, interprocedural tracking, and optional sanitizer."""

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

        # Pre-collect interprocedural summaries across functions in this TU
        fn_param_names: dict[str, list[str]] = {}
        fn_deref_params: dict[str, set[int]] = {}
        fn_frees_params: dict[str, set[int]] = {}
        global_vars: dict[str, cindex.Type] = {}
        thread_spawn_detected = False

        for top in tu.cursor.get_children():
            if top.location.file and Path(top.location.file.name).resolve() != resolved:
                continue
            if top.kind == cindex.CursorKind.VAR_DECL and top.spelling:
                global_vars[top.spelling] = top.type
            elif top.kind == cindex.CursorKind.FUNCTION_DECL and top.is_definition():
                pnames = [a.spelling for a in top.get_arguments() if a.spelling]
                fn_param_names[top.spelling] = pnames
                derefed_idx: set[int] = set()
                freed_idx: set[int] = set()
                for sub in top.walk_preorder():
                    if sub.kind == cindex.CursorKind.UNARY_OPERATOR:
                        stoks = [t.spelling for t in sub.get_tokens()]
                        if stoks and stoks[0] == "*":
                            for tok in stoks[1:]:
                                if tok in pnames:
                                    derefed_idx.add(pnames.index(tok))
                                    break
                    elif sub.kind == cindex.CursorKind.CALL_EXPR and sub.spelling == "free":
                        fargs = list(sub.get_arguments())
                        if fargs:
                            ftoks = [t.spelling for t in fargs[0].get_tokens()]
                            if ftoks and ftoks[-1] in pnames:
                                freed_idx.add(pnames.index(ftoks[-1]))
                    elif sub.kind == cindex.CursorKind.CALL_EXPR and sub.spelling in ("pthread_create", "thrd_create"):
                        thread_spawn_detected = True
                fn_deref_params[top.spelling] = derefed_idx
                fn_frees_params[top.spelling] = freed_idx

        # Per-function state
        array_dims: dict[str, list[Optional[int]]] = {}
        uninitialized_vars: set[str] = set()
        maybe_uninit_vars: set[str] = set()
        uninitialized_arrays: set[str] = set()
        uninitialized_structs: set[str] = set()
        uninitialized_ptrs: set[str] = set()
        null_ptrs: set[str] = set()
        maybe_null_ptrs: set[str] = set()
        freed_ptrs: set[str] = set()
        ptr_aliases: dict[str, set[str]] = {}
        assigned_or_taken_addr: set[str] = set()
        local_vars: set[str] = set()
        local_addr_ptrs: dict[str, str] = {}
        const_int_values: dict[str, int] = {}
        guarded_nonzero_vars: set[str] = set()
        guarded_nonnull_ptrs: set[str] = set()
        loop_upper_bounds: dict[str, tuple[str, int]] = {}
        condition_stack: list[str] = []
        alloc_free_counts = [0, 0]

        def eval_const_int(expr: str) -> Optional[int]:
            s = expr.strip()
            if s.startswith("(") and s.endswith(")"):
                s = s[1:-1].strip()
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
            classification: Optional[str] = None,
            column: Optional[int] = None,
            affected_expression: str = "",
            evidence: str = "",
            root_cause: str = "",
            detection_method: str = "static_ast",
        ) -> None:
            cond_ctx = " -> ".join(condition_stack) if condition_stack else None
            cls = classification or ("DEFINITE_UB" if certainty == "definite" else "POTENTIAL_UB")
            conf = "high" if certainty == "definite" else "medium"
            findings.append(
                UBFinding(
                    category=category,  # type: ignore[arg-type]
                    severity=severity,  # type: ignore[arg-type]
                    certainty=certainty,  # type: ignore[arg-type]
                    classification=cls,  # type: ignore[arg-type]
                    file=resolved.name,
                    condition_context=cond_ctx,
                    line=line,
                    column=column,
                    affected_expression=affected_expression[:80],
                    evidence=evidence or message,
                    root_cause=root_cause or category,
                    confidence=conf,  # type: ignore[arg-type]
                    detection_method=detection_method,  # type: ignore[arg-type]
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

        def is_char_type(t: cindex.Type) -> bool:
            return t.get_canonical().kind in (
                cindex.TypeKind.CHAR_S,
                cindex.TypeKind.CHAR_U,
                cindex.TypeKind.SCHAR,
                cindex.TypeKind.UCHAR,
            )

        def link_alias(a: str, b: str) -> None:
            grp = ptr_aliases.get(a, {a}) | ptr_aliases.get(b, {b})
            for member in grp:
                ptr_aliases[member] = grp

        def mark_freed(ptr_name: str) -> None:
            for alias in ptr_aliases.get(ptr_name, {ptr_name}):
                freed_ptrs.add(alias)

        def is_ptr_guarded(ptr_name: str) -> bool:
            if ptr_name in guarded_nonnull_ptrs:
                return True
            cond_joined = " ".join(condition_stack)
            return (
                f"{ptr_name} != NULL" in cond_joined
                or f"{ptr_name} != 0" in cond_joined
                or f"if ({ptr_name})" in cond_joined
            )

        def _extract_array_dims(ctype: cindex.Type) -> list[Optional[int]]:
            dims: list[Optional[int]] = []
            cur = ctype.get_canonical()
            while cur.kind in (
                cindex.TypeKind.CONSTANTARRAY,
                cindex.TypeKind.INCOMPLETEARRAY,
                cindex.TypeKind.VARIABLEARRAY,
            ):
                dims.append(cur.element_count if cur.kind == cindex.TypeKind.CONSTANTARRAY else None)
                cur = cur.element_type.get_canonical()
            return dims

        def _unwrap_subscript(node: cindex.Cursor) -> tuple[str, list[str]]:
            indices: list[str] = []
            cur = node
            while cur.kind == cindex.CursorKind.ARRAY_SUBSCRIPT_EXPR:
                kids = list(cur.get_children())
                if len(kids) != 2:
                    break
                indices.append("".join(t.spelling for t in kids[1].get_tokens()))
                cur = kids[0]
                while cur.kind == cindex.CursorKind.UNEXPOSED_EXPR:
                    ck = list(cur.get_children())
                    if not ck:
                        break
                    cur = ck[0]
            indices.reverse()
            base_toks = [t.spelling for t in cur.get_tokens()]
            return (base_toks[-1] if base_toks else ""), indices

        def visit(node: cindex.Cursor, inside_lhs: bool = False) -> None:
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                return

            kind = node.kind
            line = node.location.line if node.location else None
            col = node.location.column if node.location else None
            toks = [t.spelling for t in node.get_tokens()]
            expr_preview = " ".join(toks)[:80]

            # Reset local tracking per function definition
            if kind == cindex.CursorKind.FUNCTION_DECL and node.is_definition():
                array_dims.clear()
                uninitialized_vars.clear()
                maybe_uninit_vars.clear()
                uninitialized_arrays.clear()
                uninitialized_structs.clear()
                uninitialized_ptrs.clear()
                null_ptrs.clear()
                maybe_null_ptrs.clear()
                freed_ptrs.clear()
                ptr_aliases.clear()
                assigned_or_taken_addr.clear()
                local_vars.clear()
                local_addr_ptrs.clear()
                const_int_values.clear()
                guarded_nonzero_vars.clear()
                guarded_nonnull_ptrs.clear()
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
                        column=col,
                        affected_expression=node.spelling,
                        evidence=f"allocs={alloc_free_counts[0]}, frees={alloc_free_counts[1]}",
                        root_cause="Allocation count exceeds deallocation count in function",
                    )
                return

            # Fallback when <stddef.h> is missing in libclang and `ptr = NULL;` is dropped from COMPOUND_STMT children
            if kind == cindex.CursorKind.COMPOUND_STMT and condition_stack:
                c_text = " ".join(toks)
                for m in re.finditer(r"\b([A-Za-z_]\w*)\s*=\s*(?:NULL|0)\s*;", c_text):
                    pname = m.group(1)
                    if pname in local_vars or pname in local_addr_ptrs or pname in ptr_aliases:
                        maybe_null_ptrs.add(pname)

            # Control-flow context tracking (if/else/for)
            if kind == cindex.CursorKind.IF_STMT:
                children = list(node.get_children())
                if len(children) >= 2:
                    cond_str = " ".join(t.spelling for t in children[0].get_tokens())[:60]
                    if not cond_str and "(" in toks and ")" in toks:
                        lp = toks.index("(")
                        rp = toks.index(")", lp + 1)
                        cond_str = " ".join(toks[lp + 1 : rp])[:60]
                    visit(children[0])
                    condition_stack.append(f"if ({cond_str})")
                    visit(children[1])
                    condition_stack.pop()
                    if len(children) >= 3:
                        condition_stack.append(f"else (not ({cond_str}))")
                        for extra in children[2:]:
                            visit(extra)
                        condition_stack.pop()
                    eq_zero = re.search(r"\b([A-Za-z_]\w*)\s*==\s*(?:0|NULL)\b", cond_str)
                    if eq_zero and any(c.kind == cindex.CursorKind.RETURN_STMT for c in children[1].walk_preorder()):
                        gvar = eq_zero.group(1)
                        const_int_values.pop(gvar, None)
                        guarded_nonzero_vars.add(gvar)
                        guarded_nonnull_ptrs.add(gvar)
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

            # 1. Variable declarations
            if kind == cindex.CursorKind.VAR_DECL and node.spelling:
                vname = node.spelling
                ctype = node.type
                canon = ctype.get_canonical()
                local_vars.add(vname)
                if canon.kind == cindex.TypeKind.CONSTANTARRAY:
                    array_dims[vname] = _extract_array_dims(ctype)

                init_children = [c for c in node.get_children() if c.kind != cindex.CursorKind.TYPE_REF]
                # Handle `int *p = NULL;` when <stddef.h> is absent in libclang (init_children is empty, but '=' in toks)
                src_lines = source_text.splitlines()
                src_line = src_lines[line - 1] if line and 1 <= line <= len(src_lines) else ""
                has_equals_in_decl = "=" in toks or bool(re.search(rf"\b{re.escape(vname)}\b\s*=", src_line))
                init_expr = (
                    " ".join(t.spelling for t in init_children[-1].get_tokens())
                    if init_children
                    else (
                        toks[toks.index("=") + 1]
                        if "=" in toks and toks.index("=") + 1 < len(toks)
                        else src_line.split("=", 1)[1].strip() if "=" in src_line else ""
                    )
                )

                if canon.kind == cindex.TypeKind.CONSTANTARRAY and not has_equals_in_decl:
                    uninitialized_arrays.add(vname)
                elif canon.kind == cindex.TypeKind.RECORD and not has_equals_in_decl:
                    uninitialized_structs.add(vname)
                elif not init_children and not has_equals_in_decl:
                    uninitialized_vars.add(vname)
                    if canon.kind == cindex.TypeKind.POINTER:
                        uninitialized_ptrs.add(vname)
                else:
                    if canon.kind == cindex.TypeKind.POINTER:
                        if "NULL" in init_expr or re.fullmatch(r"0", init_expr.strip()):
                            null_ptrs.add(vname)
                        else:
                            # Check dynamic allocation size: malloc(N * sizeof(T)) / calloc(N, sizeof(T))
                            m_sz = re.search(r"(?:malloc|calloc)\s*\(\s*(\d+)\s*[*|,]", init_expr)
                            if m_sz:
                                array_dims[vname] = [int(m_sz.group(1))]
                            # Check pointer alias: int *alias = a;
                            alias_toks = [t for t in init_expr.split() if re.fullmatch(r"[A-Za-z_]\w*", t)]
                            if len(alias_toks) == 1 and alias_toks[0] in (local_vars | set(ptr_aliases)):
                                link_alias(vname, alias_toks[0])

                    if is_signed_int_type(ctype) and not condition_stack:
                        cval = eval_const_int("".join(init_expr.split()))
                        if cval is not None:
                            const_int_values[vname] = cval
                    addr_match = re.search(r"&\s*([A-Za-z_]\w*)", init_expr)
                    if addr_match and canon.kind == cindex.TypeKind.POINTER:
                        target_var = addr_match.group(1)
                        if target_var in local_vars:
                            local_addr_ptrs[vname] = target_var
                    if init_children and is_signed_int_type(ctype) and init_children[-1].type.kind in (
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
                            certainty="definite",
                            classification="IMPLEMENTATION_DEFINED",
                            column=col,
                            affected_expression=expr_preview,
                            evidence=f"float/double assigned to {ctype.spelling}",
                            root_cause="Implicit floating-point truncation",
                        )

            # 2. Explicit casts (lossy narrowing & strict aliasing)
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
                            certainty="definite",
                            classification="IMPLEMENTATION_DEFINED",
                            column=col,
                            affected_expression=expr_preview,
                            evidence=f"cast {src_t.spelling} -> {dst_t.spelling}",
                            root_cause="Floating-point truncation via explicit cast",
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
                            certainty="potential",
                            classification="IMPLEMENTATION_DEFINED",
                            column=col,
                            affected_expression=expr_preview,
                            evidence=f"narrowing cast {src_t.spelling} -> {dst_t.spelling}",
                            root_cause="Narrowing integer conversion",
                        )
                    elif src_t.kind == cindex.TypeKind.POINTER and dst_t.kind == cindex.TypeKind.POINTER:
                        sp = src_t.get_pointee().get_canonical()
                        dp = dst_t.get_pointee().get_canonical()
                        if (
                            sp.kind != dp.kind
                            and dp.kind != cindex.TypeKind.VOID
                            and sp.kind != cindex.TypeKind.VOID
                            and not is_char_type(dp)
                            and not is_char_type(sp)
                        ):
                            add_finding(
                                "type_conversion",
                                "medium",
                                line,
                                f"Potential strict aliasing violation casting `{src_t.spelling}` to `{dst_t.spelling}`.",
                                "Avoid pointer type-punning; use `f32::from_bits` / `bytemuck` or safe byte slices in Rust.",
                                certainty="potential",
                                classification="POTENTIAL_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"incompatible pointer cast {src_t.spelling} -> {dst_t.spelling}",
                                root_cause="Strict aliasing violation via incompatible pointer cast",
                            )

            # 3. Array bounds (1D, multidimensional, dynamic malloc/calloc, uninitialized array read)
            elif kind == cindex.CursorKind.ARRAY_SUBSCRIPT_EXPR:
                base_name, indices = _unwrap_subscript(node)
                if base_name and not inside_lhs and base_name in uninitialized_arrays:
                    add_finding(
                        "uninitialized_variables",
                        "high",
                        line,
                        f"Uninitialized array element read `{expr_preview}`.",
                        "Initialize arrays explicitly in Rust (`[0; N]`).",
                        certainty="potential",
                        classification="POTENTIAL_UB",
                        column=col,
                        affected_expression=expr_preview,
                        evidence=f"array `{base_name}` declared without initializer",
                        root_cause="Read from uninitialized array",
                    )
                    uninitialized_arrays.discard(base_name)

                if base_name in array_dims:
                    dims = array_dims[base_name]
                    for d_idx, idx_str in enumerate(indices):
                        if d_idx >= len(dims) or dims[d_idx] is None:
                            continue
                        arr_sz = dims[d_idx]
                        assert arr_sz is not None
                        idx_val = eval_const_int(idx_str)
                        if idx_val is not None and (idx_val < 0 or idx_val >= arr_sz):
                            add_finding(
                                "array_access",
                                "high",
                                line,
                                f"Out-of-bounds array access `{base_name}` at dimension {d_idx} (index {idx_val}, size {arr_sz}).",
                                "Rust panics on out-of-bounds indexing; fix bounds or use `.get()`.",
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"index={idx_val}, bound=0..{arr_sz - 1}",
                                root_cause="Constant out-of-bounds array index",
                            )
                        elif idx_str in loop_upper_bounds:
                            bound_op, bound_val = loop_upper_bounds[idx_str]
                            max_idx = bound_val if bound_op == "<=" else bound_val - 1
                            if max_idx >= arr_sz:
                                add_finding(
                                    "array_access",
                                    "high",
                                    line,
                                    f"Buffer overflow in loop: `{base_name}` reaches index {max_idx} (size {arr_sz}).",
                                    "Fix loop condition (`< len`) or use Rust slice iteration / `.get_mut()`.",
                                    certainty="definite",
                                    classification="DEFINITE_UB",
                                    column=col,
                                    affected_expression=expr_preview,
                                    evidence=f"loop bound {idx_str} {bound_op} {bound_val} >= {arr_sz}",
                                    root_cause="Loop upper bound exceeds array size",
                                )
                return  # already unwrapped nested subscripts

            # 4. Binary operators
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
                        if condition_stack and lhs_name in uninitialized_vars:
                            maybe_uninit_vars.add(lhs_name)
                        else:
                            maybe_uninit_vars.discard(lhs_name)
                        uninitialized_vars.discard(lhs_name)
                        uninitialized_ptrs.discard(lhs_name)
                        uninitialized_structs.discard(lhs_name)
                        uninitialized_arrays.discard(lhs_name)
                        assigned_or_taken_addr.add(lhs_name)
                        if "NULL" in rhs_str or "NULL" in toks or rhs_str == "0":
                            if lhs.type.get_canonical().kind == cindex.TypeKind.POINTER:
                                if condition_stack:
                                    maybe_null_ptrs.add(lhs_name)
                                else:
                                    null_ptrs.add(lhs_name)
                        else:
                            null_ptrs.discard(lhs_name)
                            maybe_null_ptrs.discard(lhs_name)
                            freed_ptrs.discard(lhs_name)
                        if not condition_stack and is_signed_int_type(lhs.type):
                            cval = eval_const_int(rhs_str)
                            if cval is not None:
                                const_int_values[lhs_name] = cval
                            else:
                                const_int_values.pop(lhs_name, None)
                        else:
                            const_int_values.pop(lhs_name, None)
                        visit(lhs, inside_lhs=True)
                        visit(rhs, inside_lhs=False)
                        return

                    elif op in ("+", "-", "*") and is_signed_int_type(node.type):
                        lval = eval_const_int("".join(lhs_toks))
                        rval = eval_const_int(rhs_str)
                        definite_ovf = False
                        if lval is not None and rval is not None:
                            res = lval + rval if op == "+" else (lval - rval if op == "-" else lval * rval)
                            if res > 2147483647 or res < -2147483648:
                                definite_ovf = True
                        if definite_ovf or "INT_MAX" in expr_preview or "INT_MIN" in expr_preview:
                            add_finding(
                                "integer_overflow",
                                "high",
                                line,
                                f"Definite signed integer `{op}` overflow/underflow in `{expr_preview[:50]}` (UB in C).",
                                "Use `checked_*` or `wrapping_*` in Rust instead of unchecked signed overflow.",
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"signed {op} exceeds 32-bit range",
                                root_cause="Signed integer overflow",
                            )
                        else:
                            add_finding(
                                "integer_overflow",
                                "low",
                                line,
                                f"Signed integer `{op}` operation `{expr_preview[:50]}` may overflow (UB in C).",
                                "Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed.",
                                certainty="potential",
                                classification="POTENTIAL_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence="unconstrained signed integer arithmetic",
                                root_cause="Potential signed integer overflow",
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
                                f"Definite signed division/modulo overflow (`INT_MIN {op} -1` in `{expr_preview[:50]}`).",
                                "Use `checked_div`/`checked_rem` in Rust to handle `i32::MIN / -1` safely.",
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence="INT_MIN / -1 overflow",
                                root_cause="Signed division overflow",
                            )
                        elif rval == 0 and not is_guarded:
                            add_finding(
                                "division",
                                "high",
                                line,
                                f"Definite division/modulo by zero (`{expr_preview[:50]}`).",
                                "Division by zero is UB in C and panics in Rust; use `checked_div`/`checked_rem` or guard `!= 0`.",
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence="divisor evaluates to 0",
                                root_cause="Division by zero",
                            )
                        elif rval is None and not re.fullmatch(r"-?\d+", rhs_str) and not is_guarded:
                            add_finding(
                                "division",
                                "low",
                                line,
                                f"Potential division/modulo by zero or `INT_MIN / -1` overflow (`{expr_preview[:50]}`).",
                                "Guard denominator with `checked_div`/`checked_rem` in Rust.",
                                certainty="potential",
                                classification="POTENTIAL_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence="unguarded runtime divisor",
                                root_cause="Potential division by zero",
                            )

                    elif op in ("<<", ">>"):
                        lval = eval_const_int("".join(lhs_toks))
                        rval = eval_const_int(rhs_str)
                        if rval is not None and (rval < 0 or rval >= 32):
                            add_finding(
                                "shift_operations",
                                "high",
                                line,
                                f"Invalid shift count `{rval}` in `{expr_preview[:50]}`.",
                                "Use checked/masked shifts (`wrapping_shl`/`checked_shl`) in Rust.",
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"shift count {rval} outside [0, 31]",
                                root_cause="Out-of-range shift count",
                            )
                        elif op == "<<" and lval is not None and lval < 0 and is_signed_int_type(lhs.type):
                            add_finding(
                                "shift_operations",
                                "high",
                                line,
                                f"Left shift of negative signed integer `{lval}` in `{expr_preview[:50]}` (UB in C).",
                                "Use unsigned arithmetic or `wrapping_shl` in Rust.",
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"negative LHS {lval} << {rhs_str}",
                                root_cause="Negative signed left shift",
                            )
                        elif op == ">>" and lval is not None and lval < 0 and is_signed_int_type(lhs.type):
                            add_finding(
                                "shift_operations",
                                "low",
                                line,
                                f"Right shift of negative signed integer `{lval}` in `{expr_preview[:50]}` (implementation-defined in C).",
                                "Rust performs arithmetic right shift on signed integers.",
                                certainty="definite",
                                classification="IMPLEMENTATION_DEFINED",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"negative LHS {lval} >> {rhs_str}",
                                root_cause="Implementation-defined negative signed right shift",
                            )
                        elif is_signed_int_type(lhs.type):
                            add_finding(
                                "shift_operations",
                                "medium",
                                line,
                                f"Shift on signed integer `{expr_preview[:50]}`.",
                                "Verify shift count bounds (`0..width`) in Rust.",
                                certainty="potential",
                                classification="POTENTIAL_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence="signed shift operand",
                                root_cause="Signed shift operation",
                            )

                    if node.type.get_canonical().kind == cindex.TypeKind.POINTER and op in ("+", "-"):
                        base_ptr = lhs_toks[0] if lhs_toks else ""
                        off_val = eval_const_int(rhs_str)
                        if base_ptr in array_dims and array_dims[base_ptr][0] is not None and off_val is not None:
                            sz = array_dims[base_ptr][0]
                            assert sz is not None
                            eff_off = off_val if op == "+" else -off_val
                            if eff_off < 0 or eff_off > sz:
                                add_finding(
                                    "invalid_pointer_arithmetic",
                                    "high",
                                    line,
                                    f"Out-of-bounds pointer arithmetic `{expr_preview[:50]}` (offset {eff_off}, size {sz}).",
                                    "Replace pointer arithmetic with safe Rust slice indexing.",
                                    certainty="definite",
                                    classification="DEFINITE_UB",
                                    column=col,
                                    affected_expression=expr_preview,
                                    evidence=f"offset {eff_off} outside [0, {sz}]",
                                    root_cause="Pointer arithmetic outside object bounds",
                                )
                            else:
                                add_finding(
                                    "invalid_pointer_arithmetic",
                                    "low",
                                    line,
                                    f"Pointer arithmetic `{expr_preview[:50]}` within known bounds `[0..{sz}]`.",
                                    "Prefer safe Rust slice indexing.",
                                    certainty="potential",
                                    classification="SAFE",
                                    column=col,
                                    affected_expression=expr_preview,
                                    evidence=f"offset {eff_off} within [0, {sz}]",
                                    root_cause="Bounded pointer arithmetic",
                                )
                        else:
                            add_finding(
                                "invalid_pointer_arithmetic",
                                "medium",
                                line,
                                f"Pointer arithmetic `{expr_preview[:50]}`.",
                                "Replace pointer arithmetic with safe Rust slice indexing.",
                                certainty="potential",
                                classification="POTENTIAL_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence="pointer arithmetic with unknown bounds",
                                root_cause="Unbounded pointer arithmetic",
                            )

            # 5. Unary operators
            elif kind == cindex.CursorKind.UNARY_OPERATOR and toks:
                if toks[0] == "&" and len(toks) >= 2:
                    uninitialized_vars.discard(toks[1])
                    maybe_uninit_vars.discard(toks[1])
                    uninitialized_ptrs.discard(toks[1])
                    assigned_or_taken_addr.add(toks[1])
                elif toks[0] == "*" and len(toks) >= 2:
                    ptr_name = next((t for t in toks[1:] if t not in ("*", "(", ")")), toks[1])
                    if ptr_name in freed_ptrs:
                        add_finding(
                            "use_after_free",
                            "high",
                            line,
                            f"Use-after-free dereferencing `{ptr_name}` after `free()`.",
                            "Rust ownership prevents use-after-free at compile time.",
                            certainty="definite",
                            classification="DEFINITE_UB",
                            column=col,
                            affected_expression=expr_preview,
                            evidence=f"`{ptr_name}` or alias was freed",
                            root_cause="Dereference of freed pointer",
                        )
                    elif ptr_name in null_ptrs and not is_ptr_guarded(ptr_name):
                        add_finding(
                            "null_pointers",
                            "high",
                            line,
                            f"Definite NULL pointer dereference of `{ptr_name}`.",
                            "Use `Option<T>` / `Option<&T>` in Rust.",
                            certainty="definite",
                            classification="DEFINITE_UB",
                            column=col,
                            affected_expression=expr_preview,
                            evidence=f"`{ptr_name}` initialized/assigned NULL without guard",
                            root_cause="Unchecked NULL pointer dereference",
                        )
                    elif ptr_name in maybe_null_ptrs and not is_ptr_guarded(ptr_name):
                        add_finding(
                            "null_pointers",
                            "medium",
                            line,
                            f"Potential NULL pointer dereference of `{ptr_name}`.",
                            "Use `Option<T>` / `Option<&T>` in Rust.",
                            certainty="potential",
                            classification="POTENTIAL_UB",
                            column=col,
                            affected_expression=expr_preview,
                            evidence=f"`{ptr_name}` conditionally assigned NULL",
                            root_cause="Conditional NULL pointer dereference",
                        )
                    elif ptr_name in uninitialized_ptrs:
                        add_finding(
                            "null_pointers",
                            "high",
                            line,
                            f"Dereferencing uninitialized pointer `{ptr_name}`.",
                            "Initialize pointers or use `Option<&T>`/`Box<T>` in Rust.",
                            certainty="definite",
                            classification="DEFINITE_UB",
                            column=col,
                            affected_expression=expr_preview,
                            evidence=f"`{ptr_name}` never initialized",
                            root_cause="Uninitialized pointer dereference",
                        )
                elif toks[0] == "-" and len(toks) >= 2:
                    op_val = eval_const_int("".join(toks[1:]))
                    if op_val == -2147483648:
                        add_finding(
                            "integer_overflow",
                            "high",
                            line,
                            f"Definite signed overflow negating minimum integer in `{expr_preview}`.",
                            "Use `checked_neg()` or `wrapping_neg()` in Rust.",
                            certainty="definite",
                            classification="DEFINITE_UB",
                            column=col,
                            affected_expression=expr_preview,
                            evidence="-INT_MIN overflows 32-bit signed int",
                            root_cause="Signed negation overflow",
                        )
                elif toks[0] in ("++", "--") or (len(toks) > 1 and toks[-1] in ("++", "--")):
                    if node.type.get_canonical().kind == cindex.TypeKind.POINTER:
                        add_finding(
                            "invalid_pointer_arithmetic",
                            "medium",
                            line,
                            f"Pointer increment/decrement `{expr_preview}`.",
                            "Replace with safe Rust slice iteration.",
                            certainty="potential",
                            classification="POTENTIAL_UB",
                            column=col,
                            affected_expression=expr_preview,
                            evidence="pointer ++/--",
                            root_cause="Pointer increment/decrement",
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
                                f"Definite signed integer overflow/underflow in `{expr_preview}`.",
                                "Use `checked_add(1)`/`checked_sub(1)` in Rust.",
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"{target_tok}={cval} with {op_tok}",
                                root_cause="Increment/decrement overflow",
                            )

            # 6. Dynamic allocation / free() / interprocedural calls / return dangling-pointer
            elif kind == cindex.CursorKind.CALL_EXPR:
                callee = node.spelling
                args = list(node.get_arguments())
                if callee in ("malloc", "calloc", "realloc"):
                    alloc_free_counts[0] += 1
                    if callee == "realloc" and args:
                        rtoks = [t.spelling for t in args[0].get_tokens()]
                        if rtoks:
                            mark_freed(rtoks[-1])
                elif callee == "free":
                    alloc_free_counts[1] += 1
                    if args:
                        arg_toks = [t.spelling for t in args[0].get_tokens()]
                        if arg_toks:
                            ptr_name = arg_toks[-1]
                            if ptr_name in freed_ptrs:
                                add_finding(
                                    "double_free",
                                    "high",
                                    line,
                                    f"Definite double free of `{ptr_name}`.",
                                    "Rust automatic Drop prevents double free.",
                                    certainty="definite",
                                    classification="DEFINITE_UB",
                                    column=col,
                                    affected_expression=expr_preview,
                                    evidence=f"`{ptr_name}` already freed",
                                    root_cause="Double free",
                                )
                            mark_freed(ptr_name)
                elif callee in fn_param_names:
                    # Interprocedural NULL argument & free propagation
                    for idx, arg in enumerate(args):
                        atoks = [t.spelling for t in arg.get_tokens()]
                        astr = "".join(atoks)
                        if idx in fn_deref_params.get(callee, set()):
                            if astr in ("NULL", "0") or (atoks and atoks[0] in null_ptrs):
                                add_finding(
                                    "null_pointers",
                                    "high",
                                    line,
                                    f"Inter-procedural NULL dereference: passing NULL to `{callee}()` parameter {idx + 1}.",
                                    "Use `Option<&T>` or non-null references in Rust.",
                                    certainty="definite",
                                    classification="DEFINITE_UB",
                                    column=col,
                                    affected_expression=expr_preview,
                                    evidence=f"`{callee}()` dereferences parameter {idx + 1} without guard",
                                    root_cause="NULL pointer passed to dereferencing callee",
                                    detection_method="interprocedural_ast",
                                )
                        if idx in fn_frees_params.get(callee, set()) and atoks:
                            mark_freed(atoks[-1])

            elif kind == cindex.CursorKind.MEMBER_REF_EXPR and not inside_lhs:
                if toks and toks[0] in uninitialized_structs:
                    add_finding(
                        "uninitialized_variables",
                        "high",
                        line,
                        f"Uninitialized struct field read `{expr_preview}`.",
                        "Initialize all struct fields in Rust.",
                        certainty="potential",
                        classification="POTENTIAL_UB",
                        column=col,
                        affected_expression=expr_preview,
                        evidence=f"struct `{toks[0]}` declared without initializer",
                        root_cause="Read from uninitialized struct",
                    )
                    uninitialized_structs.discard(toks[0])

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
                        certainty="definite",
                        classification="DEFINITE_UB",
                        column=col,
                        affected_expression=expr_preview,
                        evidence=f"returns &{target} (local stack variable)",
                        root_cause="Returning address of stack-allocated local",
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
                                certainty="definite",
                                classification="DEFINITE_UB",
                                column=col,
                                affected_expression=expr_preview,
                                evidence=f"`{tok}` points to local `{local_addr_ptrs[tok]}`",
                                root_cause="Returning pointer to stack-allocated local",
                            )
                            break

            # 7. Uninitialized variable reads
            elif kind == cindex.CursorKind.DECL_REF_EXPR and not inside_lhs:
                if node.spelling in uninitialized_vars and node.spelling not in assigned_or_taken_addr:
                    is_cond_only = bool(condition_stack)
                    add_finding(
                        "uninitialized_variables",
                        "high" if not is_cond_only else "medium",
                        line,
                        f"Variable `{node.spelling}` may be used before initialization.",
                        "Rust requires explicit initialization before use.",
                        certainty="potential",
                        classification="POTENTIAL_UB",
                        column=col,
                        affected_expression=node.spelling,
                        evidence="declared without initializer",
                        root_cause="Uninitialized variable read",
                    )
                    uninitialized_vars.discard(node.spelling)
                elif node.spelling in maybe_uninit_vars:
                    add_finding(
                        "uninitialized_variables",
                        "medium",
                        line,
                        f"Conditionally initialized variable `{node.spelling}` may be read uninitialized.",
                        "Ensure all control-flow paths initialize the variable in Rust.",
                        certainty="potential",
                        classification="POTENTIAL_UB",
                        column=col,
                        affected_expression=node.spelling,
                        evidence="initialized only on conditional branch",
                        root_cause="Conditional initialization",
                    )
                    maybe_uninit_vars.discard(node.spelling)

            # Check non-atomic global access when threads are spawned
            if (
                thread_spawn_detected
                and kind == cindex.CursorKind.DECL_REF_EXPR
                and node.spelling in global_vars
            ):
                g_type = global_vars[node.spelling]
                atomic_kind = getattr(cindex.TypeKind, "ATOMIC", None)
                is_atomic = (atomic_kind is not None and g_type.get_canonical().kind == atomic_kind) or "_Atomic" in g_type.spelling
                if not is_atomic:
                    add_finding(
                        "concurrency",
                        "medium",
                        line,
                        f"Potential data race: non-atomic shared global `{node.spelling}` accessed in threaded program.",
                        "Use `std::sync::atomic` or `Mutex<T>` in Rust.",
                        certainty="potential",
                        classification="POTENTIAL_UB",
                        column=col,
                        affected_expression=node.spelling,
                        evidence="thread spawn detected with non-atomic global access",
                        root_cause="Unsynchronized shared global access",
                    )

            for child in node.get_children():
                visit(child, inside_lhs=inside_lhs)

        visit(tu.cursor)

        # Incorporate evaluation-order findings from SemanticAnalyzer without duplicating logic
        sem_profile = SemanticAnalyzer().analyze_tu(resolved, tu)
        for note in sem_profile.evaluation_order_notes:
            if note.category == "unsequenced_ub":
                add_finding(
                    "evaluation_order",
                    "high",
                    note.line,
                    f"Unsequenced modification UB in `{note.function_name}`: {note.detail}.",
                    "Separate side effects into distinct statements in Rust.",
                    certainty="definite",
                    classification="DEFINITE_UB",
                    affected_expression=note.detail,
                    evidence=note.detail,
                    root_cause="Unsequenced scalar modifications",
                )
            elif note.category == "unspecified_order":
                add_finding(
                    "evaluation_order",
                    "low",
                    note.line,
                    f"Unspecified evaluation order in `{note.function_name}`: {note.detail}.",
                    "Rust evaluates operands left-to-right; extract call results into locals if order matters.",
                    certainty="potential",
                    classification="UNSPECIFIED_BEHAVIOUR",
                    affected_expression=note.detail,
                    evidence=note.detail,
                    root_cause="Unspecified subexpression evaluation order",
                )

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
                certainty="definite",
                classification="DEFINITE_UB",
                affected_expression="INT_MAX + ...",
                evidence="INT_MAX addition in source",
                root_cause="Signed integer overflow",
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
