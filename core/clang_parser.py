"""Clang-based C AST parser using libclang."""

from __future__ import annotations

import logging
import platform
import re
from pathlib import Path
from typing import Optional

from clang import cindex

from core.semantic_analyzer import SemanticAnalyzer
from core.ub_analyzer import UBAnalyzer
from models.analysis_models import (
    ArrayTypeInfo,
    CAnalysisReport,
    DiagnosticInfo,
    EnumDetailInfo,
    FunctionInfo,
    IntegerTypeInfo,
    MemorySafetyProfile,
    PlatformTargetInfo,
    StructFieldInfo,
    StructLayoutInfo,
    TypeAnalysisProfile,
    TypedefInfo,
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
        function_declarations: list[str] = []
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

        pointer_decls: list[str] = []
        pointer_deref_count = 0
        address_of_count = 0
        alloc_funcs: set[str] = set()
        alloc_count = 0
        dealloc_count = 0
        pointer_arithmetic = False

        struct_layouts: list[StructLayoutInfo] = []
        union_layouts: list[StructLayoutInfo] = []
        enum_details: list[EnumDetailInfo] = []
        typedef_details: list[TypedefInfo] = []
        array_details: list[ArrayTypeInfo] = []
        fn_pointers: list[str] = []
        void_pointers: list[str] = []
        float_types: list[str] = []
        char_strings: list[str] = []
        const_quals: list[str] = []
        volatile_quals: list[str] = []
        int_types_seen: dict[str, IntegerTypeInfo] = {}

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
            nonlocal pointer_deref_count, address_of_count, alloc_count, dealloc_count, pointer_arithmetic

            # Only inspect nodes from the target file
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                return

            kind = node.kind

            if kind == cindex.CursorKind.FUNCTION_DECL:
                if not node.is_definition():
                    if node.spelling and node.spelling not in function_declarations:
                        function_declarations.append(node.spelling)
                    return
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
                    pointer_decls.append(f"{type_spelling} {node.spelling}".strip())
                if is_arr:
                    constructs.add("arrays")
                    array_details.append(self._extract_array_info(node.spelling, node.type))
                self._record_qualifiers_and_ints(
                    node.spelling, node.type, const_quals, volatile_quals, fn_pointers, int_types_seen,
                    void_pointers, float_types, char_strings,
                )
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
                    pointer_decls.append(f"{type_spelling} {node.spelling}".strip())
                if is_arr:
                    constructs.add("arrays")
                    array_details.append(self._extract_array_info(node.spelling, node.type))
                self._record_qualifiers_and_ints(
                    node.spelling, node.type, const_quals, volatile_quals, fn_pointers, int_types_seen,
                    void_pointers, float_types, char_strings,
                )
                data_types.add(type_spelling.replace("*", "").strip())
                if node.spelling:
                    variables.append(
                        VariableInfo(
                            name=node.spelling,
                            data_type=type_spelling,
                            scope="parameter",
                            is_pointer=is_ptr,
                            is_array=is_arr,
                        )
                    )

            elif kind == cindex.CursorKind.STRUCT_DECL and node.is_definition():
                sname = node.spelling or "<anonymous_struct>"
                if node.spelling:
                    structs.add(node.spelling)
                constructs.add("structs")
                struct_layouts.append(self._extract_struct_layout(sname, node, is_union=False))

            elif kind == cindex.CursorKind.ENUM_DECL and node.is_definition():
                ename = node.spelling or "<anonymous_enum>"
                if node.spelling:
                    enums.add(node.spelling)
                constructs.add("enums")
                enum_details.append(self._extract_enum_detail(ename, node))

            elif kind == cindex.CursorKind.TYPEDEF_DECL and node.spelling:
                underlying = node.underlying_typedef_type.get_canonical().spelling
                typedef_details.append(TypedefInfo(alias=node.spelling, underlying_type=underlying))
                constructs.add("typedefs")

            elif kind in (
                cindex.CursorKind.FOR_STMT,
                cindex.CursorKind.WHILE_STMT,
                cindex.CursorKind.DO_STMT,
            ):
                constructs.add("loops")

            elif kind in (cindex.CursorKind.IF_STMT, cindex.CursorKind.SWITCH_STMT):
                constructs.add("conditionals")

            elif kind == cindex.CursorKind.UNARY_OPERATOR:
                toks = [t.spelling for t in node.get_tokens()]
                if toks:
                    if toks[0] == "*":
                        pointer_deref_count += 1
                    elif toks[0] == "&":
                        address_of_count += 1
                    elif toks[0] in ("++", "--") or (len(toks) > 1 and toks[-1] in ("++", "--")):
                        if node.type.kind == cindex.TypeKind.POINTER:
                            pointer_arithmetic = True

            elif kind == cindex.CursorKind.BINARY_OPERATOR:
                if node.type.kind == cindex.TypeKind.POINTER:
                    b_kids = list(node.get_children())
                    b_toks = [t.spelling for t in node.get_tokens()]
                    if len(b_kids) == 2:
                        lhs_len = len(list(b_kids[0].get_tokens()))
                        op = b_toks[lhs_len] if 0 <= lhs_len < len(b_toks) else ""
                        if op in ("+", "-", "+=", "-="):
                            pointer_arithmetic = True

            elif kind == cindex.CursorKind.MEMBER_REF_EXPR:
                toks = [t.spelling for t in node.get_tokens()]
                if "->" in toks:
                    pointer_deref_count += 1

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
                        if callee in {"malloc", "calloc", "realloc"}:
                            alloc_funcs.add(callee)
                            alloc_count += 1
                        elif callee == "free":
                            dealloc_count += 1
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
                if node.is_definition():
                    uname = node.spelling or "<anonymous_union>"
                    union_layouts.append(self._extract_struct_layout(uname, node, is_union=True))

            for child in node.get_children():
                visit(child, current_fn)

        visit(tu.cursor)

        # Fallback regex extraction for calls when headers are missing in libclang
        for fn_name in IO_FUNCTIONS:
            if re.search(rf"\b{fn_name}\s*\(", source_text):
                io_ops.add(fn_name)
                constructs.add("io")
        for fn_name in MEMORY_FUNCTIONS:
            matches = re.findall(rf"\b{fn_name}\s*\(", source_text)
            if matches:
                has_dynamic_memory = True
                constructs.add("dynamic_memory")
                if fn_name in {"malloc", "calloc", "realloc"}:
                    alloc_funcs.add(fn_name)
                    if alloc_count == 0:
                        alloc_count += len(matches)
                elif fn_name == "free" and dealloc_count == 0:
                    dealloc_count += len(matches)
        for fn_name in NONDETERMINISTIC_FUNCTIONS:
            if re.search(rf"\b{fn_name}\s*\(", source_text):
                has_nondeterminism = True

        if has_pointers:
            migration_risks.add("Pointer semantics require safe Rust references/slices or raw pointers")
        if has_dynamic_memory:
            migration_risks.add("Manual malloc/free must be replaced with Rust ownership (Vec/Box)")
        if has_nondeterminism:
            migration_risks.add("Program uses nondeterministic functions; exact output matching may vary")

        mem_risks: list[str] = []
        if alloc_count > dealloc_count:
            mem_risks.append(
                f"Potential memory leak: {alloc_count} allocation(s) vs {dealloc_count} free() call(s)."
            )
        if alloc_count > 0 and not re.search(r"(?:==\s*NULL|!=\s*NULL|!\s*[A-Za-z_])", source_text):
            mem_risks.append("Unchecked dynamic allocation: malloc/calloc/realloc may return NULL.")
        if dealloc_count > 0 and not re.search(r"free\s*\([^)]+\)\s*;[^;]*=\s*NULL", source_text):
            mem_risks.append("Potential dangling pointer: freed pointer is not reset to NULL.")
        if pointer_arithmetic:
            mem_risks.append("Pointer arithmetic detected; verify bounds and migrate to safe Rust slices.")

        if has_dynamic_memory or pointer_arithmetic or len(pointer_decls) >= 3:
            ownership_complexity = "high"
        elif has_pointers:
            ownership_complexity = "medium"
        else:
            ownership_complexity = "low"

        unsafe_potentially_req = bool(has_dynamic_memory or pointer_arithmetic)
        if has_dynamic_memory or pointer_arithmetic or unsupported:
            risk_level = "high"
        elif has_pointers:
            risk_level = "medium"
        else:
            risk_level = "low"

        memory_profile = MemorySafetyProfile(
            pointer_usage=has_pointers,
            pointer_declarations=list(dict.fromkeys(pointer_decls)),
            pointer_dereference_count=pointer_deref_count,
            address_of_count=address_of_count,
            dynamic_allocation=alloc_count > 0 or has_dynamic_memory,
            allocation_functions=sorted(alloc_funcs),
            allocation_count=alloc_count,
            memory_deallocation=dealloc_count > 0,
            deallocation_count=dealloc_count,
            pointer_arithmetic_detected=pointer_arithmetic,
            ownership_complexity=ownership_complexity,  # type: ignore[arg-type]
            unsafe_rust_potentially_required=unsafe_potentially_req,
            migration_risk_level=risk_level,  # type: ignore[arg-type]
            memory_safety_risks=mem_risks,
        )

        complexity = "basic"
        if has_dynamic_memory or unsupported or len(structs) > 0:
            complexity = "advanced"
        elif has_pointers or "arrays" in constructs or len(functions) > 2:
            complexity = "intermediate"

        fn_names = [f.name for f in functions]
        var_names = list(dict.fromkeys(v.name for v in variables if v.name))

        target_info = self._detect_target_info(index, self.clang_args)

        type_profile = TypeAnalysisProfile(
            target_info=target_info,
            structs=struct_layouts,
            unions=union_layouts,
            enums=enum_details,
            typedefs=typedef_details,
            arrays=array_details,
            function_pointers=list(dict.fromkeys(fn_pointers)),
            void_pointers=list(dict.fromkeys(void_pointers)),
            float_types=list(dict.fromkeys(float_types)),
            char_strings=list(dict.fromkeys(char_strings)),
            const_qualifiers=list(dict.fromkeys(const_quals)),
            volatile_qualifiers=list(dict.fromkeys(volatile_quals)),
            integer_types=list(int_types_seen.values()),
        )

        ub_report = UBAnalyzer().analyze_tu(resolved, tu)
        semantic_profile = SemanticAnalyzer().analyze_tu(resolved, tu)

        return CAnalysisReport(
            file=resolved.name,
            file_path=str(resolved),
            functions=fn_names,
            function_declarations=function_declarations,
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
            memory_profile=memory_profile,
            type_profile=type_profile,
            ub_report=ub_report,
            semantic_profile=semantic_profile,
        )

    @staticmethod
    def _detect_target_info(index: cindex.Index, clang_args: list[str]) -> PlatformTargetInfo:
        """Detect target OS, architecture, pointer/long bit-widths, char signedness, and ABI data model."""
        pointer_bits = 64
        long_bits = 32
        char_signed = True
        probe_tu = index.parse(
            "__c2rs_abi_probe.c",
            args=clang_args,
            unsaved_files=[("__c2rs_abi_probe.c", "long __c2rs_l; void *__c2rs_p; char __c2rs_c;")],
        )
        for child in probe_tu.cursor.get_children():
            if child.kind == cindex.CursorKind.VAR_DECL:
                sz = child.type.get_size()
                if child.spelling == "__c2rs_l" and sz > 0:
                    long_bits = sz * 8
                elif child.spelling == "__c2rs_p" and sz > 0:
                    pointer_bits = sz * 8
                elif child.spelling == "__c2rs_c":
                    char_signed = child.type.kind == cindex.TypeKind.CHAR_S
        data_model = "ILP32" if pointer_bits == 32 else ("LLP64" if long_bits == 32 else "LP64")
        target_arg = next((a for a in clang_args if a.startswith("--target=")), "")
        target_os = target_arg.split("=", 1)[1] if target_arg else platform.system().lower()
        arch = "32-bit" if pointer_bits == 32 else f"64-bit ({platform.machine().lower() or 'x86_64'})"
        return PlatformTargetInfo(
            target_os=target_os,
            architecture=arch,
            data_model=data_model,
            pointer_bits=pointer_bits,
            long_bits=long_bits,
            char_signed=char_signed,
        )

    @staticmethod
    def _extract_struct_layout(
        name: str, node: cindex.Cursor, is_union: bool
    ) -> StructLayoutInfo:
        fields: list[StructFieldInfo] = []
        for child in node.get_children():
            if child.kind == cindex.CursorKind.FIELD_DECL:
                fields.append(
                    StructFieldInfo(
                        name=child.spelling,
                        c_type=child.type.spelling,
                        is_const=child.type.is_const_qualified(),
                        is_volatile=child.type.is_volatile_qualified(),
                        is_bitfield=child.is_bitfield(),
                        bitfield_width=child.get_bitfield_width() if child.is_bitfield() else None,
                    )
                )
        return StructLayoutInfo(name=name, is_union=is_union, fields=fields)

    @staticmethod
    def _extract_enum_detail(name: str, node: cindex.Cursor) -> EnumDetailInfo:
        constants: dict[str, int] = {}
        for child in node.get_children():
            if child.kind == cindex.CursorKind.ENUM_CONSTANT_DECL:
                constants[child.spelling] = child.enum_value
        return EnumDetailInfo(name=name, constants=constants)

    @staticmethod
    def _extract_array_info(name: str, c_type: cindex.Type) -> ArrayTypeInfo:
        dims: list[Optional[int]] = []
        cur = c_type
        while cur.kind in (
            cindex.TypeKind.CONSTANTARRAY,
            cindex.TypeKind.INCOMPLETEARRAY,
            cindex.TypeKind.VARIABLEARRAY,
        ):
            dims.append(cur.element_count if cur.kind == cindex.TypeKind.CONSTANTARRAY else None)
            cur = cur.element_type
        return ArrayTypeInfo(
            name=name,
            element_type=cur.spelling,
            dimensions=dims,
            is_multidimensional=len(dims) > 1,
        )

    @staticmethod
    def _record_qualifiers_and_ints(
        name: str,
        c_type: cindex.Type,
        const_quals: list[str],
        volatile_quals: list[str],
        fn_pointers: list[str],
        int_types_seen: dict[str, IntegerTypeInfo],
        void_pointers: Optional[list[str]] = None,
        float_types: Optional[list[str]] = None,
        char_strings: Optional[list[str]] = None,
    ) -> None:
        spelling = c_type.spelling
        if c_type.is_const_qualified() or "const " in spelling:
            const_quals.append(f"{spelling} {name}".strip())
        if c_type.is_volatile_qualified() or "volatile " in spelling:
            volatile_quals.append(f"{spelling} {name}".strip())

        canon = c_type.get_canonical()
        if c_type.kind == cindex.TypeKind.POINTER and c_type.get_pointee().kind == cindex.TypeKind.FUNCTIONPROTO:
            fn_pointers.append(f"{spelling} {name}".strip())
        elif void_pointers is not None and canon.kind == cindex.TypeKind.POINTER and canon.get_pointee().kind == cindex.TypeKind.VOID:
            void_pointers.append(f"{spelling} {name}".strip())
        elif float_types is not None and canon.kind in (
            cindex.TypeKind.FLOAT,
            cindex.TypeKind.DOUBLE,
            cindex.TypeKind.LONGDOUBLE,
        ):
            float_types.append(f"{spelling} {name}".strip())
        elif char_strings is not None and canon.kind in (
            cindex.TypeKind.CONSTANTARRAY,
            cindex.TypeKind.INCOMPLETEARRAY,
            cindex.TypeKind.POINTER,
        ):
            elem = canon.element_type if canon.kind != cindex.TypeKind.POINTER else canon.get_pointee()
            if elem.get_canonical().kind in (
                cindex.TypeKind.CHAR_S,
                cindex.TypeKind.CHAR_U,
                cindex.TypeKind.SCHAR,
                cindex.TypeKind.UCHAR,
            ):
                char_strings.append(f"{spelling} {name}".strip())

        int_map: dict[cindex.TypeKind, tuple[int, bool]] = {
            cindex.TypeKind.CHAR_S: (8, True),
            cindex.TypeKind.SCHAR: (8, True),
            cindex.TypeKind.CHAR_U: (8, False),
            cindex.TypeKind.UCHAR: (8, False),
            cindex.TypeKind.SHORT: (16, True),
            cindex.TypeKind.USHORT: (16, False),
            cindex.TypeKind.INT: (32, True),
            cindex.TypeKind.UINT: (32, False),
            cindex.TypeKind.LONG: (32, True),
            cindex.TypeKind.ULONG: (32, False),
            cindex.TypeKind.LONGLONG: (64, True),
            cindex.TypeKind.ULONGLONG: (64, False),
        }
        if canon.kind in int_map and spelling not in int_types_seen:
            fallback_bits, signed = int_map[canon.kind]
            actual_bytes = canon.get_size()
            bits = actual_bytes * 8 if actual_bytes > 0 else fallback_bits
            rust_t = f"{'i' if signed else 'u'}{bits}"
            int_types_seen[spelling] = IntegerTypeInfo(
                c_type=spelling,
                bit_width=bits,
                signed=signed,
                suggested_rust_type=rust_t,
            )
