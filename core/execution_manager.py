"""Sandboxed subprocess execution manager for untrusted C and Rust binaries."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from models.test_models import ExecutionOutcome

logger = logging.getLogger(__name__)


class ExecutionSecurityError(ValueError):
    """Raised when a path or command violates execution safety rules."""


class ExecutionManager:
    """Executes predefined compiler and binary commands in isolated temporary workspaces."""

    def __init__(
        self,
        workspace_root: Path,
        timeout_seconds: int = 10,
        max_memory_mb: int = 256,
    ) -> None:
        self.workspace_root = workspace_root.resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self.timeout_seconds = timeout_seconds
        self.max_memory_mb = max_memory_mb

    def create_isolated_workspace(self, prefix: str = "mig_") -> Path:
        """Create a dedicated temporary directory under workspace_root."""
        safe_prefix = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in prefix)
        return Path(tempfile.mkdtemp(prefix=safe_prefix, dir=str(self.workspace_root)))

    def cleanup_workspace(self, workdir: Path) -> None:
        """Safely remove a temporary workspace directory."""
        resolved = workdir.resolve()
        if self.workspace_root not in resolved.parents:
            raise ExecutionSecurityError(f"Refusing to delete path outside workspace: {resolved}")
        shutil.rmtree(resolved, ignore_errors=True)

    def validate_path_within(self, target: Path, allowed_root: Path) -> Path:
        """Ensure target path resolves inside allowed_root."""
        resolved_target = target.resolve()
        resolved_root = allowed_root.resolve()
        if resolved_target != resolved_root and resolved_root not in resolved_target.parents:
            raise ExecutionSecurityError(
                f"Path '{resolved_target}' escapes allowed root '{resolved_root}'."
            )
        return resolved_target

    def run_command(
        self,
        cmd: list[str],
        cwd: Path,
        stdin_data: str = "",
        timeout_seconds: Optional[int] = None,
    ) -> ExecutionOutcome:
        """Run a predefined command template (no shell=True) with timeout and restricted env."""
        timeout = timeout_seconds or self.timeout_seconds
        validated_cwd = self.validate_path_within(cwd, self.workspace_root)

        # Minimal environment to avoid leaking secrets (e.g., GEMINI_API_KEY) to compiled binaries
        safe_env = {
            key: os.environ[key]
            for key in (
                "PATH",
                "SYSTEMROOT",
                "WINDIR",
                "TEMP",
                "TMP",
                "HOME",
                "USERPROFILE",
                "RUSTUP_HOME",
                "CARGO_HOME",
            )
            if key in os.environ
        }

        preexec_fn = None
        if os.name == "posix":
            exe_name = Path(cmd[0]).name.lower()
            is_compiler = exe_name in ("rustc", "cargo", "gcc", "clang", "rustfmt")
            mem_limit = max(self.max_memory_mb, 2048) if is_compiler else self.max_memory_mb
            preexec_fn = self._posix_resource_limiter(mem_limit, timeout)

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(validated_cwd),
                input=stdin_data,
                text=True,
                capture_output=True,
                timeout=timeout,
                env=safe_env,
                shell=False,
                preexec_fn=preexec_fn,
            )
            return ExecutionOutcome(
                executed=True,
                stdout=proc.stdout,
                stderr=proc.stderr,
                exit_code=proc.returncode,
            )
        except subprocess.TimeoutExpired as exc:
            logger.warning("Command timed out after %ds: %s", timeout, cmd[0])
            return ExecutionOutcome(
                executed=False,
                stdout=(exc.stdout or "") if isinstance(exc.stdout, str) else "",
                stderr=(exc.stderr or "") if isinstance(exc.stderr, str) else "",
                exit_code=None,
                timed_out=True,
                error_message=f"Execution timed out after {timeout}s",
            )
        except FileNotFoundError:
            return ExecutionOutcome(
                executed=False,
                error_message=f"Executable not found: {cmd[0]}",
            )
        except Exception as exc:  # noqa: BLE001
            return ExecutionOutcome(
                executed=False,
                error_message=f"Execution error: {exc}",
            )

    @staticmethod
    def _posix_resource_limiter(max_memory_mb: int, timeout_seconds: int):  # type: ignore[no-untyped-def]
        def _limit() -> None:
            import resource  # noqa: PLC0415

            mem_bytes = max_memory_mb * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
            resource.setrlimit(resource.RLIMIT_CPU, (timeout_seconds, timeout_seconds))

        return _limit
