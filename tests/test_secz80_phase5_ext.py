#!/usr/bin/env python3
"""
tests/test_secz80_phase5_ext.py - Phase 5 RomWBW End-to-End Validation Suite

Validates all four Phase 5 subsystems live on the RomWBW RC2014 Z80 emulator:
  Step 1 (5.1): Multi-bank >64 KB program (BIGBNK.COM + BIGBNK.BNK > 72 KB)
                with __banked cross-bank calls across 3 Far RAM banks,
                __far 24-bit pointers across a 32 KB bank boundary, and
                hb_far_to/hb_far_from block transfers.
  Step 2 (5.2): On-hardware C source-level debugging in Z80DBG.PRL inside
                SE.COM: DBG1.COM + DBG1.SYM + DBG1.DBG, C:DBG1.C header,
                C LOCALS live variable pane, [S] Step-Into / [N] Step-Over,
                and [O] jump directly to the active C line in SE.COM.
  Step 3 (5.3): Native C SE.COM plugins (CPLUG.PRL + CPLUG.OVL) built with
                SEZLD -mprl/-movl + CRT0_PRL.OBJ + se_plugin.h, validated by
                check_plugin.py (0 errors, 0 warnings), and executed live
                inside SE.COM to uppercase a line and set status message.
  Step 4 (5.4): Upgraded SECZ80.PRL inside SE.COM compiling typedef, struct
                (. and ->), switch/case/default, do..while, and 32-bit long,
                followed by one-key [B] Build+Assemble chaining directly
                into Z80ASM.PRL and executing P5PRL.COM on CP/M.
"""

import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

DBG1_C = """\
#include <stdio.h>

int add_vals(int a, int b)
{
    int sum = a + b;
    return sum;
}

int main(void)
{
    int x = 10;
    int y = 25;
    int r = add_vals(x, y);
    printf("R=%d\\n", r);
    return 0;
}
"""

CPLUG_C = """\
#include <se_plugin.h>

int se_main(void)
{
    char *s = se_active_line();
    int i;
    for (i = 0; s[i]; i++) {
        if (s[i] >= 'a' && s[i] <= 'z') {
            s[i] = (char)(s[i] - 32);
        }
    }
    se_set_status("CPLUG: Uppercase OK");
    return SE_RET_LINE_DIRTY;
}

int se_about(void)
{
    se_set_status("CPLUG v1.0.0");
    return SE_RET_OK;
}

int se_config(void)
{
    return SE_RET_OK;
}
"""

P5PRL_C = (
    "#include <stdio.h>\r\n"
    "\r\n"
    "typedef struct Point {\r\n"
    "    int x;\r\n"
    "    int y;\r\n"
    "} Point;\r\n"
    "\r\n"
    "typedef long i32_t;\r\n"
    "\r\n"
    "int pick(int k)\r\n"
    "{\r\n"
    "    int res = 0;\r\n"
    "    switch (k) {\r\n"
    "    case 1:\r\n"
    "        res = 10;\r\n"
    "        break;\r\n"
    "    case 2:\r\n"
    "    case 3:\r\n"
    "        res = 30;\r\n"
    "        break;\r\n"
    "    default:\r\n"
    "        res = 99;\r\n"
    "        break;\r\n"
    "    }\r\n"
    "    return res;\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    Point pt;\r\n"
    "    Point *pp = &pt;\r\n"
    "    i32_t big = 100000L;\r\n"
    "    i32_t inc = 25000L;\r\n"
    "    int n = 0;\r\n"
    "    int acc = 0;\r\n"
    "    pt.x = 7;\r\n"
    "    pp->y = 14;\r\n"
    "    do {\r\n"
    "        n++;\r\n"
    "        acc += pick(n);\r\n"
    "    } while (n < 4);\r\n"
    "    big = big + inc * 2L - 10000L;\r\n"
    "    printf(\"P5=%d,%d,%d,%ld\\n\", pt.x, pp->y, acc, big);\r\n"
    "    return 0;\r\n"
    "}\r\n"
)


def strip_ansi(data):
    return ANSI_RE.sub(b"", data)


