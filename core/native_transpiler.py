"""Native Windows C-to-Rust baseline transpiler built directly on libclang AST."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Optional

from clang import cindex

from core.c2rust_transpiler import C2RustResult, C2RustTranspiler

logger = logging.getLogger(__name__)

C_TYPE_MAP: dict[str, str] = {
    "void": "()",
    "bool": "bool",
    "_Bool": "bool",
    "char": "i8",
    "signed char": "i8",
    "unsigned char": "u8",
    "short": "i16",
    "short int": "i16",
    "unsigned short": "u16",
    "unsigned short int": "u16",
    "int": "i32",
    "signed int": "i32",
    "unsigned int": "u32",
    "unsigned": "u32",
    "long": "i64",
    "long int": "i64",
    "unsigned long": "u64",
    "long long": "i64",
    "long long int": "i64",
    "unsigned long long": "u64",
    "float": "f32",
    "double": "f64",
    "size_t": "usize",
    "ssize_t": "isize",
    "int8_t": "i8",
    "uint8_t": "u8",
    "int16_t": "i16",
    "uint16_t": "u16",
    "int32_t": "i32",
    "uint32_t": "u32",
    "int64_t": "i64",
    "uint64_t": "u64",
}

RUST_KEYWORDS = {
    "as", "break", "const", "continue", "crate", "else", "enum", "extern",
    "false", "fn", "for", "if", "impl", "in", "let", "loop", "match", "mod",
    "move", "mut", "pub", "ref", "return", "self", "Self", "static", "struct",
    "super", "trait", "true", "type", "unsafe", "use", "where", "while",
    "async", "await", "dyn",
}


class NativeClangTranspiler:
    """Deterministic C-to-Rust baseline transpiler using libclang AST (no WSL/Linux required)."""

    def __init__(self, clang_args: Optional[list[str]] = None) -> None:
        self.clang_args = clang_args or ["-std=c11"]

    def transpile(self, c_file_path: Path) -> C2RustResult:
        """Walk the libclang AST of c_file_path and emit a deterministic Rust baseline."""
        t0 = time.perf_counter()
        resolved = c_file_path.resolve()
        if not resolved.exists():
            return C2RustResult(
                success=False,
                engine_used="native-libclang",
                failure_stage="input_preparation",
                error_message=f"C source file not found: {resolved}",
            )

        try:
            source_text = resolved.read_text(encoding="utf-8", errors="replace")
            effective_args = list(self.clang_args)
            inc_flag = f"-I{resolved.parent}"
            if inc_flag not in effective_args:
                effective_args.append(inc_flag)
            index = cindex.Index.create()
            tu = index.parse(
                str(resolved),
                args=effective_args,
                options=cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD,
            )

            diag_warnings = [
                d.spelling for d in tu.diagnostics
                if d.severity >= cindex.Diagnostic.Error and "file not found" not in d.spelling.lower()
            ]
            expected_fns: list[str] = []

            lines: list[str] = [
                "// Native libclang AST-to-Rust baseline (deterministic structural translation)",
                "#![allow(dead_code, unused_variables, unused_mut, non_snake_case, unused_parens)]",
                "",
            ]

            # Emit simple #define numeric/string constants
            for match in re.finditer(
                r"^\s*#\s*define\s+([A-Za-z_][A-Za-z0-9_]*)\s+([^\n/]+)",
                source_text,
                re.MULTILINE,
            ):
                name, val = match.group(1), match.group(2).strip()
                if re.fullmatch(r"-?\d+", val):
                    lines.append(f"const {name}: i32 = {val};")
                elif re.fullmatch(r"-?\d+\.\d+", val):
                    lines.append(f"const {name}: f64 = {val};")
                elif re.fullmatch(r'"[^"]*"', val):
                    lines.append(f"const {name}: &str = {val};")

            if len(lines) > 3:
                lines.append("")

            for node in tu.cursor.get_children():
                if node.location.file and Path(node.location.file.name).resolve() != resolved:
                    continue
                kind = node.kind
                if kind == cindex.CursorKind.STRUCT_DECL and node.is_definition() and node.spelling:
                    lines.extend(self._emit_struct(node))
                    lines.append("")
                elif kind == cindex.CursorKind.UNION_DECL and node.is_definition() and node.spelling:
                    lines.extend(self._emit_union(node))
                    lines.append("")
                elif kind == cindex.CursorKind.ENUM_DECL and node.is_definition() and node.spelling:
                    lines.extend(self._emit_enum(node))
                    lines.append("")
                elif kind == cindex.CursorKind.TYPEDEF_DECL and node.spelling:
                    td_line = self._emit_typedef(node)
                    if td_line:
                        lines.append(td_line)
                elif kind == cindex.CursorKind.VAR_DECL:
                    lines.append(self._emit_global_var(node))
                elif kind == cindex.CursorKind.FUNCTION_DECL and node.is_definition():
                    if node.spelling:
                        expected_fns.append(node.spelling)
                    lines.extend(self._emit_function(node))
                    lines.append("")

            rust_code = "\n".join(lines).rstrip() + "\n"
            elapsed = round(time.perf_counter() - t0, 4)
            val = C2RustTranspiler.validate_rust_baseline(rust_code, expected_functions=expected_fns)
            logger.info(
                "Native libclang baseline transpilation succeeded in %.4fs (%d unsafe occurrences)",
                elapsed,
                val["unsafe_count"],
            )
            return C2RustResult(
                success=val["valid"],
                rust_code=rust_code,
                unsafe_count=val["unsafe_count"],
                elapsed_seconds=elapsed,
                engine_used="native-libclang",
                failure_stage=None if val["valid"] else "output_validation",
                clang_version=None,
                compilation_config={"clang_args": effective_args},
                warnings=diag_warnings,
                preserved_functions=val["preserved_functions"],
                preserved_structs=val["preserved_structs"],
                preserved_enums=val["preserved_enums"],
                unresolved_symbols=val["missing_functions"],
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.perf_counter() - t0, 4)
            logger.warning("Native libclang transpilation failed: %s", exc)
            return C2RustResult(
                success=False,
                elapsed_seconds=elapsed,
                engine_used="native-libclang",
                failure_stage="transpilation",
                error_message=f"Native transpiler error: {exc}",
            )

    def _safe_ident(self, name: str) -> str:
        if not name:
            return "_anon"
        return f"r#{name}" if name in RUST_KEYWORDS else name

    def _map_type(self, c_type: cindex.Type) -> str:
        spelling = c_type.spelling.replace("const ", "").replace("struct ", "").strip()
        if spelling in C_TYPE_MAP:
            return C_TYPE_MAP[spelling]

        if c_type.kind == cindex.TypeKind.POINTER:
            pointee = c_type.get_pointee()
            inner = self._map_type(pointee)
            is_const = "const " in pointee.spelling
            return f"*const {inner}" if is_const else f"*mut {inner}"

        arr_match = re.match(r"^(.+?)\s*\[\s*(\d+)\s*\]$", spelling)
        if arr_match:
            elem = self._map_type_str(arr_match.group(1).strip())
            return f"[{elem}; {arr_match.group(2)}]"

        if spelling.endswith("[]"):
            elem = self._map_type_str(spelling[:-2].strip())
            return f"&[{elem}]"

        return self._map_type_str(spelling)

    def _map_type_str(self, spelling: str) -> str:
        cleaned = spelling.replace("const ", "").replace("struct ", "").strip()
        if cleaned in C_TYPE_MAP:
            return C_TYPE_MAP[cleaned]
        if cleaned.endswith("*"):
            inner = self._map_type_str(cleaned[:-1].strip())
            return f"*mut {inner}"
        return cleaned or "i32"

    def _emit_struct(self, node: cindex.Cursor) -> list[str]:
        out = ["#[repr(C)]", "#[derive(Debug, Clone)]", f"pub struct {self._safe_ident(node.spelling)} {{"]
        for child in node.get_children():
            if child.kind == cindex.CursorKind.FIELD_DECL:
                fname = self._safe_ident(child.spelling)
                ftype = self._map_type(child.type)
                out.append(f"    pub {fname}: {ftype},")
        out.append("}")
        return out

    def _emit_union(self, node: cindex.Cursor) -> list[str]:
        out = ["#[repr(C)]", "#[derive(Copy, Clone)]", f"pub union {self._safe_ident(node.spelling)} {{"]
        for child in node.get_children():
            if child.kind == cindex.CursorKind.FIELD_DECL:
                fname = self._safe_ident(child.spelling)
                ftype = self._map_type(child.type)
                out.append(f"    pub {fname}: {ftype},")
        out.append("}")
        return out

    def _emit_typedef(self, node: cindex.Cursor) -> Optional[str]:
        alias = self._safe_ident(node.spelling)
        canon = node.underlying_typedef_type.get_canonical()
        if canon.kind in (cindex.TypeKind.RECORD, cindex.TypeKind.ENUM, cindex.TypeKind.FUNCTIONPROTO, cindex.TypeKind.FUNCTIONNOPROTO):
            return None
        mapped = self._map_type(canon)
        if mapped == alias:
            return None
        return f"pub type {alias} = {mapped};"

    def _emit_enum(self, node: cindex.Cursor) -> list[str]:
        out = [
            "#[repr(C)]",
            "#[derive(Debug, Clone, Copy, PartialEq, Eq)]",
            f"pub enum {self._safe_ident(node.spelling)} {{",
        ]
        for child in node.get_children():
            if child.kind == cindex.CursorKind.ENUM_CONSTANT_DECL:
                out.append(f"    {self._safe_ident(child.spelling)} = {child.enum_value},")
        out.append("}")
        return out

    def _emit_global_var(self, node: cindex.Cursor) -> str:
        name = self._safe_ident(node.spelling)
        rtype = self._map_type(node.type)
        init_expr = self._default_value_for_type(rtype)
        children = list(node.get_children())
        if children:
            init_expr = self._expr_text(children[-1]) or init_expr
        return f"static mut {name}: {rtype} = {init_expr};"

    def _emit_function(self, node: cindex.Cursor) -> list[str]:
        fn_name = self._safe_ident(node.spelling)
        ret_type = self._map_type(node.result_type)
        params: list[str] = []
        body_cursor: Optional[cindex.Cursor] = None

        for child in node.get_children():
            if child.kind == cindex.CursorKind.PARM_DECL:
                pname = self._safe_ident(child.spelling or f"arg{len(params)}")
                ptype = self._map_type(child.type)
                params.append(f"mut {pname}: {ptype}")
            elif child.kind == cindex.CursorKind.COMPOUND_STMT:
                body_cursor = child

        param_str = ", ".join(params)
        if fn_name == "main":
            sig = "pub fn main()"
        elif ret_type == "()":
            sig = f"pub fn {fn_name}({param_str})"
        else:
            sig = f"pub fn {fn_name}({param_str}) -> {ret_type}"

        lines = [f"{sig} {{"]
        if body_cursor is not None:
            lines.extend(self._emit_compound(body_cursor, indent=1, is_main=(fn_name == "main")))
        lines.append("}")
        return lines

    def _emit_compound(
        self,
        node: cindex.Cursor,
        indent: int,
        is_main: bool = False,
        for_inc_stmts: Optional[list[str]] = None,
    ) -> list[str]:
        out: list[str] = []
        for child in node.get_children():
            out.extend(
                self._emit_stmt(
                    child,
                    indent=indent,
                    is_main=is_main,
                    for_inc_stmts=for_inc_stmts,
                )
            )
        return out

    def _emit_stmt(
        self,
        node: cindex.Cursor,
        indent: int,
        is_main: bool = False,
        for_inc_stmts: Optional[list[str]] = None,
    ) -> list[str]:
        pad = "    " * indent
        kind = node.kind

        if kind == cindex.CursorKind.COMPOUND_STMT:
            return self._emit_compound(
                node, indent=indent, is_main=is_main, for_inc_stmts=for_inc_stmts
            )

        if kind == cindex.CursorKind.DECL_STMT:
            out: list[str] = []
            for decl in node.get_children():
                if decl.kind == cindex.CursorKind.VAR_DECL:
                    vname = self._safe_ident(decl.spelling)
                    vtype = self._map_type(decl.type)
                    val = self._default_value_for_type(vtype)
                    init_children = [
                        c for c in decl.get_children()
                        if c.kind not in (cindex.CursorKind.TYPE_REF,)
                    ]
                    if init_children:
                        val = self._expr_text(init_children[-1]) or val
                    out.append(f"{pad}let mut {vname}: {vtype} = {val};")
            return out

        if kind == cindex.CursorKind.RETURN_STMT:
            children = list(node.get_children())
            if is_main:
                if children:
                    code = self._expr_text(children[0])
                    if code == "0":
                        return [f"{pad}return;"]
                    return [f"{pad}std::process::exit({code});"]
                return [f"{pad}return;"]
            if children:
                return [f"{pad}return {self._expr_text(children[0])};"]
            return [f"{pad}return;"]

        if kind == cindex.CursorKind.IF_STMT:
            return self._emit_if_stmt(
                node, indent=indent, is_main=is_main, for_inc_stmts=for_inc_stmts
            )

        if kind == cindex.CursorKind.WHILE_STMT:
            children = list(node.get_children())
            if len(children) >= 2:
                cond = self._expr_text(children[0])
                out = [f"{pad}while {cond} {{"]
                out.extend(self._emit_stmt(children[1], indent + 1, is_main=is_main, for_inc_stmts=None))
                out.append(f"{pad}}}")
                return out

        if kind == cindex.CursorKind.DO_STMT:
            children = list(node.get_children())
            if len(children) >= 2:
                body, cond = children[0], self._expr_text(children[1])
                out = [f"{pad}loop {{"]
                out.extend(self._emit_stmt(body, indent + 1, is_main=is_main, for_inc_stmts=None))
                out.append(f"{pad}    if !({cond}) {{ break; }}")
                out.append(f"{pad}}}")
                return out

        if kind == cindex.CursorKind.FOR_STMT:
            return self._emit_for_stmt(node, indent=indent, is_main=is_main)

        if kind == cindex.CursorKind.SWITCH_STMT:
            return self._emit_switch_stmt(
                node, indent=indent, is_main=is_main, for_inc_stmts=for_inc_stmts
            )

        if kind == cindex.CursorKind.BREAK_STMT:
            return [f"{pad}break;"]

        if kind == cindex.CursorKind.CONTINUE_STMT:
            out = []
            if for_inc_stmts:
                for inc in for_inc_stmts:
                    out.append(f"{pad}{inc};")
            out.append(f"{pad}continue;")
            return out

        if kind == cindex.CursorKind.NULL_STMT:
            return []

        expr = self._expr_text(node)
        if expr:
            return [f"{pad}{expr};"]
        return []

    def _emit_if_stmt(
        self,
        node: cindex.Cursor,
        indent: int,
        is_main: bool = False,
        for_inc_stmts: Optional[list[str]] = None,
        is_else_if: bool = False,
    ) -> list[str]:
        """Emit an `if / else if / else` chain cleanly."""
        pad = "    " * indent
        children = list(node.get_children())
        if len(children) < 2:
            return []

        cond = self._expr_text(children[0])
        header = f"{pad}}} else if {cond} {{" if is_else_if else f"{pad}if {cond} {{"
        out = [header]
        out.extend(
            self._emit_stmt(children[1], indent + 1, is_main=is_main, for_inc_stmts=for_inc_stmts)
        )
        if len(children) >= 3:
            else_node = children[2]
            if else_node.kind == cindex.CursorKind.IF_STMT:
                out.extend(
                    self._emit_if_stmt(
                        else_node,
                        indent=indent,
                        is_main=is_main,
                        for_inc_stmts=for_inc_stmts,
                        is_else_if=True,
                    )
                )
                return out
            out.append(f"{pad}}} else {{")
            out.extend(
                self._emit_stmt(else_node, indent + 1, is_main=is_main, for_inc_stmts=for_inc_stmts)
            )
        out.append(f"{pad}}}")
        return out

    def _emit_for_stmt(
        self,
        node: cindex.Cursor,
        indent: int,
        is_main: bool = False,
    ) -> list[str]:
        """Translate a C `for (init; cond; inc) body` into a Rust scoped while/loop."""
        pad = "    " * indent
        children = list(node.get_children())
        header_parts = self._split_for_header([tok.spelling for tok in node.get_tokens()])
        init_toks, cond_toks, inc_toks = header_parts

        init_lines: list[str] = []
        if children and children[0].kind == cindex.CursorKind.DECL_STMT:
            init_lines = self._emit_stmt(children[0], indent + 1, is_main=is_main)
        elif init_toks:
            for part_toks in self._split_comma_tokens(init_toks):
                init_expr = self._normalize_stmt_expr(self._join_tokens(part_toks))
                if init_expr:
                    init_lines.append(f"{pad}    {init_expr};")

        cond_expr = self._normalize_expr(self._join_tokens(cond_toks)) if cond_toks else ""
        inc_stmts: list[str] = []
        if inc_toks:
            for part_toks in self._split_comma_tokens(inc_toks):
                inc_expr = self._normalize_stmt_expr(self._join_tokens(part_toks))
                if inc_expr:
                    inc_stmts.append(inc_expr)

        has_scope = bool(init_lines)
        loop_pad = f"{pad}    " if has_scope else pad
        body_indent = indent + 2 if has_scope else indent + 1

        out: list[str] = []
        if has_scope:
            out.append(f"{pad}{{")
            out.extend(init_lines)

        out.append(f"{loop_pad}while {cond_expr} {{" if cond_expr else f"{loop_pad}loop {{")
        if children:
            body_node = children[-1]
            if body_node.kind != cindex.CursorKind.NULL_STMT:
                out.extend(
                    self._emit_stmt(
                        body_node,
                        body_indent,
                        is_main=is_main,
                        for_inc_stmts=inc_stmts,
                    )
                )
        for inc_expr in inc_stmts:
            out.append(f"{'    ' * body_indent}{inc_expr};")
        out.append(f"{loop_pad}}}")

        if has_scope:
            out.append(f"{pad}}}")
        return out

    def _emit_switch_stmt(
        self,
        node: cindex.Cursor,
        indent: int,
        is_main: bool = False,
        for_inc_stmts: Optional[list[str]] = None,
    ) -> list[str]:
        """Translate a C `switch (expr) { ... }` into a Rust `match` expression."""
        pad = "    " * indent
        children = list(node.get_children())
        if len(children) < 2:
            return [f"{pad}/* C switch statement */"]

        switch_expr = self._expr_text(children[0])
        body_node = children[1]

        # Collect (labels, stmt_cursors) from Clang's nested CASE_STMT/DEFAULT_STMT structure
        arms: list[tuple[list[str], list[cindex.Cursor]]] = []
        current_labels: Optional[list[str]] = None
        current_stmts: list[cindex.Cursor] = []

        def flush_arm() -> None:
            nonlocal current_labels, current_stmts
            if current_labels is not None:
                arms.append((current_labels, current_stmts))
            current_labels = None
            current_stmts = []

        def unwrap_case(c: cindex.Cursor, labels: list[str]) -> Optional[cindex.Cursor]:
            if c.kind == cindex.CursorKind.CASE_STMT:
                c_kids = list(c.get_children())
                if c_kids:
                    labels.append(self._expr_text(c_kids[0]))
                    if len(c_kids) > 1:
                        return unwrap_case(c_kids[1], labels)
                return None
            if c.kind == cindex.CursorKind.DEFAULT_STMT:
                labels.append("_")
                d_kids = list(c.get_children())
                if d_kids:
                    return unwrap_case(d_kids[0], labels)
                return None
            return c

        for stmt in body_node.get_children():
            if stmt.kind in (cindex.CursorKind.CASE_STMT, cindex.CursorKind.DEFAULT_STMT):
                flush_arm()
                labels: list[str] = []
                first_stmt = unwrap_case(stmt, labels)
                current_labels = labels
                if first_stmt is not None:
                    current_stmts.append(first_stmt)
            elif current_labels is not None:
                current_stmts.append(stmt)
        flush_arm()

        out = [f"{pad}match {switch_expr} {{"]
        has_default = False
        for idx, (labels, stmts) in enumerate(arms):
            if "_" in labels:
                has_default = True
            pattern = " | ".join(labels)

            # Cascade statements from subsequent arms if this non-empty arm falls through
            effective_stmts: list[cindex.Cursor] = []
            arm_idx = idx
            while arm_idx < len(arms):
                arm_stmts = arms[arm_idx][1]
                terminated = False
                for s in arm_stmts:
                    if s.kind == cindex.CursorKind.BREAK_STMT:
                        terminated = True
                        break
                    effective_stmts.append(s)
                    if s.kind in (cindex.CursorKind.RETURN_STMT, cindex.CursorKind.CONTINUE_STMT):
                        terminated = True
                        break
                if terminated:
                    break
                arm_idx += 1

            out.append(f"{pad}    {pattern} => {{")
            for s in effective_stmts:
                out.extend(
                    self._emit_stmt(s, indent + 2, is_main=is_main, for_inc_stmts=for_inc_stmts)
                )
            out.append(f"{pad}    }}")

        if not has_default:
            out.append(f"{pad}    _ => {{}}")
        out.append(f"{pad}}}")
        return out

    @staticmethod
    def _split_comma_tokens(tokens: list[str]) -> list[list[str]]:
        """Split expression tokens on top-level commas (paren depth 0)."""
        groups: list[list[str]] = [[]]
        depth = 0
        for tok in tokens:
            if tok in ("(", "["):
                depth += 1
            elif tok in (")", "]") and depth > 0:
                depth -= 1
            elif tok == "," and depth == 0:
                groups.append([])
                continue
            groups[-1].append(tok)
        return [g for g in groups if g]

    @staticmethod
    def _split_for_header(tokens: list[str]) -> tuple[list[str], list[str], list[str]]:
        """Split `for (init; cond; inc)` tokens into 3 token lists."""
        depth = 0
        in_header = False
        parts: list[list[str]] = [[], [], []]
        part_idx = 0
        for tok in tokens:
            if tok == "(" and not in_header:
                in_header = True
                depth = 1
                continue
            if not in_header:
                continue
            if tok == "(":
                depth += 1
            elif tok == ")":
                depth -= 1
                if depth == 0:
                    break
            elif tok == ";" and depth == 1 and part_idx < 2:
                part_idx += 1
                continue
            parts[part_idx].append(tok)
        return parts[0], parts[1], parts[2]

    @staticmethod
    def _join_tokens(tokens: list[str]) -> str:
        text = " ".join(tokens)
        for ch in ("(", ")", "[", "]", ",", ";", ".", "->"):
            text = text.replace(f" {ch}", ch)
        for ch in ("(", "["):
            text = text.replace(f"{ch} ", ch)
        return text.strip()

    @staticmethod
    def _normalize_expr(raw: str) -> str:
        raw = raw.replace("->", ".")
        raw = re.sub(r"\bNULL\b", "std::ptr::null_mut()", raw)
        return raw.strip()

    @classmethod
    def _normalize_stmt_expr(cls, raw: str) -> str:
        expr = cls._normalize_expr(raw)
        expr = re.sub(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\+\+$", r"\1 += 1", expr)
        expr = re.sub(r"^\+\+\s*([A-Za-z_][A-Za-z0-9_]*)$", r"\1 += 1", expr)
        expr = re.sub(r"^([A-Za-z_][A-Za-z0-9_]*)\s*--$", r"\1 -= 1", expr)
        expr = re.sub(r"^--\s*([A-Za-z_][A-Za-z0-9_]*)$", r"\1 -= 1", expr)
        return expr

    def _expr_text(self, node: cindex.Cursor) -> str:
        """Convert a C AST expression to a readable Rust-like expression string."""
        return self._normalize_stmt_expr(self._tokens_text(node))

    @classmethod
    def _tokens_text(cls, node: cindex.Cursor) -> str:
        tokens = [tok.spelling for tok in node.get_tokens()]
        if not tokens:
            return node.spelling or ""
        return cls._join_tokens(tokens)

    @staticmethod
    def _default_value_for_type(rtype: str) -> str:
        if rtype in {"i8", "u8", "i16", "u16", "i32", "u32", "i64", "u64", "isize", "usize"}:
            return "0"
        if rtype in {"f32", "f64"}:
            return "0.0"
        if rtype == "bool":
            return "false"
        if rtype.startswith("*mut"):
            return "std::ptr::null_mut()"
        if rtype.startswith("*const"):
            return "std::ptr::null()"
        arr_match = re.match(r"^\[(.+);\s*(\d+)\]$", rtype)
        if arr_match:
            inner_default = NativeClangTranspiler._default_value_for_type(arr_match.group(1).strip())
            return f"[{inner_default}; {arr_match.group(2)}]"
        return "Default::default()"
