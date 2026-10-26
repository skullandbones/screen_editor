#!/usr/bin/env python3
"""Regression test for Bug 2.1.29: Hardware cursor smearing elimination.

Verifies that RENDER_SCREEN, RENDER_CURRENT_LINE, and RENDER_STATUS_BAR bracket
rendering with TERM_HIDE_CURSOR and TERM_SHOW_CURSOR.
"""
import os
import sys

PROJECT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_bug_2_1_29():
    print("[*] Testing Bug 2.1.29: Hardware cursor smearing elimination...",
          flush=True)

    asm_file = os.path.join(PROJECT_DIR, "src", "core", "ui_render.asm")
    with open(asm_file, "r", encoding="utf-8") as f:
        src = f.read()

    # 1. Verify RENDER_SCREEN bracketing
    print("[*] Step 1: Checking RENDER_SCREEN cursor bracketing...", flush=True)
    rs_pos = src.find("\nRENDER_SCREEN:\n")
    assert rs_pos != -1, "[-] Step 1: RENDER_SCREEN definition not found"
    rs_body = src[rs_pos:rs_pos + 1800]
    assert "CALL TERM_HIDE_CURSOR" in rs_body, (
        "[-] Step 1: TERM_HIDE_CURSOR missing from RENDER_SCREEN"
    )
    assert "JP TERM_SHOW_CURSOR" in rs_body, (
        "[-] Step 1: TERM_SHOW_CURSOR missing from RENDER_SCREEN exit"
    )
    print("[+] Step 1: RENDER_SCREEN cursor bracketing verified.", flush=True)

    # 2. Verify RENDER_CURRENT_LINE bracketing
    print("[*] Step 2: Checking RENDER_CURRENT_LINE cursor bracketing...",
          flush=True)
    rcl_pos = src.find("\nRENDER_CURRENT_LINE:\n")
    assert rcl_pos != -1, "[-] Step 2: RENDER_CURRENT_LINE not found"
    rcl_body = src[rcl_pos:rcl_pos + 8000]
    assert "CALL TERM_HIDE_CURSOR" in rcl_body, (
        "[-] Step 2: TERM_HIDE_CURSOR missing from RENDER_CURRENT_LINE"
    )
    assert "JP TERM_SHOW_CURSOR" in rcl_body, (
        "[-] Step 2: TERM_SHOW_CURSOR missing from RENDER_CURRENT_LINE exit"
    )
    print("[+] Step 2: RENDER_CURRENT_LINE cursor bracketing verified.",
          flush=True)

    # 3. Verify RENDER_STATUS_BAR bracketing
    print("[*] Step 3: Checking RENDER_STATUS_BAR cursor bracketing...",
          flush=True)
    rsb_pos = src.find("\nRENDER_STATUS_BAR:\n")
    assert rsb_pos != -1, "[-] Step 3: RENDER_STATUS_BAR not found"
    rsb_body = src[rsb_pos:rsb_pos + 12000]
    assert "CALL TERM_HIDE_CURSOR" in rsb_body, (
        "[-] Step 3: TERM_HIDE_CURSOR missing from RENDER_STATUS_BAR"
    )
    assert "JP TERM_SHOW_CURSOR" in rsb_body, (
        "[-] Step 3: TERM_SHOW_CURSOR missing from RENDER_STATUS_BAR exit"
    )
    print("[+] Step 3: RENDER_STATUS_BAR cursor bracketing verified.",
          flush=True)

    print("[+] All Bug 2.1.29 regression checks PASSED!", flush=True)
    return True


if __name__ == "__main__":
    if not test_bug_2_1_29():
        sys.exit(1)
