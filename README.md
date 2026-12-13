# Autonomous AI-Powered C-to-Rust Code Migration Agent

An autonomous, multi-agent Python system that analyses C source files using Clang AST + LLM reasoning, plans an idiomatic Rust architecture, generates Rust code, compiles it with `rustc`, runs differential tests against the original GCC-compiled C binary, verifies behavioural equivalence, and produces JSON + Markdown migration reports.

## Architecture

1. **Orchestrator Agent** (`agents/orchestrator.py`): Manages lifecycle states (`PENDING` -> `ANALYZING` -> `PLANNING` -> `MIGRATING` -> `COMPILING` -> `TESTING` -> `VERIFYING` -> `COMPLETED` / `FAILED` / `NEEDS_MANUAL_REVIEW`) and retry limits.
2. **C Code Analyzer Agent** (`agents/analyzer.py`): Parses C files via `libclang` (`core/clang_parser.py`) and enriches with semantic risk analysis.
3. **Migration Planning Agent** (`agents/planner.py`): Produces a structured `MigrationPlan` (types, ownership, memory strategy, stdlib mappings).
4. **Rust Migration Agent** (`agents/migration.py`): Generates standalone idiomatic `.rs` files and repairs compiler diagnostics.
5. **Rust Compilation Agent** (`agents/compiler.py`): Compiles `.rs` files in an isolated workspace using `rustc --error-format=json`.
6. **Automated Testing Agent** (`agents/tester.py`): Compiles original `.c` with `gcc`, runs both binaries on identical deterministic test inputs, and compares stdout, stderr, and exit codes.
7. **Verification Agent** (`agents/verifier.py`): Evaluates compilation, differential testing, `unsafe` usage, and unsupported constructs to assign a final verification status.

## Prerequisites

- **Python** 3.11+ (3.12+ recommended)
- **GCC** (`gcc` on PATH) for compiling original C programs
- **Rust & Cargo** (`rustc` and `cargo` on PATH) — install via [rustup](https://rustup.rs/)
- **Google Gemini API Key**

## Setup

1. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Configure environment variables:
   ```bash
   cp .env.example .env
   # Edit .env and set GEMINI_API_KEY
   ```

## Usage

### Mode A: Manual Migration
Place `.c` files inside `input/` and run:
```bash
python main.py
```

### Mode B: Automatic Folder Monitoring (Watchdog)
```bash
python main.py --watch
```

### Single File Migration
```bash
python main.py --file examples/basic/calculator.c
```

### Multi-File C Project Migration (Cargo Crate)
Migrate an entire folder of `.c` and `.h` files into a Cargo crate (`output/<project>/Cargo.toml` + `src/*.rs`) and run multi-file differential tests:
```bash
python main.py --project examples/multi_file
```

### Baseline Transpiler Modes (`.env`)
Configure `BASELINE_ENGINE` in `.env`:
- `native` *(default)*: Uses `NativeClangTranspiler` (`libclang`) 100% natively on Windows.
- `auto`: Tries `c2rust` via WSL2 first, then falls back to `native`.
- `c2rust`: Uses `c2rust` via WSL2 only.
- `none`: Disables Stage 0 baseline transpilation.

### CLI Output
After each migration, the CLI displays:
- C and Rust line counts
- `gcc`, `rustc`, and `cargo` compilation times
- Formatted generated `.rs` source code
- Side-by-side C vs. Rust I/O comparison for every test case
- Links to the generated `.md` and `.json` reports in `reports/`

## Running Tests

```bash
pytest -v
```
