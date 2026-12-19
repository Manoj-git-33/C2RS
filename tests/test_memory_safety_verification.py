"""Targeted accuracy tests for Memory Safety Verification (Stage 9)."""

from pathlib import Path

from agents.verifier import VerifierAgent
from core.clang_parser import ClangParser
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    VerificationStatus,
)
from models.test_models import (
    ExecutionOutcome,
    TestCase,
    TestCaseResult,
    TestSuiteResult,
)


def _passing_suite() -> TestSuiteResult:
    tc = TestCase(name="t1", stdin_data="")
    out = ExecutionOutcome(executed=True, stdout="0\n", exit_code=0)
    return TestSuiteResult(
        c_compiled=True,
        rust_compiled=True,
        total_tests=2,
        passed_tests=2,
        failed_tests=0,
        results=[
            TestCaseResult(
                test_case=tc,
                c_outcome=out,
                rust_outcome=out,
                execution_success=True,
                output_equivalent=True,
                exit_code_equivalent=True,
                behaviourally_equivalent=True,
            ),
            TestCaseResult(
                test_case=TestCase(name="t2", stdin_data="1\n"),
                c_outcome=out,
                rust_outcome=out,
                execution_success=True,
                output_equivalent=True,
                exit_code_equivalent=True,
                behaviourally_equivalent=True,
            ),
        ],
    )


def test_unsafe_with_safety_comment_still_requires_manual_review(tmp_path: Path) -> None:
    c_file = tmp_path / "ptr.c"
    c_file.write_text("int main(void) { int x = 1; int *p = &x; return *p - 1; }\n", encoding="utf-8")
    analysis = ClangParser().parse_file(c_file)
    rust_code = (
        "fn main() {\n"
        "    let x = 1i32;\n"
        "    let p = &x as *const i32;\n"
        "    // SAFETY: p points to stack x\n"
        "    let _v = unsafe { *p };\n"
        "}\n"
    )
    res = VerifierAgent().verify(
        analysis=analysis,
        plan=MigrationPlan(),
        generated=GeneratedRustCode(rust_code=rust_code, unsafe_used=True),
        compilation=CompilationResult(compiled=True),
        test_suite=_passing_suite(),
    )
    assert res.status == VerificationStatus.NEEDS_MANUAL_REVIEW
    assert res.manual_review_required is True
    unsafe_ev = [e for e in res.memory_safety_findings if e.category == "unsafe_block"]
    assert len(unsafe_ev) >= 1
    assert unsafe_ev[0].rust_location == "line 5"
    assert unsafe_ev[0].status == "NEEDS_MANUAL_REVIEW"


def test_suspicious_static_mut_and_mem_forget_flagged(tmp_path: Path) -> None:
    c_file = tmp_path / "leak.c"
    c_file.write_text("#include <stdlib.h>\nint main(void) { int *p = (int*)malloc(4); return p == 0; }\n", encoding="utf-8")
    analysis = ClangParser().parse_file(c_file)
    rust_code = (
        "static mut G: i32 = 0;\n"
        "fn main() {\n"
        "    let b = Box::new(1i32);\n"
        "    std::mem::forget(b);\n"
        "}\n"
    )
    res = VerifierAgent().verify(
        analysis=analysis,
        plan=MigrationPlan(),
        generated=GeneratedRustCode(rust_code=rust_code, unsafe_used=False),
        compilation=CompilationResult(compiled=True),
        test_suite=_passing_suite(),
    )
    assert res.checklist.memory_safety_analysis == "WARN"
    cats = {e.category for e in res.memory_safety_findings}
    assert "shared_mutable_state" in cats or "ownership_pattern" in cats
    assert res.manual_review_required is True


def test_safe_dynamic_memory_migration_records_safely_transformed(tmp_path: Path) -> None:
    c_file = tmp_path / "dyn_safe.c"
    c_file.write_text(
        "void *malloc(unsigned long size);\n"
        "void free(void *ptr);\n"
        "int main(void) { int *p = (int*)malloc(sizeof(int)); if (!p) return 1; *p = 5; free(p); p = 0; return 0; }\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)
    rust_code = (
        "fn main() {\n"
        "    let mut p = Box::new(5i32);\n"
        "    let _v = *p;\n"
        "}\n"
    )
    res = VerifierAgent().verify(
        analysis=analysis,
        plan=MigrationPlan(),
        generated=GeneratedRustCode(rust_code=rust_code, unsafe_used=False),
        compilation=CompilationResult(compiled=True),
        test_suite=_passing_suite(),
    )
    dyn_ev = [e for e in res.memory_safety_findings if e.category == "dynamic_memory"]
    assert len(dyn_ev) >= 1
    assert dyn_ev[0].status == "SAFELY_TRANSFORMED"
    assert dyn_ev[0].resolved is True


def test_concurrency_never_claims_static_race_freedom(tmp_path: Path) -> None:
    c_file = tmp_path / "conc.c"
    c_file.write_text(
        "_Atomic int g = 0;\n"
        "int main(void) { g++; return g; }\n",
        encoding="utf-8",
    )
    analysis = ClangParser().parse_file(c_file)
    rust_code = (
        "use std::sync::atomic::{AtomicI32, Ordering};\n"
        "static G: AtomicI32 = AtomicI32::new(0);\n"
        "fn main() { G.fetch_add(1, Ordering::SeqCst); }\n"
    )
    res = VerifierAgent().verify(
        analysis=analysis,
        plan=MigrationPlan(),
        generated=GeneratedRustCode(rust_code=rust_code, unsafe_used=False),
        compilation=CompilationResult(compiled=True),
        test_suite=_passing_suite(),
    )
    conc_ev = [e for e in res.memory_safety_findings if e.category == "concurrency"]
    assert len(conc_ev) >= 1
    assert conc_ev[0].uncertainty
