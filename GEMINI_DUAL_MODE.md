# C2RS dual-mode migration

C2RS now has two deliberately separate execution modes for **single C source files**.

## 1. Pure Gemini-only experiment

```powershell
python main.py --file examples/intermediate/array_operations.c --mode gemini-only
```

This mode uses Gemini for source analysis, migration planning, Rust generation, one AI review/repair cycle, and report generation. It does **not** invoke Clang, GCC, rustc, Cargo, rustfmt, a transpiler, or runtime tests. Its result is labelled **AI-reviewed only**; it must not be described as compiled, behaviorally equivalent, or independently memory-safe.

Artifacts:

- Rust: `output/gemini_only/<name>.rs`
- JSON report: `reports/gemini_only/<name>_gemini_only_report.json`
- Markdown report: `reports/gemini_only/<name>_gemini_only_report.md`

## 2. Independently verified C2RS

```powershell
python main.py --file examples/intermediate/array_operations.c --mode verified
```

This is the existing C2RS pipeline: Clang analysis, Gemini planning/generation, rustc compilation, GCC/Rust differential testing, and verification.

Artifacts:

- Rust: `output/verified/<name>.rs`
- Reports: `reports/verified/`

This is the default mode when `--mode` is omitted.

## 3. Run both and compare

```powershell
python main.py --file examples/intermediate/array_operations.c --compare
```

The benchmark runs the same C input through both modes, stores each mode's report separately, and writes a combined comparison:

- `reports/comparison/<name>_comparison_benchmark.json`
- `reports/comparison/<name>_comparison_benchmark.md`

The benchmark keeps unlike evidence separate: Gemini review confidence is not equivalent to differential test pass rate. Compare generation time and code size as descriptive metrics, and use the verified pipeline's compiler/test results as independent evidence.

## Current scope and limitations

- `--mode gemini-only` and `--compare` currently support one `.c` file at a time.
- `--project` continues to use the existing independently verified multi-file project pipeline and writes under `output/verified/` and `reports/verified/`.
- Pure Gemini-only reports explicitly state that compilation, runtime tests, and independent safety checks were not run.
- Both modes require a working Gemini API key because both use Gemini for planning/generation.
- No API key should be committed to the repository. Configure it locally in `.env`.
