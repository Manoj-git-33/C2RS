"""Pydantic models for migration planning, Rust generation, compilation, and state."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class MigrationState(str, Enum):
    """Lifecycle states managed by the Orchestrator Agent."""

    PENDING = "PENDING"
    ANALYZING = "ANALYZING"
    ANALYSIS_COMPLETED = "ANALYSIS_COMPLETED"
    PLANNING = "PLANNING"
    MIGRATING = "MIGRATING"
    COMPILING = "COMPILING"
    TESTING = "TESTING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    NEEDS_MANUAL_REVIEW = "NEEDS_MANUAL_REVIEW"


class VerificationStatus(str, Enum):
    """Final verification verdicts produced by the Verification Agent."""

    VERIFIED = "VERIFIED"
    COMPILED_BUT_NOT_FULLY_TESTED = "COMPILED_BUT_NOT_FULLY_TESTED"
    BEHAVIOUR_MISMATCH = "BEHAVIOUR_MISMATCH"
    COMPILATION_FAILED = "COMPILATION_FAILED"
    NEEDS_MANUAL_REVIEW = "NEEDS_MANUAL_REVIEW"


class MigrationPlan(BaseModel):
    """Structured migration plan produced by the Migration Planning Agent."""

    migration_strategy: str = "Idiomatic Rust"
    type_mappings: dict[str, str] = Field(default_factory=dict)
    function_mappings: dict[str, str] = Field(default_factory=dict)
    struct_mappings: dict[str, str] = Field(default_factory=dict)
    ownership_patterns: list[str] = Field(default_factory=list)
    pointer_conversions: list[str] = Field(default_factory=list)
    memory_strategy: str = "Stack allocation"
    rust_imports: list[str] = Field(default_factory=list)
    stdlib_alternatives: dict[str, str] = Field(default_factory=dict)
    semantic_differences: list[str] = Field(default_factory=list)
    unsafe_required: bool = False
    unsafe_justification: Optional[str] = None
    dependencies: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    unsupported_features: list[str] = Field(default_factory=list)


class GeneratedRustCode(BaseModel):
    """Structured output from the Rust Migration Agent."""

    rust_code: str
    explanation: str = ""
    unsafe_used: bool = False
    notes: list[str] = Field(default_factory=list)


class CompilerError(BaseModel):
    """Structured compiler error or warning."""

    type: str = "compile_error"
    code: Optional[str] = None
    message: str
    line: Optional[int] = None
    column: Optional[int] = None


class CompilationResult(BaseModel):
    """Result of compiling generated Rust code."""

    compiled: bool
    binary_path: Optional[str] = None
    errors: list[CompilerError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    raw_stderr: str = ""
    attempt: int = 1
    compile_time_seconds: Optional[float] = None


class VerificationResult(BaseModel):
    """Final assessment produced by the Verification Agent."""

    status: VerificationStatus
    summary: str
    unresolved_differences: list[str] = Field(default_factory=list)
    memory_safety_notes: list[str] = Field(default_factory=list)
    unsupported_c_features: list[str] = Field(default_factory=list)
    unsafe_rust_used: bool = False
    manual_review_required: bool = False
    manual_review_reasons: list[str] = Field(default_factory=list)
    formal_equivalence_claimed: bool = False


class MigrationRecord(BaseModel):
    """Persistent state record for a single file migration."""

    source_file: str
    source_path: str
    rust_file: Optional[str] = None
    rust_path: Optional[str] = None
    state: MigrationState = MigrationState.PENDING
    started_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None
    compile_attempts: int = 0
    error_message: Optional[str] = None
    verification_status: Optional[VerificationStatus] = None
