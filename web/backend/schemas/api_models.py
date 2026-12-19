"""Pydantic request and response schemas for the C2RS FastAPI backend."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class CorrectionRequest(BaseModel):
    issue_id: str
    option_id: Optional[str] = None
    user_solution_text: Optional[str] = None
    direct_patched_code: Optional[str] = None


class ApproveCorrectionRequest(BaseModel):
    issue_id: str
    proposed_full_code: str
    user_solution_text: Optional[str] = None
    option_id: Optional[str] = None


class SkipIssueRequest(BaseModel):
    issue_id: str


class CustomTestRequest(BaseModel):
    name: str = "custom_user_input"
    stdin_data: str = ""
    args: list[str] = Field(default_factory=list)
    float_tolerance: Optional[float] = 1e-5


class MigrationStatusResponse(BaseModel):
    id: str
    project_name: str
    input_type: str
    status: str
    classification: Optional[str] = None
    verification_status: Optional[str] = None
    verification_level: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    error_message: Optional[str] = None
    stages: list[dict[str, Any]] = Field(default_factory=list)
