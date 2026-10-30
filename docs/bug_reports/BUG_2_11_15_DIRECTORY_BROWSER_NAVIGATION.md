# Bug Report: Bug 2.11.15 — Directory Slashes & Interactive Navigation

**Status**: FIXED  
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

## 3. Implementation Details & Resolution

1. Updated `scan filtered files` to test each entry with `file is directory`:
   - Formatted all subdirectories with trailing slashes (`/`).
   - Prepended `../` when `dir` is not at filesystem root (`/`).
   - Sorted subdirectories alphabetically using Quicksort.
   - Sorted regular files alphabetically using Quicksort.
   - Merged subdirectories first, followed by regular files.
2. In `ui browser workspace`:
   - Dynamically formatted active directory path into the title banner
     (`OPEN FILE (DIRECTORY - /path/to/dir)`).
   - In grid highlight mode: on `<Enter>`, if the selected item is `../` or ends
     with `/`, invoked `set pwd`, updated `current dir := get pwd`, reloaded
     file list, reset `cur page := 0` and `grid sel := 0`, and set
     `need render := TRUE`.
   - In text box input: on `<Enter>`, if the entered path is a directory (or
     ends in `/`), traversed into that directory without closing the browser.
   - Rendered dynamic mode hint `[TAB]=Edit Name  [Enter]=OK` when grid is
     focused and `[TAB]=Select File          ` when text field is active.
   - Synchronized `input buf` with highlighted cell upon Tab and arrow moves.

---

## 4. Verification

Validated via `tests/test_directory_navigation.py --a68`:
- Verified presence of `../`, `subdir_a/`, `subdir_b/`, and `file_root.txt`.
- Verified Tab toggles highlight mode with `[TAB]=Edit Name  [Enter]=OK`.
- Verified arrow navigation to `subdir_a/` and traversal via `<Enter>`.
- Verified listing files within subdirectory (`child_a1.txt`, `child_a2.txt`).
- Verified navigation back to parent directory via `../`.
- Verified text box path entry and navigation (`subdir_b/`).
- Verified opening file inside subdirectory.
- Result: 100% PASS across all directory navigation assertions.
