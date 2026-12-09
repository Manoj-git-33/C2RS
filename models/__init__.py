"""Exported Pydantic models for agent communication."""

from models.analysis_models import (
    CAnalysisReport,
    DiagnosticInfo,
    FunctionInfo,
    VariableInfo,
)
from models.migration_models import (
    CompilationResult,
    CompilerError,
    GeneratedRustCode,
    MigrationPlan,
    MigrationRecord,
    MigrationState,
    VerificationResult,
    VerificationStatus,
)
from models.test_models import (
    ExecutionOutcome,
    TestCase,
    TestCaseResult,
    TestSuiteResult,
)

__all__ = [
    "CAnalysisReport",
    "CompilationResult",
    "CompilerError",
    "DiagnosticInfo",
    "ExecutionOutcome",
    "FunctionInfo",
    "GeneratedRustCode",
    "MigrationPlan",
    "MigrationRecord",
    "MigrationState",
    "TestCase",
    "TestCaseResult",
    "TestSuiteResult",
    "VariableInfo",
    "VerificationResult",
    "VerificationStatus",
]
