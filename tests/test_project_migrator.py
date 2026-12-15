"""Unit tests for multi-file C-to-Cargo ProjectMigrator."""

import json
from pathlib import Path
from typing import Optional, Type, TypeVar

from pydantic import BaseModel

from agents.compiler import CompilerAgent
from config.settings import Settings
from core.clang_parser import ClangParser
from core.execution_manager import ExecutionManager
from core.llm_client import LLMClient
from core.project_dependency_analyzer import ProjectDependencyAnalyzer
from core.project_migrator import GeneratedCargoProject, ProjectMigrator, RustProjectFile
from core.providers.base_provider import LLMProvider, LLMResponse
from models.test_models import TestCase
from agents.tester import GeneratedTestCases

T = TypeVar("T", bound=BaseModel)
BASE_DIR = Path(__file__).resolve().parent.parent


class MockProjectLLMProvider(LLMProvider):
    """Deterministic mock LLM returning a valid multi-file Cargo crate for examples/multi_file."""

    def generate(
        self,
        prompt: str,
        response_schema: Optional[Type[T]] = None,
        system_instruction: Optional[str] = None,
        temperature: float = 0.1,
    ) -> LLMResponse:
        if response_schema is GeneratedCargoProject:
            proj = GeneratedCargoProject(
                files=[
                    RustProjectFile(
                        relative_path="src/math_utils.rs",
                        content=(
                            "pub struct MathResult { pub sum: i32, pub product: i32 }\n"
                            "pub fn compute_pair(a: i32, b: i32) -> MathResult {\n"
                            "    MathResult { sum: a + b, product: a * b }\n"
                            "}\n"
                            "pub fn safe_divide(a: i32, b: i32) -> Option<i32> {\n"
                            "    if b == 0 { None } else { Some(a / b) }\n"
                            "}\n"
                        ),
                    ),
                    RustProjectFile(
                        relative_path="src/main.rs",
                        content=(
                            "mod math_utils;\n"
                            "use std::io::Read;\n"
                            "fn main() {\n"
                            "    let mut buf = String::new();\n"
                            "    let _ = std::io::stdin().read_to_string(&mut buf);\n"
                            "    let nums: Vec<i32> = buf.split_whitespace().filter_map(|s| s.parse().ok()).collect();\n"
                            "    if nums.len() < 2 {\n"
                            "        println!(\"Invalid input\");\n"
                            "        std::process::exit(1);\n"
                            "    }\n"
                            "    let res = math_utils::compute_pair(nums[0], nums[1]);\n"
                            "    println!(\"Sum = {}\", res.sum);\n"
                            "    println!(\"Product = {}\", res.product);\n"
                            "    match math_utils::safe_divide(nums[0], nums[1]) {\n"
                            "        Some(q) => println!(\"Division = {}\", q),\n"
                            "        None => println!(\"Division not possible\"),\n"
                            "    }\n"
                            "}\n"
                        ),
                    ),
                ],
                unsafe_used=False,
            )
            return LLMResponse(text=proj.model_dump_json(), parsed=proj, model="mock")

        if response_schema is GeneratedTestCases:
            cases = GeneratedTestCases(
                test_cases=[
                    TestCase(name="normal", category="normal", stdin_data="10 2\n"),
                    TestCase(name="zero_div", category="boundary", stdin_data="10 0\n"),
                    TestCase(name="invalid", category="invalid", stdin_data="abc\n"),
                ]
            )
            return LLMResponse(text=cases.model_dump_json(), parsed=cases, model="mock")

        return LLMResponse(text="{}", model="mock")


def test_discover_project_files_and_sanitize() -> None:
    c_files, h_files = ProjectMigrator.discover_project_files(BASE_DIR / "examples" / "multi_file")
    assert [f.name for f in c_files] == ["main.c", "math_utils.c"]
    assert [f.name for f in h_files] == ["math_utils.h"]
    assert ProjectMigrator.sanitize_crate_name("multi-file") == "multi_file"


def test_cargo_json_parser(tmp_path: Path) -> None:
    compiler = CompilerAgent(ExecutionManager(tmp_path))
    sample = json.dumps({
        "reason": "compiler-message",
        "message": {
            "level": "error",
            "message": "mismatched types",
            "code": {"code": "E0308"},
            "spans": [{"line_start": 5, "column_start": 3}],
        },
    })
    errors, warnings = compiler._parse_cargo_json(sample)
    assert len(errors) == 1
    assert errors[0].type == "type_error"
    assert warnings == []


