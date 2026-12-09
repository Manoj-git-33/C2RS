"""Rust Compilation Agent (Agent 5): Compiles generated Rust code and parses diagnostics."""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Optional

from core.execution_manager import ExecutionManager
from models.migration_models import CompilationResult, CompilerError

logger = logging.getLogger(__name__)


class CompilerAgent:
    """Compiles Rust source files in an isolated workspace using rustc."""

    def __init__(
        self,
        execution_manager: ExecutionManager,
        rustc_path: str = "rustc",
    ) -> None:
        self.execution_manager = execution_manager
        self.rustc_path = rustc_path

    def compile(
        self,
        rust_source_path: Path,
        workdir: Path,
        attempt: int = 1,
    ) -> CompilationResult:
        """Compile rust_source_path into workdir and return structured CompilationResult."""
        if not rust_source_path.exists():
            return CompilationResult(
                compiled=False,
                errors=[CompilerError(type="io_error", message=f"Missing file: {rust_source_path}")],
                attempt=attempt,
            )

        local_src = workdir / rust_source_path.name
        shutil.copy2(rust_source_path, local_src)

        ext = ".exe" if os.name == "nt" else ""
        binary_path = workdir / f"{rust_source_path.stem}_rust{ext}"

        cmd = [
            self.rustc_path,
            "--edition",
            "2021",
            "--error-format=json",
            str(local_src),
            "-o",
            str(binary_path),
        ]

        t0 = time.perf_counter()
        outcome = self.execution_manager.run_command(cmd=cmd, cwd=workdir, timeout_seconds=30)
        elapsed = round(time.perf_counter() - t0, 4)

        if not outcome.executed and outcome.error_message:
            return CompilationResult(
                compiled=False,
                errors=[CompilerError(type="toolchain_error", message=outcome.error_message)],
                raw_stderr=outcome.stderr,
                attempt=attempt,
                compile_time_seconds=elapsed,
            )

        errors, warnings = self._parse_rustc_json(outcome.stderr)
        compiled = outcome.exit_code == 0 and binary_path.exists()

        if not compiled and not errors and outcome.stderr.strip():
            errors.append(CompilerError(type="compile_error", message=outcome.stderr.strip()))

        return CompilationResult(
            compiled=compiled,
            binary_path=str(binary_path) if compiled else None,
            errors=errors,
            warnings=warnings,
            raw_stderr=outcome.stderr,
            attempt=attempt,
            compile_time_seconds=elapsed,
        )

    def _parse_rustc_json(self, stderr: str) -> tuple[list[CompilerError], list[str]]:
        """Parse newline-delimited JSON diagnostics emitted by rustc --error-format=json."""
        errors: list[CompilerError] = []
        warnings: list[str] = []

        for line in stderr.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue

            level = payload.get("level")
            message = payload.get("message", "")
            code_obj: Optional[dict] = payload.get("code")
            code = code_obj.get("code") if isinstance(code_obj, dict) else None

            spans = payload.get("spans") or []
            primary_line = None
            primary_col = None
            if spans and isinstance(spans[0], dict):
                primary_line = spans[0].get("line_start")
                primary_col = spans[0].get("column_start")

            if level == "error":
                err_type = self._classify_error(message, code)
                errors.append(
                    CompilerError(
                        type=err_type,
                        code=code,
                        message=message,
                        line=primary_line,
                        column=primary_col,
                    )
                )
            elif level == "warning" and message:
                warnings.append(message)

        return errors, warnings

    @staticmethod
    def _classify_error(message: str, code: Optional[str]) -> str:
        msg = message.lower()
        if "linker" in msg and "not found" in msg:
            return "toolchain_error"
        if "mismatched types" in msg or code == "E0308":
            return "type_error"
        if "borrow" in msg or "borrowed" in msg or code in {"E0499", "E0502", "E0505", "E0506"}:
            return "borrowing_error"
        if "moved" in msg or "ownership" in msg or code in {"E0382", "E0507"}:
            return "ownership_error"
        if "unresolved import" in msg or "cannot find" in msg or code in {"E0432", "E0433", "E0425"}:
            return "missing_dependency"
        if "expected" in msg or "syntax" in msg:
            return "syntax_error"
        return "compile_error"
