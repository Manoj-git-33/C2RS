# MIGRATION SUMMARY

- **Original:** `calculator.c`
- **Generated:** `calculator.rs`
- **Timestamp (UTC):** 2026-12-18T19:04:18.163534+00:00

| Stage | Status |
|---|---|
| Code Analysis | SUCCESS |
| Rust Generation | SUCCESS |
| Semantic Equivalence | PASS |
| Rust Compilation | SUCCESS (attempts: 1) |
| Automated Testing | SUCCESS |
| Verification | VERIFIED |

- **Total Tests:** 8
- **Passed:** 8
- **Failed:** 0
- **Test Categories:** arithmetic, boundary_testing, control_flow, normal_execution
- **Final Status:** `VERIFIED`
- **Migration Risk:** `LOW`
- **Manual Review Required:** `False`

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
- **Categories Flagged:** integer_overflow, uninitialized_variables
- **Critical UB Detected:** False

| Category | Severity | Line | Finding | Rust Implication |
|---|---|---|---|---|
| uninitialized_variables | medium | 8 | Return value of `scanf` is not checked at the call site; if input conversion fails, one or more destination values may remain uninitialized. | Check that the number of successfully converted fields matches the expected count before reading destination variables. |
| uninitialized_variables | medium | 11 | Return value of `scanf` is not checked at the call site; if input conversion fails, one or more destination values may remain uninitialized. | Check that the number of successfully converted fields matches the expected count before reading destination variables. |
| integer_overflow | low | 13 | Signed integer `+` operation `a + b` may overflow (UB in C). | Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed. |
| integer_overflow | low | 14 | Signed integer `-` operation `a - b` may overflow (UB in C). | Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed. |
| integer_overflow | low | 15 | Signed integer `*` operation `a * b` may overflow (UB in C). | Rust panics in debug mode and wraps in release; use `wrapping_*` or `checked_*` if needed. |

## Migration Plan
- **Strategy:** Idiomatic Rust
- **Memory Strategy:** Stack allocation
- **Unsafe Required:** False

### Migration Decision Table
| C Construct | Planned Rust Representation | Ownership | Nullable | Mutable | Reason |
|---|---|---|---|---|---|
| `int a, b;` | `let mut a: i32; let mut b: i32;` | owned | False | True | Local scalar variables initialized via input parsing require mutable stack binding. |
| `scanf("%d", &a);` | `Parse string input into i32 using std::io standard input reading and trim/parse.` | copy | False | True | Replaces C pointer-based out-parameters with safe Rust ownership and value return patterns. |
| `a + b, a - b, a * b, a / b` | `Arithmetic operators (+, -, *, /)` | copy | False | False | Standard primitive mathematical operations on i32 values. |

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
| boundary_testing_zero_divisor | boundary_testing | True | True | True |
| boundary_testing_zero_dividend | boundary_testing | True | True | True |
| arithmetic_negative_operands | arithmetic | True | True | True |
| arithmetic_large_values | arithmetic | True | True | True |
| control_flow_positive_and_negative | control_flow | True | True | True |
| boundary_testing_max_size | boundary_testing | True | True | True |

## UB Resolution Summary
- **Resolved:** uninitialized_variables (line 8): Initialize all variables explicitly before reading. [Uninitialized stack reads in C are UB; Rust requires deterministic initialization.]
- **Resolved:** uninitialized_variables (line 11): Initialize all variables explicitly before reading. [Uninitialized stack reads in C are UB; Rust requires deterministic initialization.]
- **Resolved:** integer_overflow (line 13): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]
- **Resolved:** integer_overflow (line 14): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]
- **Resolved:** integer_overflow (line 15): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]

## Remaining Warnings
- Ensure standard output is flushed when printing prompts without newlines so user interaction remains synchronized.

## Actual Generated Rust Source

This is the source generated by C2RS, not the planned representation.

```rust
use std::io::{self, BufRead, Write};

fn next_i32<R: BufRead>(reader: &mut R, pending: &mut String) -> Option<i32> {
    loop {
        if let Some(token) = pending.split_whitespace().next().map(str::to_owned) {
            let start = pending.len() - pending.trim_start().len();
            pending.drain(..start + token.len());
            return token.parse().ok();
        }
        pending.clear();
        if reader.read_line(pending).ok()? == 0 {
            return None;
        }
    }
}

fn main() {
    let stdin = io::stdin();
    let mut reader = stdin.lock();
    let mut pending = String::new();

    print!("Enter first number: ");
    io::stdout().flush().unwrap();
    let a = match next_i32(&mut reader, &mut pending) {
        Some(val) => val,
        None => return,
    };

    print!("Enter second number: ");
    io::stdout().flush().unwrap();
    let b = match next_i32(&mut reader, &mut pending) {
        Some(val) => val,
        None => return,
    };

    println!("Addition = {}", a.wrapping_add(b));
    println!("Subtraction = {}", a.wrapping_sub(b));
    println!("Multiplication = {}", a.wrapping_mul(b));

    if b != 0 {
        println!("Division = {}", a / b);
    } else {
        println!("Division not possible");
    }
}
```
