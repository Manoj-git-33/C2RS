# MIGRATION SUMMARY

- **Original:** `calculator.c`
- **Generated:** `N/A`
- **Timestamp (UTC):** 2026-12-18T18:10:20.586893+00:00

| Stage | Status |
|---|---|
| Code Analysis | SUCCESS |
| Rust Generation | FAILED |
| Semantic Equivalence | NOT_RUN |
| Rust Compilation | FAILED (attempts: 0) |
| Automated Testing | NOT_RUN |
| Verification | FAILED |

- **Total Tests:** 0
- **Passed:** 0
- **Failed:** 0
- **Test Categories:** None
- **Final Status:** `FAILED`
- **Migration Risk:** `LOW`
- **Manual Review Required:** `False`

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

### Memory-Safety Risks
- Use of uninitialized variables `a` and `b` if `scanf` fails to read input correctly.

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

## Error Details
```
Gemini API failed on all configured models ['gemini-2.5-flash', 'gemini-3.5-flash-lite']. Last error: 503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand. Spikes in demand are usually temporary. Please try again later.', 'status': 'UNAVAILABLE'}}
```
