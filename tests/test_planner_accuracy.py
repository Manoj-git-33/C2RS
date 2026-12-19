"""Targeted accuracy tests for Migration Planning (Stage 4)."""

from pathlib import Path

from agents.planner import PlannerAgent
from core.clang_parser import ClangParser
from core.providers.base_provider import LLMProvider, LLMResponse, TokenUsage
from core.ub_safety_planner import build_ub_safety_plan
from models.analysis_models import UBAnalysisReport, UBFinding
from models.migration_models import MigrationDecision, MigrationPlan


class _StubPlannerLLM(LLMProvider):
    """Deterministic stub returning a preconfigured MigrationPlan."""

    def __init__(self, plan: MigrationPlan) -> None:
        self._plan = plan

    def generate(self, prompt, response_schema=None, system_instruction=None, temperature=0.1) -> LLMResponse:
        return LLMResponse(text="", parsed=self._plan.model_copy(deep=True), model="stub", usage=TokenUsage())


def test_ub_safety_planner_respects_classifications_and_new_categories() -> None:
    rep = UBAnalysisReport(
        findings=[
            UBFinding(
                category="invalid_pointer_arithmetic",
                severity="low",
                certainty="potential",
                classification="SAFE",
                line=5,
                message="Bounded pointer arithmetic.",
            ),
            UBFinding(
                category="null_pointers",
                severity="high",
                certainty="definite",
                classification="DEFINITE_UB",
                line=10,
                message="Definite NULL deref.",
            ),
            UBFinding(
                category="concurrency",
                severity="medium",
                certainty="potential",
                classification="POTENTIAL_UB",
                line=15,
                message="Potential data race.",
            ),
            UBFinding(
                category="evaluation_order",
                severity="high",
                certainty="definite",
                classification="DEFINITE_UB",
                line=20,
                message="Unsequenced modification.",
            ),
        ],
        categories_flagged=["concurrency", "evaluation_order", "invalid_pointer_arithmetic", "null_pointers"],
        has_critical_ub=True,
    )
    risk, decisions = build_ub_safety_plan(rep)
    assert risk == "high"
    by_cat = {d.ub_category: d for d in decisions}
    assert by_cat["invalid_pointer_arithmetic"].action_policy == "preserve_defined"
    assert by_cat["null_pointers"].action_policy == "add_runtime_check"
    assert by_cat["concurrency"].ub_classification == "POTENTIAL_UB"
    assert "Atomic" in by_cat["concurrency"].rust_strategy or "Mutex" in by_cat["concurrency"].rust_strategy
    assert by_cat["evaluation_order"].action_policy == "manual_intervention"


def test_planner_reconciles_contradictions_and_enriches_hardware_and_pointers(tmp_path: Path) -> None:
    c_file = tmp_path / "hw_ptr.c"
    c_file.write_text(
        "typedef volatile unsigned int vreg32_t;\n"
        "_Atomic int g_flag = 0;\n"
        "void redirect(int **pp, int *target) {\n"
        "    *pp = target;\n"
        "}\n"
        "int read_reg(vreg32_t *reg) {\n"
        "    static int count = 0;\n"
        "    count++;\n"
        "    return (int)(*reg) + count + g_flag;\n"
        "}\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)

    # Deliberately contradictory LLM plan: raw_pointer in decision_table, but unsafe_required=False
    stub_plan = MigrationPlan(
        unsafe_required=False,
        decision_table=[
            MigrationDecision(
                c_construct="int **pp",
                planned_rust_representation="*mut *mut i32",
                ownership_mode="raw_pointer",
                mutable=True,
                reason="Pointer redirection",
            ),
            MigrationDecision(
                c_construct="int *shared_box",
                planned_rust_representation="Box<i32> with shared mutable alias",
                ownership_mode="owned",
                mutable=True,
                reason="Shared mutable ownership via Box",
            ),
        ],
    )
    from core.llm_client import LLMClient

    planner = PlannerAgent(llm_client=LLMClient(provider=_StubPlannerLLM(stub_plan)))
    plan = planner.plan(c_file, analysis)

    # Must reconcile unsafe_required=True and flag both consistency issues
    assert plan.unsafe_required is True
    assert len(plan.consistency_warnings) >= 2
    assert any("volatile" in p.lower() for p in plan.platform_constraints)
    assert any("atomic" in p.lower() for p in plan.platform_constraints)
    assert any("abi" in p.lower() or "llp64" in p.lower() or "lp64" in p.lower() for p in plan.platform_constraints)
    # Confidence should not be "high" given T**, volatile, and _Atomic
    assert plan.confidence_level in ("medium", "low")


def test_planner_detects_binary_io_and_integer_conversion_warnings(tmp_path: Path) -> None:
    c_file = tmp_path / "bin_int.c"
    c_file.write_text(
        "#include <stdio.h>\n"
        "int main(void) {\n"
        "    unsigned int a = 10;\n"
        "    int b = -5;\n"
        "    unsigned int r = a + b;\n"
        "    char buf[8] = {0};\n"
        "    fwrite(buf, 1, 8, stdout);\n"
        "    return (int)r;\n"
        "}\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)
    from core.llm_client import LLMClient

    planner = PlannerAgent(llm_client=LLMClient(provider=_StubPlannerLLM(MigrationPlan())))
    plan = planner.plan(c_file, analysis)

    assert plan.io_strategy == "binary_io"
    assert any("signed" in w.lower() or "conversion" in w.lower() for w in plan.warnings)
