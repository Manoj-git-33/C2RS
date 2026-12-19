"""Regression tests for preserving C stdin semantics during migration planning."""

from agents.planner import PlannerAgent
from models.migration_models import MigrationPlan


def test_scanf_selects_streaming_token_input() -> None:
    source = r'''
        printf("Enter size: ");
        scanf("%d", &n);
        for (int i = 0; i < n; ++i) scanf("%d", &values[i]);
    '''
    assert PlannerAgent._infer_stdin_strategy(source) == "streaming_tokens"


def test_fgets_selects_line_oriented_input() -> None:
    source = 'fgets(buffer, sizeof(buffer), stdin);'
    assert PlannerAgent._infer_stdin_strategy(source) == "line_oriented"


def test_source_without_recognized_stdin_api_keeps_auto_strategy() -> None:
    source = 'int main(void) { return 0; }'
    assert PlannerAgent._infer_stdin_strategy(source) == "auto"


def test_migration_plan_defaults_to_auto_for_legacy_plans() -> None:
    plan = MigrationPlan.model_validate({"migration_strategy": "Idiomatic Rust"})
    assert plan.stdin_strategy == "auto"
