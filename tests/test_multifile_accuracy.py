"""Targeted accuracy tests for Multi-file Project Migration (Stage 11)."""

import json
from pathlib import Path

from core.clang_parser import ClangParser
from core.project_dependency_analyzer import ProjectDependencyAnalyzer
from core.project_migrator import ProjectMigrator


def test_discover_project_files_excludes_build_artifacts_and_reads_build_config(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "include").mkdir()
    (tmp_path / "build").mkdir()
    (tmp_path / "target").mkdir()
    (tmp_path / "CMakeFiles").mkdir()

    (tmp_path / "include" / "api.h").write_text("int api_fn(int x);\n", encoding="utf-8")
    (tmp_path / "src" / "main.c").write_text('#include "api.h"\nint main(void) { return api_fn(1); }\n', encoding="utf-8")
    (tmp_path / "build" / "ignored.c").write_text("int bad(void) { return 0; }\n", encoding="utf-8")
    (tmp_path / "target" / "ignored2.h").write_text("int bad2;\n", encoding="utf-8")
    (tmp_path / "CMakeFiles" / "CompilerIdC.c").write_text("int main(){return 0;}\n", encoding="utf-8")

    (tmp_path / "Makefile").write_text(
        "CFLAGS = -std=c11 -Iinclude -DENABLE_FAST=1\n"
        "LDFLAGS = -lm -lpthread\n",
        encoding="utf-8",
    )

    c_files, h_files = ProjectMigrator.discover_project_files(tmp_path)
    assert [f.name for f in c_files] == ["main.c"]
    assert [f.name for f in h_files] == ["api.h"]

    bcfg = ProjectMigrator.discover_build_config(tmp_path)
    assert "Makefile" in bcfg["build_files"]
    assert any("include" in d for d in bcfg["include_dirs"])
    assert "ENABLE_FAST=1" in bcfg["defines"]
    assert "m" in bcfg["external_libs"] and "pthread" in bcfg["external_libs"]
    assert "-std=c11" in bcfg["compiler_flags"]


def test_dependency_analyzer_records_external_libs_and_build_metadata(tmp_path: Path) -> None:
    h_file = tmp_path / "lib.h"
    h_file.write_text("int work(int x);\n", encoding="utf-8")
    c1 = tmp_path / "lib.c"
    c1.write_text('#include "lib.h"\n#include <pthread.h>\nint work(int x) { return x + 1; }\n', encoding="utf-8")
    c2 = tmp_path / "main.c"
    c2.write_text('#include "lib.h"\nint main(void) { return work(1); }\n', encoding="utf-8")

    parser = ClangParser(clang_args=["-std=c11", f"-I{tmp_path}"])
    analyses = [parser.parse_file(c1), parser.parse_file(c2)]
    graph = ProjectDependencyAnalyzer().analyze(
        c_files=[c1, c2],
        h_files=[h_file],
        analyses=analyses,
        build_config={
            "build_files": ["Makefile"],
            "compiler_flags": ["-std=c11"],
            "defines": ["USE_THREADS=1"],
            "external_libs": ["pthread"],
        },
    )
    assert "pthread.h" in graph.external_libraries or "pthread" in graph.external_libraries
    assert "USE_THREADS=1" in graph.defines
    assert "Makefile" in graph.build_files
    assert any("pthread" in u for u in graph.unsupported_dependencies)


def test_aggregate_project_analysis_combines_all_c_files(tmp_path: Path) -> None:
    c1 = tmp_path / "lib.c"
    c1.write_text(
        "void *malloc(unsigned long s);\n"
        "int lib_helper(int n) {\n"
        "    int *p = (int*)malloc(4);\n"
        "    return p != 0 ? n : 0;\n"
        "}\n",
        encoding="utf-8",
    )
    c2 = tmp_path / "main.c"
    c2.write_text("int lib_helper(int n);\nint main(void) { return lib_helper(1); }\n", encoding="utf-8")

    parser = ClangParser()
    analyses = [parser.parse_file(c1), parser.parse_file(c2)]
    agg = ProjectMigrator._aggregate_project_analysis(tmp_path, analyses)
    assert "lib_helper" in agg.functions
    assert "main" in agg.functions
    assert agg.dynamic_memory is True
    assert len(agg.ub_report.findings) >= 1
