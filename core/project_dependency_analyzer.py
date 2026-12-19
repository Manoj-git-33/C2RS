"""Project-wide dependency analyzer for multi-file C projects."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from models.analysis_models import CAnalysisReport


class ProjectDependencyGraph(BaseModel):
    """Structured dependency map of a multi-file C project."""

    c_files: list[str] = Field(default_factory=list)
    h_files: list[str] = Field(default_factory=list)
    local_includes: dict[str, list[str]] = Field(default_factory=dict)
    system_includes: dict[str, list[str]] = Field(default_factory=dict)
    header_declarations: dict[str, list[str]] = Field(default_factory=dict)
    function_definitions: dict[str, str] = Field(default_factory=dict)
    cross_file_calls: dict[str, list[str]] = Field(default_factory=dict)
    type_definitions: dict[str, str] = Field(default_factory=dict)
    type_dependencies: dict[str, list[str]] = Field(default_factory=dict)
    global_variables: list[str] = Field(default_factory=list)
    duplicate_declarations: list[str] = Field(default_factory=list)
    circular_dependencies: list[list[str]] = Field(default_factory=list)
    module_order: list[str] = Field(default_factory=list)
    cargo_dependencies: list[str] = Field(default_factory=list)
    external_libraries: list[str] = Field(default_factory=list)
    compiler_flags: list[str] = Field(default_factory=list)
    defines: list[str] = Field(default_factory=list)
    build_files: list[str] = Field(default_factory=list)
    unsupported_dependencies: list[str] = Field(default_factory=list)


class ProjectDependencyAnalyzer:
    """Analyzes headers, function ownership, cross-file calls, globals, and cycles."""

    def analyze(
        self,
        c_files: list[Path],
        h_files: list[Path],
        analyses: list[CAnalysisReport],
        build_config: Optional[dict] = None,
    ) -> ProjectDependencyGraph:
        local_includes: dict[str, list[str]] = {}
        system_includes: dict[str, list[str]] = {}
        header_declarations: dict[str, list[str]] = {}
        type_definitions: dict[str, str] = {}
        global_vars: set[str] = set()

        for path in h_files + c_files:
            text = path.read_text(encoding="utf-8", errors="replace")
            local_incs = re.findall(r'^\s*#\s*include\s*"([^"]+)"', text, re.MULTILINE)
            sys_incs = re.findall(r"^\s*#\s*include\s*<([^>]+)>", text, re.MULTILINE)
            local_includes[path.name] = sorted(set(Path(inc).name for inc in local_incs))
            system_includes[path.name] = sorted(set(sys_incs))

            if path.suffix.lower() == ".h":
                decls: list[str] = []
                for match in re.finditer(
                    r"^\s*(?:extern\s+)?[A-Za-z_][A-Za-z0-9_\s\*]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\([^;]*\)\s*;",
                    text,
                    re.MULTILINE,
                ):
                    decls.append(match.group(1))
                for match in re.finditer(
                    r"^\s*extern\s+[A-Za-z_][A-Za-z0-9_\s\*]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*;",
                    text,
                    re.MULTILINE,
                ):
                    global_vars.add(match.group(1))
                    decls.append(f"extern {match.group(1)}")
                for match in re.finditer(
                    r"\b(?:typedef\s+)?(?:struct|union|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\b",
                    text,
                ):
                    type_definitions.setdefault(match.group(1), path.name)
                for match in re.finditer(
                    r"\btypedef\b[^;]*\b([A-Za-z_][A-Za-z0-9_]*)\s*;",
                    text,
                ):
                    type_definitions.setdefault(match.group(1), path.name)
                header_declarations[path.name] = decls

        # Map defined functions -> defining .c file, and collect global variables & type defs
        fn_defs: dict[str, str] = {}
        type_deps: dict[str, list[str]] = {}
        for report in analyses:
            for fn_name in report.functions:
                fn_defs[fn_name] = report.file
            for s in report.structs + report.enums:
                type_definitions.setdefault(s, report.file)
            for td in report.type_profile.typedefs:
                type_definitions.setdefault(td.alias, report.file)
            for var in report.variable_details:
                if var.scope == "global" and var.name:
                    global_vars.add(var.name)

            # Record cross-file type dependencies used in this .c file
            used_types: list[str] = []
            for dt in report.data_types:
                clean_dt = dt.replace("const ", "").replace("volatile ", "").replace("struct ", "").replace("enum ", "").strip()
                owner = type_definitions.get(clean_dt)
                if owner and owner != report.file:
                    entry = f"{clean_dt} -> {owner}"
                    if entry not in used_types:
                        used_types.append(entry)
            if used_types:
                type_deps[report.file] = used_types

        # Map cross-file function calls & module-to-module edges
        cross_calls: dict[str, list[str]] = {}
        module_edges: dict[str, set[str]] = {c.name: set() for c in c_files}
        for report in analyses:
            calls_from_file: list[str] = []
            for fn_info in report.function_details:
                for callee in fn_info.calls:
                    owner = fn_defs.get(callee)
                    if owner and owner != report.file:
                        entry = f"{callee} -> {owner}"
                        if entry not in calls_from_file:
                            calls_from_file.append(entry)
                        module_edges[report.file].add(owner)
            if calls_from_file:
                cross_calls[report.file] = calls_from_file

        # Detect duplicate/conflicting header declarations
        decl_sigs: dict[str, tuple[str, str]] = {}
        duplicate_decls: list[str] = []
        for h_path in h_files:
            htext = h_path.read_text(encoding="utf-8", errors="replace")
            for match in re.finditer(
                r"^\s*(?:extern\s+)?([A-Za-z_][A-Za-z0-9_\s\*]+?)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^;]*)\)\s*;",
                htext,
                re.MULTILINE,
            ):
                sig = f"{' '.join(match.group(1).split())}({ ' '.join(match.group(3).split()) })"
                fname = match.group(2)
                if fname in decl_sigs and decl_sigs[fname][0] != sig:
                    duplicate_decls.append(
                        f"Conflicting declaration of `{fname}` in {h_path.name} vs {decl_sigs[fname][1]}"
                    )
                else:
                    decl_sigs[fname] = (sig, h_path.name)

        # Detect circular dependencies across both #include graph and module call graph
        cycles = self._find_cycles({k: set(v) for k, v in local_includes.items()})
        cycles.extend(self._find_cycles(module_edges))

        # Topological order of .c modules (dependencies before callers)
        module_order = self._topological_order(
            [c.name for c in c_files], module_edges
        )

        bcfg = build_config or {}
        local_h_names = {h.name for h in h_files}
        ext_libs: set[str] = set(bcfg.get("external_libs", []))
        for report in analyses:
            for lib in report.external_libraries:
                if Path(lib).name not in local_h_names:
                    ext_libs.add(lib)
        unsupported_deps = sorted(
            lib for lib in ext_libs if lib not in {"m", "math.h"}
        )

        return ProjectDependencyGraph(
            c_files=[c.name for c in c_files],
            h_files=[h.name for h in h_files],
            local_includes=local_includes,
            system_includes=system_includes,
            header_declarations=header_declarations,
            function_definitions=fn_defs,
            cross_file_calls=cross_calls,
            type_definitions=type_definitions,
            type_dependencies=type_deps,
            global_variables=sorted(global_vars),
            duplicate_declarations=duplicate_decls,
            circular_dependencies=cycles,
            module_order=module_order,
            cargo_dependencies=[],
            external_libraries=sorted(ext_libs),
            compiler_flags=list(bcfg.get("compiler_flags", [])),
            defines=list(bcfg.get("defines", [])),
            build_files=list(bcfg.get("build_files", [])),
            unsupported_dependencies=unsupported_deps,
        )

    @staticmethod
    def _find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
        cycles: list[list[str]] = []
        state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done
        stack: list[str] = []

        def dfs(node: str) -> None:
            state[node] = 1
            stack.append(node)
            for nxt in sorted(graph.get(node, set())):
                if nxt not in graph:
                    continue
                nxt_state = state.get(nxt, 0)
                if nxt_state == 1:
                    idx = stack.index(nxt)
                    cycles.append(stack[idx:] + [nxt])
                elif nxt_state == 0:
                    dfs(nxt)
            stack.pop()
            state[node] = 2

        for n in sorted(graph):
            if state.get(n, 0) == 0:
                dfs(n)
        return cycles

    @staticmethod
    def _topological_order(nodes: list[str], deps: dict[str, set[str]]) -> list[str]:
        visited: set[str] = set()
        visiting: set[str] = set()
        order: list[str] = []

        def dfs(node: str) -> None:
            if node in visited or node in visiting:
                return
            visiting.add(node)
            for dep in sorted(deps.get(node, set())):
                if dep in deps:
                    dfs(dep)
            visiting.remove(node)
            visited.add(node)
            order.append(node)

        for n in nodes:
            dfs(n)
        return order
