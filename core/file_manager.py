"""Automatic and manual C source file detection with Watchdog."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

logger = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".c"}


def is_supported_c_file(path: Path) -> bool:
    """Validate that path is an existing regular .c file."""
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS


def wait_for_file_stability(path: Path, checks: int = 3, interval: float = 0.2) -> bool:
    """Ensure a newly created/copied file has finished writing before processing."""
    prev_size = -1
    for _ in range(checks):
        if not path.exists():
            return False
        try:
            current_size = path.stat().st_size
        except OSError:
            return False
        if current_size == prev_size and current_size > 0:
            return True
        prev_size = current_size
        time.sleep(interval)
    return path.exists() and path.stat().st_size > 0


class _CFileEventHandler(FileSystemEventHandler):
    """Watchdog event handler that triggers migration for newly arrived .c files."""

    def __init__(self, on_file_detected: Callable[[Path], None]) -> None:
        super().__init__()
        self.on_file_detected = on_file_detected
        self._processed: set[Path] = set()

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        self._handle(Path(str(event.src_path)))

    def on_moved(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        dest = getattr(event, "dest_path", None)
        if dest:
            self._handle(Path(str(dest)))

    def _handle(self, path: Path) -> None:
        resolved = path.resolve()
        if resolved.name.startswith("."):
            return
        if resolved.suffix.lower() not in SUPPORTED_EXTENSIONS:
            logger.warning("Rejected unsupported file type in input folder: %s", resolved.name)
            return
        if resolved in self._processed:
            return
        if wait_for_file_stability(resolved):
            self._processed.add(resolved)
            self.on_file_detected(resolved)


class FileManager:
    """Discovers C files manually (Mode A) or watches the input directory (Mode B)."""

    def __init__(self, input_dir: Path) -> None:
        self.input_dir = input_dir.resolve()
        self.input_dir.mkdir(parents=True, exist_ok=True)

    def discover_c_files(self) -> list[Path]:
        """Return all valid .c files in input_dir sorted by name."""
        files: list[Path] = []
        for entry in sorted(self.input_dir.iterdir()):
            if entry.name == ".gitkeep":
                continue
            if is_supported_c_file(entry):
                files.append(entry)
            elif entry.is_file():
                logger.warning("Skipping unsupported file type: %s", entry.name)
        return files

    def watch(self, on_file_detected: Callable[[Path], None]) -> None:
        """Start blocking Watchdog observer on input_dir until interrupted."""
        handler = _CFileEventHandler(on_file_detected=on_file_detected)
        observer = Observer()
        observer.schedule(handler, str(self.input_dir), recursive=False)
        observer.start()
        logger.info("Monitoring input folder: %s", self.input_dir)
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            logger.info("Stopping file monitor.")
        finally:
            observer.stop()
            observer.join()
