
"""C2RS environment preflight checks.

Checks the native tools required before starting migration.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from config.settings import Settings

def find_executable(command: str) -> str | None:
    """Resolve an executable from PATH or an explicitly configured path."""
    if not command:
        return None

    resolved = shutil.which(command)
    if resolved:
        return resolved

    candidate = Path(command).expanduser()
    if candidate.is_file():
        return str(candidate.resolve())

    return None

def run_environment_check(
    settings: Settings,
    require_cargo: bool = False,
) -> bool:
    """Print the environment report and return True if required tools exist."""

    print("\n" + "=" * 55)
    print("             C2RS ENVIRONMENT CHECK")
    print("=" * 55)

    missing: list[str] = []

    def report(name: str, available: bool, detail: str = "",
               required: bool = True) -> None:
        status = "AVAILABLE" if available else (
            "MISSING" if required else "OPTIONAL / NOT FOUND"
        )

        print(f"{name:<16}: {status}")

        if detail:
            print(f"{'':16}  {detail}")

        if required and not available:
            missing.append(name)

    # Python: the current process is already running Python.
    report("Python", True, sys.version.split()[0])

    # Native compiler tools.
    for name, command, required in [
        ("GCC", settings.gcc_path, True),
        ("Rustc", settings.rustc_path, True),
        ("Cargo", settings.cargo_path, require_cargo),
        ("Clang CLI", settings.clang_path, False),
    ]:
        path = find_executable(command)
        report(
            name,
            path is not None,
            path or f"Configured command: {command}",
            required,
        )

    # Check the Python LibClang binding AND whether its native library loads.
    libclang_ok = False
    libclang_detail = ""

    try:
        from clang import cindex

        cindex.Index.create()
        libclang_ok = True
        libclang_detail = "Python binding and native LibClang loaded"
    except Exception as exc:
        libclang_detail = f"{type(exc).__name__}: {exc}"

    report(
        "LibClang",
        libclang_ok,
        libclang_detail,
        required=True,
    )

    print("-" * 55)

    if missing:
        print("Migration       : BLOCKED")
        print("Missing tools   : " + ", ".join(missing))
        print("Reason          : Required toolchain dependencies unavailable.")
        print("=" * 55 + "\n")
        return False

    print("Migration       : READY")
    print("Reason          : All required environment checks passed.")
    print("=" * 55 + "\n")

    return True