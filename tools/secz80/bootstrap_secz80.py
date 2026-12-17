#!/usr/bin/env python3
"""
tools/secz80/bootstrap_secz80.py - 3-Stage Self-Hosting Bootstrap for SECZ80

Executes and verifies a full 3-stage self-hosting bootstrap of all 9 SECZ80
CP/M-80 toolchain binaries on the RomWBW RC2014 Z80 emulator:
  - Stage 1: Host Linux SECZ80 cross-compiles all 9 CP/M .COM binaries.
  - Stage 2: Stage 1 .COM binaries compile & link all 9 tools natively on CP/M.
  - Stage 3: Stage 2 .COM binaries compile & link all 9 tools natively on CP/M.
  - Asserts CCP headroom (BSS_END <= 0xCF00) on all Stage 1/2/3 binaries and
    100% SHA-256 byte-for-byte identity (Stage 2 == Stage 3) across all 9 tools.
"""

import concurrent.futures
import hashlib
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tty

REPO_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..")
)
ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

# 14 toolchain C sources mapped to strict uppercase CP/M 8.3 stems
# Ordered roughly longest-first (LPT) for balanced multi-worker scheduling
SOURCES = [
    ("czcg_main.c",  "CZCG"),
    ("czopt_main.c", "CZOPT"),
    ("czas_main.c",  "CZAS"),
    ("czld_main.c",  "CZLD"),
    ("czcpp_main.c", "CZCPP"),
    ("czp1_expr.c",  "CZP1EX"),
    ("czp1_stmt.c",  "CZP1ST"),
    ("czp1_main.c",  "CZP1MN"),
    ("czp1_lex.c",   "CZP1LX"),
    ("czp1_io.c",    "CZP1IO"),
    ("cz80_drv.c",   "CZDRV"),
    ("czar_main.c",  "CZAR"),
    ("czprl_main.c", "CZPRL"),
    ("cz80_bio.c",   "CZBIO"),
    ("cz80_far.c",   "CZFAR"),
    ("cz80_io.c",    "CZIO"),
]

# Headers required on CP/M disk (8.3 names matching cz80_bio build_fcb)
HEADERS = [
    ("tools/secz80/src/cz80_obj.h",  "CZ80_OBJ.H"),
    ("tools/secz80/src/cz80_far.h",  "CZ80_FAR.H"),
    ("tools/secz80/src/cz80_ir.h",   "CZ80_IR.H"),
    ("tools/secz80/src/cz80_p1.h",   "CZ80_P1.H"),
    ("tools/secz80/src/cz80_defs.h", "CZ80_DEF.H"),
    ("tools/secz80/src/cz80_ver.h",  "CZ80_VER.H"),
    ("tools/secz80/include/cpm.h",   "CPM.H"),
]

# 9 self-hosted CP/M tools: (canonical name, short tag, list of source stems)
TOOLS = [
    ("SEZAR.COM",  "AR",  ["CZBIO", "CZAR"]),
    ("SEZPRL.COM", "PRL", ["CZBIO", "CZPRL"]),
    ("SECZ80.COM", "DRV", ["CZBIO", "CZDRV"]),
    ("SEZCPP.COM", "CPP", ["CZBIO", "CZFAR", "CZCPP"]),
    ("SEZAS.COM",  "AS",  ["CZBIO", "CZFAR", "CZAS"]),
    ("SEZLD.COM",  "LD",  ["CZBIO", "CZFAR", "CZLD"]),
    ("SEZOPT.COM", "OPT", ["CZIO", "CZFAR", "CZOPT"]),
    ("SEZP1.COM",  "P1",  ["CZBIO", "CZFAR", "CZP1IO", "CZP1LX",
                           "CZP1EX", "CZP1ST", "CZP1MN"]),
    ("SEZCG.COM",  "CG",  ["CZBIO", "CZFAR", "CZCG"]),
]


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


