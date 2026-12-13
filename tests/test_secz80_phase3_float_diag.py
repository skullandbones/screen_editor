#!/usr/bin/env python3
"""
tests/test_secz80_phase3_float_diag.py - SECZ80 Phase 3 Float & Diagnostics

Validates all Phase 3 deliverables on host Linux and RomWBW Z80 CP/M:
1. CCP headroom audit (>= 4,096 B) on SEZP1.COM and SEZCG.COM.
2. Modern diagnostics (-Wall, -Werror, -fsyntax-only, -fdiag, #line across
   #include chains) covering all 6 warning categories + zero false positives.
3. Native float/double language integration (literals, promotions, casts,
   compound assign, ++/--, comparisons, static inits, arrays, structs, auto %f)
   and unmodified ANSI C benchmarks (Whetstone + trig table) vs gcc -lm
   WITHOUT -lfloat or printf_float_on().
4. Demand-linking size gate: integer programs pull ZERO LIBFLOAT.LIB bytes.
5. 100% Native CP/M auto-link of LIBFLOAT.LIB and native -Wall/-Werror/
   -fsyntax-only/-fdiag diagnostics via SECZ80.COM on RomWBW.
"""

import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, REPO_ROOT)
import check_ccp  # noqa: E402

TINY_C = "int main(void) { return 0; }\n"
HELLO_C = (
    "#include <stdio.h>\n"
    "int main(void) { puts(\"Hello\"); return 0; }\n"
)
INTPF_C = (
    "#include <stdio.h>\n"
    "int main(void) { printf(\"n=%d\\n\", 7); return 0; }\n"
)

DHDR_H = r'''/* line 1 */
static int hdr_bad(int unused_p)
{
    int u;
    return u;
}
'''

DMAIN_C = r'''#include <stdio.h>
#include "DHDR.H"

int no_ret(int x)
{
    int z = x + 1;
    (void)z;
}

int main(void)
{
    int unused_v = 5;
    long lv = 100000L;
    char ch = lv;
    float f = 3.5;
    int fi = f;
    int *ip = 0;
    char *cp = ip;
    printf("%d %ld %s %.2f\n", f, 42, 99, 1);
    printf("%d %d\n", 1);
    printf("%d\n", 1, 2);
    return ch + fi + (cp != 0) + hdr_bad(1);
}
'''

CLEAN_C = r'''#include <stdio.h>
#include <math.h>

static double add_one(double x)
{
    double y = x + 1.0;
    return y;
}

int main(void)
{
    char c = 'A';
    int n = 42;
    long lv = 123456L;
    int *p = 0;
    void *vp = p;
    int *p2 = vp;
    double d = add_one(2.5);
    printf("%c %d %ld %.2f %p\n", c, n, lv, d, (void *)p2);
    return 0;
}
'''

