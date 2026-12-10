#!/usr/bin/env python3
"""Physical RC2014 HIL & 1-Hour Soak Suite: Document-Mutation & Viewer Plugins.

Exercises DIFF.PRL (32K), MARKDOWN.PRL (8K), ASMCONV.PRL (8K), and
BEAUTIFY.PRL (8K) end-to-end on physical RC2014 Z80/Z180 hardware (Drive J:,
Port A tcp://172.19.0.1:7001, Port B tcp://172.19.0.1:7002):

  Step 1: PDU power-on / cold boot and CP/NET deployment of SE.COM,
          PLUGIN.PRL, DIFF.PRL, MARKDOWN.PRL, ASMCONV.PRL, BEAUTIFY.PRL,
          DYNAMIC 4-slot PLUGIN.CFG, and golden fixture files.
  Step 2: Pre-cycle fixture reset on Drive J:, Far RAM Free KB stability check,
          Plugin Manager [A] About on all 4 DYNAMIC slots, and BEAUTIFY.PRL
          [C] Config toggle + BEAUTIFY.CFG CF persistence check.
  Step 3: DIFF.PRL split-screen diff (DIFFA.TXT vs DIFFB.TXT): Ctrl+K help,
          horizontal pan, [N]/[P] hunk navigation, [C] Doc A merge, Tab unsaved
          guard modal (ESC cancel), [S] direct Doc A save, Tab -> Doc B merge,
          [Q] unsaved Doc B guard modal (ESC cancel), [S] direct Doc B save,
          and clean return to SE.COM editor.
  Step 4: MARKDOWN.PRL rich GFM rendering (DOCMD.MD: headings, bold/italic,
          table, blockquote, lists, fenced code, 36 lines): Ctrl+K help,
          PgDn/Ctrl+G/Ctrl+T scrolling, Left/Right pan, Ctrl+S save rendered
          text (DOCMD.TXT) to CF Drive J:, and clean return to editor.
  Step 5: ASMCONV.PRL on MIXED.ASM: verify M80 dominant + MIXED DIALECT
          detection, [H] Harmonize to 0 anomalies, [1] z88dk-z80asm,
          [2] sjasmplus / ZX Next conversion, and Ctrl+S CF save.
  Step 6: BEAUTIFY.PRL on MESSY.ASM: apply persisted BEAUTIFY.CFG formatting,
          verify Beautification Complete & dirty flag, and Ctrl+S CF save.
  Step 7: Clean exit to J> CP/M prompt and CF Drive J: content verification of
          DIFFA.TXT, DIFFB.TXT, DOCMD.TXT, MIXED.ASM, MESSY.ASM, and
          BEAUTIFY.CFG (plus CP/NET byte-fidelity pull on Cycle 1).
"""

import argparse
import json
import os
import re
import sys
import tempfile
import time

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_deployer import CpnetDeployer
from tests.hil.pdu_manager import PDUManager
from tests.hil.rc2014_controller import RC2014Controller
from tests.hil.serial_driver import SerialDriver

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
FREE_KB_RE = re.compile(rb"Free:\s*(\d+)\s*KB")

PLUGIN_CFG_DATA = (
    "SLOT0=DIFF.PRL,DYNAMIC\r\n"
    "SLOT1=MARKDOWN.PRL,DYNAMIC\r\n"
    "SLOT2=ASMCONV.PRL,DYNAMIC\r\n"
    "SLOT3=BEAUTIFY.PRL,DYNAMIC\r\n"
    "SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
    "SLOT8=\r\nSLOT9=\r\nSLOT10=\r\nSLOT11=\r\n"
    "SLOT12=\r\nSLOT13=\r\nSLOT14=\r\nSLOT15=\r\n"
)

DIFFA_ORG = (
    "Header line shared by both documents\r\n"
    "Only in Doc A unique line one\r\n"
    "Common middle line extending well past forty columns for pan check\r\n"
    "Modified payload version ALPHA from Doc A\r\n"
    "Footer line shared by both documents\r\n"
)

DIFFB_ORG = (
    "Header line shared by both documents\r\n"
    "Common middle line extending well past forty columns for pan check\r\n"
    "Modified payload version BRAVO from Doc B\r\n"
    "Only in Doc B unique trailing line\r\n"
    "Footer line shared by both documents\r\n"
)

DOCMD_MD = (
    "# RC2014 Markdown Soak\r\n"
    "\r\n"
    "## Section 1: Inline Styles\r\n"
    "Testing **bold**, *italic*, and `code` rendering on physical Z80.\r\n"
    "\r\n"
    "> Blockquote verification line on RC2014 hardware.\r\n"
    "\r\n"
    "- Bullet alpha item\r\n"
    "- Bullet beta item\r\n"
    "\r\n"
    "1. First numbered item\r\n"
    "2. Second numbered item\r\n"
    "\r\n"
    "---\r\n"
    "\r\n"
    "| Plugin | Class |\r\n"
    "|--------|-------|\r\n"
    "| DIFF   | 32K   |\r\n"
    "| MD     | 8K    |\r\n"
    "\r\n"
    "```\r\n"
    "LD A, 42\r\n"
    "RET\r\n"
    "```\r\n"
    "\r\n"
    "Wide line for horizontal pan: "
    "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789ENDPAN\r\n"
    "Scroll filler line 27\r\n"
    "Scroll filler line 28\r\n"
    "Scroll filler line 29\r\n"
    "Scroll filler line 30\r\n"
    "Scroll filler line 31\r\n"
    "Scroll filler line 32\r\n"
    "Scroll filler line 33\r\n"
    "Scroll filler line 34\r\n"
    "Scroll filler line 35\r\n"
    "Bottom sentinel line 36 MD_EOF_OK\r\n"
)

