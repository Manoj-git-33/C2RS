"""Detects C syntax, compilation, semantic, and UB issues with exact locations and suggestions."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Optional

from core.clang_parser import ClangParser
from core.execution_manager import ExecutionManager
from models.analysis_models import CAnalysisReport, UBFinding
from models.c_correction_models import CorrectionSuggestion, CSourceIssue


class CErrorDetector:
    """Combines GCC diagnostics, libclang AST, and UBAnalyzer to report exact C issues."""

    def __init__(
        self,
        execution_manager: Optional[ExecutionManager] = None,
        gcc_path: str = "gcc",
    ) -> None:
        self.execution_manager = execution_manager
        self.gcc_path = gcc_path

    def detect_issues(
        self, c_file_path: Path, clang_args: Optional[list[str]] = None
    ) -> tuple[list[CSourceIssue], CAnalysisReport]:
        """Analyze a C source file and return prioritized CSourceIssue items + CAnalysisReport."""
        resolved = c_file_path.resolve()
        source_text = resolved.read_text(encoding="utf-8", errors="replace")
        lines = source_text.splitlines()
        analysis = ClangParser(clang_args=clang_args).parse_file(resolved)

        raw_issues: list[CSourceIssue] = []
        seen_keys: set[tuple[str, Optional[int], str]] = set()

        # 1. Run GCC syntax/warning check when gcc + execution_manager are available
        for sev, line, col, msg in self._run_gcc_diagnostics(resolved):
            cat = "compilation_error" if sev == "high" else "compiler_warning"
            conf = "confirmed" if sev == "high" else "warning"
            key = (cat, line, msg[:60])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            raw_issues.append(
                self._build_issue(
                    file_name=resolved.name,
                    lines=lines,
                    line=line,
                    column=col,
                    category=cat,
                    severity=sev,  # type: ignore[arg-type]
                    confidence=conf,  # type: ignore[arg-type]
                    evidence=f"GCC diagnostic: {msg}",
                    message=msg,
                    implication="Fix C syntax/type error before migration.",
                    analysis=analysis,
                )
            )

        # 2. Include libclang fatal/error diagnostics if not already covered by GCC
        for diag in analysis.parse_diagnostics:
            if diag.severity in ("error", "fatal") and "file not found" not in diag.message.lower():
                key = ("compilation_error", diag.line, diag.message[:60])
                if any(k[0] == "compilation_error" and k[1] == diag.line for k in seen_keys):
                    continue
                seen_keys.add(key)
                raw_issues.append(
                    self._build_issue(
                        file_name=resolved.name,
                        lines=lines,
                        line=diag.line,
                        column=diag.column,
                        category="compilation_error",
                        severity="high",
                        confidence="confirmed",
                        evidence=f"libclang diagnostic: {diag.message}",
                        message=diag.message,
                        implication="Fix C syntax/semantic error before migration.",
                        analysis=analysis,
                    )
                )

        # 3. Map UBAnalyzer findings (distinguishing definite vs potential)
        for ub in analysis.ub_report.findings:
            certainty = getattr(ub, "certainty", None)
            conf = "confirmed" if certainty == "definite" else "potential"
            certainty_label = certainty or "not classified"
            key = (ub.category, ub.line, ub.message[:60])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            raw_issues.append(
                self._build_issue(
                    file_name=resolved.name,
                    lines=lines,
                    line=ub.line,
                    column=None,
                    category=ub.category,
                    severity=ub.severity,
                    confidence=conf,  # type: ignore[arg-type]
                    evidence=f"Static AST/UB analysis ({certainty_label}; severity: {ub.severity}): {ub.message}",
                    message=ub.message,
                    implication=ub.rust_implication,
                    analysis=analysis,
                    ub_finding=ub,
                )
            )

        # Prioritize: high -> medium -> low, confirmed -> potential -> warning, then line number
        sev_rank = {"high": 0, "medium": 1, "low": 2}
        conf_rank = {"confirmed": 0, "potential": 1, "warning": 2}
        raw_issues.sort(key=lambda x: (sev_rank[x.severity], conf_rank[x.confidence], x.line or 999999))

        for idx, iss in enumerate(raw_issues, start=1):
            iss.issue_id = f"ISS-{idx:03d}"
            iss.status = "SOLUTIONS_PROPOSED" if iss.suggestions else "ANALYZED"

        # Link dependencies among issues in the same function
        for iss in raw_issues:
            if iss.function_name:
                iss.depends_on = [
                    other.issue_id
                    for other in raw_issues
                    if other.issue_id != iss.issue_id
                    and other.function_name == iss.function_name
                    and (other.line or 0) < (iss.line or 0)
                ]

        return raw_issues, analysis

    def _run_gcc_diagnostics(self, c_file_path: Path) -> list[tuple[str, Optional[int], Optional[int], str]]:
        if self.execution_manager is None or not shutil.which(self.gcc_path):
            return []
        outcome = self.execution_manager.run_command(
            cmd=[self.gcc_path, "-fsyntax-only", "-Wall", "-Wextra", str(c_file_path)],
            cwd=self.execution_manager.workspace_root,
            timeout_seconds=15,
        )
        if not outcome.executed:
            return []
        results: list[tuple[str, Optional[int], Optional[int], str]] = []
        pattern = re.compile(r"^.*?:(\d+):(\d+):\s*(fatal error|error|warning):\s*(.+)$")
        for ln in outcome.stderr.splitlines():
            m = pattern.match(ln.strip())
            if m:
                line_no = int(m.group(1))
                col_no = int(m.group(2))
                kind = m.group(3)
                msg = m.group(4).strip()
                sev = "high" if "error" in kind else "medium"
                results.append((sev, line_no, col_no, msg))
        return results

    def _build_issue(
        self,
        file_name: str,
        lines: list[str],
        line: Optional[int],
        column: Optional[int],
        category: str,
        severity: str,
        confidence: str,
        evidence: str,
        message: str,
        implication: str,
        analysis: CAnalysisReport,
        ub_finding: Optional[UBFinding] = None,
    ) -> CSourceIssue:
        snippet = self._extract_snippet(lines, line)
        expr = lines[line - 1].strip() if line and 1 <= line <= len(lines) else ""
        fn_name = self._find_enclosing_function(lines, line, analysis)
        cond_ctx = (
            getattr(ub_finding, "condition_context", None)
            if ub_finding else None
        ) or "unconditional execution path"

        suggestions = self._generate_suggestions(category, expr, fn_name)
        return CSourceIssue(
            issue_id="ISS-000",
            file=file_name,
            line=line,
            column=column,
            function_name=fn_name,
            expression=expr,
            code_snippet=snippet,
            category=category,
            severity=severity,  # type: ignore[arg-type]
            confidence=confidence,  # type: ignore[arg-type]
            evidence=evidence,
            explanation_what=message,
            explanation_where=f"{file_name}:{line or '?'}{f':{column}' if column else ''}" + (f" in `{fn_name}()`" if fn_name else ""),
            explanation_why_dangerous=implication or "Violates C standard rules or compiler type/safety guarantees.",
            explanation_conditions=f"Occurs under: {cond_ctx}.",
            explanation_impact="Can cause compilation failure, undefined behaviour, crashes, or silent Rust migration divergence.",
            explanation_why_fix="Resolving this in C before migration ensures deterministic, verifiable Rust equivalence.",
            suggestions=suggestions,
        )

    @staticmethod
    def _extract_snippet(lines: list[str], line: Optional[int], radius: int = 2) -> str:
        if not line or line < 1 or line > len(lines):
            return ""
        start = max(1, line - radius)
        end = min(len(lines), line + radius)
        return "\n".join(
            f"{'>' if i == line else ' '} {i:4d} | {lines[i - 1]}"
            for i in range(start, end + 1)
        )

    @staticmethod
    def _find_enclosing_function(
        lines: list[str], line: Optional[int], analysis: CAnalysisReport
    ) -> Optional[str]:
        if not line or line < 1:
            return None
        fn_names = set(analysis.functions)
        for idx in range(min(line - 1, len(lines) - 1), -1, -1):
            ln = lines[idx].strip()
            for fn in fn_names:
                if re.search(rf"\b{re.escape(fn)}\s*\(", ln) and not ln.endswith(";"):
                    return fn
        return None

    @staticmethod
    def _generate_suggestions(
        category: str, expr: str, fn_name: Optional[str]
    ) -> list[CorrectionSuggestion]:
        suggestions: list[CorrectionSuggestion] = []
        if category == "division":
            m = re.search(r"([A-Za-z_]\w*|\d+)\s*([/%])\s*([A-Za-z_]\w*|\d+)", expr)
            denom = m.group(3) if m else "b"
            suggestions.append(
                CorrectionSuggestion(
                    option_id="OPT-1",
                    title=f"Guard `{denom} == 0` and return safe fallback (0 / -1)",
                    description=f"Check `if ({denom} == 0)` before `{expr}` and return an explicit sentinel value.",
                    reason="Prevents division-by-zero undefined behaviour in C.",
                    original_code=expr,
                    proposed_code=f"if ({denom} == 0) {{ return 0; }}\n{expr}",
                    advantages=["Simple, deterministic, zero-crash guard"],
                    disadvantages=["Callers must check or accept sentinel return value"],
                    side_effects=["Changes behaviour when denominator is 0 (previously UB)"],
                    preserves_defined_behaviour=True,
                )
            )
            suggestions.append(
                CorrectionSuggestion(
                    option_id="OPT-2",
                    title=f"Report error to stderr and exit non-zero when `{denom} == 0`",
                    description=f"Print diagnostic message and exit(1) when `{denom} == 0`.",
                    reason="Fails loudly on invalid divisor instead of returning a silent sentinel.",
                    original_code=expr,
                    proposed_code=f'if ({denom} == 0) {{ fprintf(stderr, "Error: division by zero\\n"); exit(1); }}\n{expr}',
                    advantages=["Makes invalid division explicit"],
                    disadvantages=["Terminates program on zero divisor"],
                    side_effects=["Process exits on invalid input"],
                    preserves_defined_behaviour=True,
                )
            )
        elif category == "array_access":
            m = re.search(r"([A-Za-z_]\w*)\s*\[\s*([^\]]+)\s*\]", expr)
            idx_expr = m.group(2).strip() if m else "i"
            suggestions.append(
                CorrectionSuggestion(
                    option_id="OPT-1",
                    title="Fix loop/index boundary condition",
                    description=f"Ensure index `{idx_expr}` stays strictly within `0 <= {idx_expr} < size` (e.g., use `<` instead of `<=`).",
                    reason="Eliminates out-of-bounds memory access.",
                    original_code=expr,
                    proposed_code=expr.replace("<=", "<") if "<=" in expr else f"// Clamp or guard `{idx_expr}` within array bounds\n{expr}",
                    advantages=["Preserves intended array iteration without extra overhead"],
                    disadvantages=["Verify exact upper bound matches array declaration"],
                    side_effects=["None on valid indices"],
                    preserves_defined_behaviour=True,
                )
            )
        elif category == "integer_overflow":
            suggestions.append(
                CorrectionSuggestion(
                    option_id="OPT-1",
                    title="Widen operand type to `long long` or add overflow guard",
                    description="Promote arithmetic operands to `long long` (64-bit) or guard against `INT_MAX`/`INT_MIN` before operating.",
                    reason="Prevents signed 32-bit integer overflow UB.",
                    original_code=expr,
                    proposed_code=f"// Guard or widen to 64-bit (`long long`) before `{expr}`",
                    advantages=["Eliminates 32-bit signed overflow UB"],
                    disadvantages=["64-bit type changes sizeof/ABI if exposed externally"],
                    side_effects=["May require updating printf format specifier to `%lld`"],
                    preserves_defined_behaviour=True,
                )
            )
        elif category == "null_pointers":
            m = re.search(r"\*\s*([A-Za-z_]\w*)", expr)
            ptr = m.group(1) if m else "ptr"
            suggestions.append(
                CorrectionSuggestion(
                    option_id="OPT-1",
                    title=f"Add `if ({ptr} != NULL)` guard or initialize `{ptr}`",
                    description=f"Ensure `{ptr}` is initialized to valid storage and checked for `NULL` before dereferencing.",
                    reason="Prevents NULL or uninitialized pointer dereference.",
                    original_code=expr,
                    proposed_code=f"if ({ptr} != NULL) {{ {expr} }}",
                    advantages=["Prevents segmentation faults"],
                    disadvantages=["Skips operation when pointer is NULL"],
                    side_effects=["No-op on NULL path"],
                    preserves_defined_behaviour=True,
                )
            )
        elif category == "use_after_free":
            suggestions.append(
                CorrectionSuggestion(
                    option_id="OPT-1",
                    title="Remove dangling access / return value by copy instead of pointer to local",
                    description="Do not dereference freed memory or return `&local_var`; return by value or allocate cleanly.",
                    reason="Eliminates use-after-free and dangling stack pointers.",
                    original_code=expr,
                    proposed_code=f"// Avoid use-after-free / returning address of local in `{fn_name or 'function'}`",
                    advantages=["Eliminates memory corruption"],
                    disadvantages=["May change function return signature if returning value instead of pointer"],
                    side_effects=["Callers must accept value or owned pointer"],
                    preserves_defined_behaviour=True,
                )
            )
        return suggestions