def ensure_disk_image():
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden = resolve_tool(
        ["tools", "romwbw_src", "Binary", "hd1k_combo.img"]
    )
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden, img_file], check=True
        )
        os.chmod(img_file, 0o644)
    return img_file


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def parse_map_metrics(map_path):
    txt = open(map_path, "r", errors="replace").read()
    m_c = re.search(r";\s*CODE\s+[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)", txt)
    m_d = re.search(r";\s*DATA\s+[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)", txt)
    m_b = re.search(r";\s*BSS\s+[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)", txt)
    if not (m_c and m_d and m_b):
        raise RuntimeError(f"Malformed MAP file: {map_path}")
    c_sz = int(m_c.group(1), 16)
    d_sz = int(m_d.group(1), 16)
    b_sz = int(m_b.group(1), 16)
    bss_end = 0x0100 + c_sz + d_sz + b_sz
    headroom = 0xD000 - bss_end
    return {
        "code": c_sz,
        "data": d_sz,
        "bss": b_sz,
        "bss_end": bss_end,
        "headroom": headroom,
    }


def cpm_rm(cpmrm_bin, img_file, cpm_name):
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def cpm_put(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name):
    cpm_rm(cpmrm_bin, img_file, cpm_name)
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, f"0:{cpm_name}"],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"cpmcp put {cpm_name} failed: {res.stdout} {res.stderr}"
        )


def cpm_get(cpmcp_bin, img_file, cpm_name, local_path):
    if os.path.exists(local_path):
        os.remove(local_path)
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, f"0:{cpm_name}", local_path],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not os.path.exists(local_path):
        raise RuntimeError(
            f"cpmcp get {cpm_name} failed: {res.stdout} {res.stderr}"
        )


def stage_cpm_text(src_path, dst_path):
    data = open(src_path, "rb").read()
    # Pad final 128-byte CP/M sector with 0x1A EOF markers
    rem = len(data) % 128
    pad = (128 - rem) if rem != 0 else 128
    with open(dst_path, "wb") as f:
        f.write(data)
        f.write(b"\x1a" * pad)


def read_until(fd, marker, timeout=60.0):
    buf = b""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rem = deadline - time.time()
        r, _, _ = select.select([fd], [], [], min(0.25, max(0.01, rem)))
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            plain = ANSI_RE.sub(b"", buf)
            if isinstance(marker, bytes):
                if marker in plain:
                    return plain
            elif marker.search(plain):
                return plain
    return ANSI_RE.sub(b"", buf)


def drain_pty(fd, idle_s=0.15, max_s=1.0):
    deadline = time.time() + max_s
    last = time.time()
    while time.time() < deadline:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            last = time.time()
        elif time.time() - last >= idle_s:
            break


def boot_romwbw(emu_bin, rom_bin, img_file, fast=True):
    master, slave = pty.openpty()
    tty.setraw(slave)
    os.set_blocking(master, False)
    cmd = [emu_bin]
    if fast:
        cmd.append("-f")
    cmd += ["-b", "-r", rom_bin, "-1", "-S", img_file]
    proc = subprocess.Popen(
        cmd,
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
        raise RuntimeError(f"RomWBW boot prompt missing: {out[-300:]!r}")
    time.sleep(0.2)
    os.write(master, b"c\r")
    out2 = read_until(master, b"B>", timeout=20.0)
    if b"B>" not in out2:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"CP/M B> prompt missing: {out2[-300:]!r}")
    time.sleep(0.2)
    os.write(master, b"c:\r")
    out3 = read_until(master, b"C>", timeout=12.0)
    if b"C>" not in out3:
        proc.kill()
        os.close(master)
        raise RuntimeError(f"CP/M C> prompt missing: {out3[-300:]!r}")
    drain_pty(master, idle_s=0.1, max_s=0.4)
    return proc, master


def run_cpm_cmd(master, cmd, expect_ok=None, timeout=180.0):
    os.write(master, (cmd + "\r").encode("ascii"))
    out = read_until(master, b"C>", timeout=timeout)
    if b"C>" not in out:
        raise RuntimeError(
            f"CP/M command timed out: {cmd!r}. Buffer: {out[-300:]!r}"
        )
    if expect_ok is not None and expect_ok.encode("ascii") not in out:
        raise RuntimeError(
            f"CP/M command failed: {cmd!r} (missing {expect_ok!r}). "
            f"Buffer: {out[-400:]!r}"
        )
    drain_pty(master, idle_s=0.05, max_s=0.2)
    return out


