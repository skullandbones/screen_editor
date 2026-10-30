# Bug Report: Bug 2.11.15 — Directory Slashes & Interactive Navigation

**Status**: OPEN  
**Component**: Linux Native Algol 68 (`ports/a68/src/se_ui_browser.a68`)  
**Target Executable**: `./se-a68`  
**Classification**: Functional Defect / Directory Traversal  
**Severity**: High (Inability to traverse directory hierarchies in browser)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

In `ports/a68/src/se_ui_browser.a68` (`scan filtered files` and
`ui browser workspace`), the directory browser does not support interactive
directory traversal or subdirectory formatting:
1. Subdirectories are listed without the trailing slash indicator (`/`) required
   by Section 14.2 of `docs/UI_UX_DESIGN.md`.
2. The parent directory entry (`../`) is omitted entirely when browsing
   non-root directories.
3. The browser title header displays static `OPEN FILE (DIRECTORY)` without
   displaying the active directory path context.
4. Pressing `<Enter>` while highlighted on a directory entry (or submitting a
   directory path ending in `/` in the text box) fails to traverse directories,
   attempting instead to open the directory as a regular document.

---

## 2. Root Cause Analysis

1. **Subdirectory Detection Omission**:
   `scan filtered files` uses `getdirectory(dir)` without classifying entries
   using the prelude procedure `file is directory(path)`. All entries are
   appended as bare filenames without trailing `/`.
2. **Explicit Exclusion of Parent (`..`)**:
   Line 66 explicitly excludes `..` (`IF fn /= "." AND fn /= ".." THEN`),
   preventing the parent directory from being included in the grid.
3. **No Traversal Logic in Key Handlers**:
   In `ui browser workspace`, pressing `<Enter>` in grid highlight mode
   immediately sets `in browser := FALSE` and returns the filename, rather
   than checking whether the entry is a directory and updating `current dir`.
   Similarly, text box submission treats all input as file paths.

---

## 3. Required Resolution

1. Update `scan filtered files` to test each entry with `file is directory`:
   - Append `/` to all subdirectory names.
   - Prepend `../` when `dir` is not at filesystem root.
2. In `ui browser workspace`:
   - Track `current dir` and format the active directory path into the title
     banner (e.g. `OPEN FILE (DIRECTORY - /path/to/dir)`).
   - In grid highlight mode: on `<Enter>`, if the selected item is `../` or ends
     with `/`, update `current dir`, reload file list, reset `cur page := 0` and
     `grid sel := 0`, and keep `in browser := TRUE`.
   - In text box input: on `<Enter>`, if the entered path is a directory (or
     ends in `/`), navigate into that directory without closing the browser.