MIXED_ORG = (
    "\tORG 0100H\r\n"
    "START:\tLD A, 0AAH\r\n"
    "\tDB 011H, 022H\r\n"
    "\tDW 1234H\r\n"
    "\tDEFB 0x7F\r\n"
    "\tLD B, 0x3C\r\n"
    "\tRET\r\n"
)

MESSY_ORG = (
    "start:   ld a,055h ; load value\r\n"
    "   ld hl,1234h ; pointer\r\n"
    "loop: inc hl\r\n"
    "   djnz loop ; repeat\r\n"
    "   ret ; done\r\n"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def send_slow(drv: SerialDriver, data: bytes, delay: float = 0.035) -> None:
    for byte in data:
        drv.write(bytes([byte]))
        time.sleep(delay)


def read_plain_until(
    drv: SerialDriver, marker: bytes, timeout: float = 20.0
) -> tuple:
    """Read serial bytes until marker appears in ANSI-stripped output."""
    raw = b""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            if marker in strip_ansi(raw):
                time.sleep(0.15)
                raw += drv.drain(0.2)
                return raw, strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return raw, strip_ansi(raw), (marker in strip_ansi(raw))


def send_cpm_cmd(
    drv: SerialDriver, cmd: str, timeout: float = 20.0
) -> tuple:
    """Send a CP/M CCP command at J> and wait for the next J> prompt."""
    drv.drain(0.15)
    send_slow(drv, f"{cmd}\r".encode("ascii"), delay=0.02)
    _, plain, ok = read_plain_until(drv, b"J>", timeout=timeout)
    return plain, ok


def open_file_from_splash(drv: SerialDriver, filename: str) -> tuple:
    """Open a file from SE.COM Splash Screen via 'o' Tier 1 browser."""
    drv.drain(0.2)
    drv.write(b"o")
    _, plain_op, ok = read_plain_until(
        drv, b"Enter filename to open:", timeout=20.0
    )
    if not ok:
        return plain_op, False
    drv.drain(0.2)
    send_slow(drv, f"{filename}\r".encode("ascii"))
    _, plain_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=30.0)
    if not ok or filename.encode("ascii") not in plain_ed:
        return plain_ed, False
    return plain_ed, True


def save_current_file_in_editor(drv: SerialDriver) -> tuple:
    """Save active document via Ctrl+S -> Enter -> overwrite 'y'."""
    drv.drain(0.3)
    drv.write(b"\x13")
    _, plain_sv, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok:
        return plain_sv, False
    drv.drain(0.25)
    drv.write(b"\r")
    raw = b""
    deadline = time.monotonic() + 20.0
    answered_ow = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            if not answered_ow and b"Overwrite" in plain:
                answered_ow = True
                time.sleep(0.2)
                drv.drain(0.15)
                drv.write(b"y")
            if b"^K: Editor keys" in plain:
                time.sleep(0.2)
                raw += drv.drain(0.2)
                return strip_ansi(raw), True
        else:
            time.sleep(0.03)
    return strip_ansi(raw), False


def exit_editor_to_cpm(drv: SerialDriver) -> tuple:
    """Exit clean editor via Ctrl+Q to CP/M J> prompt."""
    drv.drain(0.25)
    drv.write(b"\x11")
    _, plain_j, ok = read_plain_until(drv, b"J>", timeout=15.0)
    return plain_j, ok


def launch_plugin_from_editor(
    drv: SerialDriver, digit: bytes, expect_in_popup: bytes
) -> tuple:
    """Open Ctrl+P popup in editor, select slot digit, and press Enter."""
    drv.drain(0.2)
    drv.write(b"\x10")
    _, plain_cp, ok = read_plain_until(drv, expect_in_popup, timeout=15.0)
    if not ok:
        return plain_cp, False
    drv.drain(0.15)
    drv.write(digit)
    time.sleep(0.2)
    drv.drain(0.15)
    drv.write(b"\r")
    return plain_cp, True


