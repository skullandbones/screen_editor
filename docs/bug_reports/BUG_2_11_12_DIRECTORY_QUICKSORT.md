# Bug Report: Bug 2.11.12 — Quadratic Selection Sort in Directory File Scanner

**Status**: FIXED  
**Component**: Linux Native Algol 68 Profile (`se_ui_browser.a68`)  
**Target Executable**: `./se-a68`  
**Classification**: Performance Defect / Algorithmic Complexity ($O(N^2)$)  
**Severity**: Medium (Latency scaling quadratically in large directories)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

When opening the Open File or Save File directory browser dialogs
(`ui browser workspace` in `ports/a68/src/se_ui_browser.a68`), the routine
`scan filtered files` scans the target directory and sorts filenames
alphabetically.
In previous versions, sorting was performed via a nested `FOR` loop:
```a68
FOR i FROM 1 TO count - 1 DO
  FOR j FROM i + 1 TO count DO
    IF filtered[i] > filtered[j] THEN
      STRING tmp = filtered[i];
      filtered[i] := filtered[j];
      filtered[j] := tmp
    FI
  OD
OD;
```
For directories containing hundreds of files (e.g., 200–500 files), this
$O(N^2)$ algorithm executed between 20,000 and 125,000 iterations in interpreted
Algol 68 code, introducing perceptible CPU delays before displaying the
browser frame.

---

## 2. Root Cause Analysis

1. **Quadratic Algorithmic Complexity ($O(N^2)$)**:
   A selection/bubble sort performs $(N \times (N-1)) / 2$ comparisons and
   conditional swaps. As directory sizes grow linearly, sorting time grows
   quadratically.
2. **Interpreter AST Walk Overhead**:
   In Algol 68 Genie (`a68g`), each inner loop iteration evaluates relational
   operators, bounds checks, and string assignments through the interpreter
   engine. On larger repositories, sorting dominated the startup time of the
   directory workspace.

---

## 3. Implementation Resolution (Option 5: In-Place Quicksort)

An in-place recursive Quicksort (`qsort`) was implemented in
`ports/a68/src/se_ui_browser.a68`:
```a68
PROC qsort = (REF [] STRING arr, INT low, INT high) VOID: (
  IF low < high THEN
    INT i := low, j := high;
    STRING pivot = arr[(low + high) % 2];
    WHILE i <= j DO
      WHILE arr[i] < pivot DO i +:= 1 OD;
      WHILE arr[j] > pivot DO j -:= 1 OD;
      IF i <= j THEN
        STRING tmp = arr[i];
        arr[i] := arr[j];
        arr[j] := tmp;
        i +:= 1;
        j -:= 1
      FI
    OD;
    IF low < j THEN qsort(arr, low, j) FI;
    IF i < high THEN qsort(arr, i, high) FI
  FI
);

IF count > 1 THEN
  qsort(filtered, 1, count)
FI;
```
- Replaces $O(N^2)$ comparisons with $O(N \log N)$ average-case partitioning.
- Operates in-place on `filtered` slice without auxiliary heap allocation.
- Uses middle-element pivot selection `(low + high) % 2` to avoid worst-case
  behavior on already-sorted directory listings.

---

## 4. Benchmark Validation & Comparative Metrics

Tested with `tests/test_screen_redraw_perf.py --all`:

| Geometry | Phase | Opt 4 | Opt 5 (Quicksort) | Net Gain |
|:---------|:------|:------|:------------------|:---------|
| **80x24** | Directory Open | 218.0 ms | **201.5 ms** | **8% faster** |
| | Cumulative | 1,348.4 ms | **1,317.0 ms** | **1.4x vs Opt 1** |
| **120x40** | Directory Open | 296.5 ms | **269.0 ms** | **9% faster** |
| | Cumulative | 1,680.3 ms | **1,470.9 ms** | **1.6x vs Opt 1** |
| **160x50** | Directory Open | 296.7 ms | **269.6 ms** | **9% faster** |
| (Native) | Cumulative | 1,861.9 ms | **1,839.5 ms** | **1.6x vs Opt 1** |

### Complete Multi-Optimization Performance Journey (Open Directory Browser)
- **80x24**:
  - Baseline (Unbuffered): **668.4 ms**
  - Option 1 (Buffering): **488.8 ms**
  - Option 2 (String Multiplication): **240.7 ms**
  - Option 3 (Span Buffering): **217.7 ms**
  - Option 4 (Incremental Rendering): **218.0 ms**
  - Option 5 (Quicksort): **201.5 ms** (**3.3x faster than baseline**)
- **120x40**:
  - Baseline (Unbuffered): **1,216.9 ms**
  - Option 1 (Buffering): **566.0 ms**
  - Option 2 (String Multiplication): **367.8 ms**
  - Option 3 (Span Buffering): **296.7 ms**
  - Option 4 (Incremental Rendering): **296.5 ms**
  - Option 5 (Quicksort): **269.0 ms** (**4.5x faster than baseline**)
- **160x50 (Native)**:
  - Baseline (Unbuffered): **1,696.3 ms**
  - Option 1 (Buffering): **576.0 ms**
  - Option 2 (String Multiplication): **414.2 ms**
  - Option 3 (Span Buffering): **295.3 ms**
  - Option 4 (Incremental Rendering): **296.7 ms**
  - Option 5 (Quicksort): **269.6 ms** (**6.2x faster than baseline**)

---

## 5. Verification Suites

- `python3 tests/test_screen_redraw_perf.py --all`: 100% PASS across 80x24,
  120x40, and Native geometries.
- `python3 tests/test_shell_terminal_restore.py --a68`: 100% PASS (7/7 steps).
- `python3 check_line_length.py`: 100% PASS ($\le 80$ characters).
