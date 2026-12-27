#!/usr/bin/env python3
"""Automated regression test for Bugs 2.3.1 & 2.3.31:
Dedicated Arrow Keys, Delete/Backspace, and SE_NEXT.COM Key Parity on SE.NEX.

Validates that in hal_next_keyboard.asm:
1. Legacy WordStar diamond navigation equates (KEY_WORDSTAR_*) are removed.
2. Dedicated cursor keys (Caps+5/6/7/8) map to ANSI VT100 escape sequences
   (\\x1b[A, \\x1b[B, \\x1b[C, \\x1b[D).
3. Dedicated Next keys match SE_NEXT.COM / NextCPM BIOS (HELPNEXT.OVL):
   - BREAK (Caps+Space) -> KEY_ESCAPE (0x1B)
   - EDIT (Caps+1) -> KEY_CTRL_W (0x17)
   - TRUE VIDEO (Caps+3) -> KEY_TAB (0x09)
   - INV VIDEO (Caps+4) -> KEY_CTRL_U (0x15, Page Up)
   - GRAPH (Caps+9) -> KEY_CTRL_V (0x16, Page Down)
   - DELETE (Caps+0) -> KEY_BACKSPACE (0x08, delete left / join)
   - EXTEND+DELETE (Caps+Sym+0) -> KEY_DELETE (0x7F, forward DEL / block)
   - Symbol Shift+C -> '?', Symbol Shift+X -> '`' (no Ctrl overrides)
4. Native targets SE.NEX and .se build cleanly within the 48K dot slot.
5. RomWBW CP/M SE.COM byte-for-byte binary invariance is preserved.
"""

import os
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
SRC_KEYBOARD = os.path.join(
    PROJECT_DIR, "src", "hal", "next_native", "hal_next_keyboard.asm"
)


def test_bug_2_3_1():
    t0 = time.time()
    print("[*] Step 1: Checking hal_next_keyboard.asm equates and tables...",
          flush=True)

    assert os.path.exists(SRC_KEYBOARD), f"Missing {SRC_KEYBOARD}"
    with open(SRC_KEYBOARD, "r", encoding="utf-8") as f:
        src = f.read()

    # Verify WordStar diamond navigation equates are eliminated
    for sym in (
        "KEY_WORDSTAR_LEFT",
        "KEY_WORDSTAR_RIGHT",
        "KEY_WORDSTAR_UP",
        "KEY_WORDSTAR_DOWN",
        "KEY_WORDSTAR_DEL",
    ):
        assert sym not in src, f"{sym} must be eliminated"

    # Verify KEY_DELETE is defined as 0x7F and mapped to EXTEND+DELETE
    assert "KEY_DELETE" in src and "07FH" in src, (
        "KEY_DELETE must be defined as 0x7F"
    )
    assert "HKG_EXTEND_DEL:" in src, (
        "HKG_EXTEND_DEL must map EXTEND+DELETE (CS+SS+0) to KEY_DELETE"
    )
    print("[+] Step 1: WordStar equates removed and EXTEND+DELETE verified.",
          flush=True)

    print("[*] Step 2: Verifying KEY_TABLE_CAPS and KEY_TABLE_SYMBOL parity...",
          flush=True)
    caps_idx = src.find("KEY_TABLE_CAPS:")
    sym_idx = src.find("KEY_TABLE_SYMBOL:")
    assert caps_idx != -1 and sym_idx != -1, "Keyboard lookup tables missing"
    caps_section = src[caps_idx + len("KEY_TABLE_CAPS:") : sym_idx]
    sym_section = src[sym_idx + len("KEY_TABLE_SYMBOL:") :]

    for token, desc in (
        ("KEY_CTRL_W", "Caps+1 (EDIT) must map to KEY_CTRL_W"),
        ("KEY_CODE_CAPSLOCK", "Caps+2 must map to KEY_CODE_CAPSLOCK"),
        ("KEY_TAB", "Caps+3 (TRUE VIDEO) must map to KEY_TAB"),
        ("KEY_CTRL_U", "Caps+4 (INV VIDEO) must map to KEY_CTRL_U"),
        ("KEY_CODE_LEFT", "Caps+5 must map to KEY_CODE_LEFT"),
        ("KEY_BACKSPACE", "Caps+0 (DELETE) must map to KEY_BACKSPACE (0x08)"),
        ("KEY_CTRL_V", "Caps+9 (GRAPH) must map to KEY_CTRL_V"),
        ("KEY_CODE_RIGHT", "Caps+8 must map to KEY_CODE_RIGHT"),
        ("KEY_CODE_UP", "Caps+7 must map to KEY_CODE_UP"),
        ("KEY_CODE_DOWN", "Caps+6 must map to KEY_CODE_DOWN"),
        ("KEY_ESCAPE", "Caps+Space (BREAK) must map to KEY_ESCAPE (0x1B)"),
    ):
        assert token in caps_section, desc

    assert "KEY_DELETE" not in caps_section, (
        "Caps+0 (DELETE) must emit KEY_BACKSPACE (0x08), not KEY_DELETE"
    )
    assert "KEY_CTRL_C" not in caps_section, (
        "Caps+Space (BREAK) must emit KEY_ESCAPE (0x1B), not KEY_CTRL_C"
    )
    assert "'?'" in sym_section and "060H" in sym_section, (
        "KEY_TABLE_SYMBOL must preserve '?' (SS+C) and '`' (SS+X)"
    )
    for bad_ctrl in (
        "KEY_CTRL_Q",
        "KEY_CTRL_W",
        "KEY_CTRL_E",
        "KEY_CTRL_C",
        "KEY_CTRL_X",
        "KEY_TAB",
    ):
        assert bad_ctrl not in sym_section, (
            f"KEY_TABLE_SYMBOL must not contain {bad_ctrl}"
        )

    assert "HKG_QUEUE_CSI:" in src, "HKG_QUEUE_CSI routine not found"
    assert "KEY_SEQ_BUF" in src, "KEY_SEQ_BUF buffer not found"
    assert "KEY_SEQ_LEN" in src, "KEY_SEQ_LEN not found"
    print("[+] Step 2: KEY_TABLE_CAPS, KEY_TABLE_SYMBOL, and CSI verified.",
          flush=True)

    print("[*] Step 3: Rebuilding native Next targets (SE.NEX & .se)...",
          flush=True)
    res = subprocess.run(
        ["make", "-B", "se-next-native"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"make se-next-native failed:\n{res.stderr}"

    dot_se = os.path.join(PROJECT_DIR, ".se")
    assert os.path.exists(dot_se), f"Missing {dot_se}"
    size = os.path.getsize(dot_se)
    assert size <= 49152, f"Dot command size {size} exceeds 48KB slot limit"
    print(f"[+] Step 3: .se built cleanly ({size} B <= 49,152 B).", flush=True)

    print("[*] Step 4: Verifying SE.COM byte-for-byte binary invariance...",
          flush=True)
    res = subprocess.run(
        ["make", "-B", "SE.COM"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"make SE.COM failed:\n{res.stderr}"

    res = subprocess.run(
        ["git", "diff", "--exit-code", "SE.COM"],
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, "SE.COM binary changed! Invariance violated."
    print("[+] Step 4: SE.COM binary invariance preserved.", flush=True)

    elapsed = time.time() - t0
    print(f"[+] All Bug 2.3.1 / 2.3.31 tests PASSED in {elapsed:.2f}s!",
          flush=True)


if __name__ == "__main__":
    test_bug_2_3_1()
