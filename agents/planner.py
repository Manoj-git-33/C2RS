"""Migration Planning Agent (Agent 3): Creates a structured Rust migration plan."""

from __future__ import annotations

import logging
import re
from pathlib import Path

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
    ) -> MigrationPlan:
        """Produce a structured MigrationPlan from the C source and static analysis."""
        logger.info("Creating migration plan for: %s", analysis.file)
        source_code = c_file_path.read_text(encoding="utf-8", errors="replace")

        context = ModelContextBuilder.compose(
            "migration_planning",
            ModelContextBuilder.json_section("C Analysis Report", analysis),
            ModelContextBuilder.code_section(f"Original C Source ({analysis.file})", source_code, "c"),
        )
        prompt = (
            "You are a C-to-Rust migration architect. Create a detailed, structured migration plan "
            "for the C program below. DO NOT write the final Rust source code.\n\n"
            "Requirements:\n"
            "- Map C types to Rust types considering C platform semantics (e.g., LP64/LLP64 int -> i32, "
            "overflow behavior such as wrapping_add/checked semantics if relevant, division truncation).\n"
            "- Plan ownership and borrowing patterns instead of raw pointers wherever safe.\n"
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
        # scanf consumes whitespace-delimited tokens incrementally. A read_to_string-based
        # strategy can block until EOF and read_line-per-value breaks same-line inputs.
        plan.stdin_strategy = self._infer_stdin_strategy(source_code)
        return plan

    @staticmethod
    def _infer_stdin_strategy(source_code: str) -> str:
        """Choose an input strategy from the C APIs actually used by the source."""
        if re.search(r"\bscanf\s*\(", source_code):
            return "streaming_tokens"
        if re.search(r"\b(?:fgets|getline)\s*\(", source_code):
            return "line_oriented"
        return "auto"
