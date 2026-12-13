#!/usr/bin/env python3
"""
tools/secz80/build_sec_secz80.py - Build SEC.COM using the SECZ80 C toolchain

Compiles all 17 SEC.COM C translation units plus sec_hal_tramp.asm through
sezcpp -> sezp1 -> sezcg -> sezopt -> sezas -> sezld, links against CRT0.OBJ
and LIBC.LIB (with sec_hal_tramp.OBJ last so Far-RAM trampolines sit in Upper
Common RAM >= 0x8000), and verifies CCP stack safety (BSS_END <= 0xD000).
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
INC_SE = os.path.join(REPO_ROOT, "src", "include")
INC_CZ = os.path.join(REPO_ROOT, "tools", "secz80", "include")

SEC_C_SRCS = [
    "src/sec_cpm.c",
    "src/core/buffer.c",
    "src/core/memory.c",
    "src/core/editor.c",
    "src/core/block.c",
    "src/core/search.c",
    "src/core/ui_render.c",
    "src/core/ui_modal.c",
    "src/core/ui_browser.c",
    "src/core/config.c",
    "src/core/plugin_mgr.c",
    "src/core/beautify.c",
    "src/core/file_io.c",
    "src/hal/cpm/hal_cpm_console.c",
    "src/hal/cpm/hal_cpm_keyboard.c",
    "src/hal/cpm/hal_cpm_memory.c",
    "src/hal/cpm/hal_cpm_storage.c",
]


def run_step(cmd):
    r = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(f"[-] FAILED: {' '.join(cmd)}\n")
        if r.stdout:
            sys.stderr.write(r.stdout + "\n")
        if r.stderr:
            sys.stderr.write(r.stderr + "\n")
        return False, r.stdout
    return True, r.stdout


def build_sec(out_com, keep_tmp=False, opt=True):
    tmp = tempfile.mkdtemp(prefix="sec_secz80_")
    try:
        objs = [os.path.join(REPO_ROOT, "tools", "secz80", "lib", "CRT0.OBJ")]
        for rel in SEC_C_SRCS:
            src = os.path.join(REPO_ROOT, rel)
            stem = os.path.splitext(os.path.basename(rel))[0]
            i_f = os.path.join(tmp, stem + ".i")
            ir_f = os.path.join(tmp, stem + ".ir")
            s0_f = os.path.join(tmp, stem + ".s0")
            asm_f = os.path.join(tmp, stem + ".asm")
            obj_f = os.path.join(tmp, stem + ".OBJ")

            steps = [
                [os.path.join(REPO_ROOT, "sezcpp"),
                 "-D__CPM__", "-D__SECZ80__",
                 f"-I{INC_SE}", f"-I{INC_CZ}", "-o", i_f, src],
                [os.path.join(REPO_ROOT, "sezp1"), "-std=c99", "-o", ir_f, i_f],
                [os.path.join(REPO_ROOT, "sezcg"), "-o", s0_f, ir_f],
            ]
            if opt:
                steps.append([os.path.join(REPO_ROOT, "sezopt"), s0_f, asm_f])
            else:
                asm_f = s0_f
            steps.append([os.path.join(REPO_ROOT, "sezas"), "-o", obj_f, asm_f])

            for cmd in steps:
                ok, _ = run_step(cmd)
                if not ok:
                    return False
            objs.append(obj_f)

        # Assemble SECZ80 HAL plugin trampolines last (Upper Common RAM)
        tramp_asm = os.path.join(
            REPO_ROOT, "tools", "secz80", "sec_hal_tramp.asm"
        )
        tramp_obj = os.path.join(tmp, "sec_hal_tramp.OBJ")
        ok, _ = run_step([os.path.join(REPO_ROOT, "sezas"),
                          "-o", tramp_obj, tramp_asm])
        if not ok:
            return False
        objs.append(tramp_obj)

        libc = os.path.join(REPO_ROOT, "tools", "secz80", "lib", "LIBC.LIB")
        ok, ld_out = run_step(
            [os.path.join(REPO_ROOT, "sezld"), "-m", "-o", out_com]
            + objs + [libc]
        )
        if not ok:
            return False
        print(ld_out.strip(), flush=True)

        # Verify CCP headroom from generated .MAP
        map_path = os.path.splitext(out_com)[0] + ".MAP"
        com_sz = os.path.getsize(out_com)
        code_end = 0x0100 + com_sz
        bss_end = code_end
        if os.path.exists(map_path):
            with open(map_path, "r") as mf:
                for line in mf:
                    if line.startswith(";"):
                        continue
                    parts = line.split()
                    if len(parts) >= 3 and parts[1] == "BSS":
                        end_a = int(parts[0], 16) + int(parts[2])
                        if end_a > bss_end:
                            bss_end = end_a
        headroom = 0xD000 - bss_end
        print(f"[+] Built {out_com}: file={com_sz} B, "
              f"CODE+DATA end=0x{code_end:04X}, BSS end=0x{bss_end:04X}, "
              f"CCP headroom={headroom:+d} B", flush=True)
        if bss_end > 0xD000:
            print(f"[-] CCP OVERFLOW: BSS end 0x{bss_end:04X} > 0xD000!",
                  flush=True)
            return False
        if headroom < 256:
            print(f"[-] Stack headroom < 256 B ({headroom} B)!", flush=True)
            return False
        return True
    finally:
        if not keep_tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        else:
            print(f"[*] Kept temp build artifacts in {tmp}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="Build SEC.COM using SECZ80")
    ap.add_argument("-o", "--output",
                    default=os.path.join(REPO_ROOT, "SEC_CZ80.COM"))
    ap.add_argument("--keep-tmp", action="store_true")
    ap.add_argument("--no-opt", action="store_true")
    args = ap.parse_args()
    ok = build_sec(args.output, keep_tmp=args.keep_tmp, opt=not args.no_opt)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
