# Bug Report: Bug 2.11.16 — Open Screen Inverted Prompt Label Defect

**Status**: FIXED  
**Component**: Linux Native Algol 68 (`ports/a68/src/se_ui_browser.a68`)  
**Target Executable**: `./se-a68`  
**Classification**: Visual & UI/UX Standards Defect  
**Severity**: Medium (Deviation from UI/UX Design System §7.9, §15.3)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

In `ports/a68/src/se_ui_browser.a68` (`ui browser workspace`), the Tier 1
Directory Browser violates UI/UX standards in prompt label highlighting:
1. **Prompt Label Highlighting Omission**:
   According to `docs/UI_UX_DESIGN.md` §7.9 and §15.3, the prompt label
   `"Enter filename to open:"` must be rendered in ANSI inverse video
   (`\x1b[7m`) while in default Text Input Mode (before `<Tab>` is pressed).
   Instead, the label is rendered in normal video.
2. **Text Entry Box Inversion**:
   In `se-a68`, `hal console set attr(attr inverse)` is erroneously wrapped
   around the 20-character text box contents rather than around `prompt lbl`,
   causing the interior of the bracketed input field `[ ... ]` to be inverted
   in inverse video (`b"[\x1b[7m"`), contrary to the specification where the
   input field must remain in normal video with a visible hardware cursor.
3. **Title Horizontal Centering**:
   The title banner `OPEN FILE (DIRECTORY - ...)` must remain horizontally
   centered within $\le 4$ characters margin variance rather than offset or
   right-justified.

---

## 2. Root Cause Analysis

In `ports/a68/src/se_ui_browser.a68` lines 420–438:
```algol68
hal console puts("  " + prompt lbl + "[");
IF NOT focus grid THEN
  hal console set attr(attr inverse)
FI;
...
hal console puts(disp str);
IF NOT focus grid THEN
  hal console set attr(attr normal)
FI;
hal console puts("]");
```
1. `prompt lbl` is emitted before inverse video is activated.
2. Inverse video is enabled directly prior to `disp str` inside `[...]`,
   inverting the text box characters.
3. `disp str` is reset to normal attribute only upon emitting the closing
   bracket `]`.

---

## 3. Resolution & Verification

1. Updated `ports/a68/src/se_ui_browser.a68` to wrap `prompt lbl` in
   `hal console set attr(attr inverse)` / `hal console set attr(attr normal)`
   when `focus grid = FALSE`.
2. Emitted the bracketed input text field `[ ... ]` in standard normal video,
   preserving hardware cursor visibility inside the field.
3. Adjusted cursor locate column to account for the space between the prompt
   label and `[`.
4. Verified via `tests/test_directory_navigation.py --a68`: Step 2d passed!
5. Verified shell restoration via `tests/test_shell_terminal_restore.py --a68`.