def build_stage1_host(stage1_dir, verbose=True):
    """Cross-compile all 9 Stage 1 .COM binaries with host SECZ80."""
    src_dir = os.path.join(REPO_ROOT, "tools", "secz80", "src")
    inc_dir = os.path.join(REPO_ROOT, "tools", "secz80", "include")
    crt0 = os.path.join(REPO_ROOT, "tools", "secz80", "lib", "CRT0.OBJ")
    libc = os.path.join(REPO_ROOT, "tools", "secz80", "lib", "LIBC.LIB")
    sezcpp = os.path.join(REPO_ROOT, "sezcpp")
    sezp1 = os.path.join(REPO_ROOT, "sezp1")
    sezcg = os.path.join(REPO_ROOT, "sezcg")
    sezopt = os.path.join(REPO_ROOT, "sezopt")
    sezas = os.path.join(REPO_ROOT, "sezas")
    sezld = os.path.join(REPO_ROOT, "sezld")

    objs = {}
    for c_name, stem in SOURCES:
        src_p = os.path.join(src_dir, c_name)
        i_p = os.path.join(stage1_dir, stem + ".i")
        ir_p = os.path.join(stage1_dir, stem + ".ir")
        s0_p = os.path.join(stage1_dir, stem + ".s0")
        asm_p = os.path.join(stage1_dir, stem + ".asm")
        obj_p = os.path.join(stage1_dir, stem + ".OBJ")
        for step, cmd in [
            ("sezcpp", [sezcpp, "-D__CPM__", "-D__SECZ80__",
                        "-I", inc_dir, src_p, i_p]),
            ("sezp1",  [sezp1, "-c", i_p, ir_p]),
            ("sezcg",  [sezcg, ir_p, s0_p]),
            ("sezopt", [sezopt, s0_p, asm_p]),
            ("sezas",  [sezas, "-o", obj_p, asm_p]),
        ]:
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0:
                raise RuntimeError(
                    f"Stage 1 {c_name} failed at {step}: "
                    f"{res.stdout} {res.stderr}"
                )
        objs[stem] = obj_p

    results = {}
    for com_name, _tag, stems in TOOLS:
        out_com = os.path.join(stage1_dir, com_name)
        out_map = os.path.splitext(out_com)[0] + ".MAP"
        cmd = ([sezld, "--gc-sections", "-m", "-o", out_com, crt0] +
               [objs[st] for st in stems] + [libc])
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(
                f"Stage 1 link {com_name} failed: {res.stdout} {res.stderr}"
            )
        m = parse_map_metrics(out_map)
        m["path"] = out_com
        m["sha256"] = sha256_file(out_com)
        m["size"] = os.path.getsize(out_com)
        min_head = 512 if com_name == "SEZP1.COM" else 256
        max_bss = 0xD000 - min_head
        if m["bss_end"] > max_bss:
            raise RuntimeError(
                f"Stage 1 {com_name} CCP headroom FAIL: "
                f"BSS_END=0x{m['bss_end']:04X} > 0x{max_bss:04X} "
                f"(need >= +{min_head} B)"
            )
        results[com_name] = m
        if verbose:
            print(f"    [S1] {com_name:10s} C:{m['code']:5d} D:{m['data']:4d} "
                  f"B:{m['bss']:5d} BSS_END:0x{m['bss_end']:04X} "
                  f"head:{m['headroom']:+6d} B", flush=True)
    return results


def _prep_worker_disk(base_img, worker_img, tool_dir, stage_txt_dir,
                      cpmcp_bin, cpmrm_bin):
    """Clone base_img sparsely and inject active stage tools + headers."""
    subprocess.run(
        ["cp", "--sparse=always", base_img, worker_img], check=True
    )
    os.chmod(worker_img, 0o644)
    crt0 = os.path.join(REPO_ROOT, "tools", "secz80", "lib", "CRT0.OBJ")
    libc = os.path.join(REPO_ROOT, "tools", "secz80", "lib", "LIBC.LIB")
    for com_name, _tag, _stems in TOOLS:
        cpm_put(cpmrm_bin, cpmcp_bin, worker_img,
                os.path.join(tool_dir, com_name), com_name)
    cpm_put(cpmrm_bin, cpmcp_bin, worker_img, crt0, "CRT0.OBJ")
    cpm_put(cpmrm_bin, cpmcp_bin, worker_img, libc, "LIBC.LIB")
    for _rel_p, cpm_h in HEADERS:
        cpm_put(cpmrm_bin, cpmcp_bin, worker_img,
                os.path.join(stage_txt_dir, cpm_h), cpm_h)
    for tmp_f in ("T.I", "T.IR", "T.S0", "T.ASM"):
        cpm_rm(cpmrm_bin, worker_img, tmp_f)


