"""State and migration report manager for C2RS."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    MigrationPlan,
    MigrationRecord,
    MigrationState,
    VerificationResult,
)
from models.test_models import TestSuiteResult


class StateManager:
    """Tracks migration records and persists JSON and Markdown migration reports."""

    def __init__(self, reports_dir: Path) -> None:
        self.reports_dir = reports_dir
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        self.records: dict[str, MigrationRecord] = {}

    def create_record(self, c_file_path: Path) -> MigrationRecord:
        record = MigrationRecord(
            source_file=c_file_path.name,
            source_path=str(c_file_path.resolve()),
            state=MigrationState.PENDING,
        )
        self.records[c_file_path.name] = record
        return record

    def transition(self, record: MigrationRecord, new_state: MigrationState) -> None:
        record.state = new_state
        if new_state in (
            MigrationState.COMPLETED,
            MigrationState.FAILED,
            MigrationState.NEEDS_MANUAL_REVIEW,
        ):
            record.completed_at = datetime.now(timezone.utc)

    def generate_reports(
        self,
        record: MigrationRecord,
        analysis: Optional[CAnalysisReport] = None,
        plan: Optional[MigrationPlan] = None,
        compilation: Optional[CompilationResult] = None,
        test_suite: Optional[TestSuiteResult] = None,
        verification: Optional[VerificationResult] = None,
    ) -> tuple[Path, Path]:
        """Write JSON and Markdown reports reflecting actual execution results."""
        stem = Path(record.source_file).stem
        json_path = self.reports_dir / f"{stem}_report.json"
        md_path = self.reports_dir / f"{stem}_report.md"

        warnings: list[str] = []

        # Read the actual generated Rust source.
        generated_rust_source = None
        if record.rust_path:
            generated_path = Path(record.rust_path)
            if generated_path.is_file():
                generated_rust_source = generated_path.read_text(
                    encoding="utf-8",
                    errors="replace",
                )

        # Build a deterministic migration assessment.
        critical_ub = bool(
            analysis and analysis.ub_report.has_critical_ub
        )

        migration_risk = (
            "high"
            if critical_ub
            else analysis.memory_profile.migration_risk_level
            if analysis
            else "unknown"
        )

        semantic_equivalence = (
            "BLOCKED_UB"
            if critical_ub
            else verification.checklist.differential_testing
            if verification
            else "NOT_RUN"
        )

        manual_review_required = (
            critical_ub
            or bool(verification and verification.manual_review_reasons)
        )
        if compilation:
            warnings.extend(compilation.warnings)
        if plan:
            warnings.extend(plan.warnings)

        payload = {
            "original_c_file": record.source_file,
            "generated_rust_file": record.rust_file,
            "generated_rust_source": generated_rust_source, 
            "migration_assessment": {
                "rust_generation": (
                    "SUCCESS" if record.rust_file else "FAILED"
                ),
                "rust_compilation": (
                    "SUCCESS"
                    if compilation and compilation.compiled
                    else "FAILED"
                    if compilation
                    else "NOT_RUN"
                ),
                "semantic_equivalence": semantic_equivalence,
                "migration_risk": migration_risk.upper(),
                "critical_ub_detected": critical_ub,
                "manual_review_required": manual_review_required,
                "analyzer_reported_risk": (
                    analysis.memory_profile.migration_risk_level.upper()
                    if analysis else "UNKNOWN"
                ),
                "effective_migration_risk": migration_risk.upper(),
            },
            "migration_timestamp": datetime.now(timezone.utc).isoformat(),
            "final_state": record.state.value,
            "analyzer_results": analysis.model_dump() if analysis else None,
            "migration_plan": plan.model_dump() if plan else None,
            "identified_unsupported_constructs": analysis.unsupported_constructs if analysis else [],
            "compilation_status": {
                "compiled": compilation.compiled if compilation else False,
                "attempts": record.compile_attempts,
                "errors": [e.model_dump() for e in compilation.errors] if compilation else [],
                "warnings": compilation.warnings if compilation else [],
            },
            "repair_history": [h.model_dump() for h in record.repair_history],
            "testing_summary": {
                "c_compiled": test_suite.c_compiled if test_suite else False,
                "rust_compiled": test_suite.rust_compiled if test_suite else False,
                "total_tests": test_suite.total_tests if test_suite else 0,
                "passed_tests": test_suite.passed_tests if test_suite else 0,
                "failed_tests": test_suite.failed_tests if test_suite else 0,
                "categories_covered": test_suite.categories_covered if test_suite else [],
                "branch_coverage": (
                    test_suite.branch_coverage.model_dump()
                    if test_suite and test_suite.branch_coverage
                    else None
                ),
                "results": [r.model_dump() for r in test_suite.results] if test_suite else [],
                "limitations": test_suite.testing_limitations if test_suite else [],
            },
            "verification": verification.model_dump() if verification else None,
            "remaining_warnings": warnings,
            "manual_review_requirements": verification.manual_review_reasons if verification else [],
            "error_message": record.error_message,
        }

        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        md_lines = self._build_markdown(record, analysis, plan, compilation, test_suite, verification, warnings)
        md_path.write_text("\n".join(md_lines), encoding="utf-8")
        return json_path, md_path

    @staticmethod
    def _build_markdown(
        record: MigrationRecord,
        analysis: Optional[CAnalysisReport],
        plan: Optional[MigrationPlan],
        compilation: Optional[CompilationResult],
        test_suite: Optional[TestSuiteResult],
        verification: Optional[VerificationResult],
        warnings: list[str],
    ) -> list[str]:
        analysis_status = "SUCCESS" if analysis and analysis.parse_success else "FAILED/PARTIAL"
        migration_status = "SUCCESS" if record.rust_file else "FAILED"
        critical_ub = bool(
            analysis and analysis.ub_report.has_critical_ub
        )

        migration_risk = (
            "high"
            if critical_ub
            else analysis.memory_profile.migration_risk_level
            if analysis
            else "unknown"
        )

        semantic_equivalence = (
            "BLOCKED_UB"
            if critical_ub
            else verification.checklist.differential_testing
            if verification
            else "NOT_RUN"
        )

        manual_review_required = (
            critical_ub
            or bool(verification and verification.manual_review_reasons)
        )
        compile_status = "SUCCESS" if compilation and compilation.compiled else "FAILED"
        if test_suite and test_suite.c_compiled and test_suite.total_tests > 0:
            if verification and verification.checklist.differential_testing == "BLOCKED_UB":
                test_status = "EXECUTED - EQUIVALENCE BLOCKED BY UB"
            else:
                test_status = "SUCCESS" if test_suite.failed_tests == 0 else "FAILED"
        else:
            test_status = "NOT_RUN"
        ver_status = verification.status.value if verification else record.state.value

        lines = [
            "# MIGRATION SUMMARY",
            "",
            f"- **Original:** `{record.source_file}`",
            f"- **Generated:** `{record.rust_file or 'N/A'}`",
            f"- **Timestamp (UTC):** {datetime.now(timezone.utc).isoformat()}",
            "",
            "| Stage | Status |",
            "|---|---|",
            f"| Code Analysis | {analysis_status} |",
            f"| Rust Generation | {migration_status} |",
            f"| Semantic Equivalence | {semantic_equivalence} |",
            f"| Rust Compilation | {compile_status} (attempts: {record.compile_attempts}) |",
            f"| Automated Testing | {test_status} |",
            f"| Verification | {ver_status} |",
            "",
            f"- **Total Tests:** {test_suite.total_tests if test_suite else 0}",
            f"- **Passed:** {test_suite.passed_tests if test_suite else 0}",
            f"- **Failed:** {test_suite.failed_tests if test_suite else 0}",
            f"- **Test Categories:** {', '.join(test_suite.categories_covered) if test_suite and test_suite.categories_covered else 'None'}",
            f"- **Final Status:** `{ver_status}`",
            f"- **Migration Risk:** `{migration_risk.upper()}`",
            f"- **Manual Review Required:** `{manual_review_required}`",
            "",
        ]

        if verification:
            chk = verification.checklist
            lvl = verification.verification_level.value if verification.verification_level else "FAILED"

            lines.extend([
                "## C2RS Verification Scorecard",
                "| Check | Status |",
                "|---|---|",
                f"| Compilation | {chk.compilation} |",
                f"| Differential Testing | {chk.differential_testing} |",
                f"| Memory Safety Analysis | {chk.memory_safety_analysis} |",
                f"| Unsafe Code Review | {chk.unsafe_code_review} |",
                f"| Edge Case Testing | {chk.edge_case_testing} |",
                "",
                f"- **Overall Verification Level:** `{lvl}`",
                "",
            ])

            if chk.differential_testing == "BLOCKED_UB":
                lines.extend([
                    "### Differential Testing Status",
                    "- **Status:** BLOCKED_UB",
                    f"- **Tests Executed:** {test_suite.total_tests if test_suite else 0}",
                    "- **Equivalence Result:** Not claimable",
                    "- **Reason:** Critical undefined behaviour was detected in the original C source.",
                    "- **Interpretation:** The original C program contains undefined behaviour. Its observed output cannot serve as a reliable reference for semantic equivalence.",
                    "- **Diagnostic Note:** Raw C and Rust output differences are retained for debugging, but do not establish semantic equivalence.",
                    "",
                ])
        if analysis:
            mp = analysis.memory_profile
            lines.extend([
                "## Analysis Summary",
                f"- **Functions:** {', '.join(analysis.functions) or 'None'}",
                f"- **Data Types:** {', '.join(analysis.data_types) or 'None'}",
                f"- **Complexity:** {analysis.complexity}",
                f"- **Unsupported Constructs:** {', '.join(analysis.unsupported_constructs) or 'None'}",
                "",
                "## Memory & Pointer Safety Profile",
                "| Property | Analysis |",
                "|---|---|",
                f"| Pointer usage | {'Yes' if mp.pointer_usage else 'No'} ({len(mp.pointer_declarations)} decls, {mp.pointer_dereference_count} derefs) |",
                f"| Dynamic allocation | {'Yes' if mp.dynamic_allocation else 'No'} ({mp.allocation_count} allocs: {', '.join(mp.allocation_functions) or 'none'}) |",
                f"| Memory deallocation | {'Yes' if mp.memory_deallocation else 'No'} ({mp.deallocation_count} free calls) |",
                f"| Ownership complexity | {mp.ownership_complexity.capitalize()} |",
                f"| Unsafe Rust potentially required | {'Yes' if mp.unsafe_rust_potentially_required else 'No'} |",
                f"| Migration risk | {migration_risk.capitalize()} |",
                "",
            ])
            if mp.memory_safety_risks:
                lines.append("### Memory-Safety Risks")
                for mrisk in mp.memory_safety_risks:
                    lines.append(f"- {mrisk}")
                lines.append("")

            ub = analysis.ub_report
            if ub.findings:
                lines.extend([
                    "## Undefined Behaviour & Integer Overflow Analysis",
                    f"- **Categories Flagged:** {', '.join(ub.categories_flagged)}",
                    f"- **Critical UB Detected:** {ub.has_critical_ub}",
                    "",
                    "| Category | Severity | Line | Finding | Rust Implication |",
                    "|---|---|---|---|---|",
                ])
                for f in ub.findings:
                    lines.append(
                        f"| {f.category} | {f.severity} | {f.line or '-'} | {f.message} | {f.rust_implication} |"
                    )
                lines.append("")

        if plan:
            lines.extend([
                "## Migration Plan",
                f"- **Strategy:** {plan.migration_strategy}",
                f"- **Memory Strategy:** {plan.memory_strategy}",
                f"- **Unsafe Required:** {plan.unsafe_required}",
                "",
            ])
            if plan.decision_table:
                lines.extend([
                    "### Migration Decision Table",
                    "| C Construct | Planned Rust Representation | Ownership | Nullable | Mutable | Reason |",
                    "|---|---|---|---|---|---|",
                ])
                for dec in plan.decision_table:
                    lines.append(
                        f"| `{dec.c_construct}` | `{dec.planned_rust_representation}` | "
                        f"{dec.ownership_mode} | {dec.nullable} | {dec.mutable} | {dec.reason} |"
                    )
                lines.append("")

        if record.repair_history:
            lines.append("## Repair History")
            for idx, entry in enumerate(record.repair_history, start=1):
                lines.append(
                    f"{idx}. **{entry.stage.capitalize()} (Attempt {entry.attempt})** -> "
                    f"`{entry.outcome}`: {entry.summary}"
                )
            lines.append("")

        if test_suite and test_suite.branch_coverage and test_suite.branch_coverage.total_branches > 0:
            bc = test_suite.branch_coverage
            lines.extend([
                "## C2RS Branch Coverage Report",
                f"- **Total Branches Identified:** {bc.total_branches}",
                f"- **Branches Executed:** {bc.executed_branches}",
                f"- **Uncovered Branches:** {bc.uncovered_branches}",
                f"- **Branch Coverage:** {bc.coverage_percent}%",
                "",
            ])
            if bc.uncovered_details:
                lines.append("### Uncovered Branches")
                for item in bc.uncovered_details:
                    lines.append(f"- {item}")
                lines.append("")

        if test_suite and test_suite.results:
            lines.append("## Differential Test Results")
            lines.append("| Test Case | Category | Output Match | Exit Code Match | Equivalent |")
            lines.append("|---|---|---|---|---|")
            for res in test_suite.results:
                lines.append(
                    f"| {res.test_case.name} | {res.test_case.category} | "
                    f"{res.output_equivalent} | {res.exit_code_equivalent} | "
                    f"{res.behaviourally_equivalent} |"
                )
            lines.append("")

        if verification and (verification.resolved_ub_findings or verification.unresolved_ub_findings):
            lines.append("## UB Resolution Summary")
            for item in verification.resolved_ub_findings:
                lines.append(f"- **Resolved:** {item}")
            for item in verification.unresolved_ub_findings:
                lines.append(f"- **Unresolved:** {item}")
            lines.append("")

        if warnings:
            lines.append("## Remaining Warnings")
            for w in warnings:
                lines.append(f"- {w}")
            lines.append("")

        if verification and verification.manual_review_reasons:
            lines.append("## Manual Review Requirements")
            for reason in verification.manual_review_reasons:
                lines.append(f"- {reason}")
            lines.append("")

        if record.error_message:
            lines.extend(["## Error Details", f"```\n{record.error_message}\n```", ""])

        if record.rust_path:
            generated_path = Path(record.rust_path)

            if generated_path.is_file():
                generated_source = generated_path.read_text(
                    encoding="utf-8",
                    errors="replace",
                )

                lines.extend([
                    "## Actual Generated Rust Source",
                    "",
                    "This is the source generated by C2RS, not the planned representation.",
                    "",
                    "```rust",
                    generated_source.rstrip(),
                    "```",
                    "",
                ])  
        return lines
