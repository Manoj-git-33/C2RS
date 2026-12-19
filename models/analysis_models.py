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
    is_variadic: bool = False
    is_static: bool = False
    line_start: Optional[int] = None
    line_end: Optional[int] = None


class VariableInfo(BaseModel):
    """Metadata describing a global or local variable."""

    name: str
    data_type: str
    scope: Literal["global", "local", "parameter"] = "local"
    is_pointer: bool = False
    pointer_depth: int = 0
    is_array: bool = False
    storage_class: Literal["none", "static", "extern", "register", "auto"] = "none"
    is_atomic: bool = False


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
    max_pointer_depth: int = 0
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
    bitfield_width: Optional[int] = None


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


class PlatformTargetInfo(BaseModel):
    """Detected C target OS, architecture, and ABI data model (ILP32/LP64/LLP64)."""

    target_os: str = ""
    architecture: str = ""
    data_model: str = ""  # ILP32, LP64, LLP64
    pointer_bits: int = 64
    long_bits: int = 32
    char_signed: bool = True


class TypeAnalysisProfile(BaseModel):
    """Detailed C type, qualifier, and data-structure profile."""

    target_info: PlatformTargetInfo = Field(default_factory=PlatformTargetInfo)
    structs: list[StructLayoutInfo] = Field(default_factory=list)
    unions: list[StructLayoutInfo] = Field(default_factory=list)
    enums: list[EnumDetailInfo] = Field(default_factory=list)
    typedefs: list[TypedefInfo] = Field(default_factory=list)
    arrays: list[ArrayTypeInfo] = Field(default_factory=list)
    function_pointers: list[str] = Field(default_factory=list)
    void_pointers: list[str] = Field(default_factory=list)
    float_types: list[str] = Field(default_factory=list)
    char_strings: list[str] = Field(default_factory=list)
    const_qualifiers: list[str] = Field(default_factory=list)
    volatile_qualifiers: list[str] = Field(default_factory=list)
    atomic_qualifiers: list[str] = Field(default_factory=list)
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
        "memory_leak",
        "uninitialized_variables",
        "invalid_pointer_arithmetic",
        "shift_operations",
        "type_conversion",
        "evaluation_order",
        "concurrency",
    ]
    severity: Literal["high", "medium", "low"] = "medium"
    certainty: Literal["definite", "potential"] = "potential"
    classification: Literal[
        "DEFINITE_UB",
        "POTENTIAL_UB",
        "RUNTIME_CONFIRMED_UB",
        "IMPLEMENTATION_DEFINED",
        "UNSPECIFIED_BEHAVIOUR",
        "SAFE",
        "UNKNOWN",
    ] = "POTENTIAL_UB"
    file: Optional[str] = None
    condition_context: Optional[str] = None
    line: Optional[int] = None
    column: Optional[int] = None
    affected_expression: str = ""
    evidence: str = ""
    root_cause: str = ""
    confidence: Literal["high", "medium", "low"] = "medium"
    detection_method: Literal["static_ast", "interprocedural_ast", "runtime_sanitizer"] = "static_ast"
    message: str
    rust_implication: str = ""


class UBAnalysisReport(BaseModel):
    """Aggregated Undefined Behaviour & Integer Overflow findings."""

    findings: list[UBFinding] = Field(default_factory=list)
    categories_flagged: list[str] = Field(default_factory=list)
    has_critical_ub: bool = False
    sanitizer_notes: list[str] = Field(default_factory=list)


class ControlFlowProfile(BaseModel):
    """Per-function control-flow and cyclomatic complexity summary."""

    function_name: str
    max_nesting_depth: int = 0
    branch_count: int = 0
    loop_count: int = 0
    has_early_return: bool = False
    cyclomatic_complexity: int = 1
    unreachable_lines: list[int] = Field(default_factory=list)


class DataFlowEdge(BaseModel):
    """Tracks value movement from source variable/expression to target variable."""

    function_name: str
    source: str
    target: str
    condition_context: Optional[str] = None
    certainty: Literal["definite", "conditional"] = "definite"
    line: Optional[int] = None


class PointerAliasInfo(BaseModel):
    """Tracks pointer-to-target aliasing, depth, reassignment, and dereference mutations."""

    function_name: str
    pointer_var: str
    points_to: str
    pointer_depth: int = 1
    reassigned: bool = False
    redirection_targets: list[str] = Field(default_factory=list)
    modified_via_deref: bool = False


class FunctionSideEffects(BaseModel):
    """Summarizes whether a function mutates globals, pointer params, I/O, or heap."""

    function_name: str
    mutates_globals: list[str] = Field(default_factory=list)
    mutates_static_locals: list[str] = Field(default_factory=list)
    mutates_pointer_params: list[str] = Field(default_factory=list)
    aliased_writes: list[str] = Field(default_factory=list)
    performs_io: bool = False
    allocates_memory: bool = False
    frees_memory: bool = False
    accesses_volatile: bool = False
    accesses_atomic: bool = False
    is_recursive: bool = False
    calls_exit_or_abort: bool = False
    is_pure: bool = True


class CallGraphEdge(BaseModel):
    """Interprocedural caller-to-callee interaction."""

    caller: str
    callee: str
    argument_count: int = 0
    passes_pointer_or_addr: bool = False
    is_indirect_call: bool = False
    line: Optional[int] = None


class IntegerSemanticEvent(BaseModel):
    """Tracks C integer conversions, promotions, narrowing, division, and shifts."""

    function_name: str
    category: str
    source_type: str
    target_type: str
    line: Optional[int] = None
    certainty: Literal["definite", "potential"] = "definite"
    detail: str = ""


class EvaluationOrderNote(BaseModel):
    """Tracks C evaluation-order and sequencing semantics."""

    function_name: str
    category: Literal["well_defined", "unspecified_order", "unsequenced_ub"]
    line: Optional[int] = None
    certainty: Literal["definite", "potential"] = "potential"
    detail: str = ""


class SemanticAnalysisProfile(BaseModel):
    """Deep semantic profile: CFG, data flow, pointer aliases, side effects, and call graph."""

    control_flow: list[ControlFlowProfile] = Field(default_factory=list)
    data_flow_edges: list[DataFlowEdge] = Field(default_factory=list)
    pointer_aliases: list[PointerAliasInfo] = Field(default_factory=list)
    side_effects: list[FunctionSideEffects] = Field(default_factory=list)
    call_graph: list[CallGraphEdge] = Field(default_factory=list)
    integer_semantics: list[IntegerSemanticEvent] = Field(default_factory=list)
    evaluation_order_notes: list[EvaluationOrderNote] = Field(default_factory=list)


class EmbeddedProfile(BaseModel):
    """Embedded & hardware-specific C characteristics."""

    is_embedded: bool = False
    target_architecture: Optional[str] = None
    embedded_indicators: list[str] = Field(default_factory=list)
    mmio_registers: list[str] = Field(default_factory=list)
    interrupt_handlers: list[str] = Field(default_factory=list)
    timing_sensitive_constructs: list[str] = Field(default_factory=list)
    requires_no_std: bool = False
    has_allocator: bool = True


class CAnalysisReport(BaseModel):
    """Structured analysis report produced by the C Code Analyzer Agent."""

    file: str
    file_path: str
    functions: list[str] = Field(default_factory=list)
    function_declarations: list[str] = Field(default_factory=list)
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
    semantic_profile: SemanticAnalysisProfile = Field(default_factory=SemanticAnalysisProfile)
    embedded_profile: EmbeddedProfile = Field(default_factory=EmbeddedProfile)
