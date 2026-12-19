"""Targeted accuracy tests for Rust code generation (Stage 6)."""

from pathlib import Path

from agents.migration import MigrationAgent
from core.clang_parser import ClangParser
from core.llm_client import LLMClient
from core.providers.base_provider import LLMProvider, LLMResponse, TokenUsage
from models.migration_models import GeneratedRustCode, MigrationPlan


class _CapturePromptProvider(LLMProvider):
    """Stub LLMProvider that captures prompts and returns a fixed GeneratedRustCode."""

    def __init__(self, rust_code: str) -> None:
        self.prompts: list[str] = []
        self._rust_code = rust_code

    def generate(self, prompt, response_schema=None, system_instruction=None, temperature=0.1) -> LLMResponse:
        self.prompts.append(prompt)
        return LLMResponse(
            text="",
            parsed=GeneratedRustCode(rust_code=self._rust_code, explanation="ok"),
            model="stub",
            usage=TokenUsage(),
        )


def test_io_strategy_guidance_covers_line_binary_and_file_io() -> None:
    line_plan = MigrationPlan(stdin_strategy="line_oriented", io_strategy="line_oriented")
    line_g = MigrationAgent._stdin_strategy_guidance(line_plan)
    assert "read_line" in line_g

    bin_plan = MigrationPlan(io_strategy="binary_io")
    bin_g = MigrationAgent._stdin_strategy_guidance(bin_plan)
    assert "Read" in bin_g and "Write" in bin_g

    file_plan = MigrationPlan(io_strategy="file_io")
    file_g = MigrationAgent._stdin_strategy_guidance(file_plan)
    assert "File" in file_g or "BufReader" in file_g


def test_migrate_prompt_includes_c2rust_platform_and_safety_invariants(tmp_path: Path) -> None:
    c_file = tmp_path / "sample.c"
    c_file.write_text(
        "int add(int a, int b) { return a + b; }\n"
        "int main(void) { return add(1, 2); }\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)
    plan = MigrationPlan(
        platform_constraints=["Preserve volatile hardware/MMIO semantics"],
        io_strategy="auto",
    )
    provider = _CapturePromptProvider("fn add(a: i32, b: i32) -> i32 { a + b }\nfn main() { add(1, 2); }\n")
    agent = MigrationAgent(llm_client=LLMClient(provider=provider))
    gen, rust_path = agent.migrate(
        c_file_path=c_file,
        analysis=analysis,
        plan=plan,
        output_dir=tmp_path / "out",
        c2rust_baseline="pub unsafe extern \"C\" fn add(a: i32, b: i32) -> i32 { a + b }",
        format_with_rustfmt=False,
    )
    assert rust_path.exists()
    prompt = provider.prompts[0]
    assert "Deterministic C2Rust Baseline" in prompt
    assert "Preserve volatile hardware/MMIO semantics" in prompt
    assert "// SAFETY:" in prompt


def test_validate_generated_output_catches_placeholders_missing_fns_and_undocumented_unsafe(tmp_path: Path) -> None:
    c_file = tmp_path / "fns.c"
    c_file.write_text(
        "int helper(int x) { return x + 1; }\n"
        "int main(void) { return helper(1); }\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)
    plan = MigrationPlan()

    bad_rust = "fn main() { unsafe { let _x = 1; } todo!(); }\n"
    issues = MigrationAgent.validate_generated_output(bad_rust, analysis, plan)
    assert any("helper" in i for i in issues)
    assert any("placeholder" in i.lower() or "todo!" in i.lower() for i in issues)
    assert any("safety" in i.lower() for i in issues)

    good_rust = (
        "fn helper(x: i32) -> i32 { x + 1 }\n"
        "fn main() {\n"
        "    // SAFETY: local demo invariant\n"
        "    unsafe { let _x = helper(1); }\n"
        "}\n"
    )
    ok_issues = MigrationAgent.validate_generated_output(good_rust, analysis, plan)
    assert ok_issues == []


def test_gemini_only_prompts_have_no_duplicated_sentences() -> None:
    src = Path("agents/gemini_only.py").read_text(encoding="utf-8")
    assert "Approve only ABI/layout changes" not in src
    assert "Make the smallest justified repair. Make the smallest justified repair." not in src
