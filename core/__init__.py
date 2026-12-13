"""Shared infrastructure for LLM access, file watching, AST parsing, and execution."""

from core.c2rust_transpiler import C2RustResult, C2RustTranspiler
from core.clang_parser import ClangParser
from core.execution_manager import ExecutionManager
from core.file_manager import FileManager
from core.llm_client import LLMClient
from core.native_transpiler import NativeClangTranspiler
from core.state_manager import StateManager

__all__ = [
    "C2RustResult",
    "C2RustTranspiler",
    "ClangParser",
    "ExecutionManager",
    "FileManager",
    "LLMClient",
    "NativeClangTranspiler",
    "StateManager",
]
