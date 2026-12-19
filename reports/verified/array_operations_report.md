# MIGRATION SUMMARY

- **Original:** `array_operations.c`
- **Generated:** `array_operations.rs`
- **Timestamp (UTC):** 2026-12-19T07:04:24.159192+00:00

| Stage | Status |
|---|---|
| Code Analysis | SUCCESS |
| Migration | SUCCESS |
| Rust Compilation | SUCCESS (attempts: 2) |
| Automated Testing | FAILED |
| Verification | BEHAVIOUR_MISMATCH |

- **Total Tests:** 12
- **Passed:** 11
- **Failed:** 1
- **Test Categories:** arithmetic, arrays, boundary_testing, control_flow, functions, invalid_inputs, normal_execution
- **Final Status:** `BEHAVIOUR_MISMATCH`

## C2RS Verification Scorecard
| Check | Status |
|---|---|
| Compilation | PASS |
| Differential Testing | FAIL |
| Memory Safety Analysis | PASS |
| Unsafe Code Review | PASS |
| Edge Case Testing | FAIL |

- **Overall Verification Level:** `COMPILED`

## Analysis Summary
- **Functions:** sum_array, max_array, main
- **Data Types:** const int[], int, int[100]
- **Complexity:** intermediate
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

### Memory-Safety Risks
- Reading array elements without verifying scanf return values inside the input loop could lead to uninitialized memory use if input fails mid-stream

## Semantic, Control-Flow & Side-Effect Profile
| Function | Cyclomatic Complexity | Max Nesting | Loops | Pure | Mutated Ptr Params | Mutated Globals | I/O |
|---|---|---|---|---|---|---|---|
| `sum_array` | 2 | 1 | 1 | True | None | None | False |
| `max_array` | 3 | 2 | 1 | True | None | None | False |
| `main` | 3 | 1 | 1 | False | None | None | True |

## Migration Plan
- **Strategy:** Idiomatic Rust
- **Memory Strategy:** Stack allocation
- **Unsafe Required:** False

### Migration Decision Table
| C Construct | Planned Rust Representation | Ownership | Nullable | Mutable | Reason |
|---|---|---|---|---|---|
| `int (primitive type)` | `i32` | copy | False | True | Maps directly to Rust 32-bit signed integer matching the C target architecture data model. |
| `const int arr[] (function parameter)` | `&[i32]` | borrowed | False | False | Preserves the non-owning, read-only slice view of the array data along with its length. |
| `int arr[100] (local fixed-size array)` | `[i32; 100]` | owned | False | True | Allocates a fixed-size array on the stack, matching the stack allocation semantics of the C version. |
| `scanf input operations` | `std::io::stdin().lock() parsing via std::io::BufRead` | owned | False | True | Ensures robust streaming token reads matching scanf whitespace-skipping behavior without unsafe raw pointers. |

## Repair History
1. **Validation (Attempt 1)** -> `SUCCESS`: Generated Rust matches Migration Plan
2. **Compilation (Attempt 1)** -> `SUCCESS`: Compilation Successful
3. **Behaviour (Attempt 1)** -> `FAILED`: 10/12 tests passed before repair
4. **Behaviour (Attempt 2)** -> `FAILED`: 11/12 tests passed after repair

## C2RS Branch Coverage Report
- **Total Branches Identified:** 7
- **Branches Executed:** 7
- **Uncovered Branches:** 0
- **Branch Coverage:** 100.0%

## Differential Test Results
| Test Case | Category | Classification | UB Reason | Output Match | Exit Match | Reason / Differences |
|---|---|---|---|---|---|---|
| normal_execution_positive_numbers | normal_execution | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| boundary_testing_min_size | boundary_testing | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| boundary_testing_max_size | boundary_testing | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| arithmetic_negative_values | arithmetic | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| control_flow_mixed_max_branches | control_flow | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| arrays_zeros_and_mixed | arrays | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| functions_single_element | functions | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| invalid_inputs_size_zero | invalid_inputs | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| invalid_inputs_size_too_large | invalid_inputs | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| invalid_inputs_non_integer | invalid_inputs | BEHAVIOUR_PRESERVED | - | True | True | Exact match |
| insufficient_input | invalid_inputs | MISMATCH | - | False | True | stdout mismatch: C='Enter number of elements (1-100): Sum = 918704428\nMax = 918704368\n' vs Rust='Enter number of elements (1-100): Sum = 60\nMax = 30\n' |
| invalid_element | invalid_inputs | BEHAVIOUR_PRESERVED | - | True | True | Exact match |

## Remaining Warnings
- Ensure stdout is flushed immediately after printing prompts so that user input works correctly in piped environments.

## Manual Review Requirements
- Unsupported C constructs detected: None
- Behavioral differences detected in tests.
