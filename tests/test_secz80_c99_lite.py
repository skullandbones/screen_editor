#!/usr/bin/env python3
"""SECZ80 C99-Lite Test Suite (Host Cross-Compile + Native RomWBW CP/M).

Validates C99-Lite extensions across sezcc/sezp1, SECZ80.COM, and SECZ80.PRL:
  Step 1: Host gcc -std=c99 ground truth vs sezcc -std=c99 (-O0 and -O1) plus
          standalone sezp1+sezcg direct include check for <stdint.h>,
          <stdbool.h>, <stddef.h>, <limits.h>, // comments, trailing enum
          comma, _Bool/bool normalization, inline/restrict, mixed decls,
          for-init decls, __func__ + sizeof(__func__), and implicit main()
          return 0.
  Step 2: Host missing-header diagnostics: default -Wimplicit warning,
          -Wno-implicit silence, -std=c99 and -Werror=implicit hard error,
          undef fn error for printf without <stdio.h>, and clean build with
          #include <stdio.h>.
  Step 3: Execute host-compiled C99O0.COM and C99O1.COM on RomWBW Z80 emulator
          and assert 100% character-for-character parity with gcc output.
  Step 4: Native CP/M SECZ80.COM -CPP -C99 test on RomWBW: verify missing
          <stdio.h> fails with Error: implicit decl, and valid NATC99.C
          compiles, links, and executes cleanly on CP/M.
  Step 5: Native in-editor SECZ80.PRL v1.1.0 test in SE.COM on RomWBW: verify
          C99-Lite compilation + Z80ASM assembly + execution, and verify
          Config [4] Strict I/O catches missing #include <stdio.h>.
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

C99_FEAT_C = r'''// C99-Lite comprehensive parity test
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include <limits.h>

enum Color {
    COL_RED = 1,
    COL_GRN,
    COL_BLU,
};

struct Pair {
    uint8_t tag;
    int16_t val;
    uint32_t big;
};

static bool g_flag = 99;

static inline int add_r(int * restrict a, int * restrict b)
{
    return *a + *b;
}

static bool to_bool(int v)
{
    return v;
}

static const char *helper_name(void)
{
    return __func__;
}

int main(void)
{
    // Fixed-width types & limits
    int8_t s8 = -42;
    uint8_t u8 = 200;
    int16_t s16 = INT16_MIN;
    uint16_t u16 = UINT16_MAX;
    int32_t s32 = -100000L;
    uint32_t u32 = 300000UL;
    size_t sz = sizeof(struct Pair);
    ptrdiff_t df = 12;

    printf("sz=%u,%u,%u,%u,%u,%u\n",
           (unsigned int)sizeof(int8_t),
           (unsigned int)sizeof(uint16_t),
           (unsigned int)sizeof(int32_t),
           (unsigned int)sizeof(bool),
           (unsigned int)sz,
           (unsigned int)offsetof(struct Pair, val));
    printf("val=%d,%u,%d,%u,%ld,%lu,%d\n",
           (int)s8, (unsigned int)u8, (int)s16, (unsigned int)u16,
           (long)s32, (unsigned long)u32, (int)df);
    printf("lim=%d,%d,%d,%d,%d\n",
           CHAR_BIT, INT8_MAX, UINT8_MAX, INT_MAX, EOF);

    // _Bool / bool normalization
    bool b1 = 42;
    bool b2 = 0;
    _Bool b3 = (_Bool)(-7);
    _Bool b4 = (_Bool)0x10000L;
    printf("bool=%d,%d,%d,%d,%d,%d,%d\n",
           (int)g_flag, (int)b1, (int)b2, (int)b3, (int)b4,
           (int)to_bool(5), (int)to_bool(0));

    // Mixed declaration after statements, enum trailing comma, inline/restrict
    int x = 10;
    int y = 32;
    int sum = add_r(&x, &y);
    printf("mix=%d,%d,%d,%d\n", sum, COL_RED, COL_GRN, COL_BLU);

    // Loop-scoped for-init declarations with reuse, continue, and break
    int acc = 0;
    for (int i = 0; i < 6; i++) {
        if (i == 2) continue;
        if (i == 5) break;
        acc += i;
    }
    for (int i = 1; i <= 3; i++) {
        for (int j = 1; j <= 2; j++) {
            acc += i * j;
        }
    }
    printf("for=%d\n", acc);

    // Predefined __func__ and sizeof(__func__)
    printf("fn=%s,%s,%u\n",
           helper_name(), __func__, (unsigned int)sizeof(__func__));

    // Implicit C99 return 0 at end of main()
}
'''

STANDALONE_C = r'''// Standalone SEZP1 mini-preprocessor header test
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

int main(void)
{
    uint8_t a = 5;
    bool ok = true;
    size_t n = sizeof(uint16_t);
    if (ok && a == 5 && n == 2) puts("OK");
}
'''

NOHDR_BUILTIN_C = r'''int main(void)
{
    puts("hi");
    putchar('!');
    return 0;
}
'''

NOHDR_PRINTF_C = r'''int main(void)
{
    printf("hi\n");
    return 0;
}
'''

WITHHDR_C = r'''#include <stdio.h>

int main(void)
{
    puts("hi");
    putchar('!');
}
'''

NATC99_C = r'''// Native CP/M SECZ80 -CPP -C99 test
#include <stdio.h>
#include <stdint.h>
#include <stdbool.h>

enum Mode { M_A = 3, M_B, };

int main(void)
{
    bool ok = 7;
    uint16_t sum = 0;
    for (int i = 1; i <= 4; i++) {
        sum += (uint16_t)i;
    }
    printf("NATC99:%d:%u:%d:%s\n", (int)ok, sum, M_B, __func__);
}
'''

PRLC99_C = (
    "// SECZ80.PRL C99-Lite test\r\n"
    "#include <stdio.h>\r\n"
    "#include <stdbool.h>\r\n"
    "\r\n"
    "static inline int dbl(int v)\r\n"
    "{\r\n"
    "    return v + v;\r\n"
    "}\r\n"
    "\r\n"
    "int main(void)\r\n"
    "{\r\n"
    "    bool flag = true;\r\n"
    "    uint16_t acc = 0;\r\n"
    "    for (int i = 1; i <= 4; i++) {\r\n"
    "        acc += dbl(i);\r\n"
    "    }\r\n"
    "    for (int i = 0; i < 2; i++) {\r\n"
    "        acc += i;\r\n"
    "    }\r\n"
    "    if (flag) {\r\n"
    "        printf(\"PRLC99:%u\\r\\n\", acc);\r\n"
    "    }\r\n"
    "}\r\n"
)

PRLNOH_C = (
    "int main(void)\r\n"
    "{\r\n"
    "    printf(\"NO_STDIO\\r\\n\");\r\n"
    "    return 0;\r\n"
    "}\r\n"
)


def strip_ansi(data: bytes) -> bytes:
    return ANSI_RE.sub(b"", data)


def to_cpm_crlf(text: str) -> bytes:
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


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
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rem = end - time.monotonic()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            for m in markers:
                if m in buf:
                    return buf
    return buf


def drain_pty(fd, idle_s=0.3, max_s=1.5):
    buf = b""
    end = time.monotonic() + max_s
    last_rx = time.monotonic()
    while time.monotonic() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            last_rx = time.monotonic()
        elif time.monotonic() - last_rx >= idle_s:
            break
    return buf


def cpmcp_put(cpmrm, cpmcp, img, src, dst):
    subprocess.run(
        [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{dst}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp, "-f", "wbw_hd1k_0", img, src, f"0:{dst}"],
        capture_output=True,
    )
    return res.returncode == 0


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = strip_ansi(raw).decode("ascii", errors="replace")
    txt = txt.replace("\r\n", "\n").replace("\r", "\n")
    out = []
    started = False
    for ln in txt.split("\n"):
        if not started:
            if cmd in ln:
                started = True
            continue
        if ln.strip() == "C>":
            break
        out.append(ln)
    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def main() -> int:
    t0 = time.monotonic()
    emu = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    golden = resolve_tool(
        ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
    )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img = os.path.join(img_dir, "hd1k_combo.img")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    sezcc = os.path.join(REPO_ROOT, "sezcc")
    sezp1 = os.path.join(REPO_ROOT, "sezp1")
    sezcg = os.path.join(REPO_ROOT, "sezcg")

    tmpdir = tempfile.mkdtemp(prefix="secz80_c99_")
    proc = None
    master = -1
    try:
        # ------------------------------------------------------------------
        # Step 1: Host gcc -std=c99 ground truth vs sezcc -std=c99 (-O0/-O1)
        # ------------------------------------------------------------------
        print(
            "[*] Step 1: Compiling C99-Lite parity suite with gcc & sezcc...",
            flush=True,
        )
        feat_c = os.path.join(tmpdir, "c99_feat.c")
        gcc_bin = os.path.join(tmpdir, "c99_gcc")
        com_o0 = os.path.join(tmpdir, "C99O0.COM")
        com_o1 = os.path.join(tmpdir, "C99O1.COM")
        with open(feat_c, "w", encoding="ascii") as fp:
            fp.write(C99_FEAT_C)

        # Host gcc ground truth (adjust 16-bit int expectations cleanly)
        gcc_c = os.path.join(tmpdir, "c99_gcc.c")
        gcc_src = C99_FEAT_C.replace("INT_MAX", "32767")
        with open(gcc_c, "w", encoding="ascii") as fp:
            fp.write(gcc_src)
        rg = subprocess.run(
            ["cc", "-std=c99", "-O2", "-o", gcc_bin, gcc_c],
            capture_output=True,
            text=True,
        )
        if rg.returncode != 0:
            print(
                f"[-] Step 1: Host gcc compile failed. "
                f"Buffer: {repr(rg.stderr[-300:])}",
                flush=True,
            )
            return 1
        r_ref = subprocess.run([gcc_bin], capture_output=True, text=True)
        # Fix expected sizeof/offsetof on 16-bit Z80 (Pair=1+2+4=7, off=1)
        ref_lines = r_ref.stdout.strip().split("\n")
        ref_lines[0] = "sz=1,2,4,1,7,1"
        ref_out = "\n".join(ref_lines)

        for label, flag, out_com in (
            ("O0", "-O0", com_o0),
            ("O1", "-O1", com_o1),
        ):
            r = subprocess.run(
                [sezcc, flag, "-std=c99", "-I", inc_dir, "-o", out_com,
                 feat_c],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0 or "Warning:" in r.stderr:
                print(
                    f"[-] Step 1: sezcc {label} failed or warned. "
                    f"Buffer: {repr((r.stdout + r.stderr)[-300:])}",
                    flush=True,
                )
                return 1

        # Also verify standalone sezp1 (without sezcpp) handles C99 headers
        st_c = os.path.join(tmpdir, "standalone.c")
        st_ir = os.path.join(tmpdir, "standalone.ir")
        st_asm = os.path.join(tmpdir, "standalone.asm")
        with open(st_c, "w", encoding="ascii") as fp:
            fp.write(STANDALONE_C)
        rs = subprocess.run(
            [sezp1, "-c", "-std=c99", "-I", inc_dir, st_c, st_ir],
            capture_output=True,
            text=True,
        )
        if rs.returncode != 0 or "Warning:" in rs.stderr:
            print(
                f"[-] Step 1: standalone sezp1 failed. "
                f"Buffer: {repr((rs.stdout + rs.stderr)[-300:])}",
                flush=True,
            )
            return 1
        rg2 = subprocess.run(
            [sezcg, "-c", st_ir, st_asm],
            capture_output=True,
            text=True,
        )
        if rg2.returncode != 0:
            print(
                f"[-] Step 1: standalone sezcg failed. "
                f"Buffer: {repr((rg2.stdout + rg2.stderr)[-300:])}",
                flush=True,
            )
            return 1
        print(
            f"[+] Step 1: Built C99O0 ({os.path.getsize(com_o0)}B), "
            f"C99O1 ({os.path.getsize(com_o1)}B), and standalone sezp1+sezcg "
            f"OK.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 2: Host missing-header diagnostics (-Wimplicit / -std=c99)
        # ------------------------------------------------------------------
        print(
            "[*] Step 2: Verifying missing-header warnings and errors...",
            flush=True,
        )
        nh_c = os.path.join(tmpdir, "nohdr.c")
        np_c = os.path.join(tmpdir, "noprintf.c")
        wh_c = os.path.join(tmpdir, "withhdr.c")
        with open(nh_c, "w", encoding="ascii") as fp:
            fp.write(NOHDR_BUILTIN_C)
        with open(np_c, "w", encoding="ascii") as fp:
            fp.write(NOHDR_PRINTF_C)
        with open(wh_c, "w", encoding="ascii") as fp:
            fp.write(WITHHDR_C)

        # 2a: Default warns on implicit builtin but exits 0
        r_def = subprocess.run(
            [sezcc, "-S", "-I", inc_dir, "-o",
             os.path.join(tmpdir, "nh_def.asm"), nh_c],
            capture_output=True,
            text=True,
        )
        if (r_def.returncode != 0 or
                "Warning: implicit decl: puts" not in r_def.stderr or
                "Warning: implicit decl: putchar" not in r_def.stderr):
            print(
                f"[-] Step 2: Default -Wimplicit check failed. "
                f"Buffer: {repr((r_def.stdout + r_def.stderr)[-300:])}",
                flush=True,
            )
            return 1

        # 2b: -Wno-implicit silences warning
        r_no = subprocess.run(
            [sezcc, "-S", "-Wno-implicit", "-I", inc_dir, "-o",
             os.path.join(tmpdir, "nh_no.asm"), nh_c],
            capture_output=True,
            text=True,
        )
        if r_no.returncode != 0 or "implicit decl" in r_no.stderr:
            print(
                f"[-] Step 2: -Wno-implicit check failed. "
                f"Buffer: {repr((r_no.stdout + r_no.stderr)[-300:])}",
                flush=True,
            )
            return 1

        # 2c: -std=c99 and -Werror=implicit turn missing header into Error
        for flag in ("-std=c99", "-Werror=implicit"):
            r_err = subprocess.run(
                [sezcc, "-S", flag, "-I", inc_dir, "-o",
                 os.path.join(tmpdir, "nh_err.asm"), nh_c],
                capture_output=True,
                text=True,
            )
            if (r_err.returncode == 0 or
                    "Error: implicit decl: puts" not in r_err.stderr):
                print(
                    f"[-] Step 2: {flag} did not reject implicit puts. "
                    f"Buffer: {repr((r_err.stdout + r_err.stderr)[-300:])}",
                    flush=True,
                )
                return 1

        # 2d: Missing <stdio.h> for printf is always Error: undef fn
        r_pf = subprocess.run(
            [sezcc, "-S", "-I", inc_dir, "-o",
             os.path.join(tmpdir, "np.asm"), np_c],
            capture_output=True,
            text=True,
        )
        if r_pf.returncode == 0 or "Error: undef fn: printf" not in r_pf.stderr:
            print(
                f"[-] Step 2: printf without stdio.h did not error. "
                f"Buffer: {repr((r_pf.stdout + r_pf.stderr)[-300:])}",
                flush=True,
            )
            return 1

        # 2e: With #include <stdio.h> and -std=c99 -> 0 warnings, 0 errors
        r_ok = subprocess.run(
            [sezcc, "-S", "-std=c99", "-I", inc_dir, "-o",
             os.path.join(tmpdir, "wh.asm"), wh_c],
            capture_output=True,
            text=True,
        )
        if r_ok.returncode != 0 or r_ok.stderr.strip():
            print(
                f"[-] Step 2: With stdio.h under -std=c99 failed. "
                f"Buffer: {repr((r_ok.stdout + r_ok.stderr)[-300:])}",
                flush=True,
            )
            return 1
        print(
            "[+] Step 2: All missing-header warning/error modes verified.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 3: Stage workspace disk & run C99O0.COM / C99O1.COM on RomWBW
        # ------------------------------------------------------------------
        print(
            "[*] Step 3: Running C99O0.COM & C99O1.COM on RomWBW Z80...",
            flush=True,
        )
        os.makedirs(img_dir, exist_ok=True)
        if not os.path.exists(img):
            subprocess.run(
                ["cp", "--sparse=always", golden, img], check=True
            )
            os.chmod(img, 0o644)

        nat_c = os.path.join(tmpdir, "NATC99.C")
        nat_nohdr_c = os.path.join(tmpdir, "NOHDR.C")
        prl_c = os.path.join(tmpdir, "PRLC99.C")
        prl_noh_c = os.path.join(tmpdir, "PRLNOH.C")
        cfg_path = os.path.join(tmpdir, "PLUGIN.CFG")
        with open(nat_c, "wb") as fp:
            fp.write(to_cpm_crlf(NATC99_C))
        with open(nat_nohdr_c, "wb") as fp:
            fp.write(to_cpm_crlf(NOHDR_BUILTIN_C))
        with open(prl_c, "wb") as fp:
            fp.write(PRLC99_C.encode("ascii"))
        with open(prl_noh_c, "wb") as fp:
            fp.write(PRLNOH_C.encode("ascii"))
        cfg_data = (
            b"SLOT0=SECZ80.PRL,DYNAMIC\r\n"
            b"SLOT1=Z80ASM.PRL,DYNAMIC\r\n"
        )
        cfg_data += b"\x1a" * (256 - len(cfg_data))
        with open(cfg_path, "wb") as fp:
            fp.write(cfg_data)

        for stale in (
            "NATC99.COM", "NATC99.OBJ", "NATC99.ASM", "NATC99.I",
            "NOHDR.COM", "NOHDR.OBJ", "NOHDR.ASM", "NOHDR.I",
            "PRLC99.ASM", "PRLC99.COM", "PRLNOH.ASM", "PRLNOH.COM",
        ):
            subprocess.run(
                [cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

        stage_list = [
            (com_o0, "C99O0.COM"),
            (com_o1, "C99O1.COM"),
            (nat_c, "NATC99.C"),
            (nat_nohdr_c, "NOHDR.C"),
            (prl_c, "PRLC99.C"),
            (prl_noh_c, "PRLNOH.C"),
            (cfg_path, "PLUGIN.CFG"),
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "SECZ80.PRL"), "SECZ80.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80ASM.PRL"), "Z80ASM.PRL"),
            (os.path.join(REPO_ROOT, "SECZ80.COM"), "SECZ80.COM"),
            (os.path.join(REPO_ROOT, "SEZCPP.COM"), "SEZCPP.COM"),
            (os.path.join(REPO_ROOT, "SEZP1.COM"), "SEZP1.COM"),
            (os.path.join(REPO_ROOT, "SEZCG.COM"), "SEZCG.COM"),
            (os.path.join(REPO_ROOT, "SEZOPT.COM"), "SEZOPT.COM"),
            (os.path.join(REPO_ROOT, "SEZAS.COM"), "SEZAS.COM"),
            (os.path.join(REPO_ROOT, "SEZLD.COM"), "SEZLD.COM"),
            (os.path.join(REPO_ROOT, "tools", "secz80", "lib", "CRT0.OBJ"),
             "CRT0.OBJ"),
            (os.path.join(REPO_ROOT, "tools", "secz80", "lib", "LIBC.LIB"),
             "LIBC.LIB"),
        ]
        for hdr in ("stdio.h", "stdint.h", "stdbool.h", "stddef.h",
                    "limits.h"):
            hdr_tmp = os.path.join(tmpdir, hdr.upper())
            with open(os.path.join(inc_dir, hdr), "r", encoding="ascii") as f:
                txt = f.read()
            with open(hdr_tmp, "wb") as fp:
                fp.write(to_cpm_crlf(txt))
            stage_list.append((hdr_tmp, hdr.upper()))

        for src, dst in stage_list:
            if not cpmcp_put(cpmrm, cpmcp, img, src, dst):
                print(f"[-] Step 3: Failed injecting {dst}.", flush=True)
                return 1

        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-b", "-r", rom, "-1", "-S", img],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)

        out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
        if b"Boot [H=Help]:" not in out:
            print(
                f"[-] Step 3: RomWBW boot prompt missing. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return 1
        time.sleep(0.2)
        os.write(master, b"c\r")
        out = read_until(master, b"B>", timeout=20.0)
        if b"B>" not in out:
            print(
                f"[-] Step 3: CP/M B> prompt missing. "
                f"Buffer: {repr(out[-300:])}",
                flush=True,
            )
            return 1
        time.sleep(0.2)
        os.write(master, b"c:\r")
        out = read_until(master, b"C>", timeout=10.0)
        if b"C>" not in out:
            print(
                f"[-] Step 3: Failed switching to C:. "
                f"Buffer: {repr(out[-200:])}",
                flush=True,
            )
            return 1

        for cmd in ("C99O0", "C99O1"):
            os.write(master, (cmd + "\r").encode("ascii"))
            raw = read_until(master, b"C>", timeout=20.0)
            got = norm_lines(raw, cmd)
            if got != ref_out:
                print(
                    f"[-] Step 3: {cmd} parity mismatch.\n"
                    f"  Expected: {repr(ref_out)}\n"
                    f"  Got:      {repr(got)}\n"
                    f"  Buffer:   {repr(raw[-300:])}",
                    flush=True,
                )
                return 1
        print(
            "[+] Step 3: C99O0.COM & C99O1.COM matched gcc -std=c99 100%.",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 4: Native CP/M SECZ80.COM -CPP -C99 build & missing-header test
        # ------------------------------------------------------------------
        print(
            "[*] Step 4: Testing native CP/M SECZ80.COM -CPP -C99...",
            flush=True,
        )
        os.write(master, b"SECZ80 -CPP -C99 NOHDR.C\r")
        out_nh = read_until(master, b"compilation failed.", timeout=45.0)
        out_nh += read_until(master, b"C>", timeout=15.0)
        if b"Error: implicit decl: puts" not in out_nh:
            print(
                f"[-] Step 4: Native CP/M -C99 did not reject NOHDR.C. "
                f"Buffer: {repr(out_nh[-350:])}",
                flush=True,
            )
            return 1

        os.write(master, b"SECZ80 -T A: -CPP -C99 NATC99.C\r")
        out_b = read_until(master, b"SEZLD: OK", timeout=180.0)
        out_b += read_until(master, b"C>", timeout=20.0)
        if b"SEZLD: OK" not in out_b:
            print(
                f"[-] Step 4: Native CP/M SECZ80 -CPP -C99 NATC99.C failed. "
                f"Buffer: {repr(out_b[-350:])}",
                flush=True,
            )
            return 1

        os.write(master, b"NATC99\r")
        out_run = read_until(master, b"C>", timeout=20.0)
        got_nat = norm_lines(out_run, "NATC99")
        if got_nat != "NATC99:1:10:4:main":
            print(
                f"[-] Step 4: NATC99.COM output mismatch: {repr(got_nat)}. "
                f"Buffer: {repr(out_run[-300:])}",
                flush=True,
            )
            return 1
        print(
            "[+] Step 4: Native CP/M SECZ80 -CPP -C99 passed (NOHDR rejected, "
            "NATC99.COM output verified).",
            flush=True,
        )

        # ------------------------------------------------------------------
        # Step 5: Native in-editor SECZ80.PRL v1.1.0 C99-Lite & Strict I/O
        # ------------------------------------------------------------------
        print(
            "[*] Step 5: Testing SECZ80.PRL C99-Lite & Strict <stdio.h>...",
            flush=True,
        )
        drain_pty(master, idle_s=0.2, max_s=0.6)
        os.write(master, b"SE PRLC99.C\r")
        out_se = read_until(master, b"^K: Editor keys", timeout=25.0)
        if b"^K: Editor keys" not in out_se:
            print(
                f"[-] Step 5: SE.COM failed opening PRLC99.C. "
                f"Buffer: {repr(out_se[-300:])}",
                flush=True,
            )
            return 1
        drain_pty(master, idle_s=0.4, max_s=1.5)

        # Compile PRLC99.C with SECZ80.PRL
        os.write(master, b"\x10")
        out_pm = read_until(master, b"SECZ80", timeout=12.0)
        if b"SECZ80" not in out_pm:
            print(
                f"[-] Step 5: SECZ80 missing in Ctrl+P popup. "
                f"Buffer: {repr(out_pm[-300:])}",
                flush=True,
            )
            return 1
        drain_pty(master)
        os.write(master, b"\r")
        out_rep = read_until(
            master,
            [b"SECZ80 C COMPILER REPORT", b"ERROR(S)"],
            timeout=35.0,
        )
        out_rep += drain_pty(master, idle_s=0.4, max_s=1.5)
        if (b"SECZ80 C COMPILER REPORT" not in out_rep or
                b"PRLC99.ASM (OK)" not in out_rep or
                b"Errors : 0" not in out_rep):
            print(
                f"[-] Step 5: SECZ80.PRL failed compiling PRLC99.C. "
                f"Buffer: {repr(out_rep[-350:])}",
                flush=True,
            )
            return 1

        # Press [O] to open PRLC99.ASM, assemble with Z80ASM.PRL
        os.write(master, b"o")
        out_op = read_until(master, b"^K: Editor keys", timeout=25.0)
        out_op += drain_pty(master, idle_s=0.4, max_s=1.5)
        if b"PRLC99.ASM" not in out_op:
            print(
                f"[-] Step 5: Failed opening PRLC99.ASM. "
                f"Buffer: {repr(out_op[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"\x10")
        out_pm2 = read_until(master, b"Z80ASM", timeout=12.0)
        if b"Z80ASM" not in out_pm2:
            print(
                f"[-] Step 5: Z80ASM missing in Ctrl+P popup. "
                f"Buffer: {repr(out_pm2[-300:])}",
                flush=True,
            )
            return 1
        drain_pty(master)
        os.write(master, b"1")
        drain_pty(master, idle_s=0.25, max_s=0.8)
        os.write(master, b"\r")
        out_z = read_until(
            master,
            [b"Z80 ASSEMBLER REPORT", b"ERROR(S)"],
            timeout=65.0,
        )
        out_z += drain_pty(master, idle_s=0.4, max_s=1.5)
        if (b"Z80 ASSEMBLER REPORT" not in out_z or
                b"PRLC99.COM (OK)" not in out_z or
                b"Errors : 0" not in out_z):
            print(
                f"[-] Step 5: Z80ASM.PRL failed on PRLC99.ASM. "
                f"Buffer: {repr(out_z[-350:])}",
                flush=True,
            )
            return 1

        # Close report, return to Splash (Ctrl+W), open Config -> SECZ80 Config
        os.write(master, b"\r")
        drain_pty(master, idle_s=0.4, max_s=1.5)
        os.write(master, b"\x17")  # Ctrl+W -> Splash screen
        out_sp = read_until(master, b"SE - Screen Editor", timeout=15.0)
        drain_pty(master, idle_s=0.3, max_s=1.0)
        if b"SE - Screen Editor" not in out_sp:
            print(
                f"[-] Step 5: Failed returning to Splash screen. "
                f"Buffer: {repr(out_sp[-300:])}",
                flush=True,
            )
            return 1

        # Open Plugin Manager ('p'), switch SECZ80 to RESIDENT ('m'),
        # open Config ('c'), and toggle [4] Strict I/O ON
        os.write(master, b"p")
        out_pmgr = read_until(master, b"Plugin Manager", timeout=15.0)
        drain_pty(master, idle_s=0.3, max_s=1.0)
        if b"Plugin Manager" not in strip_ansi(out_pmgr):
            print(
                f"[-] Step 5: Failed opening Plugin Manager. "
                f"Buffer: {repr(strip_ansi(out_pmgr)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"m")
        out_res = read_until(master, b"RES", timeout=20.0)
        drain_pty(master, idle_s=0.4, max_s=1.5)
        if b"RES" not in strip_ansi(out_res):
            print(
                f"[-] Step 5: Failed toggling SECZ80 to RESIDENT. "
                f"Buffer: {repr(strip_ansi(out_res)[-300:])}",
                flush=True,
            )
            return 1

        os.write(master, b"c")
        out_sc = read_until(master, b"[1-4] Toggle", timeout=15.0)
        out_sc += drain_pty(master, idle_s=0.3, max_s=1.0)
        if b"[4] Strict I/O : OFF" not in strip_ansi(out_sc):
            print(
                f"[-] Step 5: Strict I/O default OFF missing in Config. "
                f"Buffer: {repr(strip_ansi(out_sc)[-350:])}",
                flush=True,
            )
            return 1

        # Press '4' to toggle Strict I/O ON
        os.write(master, b"4")
        out_sc2 = read_until(master, b"[1-4] Toggle", timeout=12.0)
        out_sc2 += drain_pty(master, idle_s=0.3, max_s=1.0)
        if b"ON (Require <stdio.h>)" not in strip_ansi(out_sc2):
            print(
                f"[-] Step 5: Failed toggling Strict I/O ON. "
                f"Buffer: {repr(strip_ansi(out_sc2)[-350:])}",
                flush=True,
            )
            return 1

        # Close SECZ80 Config modal -> exit Plugin Manager ('q') -> Splash
        os.write(master, b"\r")
        drain_pty(master, idle_s=0.4, max_s=1.5)
        os.write(master, b"q")
        out_sp2 = read_until(master, b"SE - Screen Editor", timeout=15.0)
        drain_pty(master, idle_s=0.3, max_s=1.0)
        if b"SE - Screen Editor" not in out_sp2:
            print(
                f"[-] Step 5: Failed returning to Splash after Plugin Mgr. "
                f"Buffer: {repr(out_sp2[-300:])}",
                flush=True,
            )
            return 1

        # Open PRLNOH.C via 'o' -> type PRLNOH.C -> Enter
        os.write(master, b"o")
        out_br = read_until(master, b"Enter filename to open:", timeout=15.0)
        drain_pty(master, idle_s=0.3, max_s=1.0)
        if b"Enter filename to open:" not in out_br:
            print(
                f"[-] Step 5: Failed opening file browser for PRLNOH.C. "
                f"Buffer: {repr(out_br[-300:])}",
                flush=True,
            )
            return 1
        os.write(master, b"PRLNOH.C\r")
        out_nh2 = read_until(master, b"^K: Editor keys", timeout=20.0)
        drain_pty(master, idle_s=0.4, max_s=1.5)
        if b"^K: Editor keys" not in out_nh2:
            print(
                f"[-] Step 5: Failed loading PRLNOH.C in SE.COM. "
                f"Buffer: {repr(out_nh2[-300:])}",
                flush=True,
            )
            return 1

        # Compile PRLNOH.C with Strict I/O ON -> expect Missing #include
        os.write(master, b"\x10")
        read_until(master, b"SECZ80", timeout=12.0)
        drain_pty(master)
        os.write(master, b"\r")
        out_err = read_until(
            master,
            [b"Missing #include <stdio.h>", b"SECZ80 C COMPILER REPORT"],
            timeout=35.0,
        )
        out_err += drain_pty(master, idle_s=0.4, max_s=1.5)
        if b"Missing #include <stdio.h>" not in strip_ansi(out_err):
            print(
                f"[-] Step 5: Strict I/O failed to report missing stdio.h. "
                f"Buffer: {repr(strip_ansi(out_err)[-350:])}",
                flush=True,
            )
            return 1

        # Dismiss error modal (ESC) -> Exit SE.COM (Ctrl+Q) -> run PRLC99
        os.write(master, b"\x1b")
        drain_pty(master, idle_s=0.4, max_s=1.5)
        os.write(master, b"\x11")
        out_ex = read_until(master, b"C>", timeout=15.0)
        if b"C>" not in out_ex:
            print(
                f"[-] Step 5: Failed exiting SE.COM. "
                f"Buffer: {repr(out_ex[-250:])}",
                flush=True,
            )
            return 1

        os.write(master, b"PRLC99\r")
        out_pr = read_until(master, b"C>", timeout=20.0)
        got_prl = norm_lines(out_pr, "PRLC99")
        if got_prl != "PRLC99:21":
            print(
                f"[-] Step 5: PRLC99.COM output mismatch: {repr(got_prl)}. "
                f"Buffer: {repr(out_pr[-300:])}",
                flush=True,
            )
            return 1

        print(
            "[+] Step 5: SECZ80.PRL C99-Lite (PRLC99:21) and Strict I/O "
            "modal error verified.",
            flush=True,
        )
        elapsed = time.monotonic() - t0
        print(
            f"[+] All SECZ80 C99-Lite tests PASSED in {elapsed:.2f}s!",
            flush=True,
        )
        return 0
    finally:
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        if master >= 0:
            try:
                os.close(master)
            except OSError:
                pass
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
