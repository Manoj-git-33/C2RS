"""Pydantic models for automated differential testing."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class TestCase(BaseModel):
    """Single deterministic test case to run against both C and Rust binaries."""

    __test__ = False

    name: str
    category: str = "normal"
    stdin_data: str = ""
    args: list[str] = Field(default_factory=list)
    description: str = ""
    is_ub_or_invalid_c: bool = False
    ub_reason: Optional[str] = None
    float_tolerance: Optional[float] = None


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
    equivalence_classification: Literal[
        "BEHAVIOUR_PRESERVED", "SAFER_BEHAVIOUR", "MISMATCH", "UNVERIFIABLE"
    ] = "BEHAVIOUR_PRESERVED"
    ub_reason: Optional[str] = None
    mismatch_category: Literal[
        "none",
        "output_mismatch",
        "exit_code_mismatch",
        "runtime_crash",
        "timeout",
        "floating_point_mismatch",
        "integer_overflow_mismatch",
        "signedness_mismatch",
        "memory_mismatch",
        "io_mismatch",
        "ub_mismatch",
        "compilation_failure",
    ] = "none"
    is_conclusive: bool = True
    evidence_notes: list[str] = Field(default_factory=list)
    differences: list[str] = Field(default_factory=list)
    runtime_ub_status: Literal[
        "NO_UB_DETECTED",
        "UB_DETECTED",
        "UNAVAILABLE",
        "CHECK_FAILED",
    ] = "UNAVAILABLE"
    runtime_ub_details: list[str] = Field(default_factory=list)


class BranchInfo(BaseModel):
    """Single conditional or loop branch extracted from the C AST."""

    branch_id: str
    file: str
    line: int
    kind: str  # if, else_if, else, switch_case, switch_default, loop_entry
    description: str


class BranchCoverageReport(BaseModel):
    """Measured branch coverage from executing differential test cases."""

    total_branches: int = 0
    executed_branches: int = 0
    uncovered_branches: int = 0
    coverage_percent: float = 0.0
    branches: list[BranchInfo] = Field(default_factory=list)
    executed_branch_ids: list[str] = Field(default_factory=list)
    uncovered_details: list[str] = Field(default_factory=list)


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
    categories_covered: list[str] = Field(default_factory=list)
    branch_coverage: Optional[BranchCoverageReport] = None
    fuzz_tests_run: int = 0
    fuzz_failures_saved: list[str] = Field(default_factory=list)
    testing_limitations: list[str] = Field(default_factory=list)
    results: list[TestCaseResult] = Field(default_factory=list)
    blocked_tests: int = 0
    conclusive: bool = True
    inconclusive_reasons: list[str] = Field(default_factory=list)