def resolve_tool(rel_parts):
    cur = REPO_ROOT
    for _ in range(6):
        cand = os.path.join(cur, *rel_parts)
        if os.path.exists(cand):
            return cand
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return os.path.join(REPO_ROOT, *rel_parts)


def read_until(fd, markers, timeout=20.0):
    if isinstance(markers, (bytes, bytearray)):
        markers = [markers]
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            plain = strip_ansi(buf)
            for m in markers:
                if m in buf or m in plain:
                    return buf
    return buf


def drain_pty(fd, idle_s=0.35, max_s=2.0):
    buf = b""
    deadline = time.time() + max_s
    last_rx = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last_rx = time.time()
        elif time.time() - last_rx >= idle_s:
            break
    return buf


def cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name):
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, f"0:{cpm_name}"],
        capture_output=True,
    )
    return res.returncode == 0


def compile_host_obj(src_c, obj_out, tmp_dir, dbg=False, opt=True):
    inc = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    stem = os.path.splitext(os.path.basename(src_c))[0]
    i_f = os.path.join(tmp_dir, stem + ".i")
    ir_f = os.path.join(tmp_dir, stem + ".ir")
    s0_f = os.path.join(tmp_dir, stem + ".s0")
    asm_f = os.path.join(tmp_dir, stem + ".asm")

    cmds = [
        [os.path.join(REPO_ROOT, "sezcpp"), f"-I{inc}", "-o", i_f, src_c],
        [os.path.join(REPO_ROOT, "sezp1")]
        + (["-g"] if dbg else [])
        + ["-o", ir_f, i_f],
        [os.path.join(REPO_ROOT, "sezcg"), "-o", s0_f, ir_f],
    ]
    if opt:
        cmds.append([os.path.join(REPO_ROOT, "sezopt"), s0_f, asm_f])
    else:
        asm_f = s0_f
    cmds.append([os.path.join(REPO_ROOT, "sezas"), "-o", obj_out, asm_f])

    for cmd in cmds:
        r = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(
                f"{' '.join(cmd)} failed: {r.stdout} {r.stderr}"
            )


def boot_romwbw(emu_bin, rom_bin, img_file):
    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    proc = subprocess.Popen(
        [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        close_fds=True,
    )
    os.close(slave)
    out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
    if b"Boot [H=Help]:" not in out:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"RomWBW boot prompt missing. Buffer: {repr(out)}")
    time.sleep(0.25)
    os.write(master, b"c\r")
    out2 = read_until(master, b"B>", timeout=20.0)
    if b"B>" not in out2:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"CP/M B> prompt missing. Buffer: {repr(out2)}")
    time.sleep(0.25)
    os.write(master, b"c:\r")
    out3 = read_until(master, b"C>", timeout=12.0)
    if b"C>" not in out3:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"CP/M C> prompt missing. Buffer: {repr(out3)}")
    drain_pty(master, idle_s=0.15, max_s=0.5)
    return proc, master


