from pathlib import Path

from agents.gemini_only import GeminiCodeReview
from core.comparison_benchmark import ComparisonBenchmark


def test_gemini_review_schema_marks_unapproved_by_default():
    review = GeminiCodeReview(summary="Insufficient evidence")
    assert review.approved is False
    assert review.confidence == 0


def test_comparison_benchmark_has_separate_evidence_labels():
    # The benchmark module must make the verification boundary explicit.
    source = Path("core/comparison_benchmark.py").read_text(encoding="utf-8")
    assert "compiler_run" in source
    assert "review confidence with test pass rate" in source


def test_gemini_only_import_does_not_load_compiler_or_clang_modules():
    import subprocess
    import sys

    check = (
        "import sys; import agents.gemini_only; "
        "assert not any(x == 'clang' or x.startswith('clang.') for x in sys.modules); "
        "assert 'google.genai' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", check], check=True)
