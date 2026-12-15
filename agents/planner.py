"""Migration Planning Agent (Agent 3): Creates a structured Rust migration plan."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from core.llm_client import LLMClient
from core.ub_safety_planner import build_ub_safety_plan
from models.analysis_models import CAnalysisReport
from models.migration_models import MigrationPlan

logger = logging.getLogger(__name__)


class PlannerAgent:
    """Designs an idiomatic Rust migration strategy before code generation."""

    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    def plan(
        self,
        c_file_path: Path,
        analysis: CAnalysisReport,
        c2rust_baseline: Optional[str] = None,
    ) -> MigrationPlan:
        """Produce a structured MigrationPlan from the C source, analysis, and optional C2Rust baseline."""
        logger.info("Creating migration plan for: %s", analysis.file)
        source_code = c_file_path.read_text(encoding="utf-8", errors="replace")

        baseline_section = ""
        if c2rust_baseline:
            baseline_section = (
                "\n\nDeterministic C2Rust Baseline (unsafe reference — plan how to lift raw pointers, "
                "`extern \"C\"` calls, and `unsafe` blocks into safe, idiomatic Rust):\n"
                f"```rust\n{c2rust_baseline}\n```"
            )

        prompt = (
            "You are a C-to-Rust migration architect. Create a detailed, structured migration plan "
            "for the C program below. DO NOT write the final Rust source code.\n\n"
            "Requirements:\n"
            "- Map C types to Rust types using `analysis.type_profile.target_info` (`data_model`, `long_bits`, "
            "`pointer_bits`, `char_signed`) and `analysis.type_profile.integer_types`:\n"
            "  * Respect target ABI widths: on LLP64 (64-bit Windows) and ILP32, `long`/`unsigned long` are 32-bit "
            "(`i32`/`u32`), whereas on LP64 (64-bit Linux) they are 64-bit (`i64`/`u64`).\n"
            "  * Preserve signedness (`unsigned int` -> `u32`, `unsigned short` -> `u16`, `unsigned long` -> `u32`/`u64`, "
            "`char` scalar -> `i8` or `u8` per `char_signed`, `char[]`/`char*` -> `&str`/`String`/`[u8; N]`).\n"
            "  * Preserve floating-point precision (`float` -> `f32`, `double` -> `f64`, C float-to-double promotion).\n"
            "  * Map `void*` to safe generics/slices when possible, or `*mut std::ffi::c_void` / `*const std::ffi::c_void`.\n"
            "  * Preserve `typedef`, `enum` values, `struct`/`union` layout, `volatile` access, and bit-fields (`bitfield_width`).\n"
            "- Plan ownership, borrowing, and lifetimes instead of raw pointers wherever safe:\n"
            "  * Non-owning pointer parameters: `&T` (immutable), `&mut T` (mutable), `&[T]` / `&mut [T]` (pointer+length array slices).\n"
            "  * Nullable borrowed pointers: `Option<&T>` or `Option<&mut T>`.\n"
            "  * Heap allocations (`malloc`/`calloc`/`realloc`): `Box<T>`, `Vec<T>`, or `Option<Box<T>>` (no manual `free`).\n"
            "  * Returning borrowed references: add explicit lifetime annotations (e.g., `fn pick<'a>(a: &'a T, b: &'a T) -> &'a T`) "
            "when returning a reference derived from input references; NEVER return a reference to a local variable (use owned `T` or `Box<T>`).\n"
            "  * Never emit `raw_pointer` (`*mut`/`*const`) or `unsafe` unless hardware/FFI semantics strictly require it.\n"
            "- Use `analysis.semantic_profile` (control_flow, data_flow_edges, pointer_aliases, "
            "side_effects, call_graph) to distinguish pure functions from functions mutating "
            "globals or pointer parameters (`&mut T`).\n"
            "- Populate `decision_table` with a concrete entry for EVERY key C construct in the program "
            "(primitive types, fixed arrays like `int numbers[5]`, `char *` strings vs mutable byte/char buffers, "
            "pointers, `malloc`/`calloc`/`realloc`, `free`, structs/enums). For each entry, explicitly decide:\n"
            "  * `ownership_mode`: `copy` | `owned` | `borrowed` | `mutable_borrow` | `raw_pointer` | `drop`\n"
            "  * `nullable`: whether the pointer can be NULL (`Option<...>`)\n"
            "  * `mutable`: whether the variable/target is mutated\n"
            "  * `reason`: why this representation preserves C semantics safely.\n"
            "- Use `analysis.memory_profile` (pointer declarations, dereferences, malloc/free counts, "
            "ownership_complexity, memory_safety_risks) to map heap allocations to `Box<T>` / `Vec<T>` "
            "and pointer parameters to `&T` / `&mut T`.\n"
            "- Plan memory management (Stack allocation, Vec, Box, String) instead of malloc/free.\n"
            "- Preserve externally observable behavior: stdout, prompts without trailing newlines "
            "(flush stdout before stdin reads!), stdin parsing (scanf whitespace/token behavior), "
            "return values, and exit codes.\n"
            "- Identify any semantic differences or unsafe requirements.\n\n"
            f"C Analysis Report:\n{analysis.model_dump_json(indent=2)}\n\n"
            f"Original C Source ({analysis.file}):\n```c\n{source_code}\n```"
            f"{baseline_section}"
        )

        plan = self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=MigrationPlan,
            system_instruction=(
                "You are an expert systems architect specializing in safe, idiomatic C-to-Rust migration."
            ),
        )
        # Ensure deterministic UB-to-Rust safety plan is always populated from UBAnalyzer
        ub_risk, ub_decisions = build_ub_safety_plan(analysis.ub_report)
        plan.ub_risk_level = ub_risk  # type: ignore[assignment]
        # Use deterministic regex hints from UB_STRATEGY_MAP rather than arbitrary LLM prose
        plan.ub_safety_plan = ub_decisions
        plan.dependency_migration_order = self.compute_dependency_order(analysis)
        conf_level, conf_reasons = self.assess_confidence(analysis)
        plan.confidence_level = conf_level  # type: ignore[assignment]
        plan.confidence_reasons = conf_reasons
        return plan

    @staticmethod
    def compute_dependency_order(analysis: CAnalysisReport) -> list[str]:
        """Compute topological callee-before-caller migration order across C functions."""
        fn_set = list(dict.fromkeys(analysis.functions))
        adj: dict[str, list[str]] = {fn: [] for fn in fn_set}
        for fn_info in analysis.function_details:
            if fn_info.name in adj:
                for callee in fn_info.calls:
                    if callee in adj and callee != fn_info.name and callee not in adj[fn_info.name]:
                        adj[fn_info.name].append(callee)
        for edge in analysis.semantic_profile.call_graph:
            if edge.caller in adj and edge.callee in adj and edge.callee != edge.caller:
                if edge.callee not in adj[edge.caller]:
                    adj[edge.caller].append(edge.callee)

        visited: set[str] = set()
        visiting: set[str] = set()
        order: list[str] = []

        def dfs(node: str) -> None:
            if node in visited or node in visiting:
                return
            visiting.add(node)
            for dep in adj.get(node, []):
                dfs(dep)
            visiting.discard(node)
            visited.add(node)
            order.append(node)

        for fn in fn_set:
            dfs(fn)
        return order

    @staticmethod
    def assess_confidence(analysis: CAnalysisReport) -> tuple[str, list[str]]:
        """Assess migration confidence deterministically from C complexity, UB, and unsupported features."""
        reasons: list[str] = []
        if analysis.unsupported_constructs:
            reasons.append(f"Unsupported/complex constructs: {', '.join(analysis.unsupported_constructs)}")
        if analysis.type_profile.volatile_qualifiers:
            reasons.append("Contains `volatile` hardware/register semantics requiring careful preservation.")
        if analysis.type_profile.function_pointers:
            reasons.append("Contains function pointers requiring explicit callback/signature alignment.")
        if analysis.memory_profile.ownership_complexity == "high":
            reasons.append("High pointer/dynamic-memory ownership complexity.")
        if analysis.ub_report.has_critical_ub:
            reasons.append("Critical C undefined behaviour detected; safe Rust behaviour may differ on invalid paths.")

        if analysis.unsupported_constructs or len(reasons) >= 3:
            return "low", reasons
        if reasons:
            return "medium", reasons
        return "high", ["Standard C constructs with clear safe Rust mappings."]
