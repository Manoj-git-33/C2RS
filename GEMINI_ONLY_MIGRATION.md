# C2RS Gemini-only migration update

## Code-generation policy

- Gemini is the only component that generates Rust source code.
- Single-file migration uses the original C source, Clang analysis, and Gemini migration plan.
- Multi-file migration uses the original `.c`/`.h` files, per-file static analysis, and dependency graph as Gemini input.
- No C2Rust or native libclang transpiler baseline is generated or passed into Gemini.

## Tools retained

- Clang/libclang: C parsing and static analysis only.
- GCC: compile and run the original C program for differential testing.
- `rustc`/Cargo: compile generated Rust.
- Gemini: migration planning, Rust generation, and supported repair steps.

## Configuration

Copy `.env.example` to `.env` and set `GEMINI_API_KEY`. The `.env` file is intentionally not included in the project archive.

## Verification status of this archive

All Python files passed `python -m compileall`. The full pytest suite could not be executed in the packaging environment because the `clang` Python package (`libclang`) is not installed and package installation was unavailable. Install dependencies from `requirements.txt` in your development environment, then run `pytest -v`.
