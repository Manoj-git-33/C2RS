"""Hybrid C2Rust transpiler wrapper (supports native Linux/macOS and Windows WSL2 bridge)."""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class C2RustResult:
    """Result from running C2Rust or native baseline transpilation."""

    success: bool
    rust_code: Optional[str] = None
    unsafe_count: int = 0
    elapsed_seconds: float = 0.0
    error_message: Optional[str] = None
    engine_used: str = "c2rust"
    failure_stage: Optional[str] = None
    c2rust_version: Optional[str] = None
    clang_version: Optional[str] = None
    compilation_config: dict[str, Any] = field(default_factory=dict)
    generated_files: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unsupported_constructs: list[str] = field(default_factory=list)
    missing_dependencies: list[str] = field(default_factory=list)
    unresolved_symbols: list[str] = field(default_factory=list)
    preserved_functions: list[str] = field(default_factory=list)
    preserved_structs: list[str] = field(default_factory=list)
    preserved_enums: list[str] = field(default_factory=list)
    fallback_used: bool = False
    original_c2rust_error: Optional[str] = None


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

    @staticmethod
    def validate_rust_baseline(
        rust_code: str,
        expected_functions: Optional[list[str]] = None,
        expected_structs: Optional[list[str]] = None,
        expected_enums: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Validate that generated Rust baseline is non-empty and preserves key C symbols."""
        if not rust_code or not rust_code.strip():
            return {
                "valid": False,
                "unsafe_count": 0,
                "missing_functions": list(expected_functions or []),
                "missing_structs": list(expected_structs or []),
                "missing_enums": list(expected_enums or []),
                "preserved_functions": [],
                "preserved_structs": [],
                "preserved_enums": [],
            }

        fn_matches = set(re.findall(r"\bfn\s+([A-Za-z_][A-Za-z0-9_]*)\b", rust_code))
        struct_matches = set(re.findall(r"\bstruct\s+([A-Za-z_][A-Za-z0-9_]*)\b", rust_code))
        enum_matches = set(re.findall(r"\benum\s+([A-Za-z_][A-Za-z0-9_]*)\b", rust_code))

        exp_fns = expected_functions or []
        exp_structs = expected_structs or []
        exp_enums = expected_enums or []

        missing_fns = [f for f in exp_fns if f not in fn_matches]
        missing_structs = [s for s in exp_structs if s not in struct_matches]
        missing_enums = [e for e in exp_enums if e not in enum_matches]

        return {
            "valid": len(missing_fns) == 0 and len(missing_structs) == 0 and len(missing_enums) == 0,
            "unsafe_count": C2RustTranspiler.count_unsafe(rust_code),
            "missing_functions": missing_fns,
            "missing_structs": missing_structs,
            "missing_enums": missing_enums,
            "preserved_functions": sorted(fn_matches),
            "preserved_structs": sorted(struct_matches),
            "preserved_enums": sorted(enum_matches),
        }

    @staticmethod
    def apply_fallback_metadata(c2rust_res: C2RustResult, fallback_res: C2RustResult) -> C2RustResult:
        """Preserve original C2Rust failure metadata on a fallback NativeClangTranspiler result."""
        return replace(
            fallback_res,
            fallback_used=True,
            original_c2rust_error=c2rust_res.error_message,
        )

    @classmethod
    def prepare_transpile_inputs(
        cls,
        c_files: list[Path],
        workdir: Path,
        include_dirs: Optional[list[Path]] = None,
        defines: Optional[list[str]] = None,
        c_standard: str = "c11",
        extra_flags: Optional[list[str]] = None,
        use_wsl: bool = False,
    ) -> tuple[Path, Path, list[str]]:
        """Copy C sources & local headers into an isolated dir and emit compile_commands.json."""
        transpile_dir = (workdir / "c2rust_baseline").resolve()
        transpile_dir.mkdir(parents=True, exist_ok=True)

        search_dirs: list[Path] = []
        for cf in c_files:
            p = cf.resolve().parent
            if p not in search_dirs:
                search_dirs.append(p)
        for inc in include_dirs or []:
            p = inc.resolve()
            if p.exists() and p not in search_dirs:
                search_dirs.append(p)

        # Copy local .h files from search_dirs so relative #include "..." resolves cleanly
        available_headers: set[str] = set()
        for sdir in search_dirs:
            for h_file in sdir.glob("*.h"):
                shutil.copy2(h_file, transpile_dir / h_file.name)
                available_headers.add(h_file.name)

        missing_deps: list[str] = []
        commands: list[dict[str, Any]] = []
        dir_str = cls.to_wsl_path(transpile_dir) if use_wsl else str(transpile_dir)

        flags = [f"-std={c_standard}", "-I."]
        for d in defines or []:
            flags.append(f"-D{d}")
        for f in extra_flags or []:
            flags.append(f)

        for cf in c_files:
            src = cf.resolve()
            dst = transpile_dir / src.name
            shutil.copy2(src, dst)
            text = src.read_text(encoding="utf-8", errors="replace")
            for inc in re.findall(r'^\s*#\s*include\s*"([^"]+)"', text, re.MULTILINE):
                inc_name = Path(inc).name
                if inc_name not in available_headers and not (transpile_dir / inc_name).exists():
                    if inc not in missing_deps:
                        missing_deps.append(inc)
            commands.append({
                "directory": dir_str,
                "arguments": ["clang", *flags, "-c", src.name],
                "file": src.name,
            })

        cc_path = transpile_dir / "compile_commands.json"
        cc_path.write_text(json.dumps(commands, indent=2), encoding="utf-8")
        return transpile_dir, cc_path, missing_deps

    def _probe_c2rust_version(self) -> Optional[str]:
        try:
            cmd = (
                ["wsl", "-e", "bash", "-lc", f"{shlex.quote(self.to_wsl_path(self.c2rust_path))} --version"]
                if self.use_wsl
                else [self.c2rust_path, "--version"]
            )
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5, shell=False)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip().splitlines()[0]
        except Exception:  # noqa: BLE001
            pass
        return None

    def transpile(
        self,
        c_file_path: Path,
        workdir: Path,
        include_dirs: Optional[list[Path]] = None,
        defines: Optional[list[str]] = None,
        c_standard: str = "c11",
        extra_flags: Optional[list[str]] = None,
        expected_functions: Optional[list[str]] = None,
    ) -> C2RustResult:
        """Transpile c_file_path inside an isolated workdir and return validated C2RustResult."""
        t0 = time.perf_counter()
        c_file = c_file_path.resolve()
        config = {
            "c_standard": c_standard,
            "include_dirs": [str(d) for d in (include_dirs or [])],
            "defines": list(defines or []),
            "extra_flags": list(extra_flags or []),
            "use_wsl": self.use_wsl,
        }
        if not c_file.exists():
            return C2RustResult(
                success=False,
                engine_used="c2rust",
                failure_stage="input_preparation",
                compilation_config=config,
                error_message=f"C source file not found: {c_file}",
            )

        transpile_dir, cc_path, missing_deps = self.prepare_transpile_inputs(
            c_files=[c_file],
            workdir=workdir,
            include_dirs=include_dirs,
            defines=defines,
            c_standard=c_standard,
            extra_flags=extra_flags,
            use_wsl=self.use_wsl,
        )
        local_c = transpile_dir / c_file.name
        c2_ver = self._probe_c2rust_version()

        try:
            clang_args = [f"-std={c_standard}", "-I."] + [f"-D{d}" for d in (defines or [])] + list(extra_flags or [])
            if self.use_wsl:
                wsl_bin = self.to_wsl_path(self.c2rust_path)
                wsl_dir = self.to_wsl_path(transpile_dir)
                quoted_args = " ".join(shlex.quote(a) for a in clang_args)
                bash_cmd = (
                    f"cd {shlex.quote(wsl_dir)} && "
                    f"{shlex.quote(wsl_bin)} transpile {shlex.quote(local_c.name)} -- {quoted_args}"
                )
                cmd = ["wsl", "-e", "bash", "-lc", bash_cmd]
            else:
                cmd = [self.c2rust_path, "transpile", str(local_c), "--", *clang_args]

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
                    engine_used="c2rust",
                    failure_stage="transpilation",
                    c2rust_version=c2_ver,
                    compilation_config=config,
                    missing_dependencies=missing_deps,
                )

            rust_code = baseline_rs.read_text(encoding="utf-8", errors="replace")
            val = self.validate_rust_baseline(rust_code, expected_functions=expected_functions)
            if not val["valid"] or not rust_code.strip():
                return C2RustResult(
                    success=False,
                    rust_code=rust_code,
                    unsafe_count=val["unsafe_count"],
                    elapsed_seconds=elapsed,
                    error_message=f"Generated Rust baseline failed validation: missing functions {val['missing_functions']}",
                    engine_used="c2rust",
                    failure_stage="output_validation",
                    c2rust_version=c2_ver,
                    compilation_config=config,
                    generated_files=[str(baseline_rs)],
                    missing_dependencies=missing_deps,
                    unresolved_symbols=val["missing_functions"],
                )

            logger.info(
                "C2Rust baseline transpilation succeeded in %.4fs (%d unsafe occurrences)",
                elapsed,
                val["unsafe_count"],
            )
            return C2RustResult(
                success=True,
                rust_code=rust_code,
                unsafe_count=val["unsafe_count"],
                elapsed_seconds=elapsed,
                engine_used="c2rust",
                c2rust_version=c2_ver,
                compilation_config=config,
                generated_files=[str(baseline_rs)],
                missing_dependencies=missing_deps,
                preserved_functions=val["preserved_functions"],
                preserved_structs=val["preserved_structs"],
                preserved_enums=val["preserved_enums"],
            )
        except FileNotFoundError:
            elapsed = round(time.perf_counter() - t0, 4)
            return C2RustResult(
                success=False,
                elapsed_seconds=elapsed,
                error_message="WSL or c2rust executable not found.",
                engine_used="c2rust",
                failure_stage="execution",
                c2rust_version=c2_ver,
                compilation_config=config,
                missing_dependencies=missing_deps,
            )
        except subprocess.TimeoutExpired:
            elapsed = round(time.perf_counter() - t0, 4)
            return C2RustResult(
                success=False,
                elapsed_seconds=elapsed,
                error_message=f"C2Rust transpilation timed out after {self.timeout_seconds}s.",
                engine_used="c2rust",
                failure_stage="execution",
                c2rust_version=c2_ver,
                compilation_config=config,
                missing_dependencies=missing_deps,
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.perf_counter() - t0, 4)
            return C2RustResult(
                success=False,
                elapsed_seconds=elapsed,
                error_message=f"C2Rust error: {exc}",
                engine_used="c2rust",
                failure_stage="execution",
                c2rust_version=c2_ver,
                compilation_config=config,
                missing_dependencies=missing_deps,
            )