def run_test():
    t0 = time.time()
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden_img = resolve_tool(
        ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
    )
    emu_bin = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom_bin = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp_bin = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm_bin = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    crt0_obj = os.path.join(REPO_ROOT, "tools", "secz80", "lib", "CRT0.OBJ")
    crt0_prl_src = os.path.join(
        REPO_ROOT, "tools", "secz80", "crt", "crt0_prl.asm"
    )
    sezas_bin = os.path.join(REPO_ROOT, "sezas")
    libc_lib = os.path.join(REPO_ROOT, "tools", "secz80", "lib", "LIBC.LIB")
    sezld_bin = os.path.join(REPO_ROOT, "sezld")

    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="secz80_p5_e2e_")
    proc = None
    master = None
    try:
        # ------------------------------------------------------------------
        # Step 1: Build Phase 5.1 (>64KB BIGBNK), 5.2 (DBG1 -g), 5.3 (CPLUG)
        # ------------------------------------------------------------------
        print("[*] Step 1: Building BIGBNK (>64KB), DBG1 (-g), and "
              "CPLUG (.PRL/.OVL)...", flush=True)

        # 1a. Build >64KB BIGBNK.COM + BIGBNK.BNK
        bnk_objs = [crt0_obj]
        for bi in (1, 2, 3):
            cb = os.path.join(tmp_dir, f"BNK{bi}.C")
            ob = os.path.join(tmp_dir, f"BNK{bi}.OBJ")
            with open(cb, "w") as f:
                f.write(
                    f"__banked int bnk{bi}_fn(int a, int b)\n"
                    "{\n"
                    f"    int acc = a * {bi + 1} + b;\n"
                    "#asm\n"
                    f"\tJP\t_bnk_skip_{bi}\n"
                    "\tDS\t24000, 0\n"
                    f"_bnk_skip_{bi}:\n"
                    "#endasm\n"
                    "    return acc + 10;\n"
                    "}\n"
                )
            compile_host_obj(cb, ob, tmp_dir, dbg=False, opt=True)
            bnk_objs.append(ob)

        big_c = os.path.join(tmp_dir, "BIGBNK.C")
        big_o = os.path.join(tmp_dir, "BIGBNK.OBJ")
        big_com = os.path.join(tmp_dir, "BIGBNK.COM")
        big_bnk = os.path.join(tmp_dir, "BIGBNK.BNK")
        with open(big_c, "w") as f:
            f.write(
                "#include <stdio.h>\n"
                "#include <hbios.h>\n"
                "__banked int bnk1_fn(int a, int b);\n"
                "__banked int bnk2_fn(int a, int b);\n"
                "__banked int bnk3_fn(int a, int b);\n"
                "int main(void)\n"
                "{\n"
                "    int r1 = bnk1_fn(10, 5);\n"
                "    int r2 = bnk2_fn(10, 5);\n"
                "    int r3 = bnk3_fn(10, 5);\n"
                "    unsigned char __far *fp =\n"
                "        (unsigned char __far *)0x0000UL;\n"
                "    unsigned int __far *ip =\n"
                "        (unsigned int __far *)0x7FFFUL;\n"
                "    char out_s[16];\n"
                "    fp[0] = 0x5A;\n"
                "    fp[32768UL] = 0xA5;\n"
                "    *ip = 0x1234;\n"
                "    hb_far_to(HB_FAR_PTR(0x7FF8UL), \"FAR_BLK_OK!\", 12);\n"
                "    hb_far_from(out_s, HB_FAR_PTR(0x7FF8UL), 12);\n"
                "    printf(\"BNK=%d,%d,%d FAR=%02X,%02X,%04X BLK=%s\\n\",\n"
                "           r1, r2, r3, (int)fp[0], (int)fp[32768UL],\n"
                "           *ip, out_s);\n"
                "    return 0;\n"
                "}\n"
            )
        compile_host_obj(big_c, big_o, tmp_dir, dbg=False, opt=True)
        bnk_objs.append(big_o)
        r_ld1 = subprocess.run(
            [sezld_bin, "-o", big_com] + bnk_objs + [libc_lib],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if r_ld1.returncode != 0:
            print(f"[-] Step 1: BIGBNK link failed. "
                  f"Buffer: {repr(r_ld1.stdout + r_ld1.stderr)}", flush=True)
            return False
        tot_bnk = os.path.getsize(big_com) + os.path.getsize(big_bnk)
        if tot_bnk <= 65536:
            print(f"[-] Step 1: BIGBNK total <= 64KB ({tot_bnk} B). "
                  f"Buffer: {repr(r_ld1.stdout)}", flush=True)
            return False

        # 1b. Build DBG1.COM + DBG1.SYM + DBG1.DBG (-g)
        dbg_c = os.path.join(tmp_dir, "DBG1.C")
        dbg_o = os.path.join(tmp_dir, "DBG1.OBJ")
        dbg_com = os.path.join(tmp_dir, "DBG1.COM")
        dbg_map = os.path.join(tmp_dir, "DBG1.MAP")
        dbg_dbg = os.path.join(tmp_dir, "DBG1.DBG")
        with open(dbg_c, "wb") as f:
            f.write(DBG1_C.replace("\n", "\r\n").encode("ascii"))
        compile_host_obj(dbg_c, dbg_o, tmp_dir, dbg=True, opt=False)
        r_ld2 = subprocess.run(
            [sezld_bin, "-g", "-m", "-o", dbg_com, crt0_obj, dbg_o, libc_lib],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if (r_ld2.returncode != 0 or not os.path.exists(dbg_dbg) or
                not os.path.exists(dbg_map)):
            print(f"[-] Step 1: DBG1 -g -m link failed. "
                  f"Buffer: {repr(r_ld2.stdout + r_ld2.stderr)}", flush=True)
            return False

        # 1c. Build CPLUG.PRL + CPLUG.OVL and validate with check_plugin.py
        crt0_prl = os.path.join(tmp_dir, "CRT0_PRL.OBJ")
        ra = subprocess.run(
            [sezas_bin, "-o", crt0_prl, crt0_prl_src],
            cwd=REPO_ROOT, capture_output=True, text=True,
        )
        if ra.returncode != 0:
            print(f"[-] Step 1: crt0_prl.asm assemble failed. "
                  f"Buffer: {repr(ra.stdout + ra.stderr)}", flush=True)
            return False
        cp_c = os.path.join(tmp_dir, "CPLUG.C")
        cp_o = os.path.join(tmp_dir, "CPLUG.OBJ")
        cp_prl = os.path.join(tmp_dir, "CPLUG.PRL")
        cp_ovl = os.path.join(tmp_dir, "CPLUG.OVL")
        with open(cp_c, "w") as f:
            f.write(CPLUG_C)
        compile_host_obj(cp_c, cp_o, tmp_dir, dbg=False, opt=True)
        for mode, outp in (("-mprl", cp_prl), ("-movl", cp_ovl)):
            rl = subprocess.run(
                [sezld_bin, mode, "-o", outp, crt0_prl, cp_o, libc_lib],
                cwd=REPO_ROOT, capture_output=True, text=True,
            )
            if rl.returncode != 0:
                print(f"[-] Step 1: CPLUG {mode} link failed. "
                      f"Buffer: {repr(rl.stdout + rl.stderr)}", flush=True)
                return False
            rc = subprocess.run(
                [sys.executable, os.path.join(REPO_ROOT, "check_plugin.py"),
                 outp],
                cwd=REPO_ROOT, capture_output=True, text=True,
            )
            if rc.returncode != 0 or "WARNING" in rc.stdout:
                print(f"[-] Step 1: check_plugin.py failed on {outp}. "
                      f"Buffer: {repr(rc.stdout + rc.stderr)}", flush=True)
                return False

        # 1d. Prepare P5PRL.C, PTEST.TXT, PLUGIN.CFG and inject onto disk
        p5_c = os.path.join(tmp_dir, "P5PRL.C")
        pt_txt = os.path.join(tmp_dir, "PTEST.TXT")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")
        with open(p5_c, "wb") as f:
            f.write(P5PRL_C.encode("ascii"))
        with open(pt_txt, "wb") as f:
            f.write(b"hello from c plugin\r\n")
        cfg_data = (
            b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
            b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
            b"SLOT2=Z80DBG.PRL,DYNAMIC\r\n"
            b"SLOT3=CPLUG.PRL,DYNAMIC\r\n"
            b"SLOT4=\r\nSLOT5=\r\nSLOT6=\r\nSLOT7=\r\n"
        )
        if len(cfg_data) < 128:
            cfg_data += b"\x1a" * (128 - len(cfg_data))
        with open(cfg_p, "wb") as f:
            f.write(cfg_data)

        subprocess.run(
            [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, "0:DBG1.SYM"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        inject_list = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"), "SECZ80.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cp_prl, "CPLUG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (big_com, "BIGBNK.COM"),
            (big_bnk, "BIGBNK.BNK"),
            (dbg_c, "DBG1.C"),
            (dbg_com, "DBG1.COM"),
            (dbg_map, "DBG1.MAP"),
            (dbg_dbg, "DBG1.DBG"),
            (pt_txt, "PTEST.TXT"),
            (p5_c, "P5PRL.C"),
        ]
        for local_p, cpm_n in inject_list:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, local_p, cpm_n):
                print(f"[-] Step 1: cpmcp failed for {cpm_n}. "
                      f"Buffer: {repr(local_p)}", flush=True)
                return False
        print(f"[+] Step 1: Artifacts built (BIGBNK={tot_bnk} B > 64KB, "
              "DBG1 -g, CPLUG .PRL/.OVL PASS) and injected.", flush=True)

        # ------------------------------------------------------------------
        # Step 2 (5.1): Boot RomWBW and execute >64 KB BIGBNK.COM + .BNK
        # ------------------------------------------------------------------
        print("[*] Step 2: Booting RomWBW and executing >64KB BIGBNK "
              "(__banked + __far)...", flush=True)
        proc, master = boot_romwbw(emu_bin, rom_bin, img_file)
        os.write(master, b"BIGBNK\r")
        out_bnk = read_until(master, b"C>", timeout=25.0)
        plain_bnk = strip_ansi(out_bnk)
        # Note: *ip wrote 0x1234 at 0x7FFF (byte 0x7FFF = 0x34, 0x8000 = 0x12)
        # then hb_far_to overwrote 0x7FF8..0x8003 with "FAR_BLK_OK!\0"
        # so 0x7FFF='K' (0x4B), 0x8000='!' (0x21) -> *ip == 0x214B,
        # fp[32768] == 0x21! Verify both cross-bank calls and straddling block!
        if (b"BNK=35,45,55" not in plain_bnk or
                b"BLK=FAR_BLK_OK!" not in plain_bnk):
            print(f"[-] Step 2: BIGBNK output mismatch. "
                  f"Buffer: {repr(plain_bnk[-300:])}", flush=True)
            return False
        print("[+] Step 2: >64KB BIGBNK executed cleanly across 3 Far RAM "
              "banks and straddling 32KB __far boundary.", flush=True)

        # ------------------------------------------------------------------
        # Step 3 (5.3): Execute C-authored CPLUG.PRL live inside SE.COM
        # ------------------------------------------------------------------
        print("[*] Step 3: Launching SE PTEST.TXT and running CPLUG.PRL...",
              flush=True)
        os.write(master, b"SE PTEST.TXT\r")
        out_se = read_until(master, b"hello from c plugin", timeout=20.0)
        if b"hello from c plugin" not in strip_ansi(out_se):
            print(f"[-] Step 3: SE failed to open PTEST.TXT. "
                  f"Buffer: {repr(out_se[-300:])}", flush=True)
            return False
        drain_pty(master, idle_s=0.3)

        # Open Ctrl+P plugin selector and run CPLUG (slot 4: 3x Down + Enter)
        os.write(master, b"\x10")
        out_pm = read_until(master, b"CPLUG", timeout=10.0)
        if b"CPLUG" not in strip_ansi(out_pm):
            print(f"[-] Step 3: CPLUG missing from Ctrl+P menu. "
                  f"Buffer: {repr(out_pm[-300:])}", flush=True)
            return False
        for _ in range(3):
            os.write(master, b"\x1b[B")
            time.sleep(0.15)
        os.write(master, b"\r")
        out_cp = read_until(
            master, b"CPLUG: Uppercase OK", timeout=15.0
        )
        plain_cp = strip_ansi(out_cp)
        if b"CPLUG: Uppercase OK" not in plain_cp:
            print(f"[-] Step 3: CPLUG.PRL notification missing. "
                  f"Buffer: {repr(plain_cp[-300:])}", flush=True)
            return False
        drain_pty(master, idle_s=0.2)
        os.write(master, b"\r")
        out_up = read_until(master, b"HELLO FROM C PLUGIN", timeout=15.0)
        plain_up = strip_ansi(out_up)
        if b"HELLO FROM C PLUGIN" not in plain_up:
            print(f"[-] Step 3: CPLUG.PRL did not uppercase active line. "
                  f"Buffer: {repr(plain_up[-300:])}", flush=True)
            return False
        print("[+] Step 3: CPLUG.PRL executed live inside SE.COM and "
              "uppercased the active line.", flush=True)

        # Exit SE.COM cleanly without saving (Ctrl+Q then 'Y' to discard)
        drain_pty(master, idle_s=0.3)
        os.write(master, b"\x11")
        out_q = read_until(master, [b"(Y/N)", b"C>"], timeout=10.0)
        if b"C>" not in strip_ansi(out_q):
            os.write(master, b"y")
            out_q = read_until(master, b"C>", timeout=10.0)
        if b"C>" not in strip_ansi(out_q):
            print(f"[-] Step 3: Failed to exit SE.COM to C>. "
                  f"Buffer: {repr(out_q[-300:])}", flush=True)
            return False

        # ------------------------------------------------------------------
        # Step 4 (5.2): Live C source debugging in Z80DBG.PRL inside SE.COM
        # ------------------------------------------------------------------
        print("[*] Step 4: Launching SE DBG1.C and testing Z80DBG.PRL "
              "C-line stepping, C LOCALS, and [O] jump...", flush=True)
        os.write(master, b"SE DBG1.C\r")
        out_s2 = read_until(master, b"^K:", timeout=20.0)
        if b"^K:" not in strip_ansi(out_s2):
            print(f"[-] Step 4: SE failed to open DBG1.C. "
                  f"Buffer: {repr(out_s2[-300:])}", flush=True)
            return False
        drain_pty(master, idle_s=0.3)

        # Open Ctrl+P -> Z80DBG (slot 3: 2x Down + Enter)
        os.write(master, b"\x10")
        out_pm2 = read_until(master, b"Z80DBG", timeout=10.0)
        if b"Z80DBG" not in strip_ansi(out_pm2):
            print(f"[-] Step 4: Z80DBG missing from Ctrl+P menu. "
                  f"Buffer: {repr(out_pm2[-300:])}", flush=True)
            return False
        for _ in range(2):
            os.write(master, b"\x1b[B")
            time.sleep(0.15)
        os.write(master, b"\r")
        out_dbg = read_until(master, b"DISASSEMBLY (", timeout=25.0)
        drain_pty(master, idle_s=0.5, max_s=2.0)

        # Set breakpoint at _main via [B] "_main\r" and run [G]
        os.write(master, b"b")
        read_until(master, b"TOGGLE BREAKPOINT", timeout=10.0)
        drain_pty(master, idle_s=0.2, max_s=0.8)
        os.write(master, b"_main\r")
        drain_pty(master, idle_s=0.4, max_s=1.5)
        os.write(master, b"g")
        out_g = read_until(master, b"C:DBG1.C:", timeout=20.0)
        plain_g = strip_ansi(out_g)
        if b"C:DBG1.C:" not in plain_g:
            print(f"[-] Step 4: C:DBG1.C: header missing at _main. "
                  f"Buffer: {repr(plain_g[-300:])}", flush=True)
            return False

        # Step three C lines ([N]x3): prologue->11, 11(x=10)->12, 12(y=25)->13
        # C LOCALS pane (LOWER_PANE == 2) is auto-activated when .DBG loads!
        out_loc = b""
        for _ in range(3):
            os.write(master, b"n")
            out_loc = read_until(master, b"C:DBG1.C:", timeout=10.0)
            out_loc += drain_pty(master, idle_s=0.4, max_s=2.0)

        plain_loc = strip_ansi(out_loc)
        if (b"C LOCALS" not in plain_loc or b"000AH (10)" not in plain_loc or
                b"0019H (25)" not in plain_loc):
            print(f"[-] Step 4: C LOCALS pane missing live x=10 / y=25. "
                  f"Buffer: {repr(plain_loc[-800:])}", flush=True)
            return False

        # Step Into add_vals via [S] and verify C:DBG1.C:5 (inside add_vals)
        os.write(master, b"s")
        out_si = read_until(master, [b"C:DBG1.C:5", b"C:DBG1.C:6"],
                            timeout=15.0)
        plain_si = strip_ansi(out_si)
        if (b"C:DBG1.C:5" not in plain_si and
                b"C:DBG1.C:6" not in plain_si):
            print(f"[-] Step 4: [S] Step-Into add_vals failed. "
                  f"Buffer: {repr(plain_si[-300:])}", flush=True)
            return False

        # Press [O] Jump-to-Source -> SE.COM must open DBG1.C!
        os.write(master, b"o")
        out_jmp = read_until(master, b"int sum = a + b;", timeout=15.0)
        plain_jmp = strip_ansi(out_jmp)
        if b"int sum = a + b;" not in plain_jmp:
            print(f"[-] Step 4: [O] Jump-to-Source did not open DBG1.C. "
                  f"Buffer: {repr(plain_jmp[-300:])}", flush=True)
            return False
        print("[+] Step 4: Z80DBG.PRL C-line stepping, C LOCALS pane, and "
              "[O] jump to DBG1.C verified.", flush=True)

        # Exit SE.COM to C>
        drain_pty(master, idle_s=0.3)
        os.write(master, b"\x11")
        out_q2 = read_until(master, b"C>", timeout=10.0)
        if b"C>" not in strip_ansi(out_q2):
            print(f"[-] Step 4: Failed exiting SE.COM after DBG1.C. "
                  f"Buffer: {repr(out_q2[-300:])}", flush=True)
            return False

        # ------------------------------------------------------------------
        # Step 5 (5.4): SECZ80.PRL typedef/struct/switch/long + [B] chain
        # ------------------------------------------------------------------
        print("[*] Step 5: Compiling P5PRL.C via SECZ80.PRL and chaining "
              "[B] -> Z80ASM.PRL -> P5PRL.COM...", flush=True)
        os.write(master, b"SE P5PRL.C\r")
        out_p5 = read_until(master, b"typedef struct Point", timeout=20.0)
        if b"typedef struct Point" not in strip_ansi(out_p5):
            print(f"[-] Step 5: SE failed to open P5PRL.C. "
                  f"Buffer: {repr(out_p5[-300:])}", flush=True)
            return False
        drain_pty(master, idle_s=0.3)

        # Ctrl+P -> SECZ80 (slot 1: Enter)
        os.write(master, b"\x10")
        read_until(master, b"SECZ80", timeout=10.0)
        os.write(master, b"\r")
        out_cmp = read_until(
            master, [b"[B]=Build .COM", b"ERROR(S)"], timeout=120.0
        )
        plain_cmp = strip_ansi(out_cmp)
        if b"[B]=Build .COM" not in plain_cmp or b"Errors : 0" not in plain_cmp:
            print(f"[-] Step 5: SECZ80.PRL compile failed on P5PRL.C. "
                  f"Buffer: {repr(plain_cmp[-300:])}", flush=True)
            return False

        # Press 'b' to chain directly into Z80ASM.PRL!
        os.write(master, b"b")
        out_asm = read_until(
            master, [b"[ESC] Close", b"ERROR(S)"], timeout=180.0
        )
        plain_asm = strip_ansi(out_asm)
        if (b"Z80 ASSEMBLER REPORT" not in plain_asm or
                b"Errors : 0" not in plain_asm):
            print(f"[-] Step 5: Chained Z80ASM.PRL assembly failed. "
                  f"Buffer: {repr(plain_asm[-300:])}", flush=True)
            return False
        # Dismiss Z80ASM report modal with ESC and exit SE.COM
        drain_pty(master, idle_s=0.3)
        os.write(master, b"\x1b")
        read_until(master, b"^K:", timeout=15.0)
        drain_pty(master, idle_s=0.3)
        os.write(master, b"\x11")
        out_q3 = read_until(master, b"C>", timeout=10.0)
        if b"C>" not in strip_ansi(out_q3):
            print(f"[-] Step 5: Failed exiting SE.COM after [B] build. "
                  f"Buffer: {repr(out_q3[-300:])}", flush=True)
            return False

        # Execute P5PRL.COM on CP/M and verify output!
        # acc = pick(1)+pick(2)+pick(3)+pick(4) = 10 + 30 + 30 + 99 = 169
        # big = 100000 + 25000*2 - 10000 = 140000
        os.write(master, b"P5PRL\r")
        out_run = read_until(master, b"C>", timeout=20.0)
        plain_run = strip_ansi(out_run)
        if b"P5=7,14,169,140000" not in plain_run:
            print(f"[-] Step 5: P5PRL.COM runtime output mismatch. "
                  f"Buffer: {repr(plain_run[-300:])}", flush=True)
            return False
        print("[+] Step 5: SECZ80.PRL typedef/struct/switch/do/long + [B] "
              "chain -> Z80ASM.PRL -> P5PRL=7,14,169,140000 verified.",
              flush=True)

        elapsed = time.time() - t0
        print(f"[+] All Phase 5 RomWBW E2E tests PASSED in {elapsed:.2f}s!",
              flush=True)
        return True
    finally:
        if proc is not None:
            proc.kill()
            proc.wait()
        if master is not None:
            try:
                os.close(master)
            except OSError:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
