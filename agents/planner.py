"""Migration Planning Agent (Agent 3): Creates a structured Rust migration plan."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from core.llm_client import LLMClient
from core.model_context import ModelContextBuilder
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

        sections = [
            ModelContextBuilder.json_section("C Analysis Report", analysis),
            ModelContextBuilder.code_section(f"Original C Source ({analysis.file})", source_code, "c"),
        ]
        if c2rust_baseline:
            sections.append(
                ModelContextBuilder.code_section(
                    "Deterministic C2Rust Baseline (unsafe reference — lift raw pointers, extern C calls, and unsafe blocks into safe idiomatic Rust)",
                    c2rust_baseline,
                    "rust",
                )
            )
        context = ModelContextBuilder.compose("migration_planning", *sections)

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
            "- For every pointer and pointer-to-pointer, explicitly track pointer depth, "
            "the storage location containing the pointer, the pointee, and all aliases.\n"
            "- Distinguish changing a pointee's value from changing the pointer variable "
            "to refer to a different object. These are different operations in C.\n"
            "- For `T **`, preserve both levels of indirection and the identity of the "
            "pointer variable being modified. Do not silently reduce `T **` to `&mut T`.\n"
            "- Trace pointer state across every function call, including pointer "
            "redirection, nested dereferences, and later accesses through aliases.\n"
            "- Use nested mutable references only when Rust's exclusive-borrow and "
            "lifetime rules can represent the original alias relationships. Otherwise, "
            "select an explicitly justified raw-pointer strategy and record its unsafe "
            "requirements in the migration and safety plans.\n"
            "- Do not access a value directly while it is mutably borrowed through a "
            "reference. Preserve access through the appropriate reference when that "
            "matches the original C behavior.\n"
            "- Include pointer-to-pointer mutations and pointer redirection in the "
            "decision table, with a step-by-step explanation of how each C operation "
            "will be represented in Rust.\n"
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
            "return values, and exit codes. For scanf-based input, plan streaming token reads that "
            "accept arbitrary whitespace and do not wait for EOF after a prompt.\n"
            "- Plan for concise, idiomatic Rust rather than a mechanical C-shaped translation. "
            "Identify simplifications that remove genuinely redundant parameters, variables, "
            "temporary collections, loops, or helper abstractions when Rust provides an equivalent "
            "construct (for example, a slice already carries its length).\n"
            "- Use `analysis.semantic_profile.integer_semantics` and `evaluation_order_notes` to plan "
            "explicit integer conversions (signed/unsigned, narrowing, negative-to-unsigned, division, shifts) "
            "and statement sequencing; never assume Rust arithmetic or evaluation order silently matches C.\n"
            "- Use `analysis.ub_report.findings` (`classification`, `evidence`, `root_cause`) to distinguish "
            "DEFINITE_UB, POTENTIAL_UB, IMPLEMENTATION_DEFINED, UNSPECIFIED_BEHAVIOUR, and SAFE.\n"
            "- Do NOT choose `Rc<T>` or `Arc<T>` unless there is explicit evidence of shared ownership; "
            "never mix exclusive `Box<T>` ownership with unrestricted shared mutable aliasing.\n"
            "- Populate `supporting_evidence`, `safety_implications`, `compatibility_requirements`, "
            "`confidence`, and `unresolved_concerns` on `decision_table` entries.\n"
            "- For each worthwhile simplification, populate `simplification_decisions` with the C "
            "construct, proposed Rust simplification, reason, whether behavior is preserved, and "
            "API/ABI compatibility impact. Do not invent simplifications merely to reduce line count.\n"
            "- When planning function signatures, distinguish internal implementation details from "
            "public API and C ABI contracts. Remove a redundant length parameter only when all call "
            "sites and compatibility requirements permit it. If compatibility is unknown, preserve "
            "the contract and mark the decision as requiring review rather than silently changing it.\n"
            "- Populate `code_quality_constraints` with concrete constraints: avoid unused variables, "
            "unnecessary helpers/wrappers, needless cloning/allocations, and generic input frameworks "
            "when a simpler equivalent is sufficient. Prefer standard-library iterators and slices "
            "when they preserve the C program's semantics.\n"
            "- Populate `compatibility_constraints` with any public API, ABI, calling-convention, "
            "or externally consumed symbol requirements discovered in the source or analysis.\n"
            "- Identify any semantic differences or unsafe requirements.\n\n"
            f"{context}"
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
        # scanf consumes whitespace-delimited tokens incrementally. A read_to_string-based
        # strategy can block until EOF and read_line-per-value breaks same-line inputs.
        plan.stdin_strategy = self._infer_stdin_strategy(source_code)
        plan.io_strategy = self._infer_io_strategy(source_code, plan.stdin_strategy)
        self._reconcile_and_enrich_plan(plan, analysis)
        return plan

    @staticmethod
    def _infer_stdin_strategy(source_code: str) -> str:
        """Choose an input strategy from the C APIs actually used by the source."""
        if re.search(r"\bscanf\s*\(", source_code):
            return "streaming_tokens"
        if re.search(r"\b(?:fgets|getline)\s*\(", source_code):
            return "line_oriented"
        return "auto"

    @staticmethod
    def _infer_io_strategy(source_code: str, stdin_strategy: str) -> str:
        """Classify overall I/O strategy including binary and file I/O."""
        if re.search(r"\b(?:fread|fwrite)\s*\(", source_code):
            return "binary_io"
        if re.search(r"\b(?:fopen|fprintf|fscanf)\s*\(", source_code):
            return "file_io"
        return stdin_strategy

    @staticmethod
    def _reconcile_and_enrich_plan(plan: MigrationPlan, analysis: CAnalysisReport) -> None:
        """Deterministically reconcile contradictions and surface Stage 1-3 constraints."""
        # 1. Platform & hardware constraints
        ti = analysis.type_profile.target_info
        if ti.data_model:
            abi_note = f"Target ABI: {ti.data_model} (long={ti.long_bits}-bit, ptr={ti.pointer_bits}-bit, char_signed={ti.char_signed})."
            if abi_note not in plan.platform_constraints:
                plan.platform_constraints.append(abi_note)
        if analysis.type_profile.volatile_qualifiers:
            vol_note = "Preserve volatile hardware/MMIO semantics via ptr::read_volatile / ptr::write_volatile."
            if vol_note not in plan.platform_constraints:
                plan.platform_constraints.append(vol_note)
        if analysis.type_profile.atomic_qualifiers:
            atom_note = "Map _Atomic declarations to std::sync::atomic::Atomic* with explicit memory ordering."
            if atom_note not in plan.platform_constraints:
                plan.platform_constraints.append(atom_note)
        if any(f.is_bitfield for s in analysis.type_profile.structs for f in s.fields) or analysis.type_profile.unions:
            layout_note = "Preserve C struct/union layout with #[repr(C)] or explicit bitfield/union wrappers."
            if layout_note not in plan.platform_constraints:
                plan.platform_constraints.append(layout_note)

        ep = getattr(analysis, "embedded_profile", None)
        if ep and ep.is_embedded:
            plan.no_std_required = ep.requires_no_std
            plan.embedded_target = ep.target_architecture
            if ep.requires_no_std:
                no_std_note = "Target requires `#![no_std]` (`core::` only; avoid `std::`, `println!`, and unguarded heap allocation)."
                if no_std_note not in plan.platform_constraints:
                    plan.platform_constraints.append(no_std_note)
            if ep.mmio_registers:
                mmio_note = f"Use `core::ptr::read_volatile`/`write_volatile` for MMIO registers ({len(ep.mmio_registers)} detected)."
                if mmio_note not in plan.platform_constraints:
                    plan.platform_constraints.append(mmio_note)
            if ep.interrupt_handlers:
                isr_note = f"Interrupt handlers ({', '.join(ep.interrupt_handlers)}) require ABI/critical-section review."
                if isr_note not in plan.platform_constraints:
                    plan.platform_constraints.append(isr_note)

        # 2. Integer & semantic warnings from Stage 2
        int_cats = {ev.category for ev in analysis.semantic_profile.integer_semantics}
        if int_cats & {"signed_unsigned_conversion", "negative_to_unsigned", "implicit_narrowing"}:
            w = f"Integer conversion semantics detected ({', '.join(sorted(int_cats))}); use explicit Rust casts/checked arithmetic."
            if w not in plan.warnings:
                plan.warnings.append(w)
        if any(se.mutates_static_locals for se in analysis.semantic_profile.side_effects):
            w = "Static local state detected; replace with explicit state struct or Mutex/OnceLock instead of static mut."
            if w not in plan.warnings:
                plan.warnings.append(w)

        # 3. Reconcile contradictory decisions in decision_table
        for dec in plan.decision_table:
            rep_lower = dec.planned_rust_representation.lower()
            reason_lower = dec.reason.lower()
            if dec.ownership_mode == "raw_pointer" or "*mut " in rep_lower or "*const " in rep_lower:
                if not plan.unsafe_required:
                    plan.unsafe_required = True
                    if not plan.unsafe_justification:
                        plan.unsafe_justification = f"Raw pointer planned for `{dec.c_construct}`."
                    plan.consistency_warnings.append(
                        f"Reconciled unsafe_required=True because `{dec.c_construct}` uses raw_pointer representation."
                    )
            if dec.ownership_mode == "owned" and ("box<" in rep_lower or "box" in reason_lower) and (
                "shared" in rep_lower or "shared" in reason_lower or "alias" in rep_lower or "rc<" in rep_lower
            ):
                plan.consistency_warnings.append(
                    f"Ownership contradiction for `{dec.c_construct}`: exclusive `owned` (Box<T>) conflicts with shared mutable aliasing."
                )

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
        if analysis.type_profile.atomic_qualifiers:
            reasons.append("Contains `_Atomic` concurrency declarations requiring std::sync::atomic alignment.")
        if analysis.type_profile.function_pointers:
            reasons.append("Contains function pointers requiring explicit callback/signature alignment.")
        if analysis.memory_profile.max_pointer_depth >= 2:
            reasons.append(f"Contains multi-level pointers (depth {analysis.memory_profile.max_pointer_depth}) requiring careful aliasing/lifetime handling.")
        if getattr(analysis, "embedded_profile", None) and analysis.embedded_profile.is_embedded:
            reasons.append("Embedded/bare-metal target with MMIO/ISR/real-time constraints requiring HIL verification.")
        if analysis.memory_profile.ownership_complexity == "high":
            reasons.append("High pointer/dynamic-memory ownership complexity.")
        if analysis.ub_report.has_critical_ub:
            reasons.append("Critical C undefined behaviour detected; safe Rust behaviour may differ on invalid paths.")

        if analysis.unsupported_constructs or len(reasons) >= 3:
            return "low", reasons
        if reasons:
            return "medium", reasons
        return "high", ["Standard C constructs with clear safe Rust mappings."]
