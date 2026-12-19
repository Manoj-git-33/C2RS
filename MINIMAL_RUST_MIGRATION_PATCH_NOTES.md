# C2RS Minimal Rust Migration Patch

## Updated files
- `models/migration_models.py`: adds structured simplification decisions, code-quality and compatibility constraints, plus a defaulted `stdin_strategy` field. Existing serialized plans remain loadable.
- `agents/planner.py`: asks the planner to identify justified simplifications and API/ABI constraints; deterministically selects `streaming_tokens` for C sources using `scanf`, `line_oriented` for `fgets`/`getline`, and `auto` otherwise.
- `agents/migration.py`: instructs generation and repair to follow the selected input strategy. For `scanf` programs, it explicitly forbids line-per-value parsing and `read_to_string` when that would block interactive input; it provides a small streaming token-reader reference. It also retains the minimal-Rust and behavior-preservation requirements.
- `tests/test_input_strategy.py`: regression tests for planner strategy selection and backward compatibility of older migration plans.

## Validation performed
- Python syntax compilation passed for all changed Python files and the new test file.
- Four direct smoke probes passed: `scanf` selects streaming tokens, `fgets` selects line-oriented input, unrecognized input remains `auto`, and legacy MigrationPlan data defaults to `auto`.
- Pydantic model smoke test passed.
- The project pytest run was attempted but test collection is blocked in this environment because the Python `clang` package is not installed (`ModuleNotFoundError: No module named 'clang'`).
- Rust compilation and live C-vs-Rust differential tests were not run because `rustc` is not installed in this environment. The patch is therefore not claimed as fully integration-tested.

## Integration
Copy the changed files into the corresponding paths in your C2RS repository. Then rerun `array_operations.c` and verify same-line and multi-line integer input, prompt flushing, output, exit codes, and the complete regression suite.