def build_stage_native(stage_num, tool_dir, out_dir, img_file,
                       emu_bin, rom_bin, cpmcp_bin, cpmrm_bin,
                       verbose=True, jobs=None):
    """Compile & link all 9 tools natively on RomWBW CP/M using tool_dir."""
    src_dir = os.path.join(REPO_ROOT, "tools", "secz80", "src")
    pfx = f"S{stage_num}"
    if jobs is None:
        jobs = max(1, min(4, os.cpu_count() or 1))

    stage_txt_dir = os.path.join(out_dir, "txt_staging")
    obj_dir = os.path.join(out_dir, "objs")
    os.makedirs(stage_txt_dir, exist_ok=True)
    os.makedirs(obj_dir, exist_ok=True)

    for rel_p, cpm_h in HEADERS:
        st_p = os.path.join(stage_txt_dir, cpm_h)
        stage_cpm_text(os.path.join(REPO_ROOT, rel_p), st_p)
    for c_name, stem in SOURCES:
        st_p = os.path.join(stage_txt_dir, stem + ".C")
        stage_cpm_text(os.path.join(src_dir, c_name), st_p)

    # Prepare one isolated base image pre-loaded with tools + headers
    base_img = os.path.join(out_dir, f"{pfx}_base.img")
    _prep_worker_disk(
        img_file, base_img, tool_dir, stage_txt_dir, cpmcp_bin, cpmrm_bin
    )

    print_lock = threading.Lock()
    done_cnt = [0]

    def _compile_one(item):
        c_name, stem = item
        w_img = os.path.join(out_dir, f"{pfx}_c_{stem}.img")
        subprocess.run(
            ["cp", "--sparse=always", base_img, w_img], check=True
        )
        os.chmod(w_img, 0o644)
        try:
            cpm_put(cpmrm_bin, cpmcp_bin, w_img,
                    os.path.join(stage_txt_dir, stem + ".C"), stem + ".C")
            proc, master = boot_romwbw(emu_bin, rom_bin, w_img)
            try:
                t_s = time.time()
                run_cpm_cmd(master, f"SEZCPP {stem}.C A:T.I",
                            expect_ok="SEZCPP: OK ->", timeout=420.0)
                run_cpm_cmd(master, "SEZP1 -C A:T.I C:T.IR",
                            expect_ok="SEZP1: OK ->", timeout=480.0)
                run_cpm_cmd(master, "ERA A:T.I", timeout=20.0)
                run_cpm_cmd(master, "SEZCG C:T.IR C:T.S0",
                            expect_ok="SEZCG: OK ->", timeout=900.0)
                run_cpm_cmd(master, "ERA C:T.IR", timeout=20.0)
                run_cpm_cmd(master, "SEZOPT C:T.S0 C:T.ASM",
                            expect_ok="SEZOPT: OK ->", timeout=2400.0)
                run_cpm_cmd(master, "ERA C:T.S0", timeout=20.0)
                run_cpm_cmd(master, f"SEZAS -O {stem}.OBJ C:T.ASM",
                            expect_ok="SEZAS: OK ->", timeout=1200.0)
                dt = time.time() - t_s
            finally:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                os.close(master)
            out_obj = os.path.join(obj_dir, stem + ".OBJ")
            cpm_get(cpmcp_bin, w_img, stem + ".OBJ", out_obj)
            with print_lock:
                done_cnt[0] += 1
                if verbose:
                    print(f"    [{pfx} {done_cnt[0]:2d}/{len(SOURCES)}] "
                          f"{c_name:14s} -> {stem}.OBJ ({dt:.1f}s)",
                          flush=True)
            return stem, out_obj
        finally:
            if os.path.exists(w_img):
                os.remove(w_img)

    def _link_one(tool_spec):
        com_name, tag, stems = tool_spec
        w_img = os.path.join(out_dir, f"{pfx}_l_{tag}.img")
        subprocess.run(
            ["cp", "--sparse=always", base_img, w_img], check=True
        )
        os.chmod(w_img, 0o644)
        try:
            for st in stems:
                cpm_put(cpmrm_bin, cpmcp_bin, w_img,
                        os.path.join(obj_dir, st + ".OBJ"), st + ".OBJ")
            proc, master = boot_romwbw(emu_bin, rom_bin, w_img)
            try:
                if tag == "AR":
                    run_cpm_cmd(master, "SEZAR T LIBC.LIB",
                                expect_ok=".OBJ", timeout=30.0)
                elif tag == "DRV":
                    run_cpm_cmd(master, "SECZ80",
                                expect_ok="Usage:", timeout=20.0)
                t_l = time.time()
                out_n = f"{pfx}{tag}.COM"
                obj_args = " ".join(f"{st}.OBJ" for st in stems)
                cmd = (f"SEZLD -M -O {out_n} CRT0.OBJ "
                       f"{obj_args} LIBC.LIB")
                run_cpm_cmd(master, cmd, expect_ok=f"SEZLD: OK -> {out_n}",
                            timeout=900.0)
                dt = time.time() - t_l
            finally:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                os.close(master)
            cpm_com = f"{pfx}{tag}.COM"
            cpm_map = f"{pfx}{tag}.MAP"
            loc_com = os.path.join(out_dir, com_name)
            loc_map = os.path.splitext(loc_com)[0] + ".MAP"
            cpm_get(cpmcp_bin, w_img, cpm_com, loc_com)
            cpm_get(cpmcp_bin, w_img, cpm_map, loc_map)
            with print_lock:
                if verbose:
                    print(f"    [{pfx} LINK] {out_n:9s} ({com_name:10s}) "
                          f"linked ({dt:.1f}s)", flush=True)
            return com_name
        finally:
            if os.path.exists(w_img):
                os.remove(w_img)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = [pool.submit(_compile_one, item) for item in SOURCES]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()

        # Link longest tools first across workers
        link_order = sorted(TOOLS, key=lambda t: -len(t[2]))
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            futs = [pool.submit(_link_one, spec) for spec in link_order]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()
    finally:
        if os.path.exists(base_img):
            os.remove(base_img)

    # Audit CCP headroom and compute SHA-256 across all 9 built .COM binaries
    results = {}
    for com_name, _tag, _stems in TOOLS:
        loc_com = os.path.join(out_dir, com_name)
        loc_map = os.path.splitext(loc_com)[0] + ".MAP"
        m = parse_map_metrics(loc_map)
        # Trim exact CP/M 128-byte sector padding to CODE+DATA size for SHA-256
        exact_sz = m["code"] + m["data"]
        raw = open(loc_com, "rb").read()
        if len(raw) < exact_sz:
            raise RuntimeError(
                f"{pfx} {com_name} truncated ({len(raw)} < {exact_sz})"
            )
        m["path"] = loc_com
        m["size"] = len(raw)
        m["exact_size"] = exact_sz
        m["sha256"] = hashlib.sha256(raw[:exact_sz]).hexdigest()
        m["sha256_raw"] = hashlib.sha256(raw).hexdigest()
        min_head = 512 if com_name == "SEZP1.COM" else 256
        max_bss = 0xD000 - min_head
        if m["bss_end"] > max_bss:
            raise RuntimeError(
                f"{pfx} {com_name} CCP headroom FAIL: "
                f"BSS_END=0x{m['bss_end']:04X} > 0x{max_bss:04X} "
                f"(need >= +{min_head} B)"
            )
        results[com_name] = m
        if verbose:
            print(f"    [{pfx}] {com_name:10s} C:{m['code']:5d} D:{m['data']:4d} "
                  f"B:{m['bss']:5d} BSS_END:0x{m['bss_end']:04X} "
                  f"head:{m['headroom']:+6d} B sha={m['sha256'][:12]}",
                  flush=True)
    return results