def test_project_migrator_writes_cargo_structure(tmp_path: Path) -> None:
    settings = Settings(
        output_dir=tmp_path / "output",
        workspace_dir=tmp_path / "workspace",
        reports_dir=tmp_path / "reports",
        cargo_path="nonexistent_cargo_bin",
        gcc_path="nonexistent_gcc_bin",
    )
    llm = LLMClient(provider=MockProjectLLMProvider())
    migrator = ProjectMigrator(settings=settings, llm_client=llm)
    summary = migrator.migrate_project(BASE_DIR / "examples" / "multi_file")

    assert (summary.cargo_dir / "Cargo.toml").exists()
    assert (summary.cargo_dir / "src" / "main.rs").exists()
    assert (summary.cargo_dir / "src" / "math_utils.rs").exists()
    assert summary.report_md_path is not None and summary.report_md_path.exists()
    assert summary.report_json_path is not None and summary.report_json_path.exists()
    assert summary.dependency_graph is not None
    assert "compute_pair -> math_utils.c" in summary.dependency_graph.cross_file_calls.get("main.c", [])


def test_project_dependency_analyzer_globals_and_cycles(tmp_path: Path) -> None:
    (tmp_path / "a.h").write_text('#include "b.h"\nextern int g_count;\nvoid fn_a(void);\n', encoding="utf-8")
    (tmp_path / "b.h").write_text('#include "a.h"\nvoid fn_b(void);\n', encoding="utf-8")
    (tmp_path / "a.c").write_text('#include "a.h"\nint g_count = 0;\nvoid fn_a(void) { fn_b(); }\n', encoding="utf-8")
    (tmp_path / "b.c").write_text('#include "b.h"\nvoid fn_b(void) {}\n', encoding="utf-8")
    (tmp_path / "main.c").write_text('#include "a.h"\nint main() { fn_a(); return 0; }\n', encoding="utf-8")

    c_files, h_files = ProjectMigrator.discover_project_files(tmp_path)
    parser = ClangParser(clang_args=["-std=c11", f"-I{tmp_path}"])
    analyses = [parser.parse_file(c) for c in c_files]
    graph = ProjectDependencyAnalyzer().analyze(c_files, h_files, analyses)

    assert "g_count" in graph.global_variables
    assert graph.function_definitions["fn_a"] == "a.c"
    assert graph.function_definitions["fn_b"] == "b.c"
    assert "fn_b -> b.c" in graph.cross_file_calls["a.c"]
    assert "fn_a -> a.c" in graph.cross_file_calls["main.c"]
    # Circular #include between a.h and b.h detected
    assert len(graph.circular_dependencies) >= 1
    # Topological order puts b.c before a.c and a.c before main.c
    assert graph.module_order.index("b.c") < graph.module_order.index("a.c")
    assert graph.module_order.index("a.c") < graph.module_order.index("main.c")


def test_nested_c_project_compile_and_duplicate_decl_detection(tmp_path: Path) -> None:
    proj = tmp_path / "nested_proj"
    (proj / "utils").mkdir(parents=True)
    (proj / "utils" / "helper.h").write_text("int add_one(int x);\n", encoding="utf-8")
    (proj / "utils" / "helper.c").write_text('#include "helper.h"\nint add_one(int x) { return x + 1; }\n', encoding="utf-8")
    (proj / "conflict.h").write_text("double add_one(double x);\n", encoding="utf-8")
    (proj / "main.c").write_text('#include "utils/helper.h"\nint main() { return add_one(4) - 5; }\n', encoding="utf-8")

    c_files, h_files = ProjectMigrator.discover_project_files(proj)
    assert len(c_files) == 2 and len(h_files) == 2

    include_dirs = [proj] + sorted({h.parent for h in h_files if h.parent != proj})
    parser = ClangParser(clang_args=["-std=c11", *(f"-I{d}" for d in include_dirs)])
    analyses = [parser.parse_file(c) for c in c_files]
    graph = ProjectDependencyAnalyzer().analyze(c_files, h_files, analyses)
    assert any("add_one" in d for d in graph.duplicate_declarations)

    # Verify nested compile_c_project preserves utils/helper.h path and compiles cleanly with GCC if available
    from agents.tester import TesterAgent
    tester = TesterAgent(execution_manager=ExecutionManager(tmp_path))
    workdir = tester.execution_manager.create_isolated_workspace("nested_")
    c_bin, _, _ = tester.compile_c_project(c_files=c_files, include_dirs=include_dirs, workdir=workdir)
    if c_bin is not None:
        out = tester.execution_manager.run_command([str(c_bin)], cwd=workdir)
        assert out.exit_code == 0