FLTLANG_C = r'''#include <stdio.h>
#include <math.h>

typedef struct Vec2 {
    float x;
    double y;
} Vec2;

static float g_pos = 1.5f;
static double g_neg = -2.25;
static float g_sci = 1.25e-2f;
static double g_dot = .25;
static float g_int = 7;
static double g_arr[4] = { 0.5, -1.25, 2.5, 4.0 };
static Vec2 g_vec = { 3.0, 4.0 };

static double poly(double a, int k, float b)
{
    return a * k + b;
}

int main(void)
{
    float f = 2.5f;
    double d = 10.0;
    int i = 3;
    unsigned int u = 4U;
    long lv = -5L;
    unsigned long ulv = 6UL;
    float incv = 1.5f, pre_r, post_r;
    float *fp = &incv;
    int cmps, truth, ci, ic;
    double sum = 0.0, t1, t2;

    for (ci = 0; ci < 4; ci++) sum += g_arr[ci];
    printf("INIT=%.4f %.4f %.4f %.4f %.4f %.4f %.4f\n",
           g_pos, g_neg, g_sci, g_dot, g_int, sum,
           sqrt(g_vec.x * g_vec.x + g_vec.y * g_vec.y));

    /* Mixed-type promotions (LHS and RHS) + ternary */
    t1 = i + f + u + lv + ulv;
    t2 = (i > 0) ? d : i;
    printf("PROM=%.4f %.4f %.4f %.4f\n",
           t1, t2, 100. - f, poly(1.5, 4, 0.25f));

    /* Compound assignment both directions + pre/post inc/dec */
    f += 3;
    f *= 0.5;
    ic = 10;
    ic += 2.75;
    pre_r = ++incv;
    post_r = (*fp)++;
    printf("MUT=%.4f %d %.4f %.4f %.4f\n", f, ic, pre_r, post_r, incv);

    /* Explicit casts to/from signed/unsigned int & long */
    printf("CAST=%d %u %ld %lu %.2f\n",
           (int)(-12.9), (unsigned int)40000.5,
           (long)(-100000.0), (unsigned long)200000.0,
           (double)123456L);

    /* Comparisons & truthiness (including -0.0) */
    {
        float nz = -0.0f;
        float pz = 0.0f;
        cmps = (1.5 < 2.0) + ((2.0 <= 2.0) << 1) + ((3.0 > 2.5) << 2) +
               ((3.0 >= 3.0) << 3) + ((nz == pz) << 4) + ((1.0 != 2.0) << 5);
        truth = (nz ? 1 : 0) + ((!nz) << 1) + ((1.5 ? 1 : 0) << 2) +
                ((!1.5) << 3);
        printf("CMP=%d %d\n", cmps, truth);
    }
    return 0;
}
'''

WHET_C = r'''#include <stdio.h>
#include <math.h>

static double g_e1[5];
static double g_t = 0.499975;
static double g_t1 = 0.50025;
static double g_t2 = 2.0;

static void pa(double e[5])
{
    int j = 0;
    while (j < 6) {
        e[1] = (e[1] + e[2] + e[3] - e[4]) * g_t;
        e[2] = (e[1] + e[2] - e[3] + e[4]) * g_t;
        e[3] = (e[1] - e[2] + e[3] + e[4]) * g_t;
        e[4] = (-e[1] + e[2] + e[3] + e[4]) / g_t2;
        j++;
    }
}

static void p3(double x, double y, double *z)
{
    double x1 = g_t * (x + y);
    double y1 = g_t * (x1 + y);
    *z = (x1 + y1) / g_t2;
}

int main(void)
{
    double x1 = 1.0, x2 = -1.0, x3 = -1.0, x4 = -1.0;
    double x = 0.5, y = 0.5, z = 0.0;
    int i, j = 1, k = 2, l = 3;

    /* Module 1: Simple identifiers */
    for (i = 0; i < 6; i++) {
        x1 = (x1 + x2 + x3 - x4) * g_t;
        x2 = (x1 + x2 - x3 + x4) * g_t;
        x3 = (x1 - x2 + x3 + x4) * g_t;
        x4 = (-x1 + x2 + x3 + x4) * g_t;
    }

    /* Module 2: Array elements + PA procedure */
    g_e1[1] = 1.0; g_e1[2] = -1.0; g_e1[3] = -1.0; g_e1[4] = -1.0;
    for (i = 0; i < 4; i++) pa(g_e1);

    /* Module 4 & 6: Conditional jumps + integer arithmetic */
    for (i = 0; i < 8; i++) {
        j = (j == 1) ? 2 : 3;
        if (j > 2) j = 0; else j = 1;
        if (j < 1) j = 1; else j = 0;
        k = k * (l - j);
        l = l - k;
        if (k > 100 || k < -100) k = 2;
        if (l > 100 || l < -100) l = 3;
    }

    /* Module 7: Trigonometric functions */
    for (i = 0; i < 4; i++) {
        x = g_t * atan(g_t2 * sin(x) * cos(x) /
                       (cos(x + y) + cos(x - y) - 1.0));
        y = g_t * atan(g_t2 * sin(y) * cos(y) /
                       (cos(x + y) + cos(x - y) - 1.0));
    }

    /* Module 8: Procedure calls */
    for (i = 0; i < 8; i++) p3(x, y, &z);

    /* Module 11: Standard functions (sqrt, exp, log) */
    x = 0.75;
    for (i = 0; i < 4; i++) x = sqrt(exp(log(x) / g_t1));

    printf("W1=%.4f %.4f %.4f %.4f\n", x1, x2, x3, x4);
    printf("W2=%.4f %.4f %.4f %.4f\n", g_e1[1], g_e1[2], g_e1[3], g_e1[4]);
    printf("W3=%d %d %d %.4f %.4f %.4f\n", j, k, l, x, y, z);
    return 0;
}
'''

