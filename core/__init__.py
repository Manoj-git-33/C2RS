"""Shared infrastructure; imports are lazy so Gemini-only mode needs no Clang runtime."""
from importlib import import_module

_EXPORTS = {
    "C2RustResult": ("core.c2rust_transpiler", "C2RustResult"),
    "C2RustTranspiler": ("core.c2rust_transpiler", "C2RustTranspiler"),
    "ClangParser": ("core.clang_parser", "ClangParser"),
    "ExecutionManager": ("core.execution_manager", "ExecutionManager"),
    "FileManager": ("core.file_manager", "FileManager"),
    "LLMClient": ("core.llm_client", "LLMClient"),
    "NativeClangTranspiler": ("core.native_transpiler", "NativeClangTranspiler"),
    "StateManager": ("core.state_manager", "StateManager"),
}
__all__ = list(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(name)
    module_name, attribute = _EXPORTS[name]
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value
