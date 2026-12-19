"""Targeted accuracy tests for AI Decision-Making & Traceability (Stage 13)."""

from pathlib import Path

from agents.orchestrator import OrchestratorAgent
from config.settings import Settings
from core.c2rust_transpiler import C2RustResult
from core.model_context import ModelContextBuilder
from core.providers.base_provider import LLMProvider, LLMResponse, TokenUsage
from models.migration_models import (
    GeneratedRustCode,
    MigrationPlan,
)


def test_model_context_deduplicates_identical_sections_without_truncating() -> None:
    sec_a = ModelContextBuilder.code_section("Original C", "int main() { return 0; }", "c")
    sec_dup = ModelContextBuilder.code_section("Original C", "int main() { return 0; }", "c")
    composed = ModelContextBuilder.compose("test_stage", sec_a, sec_dup)
    assert composed.count("Original C:") == 1
    assert "int main() { return 0; }" in composed


def test_orchestrator_records_decision_history_and_human_intervention(tmp_path: Path) -> None:
    c_file = tmp_path / "demo.c"
    c_file.write_text("int main(void) { return 0; }\n", encoding="utf-8")

    class _MockLLM(LLMProvider):
        def generate(self, prompt, response_schema=None, system_instruction=None, temperature=0.1):
            if response_schema is MigrationPlan:
                return LLMResponse(text="", parsed=MigrationPlan(), model="mock", usage=TokenUsage())
            if response_schema is GeneratedRustCode:
                # Deliberately include unsafe so Verifier triggers NEEDS_MANUAL_REVIEW
                return LLMResponse(
                    text="",
                    parsed=GeneratedRustCode(
                        rust_code="fn main() { /* SAFETY: demo */ unsafe { let _x = 1; } }\n",
                        unsafe_used=True,
                    ),
                    model="mock",
                    usage=TokenUsage(),
                )
            return LLMResponse(text="{}", model="mock", usage=TokenUsage())

    settings = Settings(
        output_dir=tmp_path / "output",
        workspace_dir=tmp_path / "workspace",
        reports_dir=tmp_path / "reports",
        baseline_engine="auto",
        enable_c2rust_baseline=True,
        c2rust_path="nonexistent_c2rust_bin",
        use_wsl_for_c2rust=False,
        rustc_path="nonexistent_rustc_bin",
        gcc_path="nonexistent_gcc_bin",
    )
    from core.llm_client import LLMClient

    orch = OrchestratorAgent(settings=settings, llm_client=LLMClient(provider=_MockLLM()))
    summary = orch.migrate_file(c_file)
    rec = summary.record

    # Must record structured decisions across stages
    assert len(rec.decision_history) >= 3
    stages = {d.stage for d in rec.decision_history}
    assert {"baseline", "planning", "verification"}.issubset(stages)

    # Baseline decision must record C2Rust failure & native fallback
    base_dec = next(d for d in rec.decision_history if d.stage == "baseline")
    assert "c2rust" in base_dec.rejected_alternatives
    assert "native-libclang" in base_dec.selected_strategy

    # Missing rustc toolchain -> human intervention request generated
    assert len(rec.human_intervention_requests) >= 1
    req = rec.human_intervention_requests[0]
    assert req.problem and req.needed_input and len(req.resolution_options) >= 1
