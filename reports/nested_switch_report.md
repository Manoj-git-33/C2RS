# MIGRATION SUMMARY

- **Original:** `nested_switch.c`
- **Generated:** `nested_switch.rs`
- **Timestamp (UTC):** 2026-12-13T12:49:06.941780+00:00

| Stage | Status |
|---|---|
| Code Analysis | SUCCESS |
| Migration | SUCCESS |
| Rust Compilation | SUCCESS (attempts: 1) |
| Automated Testing | SUCCESS |
| Verification | VERIFIED |

- **Total Tests:** 5
- **Passed:** 5
- **Failed:** 0
- **Final Status:** `VERIFIED`

## Analysis Summary
- **Functions:** main
- **Data Types:** int
- **Complexity:** basic
- **Unsupported Constructs:** None

## Migration Plan
- **Strategy:** Idiomatic Rust
- **Memory Strategy:** Stack allocation
- **Unsafe Required:** False

## Differential Test Results
| Test Case | Category | Output Match | Exit Code Match | Equivalent |
|---|---|---|---|---|
| normal_positive_values | positive | True | True | True |
| zero_values | boundary | True | True | True |
| negative_values | negative | True | True | True |
| mixed_signs | mixed | True | True | True |
| valid_dept_unknown_role | boundary | True | True | True |

## Remaining Warnings
- Ensure input prompts or reading handles errors robustly instead of uninitialized or panic states.
