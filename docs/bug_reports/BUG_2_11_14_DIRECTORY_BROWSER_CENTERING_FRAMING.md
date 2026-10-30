# Bug Report: Bug 2.11.14 — Directory Browser Top-Justified & Missing Framing

**Status**: FIXED  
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

## 3. Implementation Resolution

1. In `ports/a68/src/se_ui_browser.a68`, computed body rows and dynamic top
   padding:
   ```a68
   INT prompt rows := 2;
   IF total pages > 1 THEN prompt rows +:= 1 FI;
   IF b mode = browser mode save OR
      b mode = browser mode save block THEN prompt rows +:= 1 FI;
   INT file area rows = grid rows + 1;
   INT body rows = file area rows + prompt rows;
   top pad := (active text rows > 4 + body rows |
               (active text rows - 4 - body rows) % 2 | 0);
   ```
2. Rendered top margin tildes (`~`) on lines `1..top pad` with `clear eol`.
3. Rendered full-width framing double rule at `top pad + 1`.
4. Rendered centered title banner at `top pad + 2`.
5. Rendered full-width framing double rule at `top pad + 3`.
6. Positioned file grid starting at `top pad + 4`.
7. Rendered bottom margin tildes on rows `prompt row + 1..active text rows`.
8. Updated `render single cell` to compute row index as `top pad + 4 + gr`.

---

## 4. Verification

Validated via `python3 tests/test_directory_navigation.py --a68`:
- Asserted `screen[0].strip() == "~"` [PASS].
- Asserted `title_row > 1` (row 4) [PASS].
- Asserted double rule above title row (`screen[title_row - 1]`) [PASS].
- Asserted double rule below title row (`screen[title_row + 1]`) [PASS].
- Audited line lengths via `python3 check_line_length.py` [PASS].
