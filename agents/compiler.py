"""Rust Compilation Agent (Agent 5): Compiles generated Rust code and parses diagnostics."""

from __future__ import annotations

import json
import logging
import os
import re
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
        cargo_path: str = "cargo",
    ) -> None:
        self.execution_manager = execution_manager
        self.rustc_path = rustc_path
        self.cargo_path = cargo_path
        self._env_cache: Optional[dict[str, str]] = None

    def detect_environment(self) -> dict[str, str]:
        """Detect rustc version and target host architecture once per CompilerAgent."""
        if self._env_cache is not None:
            return self._env_cache
        outcome = self.execution_manager.run_command(
            cmd=[self.rustc_path, "--version", "--verbose"],
            cwd=Path.cwd(),
            timeout_seconds=10,
        )
        info: dict[str, str] = {}
        if outcome.executed and outcome.exit_code == 0:
            lines = [ln.strip() for ln in outcome.stdout.splitlines() if ln.strip()]
            if lines:
                info["rustc_version"] = lines[0]
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    info[k.strip()] = v.strip()
        self._env_cache = info
        return info

    @staticmethod
    def validate_cargo_toml(cargo_project_dir: Path) -> list[str]:
        """Validate Cargo.toml structure, edition, and dependency specifications."""
        cargo_toml = cargo_project_dir / "Cargo.toml"
        if not cargo_toml.exists():
            return ["Missing Cargo.toml"]
        text = cargo_toml.read_text(encoding="utf-8", errors="replace")
        issues: list[str] = []
        if "[package]" not in text:
            issues.append("Cargo.toml missing `[package]` section.")
        if not re.search(r'(?m)^name\s*=\s*"[^"]+"', text):
            issues.append("Cargo.toml missing `name` field.")
        if not re.search(r'(?m)^edition\s*=\s*"20(18|21|24)"', text):
            issues.append("Cargo.toml missing valid Rust `edition` (2018/2021/2024).")
        if "[dependencies]" in text:
            dep_section = text.split("[dependencies]", 1)[1].split("[", 1)[0]
            for raw_ln in dep_section.splitlines():
                ln = raw_ln.strip()
                if not ln or ln.startswith("#"):
                    continue
                if "=" not in ln:
                    issues.append(f"Invalid dependency entry in Cargo.toml: `{ln}`")
        return issues

    def compile_cargo(
        self,
        cargo_project_dir: Path,
        crate_name: str,
        workdir: Path,
        attempt: int = 1,
    ) -> CompilationResult:
        """Compile a multi-file Cargo project in workdir using `cargo build --message-format=json`."""
        if not (cargo_project_dir / "Cargo.toml").exists():
            return CompilationResult(
                compiled=False,
                errors=[CompilerError(type="io_error", message="Missing Cargo.toml")],
                attempt=attempt,
            )

        local_crate = workdir / crate_name
        if local_crate.exists():
            # Preserve target/ for incremental compilation while refreshing Cargo.toml and src/
            shutil.copy2(cargo_project_dir / "Cargo.toml", local_crate / "Cargo.toml")
            if (local_crate / "src").exists():
                shutil.rmtree(local_crate / "src", ignore_errors=True)
            if (cargo_project_dir / "src").exists():
                shutil.copytree(cargo_project_dir / "src", local_crate / "src")
        else:
            shutil.copytree(cargo_project_dir, local_crate)

        cmd = [self.cargo_path, "build", "--message-format=json"]
        t0 = time.perf_counter()
        outcome = self.execution_manager.run_command(cmd=cmd, cwd=local_crate, timeout_seconds=60)
        elapsed = round(time.perf_counter() - t0, 4)

        if not outcome.executed and outcome.error_message:
            return CompilationResult(
                compiled=False,
                errors=[CompilerError(type="toolchain_error", message=outcome.error_message)],
                raw_stderr=outcome.stderr,
                attempt=attempt,
                compile_time_seconds=None,
            )

        errors, warnings = self._parse_cargo_json(outcome.stdout)
        if not errors:
            extra_err, extra_warn = self._parse_rustc_json(outcome.stderr)
            errors.extend(extra_err)
            warnings.extend(extra_warn)

        ext = ".exe" if os.name == "nt" else ""
        binary_path = local_crate / "target" / "debug" / f"{crate_name}{ext}"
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

    def run_clippy(self, cargo_project_dir: Path, workdir: Path) -> list[str]:
        """Run `cargo clippy --message-format=json` when available to surface idiomatic Rust lints."""
        if not (cargo_project_dir / "Cargo.toml").exists():
            return []
        local_crate = workdir / f"{cargo_project_dir.name}_clippy"
        if local_crate.exists():
            shutil.rmtree(local_crate, ignore_errors=True)
        shutil.copytree(cargo_project_dir, local_crate)
        outcome = self.execution_manager.run_command(
            cmd=[self.cargo_path, "clippy", "--message-format=json", "--", "-W", "clippy::all"],
            cwd=local_crate,
            timeout_seconds=60,
        )
        if not outcome.executed:
            return []
        _, warnings = self._parse_cargo_json(outcome.stdout)
        return warnings

    def _parse_cargo_json(self, stdout: str) -> tuple[list[CompilerError], list[str]]:
        """Extract compiler-message diagnostics from `cargo build --message-format=json`."""
        errors: list[CompilerError] = []
        warnings: list[str] = []
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                outer = json.loads(line)
            except json.JSONDecodeError:
                continue
            if outer.get("reason") != "compiler-message":
                continue
            msg_obj = outer.get("message") or {}
            level = msg_obj.get("level")
            message = msg_obj.get("message", "")
            code_obj = msg_obj.get("code")
            code = code_obj.get("code") if isinstance(code_obj, dict) else None
            spans = msg_obj.get("spans") or []
            p_file = spans[0].get("file_name") if spans and isinstance(spans[0], dict) else None
            p_line = spans[0].get("line_start") if spans and isinstance(spans[0], dict) else None
            p_col = spans[0].get("column_start") if spans and isinstance(spans[0], dict) else None
            if level == "error":
                children = msg_obj.get("children") or []
                err_type, exp_t, found_t, cause, fix = self._analyze_error_details(message, code, spans)
                suggestion = self._extract_compiler_suggestion(spans, children)
                origin = self._determine_origin(err_type, message, p_file)
                is_primary = self._is_primary_error(message)
                errors.append(
                    CompilerError(
                        type=err_type,
                        code=code,
                        message=message,
                        file=p_file,
                        line=p_line,
                        column=p_col,
                        expected_type=exp_t,
                        found_type=found_t,
                        root_cause=cause,
                        suggested_fix=fix,
                        is_primary=is_primary,  # type: ignore[arg-type]
                        origin=origin,  # type: ignore[arg-type]
                        compiler_suggestion=suggestion,
                    )
                )
            elif level == "warning" and message:
                warnings.append(message)
        return errors, warnings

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
                compile_time_seconds=None,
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

    def run_clippy(self, cargo_project_dir: Path, workdir: Path) -> list[str]:
        """Run `cargo clippy --message-format=json` when available to surface idiomatic Rust lints."""
        if not (cargo_project_dir / "Cargo.toml").exists():
            return []
        local_crate = workdir / f"{cargo_project_dir.name}_clippy"
        if local_crate.exists():
            shutil.rmtree(local_crate, ignore_errors=True)
        shutil.copytree(cargo_project_dir, local_crate)
        outcome = self.execution_manager.run_command(
            cmd=[self.cargo_path, "clippy", "--message-format=json", "--", "-W", "clippy::all"],
            cwd=local_crate,
            timeout_seconds=60,
        )
        if not outcome.executed:
            return []
        _, warnings = self._parse_cargo_json(outcome.stdout)
        return warnings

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
            primary_file = None
            primary_line = None
            primary_col = None
            if spans and isinstance(spans[0], dict):
                primary_file = spans[0].get("file_name")
                primary_line = spans[0].get("line_start")
                primary_col = spans[0].get("column_start")

            if level == "error":
                children = payload.get("children") or []
                err_type, exp_t, found_t, cause, fix = self._analyze_error_details(message, code, spans)
                suggestion = self._extract_compiler_suggestion(spans, children)
                origin = self._determine_origin(err_type, message, primary_file)
                is_primary = self._is_primary_error(message)
                errors.append(
                    CompilerError(
                        type=err_type,
                        code=code,
                        message=message,
                        file=primary_file,
                        line=primary_line,
                        column=primary_col,
                        expected_type=exp_t,
                        found_type=found_t,
                        root_cause=cause,
                        suggested_fix=fix,
                        is_primary=is_primary,  # type: ignore[arg-type]
                        origin=origin,  # type: ignore[arg-type]
                        compiler_suggestion=suggestion,
                    )
                )
            elif level == "warning" and message:
                warnings.append(message)

        return errors, warnings

    @classmethod
    def _analyze_error_details(
        cls, message: str, code: Optional[str], spans: list
    ) -> tuple[str, Optional[str], Optional[str], str, str]:
        """Extract expected/found types, root cause, and suggested fix from rustc JSON diagnostics."""
        err_type = cls._classify_error(message, code)
        expected_type: Optional[str] = None
        found_type: Optional[str] = None

        text_pool = [message] + [
            str(sp.get("label", "")) for sp in spans if isinstance(sp, dict) and sp.get("label")
        ]
        for txt in text_pool:
            m = re.search(r"expected\s+`([^`]+)`\s*,\s*found\s+`([^`]+)`", txt)
            if m:
                expected_type, found_type = m.group(1), m.group(2)
                break

        cause_map = {
            "type_error": (
                f"Type mismatch between `{expected_type or 'target'}` and `{found_type or 'expression'}`.",
                "Add an explicit conversion (`as`, `try_into()`, `.cast()`, or `.parse()`) or align the variable/return type.",
            ),
            "missing_dependency": (
                "Unresolved symbol, module path, or missing `use` import / crate dependency.",
                "Import the required `std::...` path with `use` or add the crate to Cargo.toml.",
            ),
            "ownership_error": (
                "Value was moved before a subsequent use.",
                "Borrow by reference (`&T`/`&mut T`) instead of moving ownership, or clone if an independent copy is needed.",
            ),
            "borrowing_error": (
                "Conflicting mutable/immutable borrows overlap in scope.",
                "End the previous borrow before taking a new mutable/immutable borrow.",
            ),
            "lifetime_error": (
                "Reference outlives the data it borrows (e.g., returning reference to a local variable) or lacks lifetime annotations.",
                "Return an owned value (`T` or `Box<T>`) instead of a local reference, or add explicit `<'a>` lifetimes.",
            ),
            "syntax_error": (
                "Rust syntax or delimiter mismatch.",
                "Fix syntax tokens, semicolons, or braces near the reported line/column.",
            ),
            "trait_error": (
                "Required trait bound or method is not implemented for the target type.",
                "Implement or derive the required trait, or convert to a type that satisfies the bound.",
            ),
            "unsafe_error": (
                "Operation requires an `unsafe` block or safe abstraction.",
                "Prefer safe Rust references/slices over raw pointers; only use `unsafe` with a `// SAFETY:` invariant when required by C semantics.",
            ),
            "ffi_abi_error": (
                "FFI/ABI attribute or extern calling-convention mismatch.",
                "Ensure `#[repr(C)]` and `extern \"C\"` are applied only to valid C-ABI structs/unions/enums/functions.",
            ),
            "platform_error": (
                "Platform-specific API or target_os configuration mismatch.",
                "Replace OS-specific calls with portable `std` abstractions or guard with `#[cfg(target_os = ...)]`.",
            ),
            "cargo_config_error": (
                "Cargo.toml manifest or build configuration error.",
                "Fix Cargo.toml package/edition/dependency configuration rather than editing generated Rust logic.",
            ),
        }
        cause, fix = cause_map.get(err_type, (message, "Review compiler diagnostic and align types/lifetimes."))
        return err_type, expected_type, found_type, cause, fix

    @staticmethod
    def _extract_compiler_suggestion(spans: list, children: list) -> Optional[str]:
        parts: list[str] = []
        for sp in spans:
            if isinstance(sp, dict) and sp.get("suggested_replacement"):
                parts.append(f"replace with `{sp['suggested_replacement']}`")
        for ch in children:
            if isinstance(ch, dict) and ch.get("level") in ("help", "note") and ch.get("message"):
                parts.append(str(ch["message"]))
        return "; ".join(parts) if parts else None

    @staticmethod
    def _determine_origin(err_type: str, message: str, file_name: Optional[str]) -> str:
        if err_type == "toolchain_error":
            return "toolchain"
        if err_type == "cargo_config_error" or (file_name and file_name.endswith("Cargo.toml")):
            return "configuration"
        if err_type == "missing_dependency" and ("crate" in message.lower() or "package" in message.lower()):
            return "dependency"
        return "generated_code"

    @staticmethod
    def _is_primary_error(message: str) -> bool:
        msg = message.lower()
        if msg.startswith("aborting due to "):
            return False
        return True

    @staticmethod
    def _classify_error(message: str, code: Optional[str]) -> str:
        msg = message.lower()
        if "linker" in msg and "not found" in msg:
            return "toolchain_error"
        if "failed to parse manifest" in msg or "no matching package named" in msg or "cargo.toml" in msg:
            return "cargo_config_error"
        if "is unsafe and requires unsafe" in msg or "dereference of raw pointer is unsafe" in msg or code == "E0133":
            return "unsafe_error"
        if "repr(" in msg or "extern" in msg and "abi" in msg or code in {"E0451", "E0517"}:
            return "ffi_abi_error"
        if "target_os" in msg or ("could not find" in msg and ("windows" in msg or "unix" in msg)):
            return "platform_error"
        if "the trait bound" in msg or "is not implemented for" in msg or "no method named" in msg or code in {"E0277", "E0599"}:
            return "trait_error"
        if (
            "lifetime" in msg
            or "does not live long enough" in msg
            or "cannot return reference to local variable" in msg
            or code in {"E0106", "E0515", "E0597", "E0716"}
        ):
            return "lifetime_error"
        if "mismatched types" in msg or ("expected" in msg and "found" in msg) or code == "E0308":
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
