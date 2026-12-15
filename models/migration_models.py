"""Pydantic models for migration planning, Rust generation, compilation, and state."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal, Optional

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


class VerificationLevel(str, Enum):
    """Graduated 4-tier verification level."""

    COMPILED = "COMPILED"
    BEHAVIOURALLY_VERIFIED = "BEHAVIOURALLY_VERIFIED"
    SAFETY_REVIEWED = "SAFETY_REVIEWED"
    FULLY_VERIFIED = "FULLY_VERIFIED"


class VerificationChecklist(BaseModel):
    """Individual pass/warn/fail/partial/not-run verification checks."""

    compilation: Literal["PASS", "FAIL", "NOT_RUN"] = "NOT_RUN"
    differential_testing: Literal["PASS", "FAIL", "NOT_RUN"] = "NOT_RUN"
    memory_safety_analysis: Literal["PASS", "WARN", "FAIL", "NOT_RUN"] = "NOT_RUN"
    unsafe_code_review: Literal["PASS", "WARN", "FAIL", "NOT_RUN"] = "NOT_RUN"
    edge_case_testing: Literal["PASS", "PARTIAL", "FAIL", "NOT_RUN"] = "NOT_RUN"


class MigrationDecision(BaseModel):
    """Structured per-construct C-to-Rust representation and ownership decision."""

    c_construct: str
    planned_rust_representation: str
    ownership_mode: Literal[
        "copy", "owned", "borrowed", "mutable_borrow", "raw_pointer", "drop"
    ] = "copy"
    nullable: bool = False
    mutable: bool = False
    reason: str = ""


class UBSafetyDecision(BaseModel):
    """Maps a detected C UB finding to a required Rust safety strategy."""

    ub_category: str
    severity: Literal["high", "medium", "low"] = "medium"
    repair_type: Literal["behaviour_preserving", "behaviour_changing"] = "behaviour_preserving"
    line: Optional[int] = None
    rust_strategy: str
    required_pattern_hint: str = ""
    behavioural_difference_note: str = ""


class MigrationPlan(BaseModel):
    """Structured migration plan produced by the Migration Planning Agent."""

    migration_strategy: str = "Idiomatic Rust"
    type_mappings: dict[str, str] = Field(default_factory=dict)
    function_mappings: dict[str, str] = Field(default_factory=dict)
    struct_mappings: dict[str, str] = Field(default_factory=dict)
    decision_table: list[MigrationDecision] = Field(default_factory=list)
    ub_risk_level: Literal["low", "medium", "high"] = "low"
    ub_safety_plan: list[UBSafetyDecision] = Field(default_factory=list)
    ownership_patterns: list[str] = Field(default_factory=list)
    pointer_conversions: list[str] = Field(default_factory=list)
    memory_strategy: str = "Stack allocation"
    rust_imports: list[str] = Field(default_factory=list)
    stdlib_alternatives: dict[str, str] = Field(default_factory=dict)
    semantic_differences: list[str] = Field(default_factory=list)
    unsafe_required: bool = False
    unsafe_justification: Optional[str] = None
    confidence_level: Literal["high", "medium", "low"] = "high"
    confidence_reasons: list[str] = Field(default_factory=list)
    dependency_migration_order: list[str] = Field(default_factory=list)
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
    """Structured compiler error or warning with root-cause metadata."""

    type: str = "compile_error"
    code: Optional[str] = None
    message: str
    file: Optional[str] = None
    line: Optional[int] = None
    column: Optional[int] = None
    expected_type: Optional[str] = None
    found_type: Optional[str] = None
    root_cause: str = ""
    suggested_fix: str = ""


class CompilationResult(BaseModel):
    """Result of compiling generated Rust code."""

    compiled: bool
    binary_path: Optional[str] = None
    errors: list[CompilerError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    raw_stderr: str = ""
    attempt: int = 1
    compile_time_seconds: Optional[float] = None
    rustc_version: Optional[str] = None


class VerificationResult(BaseModel):
    """Final assessment produced by the Verification Agent."""

    status: VerificationStatus
    verification_level: Optional[VerificationLevel] = None
    behaviour_classification: Literal[
        "BEHAVIOUR_PRESERVING",
        "VERIFIED_WITH_SAFETY_IMPROVEMENTS",
        "COMPILED_INSUFFICIENT_VERIFICATION",
        "SEMANTIC_DIFFERENCES",
        "MIGRATION_FAILED",
    ] = "BEHAVIOUR_PRESERVING"
    unverified_notes: list[str] = Field(default_factory=list)
    checklist: VerificationChecklist = Field(default_factory=VerificationChecklist)
    summary: str
    unresolved_differences: list[str] = Field(default_factory=list)
    memory_safety_notes: list[str] = Field(default_factory=list)
    unsupported_c_features: list[str] = Field(default_factory=list)
    unsafe_rust_used: bool = False
    manual_review_required: bool = False
    manual_review_reasons: list[str] = Field(default_factory=list)
    resolved_ub_findings: list[str] = Field(default_factory=list)
    unresolved_ub_findings: list[str] = Field(default_factory=list)
    formal_equivalence_claimed: bool = False


class RepairHistoryEntry(BaseModel):
    """Single step in the validation/compilation/behavioural repair timeline."""

    stage: Literal["validation", "compilation", "behaviour"]
    attempt: int
    outcome: Literal["SUCCESS", "FAILED"]
    summary: str = ""


class AgentErrorDetail(BaseModel):
    """Structured diagnostic for any error that halts or degrades an agent stage."""

    error_id: str
    stage: str
    category: str = "agent_error"
    file: Optional[str] = None
    function_name: Optional[str] = None
    line: Optional[int] = None
    condition: str = ""
    message: str
    suggested_action: str = ""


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
    llm_models_used: list[str] = Field(default_factory=list)
    repair_history: list[RepairHistoryEntry] = Field(default_factory=list)
    structured_errors: list[AgentErrorDetail] = Field(default_factory=list)
    error_message: Optional[str] = None
    verification_status: Optional[VerificationStatus] = None
