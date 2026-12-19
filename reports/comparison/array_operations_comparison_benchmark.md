# C2RS dual-mode comparison: array_operations.c

Both modes were run against the same original C source.

## Pure Gemini-only experiment
- Generated: True
- Time: 12.6446s
- Rust LOC: 65
- Gemini review approved: True
- Gemini review confidence: 98/100

> No compiler, Clang, rustfmt or runtime tests were executed in this mode.

## Independently verified C2RS
- Pipeline completed: False
- Time: 28.9444s
- Rust LOC: 61
- Compilation: True
- Differential tests: 11/12
- Branch coverage: 100.0%
- Verification status: BEHAVIOUR_MISMATCH

## How to interpret
- Gemini-only results are AI-reviewed and are not compiler/runtime verified.
- Verified C2RS results use independent compilation and differential testing.
- Elapsed times are end-to-end and may vary with model/API latency and retries.
- Do not compare review confidence with test pass rate as if they were the same metric.

## Detailed reports
- Gemini-only JSON: `C:\Users\manoj\OneDrive\Documents\C2RS\reports\gemini_only\array_operations_gemini_only_report.json`
- Gemini-only Markdown: `C:\Users\manoj\OneDrive\Documents\C2RS\reports\gemini_only\array_operations_gemini_only_report.md`
- Verified JSON: `C:\Users\manoj\OneDrive\Documents\C2RS\reports\verified\array_operations_report.json`
- Verified Markdown: `C:\Users\manoj\OneDrive\Documents\C2RS\reports\verified\array_operations_report.md`
