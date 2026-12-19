"""Multi-file C project migrator generating a Cargo crate (C2Rust --emit-build-files equivalent)."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from pydantic import BaseModel, Field

from agents.analyzer import AnalyzerAgent
from agents.compiler import CompilerAgent
from agents.migration import MigrationAgent
from agents.tester import TesterAgent
from agents.verifier import VerifierAgent
from config.settings import Settings
from core.clang_parser import ClangParser
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from core.native_transpiler import NativeClangTranspiler
from core.project_dependency_analyzer import (
    ProjectDependencyAnalyzer,
    ProjectDependencyGraph,
)
from models.analysis_models import CAnalysisReport
from models.migration_models import (
    CompilationResult,
    GeneratedRustCode,
    MigrationPlan,
    VerificationResult,
    VerificationStatus,
)
from models.test_models import TestCase, TestSuiteResult

logger = logging.getLogger(__name__)


class RustProjectFile(BaseModel):
    """Single Rust source file inside a generated Cargo project."""

    relative_path: str  # e.g. "src/main.rs" or "src/math_utils.rs"
    content: str


class GeneratedCargoProject(BaseModel):
    """Structured multi-file Cargo project generated from a C folder."""

    files: list[RustProjectFile] = Field(default_factory=list)
    unsafe_used: bool = False
    notes: list[str] = Field(default_factory=list)


@dataclass
class ProjectMigrationSummary:
    """Summary returned after migrating an entire multi-file C project folder."""

    project_name: str
    project_dir: Path
    cargo_dir: Path
    c_files: list[Path] = field(default_factory=list)
    h_files: list[Path] = field(default_factory=list)
    rust_files: list[Path] = field(default_factory=list)
    c_line_count: int = 0
    rust_line_count: int = 0
    compilation: Optional[CompilationResult] = None
    test_suite: Optional[TestSuiteResult] = None
    verification: Optional[VerificationResult] = None
    dependency_graph: Optional[ProjectDependencyGraph] = None
    project_status: str = "MIGRATION_IN_PROGRESS"
    total_functions_analyzed: int = 0
    pointer_operations_count: int = 0
    dynamic_allocations_count: int = 0
    memory_issues_detected: int = 0
    unsafe_blocks_count: int = 0
    cargo_test_passed: Optional[bool] = None
    clippy_warnings: list[str] = field(default_factory=list)
    unsupported_constructs: list[str] = field(default_factory=list)
    report_md_path: Optional[Path] = None
    report_json_path: Optional[Path] = None
    error_message: Optional[str] = None


ProgressCallback = Callable[[int, int, str], None]


class ProjectMigrator:
    """Migrates a folder of C (.c + .h) files into a single Cargo crate and verifies it."""

    def __init__(
        self,
        settings: Settings,
        llm_client: Optional[LLMClient] = None,
        progress_callback: Optional[ProgressCallback] = None,
    ) -> None:
        self.settings = settings
        self.settings.ensure_directories()
        self.llm_client = llm_client or LLMClient.from_settings(settings)
        self.progress_callback = progress_callback

        self.execution_manager = ExecutionManager(
            workspace_root=settings.workspace_dir,
            timeout_seconds=settings.execution_timeout_seconds,
            max_memory_mb=settings.max_memory_mb,
        )
        self.compiler = CompilerAgent(
            execution_manager=self.execution_manager,
            rustc_path=settings.rustc_path,
            cargo_path=settings.cargo_path,
        )
        self.tester = TesterAgent(
            execution_manager=self.execution_manager,
            llm_client=self.llm_client,
            gcc_path=settings.gcc_path,
        )
        self.verifier = VerifierAgent()

    def _emit(self, step: int, total: int, message: str) -> None:
        if self.progress_callback:
            self.progress_callback(step, total, message)

    _EXCLUDED_DIRS = {
        "build", "target", "CMakeFiles", ".git", "node_modules",
        "__pycache__", "output", "workspace", "dist",
    }

    @classmethod
    def discover_project_files(cls, project_dir: Path) -> tuple[list[Path], list[Path]]:
        """Discover all .c and .h files inside project_dir recursively, excluding build artifacts."""
        resolved = project_dir.resolve()
        c_files = sorted(
            p for p in resolved.rglob("*.c")
            if not any(part in cls._EXCLUDED_DIRS for part in p.relative_to(resolved).parts[:-1])
        )
        h_files = sorted(
            p for p in resolved.rglob("*.h")
            if not any(part in cls._EXCLUDED_DIRS for part in p.relative_to(resolved).parts[:-1])
        )
        return c_files, h_files

    @staticmethod
    def discover_build_config(project_dir: Path) -> dict[str, list[str]]:
        """Extract include dirs, defines, compiler flags, and external libs from build files."""
        resolved = project_dir.resolve()
        build_files: list[str] = []
        include_dirs: list[str] = []
        defines: list[str] = []
        external_libs: list[str] = []
        compiler_flags: list[str] = []

        for name in ("Makefile", "makefile", "CMakeLists.txt"):
            bf = resolved / name
            if not bf.exists():
                continue
            build_files.append(name)
            text = bf.read_text(encoding="utf-8", errors="replace")
            for inc in re.findall(r"-I\s*([^\s\"']+)", text):
                inc_path = str((resolved / inc).resolve())
                if inc_path not in include_dirs:
                    include_dirs.append(inc_path)
            for d in re.findall(r"-D\s*([A-Za-z_][A-Za-z0-9_=]*)", text):
                if d not in defines:
                    defines.append(d)
            for lib in re.findall(r"-l\s*([A-Za-z0-9_+-]+)", text):
                if lib not in external_libs:
                    external_libs.append(lib)
            for std in re.findall(r"-std=([A-Za-z0-9+]+)", text):
                flag = f"-std={std}"
                if flag not in compiler_flags:
                    compiler_flags.append(flag)

        cc = resolved / "compile_commands.json"
        if cc.exists():
            build_files.append("compile_commands.json")
            try:
                entries = json.loads(cc.read_text(encoding="utf-8", errors="replace"))
                if isinstance(entries, list):
                    for entry in entries:
                        args = entry.get("arguments") or []
                        for a in args:
                            if isinstance(a, str) and a.startswith("-std=") and a not in compiler_flags:
                                compiler_flags.append(a)
                            elif isinstance(a, str) and a.startswith("-D") and a[2:] and a[2:] not in defines:
                                defines.append(a[2:])
            except Exception:  # noqa: BLE001
                pass

        return {
            "build_files": build_files,
            "include_dirs": include_dirs,
            "defines": defines,
            "external_libs": external_libs,
            "compiler_flags": compiler_flags,
        }

    @staticmethod
    def _aggregate_project_analysis(
        project_dir: Path, analyses: list[CAnalysisReport]
    ) -> CAnalysisReport:
        """Merge per-file CAnalysisReports into a unified project-wide report for verification."""
        if len(analyses) == 1:
            return analyses[0]
        base = analyses[0].model_copy(deep=True)
        base.file = project_dir.name
        base.file_path = str(project_dir)
        base.functions = list(dict.fromkeys(fn for a in analyses for fn in a.functions))
        base.structs = sorted({s for a in analyses for s in a.structs})
        base.enums = sorted({e for a in analyses for e in a.enums})
        base.constructs = sorted({c for a in analyses for c in a.constructs})
        base.unsupported_constructs = sorted({u for a in analyses for u in a.unsupported_constructs})
        base.pointers = any(a.pointers for a in analyses)
        base.dynamic_memory = any(a.dynamic_memory for a in analyses)
        base.has_nondeterminism = any(a.has_nondeterminism for a in analyses)
        base.parse_success = all(a.parse_success for a in analyses)
        base.memory_profile.allocation_count = sum(a.memory_profile.allocation_count for a in analyses)
        base.memory_profile.deallocation_count = sum(a.memory_profile.deallocation_count for a in analyses)
        base.memory_profile.pointer_arithmetic_detected = any(
            a.memory_profile.pointer_arithmetic_detected for a in analyses
        )
        base.memory_profile.max_pointer_depth = max(
            (a.memory_profile.max_pointer_depth for a in analyses), default=0
        )
        base.type_profile.volatile_qualifiers = list(
            dict.fromkeys(v for a in analyses for v in a.type_profile.volatile_qualifiers)
        )
        base.type_profile.atomic_qualifiers = list(
            dict.fromkeys(at for a in analyses for at in a.type_profile.atomic_qualifiers)
        )
        all_findings = [f for a in analyses for f in a.ub_report.findings]
        base.ub_report.findings = all_findings
        base.ub_report.categories_flagged = sorted({f.category for f in all_findings})
        base.ub_report.has_critical_ub = any(a.ub_report.has_critical_ub for a in analyses)
        return base

    @staticmethod
    def sanitize_crate_name(name: str) -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", name).lower().strip("_")
        if not cleaned or cleaned[0].isdigit():
            cleaned = f"c_project_{cleaned}"
        return cleaned

    def migrate_project(self, project_dir: Path) -> ProjectMigrationSummary:
        """Migrate an entire C folder into output/<project>/ Cargo crate and verify it."""
        resolved_dir = project_dir.resolve()
        c_files, h_files = self.discover_project_files(resolved_dir)
        if not c_files:
            raise FileNotFoundError(f"No .c files found in project folder: {resolved_dir}")

        crate_name = self.sanitize_crate_name(resolved_dir.name)
        cargo_dir = self.settings.output_dir / crate_name
        src_dir = cargo_dir / "src"
        src_dir.mkdir(parents=True, exist_ok=True)

        build_cfg = self.discover_build_config(resolved_dir)
        include_dirs = [resolved_dir] + sorted({h.parent for h in h_files if h.parent != resolved_dir})
        for inc_str in build_cfg["include_dirs"]:
            inc_p = Path(inc_str)
            if inc_p.exists() and inc_p not in include_dirs:
                include_dirs.append(inc_p)
        std_flags = [f for f in build_cfg["compiler_flags"] if f.startswith("-std=")] or ["-std=c11"]
        def_flags = [f"-D{d}" for d in build_cfg["defines"]]
        clang_args = [*std_flags, *def_flags, *(f"-I{inc}" for inc in include_dirs)]
        parser = ClangParser(clang_args=clang_args)
        analyzer = AnalyzerAgent(llm_client=None, clang_parser=parser)
        native_transpiler = NativeClangTranspiler(clang_args=clang_args)

        workdir = self.execution_manager.create_isolated_workspace(prefix=f"proj_{crate_name}")
        summary = ProjectMigrationSummary(
            project_name=crate_name,
            project_dir=resolved_dir,
            cargo_dir=cargo_dir,
            c_files=c_files,
            h_files=h_files,
            c_line_count=sum(
                len(f.read_text(encoding="utf-8", errors="replace").splitlines())
                for f in c_files + h_files
            ),
        )

        try:
            # Stage 1: Analyze all .c files + project dependency graph + native baselines
            self._emit(1, 5, f"Analysing {len(c_files)} C files, {len(h_files)} headers, and dependencies...")
            analyses: list[CAnalysisReport] = []
            baselines: dict[str, str] = {}
            for c_file in c_files:
                analyses.append(analyzer.analyze(c_file))
                base_res = native_transpiler.transpile(c_file)
                if base_res.success and base_res.rust_code:
                    baselines[c_file.name] = base_res.rust_code

            dep_graph = ProjectDependencyAnalyzer().analyze(
                c_files=c_files, h_files=h_files, analyses=analyses, build_config=build_cfg
            )
            summary.dependency_graph = dep_graph
            summary.total_functions_analyzed = sum(len(a.functions) for a in analyses)
            summary.pointer_operations_count = sum(
                a.memory_profile.pointer_dereference_count + len(a.memory_profile.pointer_declarations)
                for a in analyses
            )
            summary.dynamic_allocations_count = sum(a.memory_profile.allocation_count for a in analyses)
            summary.memory_issues_detected = sum(
                len([f for f in a.ub_report.findings if f.category in {"use_after_free", "double_free", "memory_leak", "null_pointers"}])
                for a in analyses
            )
            summary.unsupported_constructs = sorted(
                {u for a in analyses for u in a.unsupported_constructs}
            )
            summary.project_status = "DEPENDENCIES_RESOLVED"

            # Stage 2: Generate Cargo.toml + src/*.rs modules
            self._emit(2, 5, f"Generating Cargo crate '{crate_name}'...")
            cargo_toml = (
                f'[package]\nname = "{crate_name}"\nversion = "0.1.0"\nedition = "2021"\n'
            )
            (cargo_dir / "Cargo.toml").write_text(cargo_toml, encoding="utf-8")

            generated_proj = self._generate_cargo_sources(
                c_files, h_files, analyses, baselines, dep_graph
            )
            written_rust = self._write_project_files(cargo_dir, generated_proj)
            summary.rust_files = written_rust

            # Stage 3: Compile Cargo crate with bounded repair
            self._emit(3, 5, "Building Cargo project...")
            max_attempts = 1 + self.settings.max_compile_retries
            compilation: Optional[CompilationResult] = None
            prev_err_sig: Optional[str] = None
            for attempt in range(1, max_attempts + 1):
                compilation = self.compiler.compile_cargo(
                    cargo_project_dir=cargo_dir,
                    crate_name=crate_name,
                    workdir=workdir,
                    attempt=attempt,
                )
                if compilation.compiled:
                    break
                if all(e.type in ("toolchain_error", "io_error", "cargo_config_error") for e in compilation.errors):
                    break
                err_sig = "; ".join(e.message for e in compilation.errors[:2])
                if prev_err_sig is not None and err_sig == prev_err_sig:
                    break
                prev_err_sig = err_sig
                if attempt < max_attempts:
                    generated_proj = self._fix_cargo_errors(
                        cargo_dir=cargo_dir,
                        c_files=c_files,
                        h_files=h_files,
                        compilation=compilation,
                    )
                    written_rust = self._write_project_files(cargo_dir, generated_proj)
                    summary.rust_files = written_rust

            summary.compilation = compilation
            summary.rust_line_count = sum(
                len(rf.read_text(encoding="utf-8", errors="replace").splitlines())
                for rf in summary.rust_files
                if rf.exists()
            )

            # Stage 4: Multi-file GCC compilation & differential testing
            self._emit(4, 5, "Running multi-file differential tests...")
            c_bin, c_err, c_time = self.tester.compile_c_project(
                c_files=c_files,
                include_dirs=include_dirs,
                workdir=workdir,
                binary_name=f"{crate_name}_c",
            )
            rust_bin = Path(compilation.binary_path) if compilation and compilation.binary_path else None
            entry_c = next((f for f in c_files if "main(" in f.read_text(encoding="utf-8", errors="replace")), c_files[0])
            entry_analysis = next((a for a in analyses if a.file == entry_c.name), analyses[0])

            if c_bin is None or rust_bin is None or not rust_bin.exists():
                limitations = []
                if c_bin is None:
                    limitations.append(f"C project compilation failed: {c_err}")
                if rust_bin is None:
                    limitations.append("Rust Cargo binary unavailable.")
                test_suite = TestSuiteResult(
                    c_compiled=c_bin is not None,
                    c_compile_error=c_err,
                    c_compile_time_seconds=c_time,
                    rust_compiled=rust_bin is not None,
                    testing_limitations=limitations,
                )
            else:
                cases = self.tester.generate_test_cases(entry_c, entry_analysis)
                results = []
                passed = 0
                failed = 0
                for tc in cases:
                    c_out = self.execution_manager.run_command([str(c_bin), *tc.args], workdir, tc.stdin_data)
                    r_out = self.execution_manager.run_command([str(rust_bin), *tc.args], workdir, tc.stdin_data)
                    tc_res = self.tester._compare_outcomes(tc, c_out, r_out)
                    results.append(tc_res)
                    if tc_res.behaviourally_equivalent:
                        passed += 1
                    else:
                        failed += 1
                test_suite = TestSuiteResult(
                    c_compiled=True,
                    c_compile_time_seconds=c_time,
                    rust_compiled=True,
                    total_tests=len(results),
                    passed_tests=passed,
                    failed_tests=failed,
                    categories_covered=sorted({r.test_case.category for r in results if r.test_case.category}),
                    results=results,
                )

                # Bounded 1-attempt behavioural self-repair for multi-file Cargo projects
                if failed > 0 and self.settings.max_compile_retries > 0:
                    diffs = [
                        f"[{r.test_case.name}] " + "; ".join(r.differences)
                        for r in results
                        if not r.behaviourally_equivalent
                    ]
                    generated_proj = self._fix_cargo_behaviour(
                        cargo_dir=cargo_dir,
                        c_files=c_files,
                        h_files=h_files,
                        unresolved_differences=diffs,
                    )
                    written_rust = self._write_project_files(cargo_dir, generated_proj)
                    summary.rust_files = written_rust
                    summary.rust_line_count = sum(
                        len(rf.read_text(encoding="utf-8", errors="replace").splitlines())
                        for rf in summary.rust_files
                        if rf.exists()
                    )
                    re_comp = self.compiler.compile_cargo(
                        cargo_project_dir=cargo_dir,
                        crate_name=crate_name,
                        workdir=workdir,
                        attempt=compilation.attempt + 1 if compilation else 2,
                    )
                    if re_comp.compiled and re_comp.binary_path:
                        compilation = re_comp
                        summary.compilation = re_comp
                        rust_bin = Path(re_comp.binary_path)
                        re_results = []
                        re_passed = 0
                        re_failed = 0
                        for tc in cases:
                            c_out = self.execution_manager.run_command([str(c_bin), *tc.args], workdir, tc.stdin_data)
                            r_out = self.execution_manager.run_command([str(rust_bin), *tc.args], workdir, tc.stdin_data)
                            tc_res = self.tester._compare_outcomes(tc, c_out, r_out)
                            re_results.append(tc_res)
                            if tc_res.behaviourally_equivalent:
                                re_passed += 1
                            else:
                                re_failed += 1
                        test_suite = TestSuiteResult(
                            c_compiled=True,
                            c_compile_time_seconds=c_time,
                            rust_compiled=True,
                            total_tests=len(re_results),
                            passed_tests=re_passed,
                            failed_tests=re_failed,
                            results=re_results,
                        )
            summary.test_suite = test_suite

            # Stage 5: Verification & Report
            self._emit(5, 5, "Verifying project migration & generating report...")
            combined_rust = "\n".join(
                rf.read_text(encoding="utf-8", errors="replace") for rf in summary.rust_files if rf.exists()
            )
            summary.unsafe_blocks_count = len(re.findall(r"\bunsafe\b", combined_rust))
            if compilation and compilation.compiled:
                summary.clippy_warnings = self.compiler.run_clippy(cargo_dir, workdir)
                local_crate = workdir / crate_name
                if local_crate.exists():
                    ct_out = self.execution_manager.run_command(
                        cmd=[self.settings.cargo_path, "test"], cwd=local_crate, timeout_seconds=60
                    )
                    if ct_out.executed:
                        summary.cargo_test_passed = ct_out.exit_code == 0

            assert compilation is not None
            project_analysis = self._aggregate_project_analysis(resolved_dir, analyses)
            verification = self.verifier.verify(
                analysis=project_analysis,
                plan=MigrationPlan(migration_strategy="Multi-file Cargo crate"),
                generated=GeneratedRustCode(rust_code=combined_rust, unsafe_used=generated_proj.unsafe_used),
                compilation=compilation,
                test_suite=test_suite,
            )
            summary.verification = verification
            if verification.status == VerificationStatus.VERIFIED and verification.final_verdict == "VERIFIED":
                summary.project_status = "VERIFIED"
            elif verification.final_verdict == "BLOCKED":
                summary.project_status = "BLOCKED"
            elif compilation.compiled and test_suite.passed_tests > 0 and test_suite.failed_tests == 0:
                summary.project_status = "TESTING_PASSED"
            elif compilation.compiled:
                summary.project_status = "COMPILATION_PASSED"
            elif summary.rust_files:
                summary.project_status = "PARTIALLY_MIGRATED"
            else:
                summary.project_status = "MIGRATION_FAILED"
            self._write_project_reports(summary)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Project migration failed for %s: %s", crate_name, exc)
            summary.error_message = str(exc)
        finally:
            self.execution_manager.cleanup_workspace(workdir)

        return summary

    def _generate_cargo_sources(
        self,
        c_files: list[Path],
        h_files: list[Path],
        analyses: list[CAnalysisReport],
        baselines: dict[str, str],
        dep_graph: Optional[ProjectDependencyGraph] = None,
    ) -> GeneratedCargoProject:
        sources_blob = "\n\n".join(
            f"=== {f.name} ===\n```c\n{f.read_text(encoding='utf-8', errors='replace')}\n```"
            for f in h_files + c_files
        )
        baselines_blob = "\n\n".join(
            f"=== {name} (native libclang baseline) ===\n```rust\n{code}\n```"
            for name, code in baselines.items()
        )
        dep_blob = (
            f"\n\nProject Dependency Graph:\n{dep_graph.model_dump_json(indent=2)}"
            if dep_graph
            else ""
        )
        prompt = (
            "Migrate this multi-file C project into a clean, idiomatic, safe Rust Cargo crate.\n"
            "Requirements:\n"
            "1. Create `src/main.rs` as the binary entry point and separate `src/<module>.rs` files "
            "for each library `.c` file (declaring `mod <module>;` in `src/main.rs` and making shared "
            "structs/functions `pub`). Follow `module_order` and `cross_file_calls` in the dependency graph.\n"
            "2. Handle any global/extern variables safely (prefer `const` or passed state/Atomic over `static mut`).\n"
            "3. Use ONLY the Rust standard library (`std`) — do NOT add external crate dependencies.\n"
            "4. Preserve exact stdout/stderr, whitespace, exit codes, and `VecDeque` whitespace-tokenized "
            "`scanf` input handling.\n"
            "5. Avoid `unsafe` unless strictly necessary.\n"
            "6. Format all Rust files cleanly across multiple lines.\n\n"
            f"C Project Files:\n{sources_blob}\n\n"
            f"Native AST Baselines:\n{baselines_blob}"
            f"{dep_blob}"
        )
        return self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedCargoProject,
            system_instruction="You are an expert Rust systems architect migrating multi-file C projects into Cargo crates.",
        )

    def _fix_cargo_errors(
        self,
        cargo_dir: Path,
        c_files: list[Path],
        h_files: list[Path],
        compilation: CompilationResult,
    ) -> GeneratedCargoProject:
        current_rust = "\n\n".join(
            f"=== {p.relative_to(cargo_dir)} ===\n```rust\n{p.read_text(encoding='utf-8', errors='replace')}\n```"
            for p in sorted((cargo_dir / "src").rglob("*.rs"))
        )
        c_blob = "\n\n".join(
            f"=== {f.name} ===\n```c\n{f.read_text(encoding='utf-8', errors='replace')}\n```"
            for f in h_files + c_files
        )
        prompt = (
            "The multi-file Cargo project failed to compile. Fix all compiler errors across "
            "`src/main.rs` and module files while preserving exact C behavioral equivalence.\n\n"
            f"Compiler Errors:\n{compilation.model_dump_json(indent=2)}\n\n"
            f"Current Rust Files:\n{current_rust}\n\n"
            f"Original C Project:\n{c_blob}"
        )
        return self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedCargoProject,
            system_instruction="You are an expert Rust compiler troubleshooter.",
        )

    def _fix_cargo_behaviour(
        self,
        cargo_dir: Path,
        c_files: list[Path],
        h_files: list[Path],
        unresolved_differences: list[str],
    ) -> GeneratedCargoProject:
        current_rust = "\n\n".join(
            f"=== {p.relative_to(cargo_dir)} ===\n```rust\n{p.read_text(encoding='utf-8', errors='replace')}\n```"
            for p in sorted((cargo_dir / "src").rglob("*.rs"))
        )
        c_blob = "\n\n".join(
            f"=== {f.name} ===\n```c\n{f.read_text(encoding='utf-8', errors='replace')}\n```"
            for f in h_files + c_files
        )
        diff_text = "\n".join(f"- {d}" for d in unresolved_differences)
        prompt = (
            "The multi-file Cargo project compiled, but differential testing against the C binary "
            "found behavioral/output mismatches. Fix the Rust files so stdout, stderr, and exit codes "
            "match the C program exactly.\n\n"
            f"Observed Mismatches:\n{diff_text}\n\n"
            f"Current Rust Files:\n{current_rust}\n\n"
            f"Original C Project:\n{c_blob}"
        )
        return self.llm_client.generate_structured(
            prompt=prompt,
            response_schema=GeneratedCargoProject,
            system_instruction="You are an expert Rust systems programmer fixing differential test mismatches.",
        )

    def _write_project_files(self, cargo_dir: Path, proj: GeneratedCargoProject) -> list[Path]:
        written: list[Path] = []
        for rf in proj.files:
            rel = Path(rf.relative_path.lstrip("/\\"))
            if rel.name.lower() == "cargo.toml" or rel.suffix.lower() != ".rs":
                continue
            if not rel.parts or rel.parts[0] != "src":
                rel = Path("src") / rel.name
            target = (cargo_dir / rel).resolve()
            if cargo_dir.resolve() not in target.parents:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            MigrationAgent._write_clean_code(target, rf.content)
            written.append(target)
        return written

    def _write_project_reports(self, summary: ProjectMigrationSummary) -> None:
        self.settings.reports_dir.mkdir(parents=True, exist_ok=True)
        json_path = self.settings.reports_dir / f"{summary.project_name}_project_report.json"
        md_path = self.settings.reports_dir / f"{summary.project_name}_project_report.md"

        payload = {
            "project_name": summary.project_name,
            "project_status": summary.project_status,
            "c_files": [f.name for f in summary.c_files],
            "h_files": [f.name for f in summary.h_files],
            "rust_files": [str(f.relative_to(summary.cargo_dir)) for f in summary.rust_files],
            "c_line_count": summary.c_line_count,
            "rust_line_count": summary.rust_line_count,
            "total_functions_analyzed": summary.total_functions_analyzed,
            "pointer_operations_count": summary.pointer_operations_count,
            "dynamic_allocations_count": summary.dynamic_allocations_count,
            "memory_issues_detected": summary.memory_issues_detected,
            "unsafe_blocks_count": summary.unsafe_blocks_count,
            "cargo_test_passed": summary.cargo_test_passed,
            "clippy_warnings": summary.clippy_warnings,
            "unsupported_constructs": summary.unsupported_constructs,
            "dependency_graph": summary.dependency_graph.model_dump() if summary.dependency_graph else None,
            "compilation": summary.compilation.model_dump() if summary.compilation else None,
            "testing": summary.test_suite.model_dump() if summary.test_suite else None,
            "verification": summary.verification.model_dump() if summary.verification else None,
        }
        json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        ver = summary.verification.status.value if summary.verification else "FAILED"
        passed = summary.test_suite.passed_tests if summary.test_suite else 0
        total = summary.test_suite.total_tests if summary.test_suite else 0
        md_lines = [
            f"# MULTI-FILE MIGRATION SUMMARY: `{summary.project_name}`",
            "",
            f"- **Project Status:** `{summary.project_status}`",
            f"- **C Files ({len(summary.c_files)} files, {summary.c_line_count} lines):** {', '.join(f.name for f in summary.c_files)}",
            f"- **Header Files ({len(summary.h_files)}):** {', '.join(f.name for f in summary.h_files) or 'None'}",
            f"- **Functions Analyzed:** {summary.total_functions_analyzed}",
            f"- **Pointer Operations / Dynamic Allocations / Memory Issues:** {summary.pointer_operations_count} / {summary.dynamic_allocations_count} / {summary.memory_issues_detected}",
            f"- **Cargo Crate:** `{summary.cargo_dir}` ({len(summary.rust_files)} Rust files, {summary.rust_line_count} lines, {summary.unsafe_blocks_count} `unsafe` occurrences)",
            f"- **Compilation:** {'SUCCESS' if summary.compilation and summary.compilation.compiled else 'FAILED'}",
            f"- **Tests:** {passed}/{total} PASSED (Cargo test: {summary.cargo_test_passed})",
            f"- **Verification:** `{ver}`",
            f"- **Unsupported Constructs:** {', '.join(summary.unsupported_constructs) or 'None'}",
        ]
        if summary.dependency_graph:
            dg = summary.dependency_graph
            md_lines.extend([
                "",
                "## Project Dependency Analysis",
                f"- **Topological Module Order:** {' -> '.join(dg.module_order) or 'None'}",
                f"- **Global Variables:** {', '.join(dg.global_variables) or 'None'}",
                f"- **Circular Dependencies:** {len(dg.circular_dependencies)}",
            ])
            if dg.cross_file_calls:
                md_lines.append("- **Cross-File Calls:**")
                for caller, targets in dg.cross_file_calls.items():
                    md_lines.append(f"  - `{caller}`: {', '.join(targets)}")
        md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        summary.report_json_path = json_path
        summary.report_md_path = md_path
