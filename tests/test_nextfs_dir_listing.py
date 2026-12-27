#!/usr/bin/env python3
"""test_nextfs_dir_listing.py - Live ZEsarUX validation of NEXTFS.PRL C: dir.

Reproduces and validates NEXTFS.PRL directory listing behavior in SE_NEXT.COM
when opening files off the NextZXOS native C: drive (FAT32 SD card):

  1. Stages controlled C:/ fixtures alongside stock NextZXOS lowercase dirs
     (demos, docs, dot, games, nextzxos, sys, tools, ...):
       - C:/UPPER83.TXT            (uppercase 8.3 file)
       - C:/lower83.txt            (lowercase 8.3 file)
       - C:/longfilename_test.txt  (LFN > 8.3, short alias LONGFI~1.TXT)
       - C:/UPDIR/UFILE.TXT        (uppercase subdirectory + file)
       - C:/lowdir/LFILE.TXT       (lowercase subdirectory + file)
  2. Boots headless ZEsarUX TBBlue into NextCPM and imports SE_NEXT.COM,
     NEXTFS.PRL, PLUGIN.PRL, HELPNEXT.OVL, and PLUGIN.CFG onto A:.
  3. Opens SE_NEXT.COM Open File browser ('o'), switches to C:, and captures
     the complete rendered DRIVE C:/ directory listing.
  4. Audits visibility of uppercase 8.3 files, lowercase 8.3 files, long
     filenames vs 8.3 short aliases, uppercase directories, and lowercase
     directories.
  5. Tests direct path open for C:/UPDIR/UFILE.TXT and C:/lowdir/LFILE.TXT
     to separate VFS_CMD_LIST_DIR (DOS_CATALOG) defects from DOS_OPEN.

Adheres strictly to AGENTS.md Rules 9 and 10.
"""

import argparse
import os
import re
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
    NextCpmEmulator,
    PLUGINS_DIR,
    SE_NEXT,
    TEMPLATE,
    fail_step,
)

MMC_DEFAULT = os.path.join(PROJECT_DIR, "disks", "tbblue_nextfs_dir.mmc")
DEFAULT_PORT = 10079

STOCK_LOWER_DIRS = ("demos", "docs", "dot", "games", "nextzxos", "sys")
UP_FILE_CONTENT = "Uppercase UPDIR nested file OK"
LOW_FILE_CONTENT = "Lowercase lowdir nested file OK"
PROJ_FILE_CONTENT = "Nested LFN file inside MyProjectsDir OK"
LONG_TRUNC_FILE = "very_long_filename_beyond_23_chars.txt"
LONG_TRUNC_DISP = "very_long_filename_be.."
PAGE2_TAIL_FILE = "z_page2_tail_lfn.txt"
KEY_CAPS_SHIFT = 133


def press_caps_key(emu, ascii_code):
    """Send Caps Shift + key on NextCPM (e.g. '6'=Down, '8'=Right)."""
    ns.zrcp(emu.sock, f"send-keys-event {KEY_CAPS_SHIFT} 1 1")
    time.sleep(0.15)
    ns.zrcp(emu.sock, f"send-keys-event {ascii_code} 1 1")
    time.sleep(0.3)
    ns.zrcp(emu.sock, f"send-keys-event {ascii_code} 0 1")
    ns.zrcp(emu.sock, f"send-keys-event {KEY_CAPS_SHIFT} 0 1")
    time.sleep(0.6)


def press_down_arrow(emu):
    """Send Down Arrow (Caps Shift + '6' on NextCPM)."""
    press_caps_key(emu, 54)


def press_right_arrow(emu):
    """Send Right Arrow (Caps Shift + '8' on NextCPM)."""
    press_caps_key(emu, 56)


def press_pgup(emu):
    """Send Page Up (Caps Shift + '4' = Inv Video on NextCPM)."""
    press_caps_key(emu, 52)


