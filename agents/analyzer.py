"""C Code Analyzer Agent (Agent 2): Combines Clang AST analysis with LLM semantic understanding."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from core.clang_parser import ClangParser
from core.llm_client import LLMClient
from core.model_context import ModelContextBuilder
from models.analysis_models import CAnalysisReport

logger = logging.getLogger(__name__)


class SemanticAnalysisSupplement(BaseModel):
    """LLM-generated semantic summary and risk insights."""

    program_summary: str
    error_handling_patterns: list[str] = Field(default_factory=list)
    additional_migration_risks: list[str] = Field(default_factory=list)
    memory_safety_risks: list[str] = Field(default_factory=list)
    unsupported_constructs: list[str] = Field(default_factory=list)


class AnalyzerAgent:
    """Analyses a C source file using Clang AST and optional LLM semantic enrichment."""

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        clang_parser: Optional[ClangParser] = None,
    ) -> None:
        self.llm_client = llm_client
        self.clang_parser = clang_parser or ClangParser()

    def analyze(self, c_file_path: Path) -> CAnalysisReport:
        """Analyze the C file without modifying it and return a CAnalysisReport."""
        logger.info("Analyzing C source file: %s", c_file_path)
        report = self.clang_parser.parse_file(c_file_path)

        if self.llm_client is not None:
            source_code = c_file_path.read_text(encoding="utf-8", errors="replace")
            context = ModelContextBuilder.compose(
                "semantic_analysis",
                ModelContextBuilder.json_section("Clang AST Summary", report),
                ModelContextBuilder.code_section(f"C Source ({report.file})", source_code, "c"),
            )
            prompt = (
                "Analyze this C program and its Clang AST summary.\n"
                "Do not translate it to Rust yet. Summarize what the program does, "
                "its error-handling behavior, and subtle C-to-Rust migration risks "
                "(including integer overflow, division by zero, input/EOF behavior, "
                "pointer aliasing, and unsupported constructs). Treat Clang facts as "
                "structural evidence; do not claim that static analysis proves safety.\n\n"
                f"{context}"
            )
            try:
                supplement = self.llm_client.generate_structured(
                    prompt=prompt,
                    response_schema=SemanticAnalysisSupplement,
                    system_instruction="You are an expert C static analysis engineer.",
                )
                report.program_summary = supplement.program_summary
                for item in supplement.error_handling_patterns:
                    if item not in report.error_handling_patterns:
                        report.error_handling_patterns.append(item)
                for risk in supplement.additional_migration_risks:
                    if risk not in report.migration_risks:
                        report.migration_risks.append(risk)
                for mrisk in supplement.memory_safety_risks:
                    if mrisk not in report.memory_profile.memory_safety_risks:
                        report.memory_profile.memory_safety_risks.append(mrisk)
                for unsup in supplement.unsupported_constructs:
                    if unsup not in report.unsupported_constructs:
                        report.unsupported_constructs.append(unsup)
            except Exception as exc:  # noqa: BLE001
                logger.warning("LLM semantic enrichment failed, using AST-only report: %s", exc)

        if not report.program_summary:
            report.program_summary = (
                f"C program '{report.file}' with functions {report.functions} "
                f"and constructs {report.constructs}."
            )

        return report
