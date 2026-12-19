"""Specialized migration agents, loaded lazily to keep experimental modes isolated."""
from importlib import import_module

_EXPORTS = {
    "AnalyzerAgent": ("agents.analyzer", "AnalyzerAgent"),
    "CompilerAgent": ("agents.compiler", "CompilerAgent"),
    "GeminiOnlyMigrationAgent": ("agents.gemini_only", "GeminiOnlyMigrationAgent"),
    "MigrationAgent": ("agents.migration", "MigrationAgent"),
    "MigrationSummary": ("agents.orchestrator", "MigrationSummary"),
    "OrchestratorAgent": ("agents.orchestrator", "OrchestratorAgent"),
    "PlannerAgent": ("agents.planner", "PlannerAgent"),
    "TesterAgent": ("agents.tester", "TesterAgent"),
    "VerifierAgent": ("agents.verifier", "VerifierAgent"),
}
__all__ = list(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(name)
    module_name, attribute = _EXPORTS[name]
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value
