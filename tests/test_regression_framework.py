"""Unit & integration tests for the C2RS End-to-End Regression Framework."""

from pathlib import Path
from typing import Optional, Type, TypeVar

from pydantic import BaseModel

from config.settings import Settings
from core.llm_client import LLMClient
from core.providers.base_provider import LLMProvider, LLMResponse
from core.regression_runner import DEFAULT_BENCHMARKS, RegressionBenchmark, RegressionRunner
from models.migration_models import GeneratedRustCode, MigrationPlan

T = TypeVar("T", bound=BaseModel)
BASE_DIR = Path(__file__).resolve().parent.parent


class MockRegressionProvider(LLMProvider):
    """Deterministic mock LLM for offline regression framework verification."""

    def generate(
        self,
        prompt: str,
        response_schema: Optional[Type[T]] = None,
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> LLMResponse:
        if response_schema is MigrationPlan:
            plan = MigrationPlan(
                migration_strategy="Idiomatic Rust",
                type_mappings={"int": "i32"},
                memory_strategy="Stack allocation",
                unsafe_required=False,
            )
            return LLMResponse(text=plan.model_dump_json(), parsed=plan, model="mock")
        if response_schema is GeneratedRustCode:
            code = GeneratedRustCode(rust_code="fn main() { println!(\"CTRL=9 STATUS=9\"); }\n")
            return LLMResponse(text=code.model_dump_json(), parsed=code, model="mock")
        return LLMResponse(text="{}", model="mock")


def test_all_9_benchmark_fixtures_exist() -> None:
    assert len(DEFAULT_BENCHMARKS) == 9
    categories = {b.category for b in DEFAULT_BENCHMARKS}
    assert categories == {
        "Basic C",
        "Control flow",
        "Memory",
        "Advanced types",
        "Arithmetic",
        "Arrays",
        "Function pointers",
        "Multi-file",
        "Embedded C",
    }
    for bench in DEFAULT_BENCHMARKS:
        assert (BASE_DIR / bench.relative_path).exists(), f"Missing {bench.relative_path}"


def test_regression_runner_generates_10_metric_reports(tmp_path: Path) -> None:
    settings = Settings(
        base_dir=BASE_DIR,
        output_dir=tmp_path / "output",
        workspace_dir=tmp_path / "workspace",
        reports_dir=tmp_path / "reports",
        gcc_path="nonexistent_gcc",
        rustc_path="nonexistent_rustc",
    )
    runner = RegressionRunner(
        settings=settings,
        llm_client=LLMClient(provider=MockRegressionProvider()),
        benchmarks=[
            RegressionBenchmark(
                name="embedded_registers",
                category="Embedded C",
                mode="file",
                relative_path="examples/regression/embedded_registers.c",
            )
        ],
    )
    report, json_path, md_path = runner.run()
    assert report.total_benchmarks == 1
    assert len(report.results) == 1
    m = report.results[0]
    assert m.validation_passed is True
    assert m.total_migration_time_seconds >= 0.0
    assert json_path.exists()
    assert md_path.exists()
    md_text = md_path.read_text(encoding="utf-8")
    assert "# C2RS END-TO-END REGRESSION REPORT" in md_text
    assert "embedded_registers" in md_text
