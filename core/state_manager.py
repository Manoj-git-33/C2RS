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
            f"- **Test Categories:** {', '.join(test_suite.categories_covered) if test_suite and test_suite.categories_covered else 'None'}",
            f"- **Final Status:** `{ver_status}`",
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
                f"| Migration risk | {mp.migration_risk_level.capitalize()} |",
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

            sp = analysis.semantic_profile
            if sp.control_flow or sp.side_effects:
                lines.extend([
                    "## Semantic, Control-Flow & Side-Effect Profile",
                    "| Function | Cyclomatic Complexity | Max Nesting | Loops | Pure | Mutated Ptr Params | Mutated Globals | I/O |",
                    "|---|---|---|---|---|---|---|---|",
                ])
                se_map = {se.function_name: se for se in sp.side_effects}
                for cfg in sp.control_flow:
                    se = se_map.get(cfg.function_name)
                    pure_str = str(se.is_pure) if se else "True"
                    ptr_muts = ", ".join(se.mutates_pointer_params) if se and se.mutates_pointer_params else "None"
                    glob_muts = ", ".join(se.mutates_globals) if se and se.mutates_globals else "None"
                    io_str = str(se.performs_io) if se else "False"
                    lines.append(
                        f"| `{cfg.function_name}` | {cfg.cyclomatic_complexity} | {cfg.max_nesting_depth} | "
                        f"{cfg.loop_count} | {pure_str} | {ptr_muts} | {glob_muts} | {io_str} |"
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
            lines.append("| Test Case | Category | Classification | UB Reason | Output Match | Exit Match | Reason / Differences |")
            lines.append("|---|---|---|---|---|---|---|")
            for res in test_suite.results:
                reason_txt = "; ".join(res.differences) if res.differences else (
                    f"C UB ({res.ub_reason})" if res.ub_reason else "Exact match"
                )
                lines.append(
                    f"| {res.test_case.name} | {res.test_case.category} | "
                    f"{res.equivalence_classification} | {res.ub_reason or '-'} | "
                    f"{res.output_equivalent} | {res.exit_code_equivalent} | "
                    f"{reason_txt} |"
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

        return lines