TRIGTBL_C = r'''#include <stdio.h>
#include <math.h>

int main(void)
{
    int deg;
    for (deg = 0; deg <= 90; deg += 30) {
        double rad = deg * M_PI / 180.0;
        printf("T%d=%.4f %.4f %.4f\n",
               deg, sin(rad), cos(rad), exp(rad * 0.5));
    }
    return 0;
}
'''

NATFLT_C = r'''#include <stdio.h>
#include <math.h>

int main(void)
{
    double a = M_PI / 6.0;
    double r = sin(a) * 2.0 + sqrt(9.0);
    printf("NATFLT=%.3f\n", r);
    return 0;
}
'''


def to_cpm_crlf(text: str) -> bytes:
    return text.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")


def read_until(fd: int, marker: bytes, timeout: float = 30.0) -> bytes:
    buf = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        rem = end - time.monotonic()
        r, _, _ = select.select([fd], [], [], min(0.2, max(0.01, rem)))
        if r:
            try:
                c = os.read(fd, 4096)
            except OSError:
                break
            if not c:
                break
            buf += c
            if marker in buf:
                break
    return buf


def norm_lines(raw: bytes, cmd: str) -> str:
    txt = raw.decode("ascii", errors="replace").replace("\r\n", "\n")
    txt = txt.replace("\r", "\n")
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


def compare_float_output(name: str, got: str, exp: str,
                         abs_tol: float = 0.005,
                         rel_tol: float = 0.002) -> bool:
    glines = [ln.strip() for ln in got.splitlines() if ln.strip()]
    elines = [ln.strip() for ln in exp.splitlines() if ln.strip()]
    if len(glines) != len(elines):
        print(f"[-] Step 5: {name} line count mismatch: "
              f"got={len(glines)} exp={len(elines)}\n"
              f"  Got: {repr(got)}\n  Exp: {repr(exp)}", flush=True)
        return False
    for g_ln, e_ln in zip(glines, elines):
        if "=" not in g_ln or "=" not in e_ln:
            if g_ln != e_ln:
                print(f"[-] Step 5: {name} mismatch: {g_ln} != {e_ln}",
                      flush=True)
                return False
            continue
        gk, gv = g_ln.split("=", 1)
        ek, ev = e_ln.split("=", 1)
        if gk != ek:
            print(f"[-] Step 5: {name} key mismatch: {gk} != {ek}", flush=True)
            return False
        gparts = gv.split()
        eparts = ev.split()
        if len(gparts) != len(eparts):
            print(f"[-] Step 5: {name} {gk} token count mismatch: "
                  f"{gv} vs {ev}", flush=True)
            return False
        for gs, es in zip(gparts, eparts):
            try:
                gf = float(gs)
                ef = float(es)
            except ValueError:
                if gs != es:
                    print(f"[-] Step 5: {name} {gk} mismatch: {gs} != {es}",
                          flush=True)
                    return False
                continue
            tol = max(abs_tol, abs(ef) * rel_tol)
            if abs(gf - ef) > tol:
                print(f"[-] Step 5: {name} {gk} value mismatch: "
                      f"got {gf} vs gcc {ef} (tol {tol:.4f})", flush=True)
                return False
    return True


