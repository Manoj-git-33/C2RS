"""Hybrid C2Rust transpiler wrapper (supports native Linux/macOS and Windows WSL2 bridge)."""

from __future__ import annotations

import logging
import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class C2RustResult:
    """Result from running C2Rust baseline transpilation."""

    success: bool
    rust_code: Optional[str] = None
    unsafe_count: int = 0
    elapsed_seconds: float = 0.0
    error_message: Optional[str] = None


class C2RustTranspiler:
    """Invokes the C2Rust transpiler binary directly or via Windows WSL2."""

    def __init__(
        self,
        c2rust_path: str,
        use_wsl: bool = True,
        timeout_seconds: int = 30,
    ) -> None:
        self.c2rust_path = c2rust_path
        self.use_wsl = use_wsl and (os.name == "nt")
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def to_wsl_path(win_path: str | Path) -> str:
        """Convert a Windows path (e.g. C:\\foo\\bar) into a WSL /mnt/c/foo/bar path."""
        raw = str(win_path).strip()
        match = re.match(r"^([A-Za-z]):[\\/](.*)$", raw)
        if match:
            drive = match.group(1).lower()
            rest = match.group(2).replace("\\", "/")
            return f"/mnt/{drive}/{rest}"
        return raw.replace("\\", "/")

    @staticmethod
    def count_unsafe(rust_code: str) -> int:
        """Count occurrences of the `unsafe` keyword in generated Rust code."""
        return len(re.findall(r"\bunsafe\b", rust_code))

    def transpile(self, c_file_path: Path, workdir: Path) -> C2RustResult:
        """Transpile c_file_path inside an isolated workdir and return C2RustResult."""
        t0 = time.perf_counter()
        c_file = c_file_path.resolve()
        if not c_file.exists():
            return C2RustResult(
                success=False,
                error_message=f"C source file not found: {c_file}",
            )

        transpile_dir = (workdir / "c2rust_baseline").resolve()
        transpile_dir.mkdir(parents=True, exist_ok=True)
        local_c = transpile_dir / c_file.name
        shutil.copy2(c_file, local_c)

        try:
            if self.use_wsl:
                wsl_bin = self.to_wsl_path(self.c2rust_path)
                wsl_dir = self.to_wsl_path(transpile_dir)
                bash_cmd = (
                    f"cd {shlex.quote(wsl_dir)} && "
                    f"{shlex.quote(wsl_bin)} transpile {shlex.quote(local_c.name)}"
                )
                cmd = ["wsl", "-e", "bash", "-lc", bash_cmd]
            else:
                cmd = [self.c2rust_path, "transpile", str(local_c)]

            proc = subprocess.run(
                cmd,
                cwd=str(transpile_dir),
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                shell=False,
            )
            elapsed = round(time.perf_counter() - t0, 4)

            baseline_rs = transpile_dir / f"{c_file.stem}.rs"
            if proc.returncode != 0 or not baseline_rs.exists():
                err = (proc.stderr or proc.stdout or f"c2rust exited with code {proc.returncode}").strip()
                logger.warning("C2Rust baseline transpilation failed: %s", err)
                return C2RustResult(
                    success=False,
                    elapsed_seconds=elapsed,
                    error_message=err,
                )

            rust_code = baseline_rs.read_text(encoding="utf-8", errors="replace")
            unsafe_count = self.count_unsafe(rust_code)
            logger.info(
                "C2Rust baseline transpilation succeeded in %.4fs (%d unsafe occurrences)",
                elapsed,
                unsafe_count,
            )
            return C2RustResult(
                success=True,
                rust_code=rust_code,
                unsafe_count=unsafe_count,
                elapsed_seconds=elapsed,
            )
        except FileNotFoundError:
            elapsed = round(time.perf_counter() - t0, 4)
            return C2RustResult(
                success=False,
                elapsed_seconds=elapsed,
                error_message="WSL or c2rust executable not found.",
            )
        except subprocess.TimeoutExpired:
            elapsed = round(time.perf_counter() - t0, 4)
            return C2RustResult(
                success=False,
                elapsed_seconds=elapsed,
                error_message=f"C2Rust transpilation timed out after {self.timeout_seconds}s.",
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.perf_counter() - t0, 4)
            return C2RustResult(
                success=False,
                elapsed_seconds=elapsed,
                error_message=f"C2Rust error: {exc}",
            )
