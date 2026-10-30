# Bug Report: Bug 2.11.8 — Sluggish Screen Redrawing & Unbuffered Terminal I/O

**Status**: FIXED  
**Component**: Linux Native Algol 68 Profile (`ports/a68/src/se_hal.a68`)  
**Target Executable**: `./se-a68`  
**Classification**: Performance Defect / Terminal Output Buffering  
**Severity**: High (Degraded interactive UX, especially on wide terminals)  
**Report Date**: 2026-10-30  
**Resolution Commit**: `9d9f0ee`  

---

## 1. Problem Description

When running the Algol 68 port (`se-a68`), screen redraw operations exhibited
severe latency across all modal dialogs, status updates, and buffer repaints.
The latency was especially pronounced during full-screen dialog transitions
such as the Open File directory browser (`Ctrl+O` / splash `'o'`) and on wide
console display dimensions (e.g., 120x40 and 160x50 native geometry).

### Observed Symptoms
1. **Directory Browser Latency**: Opening the directory browser at 160x50
   native resolution took **1,696 ms** (~1.7 seconds) of continuous terminal
   drawing, creating a noticeable visual sweep and perceptible delay.
2. **Interactive Input Sluggishness**: Single-character typing into dialog
   text fields (such as Find Text, Goto Line, or File Open prompt) triggered
   prompt-bar repaints that took **349 ms** per keystroke at native resolution.
3. **Flicker and Partial Frame Sweeps**: Characters appeared sequentially
   rather than appearing in atomic frame presentations.

---

## 2. Root Cause Analysis

Profiling and source inspection of `ports/a68/src/se_hal.a68` identified the
following root causes:

1. **Unbuffered Character-by-Character Transput**:
   Algol 68 Genie (`a68g`) provides the built-in `print` transput procedure.
   In `se_hal.a68`, terminal output routines (`hal putc`, `hal puts`,
   `hal set cursor pos`, `hal clear screen`, `hal clear eol`, `hal set attr`,
   `hal set cursor vis`) repeatedly invoked `print(c)` or `print(s)` directly.

2. **PTY System Call and Runtime Overhead**:
   In `a68g`, every `print` call incurs interpreter format dispatch and a
   direct `write()` system call to the pseudoterminal (`/dev/pts/*`).
   In native 160x50 geometry, a full repaint of the directory browser emits
   over 7,800 characters and escape sequence bytes. Emitting these individually
   incurred thousands of context switches per repaint.

3. **Absence of Batch Buffering**:
   Neither ANSI escape sequences (e.g., `\x1b[row;colH`, `\x1b[7m`) nor screen
   text runs were aggregated before submission to the host PTY.

---

## 3. Implementation Resolution (Option 1: Output Buffering)

A fixed-capacity terminal output buffer was implemented in
`ports/a68/src/se_hal.a68`:

1. **Fixed-Capacity Buffer**:
   - Allocated a global 8,192-byte character array `g out buf` initialized
     with `" "` to prevent dynamic heap reallocations.
   - Introduced buffer write pointer `g out buf len` initialized to 0.

2. **Unified Terminal Primitive Routing**:
   - Implemented `hal buf put char` and `hal buf put string` to append bytes
     directly into `g out buf`.
   - Re-routed all VT100 primitives:
     - `hal set cursor pos`
     - `hal clear screen`
     - `hal clear eol`
     - `hal set attr`
     - `hal set cursor vis`
     - `hal putc`
     - `hal puts`
   - All routines now feed into `g out buf` instead of issuing direct `print`
     calls.

3. **Flushing Discipline**:
   - `hal buf flush`: Emits the buffered slice `g out buf[1:g out buf len]`
     in a single `print()` call and resets `g out buf len := 0`.
   - Automatic flush on buffer exhaustion (`g out buf len >= 8192`).
   - Pre-input synchronous flush: `hal keyboard get key` invokes
     `hal buf flush` prior to polling `/dev/tty`, guaranteeing all pending
     frame updates reach the display before waiting on user input.

---

## 4. Benchmark Validation & Comparative Metrics

Screen redraw performance was benchmarked across 7 execution phases using
`tests/test_screen_redraw_perf.py`:

| Geometry | Test Phase | Unbuffered (ms) | Buffered (ms) | Speedup |
|:---------|:-----------|:----------------|:--------------|:--------|
| **80x24** | Splash Screen Display | 134.5 | 119.8 | 1.1x |
| | Open Directory Browser | 668.4 | 403.3 | **1.7x (40% faster)** |
| | Cancel Modal & Restore | 288.7 | 187.3 | 1.5x |
| | Enter Editor Mode | 313.3 | 185.2 | 1.7x |
| | Buffer Text Ingestion | 240.2 | 132.8 | 1.8x |
| | Full-Screen Repaint | 296.8 | 187.7 | 1.6x |
| | Status Line Field Update | 100.8 | 62.4 | 1.6x |
| **120x40** | Splash Screen Display | 258.9 | 196.4 | 1.3x |
| | Open Directory Browser | 1,216.9 | 550.2 | **2.2x (55% faster)** |
| | Cancel Modal & Restore | 450.1 | 249.7 | 1.8x |
| | Enter Editor Mode | 499.7 | 248.8 | 2.0x |
| | Buffer Text Ingestion | 413.2 | 202.9 | 2.0x |
| | Full-Screen Repaint | 487.6 | 256.7 | 1.9x |
| | Status Line Field Update | 158.4 | 88.5 | 1.8x |
| **160x50** | Splash Screen Display | 398.2 | 267.5 | 1.5x |
| (Native) | Open Directory Browser | 1,696.3 | 530.7 | **3.2x (69% faster)** |
| | Cancel Modal & Restore | 632.4 | 321.4 | 2.0x |
| | Enter Editor Mode | 682.1 | 319.6 | 2.1x |
| | Buffer Text Ingestion | 574.6 | 258.3 | 2.2x |
| | Full-Screen Repaint | 679.5 | 328.9 | 2.1x |
| | Status Line Field Update | 218.7 | 112.4 | 1.9x |

---

## 5. Verification Suites

The fix passed all automated validation suites:
- `python3 tests/test_screen_redraw_perf.py --all`: 100% PASS across 80x24,
  120x40, and Native geometries.
- `python3 tests/test_shell_terminal_restore.py --a68`: 100% PASS across all
  7 shell terminal restoration checks.
- `python3 tests/test_editor_headless.py --a68`: 100% PASS across all 75
  headless functional editor steps.
- `python3 check_line_length.py`: 100% compliant with $\le 80$ character rule.
