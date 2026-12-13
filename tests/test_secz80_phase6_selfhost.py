#!/usr/bin/env python3
"""
tests/test_secz80_phase6_selfhost.py - Phase 6.2 Self-Hosting Validation Suite

Validates the full 3-stage self-hosting bootstrap of all 8 SECZ80 CP/M-80
toolchain binaries live on the RomWBW RC2014 Z80 emulator:
  - Step 1: Stage 1 host Linux SECZ80 cross-compiles all 8 CP/M .COM binaries
            and verifies CCP headroom (BSS_END <= 0xCF00).
  - Step 2: Stage 2 native RomWBW CP/M build using Stage 1 tools compiles all
            14 toolchain C sources, links all 8 .COM binaries, and verifies
            CCP headroom (BSS_END <= 0xCF00).
  - Step 3: Stage 3 native RomWBW CP/M build using Stage 2 tools compiles all
            14 toolchain C sources, links all 8 .COM binaries, and verifies
            CCP headroom (BSS_END <= 0xCF00).
  - Step 4: Verifies 100% SHA-256 byte-for-byte identity (Stage 2 == Stage 3)
            across all 8 self-hosted .COM binaries.
"""

import os
import shutil
import sys
import tempfile
import time

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(REPO_ROOT, "tools", "secz80"))

import bootstrap_secz80 as bs  # noqa: E402


def run_test():
    t0 = time.time()
    img_file = bs.ensure_disk_image()
    emu_bin = bs.resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom_bin = bs.resolve_tool(
        ["tools", "romwbw_src", "Binary", "RC2014_std.rom"]
    )
    cpmcp_bin = bs.resolve_tool(
        ["tools", "romwbw_src", "Tools", "Linux", "cpmcp"]
    )
    cpmrm_bin = bs.resolve_tool(
        ["tools", "romwbw_src", "Tools", "Linux", "cpmrm"]
    )

    tmp_dir = tempfile.mkdtemp(prefix="secz80_p6_selfhost_")
    s1_dir = os.path.join(tmp_dir, "stage1")
    s2_dir = os.path.join(tmp_dir, "stage2")
    s3_dir = os.path.join(tmp_dir, "stage3")
    os.makedirs(s1_dir)
    os.makedirs(s2_dir)
    os.makedirs(s3_dir)

    try:
        # ------------------------------------------------------------------
        # Step 1: Stage 1 host cross-compile of all 8 CP/M .COM binaries
        # ------------------------------------------------------------------
        print("[*] Step 1: Cross-compiling Stage 1 (8 CP/M tools on host)...",
              flush=True)
        try:
            s1 = bs.build_stage1_host(s1_dir, verbose=True)
        except Exception as exc:
            print(f"[-] Step 1: Stage 1 build failed. Buffer: {repr(str(exc))}",
                  flush=True)
            return False
        print("[+] Step 1: All 8 Stage 1 tools built and passed CCP audit.",
              flush=True)

        # ------------------------------------------------------------------
        # Step 2: Stage 2 native RomWBW CP/M self-build using Stage 1 tools
        # ------------------------------------------------------------------
        print("[*] Step 2: Running Stage 2 native RomWBW CP/M build...",
              flush=True)
        try:
            s2 = bs.build_stage_native(
                2, s1_dir, s2_dir, img_file,
                emu_bin, rom_bin, cpmcp_bin, cpmrm_bin, verbose=True
            )
        except Exception as exc:
            print(f"[-] Step 2: Stage 2 build failed. Buffer: {repr(str(exc))}",
                  flush=True)
            return False
        print("[+] Step 2: All 8 Stage 2 tools built natively and passed CCP.",
              flush=True)

        # ------------------------------------------------------------------
        # Step 3: Stage 3 native RomWBW CP/M self-build using Stage 2 tools
        # ------------------------------------------------------------------
        print("[*] Step 3: Running Stage 3 native RomWBW CP/M build...",
              flush=True)
        try:
            s3 = bs.build_stage_native(
                3, s2_dir, s3_dir, img_file,
                emu_bin, rom_bin, cpmcp_bin, cpmrm_bin, verbose=True
            )
        except Exception as exc:
            print(f"[-] Step 3: Stage 3 build failed. Buffer: {repr(str(exc))}",
                  flush=True)
            return False
        print("[+] Step 3: All 8 Stage 3 tools built natively and passed CCP.",
              flush=True)

        # ------------------------------------------------------------------
        # Step 4: Verify 100% SHA-256 byte-for-byte identity (Stage 2 == 3)
        # ------------------------------------------------------------------
        print("[*] Step 4: Auditing Stage 2 == Stage 3 SHA-256 identity...",
              flush=True)
        bs.print_summary_table(s1, s2, s3)
        mismatches = []
        for com_name, _tag, _stems in bs.TOOLS:
            if (s2[com_name]["sha256"] != s3[com_name]["sha256"] or
                    s2[com_name]["sha256_raw"] != s3[com_name]["sha256_raw"]):
                mismatches.append(
                    (com_name, s2[com_name]["sha256"], s3[com_name]["sha256"])
                )
        if mismatches:
            print(f"[-] Step 4: Stage 2 vs Stage 3 SHA-256 mismatch. "
                  f"Buffer: {repr(mismatches)}", flush=True)
            return False
        print("[+] Step 4: 100% SHA-256 byte-for-byte identity confirmed "
              "across all 8 self-hosted tools.", flush=True)

        elapsed = time.time() - t0
        print(f"[+] All Phase 6.2 Self-Hosting tests PASSED in "
              f"{elapsed:.2f}s!", flush=True)
        return True
    finally:
        for _c, stem in bs.SOURCES:
            for ext in (".C", ".I", ".IR", ".S0", ".ASM", ".OBJ"):
                bs.cpm_rm(cpmrm_bin, img_file, stem + ext)
        for _com_name, tag, _stems in bs.TOOLS:
            for pfx in ("S2", "S3"):
                bs.cpm_rm(cpmrm_bin, img_file, f"{pfx}{tag}.COM")
                bs.cpm_rm(cpmrm_bin, img_file, f"{pfx}{tag}.MAP")
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
