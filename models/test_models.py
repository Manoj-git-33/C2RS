"""Pydantic models for automated differential testing."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class TestCase(BaseModel):
    """Single deterministic test case to run against both C and Rust binaries."""

    __test__ = False

    name: str
    category: str = "normal"
    stdin_data: str = ""
    args: list[str] = Field(default_factory=list)
    description: str = ""


class ExecutionOutcome(BaseModel):
    """Captured execution output of a compiled binary."""

    executed: bool
    stdout: str = ""
    stderr: str = ""
    exit_code: Optional[int] = None
    timed_out: bool = False
    error_message: Optional[str] = None


class TestCaseResult(BaseModel):
    """Comparison result for a single differential test case."""

    __test__ = False

    test_case: TestCase
    c_outcome: ExecutionOutcome
    rust_outcome: ExecutionOutcome
    execution_success: bool = False
    output_equivalent: bool = False
    exit_code_equivalent: bool = False
    behaviourally_equivalent: bool = False
    differences: list[str] = Field(default_factory=list)


class TestSuiteResult(BaseModel):
    """Aggregated differential testing results."""

    __test__ = False

    c_compiled: bool = False
    c_compile_error: Optional[str] = None
    c_compile_time_seconds: Optional[float] = None
    rust_compiled: bool = False
    total_tests: int = 0
    passed_tests: int = 0
    failed_tests: int = 0
    nondeterministic_detected: bool = False
    testing_limitations: list[str] = Field(default_factory=list)
    results: list[TestCaseResult] = Field(default_factory=list)
