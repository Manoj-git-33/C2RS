"""Structured agent error ID generator with traceback, location, and condition context."""

from __future__ import annotations

import traceback
from pathlib import Path
from typing import Optional

from models.migration_models import AgentErrorDetail

STAGE_PREFIX = {
    "environment_check": "ENV",
    "c_analysis": "ANLY",
    "migration_planning": "PLAN",
    "rust_generation": "GEN",
    "compilation": "COMP",
    "automated_testing": "TEST",
    "verification": "VER",
    "report_generation": "RPT",
}


def build_agent_error(
    stage: str,
    err: Exception | str,
    index: int = 1,
    category: str = "agent_error",
    file: Optional[str] = None,
    function_name: Optional[str] = None,
    line: Optional[int] = None,
    condition: str = "",
    suggested_action: str = "",
) -> AgentErrorDetail:
    """Create a structured AgentErrorDetail with unique ERR-<STAGE>-<NNN> ID."""
    code = STAGE_PREFIX.get(stage, "SYS")
    error_id = f"ERR-{code}-{index:03d}"
    message = str(err)

    if isinstance(err, Exception) and err.__traceback__ is not None:
        frames = traceback.extract_tb(err.__traceback__)
        if frames:
            last = frames[-1]
            file = file or Path(last.filename).name
            function_name = function_name or last.name
            line = line or last.lineno

    msg_lower = message.lower()
    if not suggested_action:
        if "503" in msg_lower or "unavailable" in msg_lower or "rate" in msg_lower:
            suggested_action = "Gemini API experienced high demand; retry or configure a fallback model in .env."
        elif "not found" in msg_lower or "toolchain" in msg_lower:
            suggested_action = "Verify GCC, rustc, cargo, and libclang are installed and on PATH."
        else:
            suggested_action = f"Inspect `{file or stage}`{f' line {line}' if line else ''} under condition: {condition or 'stage execution'}."

    return AgentErrorDetail(
        error_id=error_id,
        stage=stage,
        category=category,
        file=file,
        function_name=function_name,
        line=line,
        condition=condition or f"Stopped during `{stage}`",
        message=message,
        suggested_action=suggested_action,
    )
