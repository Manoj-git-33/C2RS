# MIGRATION SUMMARY

- **Original:** `calculator.c`
- **Generated:** `calculator.rs`
- **Timestamp (UTC):** 2026-12-18T19:11:21.878526+00:00

| Stage | Status |
|---|---|
| Code Analysis | SUCCESS |
| Rust Generation | SUCCESS |
| Semantic Equivalence | PASS |
| Rust Compilation | SUCCESS (attempts: 1) |
| Automated Testing | SUCCESS |
| Verification | VERIFIED |

- **Total Tests:** 7
- **Passed:** 7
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
| `int a, b;` | `let mut a: i32; let mut b: i32;` | copy | False | True | Local primitive variables mutated via input reading require mutable binding with copy semantics. |
| `scanf("%d", &a)` | `io::stdin().read_line(&mut input); let a: i32 = input.trim().parse().unwrap();` | mutable_borrow | False | True | Reading standard input requires mutable borrowing of a string buffer to parse the integer safely. |
| `a + b` | `a.wrapping_add(b)` | copy | False | False | Preserves arithmetic evaluation while handling potential overflows explicitly. |
| `a - b` | `a.wrapping_sub(b)` | copy | False | False | Preserves subtraction evaluation while handling potential overflows explicitly. |
| `a * b` | `a.wrapping_mul(b)` | copy | False | False | Preserves multiplication evaluation while handling potential overflows explicitly. |
| `a / b` | `a / b` | copy | False | False | Standard integer division with explicit zero check matching C semantics. |

## Repair History
1. **Validation (Attempt 1)** -> `SUCCESS`: Generated Rust matches Migration Plan
2. **Compilation (Attempt 1)** -> `SUCCESS`: Compilation Successful
3. **Behaviour (Attempt 1)** -> `SUCCESS`: All 7/7 tests passed

## C2RS Branch Coverage Report
- **Total Branches Identified:** 2
- **Branches Executed:** 2
- **Uncovered Branches:** 0
- **Branch Coverage:** 100.0%

## Differential Test Results
| Test Case | Category | Output Match | Exit Code Match | Equivalent |
|---|---|---|---|---|
| test_normal_positive | normal_execution | True | True | True |
| test_normal_negative | normal_execution | True | True | True |
| test_boundary_zero_divisor | boundary_testing | True | True | True |
| test_boundary_zero_dividend | boundary_testing | True | True | True |
| test_arithmetic_large_values | arithmetic | True | True | True |
| test_control_flow_mixed_signs | control_flow | True | True | True |
| boundary_testing_max_size | boundary_testing | True | True | True |

## UB Resolution Summary
- **Resolved:** uninitialized_variables (line 8): Initialize all variables explicitly before reading. [Uninitialized stack reads in C are UB; Rust requires deterministic initialization.]
- **Resolved:** uninitialized_variables (line 11): Initialize all variables explicitly before reading. [Uninitialized stack reads in C are UB; Rust requires deterministic initialization.]
- **Resolved:** integer_overflow (line 13): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]
- **Resolved:** integer_overflow (line 14): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]
- **Resolved:** integer_overflow (line 15): Use `checked_add`/`checked_sub`/`checked_mul` or `wrapping_*` arithmetic. [C signed overflow is UB; Rust either traps/returns None (`checked_*`) or wraps deterministically (`wrapping_*`).]

## Remaining Warnings
- Input parsing uses line reading and string parsing rather than direct format scanning to ensure safety.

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
    let a = next_i32(&mut reader, &mut pending).unwrap_or(0);

    print!("Enter second number: ");
    io::stdout().flush().unwrap();
    let b = next_i32(&mut reader, &mut pending).unwrap_or(0);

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
