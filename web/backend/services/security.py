"""Security helpers: file/ZIP validation, path traversal prevention, and log sanitization."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

MAX_SINGLE_FILE_BYTES = 2 * 1024 * 1024   # 2 MB
MAX_ZIP_BYTES = 10 * 1024 * 1024          # 10 MB
MAX_ZIP_UNCOMPRESSED_BYTES = 25 * 1024 * 1024
MAX_ZIP_FILES = 200
ALLOWED_PROJECT_EXTENSIONS = {".c", ".h"}


def sanitize_log_text(text: str) -> str:
    """Strip potential API keys or bearer tokens before returning logs to the UI."""
    text = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED_API_KEY]", text)
    text = re.sub(r"Bearer\s+[0-9A-Za-z._\-]{10,}", "Bearer [REDACTED]", text)
    return text


def validate_single_c_upload(filename: str, content: bytes) -> None:
    if not filename or Path(filename).suffix.lower() != ".c":
        raise ValueError("Only `.c` source files are allowed for single-file migration.")
    if len(content) == 0:
        raise ValueError("Uploaded C file is empty.")
    if len(content) > MAX_SINGLE_FILE_BYTES:
        raise ValueError(f"File exceeds {MAX_SINGLE_FILE_BYTES // (1024 * 1024)} MB limit.")


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> list[Path]:
    """Safely extract a C project ZIP archive, preventing Zip Slip and zip bombs."""
    if zip_path.stat().st_size > MAX_ZIP_BYTES:
        raise ValueError(f"ZIP archive exceeds {MAX_ZIP_BYTES // (1024 * 1024)} MB limit.")

    extracted: list[Path] = []
    total_uncompressed = 0
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_FILES:
            raise ValueError(f"ZIP archive contains too many entries ({len(infos)} > {MAX_ZIP_FILES}).")

        for info in infos:
            if info.is_dir():
                continue
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError(f"Unsafe ZIP entry path rejected: {info.filename}")

            total_uncompressed += info.file_size
            if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError("ZIP uncompressed size exceeds safety limit.")

            target = (dest_resolved / member_path).resolve()
            if dest_resolved not in target.parents:
                raise ValueError(f"Path traversal detected in ZIP entry: {info.filename}")

            if target.suffix.lower() not in ALLOWED_PROJECT_EXTENSIONS:
                continue  # Ignore non-C/H files safely

            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target.open("wb") as dst:
                dst.write(src.read())
            extracted.append(target)

    if not any(p.suffix.lower() == ".c" for p in extracted):
        raise ValueError("ZIP archive contains no `.c` source files.")
    return extracted
