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
            "- Map C types to Rust types considering C platform semantics (e.g., LP64/LLP64 int -> i32, "
            "overflow behavior such as wrapping_add/checked semantics if relevant, division truncation).\n"
            "- Plan ownership and borrowing patterns instead of raw pointers wherever safe.\n"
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
        return plan