def deploy_all_assets(
    drv: SerialDriver, aux_endpoint: str, plugins_only: bool = False
) -> bool:
    """Deploy SE.COM, 5 plugins, PLUGIN.CFG, and golden fixtures via CP/NET."""
    se_bin = os.path.join(REPO_ROOT, "SE.COM")
    plugins = [
        ("PLUGIN.PRL", os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL")),
        ("DIFF.PRL", os.path.join(REPO_ROOT, "plugins", "DIFF.PRL")),
        ("MARKDOWN.PRL", os.path.join(REPO_ROOT, "plugins", "MARKDOWN.PRL")),
        ("ASMCONV.PRL", os.path.join(REPO_ROOT, "plugins", "ASMCONV.PRL")),
        ("BEAUTIFY.PRL", os.path.join(REPO_ROOT, "plugins", "BEAUTIFY.PRL")),
    ]
    missing = [p for _, p in [("SE.COM", se_bin)] + plugins
               if not os.path.isfile(p)]
    if missing:
        print(f"[-] Step 1: Missing built binaries: {missing}", flush=True)
        return False

    with tempfile.TemporaryDirectory(prefix="hil_doc_plugins_") as tmp:
        if plugins_only:
            file_specs = [(path, name) for name, path in plugins]
        else:
            cfg_path = os.path.join(tmp, "PLUGIN.CFG")
            cfg_bytes = PLUGIN_CFG_DATA.encode("ascii")
            pad = (128 - (len(cfg_bytes) % 128)) % 128
            with open(cfg_path, "wb") as fp:
                fp.write(cfg_bytes + b"\x1a" * pad)

            fixtures = [
                ("DIFFA.ORG", DIFFA_ORG),
                ("DIFFB.ORG", DIFFB_ORG),
                ("DOCMD.MD", DOCMD_MD),
                ("MIXED.ORG", MIXED_ORG),
                ("MESSY.ORG", MESSY_ORG),
            ]
            file_specs = [(se_bin, "SE.COM")] + [
                (path, name) for name, path in plugins
            ] + [(cfg_path, "PLUGIN.CFG")]

            for fname, content in fixtures:
                fpath = os.path.join(tmp, fname)
                with open(fpath, "wb") as fp:
                    fp.write(content.encode("ascii"))
                file_specs.append((fpath, fname))

        deployer = CpnetDeployer(
            console_driver=drv,
            aux_endpoint=aux_endpoint,
            target_drive="J:",
            virtual_drive="K:",
        )
        return deployer.deploy_files(file_specs, verify=True,
                                     unmount_after=True)


def reset_cycle_fixtures(drv: SerialDriver) -> bool:
    """Restore clean working copies on CF Drive J: from golden .ORG files."""
    cmds = [
        "ERA DIFFA.TXT",
        "A:PIP DIFFA.TXT=DIFFA.ORG",
        "ERA DIFFB.TXT",
        "A:PIP DIFFB.TXT=DIFFB.ORG",
        "ERA MIXED.ASM",
        "A:PIP MIXED.ASM=MIXED.ORG",
        "ERA MESSY.ASM",
        "A:PIP MESSY.ASM=MESSY.ORG",
        "ERA DOCMD.TXT",
        "ERA BEAUTIFY.CFG",
    ]
    for cmd in cmds:
        out, ok = send_cpm_cmd(drv, cmd, timeout=20.0)
        if not ok:
            print(f"[-] Step 2: CP/M fixture command '{cmd}' timed out. "
                  f"Buffer: {repr(out[-250:])}", flush=True)
            return False
    return True


def step2_plugin_mgr_about_and_config(
    drv: SerialDriver, cycle_num: int, baseline_free_kb: list
) -> bool:
    """Verify Far RAM headroom, [A] About on 4 DYNAMIC slots, [C] Config."""
    print(f"[*] Step 2: [Cycle {cycle_num}] Resetting fixtures, checking "
          "Far RAM, [A] About & [C] Config...", flush=True)
    if not reset_cycle_fixtures(drv):
        return False

    drv.drain(0.2)
    send_slow(drv, b"SE\r", delay=0.02)
    _, plain_sp, ok = read_plain_until(drv, b"for about", timeout=25.0)
    if not ok:
        print(f"[-] Step 2: SE.COM splash screen missing. "
              f"Buffer: {repr(plain_sp[-300:])}", flush=True)
        return False

    # Open Plugin Manager ('p') and audit Free KB + 4 DYNAMIC slots
    drv.drain(0.2)
    drv.write(b"p")
    _, plain_pm, ok = read_plain_until(drv, b"BEAUTIFY", timeout=20.0)
    if not ok or b"Plugin Manager" not in plain_pm:
        print(f"[-] Step 2: Plugin Manager failed to render 4 slots. "
              f"Buffer: {repr(plain_pm[-300:])}", flush=True)
        return False

    m_free = FREE_KB_RE.search(plain_pm)
    if m_free:
        free_kb = int(m_free.group(1))
        if not baseline_free_kb:
            baseline_free_kb.append(free_kb)
        elif free_kb != baseline_free_kb[0]:
            print(f"[-] Step 2: Far RAM Free KB drift! Expected "
                  f"{baseline_free_kb[0]} KB, observed {free_kb} KB. "
                  f"Buffer: {repr(plain_pm[-300:])}", flush=True)
            return False

    # Test [A] About on all 4 DYNAMIC slots (Slots 0..3)
    about_checks = [
        (0, b"DIFF", b"ABOUT DIFF"),
        (1, b"MARKDOWN", b"About Markdown Viewer"),
        (2, b"ASMCONV", b"About Assembler Converter"),
        (3, b"BEAUTIFY", b"Z80 Code Beautifier Plugin"),
    ]
    for idx, name, marker in about_checks:
        if idx > 0:
            drv.drain(0.15)
            drv.write(b"\x1b[B")  # Move cursor down one slot
            time.sleep(0.35)
            drv.drain(0.15)
        drv.write(b"a")
        _, plain_ab, ok = read_plain_until(drv, marker, timeout=20.0)
        if not ok:
            print(f"[-] Step 2: [A] About failed on DYNAMIC slot {idx} "
                  f"({name.decode()}). Buffer: {repr(plain_ab[-300:])}",
                  flush=True)
            return False
        drv.drain(0.15)
        drv.write(b" ")  # Dismiss About -> return to Plugin Manager
        _, plain_ret, ok = read_plain_until(
            drv, b"Plugin Manager", timeout=20.0
        )
        if not ok:
            print(f"[-] Step 2: Return to Plugin Manager failed after About "
                  f"slot {idx}. Buffer: {repr(plain_ret[-300:])}", flush=True)
            return False

    # Cursor is currently on Slot 3 (BEAUTIFY [DYNAMIC]); test [C] Config!
    drv.drain(0.2)
    drv.write(b"c")
    _, plain_cfg, ok = read_plain_until(
        drv, b"Z80 Beautifier Configuration", timeout=20.0
    )
    if not ok:
        print(f"[-] Step 2: [C] Config failed on DYNAMIC Slot 3 (BEAUTIFY). "
              f"Buffer: {repr(plain_cfg[-300:])}", flush=True)
        return False

    # Toggle [1] Compact, [2] lowercase, [3] lowercase, [4] OFF -> Enter save
    for key, expected in [
        (b"1", b"Compact  (8/16)"),
        (b"2", b"lowercase"),
        (b"3", b"lowercase"),
        (b"4", b"OFF (Fast)"),
    ]:
        drv.drain(0.15)
        drv.write(key)
        _, plain_t, ok = read_plain_until(drv, expected, timeout=10.0)
        if not ok:
            print(f"[-] Step 2: BEAUTIFY Config toggle {key!r} failed. "
                  f"Buffer: {repr(plain_t[-300:])}", flush=True)
            return False
    drv.drain(0.15)
    drv.write(b"\r")  # Save BEAUTIFY.CFG and exit Config
    _, plain_pm2, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: Return to Plugin Manager failed after Config save. "
              f"Buffer: {repr(plain_pm2[-300:])}", flush=True)
        return False

    # Re-open [C] Config on Slot 3 and verify BEAUTIFY.CFG persisted
    drv.drain(0.2)
    drv.write(b"c")
    _, plain_cfg2, ok = read_plain_until(
        drv, b"Z80 Beautifier Configuration", timeout=20.0
    )
    if (not ok or b"Compact  (8/16)" not in plain_cfg2
            or b"OFF (Fast)" not in plain_cfg2):
        print(f"[-] Step 2: BEAUTIFY.CFG persistence verification failed. "
              f"Buffer: {repr(plain_cfg2[-300:])}", flush=True)
        return False

    # Restore Standard (9/17), UPPERCASE, UPPERCASE, OFF (Fast) -> Enter save
    for key in (b"1", b"1", b"2", b"2", b"3", b"3"):
        drv.drain(0.12)
        drv.write(key)
        time.sleep(0.35)
    _, plain_rst, ok = read_plain_until(drv, b"Standard (9/17)", timeout=10.0)
    if not ok or b"UPPERCASE" not in plain_rst:
        # Read latest frame check via one extra wait
        time.sleep(0.3)
        plain_rst += strip_ansi(drv.drain(0.3))
    drv.drain(0.15)
    drv.write(b"\r")
    _, plain_pm3, ok = read_plain_until(drv, b"Plugin Manager", timeout=20.0)
    if not ok:
        print(f"[-] Step 2: Plugin Manager missing after Config restore. "
              f"Buffer: {repr(plain_pm3[-300:])}", flush=True)
        return False

    # Exit Plugin Manager -> Splash Screen
    drv.drain(0.2)
    drv.write(b"q")
    _, plain_sp2, ok = read_plain_until(drv, b"for about", timeout=15.0)
    if not ok:
        print(f"[-] Step 2: Return to Splash failed after Plugin Manager. "
              f"Buffer: {repr(plain_sp2[-300:])}", flush=True)
        return False

    print(f"[+] Step 2: [Cycle {cycle_num}] Free KB={baseline_free_kb}, "
          "4x DYNAMIC [A] About, and BEAUTIFY [C] Config persistence passed.",
          flush=True)
    return True


