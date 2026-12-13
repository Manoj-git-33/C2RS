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


class MemorySafetyProfile(BaseModel):
    """Structured pointer, dynamic memory, and ownership risk profile."""

    pointer_usage: bool = False
    pointer_declarations: list[str] = Field(default_factory=list)
    pointer_dereference_count: int = 0
    address_of_count: int = 0
    dynamic_allocation: bool = False
    allocation_functions: list[str] = Field(default_factory=list)
    allocation_count: int = 0
    memory_deallocation: bool = False
    deallocation_count: int = 0
    pointer_arithmetic_detected: bool = False
    ownership_complexity: Literal["low", "medium", "high"] = "low"
    unsafe_rust_potentially_required: bool = False
    migration_risk_level: Literal["low", "medium", "high"] = "low"
    memory_safety_risks: list[str] = Field(default_factory=list)


class StructFieldInfo(BaseModel):
    """Field inside a C struct or union."""

    name: str
    c_type: str
    is_const: bool = False
    is_volatile: bool = False
    is_bitfield: bool = False


class StructLayoutInfo(BaseModel):
    """Metadata for a C struct or union."""

    name: str
    is_union: bool = False
    fields: list[StructFieldInfo] = Field(default_factory=list)


class EnumDetailInfo(BaseModel):
    """Metadata for a C enum and its enumerators."""

    name: str
    constants: dict[str, int] = Field(default_factory=dict)


class TypedefInfo(BaseModel):
    """Typedef alias -> underlying canonical C type."""

    alias: str
    underlying_type: str


class ArrayTypeInfo(BaseModel):
    """Array or multidimensional array declaration."""

    name: str
    element_type: str
    dimensions: list[Optional[int]] = Field(default_factory=list)
    is_multidimensional: bool = False


class IntegerTypeInfo(BaseModel):
    """Integer width, signedness, and suggested Rust primitive."""

    c_type: str
    bit_width: int
    signed: bool
    suggested_rust_type: str


class TypeAnalysisProfile(BaseModel):
    """Detailed C type, qualifier, and data-structure profile."""

    structs: list[StructLayoutInfo] = Field(default_factory=list)
    unions: list[StructLayoutInfo] = Field(default_factory=list)
    enums: list[EnumDetailInfo] = Field(default_factory=list)
    typedefs: list[TypedefInfo] = Field(default_factory=list)
    arrays: list[ArrayTypeInfo] = Field(default_factory=list)
    function_pointers: list[str] = Field(default_factory=list)
    const_qualifiers: list[str] = Field(default_factory=list)
    volatile_qualifiers: list[str] = Field(default_factory=list)
    integer_types: list[IntegerTypeInfo] = Field(default_factory=list)


class UBFinding(BaseModel):
    """Single static or runtime Undefined Behaviour finding."""

    category: Literal[
        "integer_overflow",
        "division",
        "array_access",
        "null_pointers",
        "use_after_free",
        "double_free",
        "uninitialized_variables",
        "invalid_pointer_arithmetic",
        "shift_operations",
        "type_conversion",
    ]
    severity: Literal["high", "medium", "low"] = "medium"
    line: Optional[int] = None
    message: str
    rust_implication: str = ""


class UBAnalysisReport(BaseModel):
    """Aggregated Undefined Behaviour & Integer Overflow findings."""

    findings: list[UBFinding] = Field(default_factory=list)
    categories_flagged: list[str] = Field(default_factory=list)
    has_critical_ub: bool = False
    sanitizer_notes: list[str] = Field(default_factory=list)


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
    memory_profile: MemorySafetyProfile = Field(default_factory=MemorySafetyProfile)
    type_profile: TypeAnalysisProfile = Field(default_factory=TypeAnalysisProfile)
    ub_report: UBAnalysisReport = Field(default_factory=UBAnalysisReport)
