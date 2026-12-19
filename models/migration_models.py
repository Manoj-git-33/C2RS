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
    differential_testing: Literal["PASS", "FAIL", "NOT_RUN", "BLOCKED_UB"] = "NOT_RUN"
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
    supporting_evidence: list[str] = Field(default_factory=list)
    safety_implications: str = ""
    compatibility_requirements: str = ""
    dependencies: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "high"
    unresolved_concerns: list[str] = Field(default_factory=list)


class UBSafetyDecision(BaseModel):
    """Maps a detected C UB finding to a required Rust safety strategy."""

    ub_category: str
    severity: Literal["high", "medium", "low"] = "medium"
    ub_classification: Literal[
        "DEFINITE_UB",
        "POTENTIAL_UB",
        "RUNTIME_CONFIRMED_UB",
        "IMPLEMENTATION_DEFINED",
        "UNSPECIFIED_BEHAVIOUR",
        "SAFE",
        "UNKNOWN",
    ] = "POTENTIAL_UB"
    action_policy: Literal[
        "preserve_defined",
        "add_runtime_check",
        "compatibility_wrapper",
        "manual_intervention",
        "block_migration",
    ] = "add_runtime_check"
    repair_type: Literal["behaviour_preserving", "behaviour_changing"] = "behaviour_preserving"
    line: Optional[int] = None
    rust_strategy: str
    required_pattern_hint: str = ""
    behavioural_difference_note: str = ""


class SimplificationDecision(BaseModel):
    """A justified simplification from the C design to an equivalent Rust design."""

    c_construct: str
    rust_simplification: str
    reason: str
    behavior_preserved: bool = True
    api_compatibility_impact: Literal[
        "none", "internal_only", "public_api", "abi", "unknown"
    ] = "unknown"
    requires_manual_review: bool = False


class MigrationPlan(BaseModel):
    """Structured migration plan produced by the Migration Planning Agent."""

    migration_strategy: str = "Idiomatic Rust"
    type_mappings: dict[str, str] = Field(default_factory=dict)
    function_mappings: dict[str, str] = Field(default_factory=dict)
    struct_mappings: dict[str, str] = Field(default_factory=dict)
    decision_table: list[MigrationDecision] = Field(default_factory=list)
    simplification_decisions: list[SimplificationDecision] = Field(default_factory=list)
    code_quality_constraints: list[str] = Field(default_factory=list)
    compatibility_constraints: list[str] = Field(default_factory=list)
    stdin_strategy: Literal["auto", "streaming_tokens", "batch_tokens", "line_oriented"] = "auto"
    io_strategy: Literal["auto", "streaming_tokens", "line_oriented", "binary_io", "file_io"] = "auto"
    platform_constraints: list[str] = Field(default_factory=list)
    consistency_warnings: list[str] = Field(default_factory=list)
    no_std_required: bool = False
    no_main_required: bool = False
    embedded_target: Optional[str] = None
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
    is_primary: bool = True
    origin: Literal["generated_code", "dependency", "configuration", "toolchain", "unknown"] = "generated_code"
    compiler_suggestion: Optional[str] = None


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


class MemorySafetyEvidence(BaseModel):
    """Structured memory safety verification finding."""

    category: str
    c_location: Optional[str] = None
    rust_location: Optional[str] = None
    affected_symbol: str = ""
    root_cause: str = ""
    evidence: str = ""
    severity: Literal["high", "medium", "low"] = "medium"
    confidence: Literal["high", "medium", "low"] = "medium"
    detection_method: Literal["static_ast", "rust_inspection", "ub_plan_cross_check"] = "rust_inspection"
    status: Literal[
        "VIOLATION",
        "POTENTIAL_RISK",
        "SAFELY_TRANSFORMED",
        "NEEDS_MANUAL_REVIEW",
        "UNVERIFIED",
    ] = "POTENTIAL_RISK"
    resolved: bool = False
    uncertainty: str = ""


class VerificationGateResult(BaseModel):
    """Single deterministic verification gate outcome and supporting evidence."""

    gate: Literal[
        "source_semantic",
        "undefined_behaviour",
        "compilation",
        "behavioural",
        "memory_safety",
        "platform_compatibility",
    ]
    status: Literal["PASS", "WARN", "FAIL", "BLOCKED", "NOT_RUN"] = "NOT_RUN"
    evidence: str = ""


class VerificationResult(BaseModel):
    """Final assessment produced by the Verification Agent."""

    status: VerificationStatus
    final_verdict: Literal[
        "VERIFIED",
        "PARTIALLY_VERIFIED",
        "NEEDS_MANUAL_REVIEW",
        "BLOCKED",
        "FAILED",
    ] = "FAILED"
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
    memory_safety_findings: list[MemorySafetyEvidence] = Field(default_factory=list)
    unsupported_c_features: list[str] = Field(default_factory=list)
    unsafe_rust_used: bool = False
    manual_review_required: bool = False
    manual_review_reasons: list[str] = Field(default_factory=list)
    resolved_ub_findings: list[str] = Field(default_factory=list)
    unresolved_ub_findings: list[str] = Field(default_factory=list)
    verification_gates: list[VerificationGateResult] = Field(default_factory=list)
    contradictions_detected: list[str] = Field(default_factory=list)
    hardware_verification_status: Literal[
        "NOT_APPLICABLE",
        "HOST_ONLY",
        "TARGET_COMPILED",
        "HARDWARE_HIL_REQUIRED",
    ] = "NOT_APPLICABLE"
    formal_equivalence_claimed: bool = False


class RepairHistoryEntry(BaseModel):
    """Single step in the validation/compilation/behavioural repair timeline."""

    stage: Literal["validation", "compilation", "behaviour"]
    attempt: int
    outcome: Literal["SUCCESS", "FAILED"]
    summary: str = ""
    error_classification: Optional[str] = None
    root_cause: str = ""
    location: Optional[str] = None
    repair_strategy: str = ""
    accepted: Optional[bool] = None
    previous_code_hash: Optional[str] = None
    corrected_code_hash: Optional[str] = None
    remaining_concerns: list[str] = Field(default_factory=list)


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


class AIDecisionEntry(BaseModel):
    """Structured AI/pipeline decision record for traceability."""

    decision_id: str
    stage: str
    decision_type: str
    evidence_used: list[str] = Field(default_factory=list)
    selected_strategy: str
    rejected_alternatives: list[str] = Field(default_factory=list)
    reasoning_summary: str
    confidence: Literal["high", "medium", "low"] = "medium"
    unresolved_concerns: list[str] = Field(default_factory=list)
    human_intervention_required: bool = False


class HumanInterventionRequest(BaseModel):
    """Structured request when automated migration requires human input or review."""

    problem: str
    source_location: Optional[str] = None
    evidence: list[str] = Field(default_factory=list)
    resolution_options: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    needed_input: str = ""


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
    decision_history: list[AIDecisionEntry] = Field(default_factory=list)
    human_intervention_requests: list[HumanInterventionRequest] = Field(default_factory=list)
    structured_errors: list[AgentErrorDetail] = Field(default_factory=list)
    error_message: Optional[str] = None
    verification_status: Optional[VerificationStatus] = None
