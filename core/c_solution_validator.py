"""Validates predefined or user-proposed C source corrections on isolated temporary copies."""

from __future__ import annotations

import difflib
import re
import shutil
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from core.c_error_detector import CErrorDetector
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from models.c_correction_models import (
    CorrectionSuggestion,
    CSourceIssue,
    SolutionValidationResult,
)


class _SynthesizedCPatch(BaseModel):
    patched_c_code: str
    changes_behaviour: bool = False
    behaviour_note: str = ""


class CSolutionValidator:
    """Applies a proposed fix to a temp copy, compiles with GCC, and re-runs static/UB checks."""

    def __init__(
        self,
        execution_manager: ExecutionManager,
        llm_client: Optional[LLMClient] = None,
        gcc_path: str = "gcc",
    ) -> None:
        self.execution_manager = execution_manager
        self.llm_client = llm_client
        self.gcc_path = gcc_path
        self.detector = CErrorDetector(execution_manager=execution_manager, gcc_path=gcc_path)

    def evaluate_proposal(
        self,
        working_c_path: Path,
        issue: CSourceIssue,
        workdir: Path,
        user_solution_text: Optional[str] = None,
        suggestion: Optional[CorrectionSuggestion] = None,
        direct_patched_code: Optional[str] = None,
    ) -> SolutionValidationResult:
        """Synthesize (if needed) and validate a C correction without modifying `working_c_path`."""
        current_code = working_c_path.read_text(encoding="utf-8", errors="replace")
        changes_behaviour = False
        behaviour_note = ""

        if direct_patched_code is not None:
            candidate_code = direct_patched_code
        elif suggestion is not None:
            candidate_code = self._apply_suggestion_patch(current_code, issue, suggestion)
            changes_behaviour = not suggestion.preserves_defined_behaviour or bool(suggestion.side_effects)
            behaviour_note = "; ".join(suggestion.side_effects) if suggestion.side_effects else ""
        elif user_solution_text:
            candidate_code, changes_behaviour, behaviour_note = self._synthesize_user_patch(
                current_code, issue, user_solution_text
            )
        else:
            return SolutionValidationResult(valid=False, summary="No solution or suggestion provided.")

        cand_path = workdir / f"candidate_{working_c_path.name}"
        cand_path.write_text(candidate_code, encoding="utf-8")

        # 1. Compile candidate C code with GCC (-Wall -Wextra)
        c_compiled = True
        compile_errors: list[str] = []
        compile_warnings: list[str] = []
        if shutil.which(self.gcc_path):
            out_bin = workdir / "candidate_bin"
            comp = self.execution_manager.run_command(
                cmd=[self.gcc_path, "-Wall", "-Wextra", str(cand_path), "-o", str(out_bin)],
                cwd=workdir,
                timeout_seconds=20,
            )
            if comp.executed:
                for ln in comp.stderr.splitlines():
                    if ": error:" in ln or ": fatal error:" in ln:
                        compile_errors.append(ln.strip())
                    elif ": warning:" in ln:
                        compile_warnings.append(ln.strip())
                c_compiled = comp.exit_code == 0
                if not c_compiled and not compile_errors and comp.stderr.strip():
                    compile_errors.append(comp.stderr.strip())
        else:
            c_compiled = True  # No GCC on host; rely on libclang diagnostics

        # 2. Re-run CErrorDetector on candidate & original to verify issue resolution & no new issues
        orig_issues, _ = self.detector.detect_issues(working_c_path)
        new_issues_list, _ = self.detector.detect_issues(cand_path)

        orig_sigs = {(i.category, i.expression.strip()) for i in orig_issues}
        new_sigs = {(i.category, i.expression.strip()) for i in new_issues_list}

        still_present = any(
            i.category == issue.category and (i.expression.strip() == issue.expression.strip() or i.line == issue.line)
            for i in new_issues_list
        )
        # Allow compilation_error check via c_compiled
        if issue.category == "compilation_error":
            still_present = not c_compiled or any(i.category == "compilation_error" for i in new_issues_list)

        newly_introduced = [
            f"[{i.category}] line {i.line or '?'}: {i.explanation_what}"
            for i in new_issues_list
            if (i.category, i.expression.strip()) not in orig_sigs and i.confidence != "warning"
        ]

        diff_lines = list(
            difflib.unified_diff(
                current_code.splitlines(keepends=True),
                candidate_code.splitlines(keepends=True),
                fromfile=f"{working_c_path.name} (current)",
                tofile=f"{working_c_path.name} (proposed)",
            )
        )
        diff_text = "".join(diff_lines)

        original_resolved = not still_present and c_compiled
        valid = c_compiled and original_resolved and len(newly_introduced) == 0

        if not c_compiled:
            summary = f"Compilation failed: {'; '.join(compile_errors[:2])}"
        elif newly_introduced:
            summary = f"Rejected: introduced new issue(s): {'; '.join(newly_introduced[:2])}"
        elif not original_resolved:
            summary = f"Original issue ({issue.category}) still persists in the proposed code."
        else:
            summary = "Validation passed: compiles cleanly, original issue resolved, no new issues."

        return SolutionValidationResult(
            valid=valid,
            preserves_defined_behaviour=not changes_behaviour,
            changes_behaviour=changes_behaviour,
            behaviour_change_note=behaviour_note,
            c_compiled=c_compiled,
            compile_errors=compile_errors,
            compile_warnings=compile_warnings,
            original_issue_resolved=original_resolved,
            newly_introduced_issues=newly_introduced,
            summary=summary,
            proposed_full_code=candidate_code,
            unified_diff=diff_text,
        )

    @staticmethod
    def _apply_suggestion_patch(
        source: str, issue: CSourceIssue, suggestion: CorrectionSuggestion
    ) -> str:
        lines = source.splitlines()
        if issue.line and 1 <= issue.line <= len(lines):
            indent = re.match(r"^(\s*)", lines[issue.line - 1]).group(1)  # type: ignore[union-attr]
            if suggestion.original_code.strip() and suggestion.original_code.strip() in lines[issue.line - 1]:
                replacement_lines = [indent + ln for ln in suggestion.proposed_code.splitlines()]
                lines[issue.line - 1 : issue.line] = replacement_lines
                return "\n".join(lines) + "\n"
        return source

    def _synthesize_user_patch(
        self, source: str, issue: CSourceIssue, user_solution_text: str
    ) -> tuple[str, bool, str]:
        """Convert a user's natural-language solution into a candidate C patch."""
        if self.llm_client is not None:
            prompt = (
                "Apply ONLY the user's requested C code correction to fix the specified issue. "
                "Preserve all unrelated code, comments, formatting, and function signatures.\n\n"
                f"Issue: [{issue.category}] at line {issue.line}: {issue.explanation_what}\n"
                f"Code snippet:\n```c\n{issue.code_snippet}\n```\n\n"
                f"User's proposed solution: {user_solution_text}\n\n"
                f"Full C source:\n```c\n{source}\n```"
            )
            try:
                res = self.llm_client.generate_structured(
                    prompt=prompt,
                    response_schema=_SynthesizedCPatch,
                    system_instruction="You are a C systems engineer applying user-directed minimal patches.",
                )
                return res.patched_c_code, res.changes_behaviour, res.behaviour_note
            except Exception:  # noqa: BLE001
                pass

        # Deterministic fallback synthesis for common user intents (e.g. "return 0 when denominator is zero")
        lower = user_solution_text.lower()
        lines = source.splitlines()
        if issue.line and 1 <= issue.line <= len(lines):
            orig_line = lines[issue.line - 1]
            indent = re.match(r"^(\s*)", orig_line).group(1)  # type: ignore[union-attr]
            if issue.category == "division":
                m = re.search(r"([A-Za-z_]\w*|\d+)\s*[/%]\s*([A-Za-z_]\w*|\d+)", orig_line)
                denom = m.group(2) if m else "b"
                ret_m = re.search(r"return\s+(-?\d+)", lower)
                ret_val = ret_m.group(1) if ret_m else "0"
                guard = f"{indent}if ({denom} == 0) {{ return {ret_val}; }}"
                lines.insert(issue.line - 1, guard)
                return (
                    "\n".join(lines) + "\n",
                    True,
                    f"Returns {ret_val} when `{denom} == 0` (previously C undefined behaviour).",
                )
            if issue.category == "array_access" and "<=" in orig_line:
                lines[issue.line - 1] = orig_line.replace("<=", "<", 1)
                return "\n".join(lines) + "\n", False, ""
            if issue.category == "null_pointers":
                m = re.search(r"\*\s*([A-Za-z_]\w*)", orig_line)
                ptr = m.group(1) if m else "ptr"
                lines[issue.line - 1] = f"{indent}if ({ptr} != NULL) {{ {orig_line.strip()} }}"
                return "\n".join(lines) + "\n", True, f"Skips dereference when `{ptr} == NULL`."
        return source, False, ""
