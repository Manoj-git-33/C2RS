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
        if compilation:
            warnings.extend(compilation.warnings)
        if plan:
            warnings.extend(plan.warnings)

        payload = {
            "original_c_file": record.source_file,
            "generated_rust_file": record.rust_file,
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
            "testing_summary": {
                "c_compiled": test_suite.c_compiled if test_suite else False,
                "rust_compiled": test_suite.rust_compiled if test_suite else False,
                "total_tests": test_suite.total_tests if test_suite else 0,
                "passed_tests": test_suite.passed_tests if test_suite else 0,
                "failed_tests": test_suite.failed_tests if test_suite else 0,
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
        compile_status = "SUCCESS" if compilation and compilation.compiled else "FAILED"
        if test_suite and test_suite.c_compiled and test_suite.total_tests > 0:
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
            f"| Migration | {migration_status} |",
            f"| Rust Compilation | {compile_status} (attempts: {record.compile_attempts}) |",
            f"| Automated Testing | {test_status} |",
            f"| Verification | {ver_status} |",
            "",
            f"- **Total Tests:** {test_suite.total_tests if test_suite else 0}",
            f"- **Passed:** {test_suite.passed_tests if test_suite else 0}",
            f"- **Failed:** {test_suite.failed_tests if test_suite else 0}",
            f"- **Final Status:** `{ver_status}`",
            "",
        ]

        if analysis:
            lines.extend([
                "## Analysis Summary",
                f"- **Functions:** {', '.join(analysis.functions) or 'None'}",
                f"- **Data Types:** {', '.join(analysis.data_types) or 'None'}",
                f"- **Complexity:** {analysis.complexity}",
                f"- **Unsupported Constructs:** {', '.join(analysis.unsupported_constructs) or 'None'}",
                "",
            ])

        if plan:
            lines.extend([
                "## Migration Plan",
                f"- **Strategy:** {plan.migration_strategy}",
                f"- **Memory Strategy:** {plan.memory_strategy}",
                f"- **Unsafe Required:** {plan.unsafe_required}",
                "",
            ])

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

        return lines
