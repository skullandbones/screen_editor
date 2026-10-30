# Bug Report: Bug 2.8.78 — CP/M CCP Headroom Restoration via Render Guards

**Status**: RESOLVED  
**Component**: CP/M-80 C Profile (`src/core/ui_render.c`)  
**Target Executable**: `SEC.COM`  
**Classification**: Memory Architecture & CCP Preservation Defect  
**Severity**: Critical (Overwrote CCP by 2,535 Bytes; Exit Crash / Stack Hang)  
**Report Date**: 2026-10-30  
**Resolution Commit**: Pending  

---

## 1. Problem Description

Following the integration of upstream commits `e2240cc` (Configuration Manager
dynamic title centering and bracket formatting) and `2b6ac3b` (canonical 22-line
Help screen keybinding table), the CP/M-80 C binary `SEC.COM` suffered severe
memory overflow. The runtime memory footprint (`BSS_END`) expanded beyond the
CP/M Console Command Processor (CCP) base address (`0xD000`), completely
destroying CCP preservation:

```text
================================================================================
   CP/M CCP (Console Command Processor) Integrity & Headroom Audit
================================================================================
  Target Binary     : SEC.COM (53,964 bytes)
  Load Origin       : 0x0100
  Code + Data End   : 0xD3CC (Max Safe: 0xC9E5)
  Page Align Margin : 52 bytes remaining before next 256-byte page
  BSS Allocation    : 0xD3CC .. 0xD9E7 (1,563 bytes)
--------------------------------------------------------------------------------
  CCP Base Boundary : 0xD000 (53,248)
  Runtime Memory Top: 0xD9E7 (55,783)
  CCP Headroom      : -2,535 bytes [CRITICAL: CCP OVERWRITTEN!]
--------------------------------------------------------------------------------
  VERDICT: [ FAIL ] OVERFLOW: Runtime memory penetrates 2535 bytes into CCP!
================================================================================
```

When runtime memory exceeds `0xD000`, the Z80 execution stack (initialized at
`REGISTER_SP = 0xD000`) pushes stack frames directly into active `.data` and
`.bss` allocations, causing unpredictable variable corruption, erratic cursor
jumps, and system crashes upon returning to CP/M.

---

## 2. Root Cause Analysis

Two independent upstream changes in `src/core/ui_render.c` intended for native
Linux (`se-linux`) caused binary bloat under the `sccz80` CP/M C compiler:
1. **Dynamic Configuration Manager Buffers (`s_cfg_line_bufs[11][80]`)**:
   Commit `e2240cc` replaced the compact static string table `s_cfg_lines`
   with an unbanked two-dimensional array `s_cfg_line_bufs[11][80]`. In the
   CP/M memory map, this single structure injected 880 bytes directly into
   unbanked BSS, accompanied by heavy `snprintf("%*s...")` formatting routines
   that added hundreds of bytes to the `.text` segment.
2. **Canonical 22-Line Help Screen Table Expansion**:
   Commit `2b6ac3b` replaced the compact 18-line Help string array with 13
   full-width 78-character string literals padded with 10–18 spaces per line.
   Under `sccz80`, string literals are stored uncompressed in the `.rodata`
   segment, injecting over 700 bytes of redundant space padding into the
   binary image.

---

## 3. Remediation & Implementation Details

Conditional compilation guards (`#ifdef __CPM__` / `#ifndef __CPM__`) were
introduced in `src/core/ui_render.c` to preserve the native Linux improvements
while maintaining strict CP/M CCP preservation:
1. **Configuration Manager Branching**:
   - Under `#ifdef __CPM__`, retain the static, compact pointer array
     `s_cfg_lines[11]` and static string options formatted with canonical
     bracket enclosures.
   - Under `#else`, preserve the dynamic `s_cfg_line_bufs[11][80]` and runtime
     centering logic for native POSIX systems.
2. **Help Screen String Table Branching**:
   - Under `#ifdef __CPM__`, retain the compact 22-line `s_help_lines` table,
     avoiding wide whitespace padding in string literals.
   - Under `#else`, preserve the full-width padded layout for native systems.
3. **Line Length Standardization**:
   - All split strings and macro guards were audited to ensure strict
     conformance to $\le 80$ characters per line.

---

## 4. Verification Evidence

1. **Line Length Audit**:
   `python3 check_line_length.py src/core/ui_render.c` passed cleanly.
2. **CCP Integrity Audit**:
   `python3 check_ccp.py SEC.COM` passed with positive headroom:
   ```text
   Target Binary     : SEC.COM (52,215 bytes)
   Code + Data End   : 0xCCF7 (Max Safe: 0xCD6B)
   BSS Allocation    : 0xCCF7 .. 0xCF8C (661 bytes)
   CCP Base Boundary : 0xD000 (53,248)
   Runtime Memory Top: 0xCF8C (53,132)
   CCP Headroom      : +116 bytes [CCP 100% PRESERVED]
   VERDICT           : [ PASS ] Headroom: +116 B
   ```
3. **Configuration Layout Verification**:
   `python3 tests/test_sec_config_layout.py` passed all 4 steps.
4. **Screen Tour Golden Parity**:
   `python3 tests/test_screen_tour.py --sec --compare`
   `tests/golden_screen_tour.txt` passed 17/17 steps with 100% golden parity.
