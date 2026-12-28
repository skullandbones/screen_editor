#!/usr/bin/env python3
"""test_nextcpm_filemgr.py - Headless ZEsarUX E2E test for FILEMGR.PRL.

Validates 32KB Far RAM dual-mode plugin execution (Slots 0..3 native at 0x0100)
and nested 32K FILEMGR.PRL -> 8K NEXTFS.PRL VFS access on SE_NEXT.COM:

  1. Stage workspace-local MMC image with SE_NEXT.COM, PLUGIN.PRL, NEXTFS.PRL,
     FILEMGR.PRL, HELPNEXT.OVL, PLUGIN.CFG, A_TEST.TXT, C:/00FILE.TXT,
     C:/00DIR/00SUB.TXT, and mixed-case FAT32 LFN files/directories.
  2. Boot headless ZEsarUX TBBlue into NextCPM and IMPORT staged files to A:.
  3. Launch SE_NEXT.COM, open Ctrl+P popup, and launch 32KB FILEMGR.PRL.
     Verify [FILEMGR] header, Src:A0:, Dst:A0:, A_TEST.TXT, and NextCPM C:/
     VFS root node in the Tree pane.
  4. Press Right Arrow into Pane:Dst, press [L]og and switch Dest pane to C:.
     Verify Src:A0: stays untouched while Dst updates to Dst:C:/ with mixed-
     case LFN names, case-insensitive sort order, and 23-char '..' truncation,
     descend into Dst:C:/00DIR, then swap panes [X] to Src:C:/00DIR | Dst:A0:.
  5. In Src:C:/00DIR, view 00SUB.TXT with [V]iew, copy 00SUB.TXT from
     C:/00DIR to A0:FMNEXT.TXT with [C]opy, and ascend via '../' to Src:C:/.
  6. Descend into LFN directory C:/00LongDirName, verify LongSubDocument.txt,
     view its contents via [V]iew, and ascend back to C:/.
  7. Open C:/00FILE.TXT directly in SE_NEXT.COM editor via [E]dit (API +119).
  8. Close document, open A:FMNEXT.TXT to confirm VFS->CP/M copy fidelity,
     and exit cleanly back to the A> prompt.

Adheres strictly to AGENTS.md Rules 9 and 10.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
sys.path.insert(0, os.path.join(PROJECT_DIR, "tools"))

import next_cpm_setup as ns  # noqa: E402
from test_nextcpm_regression import (  # noqa: E402
    KEY_CAPS_SHIFT,
    MMC_DEFAULT as REG_MMC_DEFAULT,
    NextCpmEmulator,
    PLUGINS_DIR,
    SE_NEXT,
    TEMPLATE,
    fail_step,
)


def press_caps_key(emu, ascii_code):
    """Send Caps Shift + key on NextCPM (e.g. '5'=Left, '8'=Right)."""
    ns.zrcp(emu.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1 1")
    time.sleep(0.15)
    ns.zrcp(emu.sock, f"send-keys-event {ascii_code} 1 1")
    time.sleep(0.3)
    ns.zrcp(emu.sock, f"send-keys-event {ascii_code} 0 1")
    ns.zrcp(emu.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0 1")
    time.sleep(0.6)

MMC_DEFAULT = os.path.join(PROJECT_DIR, "disks", "tbblue_nextcpm_fm.mmc")
DEFAULT_PORT = 10083

A_TEST_TEXT = "NextCPM A drive filemgr fixture\r\n"
C_ROOT_TEXT = "NEXTCPM_FILEMGR_ROOT_CANARY\r\nSecond root line\r\n"
C_SUB_TEXT = "NEXTCPM_FILEMGR_SUB_CANARY\r\nSecond subdir line\r\n"
C_LFN_TEXT = "NEXTCPM_FILEMGR_LFN_CANARY\r\nLong filename line\r\n"
LFN_ALPHA_NAME = "00longAlpha.txt"
LFN_DIR_NAME = "00LongDirName"
LFN_SUB_NAME = "LongSubDocument.txt"
LFN_TRUNC_NAME = "00VeryLongFilenameBeyond23Chars.txt"
LFN_TRUNC_DISP = "00VeryLongFilenameBey.."


def find_cpm3_zip():
    """Locate cpm3bin_unix.zip via env, workspace disks/, or tools/zesarux/."""
    cands = [
        os.environ.get("CPM3_ZIP", ""),
        os.path.join(PROJECT_DIR, "disks", "cpm3bin_unix.zip"),
        os.path.join(
            PROJECT_DIR, "..", "..", "tools", "zesarux", "cpm3bin_unix.zip"
        ),
    ]
    for cand in cands:
        if cand and os.path.isfile(cand):
            return cand
    return None


def mtools_run(*args, check=False):
    """Run an mtools command cleanly with MTOOLS_SKIP_CHECK=1."""
    ns._ensure_mtools_path()
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    return subprocess.run(
        list(args),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=check,
    )


def stage_mmc_image(mmc, rebuild=False):
    """Step 1: Prepare workspace-local MMC image with FILEMGR.PRL & fixtures."""
    plugin_files = [
        os.path.join(PLUGINS_DIR, name)
        for name in (
            "HELPNEXT.OVL",
            "NEXTFS.PRL",
            "PLUGIN.PRL",
            "FILEMGR.PRL",
        )
    ]
    for path in [SE_NEXT] + plugin_files:
        if not os.path.isfile(path):
            print(f"[-] Step 1: Required binary missing: {path}. Buffer: ''",
                  flush=True)
            return None

    if rebuild and os.path.exists(mmc):
        os.remove(mmc)

    need_import = False
    if not os.path.exists(mmc):
        os.makedirs(os.path.dirname(mmc), exist_ok=True)
        if not rebuild and os.path.isfile(REG_MMC_DEFAULT):
            subprocess.run(
                ["cp", "--sparse=always", REG_MMC_DEFAULT, mmc],
                check=True,
            )
            os.chmod(mmc, 0o644)
        else:
            zip_path = find_cpm3_zip()
            if not zip_path:
                print("[-] Step 1: cpm3bin_unix.zip not found. Buffer: ''",
                      flush=True)
                return None
            args = argparse.Namespace(
                mmc=mmc,
                base=TEMPLATE,
                zip=zip_path,
                autoexec="cpm",
                add_file=[],
            )
            if ns.prepare(args) != 0:
                print("[-] Step 1: MMC preparation failed. Buffer: ''",
                      flush=True)
                return None
            need_import = True

    target = f"{mmc}@@1M"
    with tempfile.TemporaryDirectory() as tmp:
        a_test = os.path.join(tmp, "A_TEST.TXT")
        c_root = os.path.join(tmp, "00FILE.TXT")
        c_sub = os.path.join(tmp, "00SUB.TXT")
        c_lfn = os.path.join(tmp, "LFN_BODY.TXT")
        plugin_cfg = os.path.join(tmp, "PLUGIN.CFG")
        with open(a_test, "wb") as fp:
            fp.write(A_TEST_TEXT.encode("ascii"))
        with open(c_root, "wb") as fp:
            fp.write(C_ROOT_TEXT.encode("ascii"))
        with open(c_sub, "wb") as fp:
            fp.write(C_SUB_TEXT.encode("ascii"))
        with open(c_lfn, "wb") as fp:
            fp.write(C_LFN_TEXT.encode("ascii"))
        with open(plugin_cfg, "wb") as fp:
            fp.write(
                b"SLOT0=FILEMGR.PRL,DYNAMIC\r\n"
                b"SLOT1=NEXTFS.PRL,DYNAMIC\r\n"
                b"SLOT2=\r\nSLOT3=\r\n"
            )

        mtools_run("mmd", "-D", "s", "-i", target, "::/FMSTAGE")
        for src in [SE_NEXT] + plugin_files + [plugin_cfg, a_test]:
            mtools_run(
                "mcopy", "-o", "-i", target, src, "::/FMSTAGE/", check=True
            )
        mtools_run(
            "mcopy", "-o", "-i", target, c_root, "::/00FILE.TXT", check=True
        )
        mtools_run("mmd", "-D", "s", "-i", target, "::/00DIR")
        mtools_run(
            "mcopy", "-o", "-i", target, c_sub, "::/00DIR/00SUB.TXT",
            check=True,
        )
        mtools_run(
            "mcopy", "-o", "-i", target, c_lfn, f"::/{LFN_ALPHA_NAME}",
            check=True,
        )
        mtools_run(
            "mcopy", "-o", "-i", target, c_lfn, f"::/{LFN_TRUNC_NAME}",
            check=True,
        )
        mtools_run("mmd", "-D", "s", "-i", target, f"::/{LFN_DIR_NAME}")
        mtools_run(
            "mcopy", "-o", "-i", target, c_lfn,
            f"::/{LFN_DIR_NAME}/{LFN_SUB_NAME}", check=True,
        )

    return need_import


def run_test(args):
    """Execute the 8-step NextCPM FILEMGR.PRL end-to-end test suite."""
    start_time = time.time()
    mmc = args.mmc
    bdos_err = ["Bdos Err", "CP/M Error"]

    # Step 1: Stage MMC image
    print("[*] Step 1: Staging MMC image with SE_NEXT.COM, FILEMGR.PRL, "
          "NEXTFS.PRL, and fixtures...", flush=True)
    need_import = stage_mmc_image(mmc, rebuild=args.rebuild_mmc)
    if need_import is None:
        return False
    print("[+] Step 1: MMC image staged cleanly.", flush=True)

    # Step 2: Boot NextCPM and import files onto A:
    print("[*] Step 2: Booting headless ZEsarUX TBBlue and importing "
          "binaries to A:...", flush=True)
    if need_import:
        emu = NextCpmEmulator(mmc, port=args.port, keep_shots=args.keep_shots)
        try:
            ok, text = emu.wait_for("imported", 240, poll=10)
            if not ok:
                return fail_step(2, "First-boot CP/M import failed", text, emu)
        finally:
            emu.stop()

    emu = NextCpmEmulator(mmc, port=args.port, keep_shots=args.keep_shots)
    try:
        ok, text = emu.wait_for("A>", 120, poll=6)
        if not ok:
            return fail_step(2, "A> prompt not reached", text, emu)

        for fname in (
            "SE_NEXT.COM",
            "HELPNEXT.OVL",
            "NEXTFS.PRL",
            "PLUGIN.PRL",
            "FILEMGR.PRL",
            "PLUGIN.CFG",
            "A_TEST.TXT",
            "FMNEXT.TXT",
        ):
            emu.type_line(f"ERASE A:{fname}")
            ok, text = emu.wait_for_prompt(20, poll=1.5)
            if not ok:
                return fail_step(2, f"ERASE A:{fname} failed", text, emu)

        emu.type_line("IMPORT C:/FMSTAGE/*.* A:")
        ok, text = emu.wait_for_prompt(150, poll=4)
        if not ok or "imported" not in text:
            return fail_step(2, "IMPORT C:/FMSTAGE/*.* failed", text, emu)
        print("[+] Step 2: Booted NextCPM and imported FILEMGR.PRL suite.",
              flush=True)

        # Step 3: Launch SE_NEXT, open Ctrl+P popup, and launch FILEMGR.PRL
        print("[*] Step 3: Launching SE_NEXT.COM and invoking 32KB "
              "FILEMGR.PRL...", flush=True)
        emu.type_line("SE_NEXT")
        ok, text = emu.wait_for(
            ["SE - Screen Editor", "set 80x24"], 45, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(3, "SE_NEXT splash screen failed", text, emu)

        emu.press_ctrl("p")
        ok, text = emu.wait_for("FILEMGR", 25, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(3, "FILEMGR missing in Ctrl+P popup", text, emu)

        # SLOT0 = FILEMGR.PRL -> Enter loads & runs in 32KB Slots 0..3
        emu.press_key(13)
        ok, text = emu.wait_for(
            ["[FILEMGR]", "Src:A0:", "C:/", "A_TEST"],
            60, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                3, "FILEMGR.PRL split-pane or C:/ tree node missing", text, emu
            )
        print("[+] Step 3: 32KB FILEMGR.PRL launched cleanly with A0: and "
              "C:/ VFS tree node.", flush=True)

        # Step 4: Switch Right Dest pane to C: (LFN), descend 00DIR, swap panes
        print("[*] Step 4: Switching Right Dest pane to C: via [L]og, "
              "verifying Dst LFN listing/sort, descending into Dst:C:/00DIR, "
              "and swapping panes...", flush=True)
        # Right Arrow (Caps Shift + '8') moves focus from Pane:Src -> Pane:Dst
        press_caps_key(emu, 56)
        ok, text = emu.wait_for("Pane:Dst", 25, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(4, "Right Arrow did not focus Pane:Dst",
                             text, emu)
        emu.press_key("l")
        ok, text = emu.wait_for("Log Drive", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(4, "Log Drive modal did not appear in Pane:Dst",
                             text, emu)
        emu.type_line("C:")
        ok, text = emu.wait_for(
            [
                "Src:A0:",
                "Dst:C:/",
                "Pane:Dst",
                "00DIR/",
                "<DIR>",
                "00FILE.TXT",
                LFN_ALPHA_NAME,
                f"{LFN_DIR_NAME}/",
                LFN_TRUNC_DISP,
            ],
            45, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                4, "Dest pane [L]og C: LFN listing failed or overwrote Src",
                text, emu,
            )
        if text.find(LFN_ALPHA_NAME) >= text.find(f"{LFN_DIR_NAME}/"):
            return fail_step(
                4, "Case-insensitive LFN sort order failed (Alpha vs Dir)",
                text, emu,
            )

        # Descend into 00DIR inside Right Dest pane (row 0 = 00DIR)
        emu.press_key(13)
        ok, text = emu.wait_for(
            ["Src:A0:", "Dst:C:/00DIR", "00SUB"], 35, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(
                4, "Failed to descend into Dst:C:/00DIR", text, emu
            )

        # Press [X] to swap panes: Src:C:/00DIR | Dst:A0:, then Left -> Src
        emu.press_key("x")
        ok, text = emu.wait_for(
            ["Src:C:/00DIR", "Dst:A0:"], 30, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(
                4, "Swap panes [X] did not move VFS state to Src", text, emu
            )
        press_caps_key(emu, 53)
        ok, text = emu.wait_for("Pane:Src", 25, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(4, "Left Arrow did not return focus to Pane:Src",
                             text, emu)
        print("[+] Step 4: Dest pane C:/ log, Dst:C:/00DIR descent, and [X] "
              "swap verified without overwriting Src.", flush=True)

        # Step 5: View 00SUB.TXT, copy to A0:FMNEXT.TXT, and ascend via '..'
        print("[*] Step 5: Viewing 00SUB.TXT, copying to A0:FMNEXT.TXT, and "
              "ascending via '..'...", flush=True)
        # Row 0 is '..', Row 1 is 00SUB.TXT -> 'j' selects 00SUB.TXT
        emu.press_key("j")
        time.sleep(1.0)
        emu.press_key("v")
        ok, text = emu.wait_for(
            ["FILEMGR VIEW", "NEXTCPM_FILEMGR_SUB_CANARY"],
            35, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                5, "FILEMGR VFS Quick Viewer failed on 00SUB.TXT", text, emu
            )
        emu.press_key("q")
        ok, text = emu.wait_for("Src:C:/00DIR", 25, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(5, "Failed to return from viewer", text, emu)

        # Cross-volume copy C:/00DIR/00SUB.TXT -> A0:FMNEXT.TXT
        emu.press_key("c")
        ok, text = emu.wait_for("Copy To", 20, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(5, "Copy To modal did not open", text, emu)
        emu.type_line("FMNEXT.TXT")
        ok, text = emu.wait_for(
            ["Src:C:/00DIR", "FMNEXT"], 45, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(
                5, "VFS -> CP/M copy (FMNEXT.TXT) failed", text, emu
            )

        # Ascend back to C:/ via '..' ('k' then Enter)
        emu.press_key("k")
        time.sleep(1.0)
        emu.press_key(13)
        ok, text = emu.wait_for(
            ["Src:C:/", "00FILE"], 35, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(5, "Parent '..' ascent to C:/ failed", text, emu)
        print("[+] Step 5: Subdir descent, VFS Viewer, C:->A: Copy, and '..' "
              "ascent verified.", flush=True)

        # Step 6: Descend into LFN directory 00LongDirName and [V]iew LFN file
        print("[*] Step 6: Descending into LFN directory C:/00LongDirName "
              "and viewing LongSubDocument.txt...", flush=True)
        # Sorted rows: 0=00DIR/, 1=00FILE.TXT, 2=00longAlpha.txt,
        #              3=00LongDirName/ -> press 'j' x3 then Enter
        for _ in range(3):
            emu.press_key("j")
            time.sleep(0.5)
        emu.press_key(13)
        ok, text = emu.wait_for(
            ["../", LFN_SUB_NAME], 35, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(
                6, f"Failed to descend into LFN dir {LFN_DIR_NAME}", text, emu
            )
        # Row 0 is '../', Row 1 is LongSubDocument.txt -> 'j' then 'v'
        emu.press_key("j")
        time.sleep(1.0)
        emu.press_key("v")
        ok, text = emu.wait_for(
            ["FILEMGR VIEW", "NEXTCPM_FILEMGR_LFN_CANARY"],
            35, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                6, f"Quick Viewer failed on LFN file {LFN_SUB_NAME}", text, emu
            )
        emu.press_key("q")
        ok, text = emu.wait_for(LFN_SUB_NAME, 25, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(6, "Failed to return from LFN viewer", text, emu)
        emu.press_key("k")
        time.sleep(1.0)
        emu.press_key(13)
        ok, text = emu.wait_for(
            ["Src:C:/", LFN_ALPHA_NAME], 35, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(6, "Parent '../' ascent from LFN dir failed",
                             text, emu)
        print("[+] Step 6: LFN subdir descent, LongSubDocument.txt view, "
              "and ascent verified.", flush=True)

        # Step 7: Direct [E]dit of C:/00FILE.TXT into SE_NEXT.COM via API +119
        print("[*] Step 7: Opening C:/00FILE.TXT directly in SE_NEXT.COM via "
              "[E]dit (API +119)...", flush=True)
        # Row 0 is 00DIR/, Row 1 is 00FILE.TXT -> 'j' then 'e'
        emu.press_key("j")
        time.sleep(1.0)
        emu.press_key("e")
        ok, text = emu.wait_for(
            ["NEXTCPM_FILEMGR_ROOT_CANARY", "^K: Editor keys"],
            45, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                7, "Direct [E]dit of C:/00FILE.TXT via API +119 failed",
                text, emu,
            )
        print("[+] Step 7: C:/00FILE.TXT loaded in SE_NEXT.COM editor via "
              "Host API +119.", flush=True)

        # Step 8: Open A:FMNEXT.TXT to confirm copy fidelity and exit cleanly
        print("[*] Step 8: Verifying A:FMNEXT.TXT content and exiting cleanly "
              "to A>...", flush=True)
        emu.press_ctrl("w")
        ok, text = emu.wait_for("set 80x24", 25, poll=2, abort_on=bdos_err)
        if not ok:
            return fail_step(8, "Failed to close C:/00FILE.TXT", text, emu)
        emu.press_key("o")
        ok, text = emu.wait_for(
            "filename to open", 25, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(8, "Open File browser did not open", text, emu)
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("A:")
        ok, text = emu.wait_for(
            ["DRIVE A", "FMNEXT.TXT"], 30, poll=3, abort_on=bdos_err
        )
        if not ok:
            return fail_step(
                8, "Switch to DRIVE A: or FMNEXT.TXT listing failed",
                text, emu,
            )
        emu.type_line("FMNEXT.TXT")
        ok, text = emu.wait_for(
            ["NEXTCPM_FILEMGR_SUB_CANARY", "^K: Editor keys"],
            35, poll=3, abort_on=bdos_err,
        )
        if not ok:
            return fail_step(
                8, "A:FMNEXT.TXT copy fidelity verification failed", text, emu
            )
        emu.press_ctrl("q")
        ok, text = emu.wait_for("A>", 30, poll=3, abort_on=bdos_err)
        if not ok:
            return fail_step(8, "Clean exit to A> prompt failed", text, emu)
        print("[+] Step 8: A:FMNEXT.TXT verified and SE_NEXT.COM exited "
              "cleanly to A>.", flush=True)
    finally:
        emu.stop()

    elapsed = time.time() - start_time
    print(f"[+] All NextCPM FILEMGR.PRL tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--mmc", default=MMC_DEFAULT, help="Workspace MMC image path"
    )
    ap.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="ZRCP TCP port"
    )
    ap.add_argument(
        "--rebuild-mmc",
        action="store_true",
        help="Recreate MMC image from template before running",
    )
    ap.add_argument(
        "--keep-shots",
        action="store_true",
        help="Retain diagnostic BMP screenshots in scratch/",
    )
    args = ap.parse_args()
    return 0 if run_test(args) else 1


if __name__ == "__main__":
    sys.exit(main())