def print_summary_table(s1, s2, s3):
    sep = "+" + "-" * 12 + "+" + "-" * 9 + "+" + "-" * 9 + "+" + \
          "-" * 14 + "+" + "-" * 14 + "+" + "-" * 13 + "+"
    print(sep, flush=True)
    print(f"| {'Tool':10s} | {'S2 BSS':7s} | {'Headrm':7s} | "
          f"{'Stage 2 SHA':12s} | {'Stage 3 SHA':12s} | {'S2 == S3':11s} |",
          flush=True)
    print(sep, flush=True)
    for com_name, _tag, _stems in TOOLS:
        m2 = s2[com_name]
        m3 = s3[com_name]
        eq = (m2["sha256"] == m3["sha256"] and
              m2["sha256_raw"] == m3["sha256_raw"])
        st = "MATCH" if eq else "MISMATCH"
        print(f"| {com_name:10s} | 0x{m2['bss_end']:04X}  | "
              f"{m2['headroom']:+6d}B | {m2['sha256'][:12]} | "
              f"{m3['sha256'][:12]} | {st:11s} |", flush=True)
    print(sep, flush=True)


def run_bootstrap(verbose=True):
    t0 = time.time()
    subprocess.run(
        [sys.executable,
         os.path.join(REPO_ROOT, "tools", "secz80", "gen_secz80_version.py")],
        cwd=REPO_ROOT, check=True,
    )
    img_file = ensure_disk_image()
    emu_bin = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom_bin = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp_bin = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm_bin = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])

    tmp_dir = tempfile.mkdtemp(prefix="secz80_boot_")
    try:
        s1_dir = os.path.join(tmp_dir, "stage1")
        s2_dir = os.path.join(tmp_dir, "stage2")
        s3_dir = os.path.join(tmp_dir, "stage3")
        os.makedirs(s1_dir)
        os.makedirs(s2_dir)
        os.makedirs(s3_dir)

        if verbose:
            print("[*] Stage 1: Cross-compiling 9 CP/M tools on Linux host...",
                  flush=True)
        s1 = build_stage1_host(s1_dir, verbose=verbose)
        if verbose:
            print("[+] Stage 1: All 9 tools built and passed CCP audit.",
                  flush=True)

        if verbose:
            print("[*] Stage 2: Native RomWBW CP/M build using Stage 1...",
                  flush=True)
        s2 = build_stage_native(
            2, s1_dir, s2_dir, img_file,
            emu_bin, rom_bin, cpmcp_bin, cpmrm_bin, verbose=verbose
        )
        if verbose:
            print("[+] Stage 2: All 9 tools built natively and passed CCP.",
                  flush=True)

        if verbose:
            print("[*] Stage 3: Native RomWBW CP/M build using Stage 2...",
                  flush=True)
        s3 = build_stage_native(
            3, s2_dir, s3_dir, img_file,
            emu_bin, rom_bin, cpmcp_bin, cpmrm_bin, verbose=verbose
        )
        if verbose:
            print("[+] Stage 3: All 9 tools built natively and passed CCP.",
                  flush=True)

        mismatches = []
        for com_name, _tag, _stems in TOOLS:
            if (s2[com_name]["sha256"] != s3[com_name]["sha256"] or
                    s2[com_name]["sha256_raw"] != s3[com_name]["sha256_raw"]):
                mismatches.append(com_name)

        if verbose:
            print_summary_table(s1, s2, s3)

        return {
            "ok": len(mismatches) == 0,
            "mismatches": mismatches,
            "stage1": s1,
            "stage2": s2,
            "stage3": s3,
            "elapsed": time.time() - t0,
        }
    finally:
        # Clean temporary bootstrap files from CP/M disk and host temp dir
        for tmp_f in ("T.I", "T.IR", "T.S0", "T.ASM"):
            cpm_rm(cpmrm_bin, img_file, tmp_f)
        for _c, stem in SOURCES:
            for ext in (".C", ".I", ".IR", ".S0", ".ASM", ".OBJ"):
                cpm_rm(cpmrm_bin, img_file, stem + ext)
        for _com_name, tag, _stems in TOOLS:
            for pfx in ("S2", "S3"):
                cpm_rm(cpmrm_bin, img_file, f"{pfx}{tag}.COM")
                cpm_rm(cpmrm_bin, img_file, f"{pfx}{tag}.MAP")
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main():
    res = run_bootstrap(verbose=True)
    if not res["ok"]:
        print(f"[-] Bootstrap SHA-256 mismatch: {res['mismatches']}",
              flush=True)
        return 1
    print(f"[+] 3-Stage SECZ80 self-hosting bootstrap VERIFIED in "
          f"{res['elapsed']:.2f}s!", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
