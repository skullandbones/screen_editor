# Bug Report: Bug 2.7.3 — Open Screen Missing Prompt Label Highlighting

**Status**: RESOLVED (Bug 2.7.98)  
**Component**: Linux Native Python (`ports/python/se/ui.py`)  
**Target Executable**: `ports/python/bin/se` (`se-py`)  
**Classification**: Visual & UI/UX Standards Defect  
**Severity**: Low / Cosmetic (Deviation from UI/UX Design System §7.9, §15.3)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Resolved in `ports/python/se/ui.py`  

---

## 1. Problem Description

In `ports/python/se/ui.py` (`render_browser`), the Tier 1 Directory Browser
violates UI/UX standards in prompt label highlighting:
- According to `docs/UI_UX_DESIGN.md` §7.9 and §15.3, the prompt label
  `"Enter filename to open:"` must be rendered in ANSI inverse video (`\x1b[7m`)
  while in default Text Input Mode (before `<Tab>` is pressed).
- In `se-py`, the prompt label is formatted as plain text without ANSI inverse
  formatting escape sequences.

---

## 2. Root Cause Analysis

In `ports/python/se/ui.py` lines 457–467:
```python
prompt_prefix = pad_str + f"  Enter filename to {verb}: ["
...
prompt_line = f"{prompt_prefix}{visible_text}]{mode_hint}"
```
The string `prompt_prefix` does not embed `\x1b[7m` before the label or
`\x1b[0m` before ` [`. Consequently, the prompt label is emitted in standard
normal video.

---

## 3. Test Reproduction

Run `tests/test_directory_navigation.py --python`:
```text
[*] Running directory navigation test for Profile 7 (se-py)...
    [!] Profile 7 (se-py) FAILED: Prompt label 'Enter filename to open:'
        must be highlighted in inverse video (\x1b[7m):
b'...\x1b[15;1H~    Enter filename to open: [   ]  [TAB]=Select File'
```
Assertion failure: Step 2d fails because `\x1b[7mEnter filename to open:`
is missing from the output stream.