def main() -> int:
    t0 = time.monotonic()
    ws = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    emu = os.path.join(ws, "tools", "rc2014_emu", "rc2014")
    rom = os.path.join(ws, "tools", "romwbw_src", "Binary", "RC2014_std.rom")
    cpmcp = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmcp")
    cpmrm = os.path.join(ws, "tools", "romwbw_src", "Tools", "Linux", "cpmrm")
    golden = os.path.join(ws, "tools", "romwbw_src", "Binary",
                          "hd1k_combo.img")
    img_dir = os.path.join(REPO_ROOT, "disks")
    os.makedirs(img_dir, exist_ok=True)
    img = os.path.join(img_dir, "hd1k_combo.img")
    if not os.path.exists(img):
        subprocess.run(["cp", "--sparse=always", golden, img], check=True)
        os.chmod(img, 0o644)
    if os.path.getsize(img) < 64 * 1024 * 1024:
        os.truncate(img, 64 * 1024 * 1024)

    sezcc = os.path.join(REPO_ROOT, "sezcc")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    lib_dir = os.path.join(REPO_ROOT, "tools", "secz80", "lib")
    crt0 = os.path.join(lib_dir, "CRT0.OBJ")
    libc = os.path.join(lib_dir, "LIBC.LIB")
    libflt = os.path.join(lib_dir, "LIBFLOAT.LIB")
    cpm_bins = [
        "SECZ80.COM", "SEZCPP.COM", "SEZP1.COM", "SEZCG.COM",
        "SEZOPT.COM", "SEZAS.COM", "SEZLD.COM",
    ]

    # Step 1: Verify binaries & >= 4,096 B CCP headroom
    print("[*] Step 1: Verifying Phase 3 binaries & SEZP1/SEZCG CCP "
          "headroom...", flush=True)
    for p in ([sezcc, crt0, libc, libflt, emu, rom, cpmcp, cpmrm] +
              [os.path.join(REPO_ROOT, b) for b in cpm_bins]):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1
    for b in ("SEZP1.COM", "SEZCG.COM"):
        res = check_ccp.audit_ccp_headroom(os.path.join(REPO_ROOT, b))
        if res["status"] != "PASS" or res["ccp_headroom"] < 4096:
            print(f"[-] Step 1: {b} CCP headroom {res['ccp_headroom']} B "
                  f"< 4096 B.", flush=True)
            return 1
    print("[+] Step 1: All Phase 3 binaries present and CCP headroom >= 4KB.",
          flush=True)

    tmp = tempfile.mkdtemp(prefix="secz80_p3_")
    try:
        # Step 2: Host diagnostics (-Wall, -Werror, -fsyntax-only, -fdiag)
        print("[*] Step 2: Testing host -Wall, -Werror, -fsyntax-only, "
              "-fdiag, and #line tracking...", flush=True)
        for fn, body in (("DHDR.H", DHDR_H), ("DMAIN.C", DMAIN_C),
                         ("CLEAN.C", CLEAN_C)):
            with open(os.path.join(tmp, fn), "w", encoding="ascii") as fp:
                fp.write(body)

        dmain_p = os.path.join(tmp, "DMAIN.C")
        clean_p = os.path.join(tmp, "CLEAN.C")
        diag_p = os.path.join(tmp, "dmain.diag")
        syn_out = os.path.join(tmp, "DMAIN.com")

        r_wall = subprocess.run(
            [sezcc, "-Wall", "-fsyntax-only", "-fdiag", diag_p,
             "-I", inc_dir, dmain_p],
            capture_output=True, text=True,
        )
        if r_wall.returncode != 0 or os.path.exists(syn_out):
            print(f"[-] Step 2: -Wall -fsyntax-only failed (rc="
                  f"{r_wall.returncode}). Buffer: "
                  f"{repr((r_wall.stdout + r_wall.stderr)[-400:])}",
                  flush=True)
            return 1
        diag_txt = open(diag_p, "r", encoding="ascii").read()
        req_diags = [
            "W|DHDR.H|5|", "uninit var: u",
            "W|DHDR.H|6|", "unused param: unused_p",
            "W|DMAIN.C|8|", "missing return: no_ret",
            "W|DMAIN.C|14|", "implicit narrowing",
            "W|DMAIN.C|18|", "incompatible pointer",
            "W|DMAIN.C|19|", "printf format mismatch",
            "W|DMAIN.C|20|", "printf too few args",
            "W|DMAIN.C|21|", "printf extra arg",
            "W|DMAIN.C|23|", "unused var: unused_v",
        ]
        for needle in req_diags:
            if needle not in diag_txt:
                print(f"[-] Step 2: Missing '{needle}' in -fdiag output. "
                      f"Buffer: {repr(diag_txt)}", flush=True)
                return 1

        r_werr = subprocess.run(
            [sezcc, "-Wall", "-Werror", "-fsyntax-only", "-fdiag", diag_p,
             "-I", inc_dir, dmain_p],
            capture_output=True, text=True,
        )
        werr_diag = open(diag_p, "r", encoding="ascii").read()
        if r_werr.returncode == 0 or "E|DHDR.H|5|" not in werr_diag:
            print(f"[-] Step 2: -Werror did not promote warnings to errors. "
                  f"Buffer: {repr(werr_diag[-300:])}", flush=True)
            return 1

        r_clean = subprocess.run(
            [sezcc, "-Wall", "-Werror", "-fsyntax-only",
             "-I", inc_dir, clean_p],
            capture_output=True, text=True,
        )
        if r_clean.returncode != 0 or r_clean.stderr.strip():
            print(f"[-] Step 2: Clean code triggered warnings under "
                  f"-Wall -Werror. Buffer: {repr(r_clean.stderr)}",
                  flush=True)
            return 1
        print("[+] Step 2: All 6 -Wall warnings, #line, -Werror, "
              "-fsyntax-only, -fdiag, and clean-code check PASSED.",
              flush=True)

        # Step 3: Build gcc oracles + SECZ80 float benchmarks WITHOUT -lfloat
        print("[*] Step 3: Building gcc -lm oracles, SECZ80 float suites "
              "(auto-link), and demand-link gate...", flush=True)
        oracles = {}
        for tag, cname, src in (("FLTLANG", "fltlang.c", FLTLANG_C),
                                ("WHET", "whet.c", WHET_C),
                                ("TRIGTBL", "trigtbl.c", TRIGTBL_C)):
            cp = os.path.join(tmp, cname)
            with open(cp, "w", encoding="ascii") as fp:
                fp.write(src)
            gb = os.path.join(tmp, tag + ".gcc")
            subprocess.run(["gcc", "-O2", "-o", gb, cp, "-lm"], check=True)
            oracles[tag] = subprocess.check_output([gb]).decode("ascii").strip()

            com_p = os.path.join(tmp, tag + ".COM")
            # Intentionally NO -lfloat flag!
            r = subprocess.run(
                [sezcc, "-O1", "-I", inc_dir, "-L", lib_dir, "-o", com_p, cp],
                capture_output=True, text=True,
            )
            if r.returncode != 0:
                print(f"[-] Step 3: SECZ80 auto-link build failed for {tag}. "
                      f"Buffer: {repr((r.stdout + r.stderr)[-400:])}",
                      flush=True)
                return 1

        # Demand-linking regression check (zero LIBFLOAT leak in int programs)
        for name, src in (("tiny.c", TINY_C), ("hello.c", HELLO_C),
                          ("intpf.c", INTPF_C)):
            cp = os.path.join(tmp, name)
            with open(cp, "w", encoding="ascii") as fp:
                fp.write(src)
            out_p = os.path.join(tmp, name.replace(".c", ".com"))
            r = subprocess.run(
                [sezcc, "-O1", "-m", "-I", inc_dir, "-L", lib_dir,
                 "-o", out_p, cp],
                capture_output=True, text=True,
            )
            if r.returncode != 0:
                print(f"[-] Step 3: Failed building {name}. "
                      f"Buffer: {repr((r.stdout + r.stderr)[-300:])}",
                      flush=True)
                return 1
        tiny_sz = os.path.getsize(os.path.join(tmp, "tiny.com"))
        hello_sz = os.path.getsize(os.path.join(tmp, "hello.com"))
        mp = os.path.join(tmp, "intpf.MAP")
        if not os.path.exists(mp):
            mp = os.path.join(tmp, "intpf.map")
        imap = open(mp, "r", encoding="ascii").read()
        if tiny_sz > 64 or hello_sz > 128 or "_f32_" in imap or \
                "_printf_float_on" in imap:
            print(f"[-] Step 3: Demand-link regression: TINY={tiny_sz}B "
                  f"HELLO={hello_sz}B.", flush=True)
            return 1
        print(f"[+] Step 3: Built FLTLANG, WHET, TRIGTBL (no -lfloat) and "
              f"verified zero float leak (TINY={tiny_sz}B, HELLO={hello_sz}B).",
              flush=True)

        # Step 4: Deploy binaries, toolchain, headers & sources to Drive C:
        print("[*] Step 4: Deploying Phase 3 binaries & native test sources "
              "to Drive C:...", flush=True)
        deploy = [
            (os.path.join(tmp, "FLTLANG.COM"), "FLTLANG.COM"),
            (os.path.join(tmp, "WHET.COM"), "WHET.COM"),
            (os.path.join(tmp, "TRIGTBL.COM"), "TRIGTBL.COM"),
            (crt0, "CRT0.OBJ"),
            (libc, "LIBC.LIB"),
            (libflt, "LIBFLOAT.LIB"),
        ]
        for b in cpm_bins:
            deploy.append((os.path.join(REPO_ROOT, b), b))
        for hdr in ("stdio.h", "math.h"):
            hp = os.path.join(tmp, "CPM_" + hdr.upper())
            with open(os.path.join(inc_dir, hdr), "r", encoding="ascii") as fi:
                with open(hp, "wb") as fo:
                    fo.write(to_cpm_crlf(fi.read()))
            deploy.append((hp, hdr.upper()))
        for fn, body in (("NATFLT.C", NATFLT_C), ("DHDR.H", DHDR_H),
                         ("DMAIN.C", DMAIN_C)):
            sp = os.path.join(tmp, "CPM_" + fn)
            with open(sp, "wb") as fo:
                fo.write(to_cpm_crlf(body))
            deploy.append((sp, fn))

        for stale in ("NATFLT.COM", "NATFLT.OBJ", "D.TXT", "DMAIN.I"):
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{stale}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
        for src_p, cpm_name in deploy:
            subprocess.run([cpmrm, "-f", "wbw_hd1k_0", img, f"0:{cpm_name}"],
                           stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, src_p,
                            f"0:{cpm_name}"], check=True)
        print("[+] Step 4: Workspace CP/M disk prepared on Drive C:.",
              flush=True)

        # Step 5 & 6: Run on RomWBW CP/M
        print("[*] Step 5: Running FLTLANG, WHET, and TRIGTBL on RomWBW "
              "CP/M vs gcc -lm oracle...", flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        proc = subprocess.Popen(
            [emu, "-f", "-b", "-r", rom, "-1", "-S", img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        try:
            boot = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in boot:
                print(f"[-] Step 5: RomWBW boot failed. "
                      f"Buffer: {repr(boot[-300:])}", flush=True)
                return 1
            time.sleep(0.2)
            os.write(master, b"c\r")
            read_until(master, b"B>", timeout=15.0)
            time.sleep(0.2)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=10.0)

            for cmd in ("FLTLANG", "WHET", "TRIGTBL"):
                os.write(master, f"{cmd}\r".encode("ascii"))
                raw = read_until(master, b"C>", timeout=45.0)
                got = norm_lines(raw, cmd)
                if not compare_float_output(cmd, got, oracles[cmd]):
                    return 1
            print("[+] Step 5: FLTLANG, WHET (Whetstone), and TRIGTBL matched "
                  "gcc -lm within IEEE-754 single-precision tolerances.",
                  flush=True)

            print("[*] Step 6: Verifying native CP/M auto-link (no -LFLOAT) "
                  "and native -WALL/-WERROR/-FSYNTAX-ONLY/-FDIAG...",
                  flush=True)
            os.write(master,
                     b"SECZ80 -O1 -T A: -O NATFLT.COM NATFLT.C\r")
            out_nf = read_until(master, b"SEZLD: OK -> NATFLT.COM",
                                timeout=180.0)
            out_nf += read_until(master, b"C>", timeout=15.0)
            if b"SEZLD: OK -> NATFLT.COM" not in out_nf:
                print(f"[-] Step 6: Native auto-link build failed. "
                      f"Buffer: {repr(out_nf[-400:])}", flush=True)
                return 1
            os.write(master, b"NATFLT\r")
            raw_nf = read_until(master, b"C>", timeout=20.0)
            got_nf = norm_lines(raw_nf, "NATFLT")
            if not compare_float_output("NATFLT", got_nf, "NATFLT=4.000",
                                        abs_tol=0.005):
                return 1

            os.write(
                master,
                b"SECZ80 -CPP -WALL -FSYNTAX-ONLY -FDIAG D.TXT DMAIN.C\r",
            )
            out_d1 = read_until(master, b"SEZP1: syntax OK", timeout=90.0)
            out_d1 += read_until(master, b"ERA DMAIN.I", timeout=15.0)
            out_d1 += read_until(master, b"C>", timeout=15.0)
            time.sleep(0.2)
            if b"SEZP1: syntax OK" not in out_d1 or \
                    b"DHDR.H:5:" not in out_d1 or \
                    b"DMAIN.C:8:" not in out_d1:
                print(f"[-] Step 6: Native -WALL -FSYNTAX-ONLY failed. "
                      f"Buffer: {repr(out_d1[-400:])}", flush=True)
                return 1

            os.write(
                master,
                b"SECZ80 -CPP -WALL -WERROR -FSYNTAX-ONLY DMAIN.C\r",
            )
            out_d2 = read_until(master, b"SEZP1: compilation failed.",
                                timeout=90.0)
            out_d2 += read_until(master, b"C>", timeout=15.0)
            if b"SEZP1: compilation failed." not in out_d2:
                print(f"[-] Step 6: Native -WERROR did not fail build. "
                      f"Buffer: {repr(out_d2[-400:])}", flush=True)
                return 1
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            os.close(master)

        nat_diag_p = os.path.join(tmp, "D_NAT.TXT")
        subprocess.run([cpmcp, "-f", "wbw_hd1k_0", img, "0:D.TXT",
                        nat_diag_p], check=True)
        nat_diag = open(nat_diag_p, "rb").read().split(b"\x1a", 1)[0]
        nat_diag_s = nat_diag.decode("ascii", errors="replace")
        for needle in ("W|DHDR.H|5|", "W|DHDR.H|6|", "W|DMAIN.C|8|",
                       "W|DMAIN.C|14|", "W|DMAIN.C|18|", "W|DMAIN.C|19|"):
            if needle not in nat_diag_s:
                print(f"[-] Step 6: Native D.TXT missing '{needle}'. "
                      f"Buffer: {repr(nat_diag_s)}", flush=True)
                return 1
        print("[+] Step 6: Native CP/M LIBFLOAT auto-link (NATFLT=4.000) "
              "and native diagnostics (-WALL/-WERROR/-FSYNTAX-ONLY/-FDIAG) "
              "verified 100%.", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    elapsed = time.monotonic() - t0
    print(f"[+] All SECZ80 Phase 3 Float & Diagnostics tests PASSED in "
          f"{elapsed:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
