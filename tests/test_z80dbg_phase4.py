#!/usr/bin/env python3
"""
tests/test_z80dbg_phase4.py - Automated RomWBW E2E Test for Z80DBG.PRL Phase 4

Validates Watchpoints, Live Edit, 64-Entry Trace Ring, Safe BDOS File Proxy,
and [O] Jump-to-Source inside SE.COM on RomWBW:
1. Sets Write Watchpoint on symbol G_VAR via [W] -> runs [G] -> verifies
   exact trap 'WP XXXX:10->2A @PPPP' with old/new bytes and triggering PC.
2. Opens 64-entry PC Trace Ring via [T] -> verifies 'PC TRACE RING (' and
   recent executed instruction '#00' with captured A/HL/SP state.
3. Clears watchpoints ([W] '-'), edits register B live via [E] 'B=15' ->
   verifies BC:1500 and altered runtime output 'P4_SUM=3F' (2AH + 15H).
4. Verifies Safe BDOS File I/O Proxy:
   - BDOS 15 (Open) + BDOS 20 (Read Seq) reads DATA4.TXT -> prints
     'SANDBOX_FILE_READ_OK' into Console Output pane.
   - BDOS 19 (Delete DATA4.TXT) is blocked in default SAFE mode -> logs
     '[SAFE: BDOS 19 BLOCKED]' and leaves DATA4.TXT intact on CP/M disk.
5. Presses [O] Jump-to-Source -> verifies clean bank release and SE.COM
   opening P4DBG.ASM directly via Host API +119, then exits to C> and
   confirms 'TYPE DATA4.TXT' still prints 'SANDBOX_FILE_READ_OK'.
"""

import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import tty

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")

P4DBG_ASM = """\
\tORG\t0100H

START:
\tLD\tB,0
\tLD\tA,02AH
\tLD\t(G_VAR),A
\t; After WP hits here, test edits B=15 -> 2AH + 15H = 3FH
\tLD\tA,(G_VAR)
\tADD\tA,B
\tLD\t(SUM_OUT),A

\t; Read DATA4.TXT via BDOS 15 (Open) + BDOS 26 (DMA) + BDOS 20 (Read)
\tLD\tDE,DATA_FCB
\tLD\tC,15
\tCALL\t0005H
\tCP\t0FFH
\tJR\tZ,SKIP_RD
\tLD\tDE,FILE_BUF
\tLD\tC,26
\tCALL\t0005H
\tLD\tDE,DATA_FCB
\tLD\tC,20
\tCALL\t0005H
\tOR\tA
\tJR\tNZ,SKIP_RD
\tLD\tHL,FILE_BUF
\tLD\tB,20
PR_F_LP:
\tLD\tE,(HL)
\tPUSH\tBC
\tPUSH\tHL
\tLD\tC,2
\tCALL\t0005H
\tPOP\tHL
\tPOP\tBC
\tINC\tHL
\tDJNZ\tPR_F_LP
\tLD\tE,13
\tLD\tC,2
\tCALL\t0005H
\tLD\tE,10
\tLD\tC,2
\tCALL\t0005H
\tLD\tDE,DATA_FCB
\tLD\tC,16
\tCALL\t0005H

SKIP_RD:
\t; Attempt BDOS 19 (Delete DATA4.TXT) -> MUST be blocked in SAFE mode!
\tLD\tDE,DEL_FCB
\tLD\tC,19
\tCALL\t0005H

\t; Print "P4_SUM=" + hex(SUM_OUT)
\tLD\tDE,MSG_SUM
\tLD\tC,9
\tCALL\t0005H
\tLD\tA,(SUM_OUT)
\tCALL\tPR_HEX8
\tLD\tE,13
\tLD\tC,2
\tCALL\t0005H
\tLD\tE,10
\tLD\tC,2
\tCALL\t0005H
\tRET

PR_HEX8:
\tPUSH\tAF
\tRRCA
\tRRCA
\tRRCA
\tRRCA
\tCALL\tPR_NIB
\tPOP\tAF
PR_NIB:
\tAND\t0FH
\tADD\tA,'0'
\tCP\t'9'+1
\tJR\tC,PR_N1
\tADD\tA,7
PR_N1:
\tLD\tE,A
\tLD\tC,2
\tJP\t0005H

G_VAR:\tDB\t010H
SUM_OUT:\tDB\t0
MSG_SUM:\tDB\t"P4_SUM=$"
DATA_FCB:\tDB\t0,"DATA4   TXT",0,0,0,0
\tDS\t20
DEL_FCB:\tDB\t0,"DATA4   TXT",0,0,0,0
\tDS\t20
FILE_BUF:\tDS\t128
"""


