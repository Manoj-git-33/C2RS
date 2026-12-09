"""Clang-based C AST parser using libclang."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from clang import cindex

from models.analysis_models import (
    CAnalysisReport,
    DiagnosticInfo,
    FunctionInfo,
    VariableInfo,
)

logger = logging.getLogger(__name__)

IO_FUNCTIONS = {
    "printf",
    "fprintf",
    "sprintf",
    "snprintf",
    "scanf",
    "fscanf",
    "sscanf",
    "puts",
    "fputs",
    "gets",
    "fgets",
    "getchar",
    "putchar",
    "fopen",
    "fclose",
    "fread",
    "fwrite",
}

MEMORY_FUNCTIONS = {"malloc", "calloc", "realloc", "free"}
NONDETERMINISTIC_FUNCTIONS = {"rand", "srand", "time", "clock", "random"}


class ClangParser:
    """Extracts structured AST metadata from a C source file via libclang."""

    def __init__(self, clang_args: Optional[list[str]] = None) -> None:
        self.clang_args = clang_args or ["-std=c11"]

    def parse_file(self, file_path: Path) -> CAnalysisReport:
        """Parse a C file and return a structured CAnalysisReport without modifying it."""
        resolved = file_path.resolve()
        if not resolved.exists():
            raise FileNotFoundError(f"C source file not found: {resolved}")

        source_text = resolved.read_text(encoding="utf-8", errors="replace")
        index = cindex.Index.create()
        tu = index.parse(
            str(resolved),
            args=self.clang_args,
            options=cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD,
        )

        diagnostics: list[DiagnosticInfo] = []
        has_fatal_or_error = False
        for diag in tu.diagnostics:
            sev_map = {
                cindex.Diagnostic.Ignored: "note",
                cindex.Diagnostic.Note: "note",
                cindex.Diagnostic.Warning: "warning",
                cindex.Diagnostic.Error: "error",
                cindex.Diagnostic.Fatal: "fatal",
            }
            severity = sev_map.get(diag.severity, "error")
            if severity in ("error", "fatal"):
                # Missing system headers on Windows without MinGW/LLVM SDK shouldn't hide AST
                if "file not found" not in diag.spelling.lower():
                    has_fatal_or_error = True
            loc = diag.location
            diagnostics.append(
                DiagnosticInfo(
                    severity=severity,  # type: ignore[arg-type]
                    message=diag.spelling,
                    line=loc.line if loc and loc.file else None,
                    column=loc.column if loc and loc.file else None,
                )
            )

        functions: list[FunctionInfo] = []
        variables: list[VariableInfo] = []
        data_types: set[str] = set()
        structs: set[str] = set()
        enums: set[str] = set()
        constructs: set[str] = set()
        io_ops: set[str] = set()
        macros: set[str] = set()
        dependencies: set[str] = set()
        external_libs: set[str] = set()
        error_patterns: set[str] = set()
        migration_risks: set[str] = set()
        unsupported: set[str] = set()

        has_pointers = False
        has_dynamic_memory = False
        has_nondeterminism = False

        # Extract #include and #define from source text reliably even if system headers are absent
        for match in re.finditer(r'^\s*#\s*include\s*[<"]([^>"]+)[>"]', source_text, re.MULTILINE):
            header = match.group(1)
            dependencies.add(header)
            if header not in {
                "stdio.h",
                "stdlib.h",
                "string.h",
                "math.h",
                "stdbool.h",
                "stdint.h",
                "ctype.h",
                "limits.h",
                "float.h",
                "time.h",
            }:
                external_libs.add(header)

        for match in re.finditer(r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)", source_text, re.MULTILINE):
            macros.add(match.group(1))
            constructs.add("macros")

        def visit(node: cindex.Cursor, current_fn: Optional[FunctionInfo] = None) -> None:
            nonlocal has_pointers, has_dynamic_memory, has_nondeterminism

            # Only inspect nodes from the target file
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                return

            kind = node.kind

            if kind == cindex.CursorKind.FUNCTION_DECL and node.is_definition():
                constructs.add("functions")
                params = [
                    f"{arg.type.spelling} {arg.spelling}".strip()
                    for arg in node.get_arguments()
                ]
                fn_info = FunctionInfo(
                    name=node.spelling,
                    return_type=node.result_type.spelling,
                    parameters=params,
                    line_start=node.extent.start.line,
                    line_end=node.extent.end.line,
                )
                functions.append(fn_info)
                data_types.add(node.result_type.spelling)
                for child in node.get_children():
                    visit(child, fn_info)
                return

            if kind == cindex.CursorKind.VAR_DECL:
                type_spelling = node.type.spelling
                is_ptr = "*" in type_spelling or node.type.kind == cindex.TypeKind.POINTER
                is_arr = "[" in type_spelling or node.type.kind in (
                    cindex.TypeKind.CONSTANTARRAY,
                    cindex.TypeKind.INCOMPLETEARRAY,
                    cindex.TypeKind.VARIABLEARRAY,
                )
                if is_ptr:
                    has_pointers = True
                    constructs.add("pointers")
                if is_arr:
                    constructs.add("arrays")
                data_types.add(type_spelling.replace("*", "").strip())
                scope = "local" if current_fn else "global"
                variables.append(
                    VariableInfo(
                        name=node.spelling,
                        data_type=type_spelling,
                        scope=scope,  # type: ignore[arg-type]
                        is_pointer=is_ptr,
                        is_array=is_arr,
                    )
                )

            elif kind == cindex.CursorKind.PARM_DECL:
                type_spelling = node.type.spelling
                is_ptr = "*" in type_spelling or node.type.kind == cindex.TypeKind.POINTER
                is_arr = "[" in type_spelling
                if is_ptr:
                    has_pointers = True
                    constructs.add("pointers")
                if is_arr:
                    constructs.add("arrays")
                data_types.add(type_spelling.replace("*", "").strip())

            elif kind == cindex.CursorKind.STRUCT_DECL and node.spelling:
                structs.add(node.spelling)
                constructs.add("structs")

            elif kind == cindex.CursorKind.ENUM_DECL and node.spelling:
                enums.add(node.spelling)
                constructs.add("enums")

            elif kind in (
                cindex.CursorKind.FOR_STMT,
                cindex.CursorKind.WHILE_STMT,
                cindex.CursorKind.DO_STMT,
            ):
                constructs.add("loops")

            elif kind in (cindex.CursorKind.IF_STMT, cindex.CursorKind.SWITCH_STMT):
                constructs.add("conditionals")

            elif kind == cindex.CursorKind.CALL_EXPR:
                callee = node.spelling
                if callee:
                    if current_fn and callee not in current_fn.calls:
                        current_fn.calls.append(callee)
                    if callee in IO_FUNCTIONS:
                        io_ops.add(callee)
                        constructs.add("io")
                    if callee in MEMORY_FUNCTIONS:
                        has_dynamic_memory = True
                        constructs.add("dynamic_memory")
                    if callee in NONDETERMINISTIC_FUNCTIONS:
                        has_nondeterminism = True
                    if callee in {"exit", "abort", "perror", "strerror"}:
                        error_patterns.add(callee)
                    if callee in {"setjmp", "longjmp"}:
                        unsupported.add(f"{callee} (non-local jump)")

            elif kind == cindex.CursorKind.GOTO_STMT:
                unsupported.add("goto statement")
                migration_risks.add("goto statements require control-flow restructuring in Rust")

            elif kind == cindex.CursorKind.UNION_DECL:
                unsupported.add("union")
                migration_risks.add("C unions require unsafe or enum refactoring in Rust")

            for child in node.get_children():
                visit(child, current_fn)

        visit(tu.cursor)

        # Fallback regex extraction for calls when headers are missing in libclang
        for fn_name in IO_FUNCTIONS:
            if re.search(rf"\b{fn_name}\s*\(", source_text):
                io_ops.add(fn_name)
                constructs.add("io")
        for fn_name in MEMORY_FUNCTIONS:
            if re.search(rf"\b{fn_name}\s*\(", source_text):
                has_dynamic_memory = True
                constructs.add("dynamic_memory")
        for fn_name in NONDETERMINISTIC_FUNCTIONS:
            if re.search(rf"\b{fn_name}\s*\(", source_text):
                has_nondeterminism = True

        if has_pointers:
            migration_risks.add("Pointer semantics require safe Rust references/slices or raw pointers")
        if has_dynamic_memory:
            migration_risks.add("Manual malloc/free must be replaced with Rust ownership (Vec/Box)")
        if has_nondeterminism:
            migration_risks.add("Program uses nondeterministic functions; exact output matching may vary")

        complexity = "basic"
        if has_dynamic_memory or unsupported or len(structs) > 0:
            complexity = "advanced"
        elif has_pointers or "arrays" in constructs or len(functions) > 2:
            complexity = "intermediate"

        fn_names = [f.name for f in functions]
        var_names = list(dict.fromkeys(v.name for v in variables if v.name))

        return CAnalysisReport(
            file=resolved.name,
            file_path=str(resolved),
            functions=fn_names,
            function_details=functions,
            variables=var_names,
            variable_details=variables,
            data_types=sorted(t for t in data_types if t),
            structs=sorted(structs),
            enums=sorted(enums),
            constructs=sorted(constructs),
            dependencies=sorted(dependencies),
            external_libraries=sorted(external_libs),
            macros=sorted(macros),
            io_operations=sorted(io_ops),
            error_handling_patterns=sorted(error_patterns),
            pointers=has_pointers,
            dynamic_memory=has_dynamic_memory,
            has_nondeterminism=has_nondeterminism,
            complexity=complexity,  # type: ignore[arg-type]
            migration_risks=sorted(migration_risks),
            unsupported_constructs=sorted(unsupported),
            parse_diagnostics=diagnostics,
            parse_success=not has_fatal_or_error,
        )
