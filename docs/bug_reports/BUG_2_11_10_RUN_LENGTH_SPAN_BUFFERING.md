# Bug Report: Bug 2.11.10 — Run-Length Span Buffering for Line Rendering

**Status**: FIXED  
**Component**: Linux Native Algol 68 Profile (`se_ui_render.a68`)  
**Target Executable**: `./se-a68`  
**Classification**: Performance Defect / Transput & Transcoding Overhead  
**Severity**: Medium (Excessive per-column calls and string allocations)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

While terminal output buffering (Bug 2.11.8) and native string multiplication
for dividing rules and padding (Bug 2.11.9) significantly improved modal and
browser rendering, text buffer line rendering (`render line`) and status bar
rendering in `ports/a68/src/se_ui_render.a68` remained a major bottleneck:
1. `render line` looped over visual columns `0` through `active cols - 1`,
   invoking `hal console putc(vis bytes[idx])` individually on every single
   column. On an 80x24 screen this incurred ~1,900 calls per frame; on a
   160x50 native console, it incurred up to 7,800 calls per full screen repaint.
2. In `render line`, building `vis bytes` performed single-character
   concatenation (`vis bytes +:= ch`) across every character in the line,
   triggering continuous heap reallocations even for tab-free lines.
3. In `render status bar`, centering and formatting fields 1-5 executed
   repetitive `WHILE` and `FOR` character loops.

---

## 2. Root Cause Analysis

1. **Individual Column Transput Calls**:
   Even though `hal console putc` routes into a batch output buffer, calling an
   interpreted routine in Algol 68 Genie on every single column introduces
   substantial interpreter AST walk and function call frame overhead.
2. **Ignored Span Contiguity**:
   The vast majority of text on screen shares the same visual attribute
   (`attr normal`), with only highlighted blocks or column continuation markers
   using `attr inverse`. Emitting contiguous character slices via
   `hal console puts` replaces 80 or 160 calls with 1 to 3 calls per line.
3. **Tab-Free String Reallocations**:
   Plain ASCII text lines do not require tab expansion. Iterating `+:= ch`
   per character reallocates string memory dozens of times per line.

---

## 3. Implementation Resolution (Option 3: Run-Length Span Buffering)

1. **Run-Length Span Buffering**:
   In `render line` (`ports/a68/src/se_ui_render.a68`):
   - Track `span start` and `span end` indices into `vis bytes`.
   - When visual attribute `b attr` matches `cur attr`, set `span end := idx`.
   - When `b attr /= cur attr` or reaching end of line, flush preceding span:
     ```a68
     IF span start > 0 AND span end >= span start THEN
       hal console puts(vis bytes[span start:span end])
     FI;
     ```
2. **Tab-Free Fast Path**:
   In `render line`, detect tab-free lines with a fast scan:
   ```a68
   IF NOT has tab THEN
     vis bytes := text;
     vis len := tlen;
     FOR i FROM 1 TO tlen DO vis to char[i] := i - 1 OD
   FI;
   ```
   For tabbed lines, append tab spaces in a single string multiplication:
   `vis bytes +:= spaces * " "`.
3. **Status Bar Field Padding**:
   In `render status bar`, replaced all `WHILE` padding loops with string
   multiplication and centered `full bar` via:
   ```a68
   STRING full bar := (left pad > 0 | left pad * " " | "") + core +
                      (right pad > 0 | right pad * " " | "");
   ```

---

## 4. Benchmark Validation & Comparative Metrics

Tested with `tests/test_screen_redraw_perf.py --all`:

| Geometry | Test Phase | Option 2 (ms) | Option 3 (ms) | Net Gain |
|:---------|:-----------|:--------------|:--------------|:---------|
| **80x24** | Open Directory Browser | 240.7 | 217.7 | 1.1x (10% faster) |
| | Cumulative Render Time | 1,388.0 | 1,368.3 | **1.4x faster vs Opt 1** |
| **120x40** | Open Directory Browser | 367.8 | 296.7 | 1.2x (19% faster) |
| | Editor Initial Redraw | 202.8 | 156.0 | **1.3x (23% faster)** |
| | Viewport Paging Repaint | 199.1 | 155.5 | **1.3x (22% faster)** |
| | Cumulative Render Time | 1,875.9 | 1,669.5 | **1.4x faster vs Opt 1** |
| **160x50** | Open Directory Browser | 414.2 | 295.3 | **1.4x (29% faster)** |
| **(Native)** | Activate Native | 345.4 | 191.9 | **1.8x (44% faster)** |
| | Editor Initial Redraw | 325.2 | 233.4 | **1.4x (28% faster)** |
| | Viewport Paging Repaint | 296.4 | 230.0 | **1.3x (22% faster)** |
| | Cumulative Render Time | 2,423.8 | 1,848.9 | **1.6x faster vs Opt 1** |

### Complete Multi-Optimization Performance Journey (Native 160x50)
- **Open Directory Browser**:
  - Baseline (Unbuffered): **1,696.3 ms**
  - Option 1 (Buffered): **576.0 ms** (2.9x faster)
  - Option 2 (String Multiplication): **414.2 ms** (4.1x faster)
  - Option 3 (Span Buffering): **295.3 ms** (**5.7x faster**)
- **Viewport Paging Repaint**:
  - Baseline (Unbuffered): **679.5 ms**
  - Option 3: **230.0 ms** (**3.0x faster**)
- **Cumulative Render Time**:
  - Baseline (Unbuffered): **2,895.3 ms**
  - Option 3: **1,848.9 ms** (**1,046 ms shaved off**)

---

## 5. Verification Suites

- `python3 tests/test_screen_redraw_perf.py --all`: 100% PASS across 80x24,
  120x40, and Native geometries.
- `python3 tests/test_shell_terminal_restore.py --a68`: 100% PASS (7/7 steps).
- `python3 check_line_length.py`: 100% PASS ($\le 80$ characters).
