# Bug Report: Bug 2.11.14 — Directory Browser Top-Justified & Missing Framing

**Status**: OPEN  
**Component**: Linux Native Algol 68 (`ports/a68/src/se_ui_browser.a68`)  
**Target Executable**: `./se-a68`  
**Classification**: UI/UX Conformance Defect / Layout Centering  
**Severity**: Medium (Visual non-conformance with Design System §3 & §11)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

When opening Tier 1 directory workspaces (Open File, Save File, Insert File,
Save Block) via `ui browser workspace` in `ports/a68/src/se_ui_browser.a68`,
rendering is top-justified at row 1 without dynamic vertical centering or
margin tilde (`~`) padding. Additionally, the title banner begins on row 1
with a single double rule (`=`) below it on row 2, omitting the mandatory
framing double rule above the title line.

When executed with `python3 tests/test_directory_navigation.py --a68`, the suite
asserts:
```text
Tier 1 browser must be vertically centered with margin tildes (found
non-centered content on Row 1): '~                            OPEN FILE
(DIRECTORY)                              '
```

---

## 2. Root Cause Analysis

1. **Top Justification (Anti-Pattern 11)**:
   In `ui browser workspace`, `cur row` is initialized to 0 and immediately
   incremented to row 1 for the title banner. The routine fails to compute
   `top_pad := (active_text_rows - 4 - body_rows) / 2` or render leading
   column 0 margin tildes (`~`).
2. **Missing Framing Double Rule**:
   Section 3 and Section 14.1 of `docs/UI_UX_DESIGN.md` mandate that full-screen
   workspace headers must be framed above and below by continuous double
   horizontal rules (`=`). The current implementation emits a double rule only
   below the title line.
3. **Hardcoded Row Indexing in In-Place Cell Rendering**:
   In `render single cell`, row coordinates are computed as `3 + gr`, which
   assumes top-justified fixed offsets rather than dynamically offsetting from
   `top_pad + 4`.

---

## 3. Required Resolution

1. Calculate `body_rows := file_area_rows + prompt_rows`.
2. Compute `top_pad := (active_text_rows - 4 - body_rows) % 2` when
   `active_text_rows > 4 + body_rows`, else 0.
3. Render margin tildes (`~`) on all rows from 1 to `top_pad`.
4. Emit double rule (`=`) at `top_pad + 1`.
5. Emit centered title banner at `top_pad + 2`.
6. Emit double rule (`=`) at `top_pad + 3`.
7. Position directory grid starting at `top_pad + 4`.
8. Render trailing margin tildes (`~`) from the end of the body to
   `active_text_rows`.
9. Update `render single cell` to place cells at `top_pad + 4 + gr`.
