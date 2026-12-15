"""Static Control-Flow, Data-Flow, Pointer-Alias, Side-Effect & Interprocedural Analyzer."""

from __future__ import annotations

from pathlib import Path

from clang import cindex

from models.analysis_models import (
    CallGraphEdge,
    ControlFlowProfile,
    DataFlowEdge,
    FunctionSideEffects,
    PointerAliasInfo,
    SemanticAnalysisProfile,
)

IO_FUNCS = {
    "printf", "fprintf", "sprintf", "snprintf", "scanf", "fscanf", "sscanf",
    "puts", "fputs", "gets", "fgets", "getchar", "putchar", "fopen", "fclose",
}
ALLOC_FUNCS = {"malloc", "calloc", "realloc"}


class SemanticAnalyzer:
    """Extracts CFG metrics, data-flow edges, pointer aliases, side effects, and call graph."""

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
                )

        return SemanticAnalysisProfile(
            control_flow=cfgs,
            data_flow_edges=df_edges,
            pointer_aliases=aliases,
            side_effects=side_effects,
            call_graph=call_graph,
        )

    def _analyze_function(
        self,
        fn_node: cindex.Cursor,
        global_vars: set[str],
        cfgs: list[ControlFlowProfile],
        df_edges: list[DataFlowEdge],
        aliases: list[PointerAliasInfo],
        side_effects: list[FunctionSideEffects],
        call_graph: list[CallGraphEdge],
    ) -> None:
        fn_name = fn_node.spelling
        ptr_params: set[str] = set()
        for arg in fn_node.get_arguments():
            if arg.type.kind == cindex.TypeKind.POINTER or "*" in arg.type.spelling:
                if arg.spelling:
                    ptr_params.add(arg.spelling)

        max_depth = 0
        branch_count = 0
        loop_count = 0
        return_count = 0

        mutated_globals: set[str] = set()
        mutated_ptr_params: set[str] = set()
        performs_io = False
        allocs_mem = False
        frees_mem = False
        ptr_map: dict[str, PointerAliasInfo] = {}

        def visit(cur: cindex.Cursor, depth: int) -> None:
            nonlocal max_depth, branch_count, loop_count, return_count
            nonlocal performs_io, allocs_mem, frees_mem

            max_depth = max(max_depth, depth)
            kind = cur.kind
            toks = [t.spelling for t in cur.get_tokens()]

            next_depth = depth
            if kind in (cindex.CursorKind.IF_STMT, cindex.CursorKind.CASE_STMT, cindex.CursorKind.DEFAULT_STMT):
                branch_count += 1
                next_depth = depth + 1
            elif kind in (cindex.CursorKind.FOR_STMT, cindex.CursorKind.WHILE_STMT, cindex.CursorKind.DO_STMT):
                loop_count += 1
                next_depth = depth + 1
            elif kind == cindex.CursorKind.RETURN_STMT:
                return_count += 1

            # Variable init -> data-flow & pointer alias
            if kind == cindex.CursorKind.VAR_DECL and cur.spelling:
                init_children = [c for c in cur.get_children() if c.kind != cindex.CursorKind.TYPE_REF]
                if init_children:
                    rhs_toks = [t.spelling for t in init_children[-1].get_tokens()]
                    rhs_str = " ".join(rhs_toks)
                    df_edges.append(
                        DataFlowEdge(function_name=fn_name, source=rhs_str[:40], target=cur.spelling)
                    )
                    if cur.type.kind == cindex.TypeKind.POINTER or "*" in cur.type.spelling:
                        target_name = rhs_str
                        if "&" in rhs_toks:
                            idx = rhs_toks.index("&")
                            if idx + 1 < len(rhs_toks):
                                target_name = rhs_toks[idx + 1]
                        ptr_map[cur.spelling] = PointerAliasInfo(
                            function_name=fn_name,
                            pointer_var=cur.spelling,
                            points_to=target_name[:40],
                            modified_via_deref=False,
                        )

            # Assignment / compound assignment -> data-flow, alias mutation, side effects
            elif kind in (cindex.CursorKind.BINARY_OPERATOR, cindex.CursorKind.COMPOUND_ASSIGNMENT_OPERATOR):
                kids = list(cur.get_children())
                if len(kids) == 2:
                    lhs_toks = [t.spelling for t in kids[0].get_tokens()]
                    rhs_toks = [t.spelling for t in kids[1].get_tokens()]
                    lhs_len = len(lhs_toks)
                    op = toks[lhs_len] if 0 <= lhs_len < len(toks) else ""
                    if op in ("=", "+=", "-=", "*=", "/=", "%=", "|=", "&=", "^="):
                        lhs_str = "".join(lhs_toks)
                        rhs_str = " ".join(rhs_toks)
                        df_edges.append(
                            DataFlowEdge(function_name=fn_name, source=rhs_str[:40], target=lhs_str[:40])
                        )
                        # Check global mutation
                        for g in global_vars:
                            if g in lhs_toks:
                                mutated_globals.add(g)
                        # Check pointer dereference mutation (*p = ... or p->f = ... or p[i] = ...)
                        if lhs_toks and lhs_toks[0] == "*" and len(lhs_toks) >= 2:
                            pname = lhs_toks[1]
                            if pname in ptr_params:
                                mutated_ptr_params.add(pname)
                            if pname in ptr_map:
                                ptr_map[pname].modified_via_deref = True
                        elif "->" in lhs_toks and lhs_toks[0] in ptr_params:
                            mutated_ptr_params.add(lhs_toks[0])

            # Function calls -> call graph & I/O / heap side effects
            elif kind == cindex.CursorKind.CALL_EXPR and cur.spelling:
                callee = cur.spelling
                args = list(cur.get_arguments())
                passes_ptr = any(
                    "&" in [t.spelling for t in a.get_tokens()]
                    or a.type.kind == cindex.TypeKind.POINTER
                    for a in args
                )
                call_graph.append(
                    CallGraphEdge(
                        caller=fn_name,
                        callee=callee,
                        argument_count=len(args),
                        passes_pointer_or_addr=passes_ptr,
                    )
                )
                if callee in IO_FUNCS:
                    performs_io = True
                if callee in ALLOC_FUNCS:
                    allocs_mem = True
                if callee == "free":
                    frees_mem = True

            for child in cur.get_children():
                visit(child, next_depth)

        visit(fn_node, 0)

        aliases.extend(ptr_map.values())
        cfgs.append(
            ControlFlowProfile(
                function_name=fn_name,
                max_nesting_depth=max_depth,
                branch_count=branch_count,
                loop_count=loop_count,
                has_early_return=return_count > 1,
                cyclomatic_complexity=1 + branch_count + loop_count,
            )
        )
        is_pure = not (
            mutated_globals
            or mutated_ptr_params
            or performs_io
            or allocs_mem
            or frees_mem
        )
        side_effects.append(
            FunctionSideEffects(
                function_name=fn_name,
                mutates_globals=sorted(mutated_globals),
                mutates_pointer_params=sorted(mutated_ptr_params),
                performs_io=performs_io,
                allocates_memory=allocs_mem,
                frees_memory=frees_mem,
                is_pure=is_pure,
            )
        )