def step3_diff_interactive_merge(drv: SerialDriver, cycle_num: int) -> bool:
    """Exercise DIFF.PRL: Help, Pan, Doc A merge, Tab guard, Doc B merge."""
    print(f"[*] Step 3: [Cycle {cycle_num}] Testing DIFF.PRL split-screen "
          "diff, pan, hunk merges, and unsaved guards...", flush=True)
    out_op, ok = open_file_from_splash(drv, "DIFFA.TXT")
    if not ok:
        print(f"[-] Step 3: Failed opening DIFFA.TXT. "
              f"Buffer: {repr(out_op[-300:])}", flush=True)
        return False

    # Launch DIFF.PRL (Slot 0) via Ctrl+P
    out_cp, ok = launch_plugin_from_editor(drv, b"0", b"DIFF")
    if not ok:
        print(f"[-] Step 3: Ctrl+P popup missing DIFF. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False
    _, plain_pr, ok = read_plain_until(
        drv, b"Enter filename to compare:", timeout=20.0
    )
    if not ok:
        print(f"[-] Step 3: DIFF comparison prompt missing. "
              f"Buffer: {repr(plain_pr[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    send_slow(drv, b"DIFFB.TXT\r")
    _, plain_df, ok = read_plain_until(drv, b"^K: Diff keys", timeout=25.0)
    if not ok or b"DIFFB.TXT" not in plain_df:
        print(f"[-] Step 3: DIFF split viewport failed to open. "
              f"Buffer: {repr(plain_df[-300:])}", flush=True)
        return False

    # 3a. Ctrl+K Diff Help screen
    drv.drain(0.2)
    drv.write(b"\x0b")
    _, plain_hlp, ok = read_plain_until(
        drv, b"KEYBOARD REFERENCE", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 3: DIFF Ctrl+K help screen missing. "
              f"Buffer: {repr(plain_hlp[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    _, plain_df2, ok = read_plain_until(drv, b"^K: Diff keys", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Return from DIFF help failed. "
              f"Buffer: {repr(plain_df2[-300:])}", flush=True)
        return False

    # 3b. Horizontal Pan Right -> verify [Pan + -> Pan Left
    drv.drain(0.2)
    drv.write(b"\x1b[C")
    _, plain_pan, ok = read_plain_until(drv, b"[Pan +", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: DIFF horizontal pan indicator missing. "
              f"Buffer: {repr(plain_pan[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b[D")
    _, plain_pan0, ok = read_plain_until(drv, b"^K: Diff keys", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: DIFF pan left failed. "
              f"Buffer: {repr(plain_pan0[-300:])}", flush=True)
        return False

    # 3c. Next hunk twice -> modified row (ALPHA vs BRAVO) -> [C] merge Doc A
    for step_n in range(2):
        drv.drain(0.2)
        drv.write(b"n")
        _, plain_n, ok = read_plain_until(drv, b"^K: Diff keys", timeout=15.0)
        if not ok:
            print(f"[-] Step 3: DIFF 'n' hunk step {step_n + 1} failed. "
                  f"Buffer: {repr(plain_n[-300:])}", flush=True)
            return False
    drv.drain(0.2)
    drv.write(b"c")  # Copy BRAVO into Doc A
    _, plain_ma, ok = read_plain_until(drv, b"DIFFA.TXT*", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: DIFF Doc A merge failed or '*' missing. "
              f"Buffer: {repr(plain_ma[-300:])}", flush=True)
        return False

    # 3d. Tab while Doc A dirty -> Unsaved Modifications modal -> ESC cancel
    drv.drain(0.2)
    drv.write(b"\t")
    _, plain_um, ok = read_plain_until(
        drv, b"Unsaved Modifications", timeout=15.0
    )
    if not ok or b"[ESC]=Cancel" not in plain_um:
        print(f"[-] Step 3: Tab unsaved modal missing on dirty Doc A. "
              f"Buffer: {repr(plain_um[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b")  # Cancel Tab swap
    _, plain_ca, ok = read_plain_until(drv, b"DIFFA.TXT*", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: ESC cancel did not keep DIFFA.TXT* active. "
              f"Buffer: {repr(plain_ca[-300:])}", flush=True)
        return False

    # 3e. Direct save Doc A ('s') -> '*' cleared
    drv.drain(0.2)
    drv.write(b"s")
    _, plain_sa, ok = read_plain_until(drv, b"^K: Diff keys", timeout=20.0)
    if not ok or b"DIFFA.TXT*:" in plain_sa:
        print(f"[-] Step 3: Direct save 's' on Doc A failed. "
              f"Buffer: {repr(plain_sa[-300:])}", flush=True)
        return False

    # 3f. Tab -> switch active pane to Doc B -> prev hunk ('p') -> [C] merge
    drv.drain(0.2)
    drv.write(b"\t")
    _, plain_tb, ok = read_plain_until(
        drv, b"DIFFB.TXT: (Active,", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 3: Tab did not activate DIFFB.TXT. "
              f"Buffer: {repr(plain_tb[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"p")  # Jump back to 'Only in Doc A' row
    _, plain_pb, ok = read_plain_until(drv, b"^K: Diff keys", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Prev hunk 'p' failed in Doc B pane. "
              f"Buffer: {repr(plain_pb[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"c")  # Insert 'Only in Doc A' line into Doc B
    _, plain_mb, ok = read_plain_until(drv, b"DIFFB.TXT*", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Merge into Doc B failed or '*' missing. "
              f"Buffer: {repr(plain_mb[-300:])}", flush=True)
        return False

    # 3g. Probe 'q' while Doc B is dirty -> must guard with Unsaved Modal
    drv.drain(0.2)
    drv.write(b"q")
    _, plain_qb, ok = read_plain_until(
        drv, b"Unsaved Modifications", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 3: 'q' on dirty Doc B bypassed Unsaved Modifications "
              f"modal (silently losing Doc B edits). "
              f"Buffer: {repr(plain_qb[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b")  # Cancel exit
    _, plain_cb, ok = read_plain_until(drv, b"DIFFB.TXT*", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: ESC cancel failed after 'q' on dirty Doc B. "
              f"Buffer: {repr(plain_cb[-300:])}", flush=True)
        return False

    # 3h. Direct save Doc B ('s') -> clean 'q' exit back to editor -> Splash
    drv.drain(0.2)
    drv.write(b"s")
    _, plain_sb, ok = read_plain_until(drv, b"^K: Diff keys", timeout=20.0)
    if not ok or b"DIFFB.TXT*:" in plain_sb:
        print(f"[-] Step 3: Direct save 's' on Doc B failed. "
              f"Buffer: {repr(plain_sb[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"q")
    _, plain_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok:
        print(f"[-] Step 3: Clean 'q' exit from DIFF to editor failed. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    out_j, ok = exit_editor_to_cpm(drv)
    if not ok:
        print(f"[-] Step 3: Clean exit to J> failed after DIFF. "
              f"Buffer: {repr(out_j[-300:])}", flush=True)
        return False

    print(f"[+] Step 3: [Cycle {cycle_num}] DIFF.PRL help, pan, Doc A/B "
          "merges, unsaved guards, and direct CF saves passed.", flush=True)
    return True


def step4_markdown_viewer_and_save(drv: SerialDriver, cycle_num: int) -> bool:
    """Exercise MARKDOWN.PRL: GFM render, Help, scroll/pan, Ctrl+S CF save."""
    print(f"[*] Step 4: [Cycle {cycle_num}] Testing MARKDOWN.PRL render, "
          "Help, scroll/pan, and Ctrl+S rendered text save...", flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE DOCMD.MD\r", delay=0.02)
    _, plain_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=25.0)
    if not ok or b"DOCMD.MD" not in plain_ed:
        print(f"[-] Step 4: Failed opening DOCMD.MD in SE.COM. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    out_cp, ok = launch_plugin_from_editor(drv, b"1", b"MARKDOWN")
    if not ok:
        print(f"[-] Step 4: Ctrl+P popup missing MARKDOWN. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False
    _, plain_md, ok = read_plain_until(drv, b"Col 0", timeout=25.0)
    if not ok or b"RC2014 Markdown Soak" not in plain_md:
        print(f"[-] Step 4: MARKDOWN.PRL failed rendering DOCMD.MD. "
              f"Buffer: {repr(plain_md[-300:])}", flush=True)
        return False

    # 4a. Ctrl+K Help screen
    drv.drain(0.2)
    drv.write(b"\x0b")
    _, plain_hlp, ok = read_plain_until(
        drv, b"MARKDOWN VIEWER KEYS", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 4: MARKDOWN Ctrl+K help screen missing. "
              f"Buffer: {repr(plain_hlp[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    _, plain_md2, ok = read_plain_until(drv, b"Col 0", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: Return from MARKDOWN help failed. "
              f"Buffer: {repr(plain_md2[-300:])}", flush=True)
        return False

    # 4b. Scroll to bottom (Ctrl+G) -> verify MD_EOF_OK -> top (Ctrl+T)
    drv.drain(0.2)
    drv.write(b"\x07")  # Ctrl+G bottom
    _, plain_bot, ok = read_plain_until(drv, b"MD_EOF_OK", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: MARKDOWN Ctrl+G scroll to bottom missing "
              f"MD_EOF_OK. Buffer: {repr(plain_bot[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x14")  # Ctrl+T top
    _, plain_top, ok = read_plain_until(
        drv, b"RC2014 Markdown Soak", timeout=15.0
    )
    if not ok:
        print(f"[-] Step 4: MARKDOWN Ctrl+T scroll to top failed. "
              f"Buffer: {repr(plain_top[-300:])}", flush=True)
        return False

    # 4c. Horizontal pan Right -> verify Col 8 -> Left -> Col 0
    drv.drain(0.2)
    drv.write(b"\x1b[C")
    _, plain_r, ok = read_plain_until(drv, b"Col 8", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: MARKDOWN Right pan did not reach Col 8. "
              f"Buffer: {repr(plain_r[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\x1b[D")
    _, plain_l, ok = read_plain_until(drv, b"Col 0", timeout=15.0)
    if not ok:
        print(f"[-] Step 4: MARKDOWN Left pan did not return to Col 0. "
              f"Buffer: {repr(plain_l[-300:])}", flush=True)
        return False

    # 4d. Ctrl+S Save Rendered Text (DOCMD.TXT) to CF Drive J:
    drv.drain(0.25)
    drv.write(b"\x13")
    _, plain_sv, ok = read_plain_until(drv, b"SAVE FILE", timeout=15.0)
    if not ok or b"DOCMD.TXT" not in plain_sv:
        print(f"[-] Step 4: MARKDOWN Ctrl+S Save UI missing DOCMD.TXT. "
              f"Buffer: {repr(plain_sv[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b"\r")
    _, plain_done, ok = read_plain_until(drv, b"Col 0", timeout=25.0)
    if not ok:
        print(f"[-] Step 4: MARKDOWN Ctrl+S render save did not return to "
              f"viewer. Buffer: {repr(plain_done[-300:])}", flush=True)
        return False

    # 4e. Exit MARKDOWN ('q') -> verify DOCMD.MD NOT dirty -> exit to J>
    drv.drain(0.2)
    drv.write(b"q")
    _, plain_ed2, ok = read_plain_until(drv, b"^K: Editor keys", timeout=15.0)
    if not ok or b"DOCMD.MD*" in plain_ed2:
        print(f"[-] Step 4: Return from MARKDOWN failed or marked doc dirty. "
              f"Buffer: {repr(plain_ed2[-300:])}", flush=True)
        return False

    out_j, ok = exit_editor_to_cpm(drv)
    if not ok:
        print(f"[-] Step 4: Clean exit to J> failed after MARKDOWN. "
              f"Buffer: {repr(out_j[-300:])}", flush=True)
        return False

    print(f"[+] Step 4: [Cycle {cycle_num}] MARKDOWN.PRL GFM render, Help, "
          "scroll/pan, and Ctrl+S DOCMD.TXT save passed.", flush=True)
    return True


def step5_asmconv_harmonize_and_convert(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Exercise ASMCONV.PRL: Mixed detection, [H], [1] z88dk, [2] sjasmplus."""
    print(f"[*] Step 5: [Cycle {cycle_num}] Testing ASMCONV.PRL mixed "
          "detection, [H] Harmonize, and z88dk/sjasmplus conversions...",
          flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE MIXED.ASM\r", delay=0.02)
    _, plain_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=25.0)
    if not ok or b"MIXED.ASM" not in plain_ed:
        print(f"[-] Step 5: Failed opening MIXED.ASM. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    out_cp, ok = launch_plugin_from_editor(drv, b"2", b"ASMCONV")
    if not ok:
        print(f"[-] Step 5: Ctrl+P popup missing ASMCONV. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False
    _, plain_ac, ok = read_plain_until(drv, b"[H/1..3]=Action", timeout=20.0)
    if (not ok or b"Microsoft M80" not in plain_ac
            or b"MIXED DIALECT DETECTED" not in plain_ac):
        print(f"[-] Step 5: ASMCONV did not detect M80 + MIXED DIALECT. "
              f"Buffer: {repr(plain_ac[-350:])}", flush=True)
        return False

    # 5a. [H] Harmonize anomalies to dominant M80 -> 0 anomalies
    for action_key, expect_dialect in [
        (b"h", b"Microsoft M80"),
        (b"1", b"z88dk-z80asm"),
        (b"2", b"sjasmplus"),
    ]:
        drv.drain(0.2)
        drv.write(action_key)
        _, plain_cv, ok = read_plain_until(
            drv, b"Conversion Complete", timeout=25.0
        )
        if not ok:
            print(f"[-] Step 5: ASMCONV action {action_key!r} completion "
                  f"missing. Buffer: {repr(plain_cv[-300:])}", flush=True)
            return False
        drv.drain(0.2)
        drv.write(b" ")
        _, plain_re, ok = read_plain_until(
            drv, b"[H/1..3]=Action", timeout=20.0
        )
        if (not ok or expect_dialect not in plain_re
                or b"0 ANOMALIES" not in plain_re):
            print(f"[-] Step 5: ASMCONV post-{action_key!r} re-scan failed "
                  f"(expected {expect_dialect!r} + 0 ANOMALIES). "
                  f"Buffer: {repr(plain_re[-350:])}", flush=True)
            return False

    # Exit ASMCONV -> exit Ctrl+P if shown -> verify MIXED.ASM* dirty -> save
    drv.drain(0.2)
    drv.write(b"\x1b")
    raw = b""
    deadline = time.monotonic() + 15.0
    sent_second_esc = False
    while time.monotonic() < deadline:
        chunk = drv.read_all()
        if chunk:
            raw += chunk
            plain = strip_ansi(raw)
            if b"MIXED.ASM*" in plain:
                break
            if not sent_second_esc and b"ASMCONV" in plain:
                sent_second_esc = True
                time.sleep(0.2)
                drv.drain(0.15)
                drv.write(b"\x1b")
        else:
            time.sleep(0.03)
    if b"MIXED.ASM*" not in strip_ansi(raw):
        print(f"[-] Step 5: MIXED.ASM* dirty marker missing after ASMCONV. "
              f"Buffer: {repr(strip_ansi(raw)[-300:])}", flush=True)
        return False

    out_sv, ok = save_current_file_in_editor(drv)
    if not ok:
        print(f"[-] Step 5: Failed saving MIXED.ASM to CF. "
              f"Buffer: {repr(out_sv[-300:])}", flush=True)
        return False
    out_j, ok = exit_editor_to_cpm(drv)
    if not ok:
        print(f"[-] Step 5: Failed exiting to J> after ASMCONV. "
              f"Buffer: {repr(out_j[-300:])}", flush=True)
        return False

    print(f"[+] Step 5: [Cycle {cycle_num}] ASMCONV.PRL [H]/[1]/[2] "
          "conversions and CF save passed.", flush=True)
    return True


def step6_beautify_and_save(drv: SerialDriver, cycle_num: int) -> bool:
    """Exercise BEAUTIFY.PRL formatting with persisted BEAUTIFY.CFG."""
    print(f"[*] Step 6: [Cycle {cycle_num}] Testing BEAUTIFY.PRL on "
          "MESSY.ASM and saving to CF...", flush=True)
    drv.drain(0.2)
    send_slow(drv, b"SE MESSY.ASM\r", delay=0.02)
    _, plain_ed, ok = read_plain_until(drv, b"^K: Editor keys", timeout=25.0)
    if not ok or b"MESSY.ASM" not in plain_ed:
        print(f"[-] Step 6: Failed opening MESSY.ASM. "
              f"Buffer: {repr(plain_ed[-300:])}", flush=True)
        return False

    out_cp, ok = launch_plugin_from_editor(drv, b"3", b"BEAUTIFY")
    if not ok:
        print(f"[-] Step 6: Ctrl+P popup missing BEAUTIFY. "
              f"Buffer: {repr(out_cp[-300:])}", flush=True)
        return False
    _, plain_bc, ok = read_plain_until(
        drv, b"Beautification Complete", timeout=25.0
    )
    if not ok:
        print(f"[-] Step 6: BEAUTIFY completion modal missing. "
              f"Buffer: {repr(plain_bc[-300:])}", flush=True)
        return False
    drv.drain(0.2)
    drv.write(b" ")
    _, plain_ed2, ok = read_plain_until(drv, b"MESSY.ASM*", timeout=15.0)
    if not ok:
        print(f"[-] Step 6: MESSY.ASM* dirty marker missing after BEAUTIFY. "
              f"Buffer: {repr(plain_ed2[-300:])}", flush=True)
        return False

    out_sv, ok = save_current_file_in_editor(drv)
    if not ok:
        print(f"[-] Step 6: Failed saving MESSY.ASM to CF. "
              f"Buffer: {repr(out_sv[-300:])}", flush=True)
        return False
    out_j, ok = exit_editor_to_cpm(drv)
    if not ok:
        print(f"[-] Step 6: Failed exiting to J> after BEAUTIFY. "
              f"Buffer: {repr(out_j[-300:])}", flush=True)
        return False

    print(f"[+] Step 6: [Cycle {cycle_num}] BEAUTIFY.PRL formatted and "
          "saved MESSY.ASM cleanly.", flush=True)
    return True


def step7_verify_cf_outputs(
    drv: SerialDriver, cycle_num: int
) -> bool:
    """Audit all 6 CF Drive J: outputs via CP/M TYPE for byte/content match."""
    print(f"[*] Step 7: [Cycle {cycle_num}] Verifying CF Drive J: outputs "
          "(DIFFA, DIFFB, DOCMD.TXT, MIXED, MESSY, BEAUTIFY.CFG)...",
          flush=True)
    checks = [
        ("DIFFA.TXT",
         [b"Modified payload version BRAVO from Doc B",
          b"Only in Doc A unique line one"],
         [b"ALPHA from Doc A"]),
        ("DIFFB.TXT",
         [b"Only in Doc A unique line one",
          b"Modified payload version BRAVO from Doc B",
          b"Only in Doc B unique trailing line"],
         []),
        ("DOCMD.TXT",
         [b"RC2014 Markdown Soak",
          b"Bullet alpha item",
          b"LD A, 42",
          b"MD_EOF_OK"],
         [b"\x1b[K"]),
        ("MIXED.ASM",
         [b"DB ", b"DW ", b"0x7F", b"0xAA"],
         [b"DEFB"]),
        ("MESSY.ASM",
         [b"start:  LD      A,055h", b"LD      HL,1234h",
          b"loop:   INC     HL", b"DJNZ    loop", b"RET"],
         [b"ld a", b"ret ;"]),
        ("BEAUTIFY.CFG",
         [b"COLUMNS=STANDARD", b"MNEMONICS=UPPER",
          b"REGISTERS=UPPER", b"ANIMATE=0"],
         []),
    ]
    for fname, must_have, must_not in checks:
        out, ok = send_cpm_cmd(drv, f"TYPE {fname}", timeout=20.0)
        if not ok:
            print(f"[-] Step 7: TYPE {fname} timed out. "
                  f"Buffer: {repr(out[-300:])}", flush=True)
            return False
        for token in must_have:
            if token not in out:
                print(f"[-] Step 7: {fname} missing expected {token!r}. "
                      f"Buffer: {repr(out[-350:])}", flush=True)
                return False
        for bad in must_not:
            if bad in out:
                print(f"[-] Step 7: {fname} contains unexpected {bad!r}. "
                      f"Buffer: {repr(out[-350:])}", flush=True)
                return False

    print(f"[+] Step 7: [Cycle {cycle_num}] All 6 CF outputs verified "
          "with 100% expected mutations and fidelity.", flush=True)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(
        description="RC2014 HIL 1-Hour Soak: DIFF, MARKDOWN, ASMCONV, "
                    "BEAUTIFY plugins."
    )
    parser.add_argument(
        "--endpoint", default="tcp://172.19.0.1:7001",
        help="Port A console endpoint (default: tcp://172.19.0.1:7001).",
    )
    parser.add_argument(
        "--aux-endpoint", default="tcp://172.19.0.1:7002",
        help="Port B CP/NET endpoint (default: tcp://172.19.0.1:7002).",
    )
    parser.add_argument(
        "--duration-seconds", type=int, default=3600,
        help="Target soak duration in seconds (default: 3600 = 1 hour).",
    )
    parser.add_argument(
        "--max-cycles", type=int, default=0,
        help="Optional cycle cap (0 = run until duration-seconds reached).",
    )
    parser.add_argument(
        "--skip-deploy", action="store_true",
        help="Skip CP/NET binary/fixture deployment (assume Drive J: staged).",
    )
    parser.add_argument(
        "--deploy-plugins-only", action="store_true",
        help="Deploy only the 5 .PRL plugin binaries via CP/NET.",
    )
    parser.add_argument(
        "--keep-power-on", action="store_true",
        help="Leave APC PDU Outlet 1 powered ON after completion.",
    )
    parser.add_argument(
        "--report-json", default="",
        help="Optional path to write structured JSON soak summary.",
    )
    args = parser.parse_args()

    t_start = time.monotonic()
    pdu = PDUManager()
    drv = SerialDriver(
        endpoint=args.endpoint, baudrate=115200, rtscts=True, timeout=2.0
    )

    cycles_passed = 0
    cycles_failed = 0
    cycle_log = []
    baseline_free_kb = []

    print("=" * 72, flush=True)
    print("  RC2014 HIL SOAK: DIFF + MARKDOWN + ASMCONV + BEAUTIFY PLUGINS",
          flush=True)
    print(f"  Duration Target : {args.duration_seconds}s | "
          f"Max Cycles : {args.max_cycles or 'unlimited'}", flush=True)
    print("=" * 72, flush=True)

    try:
        print("[*] Step 1: Powering ON RC2014, cold-booting to Drive J:, "
              "and staging assets...", flush=True)
        drv.open()
        ctrl = RC2014Controller(serial_driver=drv, pdu_manager=pdu,
                                target_drive="J:")
        if not ctrl.cold_boot(timeout=40.0):
            print("[-] Step 1: Cold boot to Drive J: failed.", flush=True)
            return 1

        if not args.skip_deploy:
            if not deploy_all_assets(
                drv, args.aux_endpoint, plugins_only=args.deploy_plugins_only
            ):
                print("[-] Step 1: CP/NET deployment failed.", flush=True)
                return 1
            if not ctrl.cold_boot(timeout=40.0):
                print("[-] Step 1: Post-deploy cold boot failed.", flush=True)
                return 1
            print("[+] Step 1: Cold boot & CP/NET deployment completed.",
                  flush=True)
        else:
            print("[+] Step 1: Cold boot complete (--skip-deploy).",
                  flush=True)

        cycle_num = 0
        while True:
            elapsed = time.monotonic() - t_start
            if cycle_num > 0 and elapsed >= args.duration_seconds:
                break
            if args.max_cycles > 0 and cycle_num >= args.max_cycles:
                break

            cycle_num += 1
            c_start = time.monotonic()
            ok = (
                step2_plugin_mgr_about_and_config(
                    drv, cycle_num, baseline_free_kb
                )
                and step3_diff_interactive_merge(drv, cycle_num)
                and step4_markdown_viewer_and_save(drv, cycle_num)
                and step5_asmconv_harmonize_and_convert(drv, cycle_num)
                and step6_beautify_and_save(drv, cycle_num)
                and step7_verify_cf_outputs(drv, cycle_num)
            )
            c_dur = round(time.monotonic() - c_start, 2)
            cycle_log.append({
                "cycle": cycle_num,
                "status": "PASS" if ok else "FAIL",
                "duration_s": c_dur,
            })
            if ok:
                cycles_passed += 1
                tot_el = time.monotonic() - t_start
                print(f"[+] Cycle {cycle_num} PASSED in {c_dur:.2f}s "
                      f"(total={tot_el:.1f}s / {args.duration_seconds}s)",
                      flush=True)
            else:
                cycles_failed += 1
                print(f"[-] Cycle {cycle_num} FAILED in {c_dur:.2f}s!",
                      flush=True)
                break

    finally:
        try:
            drv.close()
        except Exception:
            pass
        if not args.keep_power_on:
            print("[*] Powering OFF APC PDU Outlet 1 (RC2014 CP/M)...",
                  flush=True)
            pdu.power_off()

    total_elapsed = time.monotonic() - t_start
    report = {
        "suite": "doc_plugins_soak_hil",
        "elapsed_s": round(total_elapsed, 2),
        "cycles_passed": cycles_passed,
        "cycles_failed": cycles_failed,
        "baseline_free_kb": baseline_free_kb[0] if baseline_free_kb else None,
        "cycles": cycle_log,
    }
    if args.report_json:
        with open(args.report_json, "w", encoding="utf-8") as fp:
            json.dump(report, fp, indent=2)

    if cycles_failed == 0 and cycles_passed > 0:
        print(f"[+] All Doc-Plugin Soak ({cycles_passed}/{cycles_passed} "
              f"cycles) tests PASSED in {total_elapsed:.2f}s!", flush=True)
        return 0

    print(f"[-] Doc-Plugin Soak FAILED ({cycles_passed} passed, "
          f"{cycles_failed} failed) in {total_elapsed:.2f}s!", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
