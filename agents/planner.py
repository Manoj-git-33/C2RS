"""Migration Planning Agent (Agent 3): Creates a structured Rust migration plan."""

from __future__ import annotations

import logging
from pathlib import Path

from core.llm_client import LLMClient
from models.analysis_models import CAnalysisReport
from models.migration_models import MigrationPlan

logger = logging.getLogger(__name__)


class PlannerAgent:
    """Designs an idiomatic Rust migration strategy before code generation."""

    def __init__(self, llm_client: LLMClient) -> None:
        self.llm_client = llm_client

    def plan(self, c_file_path: Path, analysis: CAnalysisReport) -> MigrationPlan:
        """Produce a structured MigrationPlan from the C source and analysis report."""
        logger.info("Creating migration plan for: %s", analysis.file)
        source_code = c_file_path.read_text(encoding="utf-8", errors="replace")

        prompt = (
            "You are a C-to-Rust migration architect. Create a detailed, structured migration plan "
            "for the C program below. DO NOT write the final Rust source code.\n\n"
            "Requirements:\n"
            "- Map C types to Rust types considering C platform semantics (e.g., LP64/LLP64 int -> i32, "
            "overflow behavior such as wrapping_add/checked semantics if relevant, division truncation).\n"
            "- Plan ownership and borrowing patterns instead of raw pointers wherever safe.\n"
            "- Plan memory management (Stack allocation, Vec, Box, String) instead of malloc/free.\n"
            "- Preserve externally observable behavior: stdout, prompts without trailing newlines "
            "(flush stdout before stdin reads!), stdin parsing (scanf whitespace/token behavior), "
            "return values, and exit codes.\n"
            "- Identify any semantic differences or unsafe requirements.\n\n"
            f"C Analysis Report:\n{analysis.model_dump_json(indent=2)}\n\n"
            f"Original C Source ({analysis.file}):\n```c\n{source_code}\n```"
        )

        return self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=MigrationPlan,
            system_instruction=(
                "You are an expert systems architect specializing in safe, idiomatic C-to-Rust migration."
            ),
        )
