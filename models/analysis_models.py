"""Pydantic models for C source code analysis."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


class FunctionInfo(BaseModel):
    """Metadata describing a C function discovered in the AST."""

    name: str
    return_type: str = "void"
    parameters: list[str] = Field(default_factory=list)
    calls: list[str] = Field(default_factory=list)
    line_start: Optional[int] = None
    line_end: Optional[int] = None


class VariableInfo(BaseModel):
    """Metadata describing a global or local variable."""

    name: str
    data_type: str
    scope: Literal["global", "local", "parameter"] = "local"
    is_pointer: bool = False
    is_array: bool = False


class DiagnosticInfo(BaseModel):
    """Compiler or parser diagnostic message."""

    severity: Literal["warning", "error", "fatal", "note"] = "error"
    message: str
    line: Optional[int] = None
    column: Optional[int] = None


class CAnalysisReport(BaseModel):
    """Structured analysis report produced by the C Code Analyzer Agent."""

    file: str
    file_path: str
    functions: list[str] = Field(default_factory=list)
    function_details: list[FunctionInfo] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    variable_details: list[VariableInfo] = Field(default_factory=list)
    data_types: list[str] = Field(default_factory=list)
    structs: list[str] = Field(default_factory=list)
    enums: list[str] = Field(default_factory=list)
    constructs: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    external_libraries: list[str] = Field(default_factory=list)
    macros: list[str] = Field(default_factory=list)
    io_operations: list[str] = Field(default_factory=list)
    error_handling_patterns: list[str] = Field(default_factory=list)
    pointers: bool = False
    dynamic_memory: bool = False
    has_nondeterminism: bool = False
    complexity: Literal["basic", "intermediate", "advanced"] = "basic"
    migration_risks: list[str] = Field(default_factory=list)
    unsupported_constructs: list[str] = Field(default_factory=list)
    parse_diagnostics: list[DiagnosticInfo] = Field(default_factory=list)
    parse_success: bool = True
    program_summary: str = ""
