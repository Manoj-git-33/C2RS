"""Automated Testing Agent (Agent 6): Differential testing of C vs. Rust binaries."""

from __future__ import annotations

import logging
import os
import shutil
import time
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from core.branch_coverage import BranchCoverageAnalyzer
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from models.analysis_models import CAnalysisReport
from models.test_models import (
    ExecutionOutcome,
    TestCase,
    TestCaseResult,
    TestSuiteResult,
)

logger = logging.getLogger(__name__)


class GeneratedTestCases(BaseModel):
    """LLM-generated deterministic test cases for a C program."""

    test_cases: list[TestCase] = Field(default_factory=list)


class TesterAgent:
    """Compiles the original C program with GCC and runs differential tests against Rust."""

    __test__ = False

    def __init__(
        self,
        execution_manager: ExecutionManager,
        llm_client: Optional[LLMClient] = None,
        gcc_path: str = "gcc",
    ) -> None:
        self.execution_manager = execution_manager
        self.llm_client = llm_client
        self.gcc_path = gcc_path

    def compile_c_project(
        self,
        c_files: list[Path],
        include_dirs: list[Path],
        workdir: Path,
        binary_name: str = "project_c",
    ) -> tuple[Optional[Path], Optional[str], float]:
        """Compile a multi-file C project using GCC inside workdir."""
        proj_dir = workdir / "c_project"
        proj_dir.mkdir(parents=True, exist_ok=True)
        local_sources: list[str] = []
        for src in c_files:
            dest = proj_dir / src.name
            shutil.copy2(src, dest)
            local_sources.append(str(dest))

        # Copy headers from include_dirs so relative #include "..." resolves cleanly
        include_flags: list[str] = []
        for inc in include_dirs:
            for hdr in inc.glob("*.h"):
                shutil.copy2(hdr, proj_dir / hdr.name)
            include_flags.extend(["-I", str(proj_dir)])

        ext = ".exe" if os.name == "nt" else ""
        c_binary = proj_dir / f"{binary_name}{ext}"
        cmd = [self.gcc_path, *local_sources, *include_flags, "-o", str(c_binary)]

        t0 = time.perf_counter()
        outcome = self.execution_manager.run_command(cmd=cmd, cwd=proj_dir, timeout_seconds=30)
        elapsed = round(time.perf_counter() - t0, 4)

        if outcome.executed and outcome.exit_code == 0 and c_binary.exists():
            return c_binary, None, elapsed
        err = outcome.error_message or outcome.stderr or "GCC multi-file compilation failed"
        return None, err.strip(), elapsed

    def compile_c(
        self, c_source_path: Path, workdir: Path
    ) -> tuple[Optional[Path], Optional[str], float]:
        """Compile the original C program using GCC inside workdir and return (binary, error, seconds)."""
        local_c = workdir / c_source_path.name
        shutil.copy2(c_source_path, local_c)

        ext = ".exe" if os.name == "nt" else ""
        c_binary = workdir / f"{c_source_path.stem}_c{ext}"

        cmd = [self.gcc_path, str(local_c), "-o", str(c_binary)]
        t0 = time.perf_counter()
        outcome = self.execution_manager.run_command(cmd=cmd, cwd=workdir, timeout_seconds=30)
        elapsed = round(time.perf_counter() - t0, 4)

        if outcome.executed and outcome.exit_code == 0 and c_binary.exists():
            return c_binary, None, elapsed

        err = outcome.error_message or outcome.stderr or "GCC compilation failed"
        return None, err.strip(), elapsed

    def compile_c_ubsan(
        self, c_source_path: Path, workdir: Path
    ) -> tuple[Optional[Path], Optional[str], float]:
        """Compile C with UndefinedBehaviorSanitizer."""

        local_c = workdir / c_source_path.name

        if not local_c.exists():
            shutil.copy2(c_source_path, local_c)

        ext = ".exe" if os.name == "nt" else ""
        c_binary = workdir / f"{c_source_path.stem}_ubsan{ext}"

        cmd = [
            self.gcc_path,
            "-fsanitize=undefined",
            "-fno-sanitize-recover=undefined",
            "-g",
            str(local_c),
            "-o",
            str(c_binary),
        ]

        t0 = time.perf_counter()

        outcome = self.execution_manager.run_command(
            cmd=cmd,
            cwd=workdir,
            timeout_seconds=30,
        )

        elapsed = round(time.perf_counter() - t0, 4)

        if outcome.executed and outcome.exit_code == 0 and c_binary.exists():
            return c_binary, None, elapsed

        err = outcome.error_message or outcome.stderr or "UBSan compilation unavailable"
        return None, err.strip(), elapsed

    @staticmethod
    def _detect_runtime_ub(stderr: str) -> list[str]:
        """Extract UBSan runtime errors."""

        return [
            line.strip()
            for line in stderr.splitlines()
            if "runtime error:" in line.lower()
        ]
    
    def generate_test_cases(
        self,
        c_source_path: Path,
        analysis: CAnalysisReport,
    ) -> list[TestCase]:
        """Generate deterministic test cases covering all applicable testing categories."""
        source_code = c_source_path.read_text(encoding="utf-8", errors="replace")
        unchecked_scanf = self._has_unchecked_scanf(c_source_path)
        uses_stdin = any(
            op in analysis.io_operations for op in ("scanf", "fgets", "getchar", "fscanf")
        ) or ("scanf" in source_code or "fgets" in source_code or "getchar" in source_code)
        uses_argv = "argc" in source_code and "argv" in source_code

        if not uses_stdin and not uses_argv:
            # Program takes no external input; 1 deterministic run + category metadata
            return self._default_test_cases(
                analysis, unchecked_scanf=unchecked_scanf, uses_stdin=False, uses_argv=False
            )

        if self.llm_client is not None:
            active_categories = ["normal_execution", "boundary_testing", "arithmetic"]
            if "conditionals" in analysis.constructs or "loops" in analysis.constructs:
                active_categories.append("control_flow")
            if "arrays" in analysis.constructs:
                active_categories.append("arrays")
            if analysis.pointers:
                active_categories.append("pointers")
            if analysis.dynamic_memory:
                active_categories.append("memory")
            if len(analysis.functions) > 1:
                active_categories.append("functions")

            if unchecked_scanf:
                input_guidance = (
                    "NOTE: This C program uses `scanf` without checking its return value. "
                    "Empty or non-numeric stdin triggers C Undefined Behavior (uninitialized stack reads) "
                    "that safe Rust intentionally prevents. Therefore, generate 6-8 deterministic "
                    "valid-format test cases covering: " + ", ".join(active_categories) + ". "
                    "Do NOT include empty or malformed non-numeric inputs."
                )
            else:
                active_categories.append("invalid_inputs")
                input_guidance = (
                    "Generate 7-10 deterministic differential test cases covering ALL of these categories: "
                    + ", ".join(active_categories)
                    + ". Include: normal values, boundary min/max values, zero/negative values, "
                    "branch-specific inputs (every switch/if branch), invalid input, and empty input."
                )

            if uses_argv:
                input_guidance += " Populate `args` (CLI arguments) as well as `stdin_data` where needed."

            branches, _ = BranchCoverageAnalyzer().extract_branches(c_source_path)
            branch_list_text = "\n".join(
                f"- Line {b.line} ({b.kind}): {b.description}" for b in branches
            ) or "- None"

            prompt = (
                "Generate deterministic differential test cases for this C program.\n"
                f"{input_guidance}\n"
                "Target EVERY branch listed below so that each `if`, `else if`, `else`, `switch case`, "
                "`default`, and loop body is exercised by at least one test case.\n"
                "Set each test's `category` to one of the category names above.\n"
                "Format `stdin_data` with explicit newlines matching what `scanf`/`fgets` expects.\n"
                "IMPORTANT: If a test case specifies a count `n` (e.g., array length), you MUST provide "
                "all `n` elements in `stdin_data`. For `boundary_max_size`, NEVER send `\"100\\n\"` without "
                "100 numbers — instead either include all 100 space-separated numbers or test `n = 101` for "
                "the upper-bound rejection check.\n\n"
                f"Extracted C Branches to Cover:\n{branch_list_text}\n\n"
                f"Analysis:\n{analysis.model_dump_json(indent=2)}\n\n"
                f"C Source:\n```c\n{source_code}\n```"
            )
            try:
                generated = self.llm_client.generate_structured(
                    prompt=prompt,
                    response_schema=GeneratedTestCases,
                    system_instruction="You are a QA engineer designing deterministic differential tests.",
                )
                if generated.test_cases:
                    return self._ensure_max_size_array_test(generated.test_cases)
            except Exception as exc:  # noqa: BLE001
                logger.warning("LLM test case generation failed, using fallback fixtures: %s", exc)

        return self._default_test_cases(
            analysis,
            unchecked_scanf=unchecked_scanf,
            uses_stdin=uses_stdin,
            uses_argv=uses_argv,
        )

    def run_differential_tests(
        self,
        c_source_path: Path,
        rust_binary_path: Optional[Path],
        workdir: Path,
        analysis: CAnalysisReport,
        test_cases: Optional[list[TestCase]] = None,
    ) -> TestSuiteResult:
        """Compile C, run both binaries on identical inputs, and compare behavior."""
        c_binary, c_err, c_compile_time = self.compile_c(c_source_path, workdir)
        rust_compiled = rust_binary_path is not None and rust_binary_path.exists()

        limitations: list[str] = []
        if analysis.has_nondeterminism:
            limitations.append(
                "Original C program uses nondeterministic functions (e.g., rand/time); "
                "exact stdout comparison may show expected differences."
            )
        if self._has_unchecked_scanf(c_source_path):
            limitations.append(
                "Original C program uses unchecked scanf(); malformed or empty stdin causes "
                "C Undefined Behavior (uninitialized memory reads) and is excluded from equivalence checks."
            )

        if c_binary is None:
            limitations.append(f"Original C compilation failed: {c_err}")
            return TestSuiteResult(
                c_compiled=False,
                c_compile_error=c_err,
                c_compile_time_seconds=c_compile_time,
                rust_compiled=rust_compiled,
                nondeterministic_detected=analysis.has_nondeterminism,
                testing_limitations=limitations,
            )

        if not rust_compiled or rust_binary_path is None:
            limitations.append("Rust binary is unavailable because Rust compilation did not succeed.")
            return TestSuiteResult(
                c_compiled=True,
                c_compile_time_seconds=c_compile_time,
                rust_compiled=False,
                nondeterministic_detected=analysis.has_nondeterminism,
                testing_limitations=limitations,
            )

        cases = test_cases or self.generate_test_cases(c_source_path, analysis)

        # Compile a separate C binary with UndefinedBehaviorSanitizer.
        ubsan_binary, ubsan_error, _ = self.compile_c_ubsan(
            c_source_path, workdir
        )

        if ubsan_binary is None:
            limitations.append(
                f"Runtime UB detection unavailable: {ubsan_error}"
            )

        results: list[TestCaseResult] = []
        passed = 0
        failed = 0
        blocked = 0

        for tc in cases:
            c_out = self.execution_manager.run_command(
                cmd=[str(c_binary), *tc.args],
                cwd=workdir,
                stdin_data=tc.stdin_data,
            )
            r_out = self.execution_manager.run_command(
                cmd=[str(rust_binary_path), *tc.args],
                cwd=workdir,
                stdin_data=tc.stdin_data,
            )
            tc_result = self._compare_outcomes(tc, c_out, r_out)
            results.append(tc_result)
            if tc_result.behaviourally_equivalent:
                passed += 1
            else:
                failed += 1

        branch_cov = BranchCoverageAnalyzer().measure_coverage(
            c_file_path=c_source_path,
            test_cases=cases,
            execution_manager=self.execution_manager,
            workdir=workdir,
            gcc_path=self.gcc_path,
        )

        categories = sorted({r.test_case.category for r in results if r.test_case.category})
        return TestSuiteResult(
            c_compiled=True,
            c_compile_time_seconds=c_compile_time,
            rust_compiled=True,
            total_tests=len(results),
            passed_tests=passed,
            failed_tests=failed,
            nondeterministic_detected=analysis.has_nondeterminism,
            categories_covered=categories,
            branch_coverage=branch_cov,
            testing_limitations=limitations,
            results=results,
        )

    @staticmethod
    def _compare_outcomes(
        tc: TestCase,
        c_out: ExecutionOutcome,
        r_out: ExecutionOutcome,
    ) -> TestCaseResult:
        differences: list[str] = []
        exec_ok = c_out.executed and r_out.executed and not c_out.timed_out and not r_out.timed_out

        if not c_out.executed:
            differences.append(f"C execution failed: {c_out.error_message}")
        if not r_out.executed:
            differences.append(f"Rust execution failed: {r_out.error_message}")

        c_stdout = c_out.stdout.replace("\r\n", "\n")
        r_stdout = r_out.stdout.replace("\r\n", "\n")
        output_eq = c_stdout == r_stdout
        if not output_eq:
            differences.append(f"stdout mismatch: C={c_stdout!r} vs Rust={r_stdout!r}")

        c_stderr = c_out.stderr.replace("\r\n", "\n")
        r_stderr = r_out.stderr.replace("\r\n", "\n")
        stderr_eq = c_stderr == r_stderr
        if not stderr_eq:
            differences.append(f"stderr mismatch: C={c_stderr!r} vs Rust={r_stderr!r}")

        exit_eq = c_out.exit_code == r_out.exit_code
        if not exit_eq:
            differences.append(f"exit_code mismatch: C={c_out.exit_code} vs Rust={r_out.exit_code}")

        behavioural_eq = exec_ok and output_eq and stderr_eq and exit_eq
        return TestCaseResult(
            test_case=tc,
            c_outcome=c_out,
            rust_outcome=r_out,
            execution_success=exec_ok,
            output_equivalent=output_eq,
            exit_code_equivalent=exit_eq,
            behaviourally_equivalent=behavioural_eq,
            differences=differences,
        )

    @staticmethod
    def _has_unchecked_scanf(c_source_path: Path) -> bool:
        """Detect whether a C file calls scanf without checking its return value."""
        import re  # noqa: PLC0415

        text = c_source_path.read_text(encoding="utf-8", errors="replace")
        if "scanf" not in text:
            return False
        # Checked scanf typically appears inside if/while or is assigned to a variable
        checked = re.search(r"(?:if|while|=)\s*\(?[^;]*\bscanf\s*\(", text)
        return checked is None


    @staticmethod
    def _ensure_max_size_array_test(test_cases: list[TestCase]) -> list[TestCase]:
        """Ensure the 100-element boundary test supplies all array elements."""
        max_size = 100
        stdin_data = (
            f"{max_size}\n"
            + " ".join(str(i) for i in range(1, max_size + 1))
            + "\n"
        )

        for index, case in enumerate(test_cases):
            if "max_size" in case.name.lower():
                test_cases[index] = case.model_copy(
                    update={"stdin_data": stdin_data}
                )
                return test_cases

        test_cases.append(
            TestCase(
                name="boundary_testing_max_size",
                category="boundary_testing",
                stdin_data=stdin_data,
            )
        )
        return test_cases


    @staticmethod
    def _default_test_cases(
        analysis: CAnalysisReport,
        unchecked_scanf: bool = False,
        uses_stdin: bool = True,
        uses_argv: bool = False,
    ) -> list[TestCase]:
        """Deterministic fallback test suite when LLM test generation is unavailable."""
        if uses_argv and not uses_stdin:
            return [
                TestCase(name="no_args", category="boundary_testing", args=[]),
                TestCase(name="normal_args", category="normal_execution", args=["10", "5"]),
                TestCase(name="negative_args", category="arithmetic", args=["-10", "2"]),
                TestCase(name="invalid_args", category="invalid_inputs", args=["abc"]),
            ]

        if uses_stdin or "scanf" in analysis.io_operations or "fgets" in analysis.io_operations:
            if "arrays" in analysis.constructs or "dynamic_memory" in analysis.constructs:
                cases = [
                    TestCase(name="normal_array", category="arrays", stdin_data="3\n10 20 30\n"),
                    TestCase(name="single_element", category="boundary_testing", stdin_data="1\n42\n"),
                    TestCase(name="single_zero", category="arithmetic", stdin_data="1\n0\n"),
                    TestCase(name="negative_elements", category="control_flow", stdin_data="3\n-5 0 5\n"),
                    TestCase(name="zero_count", category="boundary_testing", stdin_data="0\n"),
                ]
            else:
                cases = [
                    TestCase(name="normal_positive", category="normal_execution", stdin_data="45\n5\n"),
                    TestCase(name="zero_divisor", category="control_flow", stdin_data="50\n0\n"),
                    TestCase(name="negative_value", category="arithmetic", stdin_data="-20\n4\n"),
                    TestCase(name="both_zero", category="boundary_testing", stdin_data="0\n0\n"),
                    TestCase(name="large_values", category="boundary_testing", stdin_data="100000\n25000\n"),
                ]
            if not unchecked_scanf:
                cases.extend([
                    TestCase(name="invalid_input", category="invalid_inputs", stdin_data="abc\nxyz\n"),
                    TestCase(name="empty_input", category="invalid_inputs", stdin_data=""),
                ])
            return cases

        return [
            TestCase(name="default_execution", category="normal_execution", stdin_data=""),
        ]