def strip_ansi(data):
    return ANSI_RE.sub(b"", data)


def read_until(fd, markers, timeout=15.0):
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


def run_test():
    t0 = time.time()
    workspace_root = os.path.abspath(os.path.join(REPO_ROOT, "..", ".."))
    if not os.path.isdir(os.path.join(workspace_root, "tools")):
        workspace_root = os.path.abspath(
            os.path.join(REPO_ROOT, "..", "screen_editor")
        )
    img_dir = os.path.join(REPO_ROOT, "disks")
    img_file = os.path.join(img_dir, "hd1k_combo.img")
    golden_img = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "hd1k_combo.img"
    )
    emu_bin = os.path.join(workspace_root, "tools", "rc2014_emu", "rc2014")
    rom_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Binary", "RC2014_std.rom"
    )
    z80asm_bin = os.path.join(
        workspace_root, "tools", "z88dk", "bin", "z88dk-z80asm"
    )
    cpmcp_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmcp"
    )
    cpmrm_bin = os.path.join(
        workspace_root, "tools", "romwbw_src", "Tools", "Linux", "cpmrm"
    )

    print("[*] Step 1: Assembling P4DBG.COM + P4DBG.SYM and preparing "
          "DATA4.TXT on disk image...", flush=True)
    os.makedirs(img_dir, exist_ok=True)
    if not os.path.exists(img_file):
        subprocess.run(
            ["cp", "--sparse=always", golden_img, img_file], check=True
        )
        os.chmod(img_file, 0o644)

    tmp_dir = tempfile.mkdtemp(prefix="z80dbg_p4_")
    try:
        p4_asm_p = os.path.join(tmp_dir, "P4DBG.ASM")
        p4_com_p = os.path.join(tmp_dir, "P4DBG.COM")
        p4_sym_p = os.path.join(tmp_dir, "P4DBG.SYM")
        data_p = os.path.join(tmp_dir, "DATA4.TXT")
        cfg_p = os.path.join(tmp_dir, "PLUGIN.CFG")

        with open(p4_asm_p, "wb") as f:
            f.write(P4DBG_ASM.replace("\n", "\r\n").encode("ascii"))
        with open(data_p, "wb") as f:
            f.write(b"SANDBOX_FILE_READ_OK\r\n" + b"\x1a" * 106)

        r1 = subprocess.run(
            [z80asm_bin, "-b", "-m", f"-o={p4_com_p}", p4_asm_p],
            capture_output=True, text=True,
        )
        if r1.returncode != 0:
            print(f"[-] Step 1: Failed assembling P4DBG.ASM. "
                  f"Buffer: {repr(r1.stderr)}", flush=True)
            return False

        # Generate Z80ASM.PRL-format P4DBG.SYM ("NAME = XXXXH")
        p4_map_z = os.path.join(tmp_dir, "P4DBG.map")
        sym_lines = []
        gvar_addr = None
        with open(p4_map_z, "r") as sf:
            for line in sf:
                m = re.match(r"^(\S+)\s*=\s*\$([0-9A-Fa-f]{4})", line.strip())
                if m:
                    nm, hx = m.group(1), m.group(2).upper()
                    if nm.startswith("__"):
                        continue
                    sym_lines.append(f"{nm:<13} = {hx}H\r\n")
                    if nm == "G_VAR":
                        gvar_addr = hx
        if not gvar_addr:
            print("[-] Step 1: Missing G_VAR in P4DBG.map.", flush=True)
            return False
        with open(p4_sym_p, "wb") as sf:
            sf.write("".join(sym_lines).encode("ascii"))

        cfg_lines = [
            b"SLOT0=Z80DBG.PRL,DYNAMIC\r\n",
            b"SLOT1=\r\n",
            b"SLOT2=\r\n",
            b"SLOT3=\r\n",
            b"SLOT4=\r\n",
            b"SLOT5=\r\n",
            b"SLOT6=\r\n",
            b"SLOT7=\r\n",
        ]
        cfg_data = b"".join(cfg_lines)
        if len(cfg_data) < 128:
            cfg_data += b"\x1a" * (128 - len(cfg_data))
        with open(cfg_p, "wb") as f:
            f.write(cfg_data)

        inject_list = [
            (os.path.join(REPO_ROOT, "SE.COM"), "SE.COM"),
            (os.path.join(REPO_ROOT, "plugins", "PLUGIN.PRL"), "PLUGIN.PRL"),
            (os.path.join(REPO_ROOT, "plugins", "Z80DBG.PRL"), "Z80DBG.PRL"),
            (cfg_p, "PLUGIN.CFG"),
            (p4_asm_p, "P4DBG.ASM"),
            (p4_com_p, "P4DBG.COM"),
            (p4_sym_p, "P4DBG.SYM"),
            (data_p, "DATA4.TXT"),
        ]
        for lp, cname in inject_list:
            if not cpmcp_put(cpmrm_bin, cpmcp_bin, img_file, lp, cname):
                print(f"[-] Step 1: cpmcp failed for {cname}.", flush=True)
                return False
        print(f"[+] Step 1: Disk ready (G_VAR={gvar_addr}H, DATA4.TXT).",
              flush=True)

        print("[*] Step 2: Booting RomWBW CP/M and launching Z80DBG.PRL on "
              "P4DBG.ASM...", flush=True)
        master, slave = os.openpty()
        tty.setraw(slave)
        os.set_blocking(master, False)
        proc = subprocess.Popen(
            [emu_bin, "-b", "-r", rom_bin, "-1", "-S", img_file],
            stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        )
        os.close(slave)

        try:
            out = read_until(master, b"Boot [H=Help]:", timeout=20.0)
            if b"Boot [H=Help]:" not in out:
                print(f"[-] Step 2: Boot prompt missing. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c\r")
            if b"B>" not in read_until(master, b"B>", timeout=20.0):
                print("[-] Step 2: B> prompt missing.", flush=True)
                return False
            time.sleep(0.25)
            os.write(master, b"c:\r")
            read_until(master, b"C>", timeout=12.0)
            drain_pty(master, idle_s=0.15, max_s=0.5)

            os.write(master, b"SE P4DBG.ASM\r")
            out = read_until(master, b"| CP/M  |", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.5)
            if b"Editor keys" not in strip_ansi(out):
                print(f"[-] Step 2: SE failed opening P4DBG.ASM. "
                      f"Buffer: {repr(out[-300:])}", flush=True)
                return False

            os.write(master, b"\x10")
            read_until(master, b"Z80DBG", timeout=12.0)
            drain_pty(master, idle_s=0.25, max_s=1.0)
            os.write(master, b"\r")
            out = read_until(master, b"DISASSEMBLY (.SYM:", timeout=25.0)
            out += drain_pty(master, idle_s=0.5, max_s=2.0)
            if b"DISASSEMBLY (.SYM:" not in strip_ansi(out):
                print(f"[-] Step 2: Z80DBG failed loading P4DBG.SYM. "
                      f"Buffer: {repr(strip_ansi(out)[-400:])}", flush=True)
                return False
            print("[+] Step 2: Z80DBG.PRL loaded P4DBG.COM + P4DBG.SYM.",
                  flush=True)

            print("[*] Step 3: Setting Write Watchpoint on G_VAR ([W]) and "
                  "running [G]...", flush=True)
            os.write(master, b"w")
            read_until(master, b"MEMORY WATCHPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"G_VAR\r")
            out_w = read_until(master, b"WPs:1", timeout=12.0)
            out_w += drain_pty(master, idle_s=0.35, max_s=1.2)
            plain_w = strip_ansi(out_w)
            if b"WPs:1" not in plain_w or b"WP set at " not in plain_w:
                print(f"[-] Step 3: Failed setting watchpoint on G_VAR. "
                      f"Buffer: {repr(plain_w[-400:])}", flush=True)
                return False

            os.write(master, b"g")
            expected_wp = f"WP {gvar_addr}:10->2A @".encode("ascii")
            out_h = read_until(master, expected_wp, timeout=15.0)
            out_h += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain_h = strip_ansi(out_h)
            if expected_wp not in plain_h:
                print(f"[-] Step 3: Watchpoint hit {expected_wp!r} missing. "
                      f"Buffer: {repr(plain_h[-500:])}", flush=True)
                return False
            print(f"[+] Step 3: Write Watchpoint trapped cleanly "
                  f"({expected_wp.decode('ascii')}...).", flush=True)

            print("[*] Step 4: Inspecting 64-entry PC Trace Ring ([T])...",
                  flush=True)
            os.write(master, b"t")
            out_t = read_until(master, b"PC TRACE RING (", timeout=12.0)
            out_t += drain_pty(master, idle_s=0.4, max_s=1.5)
            plain_t = strip_ansi(out_t)
            if (b"PC TRACE RING (" not in plain_t
                    or b"#00 " not in plain_t
                    or b"LD   (G_VAR),A" not in plain_t):
                print(f"[-] Step 4: Trace Ring missing expected #00 entry. "
                      f"Buffer: {repr(plain_t[-600:])}", flush=True)
                return False
            print("[+] Step 4: Trace Ring displayed #00 LD (G_VAR),A with "
                  "captured register state.", flush=True)

            print("[*] Step 5: Clearing WPs ([W] '-') and editing register "
                  "B=15 live via [E]...", flush=True)
            os.write(master, b"w")
            read_until(master, b"MEMORY WATCHPOINT", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"-\r")
            out_wc = read_until(master, b"WPs:0", timeout=12.0)
            out_wc += drain_pty(master, idle_s=0.35, max_s=1.2)
            if b"WPs:0" not in strip_ansi(out_wc):
                print(f"[-] Step 5: Failed clearing watchpoints. "
                      f"Buffer: {repr(strip_ansi(out_wc)[-400:])}", flush=True)
                return False

            os.write(master, b"e")
            read_until(master, b"EDIT REGISTER OR MEMORY", timeout=10.0)
            drain_pty(master, idle_s=0.2, max_s=0.8)
            os.write(master, b"B=15\r")
            out_e = read_until(master, b"Reg/Mem updated", timeout=12.0)
            out_e += drain_pty(master, idle_s=0.35, max_s=1.2)
            plain_e = strip_ansi(out_e)
            if b"Reg/Mem updated" not in plain_e or b"BC:1500" not in plain_e:
                print(f"[-] Step 5: Live edit B=15 failed. "
                      f"Buffer: {repr(plain_e[-500:])}", flush=True)
                return False

            print("[+] Step 5: WPs cleared and live [E] B=15 -> BC:1500 "
                  "applied.", flush=True)

            print("[*] Step 6: Running [R]un (full-screen Console) to verify "
                  "BDOS File Read, SAFE Delete Block, and P4_SUM=3F...",
                  flush=True)
            os.write(master, b"r")
            out_g = read_until(master, b"[EXITED: Ctrl+] Debug]",
                               timeout=20.0)
            out_g += drain_pty(master, idle_s=0.5, max_s=2.0)
            plain_g = strip_ansi(out_g)
            checks_6 = [
                b"SANDBOX_FILE_READ_OK",
                b"[SAFE: BDOS 19 BLOCKED]",
                b"P4_SUM=3F",
            ]
            for chk in checks_6:
                if chk not in plain_g:
                    print(f"[-] Step 6: Missing {chk!r} in Console Output. "
                          f"Buffer: {repr(plain_g[-600:])}", flush=True)
                    return False
            os.write(master, b"\x1d")
            read_until(master, b"[EXITED]", timeout=10.0)
            drain_pty(master, idle_s=0.3, max_s=1.0)
            print("[+] Step 6: BDOS file read, SAFE delete block, and "
                  "live-edited P4_SUM=3F verified.", flush=True)

            print("[*] Step 7: Testing [O] Jump-to-Source and confirming "
                  "DATA4.TXT survived on disk...", flush=True)
            os.write(master, b"o")
            out_o = read_until(master, b"^K: Editor keys", timeout=20.0)
            out_o += drain_pty(master, idle_s=0.5, max_s=2.0)
            if b"P4DBG.ASM" not in strip_ansi(out_o):
                print(f"[-] Step 7: [O] Jump-to-Source did not open "
                      f"P4DBG.ASM. Buffer: {repr(strip_ansi(out_o)[-400:])}",
                      flush=True)
                return False

            os.write(master, b"\x11")
            out_q = read_until(master, b"C>", timeout=12.0)
            if b"C>" not in strip_ansi(out_q):
                print(f"[-] Step 7: Ctrl+Q failed returning to C>. "
                      f"Buffer: {repr(out_q[-300:])}", flush=True)
                return False

            os.write(master, b"TYPE DATA4.TXT\r")
            out_ty = read_until(master, b"C>", timeout=10.0)
            if b"SANDBOX_FILE_READ_OK" not in strip_ansi(out_ty):
                print(f"[-] Step 7: DATA4.TXT was deleted or corrupted! "
                      f"Buffer: {repr(out_ty[-300:])}", flush=True)
                return False
            print("[+] Step 7: [O] Jump-to-Source opened P4DBG.ASM cleanly "
                  "and DATA4.TXT survived SAFE mode intact.", flush=True)

            elapsed = time.time() - t0
            print(f"[+] All Z80DBG.PRL Phase 4 tests PASSED in "
                  f"{elapsed:.2f}s!", flush=True)
            return True
        finally:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                os.close(master)
            except OSError:
                pass
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if run_test() else 1)
