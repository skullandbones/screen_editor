# Bug Report: Bug 2.9.2 — Open Screen Missing Prompt Label Highlighting

**Status**: RESOLVED  
**Component**: Linux Native Pascal (`ports/pascal/src/SeUiBrowser.pas`)  
**Target Executable**: `./se-pas`  
**Classification**: Visual & UI/UX Standards Defect  
**Severity**: Low / Cosmetic (Deviation from UI/UX Design System §7.9, §15.3)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

In `ports/pascal/src/SeUiBrowser.pas` (`RenderBrowserPrompt`), the Tier 1
Directory Browser violates UI/UX standards in prompt label highlighting:
- According to `docs/UI_UX_DESIGN.md` §7.9 and §15.3, the prompt label
  `"Enter filename to open:"` must be rendered in ANSI inverse video (`\x1b[7m`)
  while in default Text Input Mode (before `<Tab>` is pressed).
- In `se-pas`, the prompt label is emitted in standard/normal video (`\x1b[0m`)
  without inverse video highlighting.

---

## 2. Root Cause Analysis

In `ports/pascal/src/SeUiBrowser.pas` lines 191–225:
```pascal
promptLbl := '  Enter filename to open: [';
promptLine := promptLbl;
...
HalConsolePuts(promptLine);
```
`RenderBrowserPrompt` constructs `promptLine` as a plain string without
emitting `HalConsoleSetAttr(ATTR_INVERSE)` before `Enter filename to open:` and
`HalConsoleSetAttr(ATTR_NORMAL)` before ` [`.

---

## 3. Test Reproduction

Run `tests/test_directory_navigation.py --pascal`:
```text
[*] Running directory navigation test for Profile 9 (se-pas)...
    [!] Profile 9 (se-pas) FAILED: Prompt label 'Enter filename to open:'
        must be highlighted in inverse video (\x1b[7m):
b'...\x1b[15;1H~    Enter filename to open: [   ]  [TAB]=Select File'
```
Assertion failure: Step 2d fails because `\x1b[7mEnter filename to open:`
is not emitted by the renderer.

---

## 4. Remediation & Validation

In `ports/pascal/src/SeUiBrowser.pas` (`RenderBrowserPrompt`):
1. Separated the prompt label, box characters, and mode hint into distinct
   variables without embedding ` [` or leading spaces in `promptLbl`.
2. Emitted `HalConsolePuts('  ')`, `HalConsoleSetAttr(ATTR_INVERSE)`,
   `HalConsolePuts(promptLbl)`, `HalConsoleSetAttr(ATTR_NORMAL)`, followed by
   `' ['`, `boxStr`, and `modeHint`.
3. Adjusted cursor locating offset to properly account for label length.
4. Validated with `tests/test_directory_navigation.py --pascal` passing Step 2d.

