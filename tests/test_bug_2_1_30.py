#!/usr/bin/env python3
"""Regression test for Bug 2.1.30: Hardware cursor hidden on loading modal.

Verifies that DRAW_LOADING_SCREEN, DRAW_PROGRESS_MODAL, and
UPDATE_LOAD_PROGRESS in src/core/ui_browser.asm hide the hardware terminal
cursor so that it is never visible at the end of the line counter.
"""
import os
import sys
import time

PROJECT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_bug_2_1_30():
    start_time = time.time()
    print("[*] Testing Bug 2.1.30: Hardware cursor hidden on loading modal...",
          flush=True)

    asm_file = os.path.join(PROJECT_DIR, "src", "core", "ui_browser.asm")
    with open(asm_file, "r", encoding="utf-8") as f:
        src = f.read()

    # Step 1: Verify DRAW_LOADING_SCREEN re-hides cursor after status bar
    print("[*] Step 1: Checking DRAW_LOADING_SCREEN cursor re-hide...",
          flush=True)
    dls_pos = src.find("\nDRAW_LOADING_SCREEN:\n")
    if dls_pos == -1:
        print("[-] Step 1: DRAW_LOADING_SCREEN definition not found.",
              flush=True)
        return False
    dls_body = src[dls_pos:dls_pos + 1200]
    rsb_pos = dls_body.find("CALL RENDER_STATUS_BAR")
    if rsb_pos == -1:
        print("[-] Step 1: RENDER_STATUS_BAR not found in DRAW_LOADING_SCREEN. "
              f"Buffer: {repr(dls_body[:200])}", flush=True)
        return False
    after_rsb = dls_body[rsb_pos:rsb_pos + 200]
    if "CALL TERM_HIDE_CURSOR" not in after_rsb:
        print("[-] Step 1: TERM_HIDE_CURSOR missing after RENDER_STATUS_BAR. "
              f"Buffer: {repr(after_rsb)}", flush=True)
        return False
    print("[+] Step 1: DRAW_LOADING_SCREEN cursor re-hide verified.",
          flush=True)

    # Step 2: Verify DRAW_PROGRESS_MODAL hides cursor during modal setup
    print("[*] Step 2: Checking DRAW_PROGRESS_MODAL cursor hiding...",
          flush=True)
    dpm_pos = src.find("\nDRAW_PROGRESS_MODAL:\n")
    if dpm_pos == -1:
        print("[-] Step 2: DRAW_PROGRESS_MODAL definition not found.",
              flush=True)
        return False
    dpm_body = src[dpm_pos:dpm_pos + 400]
    if "CALL TERM_HIDE_CURSOR" not in dpm_body:
        print("[-] Step 2: TERM_HIDE_CURSOR missing from DRAW_PROGRESS_MODAL. "
              f"Buffer: {repr(dpm_body)}", flush=True)
        return False
    print("[+] Step 2: DRAW_PROGRESS_MODAL cursor hiding verified.", flush=True)

    # Step 3: Verify UPDATE_LOAD_PROGRESS hides cursor at line counter end
    print("[*] Step 3: Checking UPDATE_LOAD_PROGRESS line counter cursor...",
          flush=True)
    ulp_pos = src.find("\nUPDATE_LOAD_PROGRESS:\n")
    if ulp_pos == -1:
        print("[-] Step 3: UPDATE_LOAD_PROGRESS definition not found.",
              flush=True)
        return False
    ulp_body = src[ulp_pos:ulp_pos + 1400]
    pdw_pos = ulp_body.find("CALL PRINT_DEC_WORD")
    if pdw_pos == -1:
        print("[-] Step 3: PRINT_DEC_WORD not found in UPDATE_LOAD_PROGRESS. "
              f"Buffer: {repr(ulp_body[:200])}", flush=True)
        return False
    after_pdw = ulp_body[pdw_pos:pdw_pos + 200]
    if "CALL TERM_HIDE_CURSOR" not in after_pdw:
        print("[-] Step 3: TERM_HIDE_CURSOR missing after PRINT_DEC_WORD. "
              f"Buffer: {repr(after_pdw)}", flush=True)
        return False
    print("[+] Step 3: UPDATE_LOAD_PROGRESS cursor hiding verified.",
          flush=True)

    elapsed = time.time() - start_time
    print(f"[+] All Bug 2.1.30 tests PASSED in {elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    if not test_bug_2_1_30():
        sys.exit(1)
