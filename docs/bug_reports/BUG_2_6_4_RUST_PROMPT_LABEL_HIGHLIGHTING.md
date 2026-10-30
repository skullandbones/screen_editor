# Bug Report: Bug 2.6.4 — Open Screen Missing Prompt Label Highlighting

**Status**: OPEN  
**Component**: Linux Native Rust (`ports/rust/src/ui_browser.rs`)  
**Target Executable**: `./se-rs`  
**Classification**: Visual & UI/UX Standards Defect  
**Severity**: Low / Cosmetic (Deviation from UI/UX Design System §7.9, §15.3)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

In `ports/rust/src/ui_browser.rs` (`render_browser_prompt`), the Tier 1
Directory Browser violates UI/UX standards in prompt label highlighting:
- According to `docs/UI_UX_DESIGN.md` §7.9 and §15.3, the prompt label
  `"Enter filename to open:"` must be rendered in ANSI inverse video (`\x1b[7m`)
  while in default Text Input Mode (before `<Tab>` is pressed).
- In `se-rs`, the prompt label is emitted in standard/normal video (`\x1b[0m`)
  without inverse video highlighting.

---

## 2. Root Cause Analysis

In `ports/rust/src/ui_browser.rs` lines 114–140:
```rust
let mut prompt_line = String::from(prompt_lbl);
...
hal_console_puts(&prompt_line);
```
`render_browser_prompt` concatenates `prompt_lbl` into a plain `String` buffer
without wrapping label text in `hal_console_set_attr(ATTR_INVERSE)` /
`hal_console_set_attr(ATTR_NORMAL)`.

---

## 3. Test Reproduction

Run `tests/test_directory_navigation.py --rust`:
```text
[*] Running directory navigation test for Profile 6 (se-rs)...
    [!] Profile 6 (se-rs) FAILED: Prompt label 'Enter filename to open:'
        must be highlighted in inverse video (\x1b[7m):
b'...\x1b[15;1H~    Enter filename to open: [   ]  [TAB]=Select File'
```
Assertion failure: Step 2d fails because `\x1b[7mEnter filename to open:`
is not emitted by the renderer.
