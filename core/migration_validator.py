"""Validates generated Rust code against the PlannerAgent's MigrationPlan and decision table."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from models.migration_models import MigrationDecision, MigrationPlan


class ValidationIssue(BaseModel):
    """Single discrepancy between the MigrationPlan and generated Rust code."""

    category: Literal[
        "type_consistency",
        "ownership_consistency",
        "nullability_consistency",
        "mutability_consistency",
        "memory_strategy",
        "struct_validation",
        "unsafe_validation",
        "ub_safety",
    ]
    c_construct: str
    expected: str
    actual: str
    message: str


class MigrationValidationResult(BaseModel):
    """Result returned by MigrationValidator."""

    passed: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class MigrationValidator:
    """Checks generated Rust against MigrationPlan while allowing semantically equivalent forms."""

    def validate(self, rust_code: str, plan: MigrationPlan) -> MigrationValidationResult:
        issues: list[ValidationIssue] = []
        warnings: list[str] = []

        self._check_unsafe(rust_code, plan, issues)
        self._check_duplicate_functions(rust_code, issues)
        self._check_input_loop_termination(rust_code, issues)
        self._check_structs(rust_code, plan, issues)
        self._check_memory_strategy(rust_code, plan, issues)

        if "unsafe" in rust_code and "SAFETY:" not in rust_code:
            warnings.append("Generated Rust contains `unsafe` without a `// SAFETY:` justification comment.")

        for dec in plan.decision_table:
            self._check_decision(rust_code, dec, issues)

        self._check_ub_safety_plan(rust_code, plan, issues)

        return MigrationValidationResult(
            passed=len(issues) == 0,
            issues=issues,
            warnings=warnings,
        )

    @staticmethod
    def _check_unsafe(
        rust_code: str, plan: MigrationPlan, issues: list[ValidationIssue]
    ) -> None:
        has_unsafe = bool(re.search(r"\bunsafe\s*\{|\bunsafe\s+fn\b", rust_code))
        if has_unsafe and not plan.unsafe_required:
            issues.append(
                ValidationIssue(
                    category="unsafe_validation",
                    c_construct="program",
                    expected="safe Rust (unsafe_required=False)",
                    actual="unsafe block/fn present",
                    message="Generated Rust uses `unsafe` even though the migration plan marked unsafe_required=False.",
                )
            )

    @staticmethod
    def _check_input_loop_termination(
        rust_code: str, issues: list[ValidationIssue]
    ) -> None:
        """Reject `while ... { if let Some(...) = next_token(...) }` loops missing EOF/invalid-token exit."""
        if re.search(r"\bwhile\b[^{]*\{[^}]*\bif\s+let\s+Some\b[^}]*\bnext_token\b", rust_code, re.DOTALL):
            if not re.search(r"\bNone\s*=>|\belse\s*\{", rust_code):
                issues.append(
                    ValidationIssue(
                        category="ownership_consistency",
                        c_construct="scanf input loop",
                        expected="match next_token(...) { Some(v) => ..., None => break/exit }",
                        actual="if let Some(...) without None/else",
                        message=(
                            "Input loop uses `if let Some` with `next_token` without handling `None`/EOF or parse failure, "
                            "which causes an infinite loop on insufficient or invalid input."
                        ),
                    )
                )

    @staticmethod
    def _check_duplicate_functions(
        rust_code: str, issues: list[ValidationIssue]
    ) -> None:
        fn_names = re.findall(r"(?m)^\s*(?:pub\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_]\w*)\s*(?:<|\()", rust_code)
        seen: set[str] = set()
        for name in fn_names:
            if name in seen:
                issues.append(
                    ValidationIssue(
                        category="struct_validation",
                        c_construct=f"fn {name}",
                        expected=f"unique fn {name}",
                        actual=f"duplicate fn {name}",
                        message=f"Duplicate function definition `{name}` detected in generated Rust.",
                    )
                )
            seen.add(name)

    @staticmethod
    def _check_structs(
        rust_code: str, plan: MigrationPlan, issues: list[ValidationIssue]
    ) -> None:
        for c_struct, rust_struct in plan.struct_mappings.items():
            if not re.search(rf"\bstruct\s+{re.escape(rust_struct)}\b", rust_code):
                issues.append(
                    ValidationIssue(
                        category="struct_validation",
                        c_construct=c_struct,
                        expected=f"struct {rust_struct}",
                        actual="missing struct",
                        message=f"Planned struct `{rust_struct}` (from `{c_struct}`) is missing in generated Rust.",
                    )
                )

    @staticmethod
    def _check_memory_strategy(
        rust_code: str, plan: MigrationPlan, issues: list[ValidationIssue]
    ) -> None:
        strategy = plan.memory_strategy.lower()
        if "vec" in strategy and not re.search(r"\bVec\s*<|\bvec!\s*\[", rust_code):
            issues.append(
                ValidationIssue(
                    category="memory_strategy",
                    c_construct="dynamic_memory",
                    expected="Vec<T>",
                    actual="no Vec<T> / vec! found",
                    message="Migration plan specifies Vec memory strategy, but generated Rust does not use Vec.",
                )
            )
        if "box" in strategy and not re.search(r"\bBox\s*::\s*new|\bBox\s*<", rust_code):
            issues.append(
                ValidationIssue(
                    category="memory_strategy",
                    c_construct="dynamic_memory",
                    expected="Box<T>",
                    actual="no Box<T> found",
                    message="Migration plan specifies Box memory strategy, but generated Rust does not use Box.",
                )
            )

    def _check_decision(
        self,
        rust_code: str,
        dec: MigrationDecision,
        issues: list[ValidationIssue],
    ) -> None:
        planned = dec.planned_rust_representation.strip()

        # 1. Fixed-size array check: [T; N] must not be silently turned into Vec<T>
        arr_match = re.match(r"^\[\s*([A-Za-z0-9_:]+)\s*;\s*(\d+)\s*\]$", planned)
        if arr_match:
            elem_type, size = arr_match.group(1), arr_match.group(2)
            has_fixed = bool(
                re.search(rf"\[\s*{re.escape(elem_type)}\s*;\s*{size}\s*\]", rust_code)
                or re.search(rf"(?<!vec!)\[\s*0(?:{re.escape(elem_type)})?\s*;\s*{size}\s*\]", rust_code)
            )
            has_vec = bool(re.search(rf"\bVec\s*<\s*{re.escape(elem_type)}\s*>|\bvec!\s*\[", rust_code))
            if has_vec and not has_fixed:
                issues.append(
                    ValidationIssue(
                        category="type_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual=f"Vec<{elem_type}>",
                        message=(
                            f"Planned fixed array `{planned}` for `{dec.c_construct}`, "
                            f"but generated Rust used `Vec<{elem_type}>`."
                        ),
                    )
                )
            return

        # 1b. Signedness & floating-point width consistency
        if planned in ("u8", "u16", "u32", "u64", "usize") and "unsigned" in dec.c_construct.lower():
            signed_counterpart = "i" + planned[1:]
            if re.search(rf"\b{signed_counterpart}\b", rust_code) and not re.search(rf"\b{planned}\b", rust_code):
                issues.append(
                    ValidationIssue(
                        category="type_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual=signed_counterpart,
                        message=f"Unsigned C construct `{dec.c_construct}` was mapped to signed `{signed_counterpart}` instead of `{planned}`.",
                    )
                )
        if planned in ("f32", "f64"):
            other_float = "f64" if planned == "f32" else "f32"
            if re.search(rf":\s*{other_float}\b", rust_code) and not re.search(rf"\b{planned}\b", rust_code):
                issues.append(
                    ValidationIssue(
                        category="type_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual=other_float,
                        message=f"Floating-point `{dec.c_construct}` was mapped to `{other_float}` instead of `{planned}`.",
                    )
                )

        # 2. Owned heap container check (Box / Vec)
        if dec.ownership_mode == "owned":
            if "Box<" in planned and not re.search(r"\bBox\s*<|\bBox\s*::\s*new", rust_code):
                issues.append(
                    ValidationIssue(
                        category="ownership_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual="missing Box",
                        message=f"Expected owned `{planned}` for `{dec.c_construct}`.",
                    )
                )
            if "Vec<" in planned and not re.search(r"\bVec\s*<|\bvec!\s*\[", rust_code):
                issues.append(
                    ValidationIssue(
                        category="ownership_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual="missing Vec",
                        message=f"Expected owned `{planned}` for `{dec.c_construct}`.",
                    )
                )
            if re.search(r"\*mut\s+|\*const\s+", rust_code) and "raw_pointer" not in dec.ownership_mode:
                issues.append(
                    ValidationIssue(
                        category="ownership_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual="raw pointer",
                        message=f"Used raw pointer instead of planned owned `{planned}` for `{dec.c_construct}`.",
                    )
                )

        # 3. Borrowed / Mutable-borrow consistency
        if dec.ownership_mode in ("borrowed", "mutable_borrow") and re.search(r"\*mut\s+|\*const\s+", rust_code):
            issues.append(
                ValidationIssue(
                    category="ownership_consistency",
                    c_construct=dec.c_construct,
                    expected=planned,
                    actual="raw pointer",
                    message=f"Used raw pointer instead of planned `{planned}` for `{dec.c_construct}`.",
                )
            )

        if dec.ownership_mode == "borrowed":
            if "&" not in rust_code:
                issues.append(
                    ValidationIssue(
                        category="ownership_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual="no reference `&` found",
                        message=f"Planned borrowed `{planned}` for `{dec.c_construct}`, but no `&` reference found.",
                    )
                )
            if not dec.mutable and "const" in dec.c_construct and "&mut " in rust_code and "&" in planned and "&mut" not in planned:
                # Only flag if no immutable & borrow exists for the const pointer
                if not re.search(r":\s*&(?!mut\b)", rust_code):
                    issues.append(
                        ValidationIssue(
                            category="mutability_consistency",
                            c_construct=dec.c_construct,
                            expected=planned,
                            actual="&mut",
                            message=f"Const pointer `{dec.c_construct}` was planned as immutable `{planned}`, not `&mut`.",
                        )
                    )

        if dec.ownership_mode == "mutable_borrow":
            if "&mut" not in rust_code:
                issues.append(
                    ValidationIssue(
                        category="mutability_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual="no `&mut` found",
                        message=f"Planned mutable borrow `{planned}` for `{dec.c_construct}`, but no `&mut` found.",
                    )
                )

        # 3b. Explicit lifetime consistency (e.g. &'a T)
        if re.search(r"&'[a-z_]+\b", planned) and not re.search(r"<'[a-z_]+|&'[a-z_]+\b", rust_code):
            issues.append(
                ValidationIssue(
                    category="ownership_consistency",
                    c_construct=dec.c_construct,
                    expected=planned,
                    actual="missing lifetime annotation",
                    message=f"Planned explicit lifetime `{planned}` for `{dec.c_construct}`, but no lifetime annotation found.",
                )
            )

        # 4. Nullability consistency (Option<...>)
        if dec.nullable and "Option<" in planned:
            if "Option<" not in rust_code and "Some(" not in rust_code and "None" not in rust_code:
                issues.append(
                    ValidationIssue(
                        category="nullability_consistency",
                        c_construct=dec.c_construct,
                        expected=planned,
                        actual="no Option<T> handling",
                        message=f"Nullable `{dec.c_construct}` was planned as `{planned}`, but `Option` is missing.",
                    )
                )

        # 5. Struct field type consistency when `struct X.field` or `field: type` is specified
        if "." in dec.c_construct and re.match(r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$", dec.c_construct):
            field_name = dec.c_construct.split(".", 1)[1]
            if re.search(rf"\b{re.escape(field_name)}\s*:", rust_code):
                if not re.search(rf"\b{re.escape(field_name)}\s*:\s*{re.escape(planned)}\b", rust_code):
                    issues.append(
                        ValidationIssue(
                            category="struct_validation",
                            c_construct=dec.c_construct,
                            expected=f"{field_name}: {planned}",
                            actual="different field type",
                            message=f"Struct field `{field_name}` does not match planned type `{planned}`.",
                        )
                    )

    @staticmethod
    def _check_ub_safety_plan(
        rust_code: str, plan: MigrationPlan, issues: list[ValidationIssue]
    ) -> None:
        for ub_dec in plan.ub_safety_plan:
            if not ub_dec.required_pattern_hint or ub_dec.severity != "high":
                continue
            if not re.search(ub_dec.required_pattern_hint, rust_code):
                issues.append(
                    ValidationIssue(
                        category="ub_safety",
                        c_construct=f"{ub_dec.ub_category} (line {ub_dec.line or '-'})",
                        expected=ub_dec.rust_strategy,
                        actual="required safety pattern missing",
                        message=(
                            f"High-severity UB `{ub_dec.ub_category}` requires: {ub_dec.rust_strategy}"
                        ),
                    )
                )
