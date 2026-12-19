"""Deterministic UB-to-Rust safety strategy mapper."""

from __future__ import annotations

from models.analysis_models import UBAnalysisReport, UBFinding
from models.migration_models import UBSafetyDecision

UB_STRATEGY_MAP: dict[str, tuple[str, str, str]] = {
    "integer_overflow": (
        "Use `checked_add`/`checked_sub`/`checked_mul` with explicit error handling (never `wrapping_*` fallback).",
        "checked_add|checked_sub|checked_mul|overflowing_",
        "C signed overflow is UB; Rust uses `checked_*` with explicit error handling instead of silent wrapping.",
    ),
    "division": (
        "Guard denominator `!= 0` and `i32::MIN / -1` using `checked_div`/`checked_rem` with explicit error handling.",
        "checked_div|checked_rem|!= 0|== 0",
        "C division by zero and `INT_MIN / -1` are UB; Rust `checked_div`/`checked_rem` handles both safely.",
    ),
    "array_access": (
        "Use bounds-checked `.get()` / `.get_mut()` or explicit index bounds validation.",
        r"\.get\(|\.get_mut\(|len\(\)",
        "Out-of-bounds C access is UB; Rust `.get()`/`.get_mut()` safely prevents memory corruption (changing invalid-path behavior).",
    ),
    "null_pointers": (
        "Represent nullable pointers as `Option<T>` / `Option<&T>` and handle `None`.",
        "Option<|Some\\(|None",
        "Null dereference in C is UB; Rust `Option` enforces explicit null handling.",
    ),
    "use_after_free": (
        "Replace manual allocation with Rust ownership (`Box<T>`/`Vec<T>`) and remove manual `free`.",
        "Box<|Box::new|Vec<|vec!\\[",
        "Use-after-free is eliminated at compile time by Rust ownership.",
    ),
    "double_free": (
        "Use Rust RAII (`Drop`) via `Box<T>`/`Vec<T>` with no manual deallocation.",
        "Box<|Box::new|Vec<|vec!\\[",
        "Double-free is eliminated by Rust single-owner Drop semantics.",
    ),
    "memory_leak": (
        "Replace manual `malloc`/`calloc`/`realloc` with RAII-managed `Box<T>` or `Vec<T>`.",
        "Box<|Box::new|Vec<|vec!\\[",
        "Memory leaks from missing `free()` calls are prevented by Rust automatic Drop.",
    ),
    "uninitialized_variables": (
        "Initialize all variables explicitly before reading.",
        "let ",
        "Uninitialized stack reads in C are UB; Rust requires deterministic initialization.",
    ),
    "invalid_pointer_arithmetic": (
        "Replace pointer arithmetic with safe slice indexing or iterators.",
        r"\.iter\(|\.get\(|\[",
        "Out-of-bounds pointer arithmetic is replaced with bounds-checked slice access.",
    ),
    "shift_operations": (
        "Use `checked_shl`/`checked_shr` or `wrapping_shl`/`wrapping_shr` with masked shift counts.",
        "checked_shl|checked_shr|wrapping_shl|wrapping_shr",
        "Invalid C shift counts are UB; Rust enforces deterministic shift semantics.",
    ),
    "type_conversion": (
        "Use `try_into()` or explicit `as` casts with documented truncation behavior.",
        r"try_into\(| as ",
        "Lossy C conversions are made explicit in Rust.",
    ),
    "evaluation_order": (
        "Split unsequenced side effects or multi-call subexpressions into separate let-bindings.",
        "let ",
        "C evaluation order is unspecified/unsequenced; Rust evaluates left-to-right deterministically.",
    ),
    "concurrency": (
        "Replace shared non-atomic globals with `std::sync::atomic::Atomic*` or `Arc<Mutex<T>>`.",
        "Atomic|Mutex|Arc",
        "C data races are UB; Rust enforces thread-safety via Send/Sync and synchronization primitives.",
    ),
}


def _select_action_policy(finding: UBFinding) -> str:
    cls = getattr(finding, "classification", "POTENTIAL_UB")
    if cls == "SAFE":
        return "preserve_defined"
    if cls in ("IMPLEMENTATION_DEFINED", "UNSPECIFIED_BEHAVIOUR"):
        return "compatibility_wrapper" if finding.category == "type_conversion" else "preserve_defined"
    if finding.category in ("evaluation_order", "concurrency"):
        return "manual_intervention"
    if finding.category in ("integer_overflow", "division", "array_access", "null_pointers", "shift_operations"):
        return "add_runtime_check"
    if cls == "UNKNOWN":
        return "manual_intervention"
    return "add_runtime_check"


def build_ub_safety_plan(ub_report: UBAnalysisReport) -> tuple[str, list[UBSafetyDecision]]:
    """Classify overall UB risk level and map each UBFinding to a Rust safety decision."""
    if not ub_report.findings:
        return "low", []

    decisions: list[UBSafetyDecision] = []
    seen_keys: set[tuple[str, int | None]] = set()
    has_non_safe = False
    for finding in ub_report.findings:
        key = (finding.category, finding.line)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        cls = getattr(finding, "classification", "POTENTIAL_UB")
        if cls != "SAFE":
            has_non_safe = True
        strategy, hint, note = UB_STRATEGY_MAP.get(
            finding.category,
            ("Apply safe Rust checks.", "", "Safe Rust prevents C undefined behaviour."),
        )
        action_policy = _select_action_policy(finding)
        repair_type = (
            "behaviour_changing"
            if cls != "SAFE"
            and finding.category in {"integer_overflow", "division", "array_access", "null_pointers", "shift_operations"}
            else "behaviour_preserving"
        )
        decisions.append(
            UBSafetyDecision(
                ub_category=finding.category,
                severity=finding.severity,
                ub_classification=cls,  # type: ignore[arg-type]
                action_policy=action_policy,  # type: ignore[arg-type]
                repair_type=repair_type,  # type: ignore[arg-type]
                line=finding.line,
                rust_strategy=strategy,
                required_pattern_hint=hint,
                behavioural_difference_note=note,
            )
        )

    risk_level = "high" if ub_report.has_critical_ub else ("medium" if has_non_safe else "low")
    return risk_level, decisions
