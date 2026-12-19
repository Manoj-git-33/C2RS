"""Static Control-Flow, Data-Flow, Pointer-Alias, Side-Effect & Interprocedural Analyzer."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from clang import cindex

from models.analysis_models import (
    CallGraphEdge,
    ControlFlowProfile,
    DataFlowEdge,
    EvaluationOrderNote,
    FunctionSideEffects,
    IntegerSemanticEvent,
    PointerAliasInfo,
    SemanticAnalysisProfile,
)

IO_FUNCS = {
    "printf", "fprintf", "sprintf", "snprintf", "scanf", "fscanf", "sscanf",
    "puts", "fputs", "gets", "fgets", "getchar", "putchar", "fopen", "fclose",
    "fread", "fwrite", "getc", "putc", "getline", "perror",
}
ALLOC_FUNCS = {"malloc", "calloc", "realloc"}
EXIT_FUNCS = {"exit", "abort", "_Exit", "quick_exit"}

SIGNED_INT_KINDS = {
    cindex.TypeKind.CHAR_S,
    cindex.TypeKind.SCHAR,
    cindex.TypeKind.SHORT,
    cindex.TypeKind.INT,
    cindex.TypeKind.LONG,
    cindex.TypeKind.LONGLONG,
}
UNSIGNED_INT_KINDS = {
    cindex.TypeKind.CHAR_U,
    cindex.TypeKind.UCHAR,
    cindex.TypeKind.USHORT,
    cindex.TypeKind.UINT,
    cindex.TypeKind.ULONG,
    cindex.TypeKind.ULONGLONG,
}
ALL_INT_KINDS = SIGNED_INT_KINDS | UNSIGNED_INT_KINDS


@dataclass
class _CallSite:
    caller: str
    callee: str
    arg_vars: list[tuple[str, bool]]  # (var_name, is_addr_of)
    line: Optional[int]


class SemanticAnalyzer:
    """Extracts CFG metrics, path-sensitive data-flow, interprocedural aliases, integer/eval semantics, and side effects."""

    def analyze_tu(self, resolved: Path, tu: cindex.TranslationUnit) -> SemanticAnalysisProfile:
        global_vars: set[str] = set()
        for node in tu.cursor.get_children():
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                continue
            if node.kind == cindex.CursorKind.VAR_DECL and node.spelling:
                global_vars.add(node.spelling)

        cfgs: list[ControlFlowProfile] = []
        df_edges: list[DataFlowEdge] = []
        aliases: list[PointerAliasInfo] = []
        side_effects: list[FunctionSideEffects] = []
        call_graph: list[CallGraphEdge] = []
        int_events: list[IntegerSemanticEvent] = []
        eval_notes: list[EvaluationOrderNote] = []

        fn_param_lists: dict[str, list[str]] = {}
        fn_ptr_maps: dict[str, dict[str, PointerAliasInfo]] = {}
        call_sites: list[_CallSite] = []

        for node in tu.cursor.get_children():
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                continue
            if node.kind == cindex.CursorKind.FUNCTION_DECL and node.is_definition():
                self._analyze_function(
                    fn_node=node,
                    global_vars=global_vars,
                    cfgs=cfgs,
                    df_edges=df_edges,
                    aliases=aliases,
                    side_effects=side_effects,
                    call_graph=call_graph,
                    int_events=int_events,
                    eval_notes=eval_notes,
                    fn_param_lists=fn_param_lists,
                    fn_ptr_maps=fn_ptr_maps,
                    call_sites=call_sites,
                )

        self._propagate_interprocedural(
            side_effects=side_effects,
            fn_param_lists=fn_param_lists,
            fn_ptr_maps=fn_ptr_maps,
            call_sites=call_sites,
        )

        return SemanticAnalysisProfile(
            control_flow=cfgs,
            data_flow_edges=df_edges,
            pointer_aliases=aliases,
            side_effects=side_effects,
            call_graph=call_graph,
            integer_semantics=int_events,
            evaluation_order_notes=eval_notes,
        )

    @staticmethod
    def _pointer_depth(c_type: cindex.Type) -> int:
        depth = 0
        t = c_type.get_canonical()
        while t.kind == cindex.TypeKind.POINTER:
            depth += 1
            t = t.get_pointee().get_canonical()
        return depth

    @staticmethod
    def _is_volatile_any(c_type: cindex.Type) -> bool:
        cur = c_type
        for _ in range(5):
            if cur.is_volatile_qualified() or "volatile " in cur.spelling:
                return True
            canon = cur.get_canonical()
            if canon.is_volatile_qualified():
                return True
            if canon.kind == cindex.TypeKind.POINTER:
                cur = canon.get_pointee()
            else:
                break
        return False

    @staticmethod
    def _is_atomic_any(c_type: cindex.Type) -> bool:
        atomic_kind = getattr(cindex.TypeKind, "ATOMIC", None)
        cur = c_type
        for _ in range(5):
            canon = cur.get_canonical()
            if (atomic_kind is not None and canon.kind == atomic_kind) or "_Atomic" in cur.spelling:
                return True
            if canon.kind == cindex.TypeKind.POINTER:
                cur = canon.get_pointee()
            else:
                break
        return False

    @staticmethod
    def _extract_deref_base(tokens: list[str]) -> Optional[str]:
        """Extract base pointer name from `*p`, `**pp`, `*(*pp)`, `p[i]`, or `p->f`."""
        if not tokens:
            return None
        if tokens[0] == "*":
            for tok in tokens[1:]:
                if tok not in ("*", "(", ")"):
                    return tok
        if "->" in tokens:
            return tokens[0]
        if "[" in tokens and len(tokens) >= 2:
            return tokens[0]
        return None

    @staticmethod
    def _unwrap_implicit(node: cindex.Cursor) -> cindex.Cursor:
        """Unwrap libclang UNEXPOSED_EXPR (ImplicitCastExpr) to get the pre-cast operand."""
        cur = node
        while cur.kind == cindex.CursorKind.UNEXPOSED_EXPR:
            kids = list(cur.get_children())
            if not kids:
                break
            cur = kids[0]
        return cur

    @staticmethod
    def _extract_target(rhs_toks: list[str], rhs_str: str) -> str:
        if "&" in rhs_toks:
            idx = rhs_toks.index("&")
            if idx + 1 < len(rhs_toks):
                return rhs_toks[idx + 1]
        return rhs_str[:40]

    @staticmethod
    def _record_conversion(
        fn_name: str,
        src_type: cindex.Type,
        dst_type: cindex.Type,
        rhs_toks: list[str],
        line: Optional[int],
        int_events: list[IntegerSemanticEvent],
    ) -> None:
        sc = src_type.get_canonical()
        dc = dst_type.get_canonical()
        if sc.kind == cindex.TypeKind.INVALID or dc.kind == cindex.TypeKind.INVALID:
            return

        if sc.kind == cindex.TypeKind.ENUM and dc.kind in ALL_INT_KINDS:
            int_events.append(IntegerSemanticEvent(
                function_name=fn_name,
                category="enum_conversion",
                source_type=src_type.spelling,
                target_type=dst_type.spelling,
                line=line,
                detail="Enum value converted to integer",
            ))
            return

        if sc.kind in ALL_INT_KINDS and dc.kind in ALL_INT_KINDS:
            if (sc.kind in SIGNED_INT_KINDS) != (dc.kind in SIGNED_INT_KINDS):
                cat = (
                    "negative_to_unsigned"
                    if (dc.kind in UNSIGNED_INT_KINDS and "-" in rhs_toks)
                    else "signed_unsigned_conversion"
                )
                int_events.append(IntegerSemanticEvent(
                    function_name=fn_name,
                    category=cat,
                    source_type=src_type.spelling,
                    target_type=dst_type.spelling,
                    line=line,
                    detail=f"Signed/unsigned conversion from {src_type.spelling} to {dst_type.spelling}",
                ))
            src_sz = sc.get_size()
            dst_sz = dc.get_size()
            if src_sz > 0 and dst_sz > 0 and dst_sz < src_sz:
                int_events.append(IntegerSemanticEvent(
                    function_name=fn_name,
                    category="implicit_narrowing",
                    source_type=src_type.spelling,
                    target_type=dst_type.spelling,
                    line=line,
                    detail=f"Narrowing from {src_sz * 8}-bit to {dst_sz * 8}-bit",
                ))

    def _analyze_function(
        self,
        fn_node: cindex.Cursor,
        global_vars: set[str],
        cfgs: list[ControlFlowProfile],
        df_edges: list[DataFlowEdge],
        aliases: list[PointerAliasInfo],
        side_effects: list[FunctionSideEffects],
        call_graph: list[CallGraphEdge],
        int_events: list[IntegerSemanticEvent],
        eval_notes: list[EvaluationOrderNote],
        fn_param_lists: dict[str, list[str]],
        fn_ptr_maps: dict[str, dict[str, PointerAliasInfo]],
        call_sites: list[_CallSite],
    ) -> None:
        fn_name = fn_node.spelling
        ptr_params: set[str] = set()
        fn_ptr_vars: set[str] = set()
        param_names: list[str] = []

        for arg in fn_node.get_arguments():
            if arg.spelling:
                param_names.append(arg.spelling)
            canon = arg.type.get_canonical()
            if canon.kind == cindex.TypeKind.POINTER or "*" in arg.type.spelling:
                if arg.spelling:
                    ptr_params.add(arg.spelling)
                    if canon.get_pointee().get_canonical().kind in (
                        cindex.TypeKind.FUNCTIONPROTO,
                        cindex.TypeKind.FUNCTIONNOPROTO,
                    ):
                        fn_ptr_vars.add(arg.spelling)
        fn_param_lists[fn_name] = param_names

        max_depth = 0
        branch_count = 0
        loop_count = 0
        return_count = 0
        has_early_return = False
        unreachable_lines: list[int] = []

        mutated_globals: set[str] = set()
        mutated_static_locals: set[str] = set()
        mutated_ptr_params: set[str] = set()
        aliased_writes: set[str] = set()
        static_locals: set[str] = set()
        performs_io = False
        allocs_mem = False
        frees_mem = False
        accesses_volatile = False
        accesses_atomic = False
        is_recursive = False
        calls_exit_or_abort = False

        ptr_map: dict[str, PointerAliasInfo] = {}
        cond_stack: list[str] = []
        seen_eval_lines: set[tuple[int, str]] = set()

        def _check_eval_order(expr_node: cindex.Cursor) -> None:
            """Check a top-level expression for unsequenced scalar modifications or multi-call ordering."""
            mod_counts: dict[str, int] = {}
            read_vars: set[str] = set()
            call_count_in_expr = 0

            def walk_expr(n: cindex.Cursor) -> None:
                nonlocal call_count_in_expr
                k = n.kind
                if k == cindex.CursorKind.CALL_EXPR:
                    call_count_in_expr += 1
                elif k == cindex.CursorKind.UNARY_OPERATOR:
                    utoks = [t.spelling for t in n.get_tokens()]
                    if utoks and (utoks[0] in ("++", "--") or (len(utoks) > 1 and utoks[-1] in ("++", "--"))):
                        for sub in n.get_children():
                            if sub.kind == cindex.CursorKind.DECL_REF_EXPR and sub.spelling:
                                mod_counts[sub.spelling] = mod_counts.get(sub.spelling, 0) + 1
                elif k in (cindex.CursorKind.BINARY_OPERATOR, cindex.CursorKind.COMPOUND_ASSIGNMENT_OPERATOR):
                    kids = list(n.get_children())
                    if len(kids) == 2:
                        ltoks = [t.spelling for t in kids[0].get_tokens()]
                        ntoks = [t.spelling for t in n.get_tokens()]
                        op = ntoks[len(ltoks)] if 0 <= len(ltoks) < len(ntoks) else ""
                        if op in ("=", "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^="):
                            if kids[0].kind == cindex.CursorKind.DECL_REF_EXPR and kids[0].spelling:
                                mod_counts[kids[0].spelling] = mod_counts.get(kids[0].spelling, 0) + 1
                elif k == cindex.CursorKind.DECL_REF_EXPR and n.spelling:
                    read_vars.add(n.spelling)

                for c in n.get_children():
                    walk_expr(c)

            walk_expr(expr_node)
            line = expr_node.location.line if expr_node.location and expr_node.location.file else None
            for var, cnt in mod_counts.items():
                if cnt >= 2:
                    key = (line or 0, f"unseq:{var}")
                    if key not in seen_eval_lines:
                        seen_eval_lines.add(key)
                        eval_notes.append(EvaluationOrderNote(
                            function_name=fn_name,
                            category="unsequenced_ub",
                            line=line,
                            certainty="definite",
                            detail=f"Multiple unsequenced modifications to `{var}` in one expression",
                        ))
            if call_count_in_expr >= 2:
                key = (line or 0, "unspec_calls")
                if key not in seen_eval_lines:
                    seen_eval_lines.add(key)
                    eval_notes.append(EvaluationOrderNote(
                        function_name=fn_name,
                        category="unspecified_order",
                        line=line,
                        certainty="potential",
                        detail="Multiple function calls in expression have unspecified evaluation order in C",
                    ))

        def visit(cur: cindex.Cursor, depth: int, in_expr_root: bool = True) -> None:
            nonlocal max_depth, branch_count, loop_count, return_count, has_early_return
            nonlocal performs_io, allocs_mem, frees_mem, accesses_volatile, accesses_atomic
            nonlocal is_recursive, calls_exit_or_abort

            max_depth = max(max_depth, depth)
            kind = cur.kind
            toks = [t.spelling for t in cur.get_tokens()]
            line = cur.location.line if cur.location and cur.location.file else None

            if self._is_volatile_any(cur.type):
                accesses_volatile = True
            if self._is_atomic_any(cur.type):
                accesses_atomic = True

            # Unreachable statements after return/break/continue/goto inside a CompoundStmt
            if kind == cindex.CursorKind.COMPOUND_STMT:
                terminated = False
                for child in cur.get_children():
                    ck = child.kind
                    if terminated and ck not in (
                        cindex.CursorKind.LABEL_STMT,
                        cindex.CursorKind.CASE_STMT,
                        cindex.CursorKind.DEFAULT_STMT,
                    ):
                        if child.location and child.location.file:
                            unreachable_lines.append(child.location.line)
                    visit(child, depth, True)
                    if ck in (
                        cindex.CursorKind.RETURN_STMT,
                        cindex.CursorKind.BREAK_STMT,
                        cindex.CursorKind.CONTINUE_STMT,
                        cindex.CursorKind.GOTO_STMT,
                    ):
                        terminated = True
                return

            # Path-sensitive control-flow handling for IF_STMT
            if kind == cindex.CursorKind.IF_STMT:
                branch_count += 1
                kids = list(cur.get_children())
                if kids:
                    cond_str = " ".join(t.spelling for t in kids[0].get_tokens())[:40]
                    visit(kids[0], depth, True)
                    if len(kids) >= 2:
                        cond_stack.append(cond_str)
                        visit(kids[1], depth + 1, True)
                        cond_stack.pop()
                    if len(kids) >= 3:
                        cond_stack.append(f"!({cond_str})")
                        visit(kids[2], depth + 1, True)
                        cond_stack.pop()
                return

            next_depth = depth
            pushed_cond = False
            if kind in (cindex.CursorKind.CASE_STMT, cindex.CursorKind.DEFAULT_STMT):
                branch_count += 1
                next_depth = depth + 1
                cond_stack.append("switch_case" if kind == cindex.CursorKind.CASE_STMT else "switch_default")
                pushed_cond = True
            elif kind == cindex.CursorKind.CONDITIONAL_OPERATOR:
                branch_count += 1
                next_depth = depth + 1
            elif kind in (cindex.CursorKind.FOR_STMT, cindex.CursorKind.WHILE_STMT, cindex.CursorKind.DO_STMT):
                loop_count += 1
                next_depth = depth + 1
                cond_stack.append("loop")
                pushed_cond = True
            elif kind == cindex.CursorKind.RETURN_STMT:
                return_count += 1
                if depth > 0:
                    has_early_return = True

            # Variable decl -> storage class, data-flow, pointer alias, integer conversion
            if kind == cindex.CursorKind.VAR_DECL and cur.spelling:
                sc = getattr(cur, "storage_class", None)
                if sc == cindex.StorageClass.STATIC:
                    static_locals.add(cur.spelling)
                canon = cur.type.get_canonical()
                if (
                    canon.kind == cindex.TypeKind.POINTER
                    and canon.get_pointee().get_canonical().kind
                    in (cindex.TypeKind.FUNCTIONPROTO, cindex.TypeKind.FUNCTIONNOPROTO)
                ):
                    fn_ptr_vars.add(cur.spelling)

                init_children = [c for c in cur.get_children() if c.kind != cindex.CursorKind.TYPE_REF]
                if init_children:
                    rhs_node = init_children[-1]
                    rhs_orig = self._unwrap_implicit(rhs_node)
                    rhs_toks = [t.spelling for t in rhs_node.get_tokens()]
                    rhs_str = " ".join(rhs_toks)
                    df_edges.append(DataFlowEdge(
                        function_name=fn_name,
                        source=rhs_str[:40],
                        target=cur.spelling,
                        condition_context=" && ".join(cond_stack) if cond_stack else None,
                        certainty="conditional" if cond_stack else "definite",
                        line=line,
                    ))
                    self._record_conversion(fn_name, rhs_orig.type, cur.type, rhs_toks, line, int_events)
                    _check_eval_order(rhs_node)

                    p_depth = self._pointer_depth(cur.type)
                    if p_depth > 0:
                        target_name = self._extract_target(rhs_toks, rhs_str)
                        ptr_map[cur.spelling] = PointerAliasInfo(
                            function_name=fn_name,
                            pointer_var=cur.spelling,
                            points_to=target_name[:40],
                            pointer_depth=p_depth,
                            modified_via_deref=False,
                        )

            elif kind == cindex.CursorKind.CSTYLE_CAST_EXPR:
                kids = list(cur.get_children())
                src_t = kids[-1].type if kids else cur.type
                int_events.append(IntegerSemanticEvent(
                    function_name=fn_name,
                    category="explicit_cast",
                    source_type=src_t.spelling,
                    target_type=cur.type.spelling,
                    line=line,
                    detail=f"Explicit cast from {src_t.spelling} to {cur.type.spelling}",
                ))

            elif kind == cindex.CursorKind.UNARY_OPERATOR:
                if toks and (toks[0] in ("++", "--") or (len(toks) > 1 and toks[-1] in ("++", "--"))):
                    for sub in cur.get_children():
                        if sub.kind == cindex.CursorKind.DECL_REF_EXPR and sub.spelling:
                            if sub.spelling in static_locals:
                                mutated_static_locals.add(sub.spelling)
                            if sub.spelling in global_vars:
                                mutated_globals.add(sub.spelling)

            # Assignment / binary op -> data-flow, alias mutation, reassignment, integer semantics, side effects
            elif kind in (cindex.CursorKind.BINARY_OPERATOR, cindex.CursorKind.COMPOUND_ASSIGNMENT_OPERATOR):
                if in_expr_root:
                    _check_eval_order(cur)
                kids = list(cur.get_children())
                if len(kids) == 2:
                    lhs_toks = [t.spelling for t in kids[0].get_tokens()]
                    rhs_toks = [t.spelling for t in kids[1].get_tokens()]
                    lhs_len = len(lhs_toks)
                    op = toks[lhs_len] if 0 <= lhs_len < len(toks) else ""
                    if op in ("=", "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^="):
                        lhs_str = "".join(lhs_toks)
                        rhs_str = " ".join(rhs_toks)
                        df_edges.append(DataFlowEdge(
                            function_name=fn_name,
                            source=rhs_str[:40],
                            target=lhs_str[:40],
                            condition_context=" && ".join(cond_stack) if cond_stack else None,
                            certainty="conditional" if cond_stack else "definite",
                            line=line,
                        ))
                        if op == "=":
                            rhs_orig = self._unwrap_implicit(kids[1])
                            self._record_conversion(fn_name, rhs_orig.type, kids[0].type, rhs_toks, line, int_events)

                        for g in global_vars:
                            if g in lhs_toks:
                                mutated_globals.add(g)
                        for sl in static_locals:
                            if sl in lhs_toks:
                                mutated_static_locals.add(sl)

                        if op == "=" and lhs_str in ptr_map:
                            ptr_map[lhs_str].reassigned = True
                            new_target = self._extract_target(rhs_toks, rhs_str)[:40]
                            if new_target and new_target not in ptr_map[lhs_str].redirection_targets:
                                ptr_map[lhs_str].redirection_targets.append(new_target)

                        pname = self._extract_deref_base(lhs_toks)
                        if pname:
                            if pname in ptr_params:
                                mutated_ptr_params.add(pname)
                            if pname in ptr_map:
                                ptr_map[pname].modified_via_deref = True
                            if pname not in ptr_params:
                                aliased_writes.add(pname)
                    elif op in ("/", "%"):
                        int_events.append(IntegerSemanticEvent(
                            function_name=fn_name,
                            category="integer_division",
                            source_type=kids[0].type.spelling,
                            target_type=cur.type.spelling,
                            line=line,
                            detail=f"Division/modulo `{op}` on {kids[0].type.spelling} and {kids[1].type.spelling}",
                        ))
                    elif op in ("<<", ">>"):
                        int_events.append(IntegerSemanticEvent(
                            function_name=fn_name,
                            category="shift_operation",
                            source_type=kids[0].type.spelling,
                            target_type=cur.type.spelling,
                            line=line,
                            detail=f"Bitwise shift `{op}` on {kids[0].type.spelling}",
                        ))
                    elif op in ("+", "-", "*"):
                        l_orig = self._unwrap_implicit(kids[0])
                        r_orig = self._unwrap_implicit(kids[1])
                        l_canon = l_orig.type.get_canonical()
                        r_canon = r_orig.type.get_canonical()
                        if l_canon.kind in ALL_INT_KINDS and r_canon.kind in ALL_INT_KINDS:
                            if (l_canon.kind in SIGNED_INT_KINDS) != (r_canon.kind in SIGNED_INT_KINDS):
                                int_events.append(IntegerSemanticEvent(
                                    function_name=fn_name,
                                    category="signed_unsigned_conversion",
                                    source_type=r_orig.type.spelling,
                                    target_type=cur.type.spelling,
                                    line=line,
                                    detail=f"Mixed signed/unsigned arithmetic `{op}`",
                                ))
                            if l_canon.kind in (cindex.TypeKind.CHAR_S, cindex.TypeKind.CHAR_U) or r_canon.kind in (cindex.TypeKind.CHAR_S, cindex.TypeKind.CHAR_U):
                                int_events.append(IntegerSemanticEvent(
                                    function_name=fn_name,
                                    category="char_arithmetic",
                                    source_type=kids[0].type.spelling,
                                    target_type=cur.type.spelling,
                                    line=line,
                                    detail=f"Character arithmetic `{op}`",
                                ))

            # Function calls -> call graph, indirect calls, recursion, I/O, heap, exit
            elif kind == cindex.CursorKind.CALL_EXPR and cur.spelling:
                callee = cur.spelling
                args = list(cur.get_arguments())
                passes_ptr = any(
                    "&" in [t.spelling for t in a.get_tokens()]
                    or a.type.get_canonical().kind == cindex.TypeKind.POINTER
                    for a in args
                )
                is_indirect = callee in fn_ptr_vars
                if not is_indirect and cur.referenced is not None:
                    is_indirect = cur.referenced.kind != cindex.CursorKind.FUNCTION_DECL

                call_graph.append(CallGraphEdge(
                    caller=fn_name,
                    callee=callee,
                    argument_count=len(args),
                    passes_pointer_or_addr=passes_ptr,
                    is_indirect_call=is_indirect,
                    line=line,
                ))

                arg_vars: list[tuple[str, bool]] = []
                for a in args:
                    atoks = [t.spelling for t in a.get_tokens()]
                    if "&" in atoks:
                        idx = atoks.index("&")
                        vname = atoks[idx + 1] if idx + 1 < len(atoks) else ""
                        arg_vars.append((vname, True))
                    elif atoks:
                        arg_vars.append((atoks[0], False))
                    else:
                        arg_vars.append(("", False))
                call_sites.append(_CallSite(caller=fn_name, callee=callee, arg_vars=arg_vars, line=line))

                if callee == fn_name:
                    is_recursive = True
                if callee in IO_FUNCS:
                    performs_io = True
                if callee in ALLOC_FUNCS:
                    allocs_mem = True
                if callee == "free":
                    frees_mem = True
                if callee in EXIT_FUNCS:
                    calls_exit_or_abort = True

            for child in cur.get_children():
                child_is_root = kind not in (
                    cindex.CursorKind.BINARY_OPERATOR,
                    cindex.CursorKind.COMPOUND_ASSIGNMENT_OPERATOR,
                    cindex.CursorKind.VAR_DECL,
                )
                visit(child, next_depth, child_is_root)

            if pushed_cond:
                cond_stack.pop()

        visit(fn_node, 0, True)

        fn_ptr_maps[fn_name] = ptr_map
        aliases.extend(ptr_map.values())
        cfgs.append(ControlFlowProfile(
            function_name=fn_name,
            max_nesting_depth=max_depth,
            branch_count=branch_count,
            loop_count=loop_count,
            has_early_return=has_early_return or return_count > 1,
            cyclomatic_complexity=1 + branch_count + loop_count,
            unreachable_lines=sorted(set(unreachable_lines)),
        ))

        is_pure = not (
            mutated_globals
            or mutated_static_locals
            or mutated_ptr_params
            or aliased_writes
            or performs_io
            or allocs_mem
            or frees_mem
            or accesses_volatile
            or accesses_atomic
            or calls_exit_or_abort
        )
        side_effects.append(FunctionSideEffects(
            function_name=fn_name,
            mutates_globals=sorted(mutated_globals),
            mutates_static_locals=sorted(mutated_static_locals),
            mutates_pointer_params=sorted(mutated_ptr_params),
            aliased_writes=sorted(aliased_writes),
            performs_io=performs_io,
            allocates_memory=allocs_mem,
            frees_memory=frees_mem,
            accesses_volatile=accesses_volatile,
            accesses_atomic=accesses_atomic,
            is_recursive=is_recursive,
            calls_exit_or_abort=calls_exit_or_abort,
            is_pure=is_pure,
        ))

    @staticmethod
    def _propagate_interprocedural(
        side_effects: list[FunctionSideEffects],
        fn_param_lists: dict[str, list[str]],
        fn_ptr_maps: dict[str, dict[str, PointerAliasInfo]],
        call_sites: list[_CallSite],
    ) -> None:
        """Propagate callee side effects and pointer-parameter mutations to callers."""
        se_by_fn = {se.function_name: se for se in side_effects}

        changed = True
        while changed:
            changed = False
            for cs in call_sites:
                caller_se = se_by_fn.get(cs.caller)
                callee_se = se_by_fn.get(cs.callee)
                if not caller_se or not callee_se:
                    continue

                for g in callee_se.mutates_globals:
                    if g not in caller_se.mutates_globals:
                        caller_se.mutates_globals.append(g)
                        changed = True
                for flag in (
                    "performs_io",
                    "allocates_memory",
                    "frees_memory",
                    "accesses_volatile",
                    "accesses_atomic",
                    "calls_exit_or_abort",
                ):
                    if getattr(callee_se, flag) and not getattr(caller_se, flag):
                        setattr(caller_se, flag, True)
                        changed = True

                # Map callee mutated_pointer_params back to caller arguments
                callee_params = fn_param_lists.get(cs.callee, [])
                caller_params = set(fn_param_lists.get(cs.caller, []))
                caller_ptrs = fn_ptr_maps.get(cs.caller, {})

                for idx, param_name in enumerate(callee_params):
                    if param_name in callee_se.mutates_pointer_params and idx < len(cs.arg_vars):
                        arg_var, _ = cs.arg_vars[idx]
                        if not arg_var:
                            continue
                        if arg_var in caller_params and arg_var not in caller_se.mutates_pointer_params:
                            caller_se.mutates_pointer_params.append(arg_var)
                            changed = True
                        if arg_var in caller_ptrs and not caller_ptrs[arg_var].modified_via_deref:
                            caller_ptrs[arg_var].modified_via_deref = True
                            changed = True
                        if arg_var not in caller_se.aliased_writes:
                            caller_se.aliased_writes.append(arg_var)
                            changed = True

                new_pure = not (
                    caller_se.mutates_globals
                    or caller_se.mutates_static_locals
                    or caller_se.mutates_pointer_params
                    or caller_se.aliased_writes
                    or caller_se.performs_io
                    or caller_se.allocates_memory
                    or caller_se.frees_memory
                    or caller_se.accesses_volatile
                    or caller_se.accesses_atomic
                    or caller_se.calls_exit_or_abort
                )
                if caller_se.is_pure != new_pure:
                    caller_se.is_pure = new_pure
                    changed = True
