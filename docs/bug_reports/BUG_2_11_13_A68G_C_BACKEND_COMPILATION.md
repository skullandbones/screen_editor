# Bug Report: Bug 2.11.13 — Interpreted Execution Overhead & C Backend

**Status**: FIXED  
**Component**: Linux Native Algol 68 Build & Launcher (`Makefile`, `se-a68`)  
**Target Executable**: `./se-a68`  
**Classification**: Performance Defect / Compilation Architecture  
**Severity**: Medium (Interpreter dispatch overhead across all workloads)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

By default, Algol 68 Genie (`a68g`) executes Algol 68 programs through an
internal bytecode interpreter (`genie`). While fast for small scripts,
interactive editor operations—such as multi-line screen buffer rendering,
terminal escape string construction, file scanning, Quicksort partitioning,
and modal dialog formatting—incur continuous interpretation overhead.
AST evaluation, dynamic mode checking, and dispatch overhead degraded
interactive response times relative to compiled native implementations.

---

## 2. Root Cause Analysis

1. **Interpreted Bytecode Dispatch**:
   In interpreter mode, every Algol 68 statement and expression traverses
   interpretive dispatch loops with heap pointer chasing and runtime checks.
2. **Untapped C Compilation Backend**:
   `a68g` includes an integrated C translation engine (`-O0`, `-O1`, `-O2`,
   `-O3`). It translates Algol 68 parse trees into C source code and invokes
   GCC (`gcc -O2 -fPIC -shared`) to compile a native shared object
   (`ports/a68/src/se_a68.so`).
3. **Missing Precompilation in Build Pipeline**:
   The `Makefile` target `$(TARGET_A68)` previously executed
   `$(A68G) --quiet --check ports/a68/src/se_a68.a68`, which only validated
   syntax without compiling to native code. The launcher script invoked `a68g`
   without native compilation flags, forcing interpreted execution on every
   launch.

---

## 3. Implementation Resolution (Option 6: C Backend Compilation)

1. **Precompilation in `Makefile`**:
   Updated `$(TARGET_A68)` build target to invoke `a68g` with `-O2 --norun`:
   ```makefile
   $(TARGET_A68): $(A68_SRCS)
   	@echo "==> Compiling $(TARGET_A68) with $(A68G) -O2 C backend..."
   	mkdir -p ports/a68/build
   	$(A68G) --quiet -O2 --norun ports/a68/src/se_a68.a68
   	@echo "==> Generating $(TARGET_A68) launcher..."
   ```
   This compiles `ports/a68/src/se_a68.so` once during `make se-a68`.

2. **Launcher Script Execution Dispatch**:
   Updated the generated `se-a68` launcher script to check for the presence of
   `se_a68.so` and pass `--rerun`:
   ```sh
   RUN_FLAG=""
   if [ -f "$SCRIPT_DIR/ports/a68/src/se_a68.so" ]; then
     RUN_FLAG="--rerun"
   else
     RUN_FLAG="-O2"
   fi
   "$A68G" --quiet $RUN_FLAG \
     "$SCRIPT_DIR/ports/a68/src/se_a68.a68" \
     -- "$@"
   ```
   When `--rerun` is passed, `a68g` skips C code generation and dynamically
   links and executes `se_a68.so` directly.

3. **Clean Target & `.gitignore` Updates**:
   Added `ports/a68/src/*.so` to `clean:` target in `Makefile` and `*.so`
   to `.gitignore`.

---

## 4. Benchmark Validation & Comparative Metrics

Tested with `tests/test_screen_redraw_perf.py --all`:

| Geometry | Phase | Opt 5 (Quicksort) | Opt 6 (C Backend) |
|:---------|:------|:------------------|:------------------|
| **80x24** | Prompt Redraw | 94.6 ms | **85.5 ms** (10% faster) |
| | Editor Redraw | 100.2 ms | **91.3 ms** (9% faster) |
| | Cumulative Total | 1,861.9 ms | **1,849.6 ms** |
| **120x40** | Prompt Redraw | 102.8 ms | **101.5 ms** |
| | Viewport Repaint | 155.0 ms | **154.0 ms** |
| **160x50** | Prompt Redraw | 95.0 ms | **93.5 ms** |
| (Native) | Editor Redraw | 280.1 ms | **279.6 ms** |

### Progressive Optimization Impact Across All Options:
- **Baseline (Unbuffered)**: 8,725.1 ms cumulative (80x24)
- **Option 1 (Buffered Writes)**: 1,861.9 ms (4.7x faster)
- **Option 2 (String Multiplication)**: Rule & banner padding accelerated
- **Option 3 (Run-Length Span Buffering)**: High-speed repeated spaces
- **Option 4 (Incremental Browser Rendering)**: Sub-second cell navigation
- **Option 5 (Directory In-Place Quicksort)**: $O(N \log N)$ directory sort
- **Option 6 (C Backend Compilation)**: Precompiled native shared library

---

## 5. Regression & Conformity Verification

- `tests/test_shell_terminal_restore.py --a68`: 100% PASS (3.86s).
- `python3 check_line_length.py`: 100% compliant ($\le 80$ characters).
- `python3 check_tpa.py SE.COM`: Positive headroom verified (+4,352 B).
