"""Targeted accuracy tests for Embedded Migration (Stage 12)."""

from pathlib import Path

from agents.migration import MigrationAgent
from agents.planner import PlannerAgent
from agents.verifier import VerifierAgent
from core.clang_parser import ClangParser
from core.llm_client import LLMClient
from core.providers.base_provider import LLMProvider, LLMResponse, TokenUsage
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    VerificationStatus,
)
from models.test_models import ExecutionOutcome, TestCase, TestCaseResult, TestSuiteResult


def test_clang_parser_distinguishes_embedded_vs_desktop_volatile(tmp_path: Path) -> None:
    # 1. Desktop C with a single volatile variable is NOT an embedded firmware app
    desktop_c = tmp_path / "desktop_vol.c"
    desktop_c.write_text(
        "int main(void) { volatile int x = 1; return x - 1; }\n",
        encoding="utf-8",
    )
    desk_rep = ClangParser().parse_file(desktop_c)
    assert desk_rep.embedded_profile.is_embedded is False

    # 2. Embedded C with MMIO fixed-address cast, ISR handler, and hardware header IS embedded
    emb_c = tmp_path / "stm32_gpio.c"
    emb_c.write_text(
        "#include <stdint.h>\n"
        "#include \"stm32f4xx.h\"\n"
        "#define GPIOA_ODR ((volatile uint32_t *)0x40020014U)\n"
        "void SysTick_Handler(void) {\n"
        "    *GPIOA_ODR ^= 1U;\n"
        "}\n"
        "void delay_cycles(volatile uint32_t count) {\n"
        "    while (count > 0U) { count--; }\n"
        "}\n"
        "int main(void) {\n"
        "    volatile uint32_t *reg = (volatile uint32_t *)0x40020000U;\n"
        "    *reg = 0x1U;\n"
        "    delay_cycles(100U);\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )
    emb_rep = ClangParser(clang_args=["-std=c11", "--target=thumbv7em-none-eabi"]).parse_file(emb_c)
    ep = emb_rep.embedded_profile
    assert ep.is_embedded is True
    assert ep.requires_no_std is True
    assert len(ep.mmio_registers) >= 1
    assert "SysTick_Handler" in ep.interrupt_handlers
    assert len(ep.timing_sensitive_constructs) >= 1


def test_embedded_planner_and_generation_enforce_no_std_and_volatile(tmp_path: Path) -> None:
    emb_c = tmp_path / "mmio.c"
    emb_c.write_text(
        "#include <stdint.h>\n"
        "#include \"avr/io.h\"\n"
        "void ISR_TIMER0(void) { volatile uint8_t *port = (volatile uint8_t *)0x25U; *port = 1U; }\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(emb_c)

    class _StubPlanLLM(LLMProvider):
        def generate(self, prompt, response_schema=None, system_instruction=None, temperature=0.1):
            return LLMResponse(text="", parsed=MigrationPlan(), model="stub", usage=TokenUsage())

    plan = PlannerAgent(llm_client=LLMClient(provider=_StubPlanLLM())).plan(emb_c, analysis)
    assert plan.no_std_required is True
    assert any("no_std" in c.lower() for c in plan.platform_constraints)

    # Generating std:: / missing #![no_std] must be flagged by validate_generated_output
    bad_rust = "fn ISR_TIMER0() { println!(\"tick\"); }\n"
    issues = MigrationAgent.validate_generated_output(bad_rust, analysis, plan)
    assert any("no_std" in i.lower() for i in issues)
    assert any("std" in i.lower() or "println" in i.lower() for i in issues)


def test_embedded_verifier_requires_hil_and_manual_review(tmp_path: Path) -> None:
    emb_c = tmp_path / "hw.c"
    emb_c.write_text(
        "#include \"stm32f4xx.h\"\n"
        "void EXTI0_IRQHandler(void) { volatile unsigned int *r = (volatile unsigned int *)0x40010000U; *r = 1U; }\n"
        "int main(void) { return 0; }\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(emb_c)
    rust_code = (
        "#![no_std]\n"
        "pub unsafe extern \"C\" fn EXTI0_IRQHandler() {\n"
        "    // SAFETY: MMIO register write\n"
        "    core::ptr::write_volatile(0x40010000usize as *mut u32, 1);\n"
        "}\n"
        "fn main() {}\n"
    )
    tc = TestCase(name="t1", stdin_data="")
    out = ExecutionOutcome(executed=True, stdout="", exit_code=0)
    suite = TestSuiteResult(
        c_compiled=True,
        rust_compiled=True,
        total_tests=2,
        passed_tests=2,
        failed_tests=0,
        results=[
            TestCaseResult(test_case=tc, c_outcome=out, rust_outcome=out, execution_success=True, output_equivalent=True, exit_code_equivalent=True, behaviourally_equivalent=True),
            TestCaseResult(test_case=tc, c_outcome=out, rust_outcome=out, execution_success=True, output_equivalent=True, exit_code_equivalent=True, behaviourally_equivalent=True),
        ],
    )
    res = VerifierAgent().verify(
        analysis=analysis,
        plan=MigrationPlan(no_std_required=True),
        generated=GeneratedRustCode(rust_code=rust_code, unsafe_used=True),
        compilation=CompilationResult(compiled=True),
        test_suite=suite,
    )
    assert res.hardware_verification_status == "HARDWARE_HIL_REQUIRED"
    assert res.manual_review_required is True
    assert res.status == VerificationStatus.NEEDS_MANUAL_REVIEW
    assert res.final_verdict == "NEEDS_MANUAL_REVIEW"
