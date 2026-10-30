#!/usr/bin/env python3
"""Regression test for Bug 2.1.31: Search & Replace Modals Line Widths.

Verifies that STR_FIND_POPUP_KEYS and STR_REPLACE_POPUP_KEYS in
src/core/plugin_mgr.asm and docs/UI_UX_DESIGN.md adhere to exact 50-column
dialog box boundaries and use canonical action verb footers.
"""
import os
import re
import sys
import time

PROJECT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_bug_2_1_31():
    start_time = time.time()
    print("[*] Testing Bug 2.1.31: Search & Replace Modals Line Widths...",
          flush=True)

    asm_file = os.path.join(PROJECT_DIR, "src", "core", "plugin_mgr.asm")
    with open(asm_file, "r", encoding="utf-8") as f:
        src = f.read()

    # Step 1: Verify STR_FIND_POPUP_KEYS is exactly 50 chars
    print("[*] Step 1: Checking STR_FIND_POPUP_KEYS line length...", flush=True)
    m = re.search(r'STR_FIND_POPUP_KEYS:\s*\n\s*DB\s+"([^"]+)"', src)
    if not m:
        print("[-] Step 1: STR_FIND_POPUP_KEYS definition not found.",
              flush=True)
        return False
    find_keys = m.group(1)
    if len(find_keys) != 50:
        print(f"[-] Step 1: STR_FIND_POPUP_KEYS length is {len(find_keys)}, "
              f"expected 50. Buffer: {repr(find_keys)}", flush=True)
        return False
    if not (find_keys.startswith("|") and find_keys.endswith("|")):
        print(f"[-] Step 1: STR_FIND_POPUP_KEYS framing invalid: "
              f"{repr(find_keys)}", flush=True)
        return False
    print(f"[+] Step 1: STR_FIND_POPUP_KEYS verified (len={len(find_keys)}).",
          flush=True)

    # Step 2: Verify STR_REPLACE_POPUP_KEYS is exactly 50 chars and has action
    # verb
    print("[*] Step 2: Checking STR_REPLACE_POPUP_KEYS action verb and "
          "length...", flush=True)
    m = re.search(r'STR_REPLACE_POPUP_KEYS:\s*\n\s*DB\s+"([^"]+)"', src)
    if not m:
        print("[-] Step 2: STR_REPLACE_POPUP_KEYS definition not found.",
              flush=True)
        return False
    rep_keys = m.group(1)
    if len(rep_keys) != 50:
        print(f"[-] Step 2: STR_REPLACE_POPUP_KEYS length is {len(rep_keys)}, "
              f"expected 50. Buffer: {repr(rep_keys)}", flush=True)
        return False
    if "[Enter]=Replace" not in rep_keys:
        print("[-] Step 2: STR_REPLACE_POPUP_KEYS missing [Enter]=Replace. "
              f"Buffer: {repr(rep_keys)}", flush=True)
        return False
    print(f"[+] Step 2: STR_REPLACE_POPUP_KEYS verified (len={len(rep_keys)}).",
          flush=True)

    # Step 3: Verify all 50-col bordered lines in plugin_mgr.asm are <= 50 chars
    print("[*] Step 3: Auditing all boxed modal string lengths in "
          "plugin_mgr.asm...", flush=True)
    boxed_lines = re.findall(r'DB\s+"([|+].*?[|+])"', src)
    for line in boxed_lines:
        if len(line) != 50:
            print(f"[-] Step 3: Boxed modal line has invalid length "
                  f"{len(line)}: {repr(line)}", flush=True)
            return False
    print(f"[+] Step 3: Audited {len(boxed_lines)} boxed lines: all exactly "
          "50 chars.", flush=True)

    # Step 4: Verify UI_UX_DESIGN.md wireframe alignment
    print("[*] Step 4: Checking UI_UX_DESIGN.md wireframe line lengths...",
          flush=True)
    doc_file = os.path.join(PROJECT_DIR, "docs", "UI_UX_DESIGN.md")
    with open(doc_file, "r", encoding="utf-8") as f:
        doc_src = f.read()
    if "| [Enter]=Find  [Tab]=Toggle Case   [ESC]=Cancel |" not in doc_src:
        print("[-] Step 4: Find Text wireframe not updated in UI_UX_DESIGN.md.",
              flush=True)
        return False
    if "Replace Text Modal Dialog (50 cols x 7 rows):" not in doc_src:
        print("[-] Step 4: Replace Text wireframe missing from "
              "UI_UX_DESIGN.md.", flush=True)
        return False
    print("[+] Step 4: UI_UX_DESIGN.md wireframe alignment verified.",
          flush=True)

    elapsed = time.time() - start_time
    print(f"[+] All Bug 2.1.31 tests PASSED in {elapsed:.2f}s!", flush=True)
    return True


if __name__ == "__main__":
    if not test_bug_2_1_31():
        sys.exit(1)
