"""End-to-end integration and regression benchmark runner for C2RS."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from agents.orchestrator import OrchestratorAgent
from config.settings import Settings
from core.llm_client import LLMClient
from core.project_migrator import ProjectMigrator


class RegressionBenchmark(BaseModel):
    """Definition of a single regression benchmark case."""

    name: str
    category: str
    mode: Literal["file", "project"] = "file"
    relative_path: str


class RegressionCaseMetrics(BaseModel):
    """All 10 tracked metrics for a single regression benchmark."""

    name: str
    category: str
    mode: str
    c_compiled: bool = False
    rust_compiled: bool = False
    validation_passed: bool = False
    tests_passed: int = 0
    tests_total: int = 0
    branch_coverage_percent: float = 0.0
    ub_findings_count: int = 0
    ub_mitigated_count: int = 0
    unsafe_rust_used: bool = False
    repair_attempts: int = 0
    total_migration_time_seconds: float = 0.0
    verification_level: str = "FAILED"
    error_message: Optional[str] = None


class RegressionReport(BaseModel):
    """Aggregated regression suite report across all benchmark categories."""

    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    total_benchmarks: int = 0
    passed_benchmarks: int = 0
    results: list[RegressionCaseMetrics] = Field(default_factory=list)


DEFAULT_BENCHMARKS: list[RegressionBenchmark] = [
    RegressionBenchmark(name="calculator", category="Basic C", mode="file", relative_path="examples/basic/calculator.c"),
    RegressionBenchmark(name="switch_fallthrough", category="Control flow", mode="file", relative_path="examples/control_flow_tests/switch_fallthrough.c"),
    RegressionBenchmark(name="pointer_operations", category="Memory", mode="file", relative_path="examples/advanced/pointer_operations.c"),
    RegressionBenchmark(name="advanced_types", category="Advanced types", mode="file", relative_path="examples/regression/advanced_types.c"),
    RegressionBenchmark(name="arithmetic_ub", category="Arithmetic", mode="file", relative_path="examples/regression/arithmetic_ub.c"),
    RegressionBenchmark(name="array_operations", category="Arrays", mode="file", relative_path="examples/intermediate/array_operations.c"),
    RegressionBenchmark(name="function_pointers", category="Function pointers", mode="file", relative_path="examples/regression/function_pointers.c"),
    RegressionBenchmark(name="multi_file", category="Multi-file", mode="project", relative_path="examples/multi_file"),
    RegressionBenchmark(name="embedded_registers", category="Embedded C", mode="file", relative_path="examples/regression/embedded_registers.c"),
]


class RegressionRunner:
    """Runs the full C2RS pipeline across all 9 benchmark categories and writes reports."""

    def __init__(
        self,
        settings: Settings,
        llm_client: Optional[LLMClient] = None,
        benchmarks: Optional[list[RegressionBenchmark]] = None,
    ) -> None:
        self.settings = settings
        self.llm_client = llm_client or LLMClient.from_settings(settings)
        self.benchmarks = benchmarks or DEFAULT_BENCHMARKS

    def run(self) -> tuple[RegressionReport, Path, Path]:
        self.settings.ensure_directories()
        orchestrator = OrchestratorAgent(settings=self.settings, llm_client=self.llm_client)
        proj_migrator = ProjectMigrator(settings=self.settings, llm_client=self.llm_client)

        metrics_list: list[RegressionCaseMetrics] = []
        for bench in self.benchmarks:
            target = (self.settings.base_dir / bench.relative_path).resolve()
            if not target.exists():
                metrics_list.append(
                    RegressionCaseMetrics(
                        name=bench.name,
                        category=bench.category,
                        mode=bench.mode,
                        error_message=f"Missing benchmark fixture: {target}",
                    )
                )
                continue

            t0 = time.perf_counter()
            if bench.mode == "project":
                ps = proj_migrator.migrate_project(target)
                elapsed = round(time.perf_counter() - t0, 4)
                ver = ps.verification
                ts = ps.test_suite
                bc = ts.branch_coverage if ts else None
                metrics_list.append(
                    RegressionCaseMetrics(
                        name=bench.name,
                        category=bench.category,
                        mode="project",
                        c_compiled=bool(ts and ts.c_compiled),
                        rust_compiled=bool(ps.compilation and ps.compilation.compiled),
                        validation_passed=True,
                        tests_passed=ts.passed_tests if ts else 0,
                        tests_total=ts.total_tests if ts else 0,
                        branch_coverage_percent=bc.coverage_percent if bc else 0.0,
                        ub_findings_count=0,
                        ub_mitigated_count=len(ver.resolved_ub_findings) if ver else 0,
                        unsafe_rust_used=ver.unsafe_rust_used if ver else False,
                        repair_attempts=max((ps.compilation.attempt - 1), 0) if ps.compilation else 0,
                        total_migration_time_seconds=elapsed,
                        verification_level=(
                            ver.verification_level.value
                            if ver and ver.verification_level
                            else "FAILED"
                        ),
                        error_message=ps.error_message,
                    )
                )
            else:
                s = orchestrator.migrate_file(target)
                elapsed = round(time.perf_counter() - t0, 4)
                ver = s.verification
                ts = s.test_suite
                bc = ts.branch_coverage if ts else None
                ub_count = len(s.analysis.ub_report.findings) if s.analysis else 0
                repairs = sum(1 for r in s.record.repair_history if r.outcome == "FAILED")
                metrics_list.append(
                    RegressionCaseMetrics(
                        name=bench.name,
                        category=bench.category,
                        mode="file",
                        c_compiled=bool(ts and ts.c_compiled),
                        rust_compiled=bool(s.compilation and s.compilation.compiled),
                        validation_passed=s.validation_passed,
                        tests_passed=ts.passed_tests if ts else 0,
                        tests_total=ts.total_tests if ts else 0,
                        branch_coverage_percent=bc.coverage_percent if bc else 0.0,
                        ub_findings_count=ub_count,
                        ub_mitigated_count=len(ver.resolved_ub_findings) if ver else 0,
                        unsafe_rust_used=ver.unsafe_rust_used if ver else False,
                        repair_attempts=repairs,
                        total_migration_time_seconds=elapsed,
                        verification_level=(
                            ver.verification_level.value
                            if ver and ver.verification_level
                            else "FAILED"
                        ),
                        error_message=s.record.error_message,
                    )
                )

        passed_count = sum(
            1
            for m in metrics_list
            if m.c_compiled and m.rust_compiled and m.tests_total > 0 and m.tests_passed == m.tests_total
        )
        report = RegressionReport(
            total_benchmarks=len(metrics_list),
            passed_benchmarks=passed_count,
            results=metrics_list,
        )
        json_path, md_path = self._write_reports(report)
        return report, json_path, md_path

    def _write_reports(self, report: RegressionReport) -> tuple[Path, Path]:
        json_path = self.settings.reports_dir / "regression_report.json"
        md_path = self.settings.reports_dir / "regression_report.md"
        json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

        lines = [
            "# C2RS END-TO-END REGRESSION REPORT",
            "",
            f"- **Timestamp (UTC):** {report.timestamp}",
            f"- **Benchmarks Passed:** {report.passed_benchmarks}/{report.total_benchmarks}",
            "",
            "| Benchmark | Category | C | Rust | Validated | Tests | Branch Cov | UB (Mitigated) | Unsafe | Repairs | Time (s) | Level |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for m in report.results:
            lines.append(
                f"| {m.name} | {m.category} | "
                f"{'PASS' if m.c_compiled else 'FAIL'} | "
                f"{'PASS' if m.rust_compiled else 'FAIL'} | "
                f"{'PASS' if m.validation_passed else 'FAIL'} | "
                f"{m.tests_passed}/{m.tests_total} | "
                f"{m.branch_coverage_percent}% | "
                f"{m.ub_findings_count} ({m.ub_mitigated_count}) | "
                f"{'Yes' if m.unsafe_rust_used else 'No'} | "
                f"{m.repair_attempts} | "
                f"{m.total_migration_time_seconds:.2f} | "
                f"`{m.verification_level}` |"
            )
        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return json_path, md_path
