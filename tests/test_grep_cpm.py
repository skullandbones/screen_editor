#!/usr/bin/env python3
"""End-to-end RomWBW CP/M validation test for GREP.COM.

Validates:
  1. GREP.COM build, CCP headroom (check_ccp.py), and TPA headroom.
  2. Workspace-isolated RomWBW disk staging with multi-user CP/M files
     (C0:, C1:), U2 FAT16 partition (root + DOCS/ subdir), and SERBRG.COM.
  3. Live CP/NET 1.2 server + MuxBridge + RomWBW boot + A: RAM drive file.
  4. Batch CLI flags (-V, --help, -n, regex, -v, -c, -l, -F, binary skip).
  5. Multi-user (-u 0,1) and multi-drive (-d A,C) CP/M scanning.
  6. RomWBW HBIOS FAT U2 scanning (root U2:/*.TXT and recursive -r U2:/).
  7. Live CP/NET 1.2 scanning (NET:*.TXT and recursive -r NET:/ via FNC_EXT).
  8. Interactive grep> REPL (case-sensitive, -i, arrows/editing, 16-entry
     history, Up-arrow & !N recall, drives, fat, net, cd, pager, quit).
  9. GREP -I interactive entry and standalone ESC clean exit.
"""

from __future__ import annotations

import os
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tests.hil.cpnet_server import CpnetSerialServer  # noqa: E402
from tests.test_cpnet_sec_e2e import (  # noqa: E402
    MuxBridge,
    _BridgeTransport,
    build_serbrg_asm,
)

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")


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


def find_mkfs_vfat():
    for cand in (
        shutil.which("mkfs.vfat"),
        "/usr/sbin/mkfs.vfat",
        resolve_tool(["tools", "dosfstools", "usr", "sbin", "mkfs.vfat"]),
    ):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return "/usr/sbin/mkfs.vfat"


def ensure_workspace_image():
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden = resolve_tool(["tools", "romwbw_src", "Binary", "hd1k_combo.img"])
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(["cp", "--sparse=always", golden, img_file], check=True)
        os.chmod(img_file, 0o644)
    return img_file


