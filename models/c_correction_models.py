"""Pydantic models for interactive C source error detection and user-guided correction."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

IssueStatus = Literal[
    "DETECTED",
    "ANALYZED",
    "SOLUTIONS_PROPOSED",
    "WAITING_FOR_USER",
    "USER_SOLUTION_RECEIVED",
    "SOLUTION_VALIDATED",
    "APPROVED",
    "PATCH_APPLIED",
    "COMPILATION_PASSED",
    "TESTING_PASSED",
    "RESOLVED",
    "VALIDATION_FAILED",
    "SKIPPED_WITH_ACKNOWLEDGEMENT",
]

FinalCorrectionStatus = Literal[
    "READY_FOR_MIGRATION",
    "READY_WITH_ACKNOWLEDGED_WARNINGS",
    "WAITING_FOR_USER",
    "NOT_READY_FOR_MIGRATION",
]


class CorrectionSuggestion(BaseModel):
    """Structured repair option for a detected C source issue."""

    option_id: str
    title: str
    description: str
    reason: str
    original_code: str
    proposed_code: str
    advantages: list[str] = Field(default_factory=list)
    disadvantages: list[str] = Field(default_factory=list)
    side_effects: list[str] = Field(default_factory=list)
    preserves_defined_behaviour: bool = True


class CSourceIssue(BaseModel):
    """Single detected C error, UB, or warning with exact location and 6-part explanation."""

    issue_id: str
    file: str
    line: Optional[int] = None
    column: Optional[int] = None
    function_name: Optional[str] = None
    expression: str = ""
    code_snippet: str = ""
    category: str
    severity: Literal["high", "medium", "low"] = "medium"
    confidence: Literal["confirmed", "potential", "warning"] = "potential"
    evidence: str = ""
    explanation_what: str = ""
    explanation_where: str = ""
    explanation_why_dangerous: str = ""
    explanation_conditions: str = ""
    explanation_impact: str = ""
    explanation_why_fix: str = ""
    depends_on: list[str] = Field(default_factory=list)
    status: IssueStatus = "DETECTED"
    suggestions: list[CorrectionSuggestion] = Field(default_factory=list)
    user_solution_text: Optional[str] = None
    chosen_suggestion: Optional[CorrectionSuggestion] = None


class SolutionValidationResult(BaseModel):
    """Result of validating a proposed or user-supplied C correction on a temporary copy."""

    valid: bool
    preserves_defined_behaviour: bool = True
    changes_behaviour: bool = False
    behaviour_change_note: str = ""
    c_compiled: bool = False
    compile_errors: list[str] = Field(default_factory=list)
    compile_warnings: list[str] = Field(default_factory=list)
    original_issue_resolved: bool = False
    newly_introduced_issues: list[str] = Field(default_factory=list)
    summary: str = ""
    proposed_full_code: str = ""
    unified_diff: str = ""


class CorrectionHistoryEntry(BaseModel):
    """Audit trail entry for rollback and correction tracking."""

    step: int
    issue_id: str
    action: str
    backup_path: Optional[str] = None
    status: IssueStatus
    note: str = ""


class CCorrectionReport(BaseModel):
    """Final report summarizing interactive C error detection, user-guided fixes, and verification."""

    original_file: str
    working_copy_path: str
    backup_path: str
    total_issues_detected: int = 0
    issues_corrected: int = 0
    issues_remaining: int = 0
    issues_skipped: int = 0
    user_proposed_solutions: list[str] = Field(default_factory=list)
    approved_corrections: list[str] = Field(default_factory=list)
    compilation_status: Literal["PASS", "FAIL", "NOT_RUN"] = "NOT_RUN"
    static_analysis_status: Literal["PASS", "WARN", "FAIL"] = "PASS"
    testing_status: Literal["PASS", "FAIL", "NOT_RUN"] = "NOT_RUN"
    newly_introduced_issues: list[str] = Field(default_factory=list)
    final_status: FinalCorrectionStatus = "WAITING_FOR_USER"
    final_reason: str = ""
    issues: list[CSourceIssue] = Field(default_factory=list)
    history: list[CorrectionHistoryEntry] = Field(default_factory=list)
