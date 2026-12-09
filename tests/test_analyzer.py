"""Unit tests for Phase 2: ClangParser and AnalyzerAgent."""

from pathlib import Path

from agents.analyzer import AnalyzerAgent
from core.clang_parser import ClangParser

BASE_DIR = Path(__file__).resolve().parent.parent


def test_clang_parser_calculator() -> None:
    parser = ClangParser()
    report = parser.parse_file(BASE_DIR / "examples" / "basic" / "calculator.c")

    assert report.file == "calculator.c"
    assert "main" in report.functions
    assert "a" in report.variables
    assert "b" in report.variables
    assert "int" in report.data_types
    assert "stdio.h" in report.dependencies
    assert "conditionals" in report.constructs
    assert "io" in report.constructs
    assert report.pointers is False
    assert report.dynamic_memory is False
    assert report.complexity == "basic"


def test_clang_parser_pointer_operations() -> None:
    parser = ClangParser()
    report = parser.parse_file(BASE_DIR / "examples" / "advanced" / "pointer_operations.c")

    assert report.file == "pointer_operations.c"
    assert "swap" in report.functions
    assert "main" in report.functions
    assert report.pointers is True
    assert report.dynamic_memory is True
    assert report.complexity == "advanced"


def test_analyzer_agent_without_llm() -> None:
    agent = AnalyzerAgent(llm_client=None)
    report = agent.analyze(BASE_DIR / "examples" / "intermediate" / "array_operations.c")

    assert "sum_array" in report.functions
    assert "max_array" in report.functions
    assert "loops" in report.constructs
    assert report.program_summary