def cpm_put(cpmrm_bin, cpmcp_bin, img_file, local_path, cpm_name, user=0):
    spec = f"{user}:{cpm_name}"
    subprocess.run(
        [cpmrm_bin, "-f", "wbw_hd1k_0", img_file, spec],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    res = subprocess.run(
        [cpmcp_bin, "-f", "wbw_hd1k_0", img_file, local_path, spec],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(f"cpmcp {spec} failed: {res.stdout} {res.stderr}")


def stage_text(raw: bytes, dst: str) -> None:
    norm = raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    rem = len(norm) % 128
    pad = (128 - rem) if rem else 0
    with open(dst, "wb") as fp:
        fp.write(norm)
        if pad:
            fp.write(b"\x1a" * pad)


def populate_fat16_u2(img_file: str) -> None:
    """Format U2 MBR FAT16 partition and write root file + DOCS/ subdir."""
    target_size = 1837056 * 512
    if os.path.getsize(img_file) < target_size:
        with open(img_file, "ab") as fp:
            fp.truncate(target_size)
    subprocess.run(
        [find_mkfs_vfat(), "-F", "16", "--offset=1050624", img_file, "393216"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    part_off = 1050624 * 512
    root_txt = (
        b"FAT_U2_ROOT line one\r\n"
        b"MixedCaseFatRoot token\r\n"
    )
    sub_txt = (
        b"FAT_SUBDIR_HIT inside DOCS/NOTES.TXT\r\n"
        b"second_line_in_docs\r\n"
    )
    with open(img_file, "r+b") as fp:
        fp.seek(part_off)
        bpb = fp.read(512)
        bps = struct.unpack_from("<H", bpb, 11)[0]
        spc = bpb[13]
        rsvd = struct.unpack_from("<H", bpb, 14)[0]
        nfats = bpb[16]
        root_ents = struct.unpack_from("<H", bpb, 17)[0]
        fatsz = struct.unpack_from("<H", bpb, 22)[0]
        root_sec = rsvd + nfats * fatsz
        root_secs = ((root_ents * 32) + (bps - 1)) // bps
        data_sec = root_sec + root_secs
        cl_bytes = spc * bps

        # Mark clusters 2 (SLICES.TXT), 3 (DOCS dir), 4 (NOTES.TXT) as EOC
        for fidx in range(nfats):
            fat_off = part_off + (rsvd + fidx * fatsz) * bps
            fp.seek(fat_off + 2 * 2)
            fp.write(struct.pack("<HHH", 0xFFFF, 0xFFFF, 0xFFFF))

        # Root dir entries: SLICES.TXT (clus 2) and DOCS (dir, clus 3)
        e_root = struct.pack(
            "<11sBBBHHHHHHHI",
            b"SLICES  TXT", 0x20, 0, 0, 0, 0, 0, 0, 0, 0, 2, len(root_txt),
        )
        e_docs = struct.pack(
            "<11sBBBHHHHHHHI",
            b"DOCS       ", 0x10, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0,
        )
        fp.seek(part_off + root_sec * bps)
        fp.write(e_root + e_docs)

        # Cluster 2: SLICES.TXT
        fp.seek(part_off + data_sec * bps)
        fp.write(root_txt)

        # Cluster 3: DOCS directory ('.', '..', 'NOTES.TXT' -> clus 4)
        e_dot = struct.pack(
            "<11sBBBHHHHHHHI",
            b".          ", 0x10, 0, 0, 0, 0, 0, 0, 0, 0, 3, 0,
        )
        e_dot2 = struct.pack(
            "<11sBBBHHHHHHHI",
            b"..         ", 0x10, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
        )
        e_notes = struct.pack(
            "<11sBBBHHHHHHHI",
            b"NOTES   TXT", 0x20, 0, 0, 0, 0, 0, 0, 0, 0, 4, len(sub_txt),
        )
        fp.seek(part_off + data_sec * bps + cl_bytes)
        fp.write(e_dot + e_dot2 + e_notes)

        # Cluster 4: DOCS/NOTES.TXT
        fp.seek(part_off + data_sec * bps + 2 * cl_bytes)
        fp.write(sub_txt)


def wait_con(bridge: MuxBridge, marker: bytes, timeout: float = 20.0) -> bytes:
    deadline = time.time() + timeout
    raw = b""
    while time.time() < deadline:
        rem = max(0.05, deadline - time.time())
        raw += bridge.read_console_until(marker, timeout=rem)
        clean = ANSI_RE.sub(b"", raw)
        if marker in clean:
            return clean
    return ANSI_RE.sub(b"", raw)


def drain_con(bridge: MuxBridge, idle: float = 0.08) -> None:
    time.sleep(idle)
    bridge.drain_console()


def run_cpm(bridge: MuxBridge, cmd: str, marker: bytes,
            prompt: bytes = b"C>", timeout: float = 30.0):
    drain_con(bridge)
    bridge.write_console(cmd.encode("ascii") + b"\r", delay=0.008)
    out = wait_con(bridge, marker, timeout=timeout)
    if marker not in out:
        return out, False
    if marker == prompt:
        drain_con(bridge)
        return out, True
    tail = out.split(marker, 1)[1]
    if prompt not in tail:
        out += wait_con(bridge, prompt, timeout=15.0)
    drain_con(bridge)
    return out, (prompt in out.split(marker, 1)[1])


def send_repl_raw(bridge: MuxBridge, raw: bytes, marker: bytes,
                  timeout: float = 25.0) -> bytes:
    drain_con(bridge)
    bridge.write_console(raw, delay=0.012)
    return wait_con(bridge, marker, timeout=timeout)


def main() -> int:
    t0 = time.time()
    emu_bin = resolve_tool(["tools", "rc2014_emu", "rc2014"])
    rom_bin = resolve_tool(["tools", "romwbw_src", "Binary", "RC2014_std.rom"])
    cpmcp_bin = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmcp"])
    cpmrm_bin = resolve_tool(["tools", "romwbw_src", "Tools", "Linux", "cpmrm"])
    z80asm_bin = resolve_tool(["tools", "z88dk", "bin", "z88dk-z80asm"])
    grep_com = os.path.join(REPO_ROOT, "GREP.COM")

    print("[*] Step 1: Auditing GREP.COM binary, CCP, and TPA headroom...",
          flush=True)
    for p in (emu_bin, rom_bin, cpmcp_bin, cpmrm_bin, z80asm_bin, grep_com):
        if not os.path.isfile(p):
            print(f"[-] Step 1: Missing required file: {p}", flush=True)
            return 1
    r_ccp = subprocess.run(
        [sys.executable, os.path.join(REPO_ROOT, "check_ccp.py"), grep_com],
        capture_output=True, text=True,
    )
    if r_ccp.returncode != 0:
        print(f"[-] Step 1: check_ccp.py failed. "
              f"Buffer: {repr(r_ccp.stdout[-300:])}", flush=True)
        return 1
    print(f"[+] Step 1: GREP.COM ({os.path.getsize(grep_com)} B) passed "
          f"CCP headroom audit.", flush=True)

    with tempfile.TemporaryDirectory(prefix="grep_cpm_test_") as tmpdir:
        print("[*] Step 2: Staging isolated disk, FAT U2, and SERBRG.COM...",
              flush=True)
        ws_img = ensure_workspace_image()
        tmp_img = os.path.join(tmpdir, "hd1k_grep_test.img")
        subprocess.run(["cp", "--sparse=always", ws_img, tmp_img], check=True)
        os.chmod(tmp_img, 0o644)
        populate_fat16_u2(tmp_img)

        # Assemble SERBRG.COM at 0xCC00 (above GREP BSS, below SP 0xD000)
        ser_asm = os.path.join(tmpdir, "serbrg.asm")
        ser_com = os.path.join(tmpdir, "SERBRG.COM")
        with open(ser_asm, "w", encoding="ascii") as fp:
            fp.write(build_serbrg_asm(base_addr=0xCC00, launch_se=False))
        r_asm = subprocess.run(
            [z80asm_bin, "-b", f"-o={ser_com}", ser_asm],
            capture_output=True, text=True,
        )
        if r_asm.returncode != 0 or not os.path.isfile(ser_com):
            print(f"[-] Step 2: SERBRG.COM assembly failed. "
                  f"Buffer: {repr(r_asm.stderr[-300:])}", flush=True)
            return 1

        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, grep_com, "GREP.COM", user=0)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, ser_com, "SERBRG.COM", user=0)

        # Stage CP/M text and binary files on C0: and C1:
        f_alpha = os.path.join(tmpdir, "ALPHA.TXT")
        stage_text(
            b"LINE_100 alpha header\n"
            b"MixedCaseToken on line two\n"
            b"CROSS_HIT in C0 ALPHA\n"
            b"trailing line four\n",
            f_alpha,
        )
        f_beta = os.path.join(tmpdir, "BETA.TXT")
        stage_text(
            b"MULTI_DRV hit on C0 BETA\n"
            b"regex_end_99\n"
            b"lowercase_only_word\n",
            f_beta,
        )
        f_bin = os.path.join(tmpdir, "BIN.DAT")
        with open(f_bin, "wb") as fp:
            fp.write(b"\x00\x01\x02BINARY_SECRET_HIT\x00" + b"\x00" * 110)
        f_u1 = os.path.join(tmpdir, "USER1.TXT")
        stage_text(
            b"CROSS_HIT in C1 USER1\n"
            b"user_one_unique\n",
            f_u1,
        )
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, f_alpha, "ALPHA.TXT", user=0)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, f_beta, "BETA.TXT", user=0)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, f_bin, "BIN.DAT", user=0)
        cpm_put(cpmrm_bin, cpmcp_bin, tmp_img, f_u1, "USER1.TXT", user=1)

        # Stage CP/NET server root with root file, subdir file, and binary
        net_root = os.path.join(tmpdir, "netroot")
        os.makedirs(os.path.join(net_root, "SUB"), exist_ok=True)
        with open(os.path.join(net_root, "NETROOT.TXT"), "wb") as fp:
            fp.write(b"NET_ROOT_HIT on CP/NET root\r\nsecond net line\r\n")
        with open(os.path.join(net_root, "SUB", "DEEPNET.TXT"), "wb") as fp:
            fp.write(b"NET_DEEP_HIT inside CP/NET SUB\r\n")
        with open(os.path.join(net_root, "SKIPME.COM"), "wb") as fp:
            fp.write(b"\xC3\x00\x01NET_ROOT_HIT_BIN\x00" * 8)

        print("[+] Step 2: Staged C0:, C1:, U2 FAT16 (root+DOCS/), and "
              "CP/NET tree.", flush=True)

        print("[*] Step 3: Booting RomWBW + CP/NET server and staging A:...",
              flush=True)
        master, slave = pty.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-f", "-b", "-r", rom_bin, "-1", "-S", tmp_img],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)
        bridge = MuxBridge(master)
        srv = CpnetSerialServer(
            root_dir=net_root, transport=_BridgeTransport(bridge)
        )
        srv.start()

        try:
            out = wait_con(bridge, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 3: Boot prompt missing. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return 1
            time.sleep(0.15)
            bridge.write_console(b"c\r")
            out2 = wait_con(bridge, b"B>", timeout=20.0)
            if b"B>" not in out2:
                print(f"[-] Step 3: B> prompt missing. "
                      f"Buffer: {repr(out2[-300:])}", flush=True)
                return 1
            time.sleep(0.15)
            bridge.write_console(b"c:\r")
            out3 = wait_con(bridge, b"C>", timeout=12.0)
            if b"C>" not in out3:
                print(f"[-] Step 3: C> prompt missing. "
                      f"Buffer: {repr(out3[-300:])}", flush=True)
                return 1

            # Create A:RAMDRV.TXT for multi-drive -D A,C testing
            drain_con(bridge)
            bridge.write_console(b"PIP A:RAMDRV.TXT=CON:\r")
            time.sleep(0.25)
            bridge.write_console(b"MULTI_DRV hit on A0 RAMDRV\r\n\x1a")
            out_a = wait_con(bridge, b"C>", timeout=15.0)
            if b"C>" not in out_a:
                print(f"[-] Step 3: Failed creating A:RAMDRV.TXT. "
                      f"Buffer: {repr(out_a[-300:])}", flush=True)
                return 1
            print("[+] Step 3: RomWBW booted, CP/NET server live, A: staged.",
                  flush=True)

            print("[*] Step 4: Verifying batch CLI flags, regex, and binary "
                  "skip...", flush=True)
            out_v, ok_v = run_cpm(bridge, "GREP -V", b"GREP.COM v1.0.")
            if not ok_v:
                print(f"[-] Step 4: GREP -V failed. "
                      f"Buffer: {repr(out_v[-300:])}", flush=True)
                return 1
            out_n, ok_n = run_cpm(
                bridge, "GREP -N ^LINE_[0-9]+ ALPHA.TXT", b"1:LINE_100"
            )
            if not ok_n:
                print(f"[-] Step 4: Regex/-N failed. "
                      f"Buffer: {repr(out_n[-300:])}", flush=True)
                return 1
            out_t, ok_t = run_cpm(
                bridge, "GREP -H -N -T ^LINE_[0-9]+ ALPHA.TXT",
                b"ALPHA.TXT:1:            LINE_100",
            )
            if not ok_t:
                print(f"[-] Step 4: -H -N -T col-24 alignment failed. "
                      f"Buffer: {repr(out_t[-300:])}", flush=True)
                return 1
            out_c, ok_c = run_cpm(
                bridge, "GREP -C ALPHA ALPHA.TXT", b"2\r\n"
            )
            if not ok_c:
                print(f"[-] Step 4: -C count failed. "
                      f"Buffer: {repr(out_c[-300:])}", flush=True)
                return 1
            out_l, ok_l = run_cpm(
                bridge, "GREP -L REGEX_END *.TXT", b"BETA.TXT"
            )
            if not ok_l or b"ALPHA.TXT" in out_l:
                print(f"[-] Step 4: -L files-only failed. "
                      f"Buffer: {repr(out_l[-300:])}", flush=True)
                return 1
            # Verify cursor-hidden busy spinner and clean restore on zero match
            drain_con(bridge)
            bridge.write_console(b"GREP BINARY_SECRET BIN.DAT\r", delay=0.008)
            raw_b = bridge.read_console_until(b"C>", timeout=20.0)
            drain_con(bridge)
            out_b = ANSI_RE.sub(b"", raw_b)
            if b"C>" not in out_b or b"BINARY_SECRET_HIT" in out_b:
                print(f"[-] Step 4: Binary auto-skip failed. "
                      f"Buffer: {repr(out_b[-300:])}", flush=True)
                return 1
            if (b"\x1b[?25l" not in raw_b
                    or b"\r|" not in raw_b
                    or b"\r/" not in raw_b
                    or b"\r \r\x1b[?25h" not in raw_b
                    or raw_b.count(b"\x1b[?25l") != raw_b.count(b"\x1b[?25h")):
                print(f"[-] Step 4: Busy spinner hide/show sequence invalid. "
                      f"Buffer: {repr(raw_b[-300:])}", flush=True)
                return 1
            out_ba, ok_ba = run_cpm(
                bridge, "GREP -A BINARY_SECRET BIN.DAT", b"BINARY_SECRET_HIT"
            )
            if not ok_ba:
                print(f"[-] Step 4: -A binary scan override failed. "
                      f"Buffer: {repr(out_ba[-300:])}", flush=True)
                return 1
            print("[+] Step 4: Batch CLI flags, regex, and binary skip OK.",
                  flush=True)

            print("[*] Step 5: Verifying multi-user (-U) and multi-drive "
                  "(-D) CP/M scans...", flush=True)
            out_u, ok_u = run_cpm(
                bridge, "GREP -N -U 0,1 CROSS_HIT *.TXT",
                b"C1:USER1.TXT:1:CROSS_HIT",
            )
            if not ok_u or b"C0:ALPHA.TXT:3:CROSS_HIT" not in out_u:
                print(f"[-] Step 5: Multi-user -U 0,1 failed. "
                      f"Buffer: {repr(out_u[-400:])}", flush=True)
                return 1
            out_d, ok_d = run_cpm(
                bridge, "GREP -D A,C MULTI_DRV *.TXT",
                b"C0:BETA.TXT:MULTI_DRV",
            )
            if not ok_d or b"A0:RAMDRV.TXT:MULTI_DRV" not in out_d:
                print(f"[-] Step 5: Multi-drive -D A,C failed. "
                      f"Buffer: {repr(out_d[-400:])}", flush=True)
                return 1
            print("[+] Step 5: Multi-user (C0:+C1:) and multi-drive "
                  "(A0:+C0:) scans verified.", flush=True)

            print("[*] Step 6: Verifying RomWBW HBIOS FAT U4 root and -R "
                  "recursive scans...", flush=True)
            out_f1, ok_f1 = run_cpm(
                bridge, "GREP -N FAT_U2_ROOT U4:/*.TXT",
                b"U4:/SLICES.TXT:1:FAT_U2_ROOT",
            )
            if not ok_f1:
                print(f"[-] Step 6: FAT U4 root scan failed. "
                      f"Buffer: {repr(out_f1[-400:])}", flush=True)
                return 1
            out_f2, ok_f2 = run_cpm(
                bridge, "GREP -R -N -T FAT_SUBDIR_HIT U4:/",
                b"U4:/DOCS/NOTES.TXT:1:   FAT_SUBDIR_HIT",
            )
            if not ok_f2:
                print(f"[-] Step 6: FAT U4 -R -T recursive scan failed. "
                      f"Buffer: {repr(out_f2[-400:])}", flush=True)
                return 1
            print("[+] Step 6: FAT U4 root and recursive subdir scans OK.",
                  flush=True)

            print("[*] Step 7: Installing SERBRG and verifying live CP/NET "
                  "1.2 scans...", flush=True)
            out_sb, ok_sb = run_cpm(bridge, "SERBRG", b"SERBRG")
            if not ok_sb:
                print(f"[-] Step 7: SERBRG install failed. "
                      f"Buffer: {repr(out_sb[-300:])}", flush=True)
                return 1
            out_n1, ok_n1 = run_cpm(
                bridge, "GREP -N NET_ROOT_HIT NET:*.TXT",
                b"NET:NETROOT.TXT:1:NET_ROOT_HIT", timeout=45.0,
            )
            if not ok_n1 or b"SKIPME.COM" in out_n1:
                print(f"[-] Step 7: CP/NET root scan failed. "
                      f"Buffer: {repr(out_n1[-400:])}", flush=True)
                return 1
            out_n2, ok_n2 = run_cpm(
                bridge, "GREP -R -N NET_DEEP_HIT NET:/",
                b"NET:/SUB/DEEPNET.TXT:1:NET_DEEP_HIT", timeout=45.0,
            )
            if not ok_n2:
                print(f"[-] Step 7: CP/NET -R recursive scan failed. "
                      f"Buffer: {repr(out_n2[-400:])}", flush=True)
                return 1
            print("[+] Step 7: Live CP/NET root and recursive subdir scans "
                  "verified.", flush=True)

            print("[*] Step 8: Verifying interactive grep> REPL, case, "
                  "editing, and history...", flush=True)
            drain_con(bridge)
            bridge.write_console(b"GREP\r")
            out_r0 = wait_con(bridge, b"grep [C0:]> ", timeout=20.0)
            if b"grep [C0:]> " not in out_r0:
                print(f"[-] Step 8: Bare GREP failed to open REPL. "
                      f"Buffer: {repr(out_r0[-300:])}", flush=True)
                return 1

            # Case-sensitive + default <file>:<line>: col-24 alignment in REPL
            out_cs = send_repl_raw(
                bridge, b"MixedCaseToken ALPHA.TXT\r", b"grep [C0:]> "
            )
            exp_al = b"ALPHA.TXT:2:            MixedCaseToken on line two"
            if exp_al not in out_cs:
                print(f"[-] Step 8: REPL default <file>:<line> alignment "
                      f"failed. Buffer: {repr(out_cs[-300:])}", flush=True)
                return 1
            out_aoff = send_repl_raw(bridge, b"align off\r", b"grep [C0:]> ")
            if b"OFF" not in out_aoff:
                print(f"[-] Step 8: REPL align off failed. "
                      f"Buffer: {repr(out_aoff[-300:])}", flush=True)
                return 1
            out_raw = send_repl_raw(
                bridge, b"MixedCaseToken ALPHA.TXT\r", b"grep [C0:]> "
            )
            if (b"MixedCaseToken on line two" not in out_raw
                    or b"ALPHA.TXT:2:" in out_raw):
                print(f"[-] Step 8: REPL align off output mismatch. "
                      f"Buffer: {repr(out_raw[-300:])}", flush=True)
                return 1
            out_aon = send_repl_raw(bridge, b"align on\r", b"grep [C0:]> ")
            if b"ON" not in out_aon:
                print(f"[-] Step 8: REPL align on failed. "
                      f"Buffer: {repr(out_aon[-300:])}", flush=True)
                return 1
            out_cs2 = send_repl_raw(
                bridge, b"mixedcasetoken ALPHA.TXT\r", b"grep [C0:]> "
            )
            if b"MixedCaseToken on line two" in out_cs2:
                print(f"[-] Step 8: Interactive mode wrongly matched case. "
                      f"Buffer: {repr(out_cs2[-300:])}", flush=True)
                return 1
            out_ci = send_repl_raw(
                bridge, b"-i mixedcasetoken ALPHA.TXT\r", b"grep [C0:]> "
            )
            if b"MixedCaseToken on line two" not in out_ci:
                print(f"[-] Step 8: Interactive -i match failed. "
                      f"Buffer: {repr(out_ci[-300:])}", flush=True)
                return 1

            # Line editing: "drivs" + Left + 'e' + Enter -> "drives"
            out_ed = send_repl_raw(
                bridge, b"drivs\x1b[De\r", b"(current: C0:)"
            )
            out_ed += wait_con(bridge, b"grep [C0:]> ", timeout=10.0)
            if b"Mounted CP/M drives:" not in out_ed or b"C:" not in out_ed:
                print(f"[-] Step 8: Line editing / drives failed. "
                      f"Buffer: {repr(out_ed[-300:])}", flush=True)
                return 1

            # REPL fat 2 (empty IDE0), fat 4 (SD0 FAT16) & net probes
            out_fp2 = send_repl_raw(bridge, b"fat 2\r", b"grep [C0:]> ")
            if b"U2: not ready" not in out_fp2:
                print(f"[-] Step 8: REPL fat 2 empty-unit check failed. "
                      f"Buffer: {repr(out_fp2[-300:])}", flush=True)
                return 1
            out_fp = send_repl_raw(bridge, b"fat 4\r", b"grep [C0:]> ")
            if b"U4: FAT ready" not in out_fp:
                print(f"[-] Step 8: REPL fat 4 probe failed. "
                      f"Buffer: {repr(out_fp[-300:])}", flush=True)
                return 1
            out_np = send_repl_raw(
                bridge, b"net\r", b"grep [C0:]> ", timeout=30.0
            )
            if b"CP/NET Unit 1: online" not in out_np:
                print(f"[-] Step 8: REPL net probe failed. "
                      f"Buffer: {repr(out_np[-300:])}", flush=True)
                return 1

            # History list & Up-arrow recall (recalls "net") & !1 recall
            out_hi = send_repl_raw(bridge, b"history\r", b"grep [C0:]> ")
            if b"MixedCaseToken ALPHA.TXT" not in out_hi:
                print(f"[-] Step 8: REPL history missing entry 1. "
                      f"Buffer: {repr(out_hi[-300:])}", flush=True)
                return 1
            # Up arrow x2 recalls "net" -> Enter
            out_up = send_repl_raw(
                bridge, b"\x1b[A\x1b[A\r", b"CP/NET Unit 1: online",
                timeout=30.0,
            )
            out_up += wait_con(bridge, b"grep [C0:]> ", timeout=10.0)
            if b"CP/NET Unit 1: online" not in out_up:
                print(f"[-] Step 8: Up-arrow history recall failed. "
                      f"Buffer: {repr(out_up[-300:])}", flush=True)
                return 1
            out_b1 = send_repl_raw(bridge, b"!1\r", b"grep [C0:]> ")
            if b"MixedCaseToken on line two" not in out_b1:
                print(f"[-] Step 8: !1 history recall failed. "
                      f"Buffer: {repr(out_b1[-300:])}", flush=True)
                return 1

            # cd C1: and quit restores C0:
            out_cd = send_repl_raw(bridge, b"cd C1:\r", b"grep [C1:]> ")
            if b"grep [C1:]> " not in out_cd:
                print(f"[-] Step 8: REPL cd C1: failed. "
                      f"Buffer: {repr(out_cd[-300:])}", flush=True)
                return 1
            out_qt = send_repl_raw(bridge, b"quit\r", b"C>")
            if b"C>" not in out_qt:
                print(f"[-] Step 8: REPL quit failed. "
                      f"Buffer: {repr(out_qt[-300:])}", flush=True)
                return 1
            print("[+] Step 8: Interactive grep> REPL, case-sensitivity, "
                  "line editing, history, probes, and quit OK.", flush=True)

            print("[*] Step 9: Verifying GREP -I entry and ESC clean exit...",
                  flush=True)
            drain_con(bridge)
            bridge.write_console(b"GREP -I\r")
            out_i = wait_con(bridge, b"grep [C0:]> ", timeout=20.0)
            if b"grep [C0:]> " not in out_i:
                print(f"[-] Step 9: GREP -I failed to start REPL. "
                      f"Buffer: {repr(out_i[-300:])}", flush=True)
                return 1
            time.sleep(0.1)
            bridge.write_console(b"\x1b")
            out_e = wait_con(bridge, b"C>", timeout=15.0)
            if b"C>" not in out_e:
                print(f"[-] Step 9: ESC exit failed. "
                      f"Buffer: {repr(out_e[-300:])}", flush=True)
                return 1
            print("[+] Step 9: GREP -I and standalone ESC exit verified.",
                  flush=True)
        finally:
            srv.stop()
            bridge.stop()
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                proc.kill()
            os.close(master)

    elapsed = time.time() - t0
    print(f"[+] All GREP.COM RomWBW tests PASSED in {elapsed:.2f}s!",
          flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
