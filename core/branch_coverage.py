"""AST-based C branch extraction and runtime branch-coverage measurement."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import Optional

from clang import cindex

from core.execution_manager import ExecutionManager
from models.test_models import BranchCoverageReport, BranchInfo, TestCase

logger = logging.getLogger(__name__)


class BranchCoverageAnalyzer:
    """Extracts C conditional/loop branches via libclang and measures runtime coverage."""

    def __init__(self, clang_args: Optional[list[str]] = None) -> None:
        self.clang_args = clang_args or ["-std=c11"]

    def extract_branches(self, c_file_path: Path) -> tuple[list[BranchInfo], list[tuple[int, str]]]:
        """Return (branches, probe_insertions) where each insertion is (byte_offset, branch_id)."""
        resolved = c_file_path.resolve()
        index = cindex.Index.create()
        tu = index.parse(
            str(resolved),
            args=self.clang_args,
            options=cindex.TranslationUnit.PARSE_DETAILED_PROCESSING_RECORD,
        )

        branches: list[BranchInfo] = []
        insertions: list[tuple[int, str]] = []
        counter = 0

        def next_id(file_name: str, line: int) -> str:
            nonlocal counter
            counter += 1
            return f"{file_name}:{line}#b{counter}"

        def body_probe_offset(stmt_node: cindex.Cursor) -> Optional[int]:
            if stmt_node.kind == cindex.CursorKind.COMPOUND_STMT:
                for tok in stmt_node.get_tokens():
                    if tok.spelling == "{":
                        return tok.extent.end.offset
            return None

        def visit(node: cindex.Cursor, is_else_if: bool = False) -> None:
            if node.location.file and Path(node.location.file.name).resolve() != resolved:
                return

            kind = node.kind
            line = node.location.line if node.location else 0

            if kind == cindex.CursorKind.IF_STMT:
                children = list(node.get_children())
                if len(children) >= 2:
                    cond_toks = " ".join(t.spelling for t in children[0].get_tokens())[:40]
                    b_kind = "else_if" if is_else_if else "if"
                    bid = next_id(resolved.name, line)
                    branches.append(
                        BranchInfo(
                            branch_id=bid,
                            file=resolved.name,
                            line=line,
                            kind=b_kind,
                            description=f"{b_kind} ({cond_toks}) branch",
                        )
                    )
                    off = body_probe_offset(children[1])
                    if off is not None:
                        insertions.append((off, f' __c2rs_hit("{bid}");'))

                    if len(children) >= 3:
                        else_node = children[2]
                        if else_node.kind == cindex.CursorKind.IF_STMT:
                            visit(else_node, is_else_if=True)
                        else:
                            else_line = else_node.location.line if else_node.location else line
                            ebid = next_id(resolved.name, else_line)
                            branches.append(
                                BranchInfo(
                                    branch_id=ebid,
                                    file=resolved.name,
                                    line=else_line,
                                    kind="else",
                                    description="else branch",
                                )
                            )
                            eoff = body_probe_offset(else_node)
                            if eoff is not None:
                                insertions.append((
                                    eoff,
                                    f' __c2rs_hit("{ebid}");'
                                ))
                    else:
                        # An if without an else has an implicit false edge.
                        # A synthetic else is safe unless the then-branch is
                        # itself an if-statement (which could change dangling-else
                        # binding).
                        if children[1].kind != cindex.CursorKind.IF_STMT:
                            fbid = next_id(resolved.name, line)
                            branches.append(
                                BranchInfo(
                                    branch_id=fbid,
                                    file=resolved.name,
                                    line=line,
                                    kind="if_false",
                                    description=f"false path of if ({cond_toks})",
                                )
                            )
                            insertions.append((
                                children[1].extent.end.offset,
                                f' else {{ __c2rs_hit("{fbid}"); }}'
                            ))

                    visit(children[1])
                    if len(children) >= 3 and children[2].kind != cindex.CursorKind.IF_STMT:
                        visit(children[2])
                    return

            elif kind in (cindex.CursorKind.CASE_STMT, cindex.CursorKind.DEFAULT_STMT):
                c_kids = list(node.get_children())
                if kind == cindex.CursorKind.CASE_STMT and c_kids:
                    lbl = " ".join(t.spelling for t in c_kids[0].get_tokens())[:30]
                    b_kind = "switch_case"
                    desc = f"case {lbl} branch"
                else:
                    b_kind = "switch_default"
                    desc = "default branch"
                bid = next_id(resolved.name, line)
                branches.append(
                    BranchInfo(
                        branch_id=bid,
                        file=resolved.name,
                        line=line,
                        kind=b_kind,
                        description=desc,
                    )
                )
                for tok in node.get_tokens():
                    if tok.spelling == ":":
                        # Only probe if the statement immediately following ':' is not another case/default
                        next_is_case = (
                            (kind == cindex.CursorKind.CASE_STMT and len(c_kids) > 1 and c_kids[1].kind in (cindex.CursorKind.CASE_STMT, cindex.CursorKind.DEFAULT_STMT))
                            or (kind == cindex.CursorKind.DEFAULT_STMT and len(c_kids) > 0 and c_kids[0].kind in (cindex.CursorKind.CASE_STMT, cindex.CursorKind.DEFAULT_STMT))
                        )
                        if not next_is_case:
                            insertions.append((
                                tok.extent.end.offset,
                                f' __c2rs_hit("{bid}");'
                            ))
                        break

            elif kind in (
                cindex.CursorKind.FOR_STMT,
                cindex.CursorKind.WHILE_STMT,
                cindex.CursorKind.DO_STMT,
            ):
                bid = next_id(resolved.name, line)
                branches.append(
                    BranchInfo(
                        branch_id=bid,
                        file=resolved.name,
                        line=line,
                        kind="loop_entry",
                        description="loop body entry",
                    )
                )
                children = list(node.get_children())
                if children:
                    off = body_probe_offset(children[-1])
                    if off is not None:
                        insertions.append((off, f' __c2rs_hit("{bid}");'))

            for child in node.get_children():
                visit(child)

        visit(tu.cursor)
        return branches, insertions

    def measure_coverage(
        self,
        c_file_path: Path,
        test_cases: list[TestCase],
        execution_manager: ExecutionManager,
        workdir: Path,
        gcc_path: str = "gcc",
    ) -> BranchCoverageReport:
        """Compile an instrumented copy in workdir, run test_cases, and compute branch coverage."""
        branches, insertions = self.extract_branches(c_file_path)
        if not branches:
            return BranchCoverageReport()

        cov_dir = workdir / "cov_probe"
        cov_dir.mkdir(parents=True, exist_ok=True)
        trace_file = (cov_dir / "c2rs_trace.log").resolve()

        raw_bytes = c_file_path.read_bytes()
        # Apply insertions in reverse byte-offset order so offsets stay valid
        buf = bytearray(raw_bytes)
        for offset, snippet in sorted(
            insertions,
            key=lambda x: x[0],
            reverse=True
        ):
            buf[offset:offset] = snippet.encode("utf-8")

        helper_header = (
            "#include <stdio.h>\n"
            f'static void __c2rs_hit(const char *id) {{ '
            f'FILE *f = fopen("{str(trace_file).replace(chr(92), "/")}", "a"); '
            f'if (f) {{ fprintf(f, "%s\\n", id); fclose(f); }} }}\n'
        ).encode("utf-8")

        inst_c = cov_dir / f"inst_{c_file_path.name}"
        inst_c.write_bytes(helper_header + bytes(buf))

        ext = ".exe" if os.name == "nt" else ""
        inst_bin = cov_dir / f"inst_bin{ext}"
        comp = execution_manager.run_command(
            cmd=[gcc_path, str(inst_c), "-o", str(inst_bin)],
            cwd=cov_dir,
            timeout_seconds=20,
        )
        if not (comp.executed and comp.exit_code == 0 and inst_bin.exists()):
            # Fallback: return extracted branch inventory without claiming execution
            return BranchCoverageReport(
                total_branches=len(branches),
                executed_branches=0,
                uncovered_branches=len(branches),
                coverage_percent=0.0,
                branches=branches,
                uncovered_details=[f"{b.file}:{b.line} - {b.description}" for b in branches],
            )

        for tc in test_cases:
            execution_manager.run_command(
                cmd=[str(inst_bin), *tc.args],
                cwd=cov_dir,
                stdin_data=tc.stdin_data,
            )

        executed_ids: set[str] = set()
        if trace_file.exists():
            for line in trace_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.strip():
                    executed_ids.add(line.strip())

        # If an `if` without `else` was NOT entered on at least one run, mark its `if_false` branch hit
        # when total_tests > executed count for that if, or keep conservative direct hit tracking
        uncovered = [b for b in branches if b.branch_id not in executed_ids]
        total = len(branches)
        executed_count = total - len(uncovered)
        pct = round((executed_count / total) * 100.0, 1) if total > 0 else 0.0

        return BranchCoverageReport(
            total_branches=total,
            executed_branches=executed_count,
            uncovered_branches=len(uncovered),
            coverage_percent=pct,
            branches=branches,
            executed_branch_ids=sorted(executed_ids),
            uncovered_details=[f"{b.file}:{b.line} - {b.description}" for b in uncovered],
        )
