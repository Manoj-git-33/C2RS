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
    EmbeddedProfile,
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
        atomic_quals: list[str] = []
        int_types_seen: dict[str, IntegerTypeInfo] = {}
        max_ptr_depth = 0
        has_static_local = False

        STD_HEADERS = {
            "stdio.h", "stdlib.h", "string.h", "math.h", "stdbool.h",
            "stdint.h", "ctype.h", "limits.h", "float.h", "time.h",
        }

        def visit(node: cindex.Cursor, current_fn: Optional[FunctionInfo] = None) -> None:
            nonlocal has_pointers, has_dynamic_memory, has_nondeterminism
            nonlocal pointer_deref_count, address_of_count, alloc_count, dealloc_count, pointer_arithmetic
            nonlocal max_ptr_depth, has_static_local

            # Only inspect nodes from the target file
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                return

            kind = node.kind

            if kind == cindex.CursorKind.INCLUSION_DIRECTIVE:
                header = node.spelling
                if header:
                    dependencies.add(header)
                    if header not in STD_HEADERS:
                        external_libs.add(header)
                return

            if kind == cindex.CursorKind.MACRO_DEFINITION:
                if node.spelling:
                    macros.add(node.spelling)
                    constructs.add("macros")
                return

            if kind == cindex.CursorKind.FUNCTION_DECL:
                if not node.is_definition():
                    if node.spelling and node.spelling not in function_declarations:
                        function_declarations.append(node.spelling)
                    return
                constructs.add("functions")
                is_variadic = False
                try:
                    is_variadic = bool(node.type.is_function_variadic())
                except Exception:  # noqa: BLE001
                    is_variadic = "..." in node.type.spelling
                if is_variadic:
                    unsupported.add("variadic function")
                    migration_risks.add("Variadic C functions (...) require macro/slice refactoring in Rust")
                is_static_fn = self._storage_class(node) == "static"
                params = [
                    f"{arg.type.spelling} {arg.spelling}".strip()
                    for arg in node.get_arguments()
                ]
                fn_info = FunctionInfo(
                    name=node.spelling,
                    return_type=node.result_type.spelling,
                    parameters=params,
                    is_variadic=is_variadic,
                    is_static=is_static_fn,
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
                ptr_depth = self._pointer_depth(node.type)
                is_ptr = ptr_depth > 0
                canon_type = node.type.get_canonical()
                is_arr = "[" in type_spelling or canon_type.kind in (
                    cindex.TypeKind.CONSTANTARRAY,
                    cindex.TypeKind.INCOMPLETEARRAY,
                    cindex.TypeKind.VARIABLEARRAY,
                )
                if canon_type.kind == cindex.TypeKind.VARIABLEARRAY:
                    unsupported.add("variable-length array (VLA)")
                    migration_risks.add("Variable-length arrays (VLAs) are unsupported in Rust; use Vec<T>")
                sc = self._storage_class(node)
                is_atom = self._is_atomic_type(node.type)
                if is_atom:
                    unsupported.add("_Atomic type")
                    migration_risks.add("_Atomic declarations require std::sync::atomic types in Rust")
                if is_ptr:
                    has_pointers = True
                    max_ptr_depth = max(max_ptr_depth, ptr_depth)
                    constructs.add("pointers")
                    pointer_decls.append(f"{type_spelling} {node.spelling}".strip())
                if is_arr:
                    constructs.add("arrays")
                    array_details.append(self._extract_array_info(node.spelling, node.type))
                self._record_qualifiers_and_ints(
                    node.spelling, node.type, const_quals, volatile_quals, fn_pointers, int_types_seen,
                    void_pointers, float_types, char_strings, atomic_quals,
                )
                data_types.add(type_spelling.replace("*", "").strip())
                scope = "local" if current_fn else "global"
                if scope == "local" and sc == "static":
                    has_static_local = True
                variables.append(
                    VariableInfo(
                        name=node.spelling,
                        data_type=type_spelling,
                        scope=scope,  # type: ignore[arg-type]
                        is_pointer=is_ptr,
                        pointer_depth=ptr_depth,
                        is_array=is_arr,
                        storage_class=sc,  # type: ignore[arg-type]
                        is_atomic=is_atom,
                    )
                )

            elif kind == cindex.CursorKind.PARM_DECL and current_fn is not None:
                type_spelling = node.type.spelling
                ptr_depth = self._pointer_depth(node.type)
                is_ptr = ptr_depth > 0
                canon_type = node.type.get_canonical()
                is_arr = "[" in type_spelling or canon_type.kind in (
                    cindex.TypeKind.CONSTANTARRAY,
                    cindex.TypeKind.INCOMPLETEARRAY,
                    cindex.TypeKind.VARIABLEARRAY,
                )
                is_atom = self._is_atomic_type(node.type)
                if is_ptr:
                    has_pointers = True
                    max_ptr_depth = max(max_ptr_depth, ptr_depth)
                    constructs.add("pointers")
                    pointer_decls.append(f"{type_spelling} {node.spelling}".strip())
                if is_arr:
                    constructs.add("arrays")
                    array_details.append(self._extract_array_info(node.spelling, node.type))
                self._record_qualifiers_and_ints(
                    node.spelling, node.type, const_quals, volatile_quals, fn_pointers, int_types_seen,
                    void_pointers, float_types, char_strings, atomic_quals,
                )
                data_types.add(type_spelling.replace("*", "").strip())
                if node.spelling:
                    variables.append(
                        VariableInfo(
                            name=node.spelling,
                            data_type=type_spelling,
                            scope="parameter",
                            is_pointer=is_ptr,
                            pointer_depth=ptr_depth,
                            is_array=is_arr,
                            storage_class=self._storage_class(node),  # type: ignore[arg-type]
                            is_atomic=is_atom,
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

            elif kind == cindex.CursorKind.ASM_STMT:
                unsupported.add("inline assembly")
                migration_risks.add("Inline assembly requires core::arch::asm! and unsafe in Rust")

            elif kind in (cindex.CursorKind.ADDR_LABEL_EXPR, cindex.CursorKind.INDIRECT_GOTO_STMT):
                unsupported.add("computed goto")
                migration_risks.add("Computed goto (labels-as-values) has no direct Rust equivalent")

            elif kind == cindex.CursorKind.UNION_DECL:
                unsupported.add("union")
                migration_risks.add("C unions require unsafe or enum refactoring in Rust")
                if node.is_definition():
                    uname = node.spelling or "<anonymous_union>"
                    union_layouts.append(self._extract_struct_layout(uname, node, is_union=True))

            for child in node.get_children():
                visit(child, current_fn)

        visit(tu.cursor)

        if has_pointers:
            migration_risks.add("Pointer semantics require safe Rust references/slices or raw pointers")
        if has_dynamic_memory:
            migration_risks.add("Manual malloc/free must be replaced with Rust ownership (Vec/Box)")
        if has_nondeterminism:
            migration_risks.add("Program uses nondeterministic functions; exact output matching may vary")
        if has_static_local:
            migration_risks.add("Static local variables retain state across calls; avoid unsafe static mut in Rust")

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
            max_pointer_depth=max_ptr_depth,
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
            atomic_qualifiers=list(dict.fromkeys(atomic_quals)),
            integer_types=list(int_types_seen.values()),
        )

        ub_report = UBAnalyzer().analyze_tu(resolved, tu)
        semantic_profile = SemanticAnalyzer().analyze_tu(resolved, tu)
        embedded_profile = self._detect_embedded_profile(
            source_text=source_text,
            dependencies=dependencies,
            fn_names=fn_names,
            has_dynamic_memory=has_dynamic_memory,
            clang_args=self.clang_args,
        )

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
            embedded_profile=embedded_profile,
        )

    @staticmethod
    def _detect_embedded_profile(
        source_text: str,
        dependencies: set[str],
        fn_names: list[str],
        has_dynamic_memory: bool,
        clang_args: list[str],
    ) -> EmbeddedProfile:
        """Detect genuine embedded/bare-metal C applications vs ordinary desktop C."""
        indicators: list[str] = []
        target_arch: Optional[str] = None

        target_arg = next((a for a in clang_args if a.startswith("--target=")), "")
        if target_arg:
            tval = target_arg.split("=", 1)[1].lower()
            if any(k in tval for k in ("thumb", "cortex", "arm-none", "riscv", "avr", "msp430", "none-eabi")):
                target_arch = tval
                indicators.append(f"embedded_target:{tval}")

        emb_header_re = re.compile(r"(stm32|avr/|nrf|esp_|freertos|cmsis|hal_|pico/|xc\.h)", re.IGNORECASE)
        for dep in sorted(dependencies):
            if emb_header_re.search(dep):
                indicators.append(f"embedded_header:{dep}")

        mmio_regs = re.findall(
            r"\(\s*volatile\b[^)]*\*[^)]*\)\s*0x[0-9A-Fa-f]+[UuLl]*",
            source_text,
        )
        if mmio_regs:
            indicators.append(f"mmio_casts:{len(mmio_regs)}")

        isr_funcs: list[str] = []
        for fn in fn_names:
            if fn.endswith(("_IRQHandler", "_Handler")) or fn.startswith("ISR_"):
                isr_funcs.append(fn)
        if re.search(r"__attribute__\s*\(\s*\(\s*interrupt|\bISR\s*\(", source_text):
            isr_funcs.append("attribute_interrupt")
        if isr_funcs:
            indicators.append(f"interrupt_handlers:{len(isr_funcs)}")

        timing_constructs: list[str] = []
        for m in re.finditer(r"\b(HAL_Delay|_delay_ms|_delay_us|__WFI|__disable_irq|__enable_irq)\b", source_text):
            if m.group(1) not in timing_constructs:
                timing_constructs.append(m.group(1))
        if re.search(r"\bwhile\s*\([^)]*\)\s*\{[^}]*(?:--|volatile|flag|status|ready|busy)", source_text) or any(
            fn.startswith("delay") for fn in fn_names
        ):
            timing_constructs.append("busy_wait_loop")

        is_embedded = bool(indicators)
        requires_no_std = is_embedded and ("stdio.h" not in dependencies)
        has_allocator = (not requires_no_std) or has_dynamic_memory

        return EmbeddedProfile(
            is_embedded=is_embedded,
            target_architecture=target_arch,
            embedded_indicators=indicators,
            mmio_registers=list(dict.fromkeys(mmio_regs)),
            interrupt_handlers=list(dict.fromkeys(isr_funcs)),
            timing_sensitive_constructs=timing_constructs,
            requires_no_std=requires_no_std,
            has_allocator=has_allocator,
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
    def _pointer_depth(c_type: cindex.Type) -> int:
        """Compute canonical pointer indirection depth (0=non-pointer, 1=T*, 2=T**, ...)."""
        depth = 0
        cur = c_type.get_canonical()
        while cur.kind == cindex.TypeKind.POINTER:
            depth += 1
            cur = cur.get_pointee().get_canonical()
        return depth

    @staticmethod
    def _storage_class(node: cindex.Cursor) -> str:
        """Extract C storage class from a Clang cursor."""
        sc = getattr(node, "storage_class", None)
        if sc == cindex.StorageClass.STATIC:
            return "static"
        if sc == cindex.StorageClass.EXTERN:
            return "extern"
        if sc == cindex.StorageClass.REGISTER:
            return "register"
        if sc == cindex.StorageClass.AUTO:
            return "auto"
        return "none"

    @staticmethod
    def _is_atomic_type(c_type: cindex.Type) -> bool:
        """Return True if the type or its canonical form is C11 _Atomic."""
        canon = c_type.get_canonical()
        atomic_kind = getattr(cindex.TypeKind, "ATOMIC", None)
        if atomic_kind is not None and canon.kind == atomic_kind:
            return True
        return "_Atomic" in c_type.spelling or "_Atomic" in canon.spelling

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
        atomic_quals: Optional[list[str]] = None,
    ) -> None:
        spelling = c_type.spelling
        canon = c_type.get_canonical()

        # Check qualifiers on both outer type and inner pointee/element types (catches typedef'd volatile)
        has_const = c_type.is_const_qualified() or canon.is_const_qualified() or "const " in spelling
        has_volatile = c_type.is_volatile_qualified() or canon.is_volatile_qualified() or "volatile " in spelling
        inner = canon
        while inner.kind in (
            cindex.TypeKind.POINTER,
            cindex.TypeKind.CONSTANTARRAY,
            cindex.TypeKind.INCOMPLETEARRAY,
            cindex.TypeKind.VARIABLEARRAY,
        ):
            inner = inner.get_pointee() if inner.kind == cindex.TypeKind.POINTER else inner.element_type
            if inner.is_volatile_qualified() or inner.get_canonical().is_volatile_qualified():
                has_volatile = True

        if has_const:
            const_quals.append(f"{spelling} {name}".strip())
        if has_volatile:
            volatile_quals.append(f"{spelling} {name}".strip())
        if atomic_quals is not None and ClangParser._is_atomic_type(c_type):
            atomic_quals.append(f"{spelling} {name}".strip())

        if (
            canon.kind == cindex.TypeKind.POINTER
            and canon.get_pointee().get_canonical().kind
            in (cindex.TypeKind.FUNCTIONPROTO, cindex.TypeKind.FUNCTIONNOPROTO)
        ):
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
        # Unwrap arrays/pointers so e.g. `unsigned short arr[4]` records `unsigned short`
        base_canon = canon
        while base_canon.kind in (
            cindex.TypeKind.POINTER,
            cindex.TypeKind.CONSTANTARRAY,
            cindex.TypeKind.INCOMPLETEARRAY,
            cindex.TypeKind.VARIABLEARRAY,
        ):
            base_canon = (
                base_canon.get_pointee().get_canonical()
                if base_canon.kind == cindex.TypeKind.POINTER
                else base_canon.element_type.get_canonical()
            )
        base_key = base_canon.spelling or spelling
        if base_canon.kind in int_map and base_key not in int_types_seen:
            fallback_bits, signed = int_map[base_canon.kind]
            actual_bytes = base_canon.get_size()
            bits = actual_bytes * 8 if actual_bytes > 0 else fallback_bits
            rust_t = f"{'i' if signed else 'u'}{bits}"
            int_types_seen[base_key] = IntegerTypeInfo(
                c_type=base_key,
                bit_width=bits,
                signed=signed,
                suggested_rust_type=rust_t,
            )
