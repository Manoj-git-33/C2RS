"""Unit tests for LLM abstraction, PlannerAgent, and MigrationAgent."""

from pathlib import Path
from typing import Optional, Type, TypeVar

from pydantic import BaseModel

from agents.migration import MigrationAgent
from agents.planner import PlannerAgent
from core.clang_parser import ClangParser
from core.llm_client import LLMClient
from core.providers.base_provider import LLMProvider, LLMResponse, TokenUsage
from core.state_manager import StateManager
from models.migration_models import GeneratedRustCode, MigrationDecision, MigrationPlan

T = TypeVar("T", bound=BaseModel)
BASE_DIR = Path(__file__).resolve().parent.parent


class MockProvider(LLMProvider):
    """Deterministic mock LLM provider for offline unit tests."""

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
                function_mappings={"main": "main"},
                decision_table=[
                    MigrationDecision(
                        c_construct="int a, b",
                        planned_rust_representation="i32",
                        ownership_mode="copy",
                        nullable=False,
                        mutable=False,
                        reason="32-bit signed integer mapping",
                    ),
                ],
                memory_strategy="Stack allocation",
                unsafe_required=False,
            )
            return LLMResponse(
                text=plan.model_dump_json(),
                parsed=plan,
                model="mock",
                usage=TokenUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30),
            )
        if response_schema is GeneratedRustCode:
            code = GeneratedRustCode(
                rust_code='```rust\nfn main() {\n    println!("ok");\n}\n```',
                explanation="Basic main",
                unsafe_used=False,
            )
            return LLMResponse(
                text=code.model_dump_json(),
                parsed=code,
                model="mock",
                usage=TokenUsage(prompt_tokens=15, completion_tokens=25, total_tokens=40),
            )
        return LLMResponse(text="ok", model="mock")


def test_planner_and_migrator_with_mock_llm(tmp_path: Path) -> None:
    llm = LLMClient(provider=MockProvider())
    c_file = BASE_DIR / "examples" / "basic" / "calculator.c"
    analysis = ClangParser().parse_file(c_file)

    planner = PlannerAgent(llm_client=llm)
    plan = planner.plan(c_file, analysis)
    assert plan.type_mappings["int"] == "i32"
    assert plan.unsafe_required is False

    migrator = MigrationAgent(llm_client=llm)
    generated, rust_path = migrator.migrate(c_file, analysis, plan, output_dir=tmp_path)

    assert rust_path.name == "calculator.rs"
    assert rust_path.exists()
    content = rust_path.read_text(encoding="utf-8")
    assert "```" not in content
    assert "fn main()" in content
    assert llm.total_usage.total_tokens == 70
    assert len(plan.decision_table) == 1
    assert plan.decision_table[0].planned_rust_representation == "i32"
    assert plan.confidence_level == "high"
    assert plan.dependency_migration_order == ["main"]

    state_mgr = StateManager(reports_dir=tmp_path / "reports")
    rec = state_mgr.create_record(c_file)
    _, md_path = state_mgr.generate_reports(rec, analysis=analysis, plan=plan)
    md_text = md_path.read_text(encoding="utf-8")
    assert "### Migration Decision Table" in md_text
    assert "| `int a, b` | `i32` | copy |" in md_text


def test_dependency_order_and_confidence_assessment(tmp_path: Path) -> None:
    c_file = tmp_path / "dep.c"
    c_file.write_text(
        "int multiply(int a, int b) { return a * b; }\n"
        "int calculate(int x) { return multiply(x, 10); }\n"
        "int main() { return calculate(2); }\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)
    order = PlannerAgent.compute_dependency_order(analysis)
    assert order.index("multiply") < order.index("calculate") < order.index("main")
    level, reasons = PlannerAgent.assess_confidence(analysis)
    assert level == "high" and len(reasons) >= 1

    hw_c = tmp_path / "hw.c"
    hw_c.write_text("volatile int reg = 0; int main() { goto err; err: return reg; }\n", encoding="utf-8")
    hw_analysis = ClangParser().parse_file(hw_c)
    hw_level, hw_reasons = PlannerAgent.assess_confidence(hw_analysis)
    assert hw_level == "low"
    assert any("volatile" in r or "goto" in r for r in hw_reasons)
