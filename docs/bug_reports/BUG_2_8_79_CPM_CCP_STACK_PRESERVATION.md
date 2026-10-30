# Bug Report: Bug 2.8.79 — CP/M CCP Stack Preservation & Progress Shielding

**Status**: RESOLVED  
**Component**: Memory Architecture & Audit (`check_ccp.py`, `file_io.c`)  
**Target Executable**: `SEC.COM`, `SE.COM`, `SE_NEXT.COM`  
**Classification**: Memory Safety & CCP Integrity Defect  
**Severity**: High (Progress Modal Corruption `\x1b[203;1H` and RomWBW Reboot)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

During automated execution of `tests/test_sanity.py --sec` Step 9
(`sec 2.TXT`), file loading failed with terminal corruption followed by an
unexpected RomWBW hardware reset:

```text
[*] Step 9: Verifying CLI file load, status bar & contents (sec 2.TXT)...
Snippet: b'| File: C:2.TXT | Line: 1 | Please wait... |\x1b[203;1H\x1b[0m...'
[-] Step 9: Timed out waiting for Line 1/2.
```

The cursor positioning escape code `\x1b[203;1H` placed the terminal cursor
at row 203, far outside standard 24-row boundaries. Immediately thereafter,
an unhandled interrupt or corrupted return address caused RomWBW emulator
reboot (`+++ BAD INT @0547`).

Furthermore, while `check_ccp.py` audited static `BSS_END <= 0xD000` to verify
that binary code and uninitialized buffers did not encroach upon the CP/M
Console Command Processor (`0xD000..0xD7FF`), the audit tool completely
neglected to validate runtime stack pointer boundaries (`LOCAL_STACK` and
`REGISTER_SP`).

---

## 2. Root Cause Analysis

1. **High BSS Stack Collision with Progress Variables**:
   In `src/core/file_io.c`, `s_prog_top` and `s_prog_left` were defined as
   static uninitialized variables placed at the very top of BSS (`$CF84` and
   `$CF85`). With `REGISTER_SP = 0xD000`, only 116 bytes of stack space existed
   between `BSS_END` (`$CF8C`) and the base of CCP (`0xD000`). Deep nested call
   chains during `file_load()` pushed stack frames downward across `$CF8C`,
   clobbering `s_prog_top` ($CF84) with 198 (`0xC6`). On the subsequent
   `draw_progress_tick(lines)` call, `modal_draw_row_centered(s_prog_top + 4)`
   calculated row $198 + 5 = 203$, emitting `\x1b[203;1H` and corrupting return
   frames.

2. **Absence of Stack Pointer Boundary Audit in `check_ccp.py`**:
   `check_ccp.py` inspected only `BSS_END`. When stack pointer pragmas
   (`REGISTER_SP`) or assembly labels (`LOCAL_STACK`) are configured, no check
   existed to verify that the initial stack pointer resides at or below
   `0xD000`, creating the risk of unflagged stack splatting over CCP.

---

## 3. Solution Architecture

1. **Elimination of High BSS Progress Variables (`src/core/file_io.c`)**:
   Removed static `s_prog_top` and `s_prog_left` from BSS. `draw_progress_tick`
   and `draw_progress_modal` now compute row and column offsets dynamically
   from `g_active_rows` and `g_active_cols` using local automatic variables:
   ```c
   uint8_t top = (uint8_t)(((g_active_rows - 7) / 2) + 1);
   uint8_t left = (uint8_t)(((g_active_cols - 50) / 2) + 1);
   ```
   This permanently eliminates progress coordinate vulnerability to stack
   frame overwrites.

2. **Stack Pointer Boundary Audit Enhancement (`check_ccp.py`)**:
   Enhanced `audit_ccp_headroom()` in `check_ccp.py` to parse `LOCAL_STACK`,
   `REGISTER_SP`, and `__register_sp`. The tool now audits that
   `stack_top <= ccp_base (0xD000)` and outputs:
   ```text
   Stack Pointer Top : 0xD000 [Stack has not splatted over CCP]
   ```
   If stack boundaries exceed `ccp_base`, `check_ccp.py` flags an explicit
   `FAIL` verdict.

3. **Automated Verification Suite (`tests/test_ccp_stack_preservation.py`)**:
   Implemented a dedicated 5-step automated regression suite validating
   static stack boundaries for `SE.COM`, `SE_NEXT.COM`, and `SEC.COM`, negative
   detection for simulated CCP stack penetration, and runtime CP/M emulator
   integrity.

---

## 4. Verification & Test Results

- `python3 check_ccp.py SEC.COM`: PASS (+59 B CCP headroom, stack at `0xD000`).
- `python3 check_ccp.py SE.COM`: PASS (+2,304 B headroom, stack at `0xB2FC`).
- `python3 check_ccp.py SE_NEXT.COM`: PASS (+0 B headroom, stack at `0xBB8A`).
- `python3 tests/test_ccp_stack_preservation.py`: All 5 steps PASSED in 36.41s.
- `python3 tests/test_sanity.py --sec`: All 9 steps PASSED in 52.58s.
- `python3 check_line_length.py`: All files strictly <= 80 characters.