def press_pgdn(emu):
    """Send Page Down (Caps Shift + '9' = Graph on NextCPM)."""
    press_caps_key(emu, 57)


def find_grid_cell(page_text, needle, col_width=25, left_pad=3):
    """Locate 0-based (row, col) of needle inside a 3-column browser page."""
    lines = page_text.splitlines()
    eq_seen = 0
    grid_row = 0
    for line in lines:
        if "========" in line:
            eq_seen += 1
            continue
        if eq_seen < 2:
            continue
        if "--------" in line:
            break
        if len(line) <= left_pad:
            continue
        for col in range(3):
            start = left_pad + col * col_width
            cell = line[start:start + col_width].strip()
            if cell == needle:
                return grid_row, col
        grid_row += 1
    return None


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


def mtools_capture(*args):
    """Run an mtools command and return (returncode, combined output)."""
    ns._ensure_mtools_path()
    env = dict(os.environ, MTOOLS_SKIP_CHECK="1")
    res = subprocess.run(
        list(args),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return res.returncode, res.stdout


def stage_image(mmc, rebuild=False):
    """Step 1: Prepare workspace MMC image and stage C:/ dir test fixtures."""
    zip_path = find_cpm3_zip()
    if rebuild and os.path.exists(mmc):
        os.remove(mmc)

    plugin_files = [
        os.path.join(PLUGINS_DIR, name)
        for name in ("HELPNEXT.OVL", "NEXTFS.PRL", "PLUGIN.PRL")
    ]
    for path in [SE_NEXT] + plugin_files:
        if not os.path.isfile(path):
            print(f"[-] Step 1: Missing binary {path}. Buffer: ''",
                  flush=True)
            return None

    # Check if cached MMC already has all C:/ fixtures (avoid allocating new
    # root clusters via mtools after NextZXOS has created CPM-A.P3D).
    fixtures_needed = (
        "UPPER83", "lower83", "longfilename_test.txt",
        LONG_TRUNC_FILE, PAGE2_TAIL_FILE, "MFILE12",
        "UPDIR", "lowdir", "MyProjectsDir",
    )
    need_import = False
    if os.path.exists(mmc) and not rebuild:
        rc_chk, mdir_chk = mtools_capture("mdir", "-i", f"{mmc}@@1M", "::/")
        if rc_chk != 0 or any(m not in mdir_chk for m in fixtures_needed):
            os.remove(mmc)

    if not os.path.exists(mmc):
        os.makedirs(os.path.dirname(mmc), exist_ok=True)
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
        plugin_cfg = os.path.join(tmp, "PLUGIN.CFG")
        with open(plugin_cfg, "wb") as fp:
            fp.write(
                b"SLOT0=NEXTFS.PRL,DYNAMIC\r\n"
                b"SLOT1=\r\nSLOT2=\r\nSLOT3=\r\n"
            )
        mtools_capture("mmd", "-D", "s", "-i", target, "::/STAGE")
        for src in [SE_NEXT] + plugin_files + [plugin_cfg]:
            ns.mtools("mcopy", "-o", "-i", target, src, "::/STAGE/")

        if need_import:
            upper83 = os.path.join(tmp, "UPPER83.TXT")
            lower83 = os.path.join(tmp, "lower83.txt")
            lfn_file = os.path.join(tmp, "longfilename_test.txt")
            trunc_file = os.path.join(tmp, LONG_TRUNC_FILE)
            up_nested = os.path.join(tmp, "UFILE.TXT")
            low_nested = os.path.join(tmp, "LFILE.TXT")
            proj_nested = os.path.join(tmp, "project_notes_v2.txt")
            page2_a = os.path.join(tmp, "page2_alpha_lfn.txt")
            page2_z = os.path.join(tmp, PAGE2_TAIL_FILE)
            with open(upper83, "wb") as fp:
                fp.write(b"Uppercase 8.3 fixture\r\n")
            with open(lower83, "wb") as fp:
                fp.write(b"Lowercase 8.3 fixture\r\n")
            with open(lfn_file, "wb") as fp:
                fp.write(b"Long filename fixture (> 8.3)\r\n")
            with open(trunc_file, "wb") as fp:
                fp.write(b"Over-23-char LFN fixture\r\n")
            with open(up_nested, "wb") as fp:
                fp.write(UP_FILE_CONTENT.encode("ascii") + b"\r\n")
            with open(low_nested, "wb") as fp:
                fp.write(LOW_FILE_CONTENT.encode("ascii") + b"\r\n")
            with open(proj_nested, "wb") as fp:
                fp.write(PROJ_FILE_CONTENT.encode("ascii") + b"\r\n")
            with open(page2_a, "wb") as fp:
                fp.write(b"Page 2 overflow helper\r\n")
            with open(page2_z, "wb") as fp:
                fp.write(b"Page 2 tail LFN fixture\r\n")

            ns.mtools("mcopy", "-o", "-i", target, upper83, "::/UPPER83.TXT")
            ns.mtools("mcopy", "-o", "-i", target, lower83, "::/lower83.txt")
            ns.mtools(
                "mcopy", "-o", "-i", target, lfn_file,
                "::/longfilename_test.txt",
            )
            ns.mtools(
                "mcopy", "-o", "-i", target, trunc_file,
                f"::/{LONG_TRUNC_FILE}",
            )
            ns.mtools(
                "mcopy", "-o", "-i", target, page2_a,
                "::/page2_alpha_lfn.txt",
            )
            ns.mtools(
                "mcopy", "-o", "-i", target, page2_z, f"::/{PAGE2_TAIL_FILE}"
            )
            for idx in range(1, 13):
                filler = os.path.join(tmp, f"MFILE{idx:02d}.TXT")
                with open(filler, "wb") as fp:
                    fp.write(f"Batch filler {idx}\r\n".encode("ascii"))
                ns.mtools(
                    "mcopy", "-o", "-i", target, filler,
                    f"::/MFILE{idx:02d}.TXT",
                )
            mtools_capture("mmd", "-D", "s", "-i", target, "::/UPDIR")
            ns.mtools(
                "mcopy", "-o", "-i", target, up_nested, "::/UPDIR/UFILE.TXT"
            )
            mtools_capture("mmd", "-D", "s", "-i", target, "::/lowdir")
            ns.mtools(
                "mcopy", "-o", "-i", target, low_nested, "::/lowdir/LFILE.TXT"
            )
            mtools_capture("mmd", "-D", "s", "-i", target, "::/MyProjectsDir")
            ns.mtools(
                "mcopy", "-o", "-i", target, proj_nested,
                "::/MyProjectsDir/project_notes_v2.txt",
            )

    rc, mdir_out = mtools_capture("mdir", "-i", target, "::/")
    if rc != 0:
        print(f"[-] Step 1: mdir inspection failed. Buffer: {mdir_out!r}",
              flush=True)
        return None
    for marker in fixtures_needed:
        if marker not in mdir_out:
            print(f"[-] Step 1: Fixture {marker!r} missing from FAT image. "
                  f"Buffer: {mdir_out[-300:]!r}", flush=True)
            return None
    return need_import


def capture_c_pages(emu, bdos_err):
    """Capture all pages of the DRIVE C:/ Open File listing."""
    pages = []
    ok, page1 = emu.wait_for(
        ["DRIVE C:/", "longfilename_test.txt"], 40, poll=3, abort_on=bdos_err
    )
    if not ok:
        return False, page1, pages
    pages.append(page1)
    m = re.search(r"Page\s+(\d+)\s*/\s*(\d+)", page1)
    total_pages = int(m.group(2)) if m else 1
    for pnum in range(2, total_pages + 1):
        ok_p = False
        txt_p = ""
        for _ in range(2):
            press_pgdn(emu)
            ok_p, txt_p = emu.wait_for(
                f"Page {pnum}/", 15, poll=2, abort_on=bdos_err
            )
            if ok_p:
                break
        pages.append(txt_p)
        if not ok_p:
            break
    if total_pages > 1:
        for _ in range(total_pages - 1):
            for _ in range(2):
                press_pgup(emu)
                ok_back, _ = emu.wait_for(
                    "Page 1/", 15, poll=2, abort_on=bdos_err
                )
                if ok_back:
                    break
    return True, "\n".join(pages), pages


def run_test(mmc, port, rebuild=False, keep_shots=False):
    t0 = time.time()
    bdos_err = ["BDOS ERR", "Bdos Err"]

    print("[*] Step 1: Preparing MMC image and C:/ directory fixtures...",
          flush=True)
    need_import = stage_image(mmc, rebuild=rebuild)
    if need_import is None:
        return False
    print("[+] Step 1: Staged UPPER83.TXT, lower83.txt, "
          "longfilename_test.txt, UPDIR/, and lowdir/ on C:/.", flush=True)

    print("[*] Step 2: Booting ZEsarUX NextCPM to A> prompt...", flush=True)
    if need_import:
        emu0 = NextCpmEmulator(mmc, port=port, keep_shots=keep_shots)
        try:
            ok, text = emu0.wait_for("imported", 240, poll=10)
            if not ok:
                return fail_step(2, "First-boot CP/M import failed",
                                 text, emu0)
        finally:
            emu0.stop()

    emu = NextCpmEmulator(mmc, port=port, keep_shots=keep_shots)
    try:
        ok, text = emu.wait_for_prompt(timeout=120, poll=5)
        if not ok:
            return fail_step(2, "NextCPM did not reach A> prompt", text, emu)
        print("[+] Step 2: Reached NextCPM A> prompt.", flush=True)

        print("[*] Step 3: Importing SE_NEXT.COM and NEXTFS.PRL to A:...",
              flush=True)
        for fname in ("SE_NEXT.COM", "NEXTFS.PRL", "PLUGIN.PRL",
                      "HELPNEXT.OVL", "PLUGIN.CFG"):
            emu.type_line(f"ERASE A:{fname}")
            ok, text = emu.wait_for_prompt(timeout=20, poll=1.5)
            if not ok:
                return fail_step(3, f"ERASE failed for {fname}", text, emu)
        emu.type_line("IMPORT C:/STAGE/*.* A:")
        ok, text = emu.wait_for_prompt(timeout=120, poll=4)
        if not ok or "imported" not in text:
            return fail_step(3, "IMPORT C:/STAGE/*.* failed", text, emu)
        print("[+] Step 3: Imported SE_NEXT.COM and plugins onto A:.",
              flush=True)

        print("[*] Step 4: Launching SE_NEXT and switching Open browser to "
              "C:...", flush=True)
        emu.type_line("SE_NEXT")
        ok, text = emu.wait_for(
            ["SE - Screen Editor", "Plugin System"],
            45,
            poll=3,
            abort_on=bdos_err,
        )
        if not ok:
            return fail_step(4, "SE_NEXT splash did not appear", text, emu)
        emu.press_key("o")
        ok, text = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok:
            return fail_step(4, "Open File browser did not open", text, emu)
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("C:")
        ok, combined, pages = capture_c_pages(emu, bdos_err)
        if not ok:
            return fail_step(4, "Failed to list C:/ via NEXTFS.PRL",
                             combined, emu)
        print(f"[+] Step 4: Captured DRIVE C:/ listing ({len(pages)} page(s)).",
              flush=True)

        print("[*] Step 5: Auditing captured DRIVE C:/ Open File listing...",
              flush=True)
        for idx, ptxt in enumerate(pages, 1):
            print(f"--- Captured DRIVE C:/ Page {idx} ---", flush=True)
            print(ptxt, flush=True)
            print("--- End Page ---", flush=True)

        upper_combined = combined.upper()
        has_upper83 = "UPPER83.TXT" in combined
        has_lower83_exact = "lower83.txt" in combined
        has_lower83_upper = "LOWER83.TXT" in combined
        has_lfn_full = "longfilename_test.txt" in combined
        has_lfn_trunc = LONG_TRUNC_DISP in combined
        has_lfn_dir = "MyProjectsDir/" in combined
        has_lfn_short = "LONGFI~1.TXT" in upper_combined
        has_contrib_short = "CONTRI~1.MD" in upper_combined
        has_updir = "UPDIR/" in upper_combined
        has_lowdir = "LOWDIR/" in upper_combined
        stock_seen = [
            d for d in STOCK_LOWER_DIRS if (d.upper() + "/") in upper_combined
        ]

        print("[*] Step 5 Findings Summary:", flush=True)
        print(f"    UPPER83.TXT visible            : {has_upper83}", flush=True)
        print(f"    lower83.txt visible (exact)    : {has_lower83_exact}",
              flush=True)
        print(f"    LOWER83.TXT visible (upper)    : {has_lower83_upper}",
              flush=True)
        print(f"    longfilename_test.txt (LFN)    : {has_lfn_full}",
              flush=True)
        print(f"    {LONG_TRUNC_DISP} (trunc): {has_lfn_trunc}",
              flush=True)
        print(f"    MyProjectsDir/ (LFN dir)       : {has_lfn_dir}",
              flush=True)
        print(f"    LONGFI~1.TXT (8.3 alias)       : {has_lfn_short}",
              flush=True)
        print(f"    CONTRI~1.MD (8.3 alias)        : {has_contrib_short}",
              flush=True)
        print(f"    UPDIR/ (uppercase dir) visible : {has_updir}", flush=True)
        print(f"    lowdir/ (lowercase dir) visible: {has_lowdir}", flush=True)
        print(f"    Stock lowercase dirs visible   : {stock_seen} "
              f"(of {list(STOCK_LOWER_DIRS)})", flush=True)

        # Step 6: Select MyProjectsDir/ via [TAB]+arrows, verify nested LFN
        print("[*] Step 6: Selecting MyProjectsDir/ via [TAB]+arrows, "
              "verifying nested LFN and [TAB] open...", flush=True)
        pos = find_grid_cell(pages[0], "MyProjectsDir/")
        if pos is None:
            return fail_step(
                6, "MyProjectsDir/ cell coordinates not found on Page 1",
                pages[0], emu
            )
        target_row, target_col = pos
        emu.press_ctrl("i")
        time.sleep(0.8)
        for _ in range(target_row):
            press_down_arrow(emu)
        for _ in range(target_col):
            press_right_arrow(emu)
        ok_sel, txt_sel = emu.wait_for(
            "MYPROJ~1/", 20, poll=2, abort_on=bdos_err
        )
        if not ok_sel:
            return fail_step(
                6, f"[TAB]+({target_row},{target_col}) on MyProjectsDir/ did "
                "not auto-fill MYPROJ~1/", txt_sel, emu
            )
        emu.press_key(13)
        ok_mp, txt_mp = emu.wait_for(
            ["../", "project_notes_v2.txt"], 30, poll=3, abort_on=bdos_err
        )
        if not ok_mp:
            return fail_step(
                6, "Entering MyProjectsDir/ via [TAB]+Enter did not show "
                "../ and project_notes_v2.txt", txt_mp, emu
            )
        emu.press_ctrl("i")
        time.sleep(0.8)
        press_right_arrow(emu)
        ok_tab, txt_tab = emu.wait_for(
            "PROJEC~1.TXT", 20, poll=2, abort_on=bdos_err
        )
        if not ok_tab:
            return fail_step(
                6, "[TAB]+Right on project_notes_v2.txt did not auto-fill "
                "PROJEC~1.TXT", txt_tab, emu
            )
        emu.press_key(13)
        ok_open_lfn, txt_open_lfn = emu.wait_for(
            PROJ_FILE_CONTENT, 30, poll=3, abort_on=bdos_err
        )
        if not ok_open_lfn:
            return fail_step(
                6, "[TAB]+Enter failed to open nested LFN file",
                txt_open_lfn, emu
            )
        print("[+] Step 6: MyProjectsDir/ [TAB] entry, nested LFN listing, "
              "and [TAB]+Right+Enter open verified.", flush=True)

        # Step 7: Re-open browser, verify lowdir/ -> ../ -> C:/ & direct open
        print("[*] Step 7: Testing lowdir/ -> ../ -> C:/ traversal and "
              "direct open of UPDIR/UFILE.TXT and lowdir/LFILE.TXT...",
              flush=True)
        emu.press_ctrl("o")
        ok_re0, txt_re0 = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok_re0:
            return fail_step(
                7, "Open browser failed after LFN file open", txt_re0, emu
            )
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("C:")
        ok_c0, txt_c0 = emu.wait_for(
            ["DRIVE C:/", "longfilename_test.txt"],
            30, poll=3, abort_on=bdos_err
        )
        if not ok_c0:
            return fail_step(7, "Failed returning to C:/ root", txt_c0, emu)
        emu.type_line("lowdir/")
        ok_ld, txt_ld = emu.wait_for(
            ["../", "LFILE.TXT"], 30, poll=3, abort_on=bdos_err
        )
        if not ok_ld:
            return fail_step(
                7, "Entering lowdir/ did not list ../ and LFILE.TXT",
                txt_ld, emu
            )
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("..")
        ok_updir_back, txt_back = emu.wait_for(
            ["DRIVE C:/", "longfilename_test.txt"],
            30, poll=3, abort_on=bdos_err
        )
        if not ok_updir_back:
            return fail_step(
                7, "Parent '..' navigation back to DRIVE C:/ failed",
                txt_back, emu
            )
        emu.type_line("UPDIR/UFILE.TXT")
        ok_up, txt_up = emu.wait_for(
            UP_FILE_CONTENT, 30, poll=3, abort_on=bdos_err
        )
        if not ok_up:
            return fail_step(
                7, "Failed to open C:/UPDIR/UFILE.TXT", txt_up, emu
            )
        emu.press_ctrl("o")
        ok_re, txt_re = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok_re:
            return fail_step(7, "Open browser failed after UPDIR open",
                             txt_re, emu)
        emu.type_line("/lowdir/LFILE.TXT")
        ok_low, txt_low = emu.wait_for(
            LOW_FILE_CONTENT, 30, poll=3, abort_on=bdos_err
        )
        if not ok_low:
            return fail_step(
                7, "Failed to open C:/lowdir/LFILE.TXT", txt_low, emu
            )
        print("[+] Step 7: Traversal (lowdir/ -> ../ -> C:/) and direct open "
              "verified.", flush=True)

        # Step 8: Open multi-chunk (>128B) C:/README.MD after dir listing to
        # verify full load with zero LFN/chunk-buffer leakage (Bug 2.2.39).
        print("[*] Step 8: Opening multi-chunk C:/README.MD (1,372 B) after "
              "dir listing to verify no truncation or LFN leakage...",
              flush=True)
        emu.press_ctrl("o")
        ok_re2, txt_re2 = emu.wait_for(
            "filename to open", 20, poll=2, abort_on=bdos_err
        )
        if not ok_re2:
            return fail_step(8, "Open browser failed before README.MD",
                             txt_re2, emu)
        for _ in range(3):
            emu.press_backspace()
        emu.type_line("C:")
        ok_c2, txt_c2 = emu.wait_for(
            ["DRIVE C:/", "README.MD"], 30, poll=3, abort_on=bdos_err
        )
        if not ok_c2:
            return fail_step(8, "Failed listing C:/ before README.MD",
                             txt_c2, emu)
        emu.type_line("README.MD")
        ok_rm1, txt_rm1 = emu.wait_for(
            ["Official System Distribution", "|Title |Version|",
             "Contributor Requests"],
            30, poll=3, abort_on=bdos_err
        )
        if not ok_rm1:
            return fail_step(
                8, "C:/README.MD truncated or corrupted past 128B boundary",
                txt_rm1, emu
            )
        if "MyProjectsDir" in txt_rm1 or "yond_23" in txt_rm1:
            return fail_step(
                8, "Dir listing LFN leaked into C:/README.MD buffer",
                txt_rm1, emu
            )
        emu.press_ctrl("g")
        ok_rm2, txt_rm2 = emu.wait_for(
            ["Garry Lancaster", "SpecNext Ltd"],
            25, poll=3, abort_on=bdos_err
        )
        if not ok_rm2:
            return fail_step(
                8, "C:/README.MD missing tail lines (SpecNext Ltd) at EOF",
                txt_rm2, emu
            )
        print("[+] Step 8: Multi-chunk C:/README.MD loaded completely "
              "(top through SpecNext Ltd) with zero LFN leakage.", flush=True)

        defects = []
        if not has_upper83:
            defects.append("uppercase 8.3 file UPPER83.TXT missing")
        if not has_lower83_exact and not has_lower83_upper:
            defects.append("lowercase 8.3 file lower83.txt missing")
        if not has_lfn_full:
            defects.append("LFN file longfilename_test.txt not shown verbatim")
        if not has_lfn_trunc:
            defects.append(f"truncated LFN {LONG_TRUNC_DISP} missing")
        if not has_lfn_dir:
            defects.append("LFN directory MyProjectsDir/ not shown verbatim")
        if len(pages) < 2 or PAGE2_TAIL_FILE not in combined:
            defects.append(f"3-col multi-page Page 2/2 ({PAGE2_TAIL_FILE}) "
                           "missing")
        if not has_updir:
            defects.append("uppercase directory UPDIR/ missing from C: listing")
        if "MFILE12.TXT" not in upper_combined:
            defects.append("batch filler entry MFILE12.TXT missing")
        if not has_lowdir:
            defects.append("lowercase directory lowdir/ missing from C: "
                           "listing")
        if len(stock_seen) < len(STOCK_LOWER_DIRS):
            missing = [d for d in STOCK_LOWER_DIRS if d not in stock_seen]
            defects.append(f"NextZXOS lowercase dirs missing: {missing}")

        if defects:
            for item in defects:
                print(f"[-] Step 5: Defect confirmed: {item}", flush=True)
            print(f"[-] Step 5: NEXTFS.PRL C: directory listing failed "
                  f"validation ({len(defects)} defect(s)). "
                  f"Buffer: {repr(combined[-300:])}", flush=True)
            return False

        elapsed = time.time() - t0
        print("[+] Step 5: All files and directories (uppercase + lowercase) "
              "visible on DRIVE C:/.", flush=True)
        print(f"[+] All NEXTFS Directory Listing tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        emu.stop()


def main():
    parser = argparse.ArgumentParser(
        description="Validate NEXTFS.PRL C: directory listing in ZEsarUX."
    )
    parser.add_argument(
        "--mmc", default=MMC_DEFAULT, help="Workspace MMC image path."
    )
    parser.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help="ZRCP TCP port."
    )
    parser.add_argument(
        "--rebuild", action="store_true", help="Rebuild MMC image from base."
    )
    parser.add_argument(
        "--keep-shots", action="store_true", help="Keep diagnostic BMPs."
    )
    args = parser.parse_args()
    ok = run_test(
        mmc=args.mmc,
        port=args.port,
        rebuild=args.rebuild,
        keep_shots=args.keep_shots,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
