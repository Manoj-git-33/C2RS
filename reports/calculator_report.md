# MIGRATION SUMMARY

- **Original:** `calculator.c`
- **Generated:** `calculator.rs`
- **Timestamp (UTC):** 2026-12-15T14:37:02.233497+00:00

| Stage | Status |
|---|---|
| Code Analysis | SUCCESS |
| Migration | SUCCESS |
| Rust Compilation | SUCCESS (attempts: 1) |
| Automated Testing | SUCCESS |
| Verification | VERIFIED |

- **Total Tests:** 8
- **Passed:** 8
- **Failed:** 0
- **Test Categories:** arithmetic, boundary_testing, control_flow, invalid_inputs, normal_execution
- **Final Status:** `VERIFIED`

## C2RS Verification Scorecard
| Check | Status |
|---|---|
| Compilation | PASS |
| Differential Testing | PASS |
| Memory Safety Analysis | PASS |
| Unsafe Code Review | PASS |
| Edge Case Testing | PARTIAL |

- **Overall Verification Level:** `SAFETY_REVIEWED`

## Analysis Summary
- **Functions:** main
- **Data Types:** int
- **Complexity:** basic
- **Unsupported Constructs:** None

## Memory & Pointer Safety Profile
| Property | Analysis |
|---|---|
| Pointer usage | No (0 decls, 0 derefs) |
| Dynamic allocation | No (0 allocs: none) |
| Memory deallocation | No (0 free calls) |
| Ownership complexity | Low |
| Unsafe Rust potentially required | No |
| Migration risk | Low |

## Undefined Behaviour & Integer Overflow Analysis
- **Categories Flagged:** integer_overflow
- **Critical UB Detected:** False

| Category | Severity | Line | Finding | Rust Implication |
|---|---|---|---|---|
| integer_overflow | low | 13 | Signed integer `+` operation `a + b` may overflow (UB in C). | Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed. |
| integer_overflow | low | 14 | Signed integer `-` operation `a - b` may overflow (UB in C). | Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed. |
| integer_overflow | low | 15 | Signed integer `*` operation `a * b` may overflow (UB in C). | Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed. |

## Semantic, Control-Flow & Side-Effect Profile
| Function | Cyclomatic Complexity | Max Nesting | Loops | Pure | Mutated Ptr Params | Mutated Globals | I/O |
|---|---|---|---|---|---|---|---|
| `main` | 2 | 1 | 0 | False | None | None | True |

## Migration Plan
- **Strategy:** Idiomatic Rust
- **Memory Strategy:** Stack allocation
- **Unsafe Required:** False

### Migration Decision Table
| C Construct | Planned Rust Representation | Ownership | Nullable | Mutable | Reason |
|---|---|---|---|---|---|
| `int a` | `i32` | copy | False | True | Primitive integer mapped directly to i32, mutable to allow assignment from input reading. |
| `int b` | `i32` | copy | False | True | Primitive integer mapped directly to i32, mutable to allow assignment from input reading. |
| `printf` | `print! / println!` | copy | False | False | Rust standard I/O macros replace C printf safely without raw format string vulnerabilities. |
| `scanf` | `std::io::stdin().read_line and parse` | owned | False | True | Safe console input parsing using standard Rust string reading and type parsing. |

## Repair History
1. **Validation (Attempt 1)** -> `SUCCESS`: Generated Rust matches Migration Plan
2. **Compilation (Attempt 1)** -> `SUCCESS`: Compilation Successful
3. **Behaviour (Attempt 1)** -> `SUCCESS`: All 8/8 tests passed

## C2RS Branch Coverage Report
- **Total Branches Identified:** 2
- **Branches Executed:** 2
- **Uncovered Branches:** 0
- **Branch Coverage:** 100.0%

## Differential Test Results
| Test Case | Category | Output Match | Exit Code Match | Equivalent |
|---|---|---|---|---|
| normal_execution_positive | normal_execution | True | True | True |
| normal_execution_mixed | normal_execution | True | True | True |
| boundary_zero_divisor | boundary_testing | True | True | True |
| boundary_zero_dividend | boundary_testing | True | True | True |
| arithmetic_overflow_potential | arithmetic | True | True | True |
| control_flow_negative_operands | control_flow | True | True | True |
| invalid_input_error | invalid_inputs | False | True | True |
| empty_input_error | invalid_inputs | False | True | True |

## UB Resolution Summary
- **Resolved:** integer_overflow (line 13): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]
- **Resolved:** integer_overflow (line 14): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]
- **Resolved:** integer_overflow (line 15): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]

## Remaining Warnings
- Ensure stdout is flushed properly when prompts do not end with a newline.
